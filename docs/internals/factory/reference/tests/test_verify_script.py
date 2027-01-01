"""Tests for the unified verification gate script."""

from __future__ import annotations

from pathlib import Path

from scripts import verify
from scripts.factory import loop as factory_loop


def _names(checks: list[verify.Check]) -> list[str]:
    return [check.name for check in checks]


def test_full_plan_covers_every_lane() -> None:
    checks = verify.build_plan("full", [], [], python="python")
    assert _names(checks) == [
        "backend",
        "migrations",
        "frontend-typecheck",
        "frontend-lint",
        "frontend-build",
        "frontend-tests",
        "docs",
    ]


def test_affected_frontend_change_skips_backend_and_docs() -> None:
    checks = verify.build_plan("affected", ["frontend/src/App.tsx"], [], python="python")
    assert _names(checks) == [
        "frontend-typecheck",
        "frontend-lint",
        "frontend-tests",
    ]
    assert "related" in checks[-1].label.lower()


def test_affected_backend_test_change_runs_only_that_test() -> None:
    checks = verify.build_plan("affected", ["backend/tests/unit/test_rbac.py"], [], python="python")
    assert _names(checks) == ["backend"]
    assert "tests/unit/test_rbac.py" in checks[0].cmd


def test_affected_plan_unions_codegraph_selection(monkeypatch) -> None:
    monkeypatch.setattr(
        verify.affected,
        "codegraph_affected_tests",
        lambda files: {"tests/unit/test_admin_settings.py"},
    )
    checks = verify.build_plan(
        "affected", ["backend/authglow/services/rbac.py"], [], python="python"
    )
    backend = next(check for check in checks if check.name == "backend")
    assert "tests/unit/test_admin_settings.py" in backend.cmd


def test_affected_rbac_service_change_is_local_not_full_unit() -> None:
    checks = verify.build_plan(
        "affected", ["backend/authglow/services/rbac.py"], [], python="python"
    )
    backend = next(check for check in checks if check.name == "backend")
    assert "tests/unit/test_rbac.py" in backend.cmd
    assert "tests/unit" not in backend.cmd
    assert "tests/conformance" not in backend.cmd


def test_delta_plan_includes_previously_failed_nodes() -> None:
    node = "tests/unit/test_admin_settings.py::TestX::test_field_meta"
    checks = verify.build_plan(
        "delta",
        ["backend/authglow/services/rbac.py"],
        [node],
        python="python",
    )
    assert _names(checks) == ["backend"]
    assert node in checks[0].cmd


def test_delta_plan_drops_node_already_covered_by_selected_file() -> None:
    node = "tests/unit/test_rbac.py::TestInitializeDefaults::test_initialize_defaults"
    checks = verify.build_plan(
        "delta",
        ["backend/tests/unit/test_rbac.py"],
        [node],
        python="python",
    )
    assert "tests/unit/test_rbac.py" in checks[0].cmd
    assert node not in checks[0].cmd


def test_delta_core_change_runs_only_mapped_invariants() -> None:
    checks = verify.build_plan(
        "delta",
        ["backend/authglow/core/config.py"],
        [],
        python="python",
    )
    backend = next(check for check in checks if check.name == "backend")
    assert "tests/unit/test_admin_settings.py" in backend.cmd
    assert "tests/unit" not in backend.cmd
    assert "tests/integration" not in backend.cmd
    assert "tests/conformance" not in backend.cmd


def test_delta_api_change_does_not_expand_to_whole_integration_folder() -> None:
    checks = verify.build_plan(
        "delta",
        ["backend/authglow/api/oidc.py"],
        [],
        python="python",
    )
    backend = next((check for check in checks if check.name == "backend"), None)
    if backend is not None:
        assert "tests/integration" not in backend.cmd
        assert "tests/unit" not in backend.cmd


def test_delta_plan_skips_docs_and_frontend_for_backend_test_only_delta() -> None:
    checks = verify.build_plan("delta", ["backend/tests/unit/test_rbac.py"], [], python="python")
    assert _names(checks) == ["backend"]


