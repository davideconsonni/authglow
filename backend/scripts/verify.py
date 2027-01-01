#!/usr/bin/env python3
"""Single verification gate for local runs, CI and the factory workflow.

Modes:

* ``full``     — the authoritative gate: default backend suite (unit +
  integration + contracts + conformance), migration SQL dry-run, frontend
  typecheck/lint/full Vitest, documentation drift check. Matches the CI
  ``Test Suite`` workflow.
* ``affected`` — select only what a branch/working tree can affect, using
  ``affected_tests.py`` for the backend and path triggers for frontend/docs.
* ``delta``    — incremental feedback for the factory repair loop: tests
  mapped from ``from..to`` plus previously failing node IDs, frontend/docs
  only when the delta touches them.

See ``TESTING.md`` at the repository root for the complete policy. Standard
library only, so CI jobs can call it before installing anything.
"""

from __future__ import annotations

import argparse
import contextlib
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

try:  # imported as a package by tests (``from scripts import verify``)
    from scripts import affected_tests as affected
except ImportError:  # executed directly (``python backend/scripts/verify.py``)
    import affected_tests as affected  # type: ignore[no-redef]

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent
DEFAULT_DATABASE_URL = "postgresql://authglow:authglow@localhost:5432/authglow"
FAILED_NODE_RE = re.compile(r"^(?:FAILED|ERROR)\s+(\S+)")


@dataclass(frozen=True)
class Check:
    """One executed or skipped verification command."""

    name: str
    label: str
    cmd: List[str]
    cwd: Path
    env: Dict[str, str] = field(default_factory=dict)
    quiet_stdout: bool = False


@dataclass
class CheckResult:
    """Outcome of a check."""

    check: Check
    exit_code: int
    output: str

    @property
    def ok(self) -> bool:
        return self.exit_code == 0


def _npm_bin() -> str:
    return shutil.which("npm") or "npm"


def _npx_bin() -> str:
    return shutil.which("npx") or "npx"


def _git(*args: str) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return result.stdout


def changed_files_against(base: Optional[str]) -> List[str]:
    """Repo-relative changed paths: working tree (no base) or base...HEAD."""
    if base:
        output = _git("diff", "--name-only", f"{base}...HEAD")
    else:
        output = _git("diff", "--name-only", "HEAD")
        output += _git("ls-files", "--others", "--exclude-standard")
    return sorted({line.strip() for line in output.splitlines() if line.strip()})


def changed_files_between(from_ref: str, to_ref: str) -> List[str]:
    """Repo-relative paths changed between two commits."""
    output = _git("diff", "--name-only", f"{from_ref}..{to_ref}")
    return sorted({line.strip() for line in output.splitlines() if line.strip()})


def docs_relevant(files: Sequence[str]) -> bool:
    """Whether a changed-files list can affect ``check_docs.py``."""
    triggers = (
        "backend/.env.example",
        "backend/authglow/core/config.py",
        "backend/main.py",
        "backend/scripts/check_docs.py",
        "frontend/src/lib/constants.ts",
    )
    for rel in files:
        if rel.endswith(".md"):
            return True
        if rel in triggers:
            return True
        if rel.startswith("backend/authglow/api/") or rel.startswith("docs/"):
            return True
    return False


def migrations_relevant(files: Sequence[str]) -> bool:
    return any(
        rel.startswith("backend/migrations/") or rel == "backend/alembic.ini" for rel in files
    )


def _pytest_cmd(python: str, coverage: bool) -> List[str]:
    cmd = [python, "-m", "pytest"]
    if coverage:
        cmd += ["--cov=authglow", "--cov-report=xml", "--cov-report=term"]
    return cmd


def _frontend_test_cmd(coverage: bool) -> List[str]:
    npm = _npm_bin()
    if coverage:
        return [npm, "run", "test:coverage"]
    return [npm, "test"]


def _backend_paths(
    files: Sequence[str],
    failed_nodes: Sequence[str],
    *,
    compact_full: bool = False,
) -> Tuple[List[str], List[str]]:
    if not files:
        scope, selections = "", set()
    else:
        scope, selections, _frontend, _ignored = affected.map_files(
            list(files), include_it_scope=not compact_full
        )
        if not compact_full and scope != "FULL":
            selections |= affected.codegraph_affected_tests(list(files))
    if compact_full:
        # Delta is fast feedback for repairs: only directly mapped tests and
        # changed test files, plus previously failing node IDs. The adaptive
        # affected gate (always evaluated next) covers structural escalation.
        paths = sorted(selections)
    elif scope:
        paths = affected.selected_pytest_paths(scope, selections)
    else:
        paths = sorted(selections)
    filtered_nodes: List[str] = []
    for node in failed_nodes:
        if any(
            node == path or node.startswith(path.rstrip("/") + "/") or node.startswith(path + "::")
            for path in paths
        ):
            continue
        filtered_nodes.append(node)
    return paths, filtered_nodes


