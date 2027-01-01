"""Deterministic, non-blocking checks on the test diff of a factory branch."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Any

TEST_PATH_RE = re.compile(r"(^backend/tests/.*\.py$)|(\.(test|spec)\.(ts|tsx|js|jsx)$)")
REMOVED_ASSERTION_RE = re.compile(
    r"(^\s*assert\b)|(\.assert[A-Za-z_]*\()|(\bassert\()|(\bexpect\()"
)
NEW_SKIP_RE = re.compile(
    r"(@pytest\.mark\.(skip|skipif|xfail)\b)"
    r"|(pytest\.(skip|xfail)\()"
    r"|(@unittest\.skip\b)"
    r"|(\b(test|it|describe)\.(skip|todo)\()"
    r"|(\b(xit|xdescribe|fit|fdescribe)\()"
)


def is_test_file(path: str) -> bool:
    normalized = path.strip().replace("\\", "/")
    return bool(TEST_PATH_RE.search(normalized))


def _git(repo_root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=repo_root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def analyze_test_diff(
    repo_root: Path,
    base_ref: str,
    head_ref: str = "HEAD",
) -> dict[str, list[str]]:
    """Report removed assertions, new skips/xfails and deleted test files."""
    deleted: list[str] = []
    removed_assertions: list[str] = []
    new_skips: list[str] = []
    deleted_proc = _git(
        repo_root, "diff", "--diff-filter=D", "--name-only", f"{base_ref}...{head_ref}"
    )
    if deleted_proc.returncode == 0:
        deleted = [
            path
            for path in (line.strip() for line in deleted_proc.stdout.splitlines())
            if path and is_test_file(path)
        ]
    changed_proc = _git(
        repo_root, "diff", "--name-only", "--diff-filter=ACMR", f"{base_ref}...{head_ref}"
    )
    changed_tests = (
        [
            path
            for path in (line.strip() for line in changed_proc.stdout.splitlines())
            if path and is_test_file(path)
        ]
        if changed_proc.returncode == 0
        else []
    )
    if changed_tests:
        diff = _git(
            repo_root,
            "diff",
            "--unified=0",
            f"{base_ref}...{head_ref}",
            "--",
            *changed_tests,
        )
        current = ""
        for line in diff.stdout.splitlines():
            if line.startswith("+++ b/"):
                current = line[len("+++ b/") :].strip()
                continue
            if line.startswith("---") or line.startswith("+++"):
                continue
            if line.startswith("-"):
                text = line[1:].strip()
                if REMOVED_ASSERTION_RE.search(text):
                    removed_assertions.append(f"{current}: {text}")
            elif line.startswith("+"):
                text = line[1:].strip()
                if NEW_SKIP_RE.search(text):
                    new_skips.append(f"{current}: {text}")
    return {
        "removed_assertions": removed_assertions,
        "new_skips": new_skips,
        "deleted_test_files": deleted,
    }


def format_report(report: dict[str, Any]) -> str:
    removed = list(report.get("removed_assertions") or [])
    skips = list(report.get("new_skips") or [])
    deleted = list(report.get("deleted_test_files") or [])
    if not (removed or skips or deleted):
        return (
            "No test-diff findings: no removed assertions, no new skips/xfails, "
            "no deleted test files."
        )
    lines: list[str] = ["Signals only (non-blocking):", ""]
    if deleted:
        lines.append(f"- Deleted test files ({len(deleted)}):")
        lines.extend(f"  - `{path}`" for path in deleted)
    if removed:
        lines.append(f"- Removed assertion lines ({len(removed)}):")
        lines.extend(f"  - `{item}`" for item in removed)
    if skips:
        lines.append(f"- New skip/xfail markers ({len(skips)}):")
        lines.extend(f"  - `{item}`" for item in skips)
    return "\n".join(lines)
