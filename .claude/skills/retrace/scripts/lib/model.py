"""Workspace constants and capability-page parsing."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

from .markdown import first_table, json_block, section

SCHEMA_STATE = 3
SCHEMA_PROGRESS = 1
SCHEMA_INVENTORY = 1
SCHEMA_RECEIPT = 1

FAILURE_CATEGORIES = (
    "Input validation and invalid input",
    "Authentication and authorization denied",
    "Application errors and dependency unavailability",
    "Timeouts",
    "Partially completed operations",
    "Retries and duplicate requests",
    "Concurrency and simultaneous updates",
    "Failed side effects and asynchronous callbacks",
    "Rollback and state consistency",
)

REQUIREMENT_STATUSES = ("observed", "build", "no-build", "proposed", "open")
BINDING_STATUSES = ("build", "no-build")
REQUIREMENT_TYPES = ("FR", "NFR", "INV")

REQUIRED_FILES = (
    "README.md",
    "overview.md",
    "coverage.md",
    "findings.md",
    "glossary.md",
    "functional-document.md",
    "progress.json",
    ".retrace-state.json",
)

CAPABILITY_COLUMNS = {
    "evidence": ("id", "supports", "module", "path", "kind", "locator"),
    "rules": ("id", "rule", "evidence"),
    "failure": ("category", "outcome", "evidence"),
    "requirements": ("id", "type", "status", "rules", "requirement", "criteria", "basis"),
    "criteria": ("id", "requirement", "criterion"),
}

SENSITIVE_COLUMNS = (
    "operation",
    "permission",
    "state",
    "audit",
    "cache_index",
    "notifications",
    "async_continuation",
    "rate_limits",
    "evidence",
)


class PageError(Exception):
    pass


def clean_cell(value: Any) -> str:
    return str(value or "").strip().strip("`")


def parse_id_list(value: str) -> list[str]:
    import re

    return re.findall(r"\b(?:E-\d+|R\d+|F-\d+|(?:FR|NFR|INV)-\d+|AC-\d+)\b", value or "")


def _require_table(
    text: str, title: str, columns: tuple[str, ...], errors: list[str], label: str
) -> list[dict[str, str]]:
    body = section(text, title)
    if not body:
        errors.append(f"{label}: missing '## {title}' section")
        return []
    rows = first_table(body)
    if rows is None and body.strip():
        # An explicitly empty table is not useful for the evidence/rule/failure schema.
        errors.append(f"{label}: '## {title}' has no table")
        return []
    if rows is None:
        return []
    first = rows[0]
    missing = [c for c in columns if c not in first]
    if missing:
        errors.append(f"{label}: '{title}' table missing column(s): {', '.join(missing)}")
        return []
    for row in rows:
        for c in columns:
            row[c] = clean_cell(row.get(c, ""))
    return rows


def parse_capability(path: Path, text: Optional[str] = None) -> dict[str, Any]:
    if text is None:
        text = path.read_text(encoding="utf-8")
    errors: list[str] = []
    meta_raw = json_block(text, "retrace-meta")
    meta: dict[str, Any] = {}
    if not isinstance(meta_raw, dict):
        errors.append(f"{path.name}: missing ```retrace-meta JSON block")
    else:
        meta = meta_raw
        for key in ("slug", "title", "actor"):
            if not isinstance(meta.get(key), str) or not meta.get(key, "").strip():
                errors.append(f"{path.name}: retrace-meta.{key} must be a non-empty string")
        if meta.get("slug") and meta["slug"] != path.stem:
            errors.append(
                f"{path.name}: retrace-meta.slug {meta['slug']!r} does not match file name"
            )
        if not isinstance(meta.get("modules"), list) or not meta.get("modules"):
            errors.append(f"{path.name}: retrace-meta.modules must be a non-empty list")
        if not isinstance(meta.get("surfaces"), list):
            errors.append(f"{path.name}: retrace-meta.surfaces must be a list")

    evidence = _require_table(text, "Evidence", CAPABILITY_COLUMNS["evidence"], errors, path.name)
    rules = _require_table(text, "Rules", CAPABILITY_COLUMNS["rules"], errors, path.name)
    failures = _require_table(
        text, "Failure paths", CAPABILITY_COLUMNS["failure"], errors, path.name
    )
    requirements = _require_table(
        text, "Requirements", CAPABILITY_COLUMNS["requirements"], errors, path.name
    )
    criteria = _require_table(
        text, "Acceptance criteria", CAPABILITY_COLUMNS["criteria"], errors, path.name
    )

    if not section(text, "Rebuild brief"):
        errors.append(f"{path.name}: missing '## Rebuild brief' section")

    sensitive: Optional[list[dict[str, str]]] = None
    body = section(text, "Sensitive operations")
    if body:
        sensitive = first_table(body)
        if sensitive is None:
            errors.append(f"{path.name}: '## Sensitive operations' has no table")
            sensitive = []
        elif sensitive:
            missing = [c for c in SENSITIVE_COLUMNS if c not in sensitive[0]]
            if missing:
                errors.append(
                    f"{path.name}: Sensitive operations missing column(s): {', '.join(missing)}"
                )

    flow = None
    flow_raw = json_block(text, "retrace-flow")
    if flow_raw is not None:
        if not isinstance(flow_raw, dict) or not isinstance(flow_raw.get("nodes"), list):
            errors.append(f"{path.name}: retrace-flow must be an object with a nodes list")
        else:
            flow = flow_raw

    return {
        "path": str(path),
        "slug": path.stem,
        "meta": meta,
        "evidence": evidence,
        "rules": rules,
        "failures": failures,
        "requirements": requirements,
        "criteria": criteria,
        "sensitive": sensitive,
        "flow": flow,
        "rebuild_brief": section(text, "Rebuild brief"),
        "text": text,
        "errors": errors,
    }


def capability_files(workspace: Path) -> list[Path]:
    cap_dir = workspace / "capabilities"
    if not cap_dir.is_dir():
        return []
    return sorted(cap_dir.glob("*.md"))
