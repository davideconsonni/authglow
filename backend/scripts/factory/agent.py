"""Agent invocation helpers, event rendering and prompt templates."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, List, Optional

from scripts.factory import config as factory_config
from scripts.factory.errors import LoopError

PROMPTS_DIR = Path(__file__).with_name("prompts")
MODEL = factory_config.CONFIG.model
AGENT = factory_config.CONFIG.agent


@dataclass
class AgentResult:
    ok: bool
    session_id: Optional[str]
    summary: str
    errors: List[str]
    timed_out: bool = False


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


def parse_usage(events_path: Path) -> Optional[dict[str, Any]]:
    """Extract tokens/cost from OpenCode ``step_finish`` events when exposed.

    Only values actually present in the event stream are reported; nothing is
    estimated. Returns ``None`` when OpenCode emitted no usage information.
    """
    if not events_path.exists():
        return None
    tokens = {
        "input": 0,
        "output": 0,
        "reasoning": 0,
        "cache_read": 0,
        "cache_write": 0,
    }
    cost: Optional[float] = None
    reported = False
    for line in events_path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(event, dict):
            continue
        part = event.get("part") if isinstance(event.get("part"), dict) else event
        if not isinstance(part, dict):
            continue
        part_type = str(part.get("type") or "")
        if event.get("type") != "step_finish" and part_type not in ("step-finish", "step_finish"):
            continue
        raw_tokens = part.get("tokens")
        if isinstance(raw_tokens, dict):
            reported = True
            cache = raw_tokens.get("cache")
            cache = cache if isinstance(cache, dict) else {}
            for key in ("input", "output", "reasoning"):
                value = raw_tokens.get(key)
                if isinstance(value, (int, float)):
                    tokens[key] += int(value)
            for key, cache_key in (("cache_read", "read"), ("cache_write", "write")):
                value = cache.get(cache_key)
                if isinstance(value, (int, float)):
                    tokens[key] += int(value)
        if "cost" in part and isinstance(part.get("cost"), (int, float)):
            reported = True
            cost = (cost or 0.0) + float(part["cost"])
    if not reported:
        return None
    return {"tokens": tokens, "cost_usd": cost}


def _template(name: str) -> str:
    return (PROMPTS_DIR / name).read_text(encoding="utf-8").strip()


def _render(template: str, **values: str) -> str:
    rendered = template
    for key, value in values.items():
        rendered = rendered.replace("{" + key + "}", value)
    return rendered


def build_prompt(
    kind: str,
    *,
    issue_number: str,
    acceptance_file: Path,
    base_ref: str,
    codegraph_context: str,
    digest_path: Optional[Path],
    continue_reason: str,
    codegraph_enabled: bool = True,
) -> str:
    completion = _template("completion.md" if codegraph_enabled else "completion_no_codegraph.md")
    common = {
        "issue_number": issue_number,
        "acceptance_file": str(acceptance_file),
        "base_ref": base_ref,
        "completion": completion,
    }
    if kind == "implement":
        block = ""
        if codegraph_context:
            block = (
                "\n\n## Preloaded CodeGraph context\n"
                "The workflow already ran `codegraph explore` on the issue title. "
                "Start from this excerpt and use `codegraph_codegraph_explore` / "
                "`codegraph_codegraph_node` to go deeper.\n\n"
                f"{codegraph_context}\n\n"
            )
        return _render(_template("implement.md"), codegraph_block=block, **common)
    if kind == "continue":
        if "wip" in continue_reason and "needs-info" in continue_reason:
            situation = _template("continue_both.md")
        elif "wip" in continue_reason:
            situation = _template("continue_wip.md")
        else:
            situation = _template("continue_needs_info.md")
        return _render(_template("continue.md"), situation=situation, **common)
    if kind == "conflict":
        template = "conflict.md" if codegraph_enabled else "conflict_no_codegraph.md"
        return _render(_template(template), **common)
    if kind == "repair":
        digest_hint = (
            f"Read the attached {digest_path} file (failing commands and output)."
            if digest_path is not None
            else "Read the git log and the issue to understand the current state."
        )
        return _render(_template("repair.md"), digest_hint=digest_hint, **common)
    raise LoopError(f"Unknown agent prompt kind: {kind}")


def invoke_agent(
    loop: object,
    kind: str,
    attempt_no: int,
    digest_path: Optional[Path] = None,
) -> AgentResult:
    """Run one OpenCode attempt with sanitized env, streaming logs."""
    import subprocess
    import threading

    from scripts.factory import git

    started = time.monotonic()
    attempt_dir = loop.attempts_dir / f"{attempt_no:02d}-{kind}"  # type: ignore[attr-defined]
    attempt_dir.mkdir(parents=True, exist_ok=True)
    events_path = attempt_dir / "events.jsonl"
    stderr_path = attempt_dir / "opencode.log"
    prompt = loop._prompt_for(kind, digest_path)  # type: ignore[attr-defined]
    loop._warmup_codegraph()  # type: ignore[attr-defined]

    cmd: List[str] = [
        *loop.opencode_bin,  # type: ignore[attr-defined]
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
    if loop.session_id:  # type: ignore[attr-defined]
        cmd += ["--session", loop.session_id]  # type: ignore[attr-defined]
    else:
        cmd += ["--archived"]
    if loop.issue_file.exists():  # type: ignore[attr-defined]
        cmd += ["--file", str(loop.issue_file)]  # type: ignore[attr-defined]
    if digest_path is not None and digest_path.exists():
        cmd += ["--file", str(digest_path)]
    cmd += [prompt]

    timeout = loop.repair_timeout if kind == "repair" else loop.initial_timeout  # type: ignore[attr-defined]
    print(f"\n=== Agent attempt {attempt_no} ({kind}) ===", flush=True)
    loop._sync_codegraph()  # type: ignore[attr-defined]
    timed_out = False
    with (
        events_path.open("w", encoding="utf-8") as events_handle,
        stderr_path.open("w", encoding="utf-8") as stderr_handle,
    ):
        proc = subprocess.Popen(
            cmd,
            cwd=loop.repo_root,  # type: ignore[attr-defined]
            stdout=subprocess.PIPE,
            stderr=stderr_handle,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            env=git.build_agent_env(),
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
    loop._agent_seconds += time.monotonic() - started  # type: ignore[attr-defined]
    usage = parse_usage(events_path)
    if usage is not None:
        loop._usage_reported = True  # type: ignore[attr-defined]
        if loop._tokens is None:  # type: ignore[attr-defined]
            loop._tokens = dict(usage["tokens"])  # type: ignore[attr-defined]
        else:
            for key, value in usage["tokens"].items():
                loop._tokens[key] = loop._tokens.get(key, 0) + value  # type: ignore[attr-defined]
        if usage["cost_usd"] is not None:
            loop._cost_usd = (loop._cost_usd or 0.0) + usage["cost_usd"]  # type: ignore[attr-defined]
    if found_session and loop.session_id is None:  # type: ignore[attr-defined]
        loop.session_id = found_session  # type: ignore[attr-defined]
    if not summary:
        summary = "_OpenCode completed without a written summary._"
    (attempt_dir / "summary.md").write_text(summary + "\n", encoding="utf-8")
    loop.summary_file.write_text(summary + "\n", encoding="utf-8")  # type: ignore[attr-defined]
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


def load_codegraph_context(loop: object) -> None:
    """Preload a small CodeGraph exploration excerpt for the attached issue."""
    import shutil
    import subprocess

    from scripts.factory import git

    if not (loop.repo_root / ".codegraph").is_dir():  # type: ignore[attr-defined]
        return
    binary = shutil.which("codegraph")
    if not binary or not loop.issue_file.exists():  # type: ignore[attr-defined]
        return
    title = ""
    for line in (
        loop.issue_file.read_text(encoding="utf-8", errors="replace").splitlines()  # type: ignore[attr-defined]
    ):
        if line.startswith("# Issue #") and ": " in line:
            title = line.split(": ", 1)[1].strip()
            break
    if not title:
        return
    try:
        result = git.run(
            [binary, "explore", title],
            loop.repo_root,  # type: ignore[attr-defined]
            timeout=90,
            env=git.build_command_env(),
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
    loop.codegraph_context = text  # type: ignore[attr-defined]
    print(
        f"[codegraph] preloaded {len(text)} chars for query: {_short(title, 100)}",
        flush=True,
    )


def warmup_codegraph(loop: object) -> None:
    """Warm up the CodeGraph MCP session once before the first attempt."""
    import subprocess

    from scripts import codegraph_warmup
    from scripts.factory import git

    if loop._warmup_done:  # type: ignore[attr-defined]
        return
    loop._warmup_done = True  # type: ignore[attr-defined]
    if not loop.codegraph_warmup_enabled:  # type: ignore[attr-defined]
        return
    if not (loop.repo_root / ".codegraph").is_dir():  # type: ignore[attr-defined]
        return

    def run_warmup(attempt_dir: Path, prompt: str, model: str) -> dict[str, object]:
        attempt_dir.mkdir(parents=True, exist_ok=True)
        events_path = attempt_dir / "events.jsonl"
        log_path = attempt_dir / "opencode.log"
        cmd = [
            *loop.opencode_bin,  # type: ignore[attr-defined]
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
                    cwd=loop.repo_root,  # type: ignore[attr-defined]
                    stdout=events_handle,
                    stderr=log_handle,
                    timeout=180,
                    env=git.build_agent_env(),
                )
                status = proc.returncode
            except subprocess.TimeoutExpired:
                status = -1
        return {"status": status, "formatter_status": 0, "errors": []}

    try:
        session_id = codegraph_warmup.warm_up_codegraph(
            work_dir=loop.attempts_dir,  # type: ignore[attr-defined]
            run_agent=run_warmup,
            model=MODEL,
            root=loop.repo_root,  # type: ignore[attr-defined]
        )
    except Exception as exc:
        raise LoopError(f"CodeGraph MCP warmup failed: {exc}") from exc
    loop.session_id = session_id  # type: ignore[attr-defined]


def sync_codegraph(loop: object) -> None:
    """Refresh the CodeGraph index before an agent attempt when present."""
    import shutil
    import subprocess

    from scripts.factory import git

    if not (loop.repo_root / ".codegraph").is_dir():  # type: ignore[attr-defined]
        return
    binary = shutil.which("codegraph")
    if not binary:
        print("[codegraph] CLI not found; skipping index sync.", flush=True)
        return
    try:
        result = git.run(
            [binary, "sync", str(loop.repo_root)],  # type: ignore[attr-defined]
            loop.repo_root,  # type: ignore[attr-defined]
            timeout=180,
            env=git.build_command_env(),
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
