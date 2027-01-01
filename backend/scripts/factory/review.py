"""Read-only review job helpers: prepare issue/diff input and run the review agent."""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Optional, Sequence

from scripts.factory import agent as agent_mod
from scripts.factory import git, github
from scripts.factory.config import CONFIG
from scripts.factory.errors import PublishError
from scripts.factory.git import validate_bundle

PROMPTS_DIR = Path(__file__).with_name("prompts")
MAX_DIFF_CHARS = 200000


def prepare_review_inputs(
    *,
    kind: str,
    repo_root: Path,
    artifact_dir: Path,
    base_ref: str,
    branch: str,
    issue_number: int,
    out_dir: Path,
) -> str:
    """Write issue.md and diff.patch; returns the reviewed commit SHA."""
    out_dir.mkdir(parents=True, exist_ok=True)
    base = git.git_cmd(repo_root, "rev-parse", f"origin/{base_ref}", check=True).stdout.strip()
    del base
    if kind == "epic":
        fetch = git.git_cmd(
            repo_root,
            "fetch",
            "origin",
            f"+refs/heads/{branch}:refs/remotes/origin/{branch}",
        )
        if fetch.returncode != 0:
            raise PublishError(f"Could not fetch origin/{branch}: {fetch.stderr.strip()}")
        head = git.git_cmd(
            repo_root, "rev-parse", f"origin/{branch}", check=True
        ).stdout.strip()
    else:
        bundle = artifact_dir / "branch.bundle"
        head = validate_bundle(
            repo_root,
            bundle,
            expected_branch=branch,
            deny_base_ref=f"origin/{base_ref}",
        )
    diff = git.git_cmd(
        repo_root,
        "diff",
        f"origin/{base_ref}...{head}",
        auth=False,
    )
    if diff.returncode != 0:
        raise PublishError(f"Could not compute review diff: {diff.stderr.strip()}")
    text = diff.stdout
    if len(text) > MAX_DIFF_CHARS:
        text = text[:MAX_DIFF_CHARS].rstrip() + "\n... (diff truncated)\n"
    (out_dir / "diff.patch").write_text(text, encoding="utf-8")
    github.prepare_issue_context(issue_number, out_dir, github.GitHub(repo_root))
    return head


def run_review_agent(
    *,
    repo_root: Path,
    out_dir: Path,
    opencode_bin: Optional[str] = None,
) -> str:
    """Invoke the read-only review agent on issue.md + diff.patch and save report."""
    prompt = (PROMPTS_DIR / "review.md").read_text(encoding="utf-8").strip()
    binary = opencode_bin or shutil.which("opencode") or "opencode"
    cmd = [
        binary,
        "run",
        "--standalone",
        "--auto",
        "--agent",
        "factory-review",
        "--model",
        CONFIG.model,
        "--format",
        "json",
        "--archived",
        "--file",
        str(out_dir / "issue.md"),
        "--file",
        str(out_dir / "diff.patch"),
        prompt,
    ]
    events_path = out_dir / "events.jsonl"
    stderr_path = out_dir / "opencode.log"
    with (
        events_path.open("w", encoding="utf-8") as events_handle,
        stderr_path.open("w", encoding="utf-8") as log_handle,
    ):
        try:
            proc = subprocess.run(
                cmd,
                cwd=repo_root,
                stdout=events_handle,
                stderr=log_handle,
                timeout=CONFIG.review_timeout_seconds,
                env=git.build_agent_env(),
            )
            status = proc.returncode
        except subprocess.TimeoutExpired:
            status = -1
    errors, _session, summary = agent_mod.parse_events(events_path)
    if status != 0 or errors or not summary.strip():
        detail = "; ".join(errors) or f"opencode exited {status}"
        print(f"::error::Review agent failed: {detail}", file=sys.stderr)
        return ""
    report = summary.strip() + "\n"
    (out_dir / "review.md").write_text(report, encoding="utf-8")
    print(report)
    return report


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    prep = sub.add_parser("prepare")
    prep.add_argument("--kind", choices=["issue", "child", "epic"], required=True)
    prep.add_argument("--repo-root", type=Path, default=Path.cwd())
    prep.add_argument("--artifact-dir", type=Path, required=True)
    prep.add_argument("--base-ref", default="main")
    prep.add_argument("--branch", required=True)
    prep.add_argument("--issue-number", type=int, required=True)
    prep.add_argument("--out-dir", type=Path, required=True)
    run = sub.add_parser("run")
    run.add_argument("--repo-root", type=Path, default=Path.cwd())
    run.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.command == "prepare":
        try:
            prepare_review_inputs(
                kind=args.kind,
                repo_root=args.repo_root.resolve(),
                artifact_dir=args.artifact_dir,
                base_ref=args.base_ref,
                branch=args.branch,
                issue_number=args.issue_number,
                out_dir=args.out_dir,
            )
        except PublishError as exc:
            print(f"::error::{exc}", file=sys.stderr)
            return 1
        return 0
    report = run_review_agent(repo_root=args.repo_root.resolve(), out_dir=args.out_dir)
    return 0 if report else 1


if __name__ == "__main__":
    raise SystemExit(main())