def build_plan(
    mode: str,
    files: Sequence[str],
    failed_nodes: Sequence[str],
    component: str = "all",
    coverage: bool = False,
    *,
    python: Optional[str] = None,
) -> List[Check]:
    """Build the ordered check list for a mode without executing anything."""
    py = python or affected.pytest_python()
    checks: List[Check] = []
    want_backend = component in ("all", "backend")
    want_frontend = component in ("all", "frontend")
    want_docs = component in ("all", "docs")

    if want_backend:
        if mode == "full":
            checks.append(
                Check(
                    name="backend",
                    label="Backend tests (full default suite)",
                    cmd=_pytest_cmd(py, coverage),
                    cwd=BACKEND_ROOT,
                )
            )
        else:
            paths, nodes = _backend_paths(files, failed_nodes, compact_full=(mode == "delta"))
            if paths or nodes:
                checks.append(
                    Check(
                        name="backend",
                        label="Backend tests (affected)",
                        cmd=[*_pytest_cmd(py, coverage), *paths, *nodes],
                        cwd=BACKEND_ROOT,
                    )
                )

        if mode == "full" or migrations_relevant(files):
            checks.append(
                Check(
                    name="migrations",
                    label="Alembic migration SQL dry-run",
                    cmd=[py, "-m", "alembic", "upgrade", "head", "--sql"],
                    cwd=BACKEND_ROOT,
                    env={"DATABASE_URL": os.environ.get("DATABASE_URL", DEFAULT_DATABASE_URL)},
                    quiet_stdout=True,
                )
            )

    if want_frontend:
        frontend_changed = mode == "full" or any(rel.startswith("frontend/") for rel in files)
        if frontend_changed:
            checks.append(
                Check(
                    name="frontend-typecheck",
                    label="Frontend typecheck",
                    cmd=[_npm_bin(), "run", "typecheck"],
                    cwd=REPO_ROOT / "frontend",
                )
            )
            checks.append(
                Check(
                    name="frontend-lint",
                    label="Frontend lint",
                    cmd=[_npm_bin(), "run", "lint"],
                    cwd=REPO_ROOT / "frontend",
                )
            )
            if mode == "full":
                checks.append(
                    Check(
                        name="frontend-build",
                        label="Frontend production build",
                        cmd=[_npm_bin(), "run", "build"],
                        cwd=REPO_ROOT / "frontend",
                    )
                )
                checks.append(
                    Check(
                        name="frontend-tests",
                        label="Frontend Vitest tests (full suite)",
                        cmd=_frontend_test_cmd(coverage),
                        cwd=REPO_ROOT / "frontend",
                    )
                )
            else:
                src_files = [
                    rel[len("frontend/") :] for rel in files if rel.startswith("frontend/src/")
                ]
                if src_files:
                    checks.append(
                        Check(
                            name="frontend-tests",
                            label="Frontend Vitest tests (related)",
                            cmd=[
                                _npx_bin(),
                                "vitest",
                                "related",
                                "--run",
                                "--passWithNoTests",
                                *src_files,
                            ],
                            cwd=REPO_ROOT / "frontend",
                        )
                    )
                else:
                    checks.append(
                        Check(
                            name="frontend-tests",
                            label="Frontend Vitest tests (full suite)",
                            cmd=_frontend_test_cmd(coverage),
                            cwd=REPO_ROOT / "frontend",
                        )
                    )

    if want_docs and (mode == "full" or docs_relevant(files)):
        checks.append(
            Check(
                name="docs",
                label="Documentation drift check",
                cmd=[sys.executable, str(BACKEND_ROOT / "scripts" / "check_docs.py")],
                cwd=REPO_ROOT,
            )
        )

    return checks


def command_text(check: Check) -> str:
    return " ".join(str(part) for part in check.cmd)


