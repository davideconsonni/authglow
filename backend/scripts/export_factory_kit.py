#!/usr/bin/env python3
"""Export the factory reference implementation into docs/internals/factory/reference/.

The blueprint (docs/internals/factory/software-factory-blueprint.md) is the spec;
``reference/`` is a copy of the working AuthGlow implementation so another
repository's coding agent can read real code next to the spec. The copies are
sanitized (no provider client id) and must stay in sync with their sources: run
this script after changing any exported file, or ``--check`` to verify.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Optional, Sequence

REPO_ROOT = Path(__file__).resolve().parents[2]
KIT_ROOT = REPO_ROOT / "docs" / "internals" / "factory" / "reference"

# Source path relative to the repo root -> destination relative to KIT_ROOT.
FILES: dict[str, str] = {
    ".github/workflows/factory.yml": "github/workflows/factory.yml",
    ".github/workflows/factory-child.yml": "github/workflows/factory-child.yml",
    ".github/actions/factory-setup/action.yml": "github/actions/factory-setup/action.yml",
    "backend/scripts/factory/__init__.py": "scripts/factory/__init__.py",
    "backend/scripts/factory/config.py": "scripts/factory/config.py",
    "backend/scripts/factory/config.json": "scripts/factory/config.json",
    "backend/scripts/factory/errors.py": "scripts/factory/errors.py",
    "backend/scripts/factory/policy.py": "scripts/factory/policy.py",
    "backend/scripts/factory/git.py": "scripts/factory/git.py",
    "backend/scripts/factory/agent.py": "scripts/factory/agent.py",
    "backend/scripts/factory/gate.py": "scripts/factory/gate.py",
    "backend/scripts/factory/github.py": "scripts/factory/github.py",
    "backend/scripts/factory/batch_plan.py": "scripts/factory/batch_plan.py",
    "backend/scripts/factory/metrics.py": "scripts/factory/metrics.py",
    "backend/scripts/factory/test_diff.py": "scripts/factory/test_diff.py",
    "backend/scripts/factory/review.py": "scripts/factory/review.py",
    "backend/scripts/factory/loop.py": "scripts/factory/loop.py",
    "backend/scripts/factory/batch.py": "scripts/factory/batch.py",
    "backend/scripts/factory/publish.py": "scripts/factory/publish.py",
    "backend/scripts/factory/prompts/completion.md": "scripts/factory/prompts/completion.md",
    "backend/scripts/factory/prompts/completion_no_codegraph.md": (
        "scripts/factory/prompts/completion_no_codegraph.md"
    ),
    "backend/scripts/factory/prompts/implement.md": "scripts/factory/prompts/implement.md",
    "backend/scripts/factory/prompts/continue.md": "scripts/factory/prompts/continue.md",
    "backend/scripts/factory/prompts/continue_needs_info.md": (
        "scripts/factory/prompts/continue_needs_info.md"
    ),
    "backend/scripts/factory/prompts/continue_wip.md": "scripts/factory/prompts/continue_wip.md",
    "backend/scripts/factory/prompts/continue_both.md": "scripts/factory/prompts/continue_both.md",
    "backend/scripts/factory/prompts/conflict.md": "scripts/factory/prompts/conflict.md",
    "backend/scripts/factory/prompts/conflict_no_codegraph.md": (
        "scripts/factory/prompts/conflict_no_codegraph.md"
    ),
    "backend/scripts/factory/prompts/repair.md": "scripts/factory/prompts/repair.md",
    "backend/scripts/factory/prompts/review.md": "scripts/factory/prompts/review.md",
    "backend/scripts/verify.py": "scripts/verify.py",
    "backend/scripts/affected_tests.py": "scripts/affected_tests.py",
    "backend/scripts/factory_result_check.py": "scripts/factory_result_check.py",
    "backend/scripts/check_docs.py": "scripts/check_docs.py",
    "backend/scripts/codegraph_warmup.py": "scripts/codegraph_warmup.py",
    ".github/scripts/check_codegraph_mcp.py": "scripts/check_codegraph_mcp.py",
    "opencode.json": "opencode/opencode.json",
    ".opencode/agents/factory.md": "opencode/agents/factory.md",
    ".opencode/agents/factory-review.md": "opencode/agents/factory-review.md",
    ".opencode/plugins/codegraph-guard.ts": "opencode/plugins/codegraph-guard.ts",
    "backend/tests/unit/test_factory_batch.py": "tests/test_factory_batch.py",
    "backend/tests/unit/test_factory_loop_flow.py": "tests/test_factory_loop_flow.py",
    "backend/tests/unit/test_factory_credentials.py": "tests/test_factory_credentials.py",
    "backend/tests/unit/test_factory_result_check.py": "tests/test_factory_result_check.py",
    "backend/tests/unit/test_factory_codegraph.py": "tests/test_factory_codegraph.py",
    "backend/tests/unit/test_factory_publish.py": "tests/test_factory_publish.py",
    "backend/tests/unit/test_factory_observability.py": "tests/test_factory_observability.py",
    "backend/tests/unit/test_verify_script.py": "tests/test_verify_script.py",
}

# Sanitizations applied to the exported copies (source text -> kit text).
REPLACEMENTS: tuple[tuple[str, str], ...] = (
    (
        "          # Public OpenCode CLI client id (same one used in factory.yml); split so\n"
        "          # the secret scanner does not flag the sk_-prefixed literal in this new file.\n"
        '          client_id="sk_0bbfbd32-321c-40d8-ad0d-""1fa1238f54ae"',
        "          # Public OpenCode CLI client id (from the provider's CLI docs).\n"
        '          client_id="<opencode-cli-client-id>"',
    ),
    (
        "-d client_id=sk_0bbfbd32-321c-40d8-ad0d-1fa1238f54ae",
        "-d client_id=<opencode-cli-client-id>",
    ),
)

# Literals that must never appear in the exported kit.
FORBIDDEN_LITERALS: tuple[str, ...] = (
    "sk_0bbfbd32",
    "sk_0bbfbd32-321c-40d8-ad0d-1fa1238f54ae",
)


def render(source: str) -> str:
    """Return the sanitized reference copy of ``source`` (repo-relative path)."""
    text = (REPO_ROOT / source).read_text(encoding="utf-8")
    for old, new in REPLACEMENTS:
        text = text.replace(old, new)
    return text


def expected_files() -> dict[str, str]:
    """Destination (kit-relative) -> sanitized contents."""
    return {dest: render(source) for source, dest in FILES.items()}


def check() -> list[str]:
    """Return a list of problems with the on-disk reference kit."""
    expected = expected_files()
    problems: list[str] = []
    for dest, content in expected.items():
        path = KIT_ROOT / dest
        if not path.exists():
            problems.append(f"missing: {dest}")
        elif path.read_text(encoding="utf-8") != content:
            problems.append(f"out of sync: {dest}")
    allowed = set(expected) | {"README.md"}
    for path in sorted(KIT_ROOT.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(KIT_ROOT).as_posix()
        if rel not in allowed:
            problems.append(f"unexpected file: {rel}")
    for path in sorted(KIT_ROOT.rglob("*")):
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for literal in FORBIDDEN_LITERALS:
            if literal in text:
                rel = path.relative_to(KIT_ROOT).as_posix()
                problems.append(f"forbidden literal {literal!r} in {rel}")
    return problems


def write() -> int:
    expected = expected_files()
    for dest, content in expected.items():
        path = KIT_ROOT / dest
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    return len(expected)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--check",
        action="store_true",
        help="verify the exported copies and sanitization without writing",
    )
    args = parser.parse_args(argv)
    if args.check:
        problems = check()
        if problems:
            print("\n".join(problems), file=sys.stderr)
            return 1
        print(f"OK: {len(FILES)} reference files in sync")
        return 0
    count = write()
    print(f"wrote {count} files to {KIT_ROOT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
