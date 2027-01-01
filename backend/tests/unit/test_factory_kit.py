"""Keep the exported factory reference implementation in sync and sanitized."""

from __future__ import annotations

from scripts import export_factory_kit as kit

BUNDLE_ROOT = kit.REPO_ROOT / "docs" / "internals" / "factory"


def test_reference_files_match_sources() -> None:
    expected = kit.expected_files()
    assert expected
    for dest, content in expected.items():
        path = kit.KIT_ROOT / dest
        assert path.exists(), f"missing reference file {dest}; run export_factory_kit.py"
        assert path.read_text(encoding="utf-8") == content, (
            f"{dest} is out of sync; run backend/scripts/export_factory_kit.py"
        )


def test_reference_kit_passes_export_check() -> None:
    assert kit.check() == []


def test_reference_kit_has_no_sanitized_literals() -> None:
    for path in kit.KIT_ROOT.rglob("*"):
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for literal in kit.FORBIDDEN_LITERALS:
            assert literal not in text, f"{path.relative_to(kit.KIT_ROOT)} leaks {literal}"
    # OpenCode sign-in now lives only in the shared child workflow.
    workflow = (kit.KIT_ROOT / "github" / "workflows" / "factory-child.yml").read_text(
        encoding="utf-8"
    )
    assert "<opencode-cli-client-id>" in workflow
    main_workflow = (kit.KIT_ROOT / "github" / "workflows" / "factory.yml").read_text(
        encoding="utf-8"
    )
    assert "sk_0bbfbd32" not in main_workflow


def test_bundle_readmes_describe_every_reference_file() -> None:
    bundle_readme = (BUNDLE_ROOT / "README.md").read_text(encoding="utf-8")
    assert "software-factory-blueprint.md" in bundle_readme
    assert "reference/README.md" in bundle_readme
    reference_readme = (kit.KIT_ROOT / "README.md").read_text(encoding="utf-8")
    for dest in kit.FILES.values():
        assert dest in reference_readme, f"reference/README.md does not map {dest}"
