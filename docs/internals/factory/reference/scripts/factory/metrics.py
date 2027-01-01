"""Metrics recorded in result.json and rendered to the step summary."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Optional


def read_setup_seconds(factory_dir: Path) -> Optional[float]:
    """Read the setup timer written by the workflow, when present."""
    for candidate in (factory_dir, factory_dir.parent, factory_dir.parent.parent):
        path = candidate / "setup-seconds.txt"
        try:
            raw = path.read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if not raw:
            continue
        try:
            return round(float(raw), 3)
        except ValueError:
            continue
    return None


def build_result(
    *,
    status: str,
    issue: str,
    branch: str,
    message: str = "",
    setup_seconds: Optional[float] = None,
    agent_seconds: float = 0.0,
    gate_seconds: float = 0.0,
    repairs: int = 0,
    attempts: int = 0,
    tokens: Optional[dict[str, int]] = None,
    cost_usd: Optional[float] = None,
) -> dict[str, Any]:
    return {
        "status": status,
        "issue": str(issue),
        "branch": branch,
        "message": message[:2000],
        "setup_seconds": setup_seconds,
        "agent_seconds": round(agent_seconds, 3),
        "gate_seconds": round(gate_seconds, 3),
        "repairs": repairs,
        "attempts": attempts,
        "tokens": tokens,
        "cost_usd": cost_usd,
        "usage_reported": tokens is not None or cost_usd is not None,
    }


def read_result_file(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="replace")[:65536])
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _format_tokens(tokens: object) -> str:
    if not isinstance(tokens, dict):
        return "not reported by OpenCode"
    return ", ".join(f"{key}={value}" for key, value in tokens.items())


def render_summary(data: dict[str, Any], *, source: str) -> str:
    status = data.get("status") or "unknown"
    setup = data.get("setup_seconds")
    agent = data.get("agent_seconds")
    gate = data.get("gate_seconds")
    cost = data.get("cost_usd")
    lines = [
        f"### Factory metrics ({source})",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| Outcome | {status} |",
        f"| Setup (s) | {setup if setup is not None else 'n/a'} |",
        f"| Agent (s) | {agent if agent is not None else 'n/a'} |",
        f"| Gate (s) | {gate if gate is not None else 'n/a'} |",
        f"| Repairs | {data.get('repairs', 0)} |",
        f"| Tokens | {_format_tokens(data.get('tokens'))} |",
        f"| Cost (USD) | {cost if cost is not None else 'not reported by OpenCode'} |",
        "",
    ]
    return "\n".join(lines)


def append_step_summary(data: dict[str, Any], *, source: str) -> None:
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not path:
        return
    try:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(render_summary(data, source=source) + "\n")
    except OSError as exc:
        print(f"warning: could not write step summary: {exc}")
