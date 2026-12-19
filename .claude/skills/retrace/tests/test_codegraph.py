from __future__ import annotations

import json
from pathlib import Path

import pytest

from conftest import run_script
from lib.codegraph import CodeGraphError, affected, call_graph, files, require_codegraph
from lib.locators import LocatorError, resolve_locator


def _write(root: Path, rel: str, text: str) -> None:
    target = root / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")


def _config(root: Path, data: dict) -> None:
    (root / ".fake-codegraph.json").write_text(json.dumps(data), encoding="utf-8")


def _calls(root: Path) -> list[str]:
    path = root / ".fake-codegraph-calls.log"
    return path.read_text(encoding="utf-8").splitlines() if path.is_file() else []


def test_missing_codegraph_cli_stops_inventory_and_workspace_init(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "repo"
    _write(root, "app.py", "def main():\n    return 1\n")
    monkeypatch.setenv("RETRACE_CODEGRAPH", str(tmp_path / "missing-codegraph"))
    inventory = run_script("inventory.py", str(root))
    assert inventory.returncode == 2
    assert "CodeGraph CLI not found" in inventory.stderr

    out = root / "docs" / "retrace"
    init = run_script(
        "retrace.py",
        "init-workspace",
        "--out",
        str(out),
        "--root",
        str(root),
        "--mode",
        "feature",
        "--scope",
        "login",
    )
    assert init.returncode == 2
    assert "CodeGraph CLI not found" in init.stderr
    assert not out.exists()

    validate = run_script("validate_workspace.py", str(out), "--root", str(root))
    assert validate.returncode == 2
    assert "CodeGraph CLI not found" in validate.stderr


def test_uninitialized_codegraph_is_auto_initialized(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    _write(root, "app.py", "def main():\n    return 1\n")
    _config(root, {"requires_init": True, "log": True})
    proc = run_script("inventory.py", str(root))
    assert proc.returncode == 0, proc.stderr
    summary = json.loads(proc.stdout)
    assert summary["tools"]["codegraph_used"] is True
    assert summary["tools"]["codegraph"]["auto_initialized"] is True
    assert (root / ".codegraph" / ".fake-initialized").is_file()
    calls = _calls(root)
    assert any(line.startswith("init ") for line in calls)
    assert not any(line.split()[0] in ("index", "sync", "uninit") for line in calls if line)


def test_stale_and_incomplete_codegraph_index_stop(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    _write(root, "app.py", "def main():\n    return 1\n")
    _config(
        root,
        {
            "log": True,
            "status": {"pendingChanges": {"modified": 1}},
        },
    )
    proc = run_script("inventory.py", str(root))
    assert proc.returncode == 2
    assert "stale" in proc.stderr and "codegraph sync" in proc.stderr
    calls = _calls(root)
    assert calls == ["status -j"]

    other = tmp_path / "other"
    _write(other, "app.py", "def main():\n    return 1\n")
    _config(other, {"status": {"index": {"state": "partial"}}})
    proc2 = run_script("inventory.py", str(other))
    assert proc2.returncode == 2
    assert "incomplete" in proc2.stderr


def test_failed_auto_init_stops(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    _write(root, "app.py", "def main():\n    return 1\n")
    _config(root, {"requires_init": True, "fail_init": True})
    proc = run_script("inventory.py", str(root))
    assert proc.returncode == 2
    assert "auto-init failed" in proc.stderr


def test_locator_uses_codegraph_symbol_and_route_spans(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    _write(
        root,
        "backend/auth.py",
        "# helper line\ndef login():\n    return True\n",
    )
    _write(
        root,
        "backend/routes.py",
        "# routes\n@app.post('/login')\ndef login():\n    return {'ok': True}\n",
    )
    _config(
        root,
        {
            "status": {"nodesByKind": {"function": 1, "route": 1}},
            "nodes": [
                {
                    "id": "function:login",
                    "kind": "function",
                    "name": "login",
                    "qualifiedName": "login",
                    "filePath": "backend/auth.py",
                    "startLine": 1,
                    "endLine": 2,
                },
                {
                    "id": "route:post-login",
                    "kind": "route",
                    "name": "POST /login",
                    "qualifiedName": "backend/routes.py::POST:/login",
                    "filePath": "backend/routes.py",
                    "startLine": 2,
                    "endLine": 2,
                },
            ],
        },
    )
    symbol = resolve_locator(root, "backend", "auth.py", "symbol", "login")
    assert symbol["lines"] == [1, 2]
    route = resolve_locator(root, "backend", "routes.py", "route", "POST /login")
    assert route["lines"] == [2, 4]


def test_ambiguous_codegraph_symbol_requires_explicit_lines(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    _write(root, "src/app.js", "function dup() { return 1; }\nfunction dup() { return 2; }\n")
    _config(
        root,
        {
            "status": {"nodesByKind": {"function": 2}},
            "nodes": [
                {
                    "id": "function:dup-1",
                    "kind": "function",
                    "name": "dup",
                    "qualifiedName": "dup",
                    "filePath": "src/app.js",
                    "startLine": 1,
                    "endLine": 1,
                },
                {
                    "id": "function:dup-2",
                    "kind": "function",
                    "name": "dup",
                    "qualifiedName": "dup",
                    "filePath": "src/app.js",
                    "startLine": 2,
                    "endLine": 2,
                },
            ],
        },
    )
    with pytest.raises(LocatorError, match="ambiguous in CodeGraph"):
        resolve_locator(root, ".", "src/app.js", "symbol", "dup")
    explicit = resolve_locator(root, ".", "src/app.js", "symbol", "dup", [2, 2])
    assert explicit["lines"] == [2, 2]


def test_inventory_merges_codegraph_routes_and_reports_status(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    _write(root, "api/app.py", "register('GET', '/cg-only')\n")
    _write(root, "api/routes.py", "@app.post('/pack-only')\ndef pack_route():\n    return {}\n")
    _config(
        root,
        {
            "status": {
                "nodesByKind": {"route": 1},
                "languages": ["python"],
                "fileCount": 2,
                "nodeCount": 1,
                "edgeCount": 0,
            },
            "nodes": [
                {
                    "id": "route:cg-only",
                    "kind": "route",
                    "name": "GET /cg-only",
                    "filePath": "api/app.py",
                    "startLine": 1,
                    "endLine": 1,
                }
            ],
        },
    )
    proc = run_script("inventory.py", str(root))
    assert proc.returncode == 0, proc.stderr
    summary = json.loads(proc.stdout)
    assert summary["tools"]["codegraph_used"] is True
    assert summary["tools"]["codegraph"]["version"] == "1.6.2-fake"
    assert summary["tools"]["codegraph"]["routes_added"] == 1
    assert summary["tools"]["codegraph"]["languages"] == ["python"]

    out = root / "docs" / "retrace"
    proc2 = run_script("inventory.py", str(root), "--out", str(out))
    assert proc2.returncode == 0, proc2.stderr
    inventory = json.loads((out / "inventory.json").read_text(encoding="utf-8"))
    routes = [s for s in inventory["surfaces"] if s["kind"] == "route"]
    by_value = {s["value"]: s for s in routes}
    assert "GET /cg-only" in by_value
    assert by_value["GET /cg-only"]["source"] == "codegraph"
    assert by_value["GET /cg-only"]["module"] == "api"
    assert "POST /pack-only" in by_value
    assert by_value["POST /pack-only"]["source"] == "pack"


def test_adapter_read_only_helpers(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    _config(
        root,
        {
            "files": [{"path": "app.py", "language": "python", "nodeCount": 1}],
            "callers": {"symbol": "login", "callers": [], "total": 0},
            "affected": {"affected": ["tests/test_app.py"]},
        },
    )
    assert require_codegraph(root)["initialized"] is True
    assert files(root) == [{"path": "app.py", "language": "python", "nodeCount": 1}]
    assert call_graph(root, "callers", "login")["total"] == 0
    assert affected(root, ["app.py"])["affected"] == ["tests/test_app.py"]
    with pytest.raises(CodeGraphError, match="unsupported"):
        call_graph(root, "sync", "login")
