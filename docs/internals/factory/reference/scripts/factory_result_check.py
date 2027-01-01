#!/usr/bin/env python3
"""Validate factory outputs tied to a plan and acceptance criteria.

The factory workflow runs this after the agent commits its changes and before
pushing the branch. It enforces two conventions:

1. An issue that declares ``Plan item: <ID>`` must have ticked that item in a
   changed active plan file.
2. An issue with an ``## Acceptance criteria`` section must have an agent-written
   checklist with the same criteria, all verified/checked. The original
   unchecked checklist in the PR's issue section is replaced with the checked
   one so the PR reads as a match.

Standard library only, exit code 1 on any violation.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

PLAN_ITEM_RE = re.compile(
    r"(?im)^\s*(?:[-*]\s*)?\*{0,2}Plan item\*{0,2}\s*:?\s*`?([A-Z][A-Z0-9]+-\d+)`?\s*$"
)
ACCEPTANCE_HEADING_RE = re.compile(r"(?im)^##\s+Acceptance criteria\s*$")
SECTION_HEADING_RE = re.compile(r"^##\s+")
CHECKBOX_RE = re.compile(r"^\s*[-*]\s+\[([ xX])\]\s+(.*\S)\s*$")


def extract_plan_item(issue_body: str) -> str | None:
    """Return the plan item ID declared in *issue_body*, if any."""
    match = PLAN_ITEM_RE.search(issue_body)
    return match.group(1) if match else None


def _acceptance_bounds(text: str) -> tuple[int, int] | None:
    """Return (heading_line, section_end_line) for the acceptance section."""
    lines = text.splitlines()
    heading_index = None
    for index, line in enumerate(lines):
        if ACCEPTANCE_HEADING_RE.match(line.strip()):
            heading_index = index
            break
    if heading_index is None:
        return None
    end = len(lines)
    for index in range(heading_index + 1, len(lines)):
        if SECTION_HEADING_RE.match(lines[index]):
            end = index
            break
    return heading_index, end


def extract_criteria(issue_body: str) -> list[tuple[bool, str]]:
    """Return ``(checked, text)`` pairs from the issue's acceptance section."""
    bounds = _acceptance_bounds(issue_body)
    if bounds is None:
        return []
    start, end = bounds
    items: list[tuple[bool, str]] = []
    for line in issue_body.splitlines()[start + 1 : end]:
        match = CHECKBOX_RE.match(line)
        if match:
            items.append((match.group(1).lower() == "x", match.group(2).strip()))
    return items


def parse_acceptance_file(text: str) -> list[tuple[bool, str]]:
    """Parse the agent-written acceptance checklist file."""
    items: list[tuple[bool, str]] = []
    for line in text.splitlines():
        match = CHECKBOX_RE.match(line)
        if match:
            items.append((match.group(1).lower() == "x", match.group(2).strip()))
    return items


def validate_acceptance(issue_body: str, acceptance_text: str) -> list[str]:
    """Return errors comparing the agent checklist with the issue criteria."""
    original = extract_criteria(issue_body)
    if not original:
        return []
    provided = parse_acceptance_file(acceptance_text)
    if len(provided) != len(original):
        return [f"expected {len(original)} acceptance criteria, found {len(provided)}"]
    errors: list[str] = []
    for index, ((_, expected), (checked, actual)) in enumerate(
        zip(original, provided, strict=True), start=1
    ):
        if " ".join(expected.split()) != " ".join(actual.split()):
            errors.append(f"criterion {index} text mismatch: expected {expected!r}, got {actual!r}")
        if not checked:
            errors.append(f"criterion {index} is not checked: {actual!r}")
    return errors


def render_checked_spec(issue_spec: str, acceptance_text: str) -> str:
    """Replace the issue-spec acceptance bullets with the checked checklist."""
    bounds = _acceptance_bounds(issue_spec)
    if bounds is None:
        return issue_spec
    lines = issue_spec.splitlines()
    start, end = bounds
    replacement = [line for line in acceptance_text.splitlines() if line.strip()]
    new_lines = lines[: start + 1]
    new_lines.append("")
    new_lines.extend(replacement)
    new_lines.append("")
    new_lines.extend(lines[end:])
    rendered = "\n".join(new_lines)
    if issue_spec.endswith("\n"):
        rendered += "\n"
    return rendered


def validate_plan_update(item_id: str, changed_files: list[str], root: Path) -> list[str]:
    """Return errors unless a changed active plan ticks *item_id*."""
    plan_files = [
        path
        for path in changed_files
        if path.startswith("docs/project/plans/active/") and path.endswith(".md")
    ]
    if not plan_files:
        return [f"issue references Plan item {item_id} but no active plan file changed"]
    item_re = re.compile(rf"\b{re.escape(item_id)}\b")
    for relative in plan_files:
        path = root / relative
        if not path.exists():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            if re.search(r"\[[xX]\]", line) and item_re.search(line):
                return []
    return [f"issue references Plan item {item_id} but no changed active plan line marks it [x]"]


def changed_files(base_ref: str) -> list[str]:
    output = subprocess.check_output(
        ["git", "diff", "--name-only", f"origin/{base_ref}...HEAD"],
        text=True,
    )
    return [line.strip() for line in output.splitlines() if line.strip()]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--issue-body", required=True, type=Path)
    parser.add_argument("--issue-spec", required=True, type=Path)
    parser.add_argument("--acceptance", required=True, type=Path)
    parser.add_argument("--base-ref", required=True)
    args = parser.parse_args(argv)

    issue_body = args.issue_body.read_text(encoding="utf-8")
    errors: list[str] = []

    item_id = extract_plan_item(issue_body)
    if item_id:
        errors.extend(validate_plan_update(item_id, changed_files(args.base_ref), Path.cwd()))

    has_criteria = bool(extract_criteria(issue_body))
    acceptance_text = ""
    if has_criteria:
        if not args.acceptance.exists():
            errors.append(
                "issue has acceptance criteria but the acceptance checklist file is missing"
            )
        else:
            acceptance_text = args.acceptance.read_text(encoding="utf-8")
            errors.extend(validate_acceptance(issue_body, acceptance_text))

    if errors:
        for error in errors:
            print(f"::error::{error}", file=sys.stderr)
        return 1

    if has_criteria:
        spec_text = args.issue_spec.read_text(encoding="utf-8")
        args.issue_spec.write_text(
            render_checked_spec(spec_text, acceptance_text),
            encoding="utf-8",
        )
    print("Factory result checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
