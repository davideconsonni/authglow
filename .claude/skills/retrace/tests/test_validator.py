from __future__ import annotations

from pathlib import Path

from conftest import FAILURES, capability_page, failure_table
from lib.validation import validate_workspace


def errors_for(root: Path, workspace: Path) -> list[str]:
    code, errors, _warnings = validate_workspace(workspace, root)
    assert code == 1
    return errors


def test_happy_workspace_is_valid(workspace_factory) -> None:
    root, workspace = workspace_factory()
    code, errors, warnings = validate_workspace(workspace, root)
    assert code == 0, errors
    assert warnings == []


def test_nonexistent_finding_reference_in_prose_fails(workspace_factory) -> None:
    # F-99 is mentioned only in prose and never has a ### F-99 heading.
    page = capability_page(extra_refs="See F-99 for details.\n")
    root, workspace = workspace_factory(page)
    errors = errors_for(root, workspace)
    assert any("F-99" in e and "undefined finding" in e for e in errors)


def test_finding_defined_only_by_heading(workspace_factory) -> None:
    page = capability_page(extra_refs="See F-01 for details.\n")
    findings = "# Findings\n\n### F-01\n\nOpen product decision.\n"
    root, workspace = workspace_factory(page, findings=findings)
    code, errors, _warnings = validate_workspace(workspace, root)
    assert code == 0, errors


def test_finding_mentioned_in_findings_prose_without_heading_fails(workspace_factory) -> None:
    page = capability_page(extra_refs="See F-01 for details.\n")
    findings = "# Findings\n\nRelated to F-01 but not a heading.\n"
    root, workspace = workspace_factory(page, findings=findings)
    errors = errors_for(root, workspace)
    assert any("F-01" in e for e in errors)


def test_failure_categories_in_comments_do_not_pass(workspace_factory) -> None:
    comments = " ".join(f"<!-- {category} -->" for category, _o, _e in FAILURES)
    page = capability_page(include_failure_section=False, extra_refs=comments + "\n")
    root, workspace = workspace_factory(page)
    errors = errors_for(root, workspace)
    assert any("Failure paths" in e and "missing" in e for e in errors)


def test_failure_table_requires_exact_structural_categories(workspace_factory) -> None:
    broken = list(FAILURES)
    broken[0], broken[1] = broken[1], broken[0]
    page = capability_page(failures=failure_table(broken))
    root, workspace = workspace_factory(page)
    errors = errors_for(root, workspace)
    assert any("failure table categories invalid" in e and "wrong order" in e for e in errors)


def test_failure_table_rejects_verified_without_existing_evidence(workspace_factory) -> None:
    broken = list(FAILURES)
    broken[0] = (broken[0][0], "Verified — yes", "E-77")
    page = capability_page(failures=failure_table(broken))
    root, workspace = workspace_factory(page)
    errors = errors_for(root, workspace)
    assert any("undefined E-77" in e for e in errors)


def test_rule_with_undefined_evidence_fails(workspace_factory) -> None:
    page = capability_page(rule_evidence="E-77")
    root, workspace = workspace_factory(page)
    errors = errors_for(root, workspace)
    assert any("rule R1 cites undefined E-77" in e for e in errors)


def test_requirement_and_ac_ids_are_checked(workspace_factory) -> None:
    reqs = (
        "| ID | Type | Status | Rules | Requirement | Criteria | Basis |\n"
        "|---|---|---|---|---|---|---|\n"
        "| BAD-1 | FR | observed | R1 | Thing. | AC-99 | evidence |"
    )
    acs = (
        "| ID | Requirement | Criterion |\n|---|---|---|\n"
        "| AC-99 | FR-99 | Criterion. |"
    )
    page = capability_page(requirements=reqs, criteria=acs)
    root, workspace = workspace_factory(page)
    errors = errors_for(root, workspace)
    assert any("invalid requirement id" in e for e in errors)
    assert any("AC-99 references undefined requirement FR-99" in e for e in errors)


def test_duplicate_ac_id_across_capabilities_fails(workspace_factory, tmp_path: Path) -> None:
    root, workspace = workspace_factory()
    second = capability_page(slug="second", req_id="FR-02")
    (workspace / "capabilities" / "second.md").write_text(second, encoding="utf-8")
    from lib.workspace import init_state
    from lib.render import render_workspace

    init_state(workspace, root)
    render_workspace(workspace, root)
    code, errors, _ = validate_workspace(workspace, root)
    assert code == 1
    assert any("duplicate AC id AC-01" in e for e in errors)


def test_binding_status_requires_basis_and_no_unresolved_finding(workspace_factory) -> None:
    page = capability_page(status="build", basis="")
    root, workspace = workspace_factory(page)
    errors = errors_for(root, workspace)
    assert any("binding FR-01 (build) needs a basis" in e for e in errors)

    page2 = capability_page(status="build", basis="pending F-01", extra_refs="See F-01\n")
    root2, workspace2 = workspace_factory(page2, findings="# Findings\n\n### F-01\n\nOpen.\n")
    errors2 = errors_for(root2, workspace2)
    assert any("binding FR-01 (build) depends on an unresolved F-nn" in e for e in errors2)


def test_open_status_requires_finding_reference(workspace_factory) -> None:
    page = capability_page(status="open", basis="needs work")
    root, workspace = workspace_factory(page)
    errors = errors_for(root, workspace)
    assert any("open FR-01 must cite an F-nn" in e for e in errors)


def test_missing_or_fabricated_evidence_is_an_error(workspace_factory) -> None:
    page = capability_page().replace("| backend | auth.py | symbol | login |", "| backend | auth.py | symbol | ghost |")
    root, workspace = workspace_factory(page)
    errors = errors_for(root, workspace)
    assert any("E-01" in e and "symbol not found" in e for e in errors)


def test_missing_evidence_file_is_an_error(workspace_factory) -> None:
    page = capability_page().replace("| backend | auth.py |", "| backend | missing.py |")
    root, workspace = workspace_factory(page)
    errors = errors_for(root, workspace)
    assert any("evidence file missing" in e for e in errors)


def test_stale_evidence_while_current_is_an_error(workspace_factory) -> None:
    root, workspace = workspace_factory()
    (root / "backend" / "auth.py").write_text(
        "def login(username, password):\n    return {'ok': False}\n", encoding="utf-8"
    )
    errors = errors_for(root, workspace)
    assert any("state evidence baseline differs from page" in e for e in errors)


def test_evidence_changed_after_state_init_is_an_error(workspace_factory) -> None:
    root, workspace = workspace_factory()
    # Keep the page identical but mutate the source after baseline creation.
    source = root / "backend" / "auth.py"
    source.write_text(source.read_text(encoding="utf-8").replace("return", "return  "), encoding="utf-8")
    errors = errors_for(root, workspace)
    assert any("evidence changed since baseline" in e for e in errors)


def test_progress_overlap_is_rejected(workspace_factory) -> None:
    import json

    root, workspace = workspace_factory()
    data = json.loads((workspace / "progress.json").read_text(encoding="utf-8"))
    data["queue"] = ["sign-in"]
    (workspace / "progress.json").write_text(json.dumps(data), encoding="utf-8")
    errors = errors_for(root, workspace)
    assert any("progress.queue and progress.done overlap" in e for e in errors)
