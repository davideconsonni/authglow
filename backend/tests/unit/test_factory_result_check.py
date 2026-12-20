"""Tests for the factory result checker (plan update + acceptance criteria)."""

from __future__ import annotations

from pathlib import Path

from scripts import factory_result_check

ISSUE_BODY = """## What to build

Make expiry parsing timezone-safe.

## Acceptance criteria

- [ ] Criterion one
- [ ] Criterion two

## Blocked by

None — can start immediately.
"""

ACCEPTANCE_OK = """- [x] Criterion one
- [x] Criterion two
"""

ISSUE_SPEC = """# Issue

## Acceptance criteria

- [ ] Criterion one
- [ ] Criterion two

## Blocked by

None — can start immediately.
"""


def _repo_with_plan(tmp_path: Path, text: str) -> Path:
    plan = tmp_path / "docs/project/plans/active/example-plan.md"
    plan.parent.mkdir(parents=True, exist_ok=True)
    plan.write_text(text, encoding="utf-8")
    return tmp_path


def test_extract_plan_item_reads_declared_id() -> None:
    body = "## What to build\n\nPlan item: RBAC-01\n"
    assert factory_result_check.extract_plan_item(body) == "RBAC-01"
    assert factory_result_check.extract_plan_item("no marker here") is None


def test_validate_acceptance_accepts_matching_checked_criteria() -> None:
    assert factory_result_check.validate_acceptance(ISSUE_BODY, ACCEPTANCE_OK) == []


def test_validate_acceptance_rejects_unchecked_or_reworded_items() -> None:
    unchecked = "- [ ] Criterion one\n- [x] Criterion two\n"
    errors = factory_result_check.validate_acceptance(ISSUE_BODY, unchecked)
    assert any("not checked" in error for error in errors)

    reworded = "- [x] Criterion uno\n- [x] Criterion two\n"
    errors = factory_result_check.validate_acceptance(ISSUE_BODY, reworded)
    assert any("text mismatch" in error for error in errors)

    missing = "- [x] Criterion one\n"
    errors = factory_result_check.validate_acceptance(ISSUE_BODY, missing)
    assert any("expected 2" in error for error in errors)


def test_render_checked_spec_replaces_original_checklist() -> None:
    rendered = factory_result_check.render_checked_spec(ISSUE_SPEC, ACCEPTANCE_OK)
    assert "- [x] Criterion one" in rendered
    assert "- [ ] Criterion one" not in rendered
    assert rendered.count("Criterion one") == 1
    assert "## Blocked by" in rendered


def test_validate_plan_update_requires_checked_id_in_changed_plan(tmp_path: Path) -> None:
    _repo_with_plan(tmp_path, "### [ ] RBAC-01 — Normalise expires_at\n")
    changed = ["docs/project/plans/active/example-plan.md"]

    errors = factory_result_check.validate_plan_update("RBAC-01", changed, tmp_path)
    assert errors

    _repo_with_plan(tmp_path, "### [x] RBAC-01 — Normalise expires_at\n")
    assert factory_result_check.validate_plan_update("RBAC-01", changed, tmp_path) == []

    assert factory_result_check.validate_plan_update("RBAC-01", [], tmp_path)
