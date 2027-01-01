#!/usr/bin/env python3
"""Verify CodeGraph index, MCP server and effective OpenCode config before the agent."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path.cwd()


def fail(message: str) -> None:
    print(f"::error::{message}", file=sys.stderr, flush=True)
    raise SystemExit(1)


def command(args: list[str]) -> list[str]:
    executable = shutil.which("codegraph")
    if not executable:
        fail("codegraph command not found in PATH")
    if os.name == "nt" and executable.lower().endswith((".cmd", ".bat")):
        return ["cmd", "/c", executable, *args]
    return [executable, *args]


def check_mcp() -> None:
    if not (ROOT / ".codegraph").is_dir():
        fail(".codegraph directory missing: run codegraph init --yes first")

    status = subprocess.run(
        command(["status"]),
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    print((status.stdout or "").strip(), flush=True)
    if status.returncode != 0:
        fail(f"codegraph status failed (exit {status.returncode}): {(status.stderr or '').strip()[:400]}")

    messages = [
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "factory-preflight", "version": "1"},
            },
        },
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
    ]
    payload = "\n".join(json.dumps(message) for message in messages) + "\n"
    env = os.environ.copy()
    env["CODEGRAPH_MCP_TOOLS"] = "explore,node"
    proc = subprocess.Popen(
        command(["serve", "--mcp"]),
        cwd=str(ROOT),
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    try:
        out, err = proc.communicate(payload, timeout=30)
    except subprocess.TimeoutExpired:
        proc.kill()
        out, err = proc.communicate()
        fail(f"codegraph serve --mcp did not answer in 30s: {(err or out or '').strip()[:400]}")

    responses: dict[object, dict] = {}
    for line in (out or "").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            fail(f"codegraph serve --mcp wrote non-JSON-RPC stdout: {line[:200]}")
        if isinstance(message, dict) and "id" in message:
            responses[message["id"]] = message

    init = responses.get(1)
    if not init or "result" not in init:
        fail(f"MCP initialize failed: {str(init or out or err)[:400]}")
    tools_response = responses.get(2)
    if not tools_response or "result" not in tools_response:
        fail(f"MCP tools/list failed: {str(tools_response or out or err)[:400]}")
    tool_names = [
        tool.get("name")
        for tool in tools_response["result"].get("tools", [])
        if isinstance(tool, dict)
    ]
    missing = [name for name in ("codegraph_explore", "codegraph_node") if name not in tool_names]
    if missing:
        fail(f"CodeGraph tools missing from MCP server: {missing} (present: {tool_names})")
    if err and err.strip():
        print(err.strip()[:500], flush=True)
    print(f"[ok] CodeGraph MCP: {', '.join(str(name) for name in tool_names)}", flush=True)


def check_opencode_config() -> None:
    opencode = shutil.which("opencode")
    if not opencode:
        fail("opencode command not found in PATH")
    result = subprocess.run(
        [opencode, "--standalone", "debug", "config"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    if result.returncode != 0:
        fail(f"opencode debug config failed (exit {result.returncode}): {(result.stderr or '').strip()[:400]}")
    try:
        documents = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        fail(f"opencode debug config is not JSON: {exc}")
    found = False
    for document in documents if isinstance(documents, list) else []:
        if not isinstance(document, dict) or document.get("type") != "document":
            continue
        mcp = (document.get("info") or {}).get("mcp") or {}
        servers = mcp.get("servers") if isinstance(mcp, dict) else None
        if isinstance(servers, dict) and isinstance(servers.get("codegraph"), dict):
            server = servers["codegraph"]
            env_map = server.get("environment") if isinstance(server.get("environment"), dict) else {}
            configured = {
                part.strip()
                for part in str(env_map.get("CODEGRAPH_MCP_TOOLS", "")).split(",")
                if part.strip()
            }
            if {"explore", "node"} <= configured and server.get("codemode") is False:
                found = True
                break
    if not found:
        fail(
            "Effective OpenCode config does not expose mcp.servers.codegraph with "
            "codemode=false and environment.CODEGRAPH_MCP_TOOLS=explore,node"
        )
    print("[ok] OpenCode config: mcp.servers.codegraph present (codemode=false, explore,node)", flush=True)


def main() -> int:
    check_mcp()
    check_opencode_config()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
