#!/usr/bin/env python3
"""Deterministic architecture facts extractor for a CodeGraph index.

Reads ``<repo>/.codegraph/codegraph.db`` read-only and emits facts that the
``architecture-map`` skill would otherwise have to rediscover call by call.
No third-party dependencies: stdlib only.

Commands
--------
    facts   Full fact sheet (JSON, optionally + Markdown fragments)
    routes  HTTP/SPA route inventory by origin, method and prefix
    gods    Coupling ranking (files and symbols), test-excluded
    cycles  Import cycles between files (SCCs)
    flow    Deterministic call chain from a symbol
    graph   Directory coupling graph (optionally Mermaid)
    check   Schema/freshness guard and index health

Exit codes: 0 ok, 2 no index, 3 schema mismatch, 4 database error.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterable, Iterator

SCHEMA_SUPPORTED = {11}
CODE_EXTENSIONS = {
    ".py", ".pyi", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs",
    ".go", ".rs", ".java", ".kt", ".kts", ".cs", ".rb", ".php",
    ".swift", ".c", ".h", ".cc", ".cpp", ".hpp", ".scala", ".lua",
}
# Test files, language-agnostic: test/tests/spec/__tests__/e2e directories,
# test_*.py, *_test.go, *.test.ts(x), *.spec.js, *Tests.cs, Test*.java
TEST_PATH_RE = re.compile(
    r"(^|/)([Tt]ests?|__tests__|spec|specs|e2e)(/|$)"
    r"|(^|/)[A-Za-z0-9_.-]+\.Tests(/|$)"
    r"|(^|/)test_[^/]*$"
    r"|_test\.(?:go|py|rs|ts|js|kt|java|cs|rb|php)$"
    r"|\.(?:test|spec)\.[A-Za-z0-9]+$"
    r"|(^|/)Test[A-Z][A-Za-z0-9_]*\.(?:java|kt|cs|scala|php)$"
)
# Entry points that are entry points wherever they appear.
ENTRY_ALWAYS = {
    "main.py", "__main__.py", "main.ts", "main.tsx", "main.js",
    "main.go", "main.rs", "main.kt", "Main.kt", "main.swift",
    "App.tsx", "App.jsx", "App.vue", "app.svelte",
    "Program.cs", "Startup.cs", "Application.java", "Main.java",
    "artisan", "config.ru", "Rakefile", "application.ex",
    "wsgi.py", "asgi.py",
}
# Names that only mean "entry point" at the repository root.
ENTRY_ROOT_ONLY = {
    "setup.py", "settings.py", "manage.py", "conftest.py", "noxfile.py",
    "vite.config.ts", "vite.config.js", "nuxt.config.ts", "next.config.js",
}
ENTRY_PATH_RE = re.compile(
    r"(^|/)cmd/[^/]+/main\.go$"
    r"|(^|/)src/main\.(?:rs|kt|java|scala|swift)$"
    r"|(^|/)(?:Program|Startup|Application)\.(?:cs|java|kt)$"
)
RESERVED_MERMAID_IDS = {
    "end", "graph", "subgraph", "class", "style", "click", "linkStyle",
    "default", "direction", "flowchart", "sequenceDiagram", "erDiagram",
}
HTTP_METHOD_RE = re.compile(r"^(GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS|TRACE)\s+(\S.*)$")


class Fatal(RuntimeError):
    """Unrecoverable condition; carries an exit code."""

    def __init__(self, message: str, code: int) -> None:
        super().__init__(message)
        self.code = code


# --------------------------------------------------------------------------
# plumbing
# --------------------------------------------------------------------------
def configure_stdout() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def find_index(start: Path) -> Path:
    current = start.resolve()
    for candidate in (current, *current.parents):
        db = candidate / ".codegraph" / "codegraph.db"
        if db.is_file():
            return db
    raise Fatal(f"no .codegraph/codegraph.db at or above {current}", 2)


def connect(db_path: Path) -> sqlite3.Connection:
    try:
        con = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    except sqlite3.Error as exc:
        raise Fatal(f"cannot open index: {exc}", 4) from exc
    con.row_factory = sqlite3.Row
    try:
        con.execute("PRAGMA query_only = ON")
    except sqlite3.Error:
        pass
    return con


def schema_version(con: sqlite3.Connection) -> int:
    try:
        row = con.execute("SELECT MAX(version) AS v FROM schema_versions").fetchone()
    except sqlite3.Error as exc:
        raise Fatal(f"index missing schema_versions: {exc}", 3) from exc
    if not row or row["v"] is None:
        raise Fatal("index reports no schema version", 3)
    return int(row["v"])


def meta_value(con: sqlite3.Connection, key: str) -> str | None:
    try:
        row = con.execute(
            "SELECT value FROM project_metadata WHERE key = ?", (key,)
        ).fetchone()
    except sqlite3.Error:
        return None
    return row["value"] if row else None


def git(repo: Path, *args: str) -> str | None:
    try:
        out = subprocess.run(
            ["git", *args], cwd=repo, capture_output=True, text=True, timeout=20
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    return out.stdout.strip()


def is_test(path: str) -> bool:
    if re.search(r"\.config\.(?:test|spec)\.", path):
        return False
    return bool(TEST_PATH_RE.search(path))


def is_entry(path: str) -> bool:
    name = path.rsplit("/", 1)[-1]
    if name in ENTRY_ALWAYS:
        return True
    if name in ENTRY_ROOT_ONLY and "/" not in path:
        return True
    return bool(ENTRY_PATH_RE.search(path))


def layer_of(path: str, depth: int) -> str:
    parts = path.split("/")
    if len(parts) <= 1:
        return "(root)"
    return "/".join(parts[: min(depth, len(parts) - 1)])


def mermaid_id(raw: str) -> str:
    ident = re.sub(r"[^A-Za-z0-9_]", "_", raw).strip("_") or "node"
    if ident[0].isdigit():
        ident = f"n_{ident}"
    if ident.lower() in RESERVED_MERMAID_IDS:
        ident = f"{ident}_node"
    return ident


def pct(part: int, total: int) -> float:
    return round(100.0 * part / total, 1) if total else 0.0


# --------------------------------------------------------------------------
# data access
# --------------------------------------------------------------------------
def load_files(con: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = con.execute(
        "SELECT path, language, size, node_count FROM files ORDER BY path"
    ).fetchall()
    return [dict(r) for r in rows]


def index_stats(con: sqlite3.Connection) -> dict[str, Any]:
    def grouped(sql: str) -> dict[str, int]:
        return {str(k): int(v) for k, v in con.execute(sql).fetchall()}

    return {
        "files": int(con.execute("SELECT COUNT(*) FROM files").fetchone()[0]),
        "nodes": int(con.execute("SELECT COUNT(*) FROM nodes").fetchone()[0]),
        "edges": int(con.execute("SELECT COUNT(*) FROM edges").fetchone()[0]),
        "languages": grouped(
            "SELECT language, COUNT(*) FROM files GROUP BY language ORDER BY 2 DESC"
        ),
        "node_kinds": grouped(
            "SELECT kind, COUNT(*) FROM nodes GROUP BY kind ORDER BY 2 DESC"
        ),
        "edge_kinds": grouped(
            "SELECT kind, COUNT(*) FROM edges GROUP BY kind ORDER BY 2 DESC"
        ),
    }


def coverage(repo: Path, files: list[dict[str, Any]]) -> dict[str, Any]:
    indexed = {f["path"] for f in files if Path(f["path"]).suffix.lower() in CODE_EXTENSIONS}
    tracked_raw = git(repo, "ls-files")
    if tracked_raw is None:
        return {
            "basis": "unavailable",
            "reason": "git ls-files failed (not a git repo or git missing)",
            "indexed_code_files": len(indexed),
            "tracked_code_files": None,
            "missing": [],
            "ratio_pct": None,
        }
    tracked = {
        line.strip()
        for line in tracked_raw.splitlines()
        if Path(line).suffix.lower() in CODE_EXTENSIONS
    }
    covered = tracked & indexed
    extra = sorted(indexed - tracked)
    missing = sorted(tracked - indexed)
    return {
        "basis": "git",
        "tracked_code_files": len(tracked),
        "indexed_code_files": len(indexed),
        "covered_code_files": len(covered),
        "missing": missing,
        "indexed_untracked": extra,
        "ratio_pct": pct(len(covered), len(tracked)),
    }


def layers(files: list[dict[str, Any]], depth: int, include_tests: bool) -> list[dict[str, Any]]:
    buckets: dict[str, dict[str, Any]] = {}
    for f in files:
        if not include_tests and is_test(f["path"]):
            continue
        key = layer_of(f["path"], depth)
        b = buckets.setdefault(
            key, {"path": key, "files": 0, "symbols": 0, "languages": Counter()}
        )
        b["files"] += 1
        b["symbols"] += int(f["node_count"] or 0)
        b["languages"][f["language"] or "unknown"] += 1
    out = []
    for b in buckets.values():
        out.append(
            {
                "path": b["path"],
                "files": b["files"],
                "symbols": b["symbols"],
                "languages": dict(b["languages"]),
            }
        )
    out.sort(key=lambda x: (-x["symbols"], x["path"]))
    return out


def file_coupling(con: sqlite3.Connection, include_tests: bool) -> list[dict[str, Any]]:
    rows = con.execute(
        """
        SELECT n.file_path AS path,
               COUNT(DISTINCT s.file_path) AS inbound_files,
               COUNT(*) AS inbound_edges
        FROM edges e
        JOIN nodes n ON n.id = e.target
        JOIN nodes s ON s.id = e.source
        WHERE n.kind = 'file'
          AND e.kind <> 'contains'
          AND s.file_path <> n.file_path
        GROUP BY n.file_path
        ORDER BY inbound_files DESC, inbound_edges DESC
        """
    ).fetchall()
    out = [dict(r) for r in rows]
    if not include_tests:
        out = [r for r in out if not is_test(r["path"])]
    return out


def symbol_coupling(
    con: sqlite3.Connection, limit: int, include_tests: bool
) -> list[dict[str, Any]]:
    rows = con.execute(
        """
        SELECT n.id AS id, n.kind AS kind, n.name AS name,
               n.qualified_name AS qualified_name, n.file_path AS path,
               COUNT(DISTINCT s.file_path) AS caller_files,
               COUNT(*) AS inbound_edges
        FROM edges e
        JOIN nodes n ON n.id = e.target
        JOIN nodes s ON s.id = e.source
        WHERE n.kind NOT IN ('file', 'import', 'route', 'property')
          AND e.kind <> 'contains'
          AND s.file_path <> n.file_path
        GROUP BY n.id
        ORDER BY caller_files DESC, inbound_edges DESC
        LIMIT ?
        """,
        (limit * 4,),
    ).fetchall()
    out = [dict(r) for r in rows]
    if not include_tests:
        out = [r for r in out if not is_test(r["path"])]
    return out[:limit]


def directory_coupling(
    con: sqlite3.Connection, files: list[dict[str, Any]], depth: int
) -> list[dict[str, Any]]:
    layer_by_path = {f["path"]: layer_of(f["path"], depth) for f in files}
    rows = con.execute(
        """
        SELECT s.file_path AS src, n.file_path AS dst
        FROM edges e
        JOIN nodes s ON s.id = e.source
        JOIN nodes n ON n.id = e.target
        WHERE n.kind = 'file'
          AND e.kind IN ('imports', 'references', 'extends')
          AND s.file_path <> n.file_path
        """
    ).fetchall()
    weights: Counter[tuple[str, str]] = Counter()
    for row in rows:
        src_layer = layer_by_path.get(row["src"])
        dst_layer = layer_by_path.get(row["dst"])
        if not src_layer or not dst_layer or src_layer == dst_layer:
            continue
        weights[(src_layer, dst_layer)] += 1
    return [
        {"from": a, "to": b, "edges": n}
        for (a, b), n in sorted(weights.items(), key=lambda kv: (-kv[1], kv[0]))
    ]


def routes(con: sqlite3.Connection, include_tests: bool = False) -> dict[str, Any]:
    """Split route nodes into HTTP endpoints, non-HTTP routes and test routes.

    Classification is by node name shape, not by directory: CodeGraph records
    both ``"POST /api/x"`` style HTTP routes and ``"/dashboard"`` style UI
    routes as ``kind = 'route'``. Routes declared inside test files are kept in
    their own bucket: they inflate the API surface without being one.
    """
    rows = con.execute(
        "SELECT name, file_path, start_line FROM nodes WHERE kind = 'route'"
    ).fetchall()
    out: dict[str, Any] = {
        "http": {"total": 0, "by_method": {}, "by_prefix": {}, "routes": []},
        "non_http": {"total": 0, "routes": []},
        "test_defined": {"total": 0, "routes": []},
    }

    def add(bucket: dict[str, Any], entry: dict[str, Any], name: str) -> None:
        bucket["routes"].append(entry)
        match = HTTP_METHOD_RE.match(name)
        if not match:
            return
        method, route_path = match.groups()
        bucket["by_method"][method] = bucket.get("by_method", {}).get(method, 0) + 1
        parts = [p for p in route_path.split("/") if p]
        prefix = "/" + "/".join(parts[:2]) if len(parts) >= 2 else "/" + (parts[0] if parts else "")
        bucket["by_prefix"][prefix] = bucket.get("by_prefix", {}).get(prefix, 0) + 1

    for row in rows:
        entry = {"name": row["name"], "file": row["file_path"], "line": row["start_line"]}
        is_http = bool(HTTP_METHOD_RE.match(row["name"]))
        if is_test(row["file_path"]) and not include_tests:
            out["test_defined"]["routes"].append(entry)
            continue
        add(out["http" if is_http else "non_http"], entry, row["name"])

    for key in ("http", "non_http", "test_defined"):
        out[key]["total"] = len(out[key]["routes"])
    for key in ("http", "test_defined"):
        out[key]["by_method"] = dict(
            sorted(out[key].get("by_method", {}).items(), key=lambda kv: -kv[1])
        )
        out[key]["by_prefix"] = dict(
            sorted(out[key].get("by_prefix", {}).items(), key=lambda kv: -kv[1])
        )
    out["total"] = len(rows)
    return out


def import_cycles(con: sqlite3.Connection, limit: int = 20) -> dict[str, Any]:
    rows = con.execute(
        """
        SELECT s.file_path AS src, n.file_path AS dst
        FROM edges e
        JOIN nodes s ON s.id = e.source
        JOIN nodes n ON n.id = e.target
        WHERE n.kind = 'file' AND e.kind = 'imports' AND s.file_path <> n.file_path
        """
    ).fetchall()
    graph: dict[str, list[str]] = defaultdict(list)
    for row in rows:
        graph[row["src"]].append(row["dst"])
    sccs = tarjan_scc(graph)
    cycles = [sorted(component) for component in sccs if len(component) > 1]
    cycles.sort(key=lambda c: (-len(c), c[0] if c else ""))
    return {
        "edge_kind": "imports",
        "components": cycles[:limit],
        "count": len(cycles),
        "largest": max((len(c) for c in cycles), default=0),
    }


def tarjan_scc(graph: dict[str, list[str]]) -> list[list[str]]:
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    on_stack: set[str] = set()
    stack: list[str] = []
    result: list[list[str]] = []
    counter = 0

    nodes = set(graph) | {dst for dsts in graph.values() for dst in dsts}
    for root in sorted(nodes):
        if root in index:
            continue
        work: list[tuple[str, int]] = [(root, 0)]
        while work:
            node, child_idx = work.pop()
            if child_idx == 0:
                index[node] = low[node] = counter
                counter += 1
                stack.append(node)
                on_stack.add(node)
            children = sorted(set(graph.get(node, [])))
            recursed = False
            for i in range(child_idx, len(children)):
                child = children[i]
                if child not in index:
                    work.append((node, i + 1))
                    work.append((child, 0))
                    recursed = True
                    break
                if child in on_stack:
                    low[node] = min(low[node], index[child])
            if recursed:
                continue
            if low[node] == index[node]:
                component = []
                while True:
                    member = stack.pop()
                    on_stack.discard(member)
                    component.append(member)
                    if member == node:
                        break
                result.append(component)
            if work:
                parent, _ = work[-1]
                low[parent] = min(low[parent], low[node])
    return result


def orphan_files(
    con: sqlite3.Connection, files: list[dict[str, Any]], include_tests: bool
) -> list[dict[str, Any]]:
    rows = con.execute(
        """
        SELECT f.path AS path
        FROM files f
        WHERE NOT EXISTS (
            SELECT 1 FROM edges e
            JOIN nodes n ON n.id = e.target
            WHERE n.file_path = f.path
        )
        ORDER BY f.path
        """
    ).fetchall()
    out = []
    for row in rows:
        path = row["path"]
        name = path.rsplit("/", 1)[-1]
        reason = None
        if is_test(path):
            reason = "test"
        elif is_entry(path):
            reason = "entrypoint"
        elif not include_tests:
            continue
        out.append({"path": path, "name": name, "reason": reason or "unreferenced"})
    return out


def entry_points(files: list[dict[str, Any]]) -> list[str]:
    return sorted(
        f["path"]
        for f in files
        if is_entry(f["path"]) and not is_test(f["path"])
    )


def test_surface(files: list[dict[str, Any]]) -> dict[str, Any]:
    by_area: Counter[str] = Counter()
    total = 0
    for f in files:
        path = f["path"]
        if not is_test(path):
            continue
        total += 1
        parts = path.split("/")
        area = "/".join(parts[:2]) if len(parts) > 1 else "(root)"
        by_area[area] += 1
    return {
        "test_files": total,
        "code_files": sum(1 for f in files if not is_test(f["path"])),
        "by_area": dict(by_area.most_common()),
    }


def resolve_symbol(con: sqlite3.Connection, needle: str, file_filter: str | None) -> list[sqlite3.Row]:
    sql = """
        SELECT id, kind, name, qualified_name, file_path, start_line
        FROM nodes
        WHERE (id = ? OR qualified_name = ? OR name = ?)
          AND kind NOT IN ('file', 'import')
    """
    params: list[Any] = [needle, needle, needle]
    if file_filter:
        sql += " AND file_path LIKE ?"
        params.append(f"%{file_filter}%")
    rows = con.execute(sql, params).fetchall()
    if not rows:
        sql = """
            SELECT id, kind, name, qualified_name, file_path, start_line
            FROM nodes
            WHERE name LIKE ?
              AND kind NOT IN ('file', 'import')
        """
        params = [f"%{needle}%"]
        if file_filter:
            sql += " AND file_path LIKE ?"
            params.append(f"%{file_filter}%")
        sql += " ORDER BY LENGTH(name), name LIMIT 10"
        rows = con.execute(sql, params).fetchall()
    return rows


def trace_flow(con: sqlite3.Connection, symbol_id: str, depth: int) -> dict[str, Any]:
    seen = {symbol_id}
    frontier = [symbol_id]
    emitted: set[tuple[str, str]] = set()
    files_by_id: dict[str, str] = {}
    steps: list[dict[str, Any]] = []
    for level in range(depth):
        next_frontier: list[str] = []
        for node_id in frontier:
            rows = con.execute(
                """
                SELECT n.id, n.kind, n.name, n.file_path, n.start_line, e.kind AS edge_kind
                FROM edges e JOIN nodes n ON n.id = e.target
                WHERE e.source = ? AND e.kind IN ('calls', 'instantiates', 'decorates')
                ORDER BY n.name
                """,
                (node_id,),
            ).fetchall()
            for row in rows:
                if (node_id, row["id"]) in emitted:
                    continue
                emitted.add((node_id, row["id"]))
                files_by_id[row["id"]] = row["file_path"]
                steps.append(
                    {
                        "level": level + 1,
                        "from": node_id,
                        "from_file": files_by_id.get(node_id),
                        "to": row["id"],
                        "kind": row["kind"],
                        "name": row["name"],
                        "file": row["file_path"],
                        "line": row["start_line"],
                        "edge": row["edge_kind"],
                    }
                )
                if row["id"] not in seen:
                    seen.add(row["id"])
                    next_frontier.append(row["id"])
        frontier = next_frontier
        if not frontier:
            break
    files = sorted({s["file"] for s in steps})
    return {"steps": steps, "files": files, "node_count": len(seen)}


def build_facts(repo: Path, con: sqlite3.Connection, opts: argparse.Namespace) -> dict[str, Any]:
    files = load_files(con)
    stats = index_stats(con)
    covered = coverage(repo, files)
    layers_out = layers(files, opts.layer_depth, opts.include_tests)
    coupling = file_coupling(con, opts.include_tests)
    dirs = directory_coupling(con, files, opts.layer_depth)
    routes_out = routes(con, opts.include_tests)
    cycles_out = import_cycles(con)
    orphans = orphan_files(con, files, opts.include_tests)
    gods_files = [c for c in coupling if not is_test(c["path"])][: opts.top]
    gods_symbols = symbol_coupling(con, opts.top, opts.include_tests)
    indexed_commit = meta_value(con, "indexed_at_commit")
    head = git(repo, "rev-parse", "HEAD")

    facts = {
        "meta": {
            "generated_by": "architecture_map.py",
            "repo": str(repo),
            "schema_version": opts.schema_version,
            "indexed_commit": indexed_commit,
            "git_head": head,
            "stale": bool(indexed_commit and head and indexed_commit != head),
            "index_state": meta_value(con, "index_state"),
            "indexer_version": meta_value(con, "indexed_with_version"),
            "basis": "sql",
        },
        "index": stats,
        "coverage": covered,
        "layers": layers_out,
        "coupling": {"directory_edges": dirs, "file_fanin": coupling},
        "gods": {"files": gods_files, "symbols": gods_symbols},
        "routes": routes_out,
        "cycles": cycles_out,
        "orphans": {
            "total": len(orphans),
            "items": orphans[: opts.top * 4],
            "reason_counts": dict(Counter(o["reason"] for o in orphans).most_common()),
        },
        "entrypoints": entry_points(files)[: opts.top * 2],
        "tests": test_surface(files),
    }
    if opts.timestamp:
        from datetime import datetime, timezone

        facts["meta"]["generated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    return facts


# --------------------------------------------------------------------------
# renderers
# --------------------------------------------------------------------------
def md_table(headers: list[str], rows: Iterable[Iterable[Any]]) -> str:
    lines = ["| " + " | ".join(headers) + " |", "|" + "|".join(["---"] * len(headers)) + "|"]
    for row in rows:
        lines.append("| " + " | ".join(str(c) for c in row) + " |")
    return "\n".join(lines)


def render_markdown(facts: dict[str, Any]) -> str:
    idx = facts["index"]
    cov = facts["coverage"]
    if cov.get("basis") == "git":
        coverage_text = (
            f"{cov['covered_code_files']}/{cov['tracked_code_files']} code files "
            f"({cov['ratio_pct']}%)"
        )
        if cov.get("indexed_untracked"):
            coverage_text += f" + {len(cov['indexed_untracked'])} indexed but untracked"
    else:
        coverage_text = f"{cov.get('indexed_code_files', '?')} code files (git unavailable)"
    out: list[str] = []

    out.append("## Index")
    out.append("")
    out.append(md_table(
        ["Metric", "Value"],
        [
            ["Files", idx["files"]],
            ["Nodes", idx["nodes"]],
            ["Edges", idx["edges"]],
            ["Coverage", coverage_text],
            ["Indexed commit", facts["meta"]["indexed_commit"] or "unknown"],
            ["Stale vs HEAD", "yes" if facts["meta"]["stale"] else "no"],
        ],
    ))

    out.append("\n## Layers\n")
    out.append(md_table(
        ["Layer", "Files", "Symbols"],
        [[l["path"], l["files"], l["symbols"]] for l in facts["layers"][:20]],
    ))

    if facts.get("entrypoints"):
        out.append("\n## Entry points\n")
        out.append(", ".join(f"`{p}`" for p in facts["entrypoints"][:12]))

    out.append("\n## File coupling (inbound, tests excluded)\n")
    out.append(md_table(
        ["File", "Inbound files", "Inbound edges"],
        [[c["path"], c["inbound_files"], c["inbound_edges"]] for c in facts["gods"]["files"]],
    ))

    out.append("\n## Symbol coupling (distinct caller files)\n")
    out.append(md_table(
        ["Symbol", "Kind", "Caller files", "Edges", "Path"],
        [[f"`{s['name']}`", s["kind"], s["caller_files"], s["inbound_edges"], f"`{s['path']}`"]
         for s in facts["gods"]["symbols"]],
    ))

    bk = facts["routes"]["http"]
    out.append("\n## API surface\n")
    out.append(f"HTTP routes: {bk['total']} | non-HTTP routes: {facts['routes']['non_http']['total']} | test-defined routes excluded: {facts['routes']['test_defined']['total']}")
    out.append("")
    out.append(md_table(["Prefix", "Routes"], list(bk["by_prefix"].items())[:20]))
    out.append("")
    out.append(md_table(["Method", "Routes"], list(bk["by_method"].items())))

    out.append("\n## Import cycles\n")
    if facts["cycles"]["count"] == 0:
        out.append("None found.")
    else:
        out.append(f"{facts['cycles']['count']} components, largest {facts['cycles']['largest']} files.")
        out.append("")
        out.append(md_table(
            ["Component"],
            [[" -> ".join(c)] for c in facts["cycles"]["components"][:10]],
        ))

    out.append("\n## Orphans\n")
    out.append(md_table(
        ["Reason", "Files"],
        list(facts["orphans"]["reason_counts"].items()),
    ))

    out.append("\n## Tests\n")
    out.append(md_table(
        ["Area", "Test files"],
        list(facts["tests"]["by_area"].items()),
    ))
    return "\n".join(out)


def render_graph_mermaid(facts: dict[str, Any], top: int) -> str:
    edges = facts["coupling"]["directory_edges"][:top]
    nodes: list[str] = []
    for e in edges:
        for key in (e["from"], e["to"]):
            if key not in nodes:
                nodes.append(key)
    nodes = nodes[:15]
    ids = {n: mermaid_id(n) for n in nodes}
    lines = ["```mermaid", "flowchart LR"]
    for n in nodes:
        lines.append(f'    {ids[n]}["{n}"]')
    for e in edges:
        if e["from"] in ids and e["to"] in ids:
            lines.append(f'    {ids[e["from"]]} -->|"{e["edges"]}"| {ids[e["to"]]}')
    lines.append("```")
    return "\n".join(lines)


def render_flow_mermaid(flow: dict[str, Any], root_file: str, top_files: int = 8) -> str:
    files: list[str] = [root_file]
    for step in flow["steps"]:
        if step["file"] not in files:
            files.append(step["file"])
    files = files[:top_files]
    alias = {f: f"P{i + 1}" for i, f in enumerate(files)}
    lines = ["```mermaid", "sequenceDiagram", "    autonumber"]
    for f in files:
        lines.append(f'    participant {alias[f]} as {f.rsplit("/", 1)[-1]}')
    emitted: set[tuple[str, str, str]] = set()
    for step in flow["steps"]:
        src_file = step.get("from_file") or root_file
        src = alias.get(src_file)
        dst = alias.get(step["file"])
        key = (src or "", dst or "", step["name"])
        if src and dst and key not in emitted:
            emitted.add(key)
            lines.append(f'    {src}->>{dst}: {step["name"]}')
    lines.append("```")
    return "\n".join(lines)


# --------------------------------------------------------------------------
# commands
# --------------------------------------------------------------------------
def emit(payload: Any, as_json: bool, out: str | None) -> None:
    text = json.dumps(payload, indent=2, ensure_ascii=False) if as_json else str(payload)
    if out:
        Path(out).write_text(text + "\n", encoding="utf-8")
    else:
        print(text)


def cmd_check(args: argparse.Namespace) -> int:
    repo = Path(args.repo).resolve()
    db = find_index(repo)
    con = connect(db)
    version = schema_version(con)
    head = git(repo, "rev-parse", "HEAD")
    indexed = meta_value(con, "indexed_at_commit")
    report = {
        "repo": str(repo),
        "index": str(db),
        "schema_version": version,
        "schema_supported": version in SCHEMA_SUPPORTED,
        "index_state": meta_value(con, "index_state"),
        "indexer_version": meta_value(con, "indexed_with_version"),
        "indexed_commit": indexed,
        "git_head": head,
        "stale": bool(indexed and head and indexed != head),
        "files": con.execute("SELECT COUNT(*) FROM files").fetchone()[0],
        "nodes": con.execute("SELECT COUNT(*) FROM nodes").fetchone()[0],
        "edges": con.execute("SELECT COUNT(*) FROM edges").fetchone()[0],
    }
    if args.json:
        emit(report, True, None)
    else:
        print(f"repo         {report['repo']}")
        print(f"index        {report['index']}")
        print(f"schema       {version} {'ok' if report['schema_supported'] else 'UNSUPPORTED'}")
        print(f"indexer      {report['indexer_version']} ({report['index_state']})")
        print(f"files/nodes  {report['files']} / {report['nodes']} / {report['edges']} edges")
        print(f"commit       indexed {indexed or '?'} vs head {head or '?'}")
        if report["stale"]:
            print("warning      index is stale; run `codegraph sync` before mapping")
    if version not in SCHEMA_SUPPORTED and not args.allow_schema:
        print(
            f"error: schema {version} is not supported (known: {sorted(SCHEMA_SUPPORTED)}); "
            "use --allow-schema to proceed at your own risk",
            file=sys.stderr,
        )
        return 3
    return 0


def _prepare(args: argparse.Namespace) -> tuple[Path, sqlite3.Connection]:
    repo = Path(args.repo).resolve()
    con = connect(find_index(repo))
    version = schema_version(con)
    if version not in SCHEMA_SUPPORTED and not args.allow_schema:
        raise Fatal(
            f"schema {version} not supported (known {sorted(SCHEMA_SUPPORTED)}); "
            "pass --allow-schema to override",
            3,
        )
    args.schema_version = version
    return repo, con


def trim_facts(facts: dict[str, Any], top: int) -> dict[str, Any]:
    """Reduce the fact sheet to what an agent needs to read in one pass."""
    trimmed = json.loads(json.dumps(facts))
    trimmed["coupling"]["file_fanin"] = trimmed["coupling"]["file_fanin"][: top * 3]
    trimmed["coupling"]["directory_edges"] = trimmed["coupling"]["directory_edges"][:40]
    for origin in ("http", "non_http", "test_defined"):
        trimmed["routes"][origin].pop("routes", None)
    trimmed["orphans"]["items"] = trimmed["orphans"]["items"][: top * 2]
    return trimmed


def cmd_facts(args: argparse.Namespace) -> int:
    repo, con = _prepare(args)
    facts = build_facts(repo, con, args)
    if args.json:
        print(json.dumps(trim_facts(facts, args.top), indent=2, ensure_ascii=False))
    else:
        print(render_markdown(facts))
    if args.out:
        Path(args.out).write_text(
            json.dumps(facts, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        print(f"wrote {args.out}", file=sys.stderr)
    if args.md:
        Path(args.md).write_text(render_markdown(facts) + "\n", encoding="utf-8")
        print(f"wrote {args.md}", file=sys.stderr)
    return 0


def cmd_routes(args: argparse.Namespace) -> int:
    _, con = _prepare(args)
    data = routes(con, args.include_tests)
    if args.origin != "all":
        data = {"total": data[args.origin]["total"], **data[args.origin]}
    emit(data, True, args.out)
    return 0


def cmd_gods(args: argparse.Namespace) -> int:
    _, con = _prepare(args)
    files = load_files(con)
    payload = {
        "files": file_coupling(con, args.include_tests)[: args.top],
        "symbols": symbol_coupling(con, args.top, args.include_tests),
        "peer_count": len(files),
    }
    if args.json:
        emit(payload, True, args.out)
    else:
        print("Files by inbound coupling (test-excluded):")
        for c in payload["files"]:
            print(f"  {c['inbound_files']:5}  {c['inbound_edges']:6}  {c['path']}")
        print("\nSymbols by distinct caller files (test-excluded):")
        for s in payload["symbols"]:
            print(f"  {s['caller_files']:5}  {s['inbound_edges']:6}  {s['kind']:9} {s['name']}  ({s['path']})")
    return 0


def cmd_cycles(args: argparse.Namespace) -> int:
    _, con = _prepare(args)
    data = import_cycles(con)
    if args.json:
        emit(data, True, args.out)
    else:
        print(f"{data['count']} import cycle component(s), largest {data['largest']} files")
        for component in data["components"]:
            print("  " + " -> ".join(component))
    return 0


def cmd_flow(args: argparse.Namespace) -> int:
    _, con = _prepare(args)
    matches = resolve_symbol(con, args.symbol, args.file)
    if not matches:
        raise Fatal(f"symbol not found: {args.symbol}", 2)
    if len({m["id"] for m in matches}) > 1 and not args.file:
        print(f"ambiguous ({len(matches)} matches), use --file:", file=sys.stderr)
        for m in matches:
            print(f"  {m['kind']:9} {m['name']}  {m['file_path']}:{m['start_line']}", file=sys.stderr)
    root = matches[0]
    flow = trace_flow(con, root["id"], args.depth)
    payload = {
        "root": {
            "name": root["name"],
            "kind": root["kind"],
            "file": root["file_path"],
            "line": root["start_line"],
        },
        **flow,
    }
    if args.mermaid:
        print(render_flow_mermaid(flow, root["file_path"]))
        return 0
    if args.json:
        emit(payload, True, args.out)
        return 0
    print(f"{root['name']} ({root['file_path']}:{root['start_line']})")
    for step in flow["steps"]:
        indent = "  " * step["level"]
        print(f"{indent}-> {step['name']}  {step['file']}:{step['line']} [{step['edge']}]")
    print(f"\n{flow['node_count']} nodes across {len(flow['files'])} files")
    return 0


def cmd_graph(args: argparse.Namespace) -> int:
    repo, con = _prepare(args)
    files = load_files(con)
    edges = directory_coupling(con, files, args.layer_depth)
    if args.mermaid:
        print(render_graph_mermaid({"coupling": {"directory_edges": edges}}, args.top))
        return 0
    if args.json:
        emit({"directory_edges": edges[: args.top]}, True, args.out)
        return 0
    for e in edges[: args.top]:
        print(f"{e['edges']:5}  {e['from']} -> {e['to']}")
    return 0


# --------------------------------------------------------------------------
# entrypoint
# --------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--repo", default=".", help="project root (default: cwd)")
    common.add_argument("--allow-schema", action="store_true", help="ignore schema mismatch")
    common.add_argument("--out", help="write output to this file")

    parser = argparse.ArgumentParser(
        prog="architecture_map.py",
        description="Deterministic architecture facts from a CodeGraph index.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("facts", parents=[common], help="full fact sheet")
    p.add_argument("--json", action="store_true", help="JSON to stdout (default)")
    p.add_argument("--md", help="also write Markdown fragments here")
    p.add_argument("--top", type=int, default=12)
    p.add_argument("--layer-depth", type=int, default=3)
    p.add_argument("--include-tests", action="store_true")
    p.add_argument("--timestamp", action="store_true")
    p.set_defaults(func=cmd_facts)

    p = sub.add_parser("routes", parents=[common], help="route inventory")
    p.add_argument("--origin", choices=["all", "http", "non_http", "test_defined"], default="all")
    p.add_argument("--include-tests", action="store_true")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_routes)

    p = sub.add_parser("gods", parents=[common], help="coupling ranking")
    p.add_argument("--top", type=int, default=12)
    p.add_argument("--json", action="store_true")
    p.add_argument("--include-tests", action="store_true")
    p.set_defaults(func=cmd_gods)

    p = sub.add_parser("cycles", parents=[common], help="import cycles")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_cycles)

    p = sub.add_parser("flow", parents=[common], help="call chain from a symbol")
    p.add_argument("symbol")
    p.add_argument("--depth", type=int, default=3)
    p.add_argument("--file", help="narrow by file path suffix")
    p.add_argument("--json", action="store_true")
    p.add_argument("--mermaid", action="store_true")
    p.set_defaults(func=cmd_flow)

    p = sub.add_parser("graph", parents=[common], help="directory coupling graph")
    p.add_argument("--top", type=int, default=15)
    p.add_argument("--layer-depth", type=int, default=3)
    p.add_argument("--json", action="store_true")
    p.add_argument("--mermaid", action="store_true")
    p.set_defaults(func=cmd_graph)

    p = sub.add_parser("check", parents=[common], help="schema and freshness guard")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_check)
    return parser


def main(argv: list[str] | None = None) -> int:
    configure_stdout()
    args = build_parser().parse_args(argv)
    try:
        return int(args.func(args))
    except Fatal as exc:
        print(f"error: {exc}", file=sys.stderr)
        return exc.code
    except sqlite3.Error as exc:
        print(f"error: index unreadable: {exc}", file=sys.stderr)
        return 4


if __name__ == "__main__":
    raise SystemExit(main())
