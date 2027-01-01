#!/usr/bin/env python3
"""Orchestrate one factory attempt: agent -> commit/push -> gate -> repair loop.

The factory branch is durable state: commits are pushed after every attempt,
the branch is never deleted on failure, and a later run resumes from it.
Verification runs in two levels: a delta check against the last commit first,
then the authoritative full gate. A red gate produces a digest that is handed
back to the agent in the same OpenCode session (up to MAX_REPAIR attempts).

The branch may not modify the gate scripts (this file included): if it does,
the loop stops and asks for human review instead of trusting the gate.
"""

from __future__ import annotations

import argparse
import base64
import contextlib
import json
import os
import shutil
import subprocess
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, List, Optional, Sequence, Union

try:
    from scripts import codegraph_warmup, factory_policy
except ImportError:
    import codegraph_warmup  # type: ignore[no-redef]
    import factory_policy  # type: ignore[no-redef]

MODEL = "opencode-go/deepseek-v4.1-flash"
AGENT = "factory"
WIP_TRAILER = "Factory-State: wip"


def has_wip_trailer(message: str) -> bool:
    """True when a commit message carries the factory WIP trailer."""
    return any(line.strip() == WIP_TRAILER for line in message.splitlines())

AGENT_ENV_PASSTHROUGH = "FACTORY_AGENT_ENV_ALLOWLIST"
GIT_TOKEN_ENV = "FACTORY_GIT_TOKEN"
GIT_HOST_ENV = "FACTORY_GIT_HOST"
AGENT_ENV_SAFE = frozenset(
    {
        "PATH",
        "HOME",
        "USERPROFILE",
        "HOMEDRIVE",
        "HOMEPATH",
        "SYSTEMROOT",
        "WINDIR",
        "COMSPEC",
        "PATHEXT",
        "TMP",
        "TEMP",
        "TMPDIR",
        "LANG",
        "LC_ALL",
        "LC_CTYPE",
        "SHELL",
        "TERM",
        "XDG_CONFIG_HOME",
        "XDG_DATA_HOME",
        "XDG_CACHE_HOME",
        "XDG_STATE_HOME",
        "APPDATA",
        "LOCALAPPDATA",
        "PROGRAMDATA",
        "PROGRAMFILES",
        "SSL_CERT_FILE",
        "SSL_CERT_DIR",
        "NODE_EXTRA_CA_CERTS",
    }
)
AGENT_ENV_RUNTIME_AUTH = frozenset({"OPENCODE_API_KEY"})
_AGENT_ENV_DENIED_PREFIXES = (
    "GH_",
    "GITHUB_",
    "ACTIONS_",
    "FACTORY_",
    "GIT_CONFIG",
    "GIT_ASKPASS",
    "GIT_SSH_COMMAND",
)
_AGENT_ENV_DENIED_FRAGMENTS = (
    "TOKEN",
    "SECRET",
    "PASSWORD",
    "PRIVATE_KEY",
    "API_KEY",
    "CREDENTIAL",
)


def _agent_env_name_forbidden(name: str) -> bool:
    upper = name.upper()
    if upper in AGENT_ENV_RUNTIME_AUTH:
        return False
    if upper.startswith(_AGENT_ENV_DENIED_PREFIXES):
        return True
    return any(fragment in upper for fragment in _AGENT_ENV_DENIED_FRAGMENTS)


def _extra_env_names(source: dict[str, str]) -> set[str]:
    extra: set[str] = set()
    for raw in source.get(AGENT_ENV_PASSTHROUGH, "").split(","):
        name = raw.strip()
        if not name or _agent_env_name_forbidden(name):
            continue
        extra.add(name)
    return extra


def _sanitized_env(source: dict[str, str], *, include_runtime_auth: bool) -> dict[str, str]:
    allowed = set(AGENT_ENV_SAFE) | _extra_env_names(source)
    if include_runtime_auth:
        allowed |= AGENT_ENV_RUNTIME_AUTH
    return {name: source[name] for name in sorted(allowed) if name in source}


def build_agent_env(environ: Optional[dict[str, str]] = None) -> dict[str, str]:
    source = dict(os.environ if environ is None else environ)
    return _sanitized_env(source, include_runtime_auth=True)


