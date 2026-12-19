from __future__ import annotations

import json
from pathlib import Path

from conftest import capability_page, run_script
from lib.receipt import validate_receipt_bytes
from lib.workspace import claim, complete, fail, init_progress, init_state, plan_update


def test_progress_claim_done_and_resume(tmp_path: Path) -> None:
    workspace = tmp_path / "out"
    workspace.mkdir()
    init_progress(workspace, "feature", "sign in", ["sign-in", "logout"])
    data = claim(workspace)
    assert data["in_progress"][0]["slug"] == "sign-in"
    assert data["queue"] == ["logout"]
    # Simulate a fresh process reading progress.json.
    reloaded = json.loads((workspace / "progress.json").read_text(encoding="utf-8"))
    assert reloaded["in_progress"][0]["slug"] == "sign-in"
    done = complete(workspace, "sign-in")
    assert done["done"] == ["sign-in"]
    next_data = claim(workspace)
    assert next_data["in_progress"][0]["slug"] == "logout"
    blocked = fail(workspace, "logout", "missing source")
    assert blocked["blocked"][0]["slug"] == "logout"


def test_progress_cli_roundtrip(tmp_path: Path) -> None:
    workspace = tmp_path / "out"
    workspace.mkdir()
    init_progress(workspace, "quick", "one", ["one"])
    proc = run_script("retrace.py", "progress", str(workspace), "claim")
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout)["in_progress"][0]["slug"] == "one"
    proc = run_script("retrace.py", "progress", str(workspace), "done", "one")
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout)["done"] == ["one"]


def test_init_state_and_plan_update_detect_only_touched_capability(workspace_factory) -> None:
    root, workspace = workspace_factory()
    result = plan_update(workspace, root)
    assert result["affected_capabilities"] == []

    source = root / "backend" / "auth.py"
    source.write_text("def login(username, password):\n    return {'ok': False}\n", encoding="utf-8")
    result = plan_update(workspace, root)
    affected = result["affected_capabilities"]
    assert len(affected) == 1
    assert affected[0]["capability"] == "sign-in"
    assert affected[0]["evidence"][0]["reason"] == "file-changed"

    from lib.workspace import enqueue_plan

    enqueued = enqueue_plan(workspace, result)
    assert enqueued["enqueued"] == ["sign-in"]
    progress = json.loads((workspace / "progress.json").read_text(encoding="utf-8"))
    assert progress["queue"] == ["sign-in"] and progress["done"] == []
    state = json.loads((workspace / ".retrace-state.json").read_text(encoding="utf-8"))
    assert state["capabilities"]["sign-in"]["freshness"] == "needs-review"
    assert claim(workspace)["in_progress"][0]["slug"] == "sign-in"
    complete(workspace, "sign-in")

    _state, errors = init_state(workspace, root)
    assert errors == []
    assert plan_update(workspace, root)["affected_capabilities"] == []


def test_ids_reservation_is_stable_and_global(tmp_path: Path) -> None:
    workspace = tmp_path / "out"
    (workspace / "capabilities").mkdir(parents=True)
    proc = run_script("retrace.py", "ids", str(workspace), "reserve", "--kind", "FR", "--count", "2")
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout)["ids"] == ["FR-01", "FR-02"]
    proc2 = run_script("retrace.py", "ids", str(workspace), "reserve", "--kind", "FR", "--count", "1")
    assert json.loads(proc2.stdout)["ids"] == ["FR-03"]
    r = run_script(
        "retrace.py", "ids", str(workspace), "reserve", "--kind", "R", "--capability", "sign-in", "--count", "2"
    )
    assert json.loads(r.stdout)["ids"] == ["R1", "R2"]


def test_receipt_schema_and_size_cap() -> None:
    receipt = {
        "schema": 1,
        "capability": "sign-in",
        "page": "capabilities/sign-in.md",
        "evidence_count": 2,
        "requirement_ids": ["FR-01"],
        "finding_ids": [],
        "glossary_terms": ["session"],
        "cross_cutting": [],
        "gaps": [],
    }
    raw = json.dumps(receipt).encode("utf-8")
    assert validate_receipt_bytes(raw) == []
    receipt["extra"] = "nope"
    assert any("unexpected keys" in e for e in validate_receipt_bytes(json.dumps(receipt).encode()))
    receipt.pop("extra")
    receipt["finding_ids"] = ["NOPE"]
    assert any("invalid id" in e for e in validate_receipt_bytes(json.dumps(receipt).encode()))
    receipt["finding_ids"] = []
    oversized = json.dumps(receipt, indent=2).encode("utf-8")
    assert any("limit is" in e for e in validate_receipt_bytes(oversized, max_bytes=10))


def test_receipt_cli_rejects_oversized(tmp_path: Path) -> None:
    path = tmp_path / "receipt.json"
    path.write_text("{" + " " * 3000 + "}", encoding="utf-8")
    proc = run_script("retrace.py", "receipt-check", str(path))
    assert proc.returncode == 1
    data = json.loads(proc.stdout)
    assert data["ok"] is False
