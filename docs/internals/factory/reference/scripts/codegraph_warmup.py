#!/usr/bin/env python3
"""End-to-end warmup proving OpenCode exposes and calls the CodeGraph MCP tool."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Callable

CANDIDATE_FILES = (
    "backend/authglow/services/rbac.py",
    "frontend/src/App.tsx",
    "backend/main.py",
)


def inspect_warmup_events(events_path: Path) -> tuple[str | None, list[str]]:
    session_id: str | None = None
    tools: list[str] = []
    if not events_path.is_file():
        return session_id, tools
    for line in events_path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(event, dict):
            continue
        sid = event.get("sessionID")
        if isinstance(sid, str) and sid:
            session_id = sid
        if event.get("type") not in ("tool_use", "tool"):
            continue
        part = event.get("part") if isinstance(event.get("part"), dict) else {}
        tool = str(part.get("tool") or event.get("tool") or "")
        if "codegraph" not in tool.lower():
            continue
        state = part.get("state") if isinstance(part.get("state"), dict) else {}
        status = state.get("status")
        if status is None or status == "completed":
            tools.append(tool)
    return session_id, tools


def warm_up_codegraph(
    *,
    work_dir: Path,
    run_agent: Callable[..., dict[str, Any]],
    model: str,
    root: Path,
    log_prefix: str = "[factory]",
    attempts: int = 3,
) -> str:
    target = next((path for path in CANDIDATE_FILES if (root / path).is_file()), None)
    if target is None:
        raise RuntimeError("No known source file for CodeGraph warmup")
    prompt = (
        "Verify the CodeGraph MCP tool. Use exactly the tool "
        f'`codegraph_codegraph_node` with {{file: "{target}"}} and answer only OK. '
        "Do not use other tools and do not modify files."
    )
    for attempt in range(1, attempts + 1):
        attempt_dir = work_dir / f"codegraph-warmup-{attempt}"
        print(
            f"{log_prefix} CodeGraph warmup attempt {attempt}/{attempts}: "
            f"codegraph_codegraph_node on {target}",
            flush=True,
        )
        result = run_agent(attempt_dir, prompt, model)
        events_path = attempt_dir / "events.jsonl"
        session_id, tools = inspect_warmup_events(events_path)
        if (
            result.get("status") == 0
            and result.get("formatter_status") == 0
            and tools
            and session_id
        ):
            print(
                f"{log_prefix} CodeGraph MCP verified in OpenCode: "
                f"{', '.join(tools)} (session {session_id})",
                flush=True,
            )
            return session_id
        errors = "; ".join(str(item) for item in result.get("errors") or [])
        print(
            f"{log_prefix} CodeGraph warmup attempt {attempt} failed: "
            f"opencode_exit={result.get('status')} tool={tools or 'none'} "
            f"errors={errors[:500] or 'none'}",
            flush=True,
        )
        if attempt < attempts:
            time.sleep(2)
    raise RuntimeError("CodeGraph MCP not usable in OpenCode after 3 attempts")
