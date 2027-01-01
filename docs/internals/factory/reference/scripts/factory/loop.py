#!/usr/bin/env python3
"""Orchestrate one factory attempt: agent -> commit/push -> gate -> repair loop.

The factory branch is durable state: commits are pushed after every attempt,
the branch is never deleted on failure, and a later run resumes from it.
Verification runs in two levels: a delta check against the last commit first,
then the adaptive affected gate (full suites only when the mapping escalates).
A red gate produces a digest that is handed back to the agent in the same
OpenCode session (up to MAX_REPAIR attempts).

The branch may not modify the gate scripts (this file included): if it does,
the loop stops and asks for human review instead of trusting the gate.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import List, Optional, Sequence, Union

from scripts.factory import agent as agent_mod
from scripts.factory import gate as gate_mod
from scripts.factory import git, metrics
from scripts.factory.agent import (  # noqa: F401
    AgentResult,
    _short,
    format_event_for_log,
    parse_events,
)
from scripts.factory.config import CONFIG
from scripts.factory.errors import LoopError
from scripts.factory.gate import GateOutcome
from scripts.factory.git import (  # noqa: F401
    WIP_TRAILER,
    build_agent_env,
    build_command_env,
    git_auth_env,
    has_wip_trailer,
)

MODEL = agent_mod.MODEL
AGENT = agent_mod.AGENT
_run = git.run


class FactoryLoop:
    """One factory run (fresh, resume, repair, needs-info continuation)."""

    def __init__(
        self,
        repo_root: Path,
        factory_dir: Path,
        issue_number: str,
        base_ref: str = "main",
        branch: str = "",
        max_repairs: int = 2,
        resume_needs_info: bool = False,
        initial_timeout: Optional[int] = None,
        repair_timeout: Optional[int] = None,
        opencode_bin: Optional[Union[str, Sequence[str]]] = None,
        codegraph_warmup: Optional[bool] = None,
        push_enabled: bool = True,
    ) -> None:
        self.repo_root = repo_root.resolve()
        self.factory_dir = factory_dir
        self.issue_number = issue_number
        self.base_ref = base_ref
        self.branch = branch or f"factory/issue-{issue_number}"
        self.max_repairs = max_repairs
        self.resume_needs_info = resume_needs_info
        self.initial_timeout = (
            CONFIG.initial_timeout_seconds if initial_timeout is None else initial_timeout
        )
        self.repair_timeout = (
            CONFIG.repair_timeout_seconds if repair_timeout is None else repair_timeout
        )
        raw_bin: Union[str, Sequence[str], None] = opencode_bin
        if isinstance(raw_bin, (list, tuple)):
            self.opencode_bin: List[str] = [str(part) for part in raw_bin]
        else:
            self.opencode_bin = [raw_bin or shutil.which("opencode") or "opencode"]
        self.attempts_dir = self.factory_dir / "attempts"
        self.latest_digest = self.factory_dir / "verify-failure.md"
        self.latest_failed_nodes = self.factory_dir / "failed-nodes.txt"
        self.session_id: Optional[str] = None
        self.attempt_no = 0
        self.history: List[str] = []
        self.codegraph_enabled = os.environ.get(
            "FACTORY_CODEGRAPH_ENABLED", "true"
        ).strip().lower() not in {"0", "false", "no", "off"}
        self.codegraph_warmup_enabled = (
            codegraph_warmup
            if codegraph_warmup is not None
            else os.environ.get("FACTORY_CODEGRAPH_WARMUP", "0") == "1"
        ) and self.codegraph_enabled
        self._warmup_done = False
        self.codegraph_context = ""
        self.issue_file = self.factory_dir / "issue.md"
        self.issue_body_file = self.factory_dir / "issue-body.md"
        self.issue_spec_file = self.factory_dir / "issue-spec.md"
        self.acceptance_file = self.factory_dir / "acceptance.md"
        self.needs_info_file = self.factory_dir / "needs-info.md"
        self.summary_file = self.factory_dir / "agent-summary.md"
        self.verification_file = self.factory_dir / "verification.md"
        self.failure_summary_file = self.factory_dir / "failure-summary.md"
        self._conflict_files: List[str] = []
        self._continue_reason = ""
        self.push_enabled = push_enabled
        self._wip_saved = False
        self.result_file = self.factory_dir / "result.json"
        self._agent_seconds = 0.0
        self._gate_seconds = 0.0
        self._repairs = 0
        self._tokens: Optional[dict[str, int]] = None
        self._cost_usd: Optional[float] = None
        self._usage_reported = False

    # ------------------------------------------------------------------ git

    def _git(self, *args: str, check: bool = False) -> subprocess.CompletedProcess[str]:
        return _run(["git", *args], self.repo_root, check=check, env=git_auth_env())

    def _head(self) -> str:
        return git.head(self)

    def _is_dirty(self) -> bool:
        return git.is_dirty(self)

    def _commits_ahead(self) -> int:
        return git.commits_ahead(self)

    def _merge_in_progress(self) -> bool:
        return git.merge_in_progress(self)

    def _head_is_wip(self) -> bool:
        return git.head_is_wip(self)

    def _load_codegraph_context(self) -> None:
        if self.codegraph_enabled:
            agent_mod.load_codegraph_context(self)

    def _warmup_codegraph(self) -> None:
        if self.codegraph_enabled:
            agent_mod.warmup_codegraph(self)

    def _sync_codegraph(self) -> None:
        if self.codegraph_enabled:
            agent_mod.sync_codegraph(self)

    def _protected_changes(self) -> List[str]:
        return git.protected_changes(self._git, self.base_ref)

    def _assert_protected_untouched(self) -> None:
        git.assert_protected_untouched(self)

    def _push_branch(self) -> None:
        git.push_branch(self)

    def _commit_remaining(self, message: str) -> None:
        git.commit_remaining(self, message)

    def _save_wip(self, prev_head: str) -> None:
        git.save_wip(self, prev_head)

    def _sync_with_base_before_push(self) -> None:
        git.sync_with_base_before_push(self)

    def _push_after_sync(self) -> None:
        git.push_after_sync(self)

    def _merge_main(self) -> str:
        return git.merge_main(self)

    def _has_conflict_leftovers(self) -> bool:
        return git.has_conflict_leftovers(self)

    def _abort_merge(self) -> None:
        git.abort_merge(self)

    def resolve_in_progress_conflict(self) -> None:
        """Resolve an in-progress merge conflict with one agent attempt.

        Assumes a conflicted merge is already in progress in ``repo_root`` (the
        batch scheduler leaves the merge in place after a failed ``git merge``).
        The agent resolves the conflicts and the merge is committed locally;
        the caller is responsible for pushing. On failure the merge is aborted
        and ``LoopError`` is raised, preserving the branch at its pre-merge
        state for manual resolution or a later restart.
        """
        self.attempt_no += 1
        result = self._invoke_agent("conflict", self.attempt_no)
        if not result.ok:
            detail = "; ".join(result.errors) or "opencode exited non-zero"
            self._abort_merge()
            raise LoopError(f"Agent run failed (conflict): {detail}")
        if self._has_conflict_leftovers():
            self._abort_merge()
            raise LoopError(
                "Conflict markers remained after the conflict-resolution attempt; "
                "merge aborted, branch preserved for manual resolution or restart."
            )
        self._commit_remaining(
            f"chore(factory): resolve conflicts for issue #{self.issue_number} "
            f"(attempt {self.attempt_no})"
        )
        if self._merge_in_progress():
            self._abort_merge()
            raise LoopError("Merge did not complete; aborted and kept the branch.")
        self._assert_protected_untouched()

    # ---------------------------------------------------------------- agent

    def _needs_info_present(self) -> bool:
        return self.needs_info_file.exists() and self.needs_info_file.stat().st_size > 0

    def _prompt_for(self, kind: str, digest_path: Optional[Path]) -> str:
        return agent_mod.build_prompt(
            kind,
            issue_number=self.issue_number,
            acceptance_file=self.acceptance_file,
            base_ref=self.base_ref,
            codegraph_context=self.codegraph_context,
            digest_path=digest_path,
            continue_reason=self._continue_reason,
            codegraph_enabled=self.codegraph_enabled,
        )

    def _invoke_agent(
        self,
        kind: str,
        attempt_no: int,
        digest_path: Optional[Path] = None,
    ) -> AgentResult:
        return agent_mod.invoke_agent(self, kind, attempt_no, digest_path)

    # ---------------------------------------------------------------- gates

    def _write_result_check_digest(self, command: str, output: str) -> None:
        gate_mod.write_result_check_digest(self, command, output)

    def _run_result_check(self) -> tuple[bool, str, str]:
        return gate_mod.run_result_check(self)

    def _evaluate_gates(
        self,
        attempt_no: int,
        *,
        delta_from: Optional[str],
        previous_failed_nodes: Optional[Path],
    ) -> GateOutcome:
        started = time.monotonic()
        try:
            return gate_mod.evaluate_gates(
                self,
                attempt_no,
                delta_from=delta_from,
                previous_failed_nodes=previous_failed_nodes,
            )
        finally:
            self._gate_seconds += time.monotonic() - started

    # ----------------------------------------------------------- lifecycle

    def _write_result(self, status: str, message: str = "") -> None:
        self.factory_dir.mkdir(parents=True, exist_ok=True)
        payload = metrics.build_result(
            status=status,
            issue=self.issue_number,
            branch=self.branch,
            message=message,
            setup_seconds=metrics.read_setup_seconds(self.factory_dir),
            agent_seconds=self._agent_seconds,
            gate_seconds=self._gate_seconds,
            repairs=self._repairs,
            attempts=self.attempt_no,
            tokens=self._tokens,
            cost_usd=self._cost_usd,
        )
        self.result_file.write_text(
            json.dumps(payload, ensure_ascii=False) + "\n", encoding="utf-8"
        )

    def _handle_needs_info(self) -> int:
        self._abort_merge()
        self._push_after_sync()
        self._write_result("needs-info")
        print(
            "Agent requested more information; stopping without opening a PR. "
            f"Questions: {self.needs_info_file}"
        )
        return 0

    def _fail(self, message: str, outcome: Optional[GateOutcome] = None) -> int:
        print(f"::error::{message}", file=sys.stderr)
        lines = [message]
        if outcome is not None and outcome.summary_path.exists():
            lines.append("")
            lines.append(outcome.summary_path.read_text(encoding="utf-8").strip())
        if self.latest_digest.exists():
            lines.append("")
            lines.append(self.latest_digest.read_text(encoding="utf-8")[:5000].strip())
        self.failure_summary_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
        self._write_result("wip" if self._wip_saved else "failed", message)
        return 1

    def _record_success(self, attempt_no: int, kind: str, outcome: GateOutcome) -> int:
        self.history.append(f"- Attempt {attempt_no} ({kind}): passed")
        checks = outcome.summary_path.read_text(encoding="utf-8").strip()
        body = (
            f"Attempt history ({self.attempt_no} attempt(s), max {self.max_repairs} repair round(s)):\n"
            + "\n".join(self.history)
            + "\n\nFinal checks:\n"
            + checks
            + "\n"
        )
        self.verification_file.write_text(body, encoding="utf-8")
        self._write_result("green")
        print(f"\nFactory verification passed after {self.attempt_no} attempt(s).")
        return 0

    def _record_failure(self, attempt_no: int, kind: str, outcome: GateOutcome) -> None:
        self.history.append(f"- Attempt {attempt_no} ({kind}): failed at {outcome.phase} gate")

    def _run_initial_agent(self, kind: str) -> tuple[int, Optional[GateOutcome]]:
        self.attempt_no += 1
        prev_head = self._head()
        result = self._invoke_agent(kind, self.attempt_no)
        if not result.ok:
            try:
                self._save_wip(prev_head)
            except Exception as exc:
                print(f"warning: could not save WIP: {exc}", file=sys.stderr, flush=True)
            detail = "; ".join(result.errors) or "opencode exited non-zero"
            return self._fail(f"Agent run failed ({kind}): {detail}"), None
        if self._needs_info_present():
            return self._handle_needs_info(), None
        if kind == "conflict" and self._has_conflict_leftovers():
            self._abort_merge()
            return (
                self._fail(
                    "Conflict markers remained after the conflict-resolution attempt; "
                    "merge aborted, branch preserved for manual resolution or restart."
                ),
                None,
            )
        self._commit_remaining(
            f"chore(factory): {'resolve conflicts for' if kind == 'conflict' else 'implement'} "
            f"issue #{self.issue_number} (attempt {self.attempt_no})"
        )
        if self._merge_in_progress():
            self._abort_merge()
            return self._fail("Merge did not complete; aborted and kept the branch."), None
        if self._commits_ahead() == 0:
            return self._fail(f"OpenCode produced no commits for issue #{self.issue_number}"), None
        self._assert_protected_untouched()
        self._push_after_sync()
        # The first agent attempt runs the adaptive affected gate directly:
        # a delta from main would just be the whole change set anyway. Delta is
        # reserved for repair rounds (incremental: prior failures + new diff).
        outcome = self._evaluate_gates(self.attempt_no, delta_from=None, previous_failed_nodes=None)
        return 0, outcome

    def _node_ids_for_previous(self, outcome: GateOutcome) -> Optional[Path]:
        return outcome.failed_nodes_path if outcome.failed_nodes_path.exists() else None

    def _run_continue(self, reason: str) -> int:
        self._continue_reason = reason
        code, outcome = self._run_initial_agent("continue")
        if outcome is None:
            return code
        if outcome.ok:
            return self._record_success(self.attempt_no, "continue", outcome)
        return self._repair_loop(outcome, "continue")

    def _repair_loop(
        self, failure: GateOutcome, last_kind: str, *, then_continue: bool = False
    ) -> int:
        self._record_failure(self.attempt_no, last_kind, failure)
        repairs_left = self.max_repairs
        while repairs_left > 0:
            repairs_left -= 1
            self.attempt_no += 1
            self._repairs += 1
            prev_head = self._head()
            acceptance_before = (
                self.acceptance_file.read_bytes() if self.acceptance_file.exists() else b""
            )
            print(
                f"\n=== Repair round: attempt {self.attempt_no} "
                f"({repairs_left} left after this) ===",
                flush=True,
            )
            result = self._invoke_agent("repair", self.attempt_no, digest_path=failure.digest_path)
            if not result.ok:
                try:
                    self._save_wip(prev_head)
                except Exception as exc:
                    print(
                        f"warning: could not save WIP: {exc}",
                        file=sys.stderr,
                        flush=True,
                    )
                detail = "; ".join(result.errors) or "opencode exited non-zero"
                return self._fail(f"Repair agent run failed: {detail}", failure)
            if self._needs_info_present():
                return self._handle_needs_info()
            acceptance_after = (
                self.acceptance_file.read_bytes() if self.acceptance_file.exists() else b""
            )
            dirty = self._is_dirty()
            if self._head() == prev_head and not dirty and acceptance_after == acceptance_before:
                return self._fail(
                    "Repair attempt produced no changes while verification is still failing; "
                    "stopping to avoid a spin loop. Branch preserved for resume.",
                    failure,
                )
            self._commit_remaining(
                f"chore(factory): repair issue #{self.issue_number} verification "
                f"(attempt {self.attempt_no})"
            )
            if self._commits_ahead() == 0:
                return self._fail("Repair attempt produced no commits.", failure)
            self._assert_protected_untouched()
            self._push_after_sync()
            outcome = self._evaluate_gates(
                self.attempt_no,
                delta_from=prev_head,
                previous_failed_nodes=self._node_ids_for_previous(failure),
            )
            if outcome.ok:
                if then_continue:
                    self.history.append(f"- Attempt {self.attempt_no} (repair): passed")
                    return self._run_continue("wip")
                return self._record_success(self.attempt_no, "repair", outcome)
            self._record_failure(self.attempt_no, "repair", outcome)
            failure = outcome
        return self._fail(
            f"Verification still failing after {self.max_repairs} repair round(s). "
            "Branch preserved; re-apply the factory label to resume.",
            failure,
        )

    def run(self) -> int:
        try:
            self.attempts_dir.mkdir(parents=True, exist_ok=True)
            self._load_codegraph_context()
            self._assert_protected_untouched()
            was_wip = self._head_is_wip()
            merge_state = self._merge_main()

            if merge_state == "conflict":
                code, outcome = self._run_initial_agent("conflict")
                if outcome is None:
                    return code
                if outcome.ok:
                    if was_wip:
                        self.history.append(
                            f"- Attempt {self.attempt_no} (conflict): passed"
                        )
                        return self._run_continue("wip")
                    return self._record_success(self.attempt_no, "conflict", outcome)
                if was_wip:
                    return self._repair_loop(outcome, "conflict", then_continue=True)
                return self._repair_loop(outcome, "conflict")

            if self.resume_needs_info:
                causes = ["needs-info"]
                if was_wip:
                    causes.append("wip")
                return self._run_continue("+".join(causes))

            if self._commits_ahead() > 0:
                if was_wip:
                    # Interrupted attempt: complete the partial work instead of
                    # trusting a possibly green gate on half-finished code.
                    return self._run_continue("wip")
                # Resume after a failed run: evaluate the current branch first; if
                # it is already green, open the PR without another agent call.
                self.attempt_no += 1
                outcome = self._evaluate_gates(
                    self.attempt_no, delta_from=None, previous_failed_nodes=None
                )
                if outcome.ok:
                    return self._record_success(self.attempt_no, "resume", outcome)
                return self._repair_loop(outcome, "resume")

            code, outcome = self._run_initial_agent("implement")
            if outcome is None:
                return code
            if outcome.ok:
                return self._record_success(self.attempt_no, "implement", outcome)
            return self._repair_loop(outcome, "implement")
        except LoopError as exc:
            return self._fail(str(exc))
        except subprocess.TimeoutExpired as exc:
            return self._fail(f"Command timed out: {exc}")


def _configure_streams() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            with contextlib.suppress(ValueError, OSError):
                reconfigure(encoding="utf-8", errors="replace")


def main(argv: Optional[Sequence[str]] = None) -> int:
    _configure_streams()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--issue-number", required=True)
    parser.add_argument("--base-ref", default="main")
    parser.add_argument("--branch", default="")
    parser.add_argument("--factory-dir", type=Path, default=Path("/tmp/factory"))
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    parser.add_argument(
        "--max-repairs",
        type=int,
        default=CONFIG.max_repairs,
    )
    parser.add_argument("--resume-needs-info", action="store_true")
    parser.add_argument(
        "--no-push",
        action="store_true",
        help="commit locally only; the publish job pushes the bundle",
    )
    parser.add_argument(
        "--initial-timeout",
        type=int,
        default=CONFIG.initial_timeout_seconds,
        help="initial agent attempt timeout in seconds",
    )
    parser.add_argument(
        "--repair-timeout",
        type=int,
        default=CONFIG.repair_timeout_seconds,
        help="repair agent attempt timeout in seconds",
    )
    args = parser.parse_args(argv)

    loop = FactoryLoop(
        repo_root=args.repo_root,
        factory_dir=args.factory_dir,
        issue_number=args.issue_number,
        base_ref=args.base_ref,
        branch=args.branch,
        max_repairs=args.max_repairs,
        resume_needs_info=args.resume_needs_info,
        initial_timeout=args.initial_timeout,
        repair_timeout=args.repair_timeout,
        push_enabled=not args.no_push,
    )
    return loop.run()


if __name__ == "__main__":
    sys.exit(main())