def test_docs_and_migration_triggers() -> None:
    assert verify.docs_relevant(["backend/authglow/api/oidc.py"])
    assert verify.docs_relevant(["backend/authglow/core/config.py"])
    assert verify.docs_relevant(["docs/product/reference/features.md"])
    assert not verify.docs_relevant(["backend/authglow/services/rbac.py"])
    assert verify.migrations_relevant(["backend/migrations/versions/0014_x.py"])
    assert not verify.migrations_relevant(["backend/authglow/services/rbac.py"])


def test_parse_failed_nodes_and_digest(tmp_path: Path) -> None:
    output = (
        "..F..\n"
        "FAILED tests/unit/test_rbac.py::TestInitializeDefaults::test_initialize_defaults"
        " - AssertionError: assert 10 == 8\n"
        "FAILED tests/unit/test_admin_settings.py::TestX::test_y - AssertionError: boom\n"
        "1 failed, 2 passed\n"
    )
    nodes = verify.parse_failed_nodes(output)
    assert nodes == [
        "tests/unit/test_rbac.py::TestInitializeDefaults::test_initialize_defaults",
        "tests/unit/test_admin_settings.py::TestX::test_y",
    ]

    check = verify.Check(
        name="backend",
        label="Backend tests (affected)",
        cmd=["python", "-m", "pytest"],
        cwd=tmp_path,
    )
    digest = tmp_path / "digest.md"
    verify.write_digest(digest, [verify.CheckResult(check, 1, output)])
    text = digest.read_text(encoding="utf-8")
    assert "Failed check: Backend tests (affected)" in text
    assert "test_initialize_defaults" in text


def test_parse_events_extracts_session_and_summary(tmp_path: Path) -> None:
    events = tmp_path / "events.jsonl"
    lines = [
        '{"type":"text","sessionID":"ses_123","part":{"text":"working"}}',
        '{"type":"tool_use","sessionID":"ses_123","part":{"text":"tool"}}',
        '{"type":"text","sessionID":"ses_123","part":{"text":"done"}}',
    ]
    events.write_text("\n".join(lines) + "\n", encoding="utf-8")
    errors, session_id, summary = factory_loop.parse_events(events)
    assert errors == []
    assert session_id == "ses_123"
    assert summary == "done"


def test_parse_events_reports_errors(tmp_path: Path) -> None:
    events = tmp_path / "events.jsonl"
    events.write_text(
        '{"type":"error","error":"boom"}\n{"type":"text","part":{"text":"hi"}}\n',
        encoding="utf-8",
    )
    errors, _session_id, summary = factory_loop.parse_events(events)
    assert errors == ["boom"]
    assert summary == "hi"


def test_factory_prompts_forbid_full_suite_and_confirmation(tmp_path: Path) -> None:
    loop = factory_loop.FactoryLoop(
        repo_root=tmp_path,
        factory_dir=tmp_path / "factory",
        issue_number="139",
        base_ref="main",
    )
    implement = loop._prompt_for("implement", None)
    assert "do not ask for confirmation" in implement
    assert "never run the full repository suite" in implement
    assert "verify.py --mode affected" not in implement
    assert "CodeGraph is mandatory" in implement
    assert "codegraph_codegraph_explore" in implement
    assert "codegraph_codegraph_node" in implement
    repair = loop._prompt_for("repair", tmp_path / "verify-failure.md")
    assert "Do not delete or weaken" in repair
    assert "not the full suite" in repair
    assert "codegraph_codegraph_explore" in repair
    conflict = loop._prompt_for("conflict", None)
    assert "Resolve all conflicts" in conflict
    assert "Do not modify the gate scripts" in conflict
    assert "codegraph_codegraph_explore" in conflict


def test_format_event_for_log_renders_agent_and_tool_lines() -> None:
    assert (
        factory_loop.format_event_for_log(
            {"type": "text", "part": {"text": "sto scrivendo il file"}}
        )
        == "[agent] sto scrivendo il file"
    )
    tool = factory_loop.format_event_for_log(
        {
            "type": "tool_use",
            "part": {
                "tool": "bash",
                "state": {"input": {"command": "pytest tests/unit/test_x.py"}},
            },
        }
    )
    assert tool == "[tool] bash: pytest tests/unit/test_x.py"