def build_command_env(environ: Optional[dict[str, str]] = None) -> dict[str, str]:
    source = dict(os.environ if environ is None else environ)
    return _sanitized_env(source, include_runtime_auth=False)


def git_auth_env(environ: Optional[dict[str, str]] = None) -> dict[str, str]:
    """Return a git subprocess env with a non-persistent auth header from env."""
    env = dict(os.environ if environ is None else environ)
    token = env.get(GIT_TOKEN_ENV)
    if not token:
        return env
    host = (env.get(GIT_HOST_ENV) or "github.com").strip() or "github.com"
    basic = base64.b64encode(f"x-access-token:{token}".encode()).decode("ascii")
    try:
        count = int(env.get("GIT_CONFIG_COUNT", "0") or "0")
    except ValueError:
        count = 0
    env[f"GIT_CONFIG_KEY_{count}"] = f"http.https://{host}/.extraheader"
    env[f"GIT_CONFIG_VALUE_{count}"] = f"AUTHORIZATION: basic {basic}"
    env["GIT_CONFIG_COUNT"] = str(count + 1)
    env["GIT_TERMINAL_PROMPT"] = "0"
    return env


class LoopError(RuntimeError):
    """Fatal factory error that must stop the run without a repair attempt."""


@dataclass
class AgentResult:
    ok: bool
    session_id: Optional[str]
    summary: str
    errors: List[str]
    timed_out: bool = False


@dataclass
class GateOutcome:
    ok: bool
    digest_path: Path
    failed_nodes_path: Path
    summary_path: Path
    phase: str


def _run(
    cmd: Sequence[str],
    cwd: Path,
    *,
    timeout: Optional[int] = None,
    check: bool = False,
    env: Optional[dict[str, str]] = None,
) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        [str(part) for part in cmd],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    if check and result.returncode != 0:
        raise LoopError(
            f"Command failed ({result.returncode}): {' '.join(str(p) for p in cmd)}\n"
            f"{result.stdout}{result.stderr}"
        )
    return result


def _find_session_id(value: Any) -> Optional[str]:
    if isinstance(value, dict):
        for key in ("sessionID", "session_id", "sessionId"):
            candidate = value.get(key)
            if isinstance(candidate, str) and candidate:
                return candidate
        for nested in value.values():
            found = _find_session_id(nested)
            if found:
                return found
    elif isinstance(value, list):
        for nested in value:
            found = _find_session_id(nested)
            if found:
                return found
    return None


def _short(text: object, limit: int = 300) -> str:
    value = str(text or "").replace("\r", " ").replace("\n", " ").strip()
    return value if len(value) <= limit else value[: limit - 1] + "…"


def _part_summary(part: object) -> tuple[str, str]:
    """Best-effort (tool name, short detail) extraction from an event part."""
    if not isinstance(part, dict):
        return "", ""
    state = part.get("state") if isinstance(part.get("state"), dict) else {}
    payload = state.get("input") or part.get("input") or {}
    if not isinstance(payload, dict):
        payload = {}
    name = (
        part.get("tool")
        or part.get("name")
        or part.get("tool_name")
        or (state.get("title") if isinstance(state, dict) else None)
        or "tool"
    )
    detail = (
        payload.get("command")
        or payload.get("cmd")
        or payload.get("filePath")
        or payload.get("file_path")
        or payload.get("path")
        or payload.get("pattern")
        or payload.get("query")
        or payload.get("code")
        or payload.get("script")
        or payload.get("args")
        or part.get("command")
        or part.get("code")
        or part.get("title")
        or state.get("title")
        or ""
    )
    if not detail and payload:
        detail = json.dumps(payload, ensure_ascii=False)
    return _short(name, 80), _short(detail, 300)


def format_event_for_log(event: dict[str, object]) -> str:
    """Render one OpenCode JSON event as a readable live-log line."""
    event_type = event.get("type")
    part = event.get("part") if isinstance(event.get("part"), dict) else {}
    if event_type == "text":
        text = part.get("text") if isinstance(part, dict) else None
        if isinstance(text, str) and text.strip():
            lines = [line for line in text.strip().splitlines() if line.strip()]
            return "\n".join(f"[agent] {line}" for line in lines)
        return ""
    if event_type in ("tool_use", "tool"):
        name, detail = _part_summary(part)
        suffix = f": {detail}" if detail else ""
        return f"[tool] {name}{suffix}"
    if event_type == "error":
        return f"[error] {_short(event.get('error') or part or event, 500)}"
    return ""


