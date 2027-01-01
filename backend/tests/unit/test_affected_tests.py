"""Tests for the affected-test selector used by CI and the factory."""

from __future__ import annotations

from pathlib import Path

from scripts import affected_tests as affected

KNOWN_TEST_DIRS = {"unit", "integration", "contracts", "conformance", "performance", "load"}


def test_full_scope_matches_ci_default_suites() -> None:
    assert set(affected.DEFAULT_BACKEND_SUITES) == {
        "tests/unit",
        "tests/integration",
        "tests/contracts",
        "tests/conformance",
    }
    assert affected.selected_pytest_paths("FULL", set()) == list(affected.DEFAULT_BACKEND_SUITES)


def test_unit_scope_really_runs_full_unit_suite() -> None:
    paths = affected.selected_pytest_paths("UNIT", {"tests/contracts/test_json_schema.py"})
    assert paths[0] == "tests/unit"
    assert "tests/contracts/test_json_schema.py" in paths


def test_config_change_is_targeted_not_full() -> None:
    scope, selections, _frontend, _ignored = affected.map_files(["backend/authglow/core/config.py"])
    assert scope != "FULL"
    assert "tests/unit/test_admin_settings.py" in selections


def test_core_runtime_change_escalates_to_unit_not_full() -> None:
    scope, selections, _frontend, _ignored = affected.map_files(
        ["backend/authglow/core/executors.py"]
    )
    assert scope == "UNIT"
    paths = affected.selected_pytest_paths(scope, selections)
    assert paths[0] == "tests/unit"
    assert "tests/integration" not in paths


def test_api_change_does_not_escalate_to_full_unit() -> None:
    scope, selections, _frontend, _ignored = affected.map_files(["backend/authglow/api/oidc.py"])
    assert scope == ""
    paths = affected.selected_pytest_paths(scope, selections)
    assert "tests/unit" not in paths
    assert any(path.startswith("tests/integration/") for path in paths)


def test_main_change_selects_integration_not_full_unit() -> None:
    scope, selections, _frontend, _ignored = affected.map_files(["backend/main.py"])
    assert scope == ""
    assert "tests/integration/test_admin_api.py" in selections
    paths = affected.selected_pytest_paths(scope, selections)
    assert "tests/unit" not in paths


def test_rbac_change_selects_guardian_invariant_test() -> None:
    scope, selections, _frontend, _ignored = affected.map_files(
        ["backend/authglow/services/rbac.py"]
    )
    assert scope != "FULL"
    assert "tests/unit/test_rbac.py" in selections


def test_script_change_selects_its_unit_tests() -> None:
    _scope, selections, _frontend, _ignored = affected.map_files(["backend/scripts/verify.py"])
    assert "tests/unit/test_verify_script.py" in selections


def test_changed_contract_test_selects_itself() -> None:
    scope, selections, _frontend, _ignored = affected.map_files(
        ["backend/tests/contracts/test_oauth_contracts.py"]
    )
    assert scope == ""
    assert selections == {"tests/contracts/test_oauth_contracts.py"}


def test_nested_conftest_triggers_full() -> None:
    scope, _selections, _frontend, _ignored = affected.map_files(
        ["backend/tests/contracts/conftest.py"]
    )
    assert scope == "FULL"


def test_parse_codegraph_affected_output_normalizes_and_filters() -> None:
    output = "\n".join(
        [
            "backend/tests/unit/test_rbac.py",
            "/home/runner/work/authglow/authglow/backend/tests/integration/test_x.py",
            "backend/tests/conftest.py",
            "backend/tests/performance/test_jwt_singleton.py",
            "backend/tests/load/test_load.py",
            "frontend/src/App.test.tsx",
            "backend/authglow/services/rbac.py",
            "tests/unit/test_direct.py",
        ]
    )
    assert affected.parse_codegraph_affected_output(output) == {
        "tests/unit/test_rbac.py",
        "tests/integration/test_x.py",
        "tests/unit/test_direct.py",
    }


def test_codegraph_affected_tests_disabled_by_default(monkeypatch) -> None:
    monkeypatch.delenv("VERIFY_CODEGRAPH_AFFECTED", raising=False)
    called: list[object] = []

    def runner(*args: object, **kwargs: object) -> object:
        called.append(args)
        raise AssertionError("codegraph affected must not run when disabled")

    assert (
        affected.codegraph_affected_tests(["backend/authglow/services/rbac.py"], runner=runner)
        == set()
    )
    assert called == []


def test_codegraph_affected_tests_enabled_filters_input(monkeypatch, tmp_path: Path) -> None:
    (tmp_path / ".codegraph").mkdir()
    monkeypatch.setenv("VERIFY_CODEGRAPH_AFFECTED", "1")
    monkeypatch.setattr(affected.shutil, "which", lambda name: "codegraph")
    recorded: dict[str, object] = {}

    class Result:
        returncode = 0
        stdout = "backend/tests/unit/test_admin_settings.py\n"
        stderr = ""

    def runner(cmd: list[str], **kwargs: object) -> Result:
        recorded["cmd"] = cmd
        recorded["input"] = kwargs["input"]
        return Result()

    selected = affected.codegraph_affected_tests(
        ["backend/authglow/services/rbac.py", "backend/tests/unit/test_y.py"],
        repo_root=tmp_path,
        runner=runner,
    )
    assert selected == {"tests/unit/test_admin_settings.py"}
    assert recorded["cmd"][:2] == ["codegraph", "affected"]  # type: ignore[index]
    assert "--depth" in recorded["cmd"]  # type: ignore[operator]
    assert "backend/authglow/services/rbac.py" in str(recorded["input"])
    assert "backend/tests/unit/test_y.py" not in str(recorded["input"])


def test_every_backend_test_directory_is_classified() -> None:
    tests_dir = Path(affected.BACKEND_ROOT) / "tests"
    actual = {
        child.name
        for child in tests_dir.iterdir()
        if child.is_dir() and not child.name.startswith("__")
    }
    assert actual <= KNOWN_TEST_DIRS
    assert {"unit", "integration", "contracts", "conformance"} <= actual
