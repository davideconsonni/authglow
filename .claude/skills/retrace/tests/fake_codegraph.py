#!/usr/bin/env python3
"""Deterministic fake CodeGraph CLI for tests.

Reads optional configuration from ``.fake-codegraph.json`` in the current working
directory. Default status is an initialized, current index with no symbols, so
existing tests keep exercising profile fallbacks while still passing the gate.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any


def _config() -> dict[str, Any]:
    path = Path.cwd() / ".fake-codegraph.json"
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _log(args: list[str], cfg: dict[str, Any]) -> None:
    if not cfg.get("log") and not os.environ.get("FAKE_CODEGRAPH_LOG"):
        return
    path = Path.cwd() / ".fake-codegraph-calls.log"
    with path.open("a", encoding="utf-8") as handle:
        handle.write(" ".join(args) + "\n")


def _default_status() -> dict[str, Any]:
    cwd = Path.cwd()
    return {
        "initialized": True,
        "version": "1.6.2-fake",
        "projectPath": str(cwd),
        "indexPath": str(cwd / ".codegraph"),
        "lastIndexed": "2026-01-01T00:00:00.000Z",
        "fileCount": 0,
        "nodeCount": 0,
        "edgeCount": 0,
        "nodesByKind": {},
        "languages": [],
        "pendingChanges": {"added": 0, "modified": 0, "removed": 0},
        "worktreeMismatch": None,
        "index": {"state": "complete", "reindexRecommended": False},
    }


def _status(cfg: dict[str, Any]) -> dict[str, Any]:
    status = _default_status()
    override = cfg.get("status")
    if isinstance(override, dict):
        status.update(override)
        if isinstance(override.get("pendingChanges"), dict):
            pending = dict(_default_status()["pendingChanges"])
            pending.update(override["pendingChanges"])
            status["pendingChanges"] = pending
        if isinstance(override.get("index"), dict):
            index = dict(_default_status()["index"])
            index.update(override["index"])
            status["index"] = index
    if cfg.get("requires_init"):
        marker = Path.cwd() / ".codegraph" / ".fake-initialized"
        if not marker.is_file():
            status["initialized"] = False
            status["lastIndexed"] = None
    return status


def _option(args: list[str], *names: str) -> str | None:
    for i, item in enumerate(args):
        if item in names and i + 1 < len(args):
            return args[i + 1]
    return None


def _substring(node: dict[str, Any], search: str) -> bool:
    needle = search.lower()
    haystack = " ".join(
        str(node.get(key) or "") for key in ("name", "qualifiedName", "filePath", "kind")
    ).lower()
    return needle in haystack


def main(argv: list[str]) -> int:
    cfg = _config()
    if not argv:
        print("usage: fake_codegraph <command>", file=sys.stderr)
        return 1
    command = argv[0]
    _log(argv, cfg)

    if command == "status":
        print(json.dumps(_status(cfg)))
        return 0

    if command == "init":
        if cfg.get("fail_init"):
            print("fake init failure", file=sys.stderr)
            return 1
        marker = Path.cwd() / ".codegraph" / ".fake-initialized"
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text("initialized\n", encoding="utf-8")
        print("fake codegraph initialized")
        return 0

    if command in ("index", "sync", "uninit", "upgrade"):
        print(f"forbidden CodeGraph mutation in test: {command}", file=sys.stderr)
        return 9

    if command == "query":
        if len(argv) < 2:
            print("missing search", file=sys.stderr)
            return 1
        search = argv[1]
        kind = _option(argv, "-k", "--kind")
        limit = int(_option(argv, "-l", "--limit") or "50")
        nodes = cfg.get("nodes", [])
        results = []
        for node in nodes:
            if not isinstance(node, dict):
                continue
            if kind and node.get("kind") != kind:
                continue
            if search and not _substring(node, search):
                continue
            results.append({"node": node, "score": 1.0})
            if len(results) >= limit:
                break
        print(json.dumps(results))
        return 0

    if command == "files":
        print(json.dumps(cfg.get("files", [])))
        return 0

    if command in ("callers", "callees", "impact", "affected"):
        payload = cfg.get(command)
        if payload is None:
            payload = {"symbol": argv[1] if len(argv) > 1 else "", "total": 0, "items": []}
        print(json.dumps(payload))
        return 0

    print(f"unknown fake codegraph command: {command}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