def parse_events(events_path: Path) -> tuple[List[str], Optional[str], str]:
    """Parse an OpenCode JSONL stream into (errors, session_id, summary)."""
    errors: List[str] = []
    texts: List[tuple[int, str]] = []
    last_tool = -1
    session_id: Optional[str] = None
    if not events_path.exists():
        return ["events file missing"], None, ""

    for index, line in enumerate(
        events_path.read_text(encoding="utf-8", errors="replace").splitlines()
    ):
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if session_id is None:
            session_id = _find_session_id(event)
        event_type = event.get("type")
        if event_type == "error":
            errors.append(str(event.get("error") or event.get("part") or event))
        elif event_type == "tool_use":
            last_tool = index
        elif event_type == "text":
            part = event.get("part") or {}
            text = part.get("text") if isinstance(part, dict) else None
            if isinstance(text, str) and text.strip():
                texts.append((index, text.strip()))

    final_texts = [text for index, text in texts if index > last_tool]
    if not final_texts and texts:
        final_texts = [texts[-1][1]]
    summary = "\n\n".join(final_texts).strip()
    return errors, session_id, summary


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
        initial_timeout: int = 1500,
        repair_timeout: int = 900,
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
        self.initial_timeout = initial_timeout
        self.repair_timeout = repair_timeout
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
        self.codegraph_warmup_enabled = (
            codegraph_warmup
            if codegraph_warmup is not None
            else os.environ.get("FACTORY_CODEGRAPH_WARMUP", "0") == "1"
        )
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

    # ------------------------------------------------------------------ git

    def _git(self, *args: str, check: bool = False) -> subprocess.CompletedProcess[str]:
        return _run(["git", *args], self.repo_root, check=check, env=git_auth_env())

    def _head(self) -> str:
        return self._git("rev-parse", "HEAD", check=True).stdout.strip()

    def _is_dirty(self) -> bool:
        result = self._git("status", "--porcelain")
        return bool(result.stdout.strip())

    def _commits_ahead(self) -> int:
        result = self._git("rev-list", "--count", f"origin/{self.base_ref}..HEAD")
        if result.returncode != 0:
            return 0
        try:
            return int(result.stdout.strip() or "0")
        except ValueError:
            return 0

    def _merge_in_progress(self) -> bool:
        return self._git("rev-parse", "-q", "--verify", "MERGE_HEAD").returncode == 0

    def _head_is_wip(self) -> bool:
        """True when the last non-merge commit ahead of base is a WIP commit."""
        result = self._git(
            "log", "--no-merges", "-1", "--format=%B", f"origin/{self.base_ref}..HEAD"
        )
        return result.returncode == 0 and has_wip_trailer(result.stdout)

    def _load_codegraph_context(self) -> None:
        """Preload a small CodeGraph exploration excerpt for the attached issue."""
        if not (self.repo_root / ".codegraph").is_dir():
            return
        binary = shutil.which("codegraph")
        if not binary or not self.issue_file.exists():
            return
        title = ""
        for line in self.issue_file.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("# Issue #") and ": " in line:
                title = line.split(": ", 1)[1].strip()
                break
        if not title:
            return
        try:
            result = _run(
                [binary, "explore", title],
                self.repo_root,
                timeout=90,
                env=build_command_env(),
            )
        except subprocess.TimeoutExpired:
            print("[codegraph] preload timed out; continuing without excerpt.", flush=True)
            return
        text = (result.stdout or "").strip()
        if result.returncode != 0 or not text:
            print(
                f"[codegraph] preload skipped ({result.returncode}): "
                f"{_short(result.stderr or result.stdout)}",
                flush=True,
            )
            return
        if len(text) > 12000:
            text = text[:12000].rstrip() + "\n... (CodeGraph excerpt truncated)"
        self.codegraph_context = text
        print(
            f"[codegraph] preloaded {len(text)} chars for query: {_short(title, 100)}",
            flush=True,
        )

    def _warmup_codegraph(self) -> None:
        if self._warmup_done:
            return
        self._warmup_done = True
        if not self.codegraph_warmup_enabled:
            return
        if not (self.repo_root / ".codegraph").is_dir():
            return

        def run_warmup(attempt_dir: Path, prompt: str, model: str) -> dict[str, object]:
            attempt_dir.mkdir(parents=True, exist_ok=True)
            events_path = attempt_dir / "events.jsonl"
            log_path = attempt_dir / "opencode.log"
            cmd = [
                *self.opencode_bin,
                "run",
                "--standalone",
                "--archived",
                "--auto",
                "--agent",
                AGENT,
                "--model",
                model,
                "--format",
                "json",
                prompt,
            ]
            with (
                events_path.open("w", encoding="utf-8") as events_handle,
                log_path.open("w", encoding="utf-8") as log_handle,
            ):
                try:
                    proc = subprocess.run(
                        cmd,
                        cwd=self.repo_root,
                        stdout=events_handle,
                        stderr=log_handle,
                        timeout=180,
                        env=build_agent_env(),
                    )
                    status = proc.returncode
                except subprocess.TimeoutExpired:
                    status = -1
            return {"status": status, "formatter_status": 0, "errors": []}

        try:
            session_id = codegraph_warmup.warm_up_codegraph(
                work_dir=self.attempts_dir,
                run_agent=run_warmup,
                model=MODEL,
                root=self.repo_root,
            )
        except Exception as exc:
            raise LoopError(f"CodeGraph MCP warmup failed: {exc}") from exc
        self.session_id = session_id

    def _sync_codegraph(self) -> None:
        """Refresh the CodeGraph index before an agent attempt when present."""
        if not (self.repo_root / ".codegraph").is_dir():
            return
        binary = shutil.which("codegraph")
        if not binary:
            print("[codegraph] CLI not found; skipping index sync.", flush=True)
            return
        try:
            result = _run(
                [binary, "sync", str(self.repo_root)],
                self.repo_root,
                timeout=180,
                env=build_command_env(),
            )
        except subprocess.TimeoutExpired:
            print("[codegraph] sync timed out; continuing without refresh.", flush=True)
            return
        if result.returncode == 0:
            print("[codegraph] index synced.", flush=True)
        else:
            print(
                f"[codegraph] sync failed ({result.returncode}): "
                f"{_short(result.stderr or result.stdout)}",
                flush=True,
            )

    def _protected_changes(self) -> List[str]:
        result = self._git("diff", "--name-only", f"origin/{self.base_ref}...HEAD")
        changed = [line.strip() for line in result.stdout.splitlines() if line.strip()]
        return factory_policy.denied_paths(changed)

    def _assert_protected_untouched(self) -> None:
        changed = self._protected_changes()
        if changed:
            raise LoopError(
                "The factory branch modifies protected verification scripts "
                f"({', '.join(changed)}). Merge that change to {self.base_ref} via "
                "human review before running the factory again."
            )

    def _push_branch(self) -> None:
        if not self.push_enabled:
            print("Push disabled in agent job; publish job pushes later.", flush=True)
            return
        if self._commits_ahead() <= 0:
            return
        result = self._git("push", "origin", f"HEAD:refs/heads/{self.branch}")
        if result.returncode != 0:
            raise LoopError(
                f"Could not push factory branch {self.branch}:\n{result.stdout}{result.stderr}"
            )

    def _commit_remaining(self, message: str) -> None:
        if not self._is_dirty():
            return
        self._git("add", "-A", check=True)
        if self._merge_in_progress():
            result = self._git("commit", "--no-edit")
        else:
            result = self._git("commit", "-m", message)
        if result.returncode != 0:
            raise LoopError(f"Commit failed:\n{result.stdout}{result.stderr}")

    def _save_wip(self, prev_head: str) -> None:
        """Preserve partial work before failing; callers must not mask their error."""
        if self._merge_in_progress():
            self._git("merge", "--abort")
        head = self._head()
        dirty = self._is_dirty()
        if head == prev_head and not dirty:
            return
        message = f"chore(factory): wip issue #{self.issue_number} (attempt {self.attempt_no})"
        if dirty:
            self._git("add", "-A", check=True)
            result = self._git("commit", "-m", message, "-m", WIP_TRAILER)
        else:
            result = self._git("commit", "--allow-empty", "-m", message, "-m", WIP_TRAILER)
        if result.returncode != 0:
            raise LoopError(f"WIP commit failed:\n{result.stdout}{result.stderr}")
        self._wip_saved = True
        protected = self._protected_changes()
        if protected:
            print(
                "warning: WIP commit touches protected paths "
                f"({', '.join(protected)}); not pushing the branch.",
                file=sys.stderr,
                flush=True,
            )
            return
        self._push_branch()

    def _sync_with_base_before_push(self) -> None:
        """Fetch and merge the latest base branch so the push is never stale."""
        fetch = self._git("fetch", "origin", self.base_ref)
        if fetch.returncode != 0:
            print(
                f"warning: could not fetch origin/{self.base_ref} before push: "
                f"{_short(fetch.stderr)}",
                flush=True,
            )
            return
        ancestor = self._git("merge-base", "--is-ancestor", f"origin/{self.base_ref}", "HEAD")
        if ancestor.returncode == 0:
            return
        merge = self._git("merge", "--no-edit", f"origin/{self.base_ref}")
        if merge.returncode == 0:
            print(f"Merged latest origin/{self.base_ref} before push.", flush=True)
            return
        if self._merge_in_progress():
            self._git("merge", "--abort")
        with contextlib.suppress(LoopError):
            self._push_branch()
        raise LoopError(
            f"Could not merge latest origin/{self.base_ref} before push:\n"
            f"{merge.stdout}{merge.stderr}"
        )

    def _push_after_sync(self) -> None:
        self._sync_with_base_before_push()
        self._push_branch()

    def _merge_main(self) -> str:
        """Merge origin/<base> into the branch; returns 'clean' or 'conflict'."""
        fetch = self._git("fetch", "origin", self.base_ref)
        if fetch.returncode != 0:
            print(
                f"warning: could not fetch origin/{self.base_ref}: {_short(fetch.stderr)}",
                flush=True,
            )
        ancestor = self._git("merge-base", "--is-ancestor", f"origin/{self.base_ref}", "HEAD")
        if ancestor.returncode == 0:
            return "clean"
        merge = self._git("merge", "--no-edit", f"origin/{self.base_ref}")
        if merge.returncode == 0:
            print(f"Merged origin/{self.base_ref} into {self.branch}.")
            self._push_branch()
            return "clean"
        if self._merge_in_progress():
            conflicted = self._git("diff", "--name-only", "--diff-filter=U")
            files = [line.strip() for line in conflicted.stdout.splitlines() if line.strip()]
            self._conflict_files = files
            print(f"Merge conflict with origin/{self.base_ref}: {', '.join(files)}")
            return "conflict"
        raise LoopError(f"Could not merge origin/{self.base_ref}:\n{merge.stdout}{merge.stderr}")

    def _has_conflict_leftovers(self) -> bool:
        files = list(self._conflict_files)
        if not files:
            conflicted = self._git("diff", "--name-only", "--diff-filter=U")
            files = [line.strip() for line in conflicted.stdout.splitlines() if line.strip()]
        for rel in files:
            path = self.repo_root / rel
            if not path.is_file():
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            for line in text.splitlines():
                if (
                    line.startswith("<<<<<<< ")
                    or line.startswith(">>>>>>> ")
                    or line.strip() == "======="
                ):
                    print(f"Unresolved conflict marker in {rel}: {line}")
                    return True
        return False

    def _abort_merge(self) -> None:
        if self._merge_in_progress():
            self._git("merge", "--abort")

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
        completion = (
            "Work as an unattended agent: do not ask for confirmation. CodeGraph is "
            "mandatory for every source lookup: use the MCP tools "
            "`codegraph_codegraph_explore` (symbols/flows/questions) and "
            '`codegraph_codegraph_node` (with {"file": "<path>"} to read a code file) '
            "before any grep/read/glob/sed/head/cat. The read/glob/grep native tools "
            "are removed by the codegraph-guard plugin and shell reads of code files "
            "are blocked; shell stays for git, tests, lint, build, docs/config. "
            "Do not call bare `codegraph_explore`/`codegraph_node` or the `execute` "
            "path: the exposed names are the namespaced CodeGraph MCP tools. "
            "During development run targeted tests for the files you touched (see "
            "TESTING.md); never run the full repository suite — the workflow runs "
            "the authoritative gate and will send you the failing checks if needed. "
            "Before finishing, commit your changes and update the plan/acceptance "
            "files. Do not modify the gate scripts (backend/scripts/verify.py, "
            "affected_tests.py, check_docs.py, factory_result_check.py, "
            "factory_loop.py). Do not push, open a pull request, or switch branches."
        )
        base = (
            f"Implement GitHub issue #{self.issue_number} in this repository. Read "
            "the attached issue file first, then follow AGENTS.md, TESTING.md and "
            "the repository skills. If the issue has a 'Plan item: <ID>' line, update "
            "the matching active plan before finishing. Verify every acceptance "
            "criterion and record the checked checklist in "
            f"{self.acceptance_file} as instructed by the factory agent prompt. "
        )
        if self.codegraph_context:
            base += (
                "\n\n## Preloaded CodeGraph context\n"
                "The workflow already ran `codegraph explore` on the issue title. "
                "Start from this excerpt and use `codegraph_codegraph_explore` / "
                "`codegraph_codegraph_node` to go deeper.\n\n"
                f"{self.codegraph_context}\n\n"
            )
        if kind == "implement":
            return base + completion
        if kind == "continue":
            cause = self._continue_reason
            if "wip" in cause and "needs-info" in cause:
                situation = (
                    "The previous attempt was interrupted by an error or timeout and "
                    "left partial work committed with a Factory-State: wip trailer; "
                    "the issue comments also contain answers to the previous blocking "
                    "questions."
                )
            elif "wip" in cause:
                situation = (
                    "The previous attempt was interrupted by an error or timeout and "
                    "left partial work committed with a Factory-State: wip trailer."
                )
            else:
                situation = (
                    "The issue comments contain answers to the previous blocking questions."
                )
            return (
                f"Continue GitHub issue #{self.issue_number}. {situation} The current "
                "branch already contains commits from earlier attempts. Inspect "
                "`git log --oneline origin/"
                f"{self.base_ref}..HEAD` and the diff, then complete the existing work "
                "instead of restarting from scratch. Read the attached issue file, "
                "follow AGENTS.md and TESTING.md, update the plan/acceptance file as "
                f"needed. {completion}"
            )
        if kind == "conflict":
            return (
                f"Merging origin/{self.base_ref} into the factory branch for issue "
                f"#{self.issue_number} produced conflicts. Resolve all conflicts, "
                "preserving both the intent of the branch and the changes from "
                f"origin/{self.base_ref}; remove every conflict marker, then commit "
                "the merge. Use CodeGraph first for any code lookup via "
                "`codegraph_codegraph_explore` / `codegraph_codegraph_node` (native "
                "read/glob/grep are disabled and raw shell code reads are blocked; "
                "shell stays for git/tests/docs/config). Run targeted tests only; "
                "the workflow runs the gate. "
                "Do not push. Do not modify the gate scripts "
                "(backend/scripts/affected_tests.py, check_docs.py, "
                "factory_result_check.py, factory_loop.py, verify.py)."
            )
        if kind == "repair":
            digest_hint = (
                f"Read the attached {digest_path} file (failing commands and output)."
                if digest_path is not None
                else "Read the git log and the issue to understand the current state."
            )
            return (
                f"The workflow verification for issue #{self.issue_number} failed "
                f"after a previous attempt. {digest_hint} Fix the cause in the "
                "repository. Do not delete or weaken legitimate assertions or tests; "
                "update expectations only when the issue intentionally changes the "
                "behavior. If the failure is clearly environmental/flaky, re-run the "
                "failing check rather than changing code just to silence it. Run only "
                "the targeted failing tests, not the full suite. "
                f"Keep the issue acceptance criteria in {self.acceptance_file} "
                f"accurate and README/TESTING policy intact. {completion}"
            )
        raise LoopError(f"Unknown agent prompt kind: {kind}")

    def _invoke_agent(
        self,
        kind: str,
        attempt_no: int,
        digest_path: Optional[Path] = None,
    ) -> AgentResult:
        attempt_dir = self.attempts_dir / f"{attempt_no:02d}-{kind}"
        attempt_dir.mkdir(parents=True, exist_ok=True)
        events_path = attempt_dir / "events.jsonl"
        stderr_path = attempt_dir / "opencode.log"
        prompt = self._prompt_for(kind, digest_path)
        self._warmup_codegraph()

        cmd: List[str] = [
            *self.opencode_bin,
            "run",
            "--standalone",
            "--auto",
            "--agent",
            AGENT,
            "--model",
            MODEL,
            "--format",
            "json",
        ]
        if self.session_id:
            cmd += ["--session", self.session_id]
        else:
            cmd += ["--archived"]
        if self.issue_file.exists():
            cmd += ["--file", str(self.issue_file)]
        if digest_path is not None and digest_path.exists():
            cmd += ["--file", str(digest_path)]
        cmd += [prompt]

        timeout = self.repair_timeout if kind == "repair" else self.initial_timeout
        print(f"\n=== Agent attempt {attempt_no} ({kind}) ===", flush=True)
        self._sync_codegraph()
        timed_out = False
        with (
            events_path.open("w", encoding="utf-8") as events_handle,
            stderr_path.open("w", encoding="utf-8") as stderr_handle,
        ):
            proc = subprocess.Popen(
                cmd,
                cwd=self.repo_root,
                stdout=subprocess.PIPE,
                stderr=stderr_handle,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                env=build_agent_env(),
            )

            def _pump() -> None:
                if proc.stdout is None:
                    return
                for line in proc.stdout:
                    events_handle.write(line)
                    events_handle.flush()
                    try:
                        event = json.loads(line)
                    except json.JSONDecodeError:
                        rendered = f"[opencode] {_short(line, 500)}"
                    else:
                        rendered = format_event_for_log(event) if isinstance(event, dict) else ""
                    if rendered:
                        print(rendered, flush=True)

            reader = threading.Thread(target=_pump, daemon=True)
            reader.start()
            try:
                status = proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                timed_out = True
                proc.kill()
                proc.wait()
                status = -1
            reader.join(timeout=10)
        if stderr_path.exists() and stderr_path.stat().st_size:
            print(stderr_path.read_text(encoding="utf-8", errors="replace"))
        errors, found_session, summary = parse_events(events_path)
        if found_session and self.session_id is None:
            self.session_id = found_session
        if not summary:
            summary = "_OpenCode completed without a written summary._"
        (attempt_dir / "summary.md").write_text(summary + "\n", encoding="utf-8")
        self.summary_file.write_text(summary + "\n", encoding="utf-8")
        print("--- agent summary ---")
        print(summary[:4000])
        ok = status == 0 and not errors and not timed_out
        if timed_out:
            errors.append(f"agent timed out after {timeout}s")
        return AgentResult(
            ok=ok,
            session_id=found_session,
            summary=summary,
            errors=errors,
            timed_out=timed_out,
        )

    # ---------------------------------------------------------------- gates

    def _write_result_check_digest(self, command: str, output: str) -> None:
        self.latest_digest.parent.mkdir(parents=True, exist_ok=True)
        self.latest_digest.write_text(
            "# Verification failure\n\n"
            "## Failed check: Factory result check (plan update and acceptance)\n\n"
            f"Command: `{command}`\n\n"
            f"```\n{output[-6000:]}\n```\n",
            encoding="utf-8",
        )

    def _run_result_check(self) -> tuple[bool, str, str]:
        command = [
            sys.executable,
            "backend/scripts/factory_result_check.py",
            "--issue-body",
            str(self.issue_body_file),
            "--issue-spec",
            str(self.issue_spec_file),
            "--acceptance",
            str(self.acceptance_file),
            "--base-ref",
            self.base_ref,
        ]
        proc = _run(command, self.repo_root, timeout=120, env=build_command_env())
        output = (proc.stdout or "") + (proc.stderr or "")
        print(f"\n=== Factory result check ===\n{output}", flush=True)
        text = " ".join(str(part) for part in command)
        return proc.returncode == 0, output, text

    def _evaluate_gates(
        self,
        attempt_no: int,
        *,
        delta_from: Optional[str],
        previous_failed_nodes: Optional[Path],
    ) -> GateOutcome:
        attempt_dir = self.attempts_dir / f"{attempt_no:02d}-gate"
        attempt_dir.mkdir(parents=True, exist_ok=True)
        summary_path = attempt_dir / "summary.md"
        failed_nodes_path = attempt_dir / "failed-nodes.txt"
        summary_lines: List[str] = []

        result_ok, result_output, result_command = self._run_result_check()
        if result_ok:
            summary_lines.append(
                f"- Factory result check (plan + acceptance): passed — `{result_command}`"
            )
        else:
            summary_lines.append(
                f"- Factory result check (plan + acceptance): failed — `{result_command}`"
            )
            self._write_result_check_digest(result_command, result_output)
            failed_nodes_path.write_text("", encoding="utf-8")
            summary_path.write_text("\n".join(summary_lines) + "\n", encoding="utf-8")
            return GateOutcome(False, self.latest_digest, failed_nodes_path, summary_path, "result")

        verify_script = str(self.repo_root / "backend" / "scripts" / "verify.py")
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
                str(self.latest_digest),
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
                cmd += ["--base", f"origin/{self.base_ref}"]
            print(f"\n=== Gate: {phase} (attempt {attempt_no}) ===", flush=True)
            proc = _run(cmd, self.repo_root, timeout=2400, env=build_command_env())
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
                    False, self.latest_digest, failed_nodes_path, summary_path, phase
                )
            if phase == "affected":
                summary_lines.extend(
                    line for line in summary_from_verify.splitlines() if line.strip()
                )

        summary_path.write_text("\n".join(summary_lines) + "\n", encoding="utf-8")
        return GateOutcome(True, self.latest_digest, failed_nodes_path, summary_path, "passed")

    # ----------------------------------------------------------- lifecycle

    def _write_result(self, status: str, message: str = "") -> None:
        self.factory_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "status": status,
            "issue": self.issue_number,
            "branch": self.branch,
            "message": message[:2000],
        }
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
        # The first agent attempt runs the authoritative full gate directly:
        # a delta from main would just be the whole change set anyway. Delta is
        # reserved for repair rounds (incremental: prior failures + new diff).
        outcome = self._evaluate_gates(self.attempt_no, delta_from=None, previous_failed_nodes=None)
        return 0, outcome

    def _node_ids_for_previous(self, outcome: GateOutcome) -> Optional[Path]:
        return outcome.failed_nodes_path if outcome.failed_nodes_path.exists() else None

    def _repair_loop(self, failure: GateOutcome, last_kind: str) -> int:
        self._record_failure(self.attempt_no, last_kind, failure)
        repairs_left = self.max_repairs
        while repairs_left > 0:
            repairs_left -= 1
            self.attempt_no += 1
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
            merge_state = self._merge_main()

            if merge_state == "conflict":
                code, outcome = self._run_initial_agent("conflict")
                if outcome is None:
                    return code
                if outcome.ok:
                    return self._record_success(self.attempt_no, "conflict", outcome)
                return self._repair_loop(outcome, "conflict")

            if self.resume_needs_info:
                causes = ["needs-info"]
                if self._head_is_wip():
                    causes.append("wip")
                self._continue_reason = "+".join(causes)
                code, outcome = self._run_initial_agent("continue")
                if outcome is None:
                    return code
                if outcome.ok:
                    return self._record_success(self.attempt_no, "continue", outcome)
                return self._repair_loop(outcome, "continue")

            if self._commits_ahead() > 0:
                if self._head_is_wip():
                    # Interrupted attempt: complete the partial work instead of
                    # trusting a possibly green gate on half-finished code.
                    self._continue_reason = "wip"
                    code, outcome = self._run_initial_agent("continue")
                    if outcome is None:
                        return code
                    if outcome.ok:
                        return self._record_success(self.attempt_no, "continue", outcome)
                    return self._repair_loop(outcome, "continue")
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
        default=int(os.environ.get("MAX_REPAIR_ATTEMPTS", "2")),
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
        default=int(os.environ.get("FACTORY_INITIAL_TIMEOUT_SECONDS", "1500")),
        help="initial agent attempt timeout in seconds",
    )
    parser.add_argument(
        "--repair-timeout",
        type=int,
        default=int(os.environ.get("FACTORY_REPAIR_TIMEOUT_SECONDS", "900")),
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
