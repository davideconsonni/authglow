from __future__ import annotations

import json
import re
from pathlib import Path

from conftest import SKILL, run_script


def make_repo(root: Path) -> None:
    (root / "backend").mkdir(parents=True)
    (root / "frontend").mkdir()
    (root / "backend" / "app.py").write_text(
        "from fastapi import FastAPI\napp = FastAPI()\n\n@app.post('/login')\ndef login():\n    return {'ok': True}\n\n"
        "@app.get('/health')\ndef health():\n    return {'ok': True}\n\nif __name__ == '__main__':\n    main()\n",
        encoding="utf-8",
    )
    (root / "backend" / "tasks.py").write_text(
        "@celery.task\ndef send_email():\n    pass\n", encoding="utf-8"
    )
    (root / "backend" / "cli.py").write_text(
        "import argparse\nparser = argparse.ArgumentParser()\nparser.add_argument('--user')\n",
        encoding="utf-8",
    )
    (root / "backend" / "migrations").mkdir()
    (root / "backend" / "migrations" / "0001_init.py").write_text("# migration\n", encoding="utf-8")
    (root / "frontend" / "package.json").write_text(
        json.dumps({"scripts": {"dev": "vite", "build": "vite build"}, "bin": {"app": "cli.js"}}),
        encoding="utf-8",
    )
    (root / "frontend" / "routes.js").write_text(
        "router.get('/profile', handler)\n", encoding="utf-8"
    )
    (root / "pyproject.toml").write_text("[project]\nname='x'\n", encoding="utf-8")


def test_inventory_detects_surfaces_and_emits_compact_summary(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    make_repo(root)
    out = root / "docs" / "retrace"
    proc = run_script("inventory.py", str(root), "--out", str(out))
    assert proc.returncode == 0, proc.stderr
    summary = json.loads(proc.stdout)
    for kind in ("route", "job", "cli", "migration", "entrypoint"):
        assert summary["counts"].get(kind, 0) >= 1, (kind, summary["counts"])
    data = json.loads((out / "inventory.json").read_text(encoding="utf-8"))
    values = {s["value"] for s in data["surfaces"]}
    assert "POST /login" in values
    assert "GET /profile" in values
    assert any("npm script dev" in v for v in values)
    assert any("send_email" in v for v in values)
    assert summary["scale"]["delegate"] is False
    assert "surfaces" not in summary


def test_inventory_query_returns_slice(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    make_repo(root)
    out = root / "docs" / "retrace"
    run_script("inventory.py", str(root), "--out", str(out))
    proc = run_script(
        "inventory.py", "--inventory", str(out / "inventory.json"), "--query", "login", "--kind", "route"
    )
    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout)
    assert data["total"] == 1
    assert data["surfaces"][0]["value"] == "POST /login"


def test_render_generates_shareable_offline_map_with_svg(workspace_factory) -> None:
    root, workspace = workspace_factory()
    proc = run_script("retrace.py", "render", str(workspace), "--root", str(root))
    assert proc.returncode == 0, proc.stderr
    html = (workspace / "map.html").read_text(encoding="utf-8")
    assert "<svg" in html and "Issue session" in html
    assert "<script src" not in html
    assert "https://" not in html and "http://cdn" not in html
    assert (workspace / "functional-document.md").is_file()
    assert "FR-01" in (workspace / "functional-document.md").read_text(encoding="utf-8")


def test_init_workspace_creates_resumable_scaffold(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    make_repo(root)
    out = root / "docs" / "retrace"
    proc = run_script(
        "retrace.py", "init-workspace", "--out", str(out), "--root", str(root),
        "--mode", "feature", "--scope", "login", "--queue", "sign-in",
    )
    assert proc.returncode == 0, proc.stderr
    assert (out / "progress.json").is_file()
    assert (out / "capabilities").is_dir()
    assert (out / "map.html").is_file()
    assert (out / "README.md").is_file()


def test_skill_md_is_short_and_portable() -> None:
    text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    words = len(text.split())
    assert words < 700, f"SKILL.md has {words} words"
    assert ".claude/skills" not in text
    assert "Done when" in text
    description = re.search(r"^description:\s*(.+)$", text, re.M)
    assert description and len(description.group(1)) < 220


def test_scripts_do_not_hardcode_claude_skill_path() -> None:
    for path in (SKILL / "scripts").rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert ".claude/skills" not in text, path
    assert not list((SKILL / "scripts").rglob("__pycache__"))
