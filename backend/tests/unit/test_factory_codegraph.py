"""Configuration and warmup tests for the factory CodeGraph enforcement."""

from __future__ import annotations

import json
from pathlib import Path

from scripts import codegraph_warmup


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


def test_opencode_config_exposes_codegraph_without_codemode() -> None:
    config = json.loads((_repo_root() / "opencode.json").read_text(encoding="utf-8"))
    server = config["mcp"]["servers"]["codegraph"]
    assert server["codemode"] is False
    assert server["protocol"] == "legacy"
    assert server["environment"]["CODEGRAPH_MCP_TOOLS"] == "explore,node"
    assert server["command"] == ["codegraph", "serve", "--mcp"]


def test_codegraph_guard_plugin_exists_and_blocks_raw_reads() -> None:
    plugin = (_repo_root() / ".opencode" / "plugins" / "codegraph-guard.ts").read_text(
        encoding="utf-8"
    )
    assert "codegraph_codegraph_node" in plugin
    assert "codegraph_codegraph_explore" in plugin
    assert "delete event.tools.read" in plugin
    assert "delete event.tools.glob" in plugin
    assert "delete event.tools.grep" in plugin
    assert "isForbiddenShellRead" in plugin


def test_warmup_events_extract_session_and_codegraph_tool(tmp_path: Path) -> None:
    events = tmp_path / "events.jsonl"
    lines = [
        {
            "type": "tool_use",
            "sessionID": "ses_warm",
            "part": {
                "tool": "codegraph_codegraph_node",
                "state": {"status": "completed", "input": {"file": "backend/main.py"}},
            },
        }
    ]
    events.write_text("\n".join(json.dumps(line) for line in lines) + "\n", encoding="utf-8")
    session_id, tools = codegraph_warmup.inspect_warmup_events(events)
    assert session_id == "ses_warm"
    assert tools == ["codegraph_codegraph_node"]
