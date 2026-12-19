"""Required CodeGraph CLI adapter (read-only queries, safe auto-init when missing).

The retrace skill requires CodeGraph and a current index. If the CLI exists but
the project has not been indexed yet, ``require_codegraph`` runs ``codegraph
init`` once. It never runs ``index``, ``sync`` or ``uninit``; stale or incomplete
indexes stop the workflow with an actionable error.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

DEFAULT_TIMEOUT = 120
INIT_TIMEOUT = 600
HTTP_METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS")


class CodeGraphError(Exception):
    pass


def _command_prefix() -> list[str]:
    override = os.environ.get("RETRACE_CODEGRAPH")
    if override is not None:
        override = override.strip()
        if not override:
            return []
        candidate = Path(override)
        if candidate.exists():
            if candidate.suffix.lower() == ".py":
                return [sys.executable, str(candidate)]
            return [str(candidate)]
        found = shutil.which(override)
        return [found] if found else []
    executable = shutil.which("codegraph")
    return [executable] if executable else []


def _run(
    root: Path,
    args: list[str],
    timeout: int = DEFAULT_TIMEOUT,
) -> subprocess.CompletedProcess[str]:
    prefix = _command_prefix()
    if not prefix:
        raise CodeGraphError(
            "CodeGraph CLI not found. Install CodeGraph and rerun; retrace requires "
            "an initialized CodeGraph index for the target repository."
        )
    try:
        return subprocess.run(
            [*prefix, *args],
            cwd=str(root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise CodeGraphError(f"CodeGraph command failed: {' '.join(args)}: {exc}") from exc


def _parse_status(root: Path) -> dict[str, Any]:
    proc = _run(root, ["status", "-j"])
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        raise CodeGraphError(f"CodeGraph status failed: {detail or proc.returncode}")
    try:
        data = json.loads(proc.stdout)
    except ValueError as exc:
        raise CodeGraphError(f"CodeGraph status returned invalid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise CodeGraphError("CodeGraph status returned an unexpected payload")
    return data


def _validate_status(status: dict[str, Any]) -> None:
    if not status.get("initialized"):
        raise CodeGraphError(
            "CodeGraph is not initialized for this repository. Run `codegraph init` "
            "(or let retrace run it) and retry."
        )
    pending = status.get("pendingChanges") or {}
    if isinstance(pending, dict):
        dirty = {k: int(v or 0) for k, v in pending.items() if int(v or 0) > 0}
        if dirty:
            detail = ", ".join(f"{k}={v}" for k, v in sorted(dirty.items()))
            raise CodeGraphError(
                f"CodeGraph index is stale ({detail}). Run `codegraph sync` and retry."
            )
    if status.get("worktreeMismatch"):
        raise CodeGraphError(
            "CodeGraph index does not match the current worktree. Run `codegraph sync` and retry."
        )
    index_info = status.get("index") or {}
    if isinstance(index_info, dict):
        state = index_info.get("state")
        if state not in (None, "complete"):
            raise CodeGraphError(
                f"CodeGraph index is incomplete (state={state!r}). Run `codegraph sync` and retry."
            )
        if index_info.get("reindexRecommended"):
            raise CodeGraphError(
                "CodeGraph recommends a full reindex (reindexRecommended=true). "
                "Run `codegraph index` and retry."
            )


@lru_cache(maxsize=32)
def _require_cached(root_str: str, command_key: str) -> dict[str, Any]:
    _ = command_key
    root = Path(root_str)
    status = _parse_status(root)
    auto_initialized = False
    if not status.get("initialized"):
        proc = _run(root, ["init", "-y", str(root)], timeout=INIT_TIMEOUT)
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "").strip()
            raise CodeGraphError(
                f"CodeGraph auto-init failed: {detail or proc.returncode}"
            )
        auto_initialized = True
        status = _parse_status(root)
    _validate_status(status)
    result = dict(status)
    result["auto_initialized"] = auto_initialized
    return result


def require_codegraph(root: Path) -> dict[str, Any]:
    """Return validated CodeGraph status, auto-initializing only when uninitialized."""
    root = Path(root).resolve()
    prefix = _command_prefix()
    if not prefix:
        raise CodeGraphError(
            "CodeGraph CLI not found. Install CodeGraph and rerun; retrace requires "
            "an initialized CodeGraph index for the target repository."
        )
    command_key = "|".join(prefix) + "|" + (os.environ.get("RETRACE_CODEGRAPH") or "")
    return dict(_require_cached(str(root), command_key))


def _query_nodes(
    root: Path,
    search: str,
    kind: Optional[str] = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    args = ["query", search, "-j", "-l", str(limit)]
    if kind:
        args.extend(["-k", kind])
    proc = _run(root, args)
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        if "not initialized" in detail.lower():
            raise CodeGraphError(
                "CodeGraph is not initialized for this repository. Run `codegraph init` and retry."
            )
        raise CodeGraphError(f"CodeGraph query failed: {detail or proc.returncode}")
    try:
        payload = json.loads(proc.stdout or "[]")
    except ValueError as exc:
        raise CodeGraphError(f"CodeGraph query returned invalid JSON: {exc}") from exc
    if not isinstance(payload, list):
        return []
    nodes: list[dict[str, Any]] = []
    for item in payload:
        if isinstance(item, dict) and isinstance(item.get("node"), dict):
            nodes.append(item["node"])
    return nodes


def _path_matches(node: dict[str, Any], root: Path, resolved: Path) -> bool:
    node_path = str(node.get("filePath") or "").replace("\\", "/")
    if not node_path:
        return False
    candidate = (root / node_path).resolve()
    try:
        return candidate == resolved.resolve()
    except OSError:
        return False


def _accepted_names(value: str) -> set[str]:
    stripped = value.strip()
    last = [p for p in stripped.replace("::", ".").split(".") if p]
    names = {stripped.lower()}
    if last:
        names.add(last[-1].lower())
    return names


def find_symbol(
    root: Path,
    resolved: Path,
    value: str,
) -> list[dict[str, Any]]:
    status = require_codegraph(root)
    kinds = status.get("nodesByKind") or {}
    symbol_kinds = {
        "function", "method", "class", "interface", "type_alias",
        "variable", "constant", "property", "component",
    }
    if not any(int(kinds.get(k, 0) or 0) > 0 for k in symbol_kinds):
        return []
    stripped = value.strip()
    search = stripped.replace("::", ".").split(".")[-1] or stripped
    accepted = list(dict.fromkeys([stripped, search]))
    seen: dict[str, dict[str, Any]] = {}
    for term in accepted:
        for node in _query_nodes(root, term, limit=50):
            if node.get("kind") == "route":
                continue
            if not _path_matches(node, root, resolved):
                continue
            names = {
                str(node.get("name") or "").strip().lower(),
                str(node.get("qualifiedName") or "").strip().lower(),
            }
            target = _accepted_names(value)
            if not (names & target) and str(node.get("name") or "").strip().lower() != search.lower():
                continue
            node_id = str(node.get("id") or f"{node.get('filePath')}:{node.get('startLine')}")
            seen[node_id] = node
        if seen:
            break
    return list(seen.values())


def find_route(
    root: Path,
    resolved: Path,
    value: str,
) -> list[dict[str, Any]]:
    status = require_codegraph(root)
    kinds = status.get("nodesByKind") or {}
    if int(kinds.get("route", 0) or 0) <= 0:
        return []
    stripped = value.strip()
    accepted = {stripped.lower()}
    if " " in stripped:
        accepted.add(stripped.rsplit(" ", 1)[-1].lower())
    search_tokens = [stripped]
    if " " in stripped:
        search_tokens.append(stripped.rsplit(" ", 1)[-1])
    seen: dict[str, dict[str, Any]] = {}
    for token in search_tokens:
        if not token:
            continue
        for node in _query_nodes(root, token, kind="route", limit=100):
            if node.get("kind") != "route" or not _path_matches(node, root, resolved):
                continue
            name = str(node.get("name") or "").strip().lower()
            if name not in accepted and not any(name.endswith(" " + item) for item in accepted):
                continue
            node_id = str(node.get("id") or f"{node.get('filePath')}:{node.get('startLine')}")
            seen[node_id] = node
        if seen:
            break
    return list(seen.values())


def all_routes(root: Path) -> list[dict[str, Any]]:
    """Enumerate route nodes by querying each HTTP method verb (CLI has no list-all)."""
    status = require_codegraph(root)
    kinds = status.get("nodesByKind") or {}
    if int(kinds.get("route", 0) or 0) <= 0:
        return []
    seen: dict[str, dict[str, Any]] = {}
    for method in HTTP_METHODS:
        for node in _query_nodes(root, method, kind="route", limit=1000):
            if node.get("kind") != "route":
                continue
            name = str(node.get("name") or "").strip()
            if not name.upper().startswith(method + " "):
                continue
            node_id = str(node.get("id") or f"{node.get('filePath')}:{node.get('startLine')}")
            seen[node_id] = node
    return list(seen.values())


def files(root: Path) -> list[dict[str, Any]]:
    proc = _run(root, ["files", "-j"])
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        raise CodeGraphError(f"CodeGraph files failed: {detail or proc.returncode}")
    try:
        data = json.loads(proc.stdout or "[]")
    except ValueError as exc:
        raise CodeGraphError(f"CodeGraph files returned invalid JSON: {exc}") from exc
    return data if isinstance(data, list) else []


def call_graph(
    root: Path,
    command: str,
    symbol: str,
    *,
    file: Optional[str] = None,
    limit: int = 50,
) -> dict[str, Any]:
    if command not in ("callers", "callees", "impact"):
        raise CodeGraphError(f"unsupported CodeGraph graph command: {command}")
    args = [command, symbol, "-j", "-l", str(limit)]
    if file:
        args.extend(["-f", file])
    proc = _run(root, args)
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        raise CodeGraphError(f"CodeGraph {command} failed: {detail or proc.returncode}")
    try:
        data = json.loads(proc.stdout or "{}")
    except ValueError as exc:
        raise CodeGraphError(f"CodeGraph {command} returned invalid JSON: {exc}") from exc
    return data if isinstance(data, dict) else {"result": data}


def affected(root: Path, files_changed: list[str], *, depth: int = 5) -> dict[str, Any]:
    args = ["affected", "-j", "-d", str(depth), *files_changed]
    proc = _run(root, args)
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        raise CodeGraphError(f"CodeGraph affected failed: {detail or proc.returncode}")
    try:
        data = json.loads(proc.stdout or "{}")
    except ValueError as exc:
        raise CodeGraphError(f"CodeGraph affected returned invalid JSON: {exc}") from exc
    return data if isinstance(data, dict) else {"result": data}


def reset_cache() -> None:
    """Clear cached status (used by tests and long-lived callers after reindexing)."""
    _require_cached.cache_clear()
