"""Verification gate evaluation and repair digests for the factory loop."""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

from scripts.factory import git
from scripts.factory.config import CONFIG


@dataclass
class GateOutcome:
    ok: bool
    digest_path: Path
    failed_nodes_path: Path
    summary_path: Path
    phase: str


def write_result_check_digest(loop: object, command: str, output: str) -> None:
    latest = loop.latest_digest  # type: ignore[attr-defined]
    latest.parent.mkdir(parents=True, exist_ok=True)
    latest.write_text(
        "# Verification failure\n\n"
        "## Failed check: Factory result check (plan update and acceptance)\n\n"
        f"Command: `{command}`\n\n"
        f"```\n{output[-6000:]}\n```\n",
        encoding="utf-8",
    )


def run_result_check(loop: object) -> tuple[bool, str, str]:
    command = [
        sys.executable,
        "backend/scripts/factory_result_check.py",
        "--issue-body",
        str(loop.issue_body_file),  # type: ignore[attr-defined]
        "--issue-spec",
        str(loop.issue_spec_file),  # type: ignore[attr-defined]
        "--acceptance",
        str(loop.acceptance_file),  # type: ignore[attr-defined]
        "--base-ref",
        loop.base_ref,  # type: ignore[attr-defined]
    ]
    proc = git.run(
        command,
        loop.repo_root,  # type: ignore[attr-defined]
        timeout=120,
        env=git.build_command_env(),
    )
    output = (proc.stdout or "") + (proc.stderr or "")
    print(f"\n=== Factory result check ===\n{output}", flush=True)
    text = " ".join(str(part) for part in command)
    return proc.returncode == 0, output, text


def evaluate_gates(
    loop: object,
    attempt_no: int,
    *,
    delta_from: Optional[str],
    previous_failed_nodes: Optional[Path],
) -> GateOutcome:
    attempt_dir = loop.attempts_dir / f"{attempt_no:02d}-gate"  # type: ignore[attr-defined]
    attempt_dir.mkdir(parents=True, exist_ok=True)
    summary_path = attempt_dir / "summary.md"
    failed_nodes_path = attempt_dir / "failed-nodes.txt"
    summary_lines: List[str] = []

    result_ok, result_output, result_command = run_result_check(loop)
    if result_ok:
        summary_lines.append(
            f"- Factory result check (plan + acceptance): passed — `{result_command}`"
        )
    else:
        summary_lines.append(
            f"- Factory result check (plan + acceptance): failed — `{result_command}`"
        )
        write_result_check_digest(loop, result_command, result_output)
        failed_nodes_path.write_text("", encoding="utf-8")
        summary_path.write_text("\n".join(summary_lines) + "\n", encoding="utf-8")
        return GateOutcome(False, loop.latest_digest, failed_nodes_path, summary_path, "result")  # type: ignore[attr-defined]

    verify_script = str(loop.repo_root / "backend" / "scripts" / "verify.py")  # type: ignore[attr-defined]
    phases: List[tuple[str, Optional[str]]] = []
    if delta_from:
        phases.append(("delta", delta_from))
    # Adaptive gate: affected selection escalates to the full suites only
    # when the mapping says the change is structurally global.
    phases.append(("affected", None))

    for phase, delta_ref in phases:
        verify_summary = attempt_dir / f"verify-{phase}-summary.md"
        verify_mode = "delta" if phase == "delta" else "affected"
        cmd = [
            sys.executable,
            verify_script,
            "--mode",
            verify_mode,
            "--component",
            "all",
            "--digest-out",
            str(loop.latest_digest),  # type: ignore[attr-defined]
            "--failed-nodes-out",
            str(failed_nodes_path),
            "--summary-out",
            str(verify_summary),
            "--log-dir",
            str(attempt_dir / f"verify-{phase}"),
        ]
        if phase == "delta":
            cmd += ["--from", str(delta_ref), "--to", "HEAD"]
            if (
                previous_failed_nodes is not None
                and previous_failed_nodes.exists()
                and previous_failed_nodes.stat().st_size > 0
            ):
                cmd += ["--failed-nodes", str(previous_failed_nodes)]
        else:
            cmd += ["--base", f"origin/{loop.base_ref}"]  # type: ignore[attr-defined]
        print(f"\n=== Gate: {phase} (attempt {attempt_no}) ===", flush=True)
        proc = git.run(
            cmd,
            loop.repo_root,  # type: ignore[attr-defined]
            timeout=CONFIG.gate_timeout_seconds,
            env=git.build_command_env(),
        )
        if proc.stdout:
            print(proc.stdout, end="" if proc.stdout.endswith("\n") else "\n", flush=True)
        if proc.stderr:
            print(proc.stderr, end="" if proc.stderr.endswith("\n") else "\n", flush=True)
        summary_from_verify = (
            verify_summary.read_text(encoding="utf-8") if verify_summary.exists() else ""
        )
        if proc.returncode != 0:
            summary_path.write_text(
                "\n".join(summary_lines) + "\n" + summary_from_verify,
                encoding="utf-8",
            )
            return GateOutcome(
                False, loop.latest_digest, failed_nodes_path, summary_path, phase  # type: ignore[attr-defined]
            )
        if phase == "affected":
            summary_lines.extend(
                line for line in summary_from_verify.splitlines() if line.strip()
            )

    summary_path.write_text("\n".join(summary_lines) + "\n", encoding="utf-8")
    return GateOutcome(True, loop.latest_digest, failed_nodes_path, summary_path, "passed")  # type: ignore[attr-defined]