def _run_check(check: Check, log_dir: Optional[Path]) -> CheckResult:
    env = os.environ.copy()
    env.update(check.env)
    print(f"\n=== {check.label} ===", flush=True)
    print(f"$ {command_text(check)}", flush=True)
    if check.quiet_stdout:
        proc = subprocess.run(
            check.cmd,
            cwd=check.cwd,
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        output = proc.stderr or ""
    else:
        proc = subprocess.run(
            check.cmd,
            cwd=check.cwd,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        output = proc.stdout or ""
    if output:
        print(output, end="" if output.endswith("\n") else "\n", flush=True)
    if log_dir is not None:
        log_dir.mkdir(parents=True, exist_ok=True)
        (log_dir / f"{check.name}.log").write_text(
            f"$ {command_text(check)}\n\n{output}",
            encoding="utf-8",
        )
    return CheckResult(check=check, exit_code=proc.returncode, output=output)


def build_excerpt(output: str, max_chars: int = 3500) -> str:
    """Keep the actionable failure lines plus the tail of the output."""
    lines = output.splitlines()
    interesting = [
        line
        for line in lines
        if line.startswith(("FAILED ", "ERROR ", "E   "))
        or " error TS" in line
        or line.startswith("Error:")
        or line.startswith("✖")
    ]
    if interesting:
        head = "\n".join(dict.fromkeys(interesting))
        tail = "\n".join(lines[-25:])
        text = f"{head}\n\n--- tail ---\n{tail}"
    else:
        text = "\n".join(lines[-70:])
    if len(text) > max_chars:
        text = text[-max_chars:]
    return text


def parse_failed_nodes(output: str) -> List[str]:
    """Extract pytest node IDs from FAILED lines."""
    nodes: List[str] = []
    for line in output.splitlines():
        match = FAILED_NODE_RE.match(line.strip())
        if match:
            node = match.group(1)
            if node not in nodes:
                nodes.append(node)
    return nodes


def write_digest(path: Path, failures: Sequence[CheckResult], max_chars: int = 16000) -> None:
    """Write a bounded repair digest for the factory agent."""
    sections: List[str] = ["# Verification failure\n"]
    remaining = max_chars
    for result in failures:
        section = (
            f"\n## Failed check: {result.check.label}\n\n"
            f"Command: `{command_text(result.check)}`\n\n"
            f"Working directory: `{result.check.cwd}`\n\n"
            f"Exit code: {result.exit_code}\n\n"
            f"```\n{build_excerpt(result.output)}\n```\n"
        )
        if len(section) > remaining:
            section = section[: max(remaining, 0)]
        sections.append(section)
        remaining -= len(section)
        if remaining <= 0:
            break
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(sections), encoding="utf-8")


def write_summary(
    path: Path,
    results: Sequence[CheckResult],
    mode: str,
) -> None:
    """Write the human-readable verification block for the PR body."""
    lines: List[str] = []
    for result in results:
        status = "passed" if result.ok else "failed"
        lines.append(f"- {result.check.label}: {status} — `{command_text(result.check)}`")
    if not results:
        lines.append(f"- No checks applicable for mode `{mode}`.")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _read_failed_nodes(path: Optional[Path]) -> List[str]:
    if path is None or not path.exists():
        return []
    return [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _configure_streams() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            with contextlib.suppress(ValueError, OSError):
                reconfigure(encoding="utf-8", errors="replace")


def main(argv: Optional[Sequence[str]] = None) -> int:
    _configure_streams()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--mode", choices=("full", "affected", "delta"), required=True)
    parser.add_argument("--base", help="base ref for --mode affected (default: working tree)")
    parser.add_argument("--from", dest="from_ref", help="base commit for --mode delta")
    parser.add_argument("--to", dest="to_ref", help="head commit for --mode delta")
    parser.add_argument(
        "--component",
        choices=("all", "backend", "frontend", "docs"),
        default="all",
        help="limit the plan to one component (CI splits backend/frontend jobs)",
    )
    parser.add_argument("--coverage", action="store_true", help="enable coverage flags")
    parser.add_argument("--failed-nodes", type=Path, help="file with pytest node IDs to rerun")
    parser.add_argument("--failed-nodes-out", type=Path, help="write failing node IDs here")
    parser.add_argument("--digest-out", type=Path, help="markdown digest for repair prompts")
    parser.add_argument("--summary-out", type=Path, help="markdown summary of results")
    parser.add_argument("--log-dir", type=Path, help="directory for per-check logs")
    args = parser.parse_args(argv)

    if args.mode == "delta":
        if not args.from_ref or not args.to_ref:
            parser.error("--mode delta requires --from and --to")
        files = changed_files_between(args.from_ref, args.to_ref)
    elif args.mode == "affected":
        files = changed_files_against(args.base)
    else:
        files = []

    failed_nodes = _read_failed_nodes(args.failed_nodes)
    checks = build_plan(
        args.mode,
        files,
        failed_nodes if args.mode == "delta" else [],
        component=args.component,
        coverage=args.coverage,
    )
    if files:
        print(f"Changed files ({args.mode}):")
        for rel in files:
            print(f"  {rel}")
    print(f"Checks planned: {', '.join(check.name for check in checks) or 'none'}")

    results: List[CheckResult] = []
    for check in checks:
        results.append(_run_check(check, args.log_dir))

    failures = [result for result in results if not result.ok]
    failed_nodes_all: List[str] = []
    for result in failures:
        if result.check.name == "backend":
            failed_nodes_all.extend(parse_failed_nodes(result.output))
    # Preserve order while de-duplicating node IDs.
    failed_nodes_all = list(dict.fromkeys(failed_nodes_all))

    if args.summary_out:
        write_summary(args.summary_out, results, args.mode)
    if args.failed_nodes_out:
        args.failed_nodes_out.parent.mkdir(parents=True, exist_ok=True)
        args.failed_nodes_out.write_text(
            "\n".join(failed_nodes_all) + ("\n" if failed_nodes_all else ""),
            encoding="utf-8",
        )
    if args.digest_out:
        if failures:
            write_digest(args.digest_out, failures)
        else:
            args.digest_out.unlink(missing_ok=True)

    if failures:
        names = ", ".join(result.check.name for result in failures)
        print(f"\nFAIL: {len(failures)} check(s) failed: {names}")
        return 1
    print(f"\nOK: {len(results)} check(s) passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
