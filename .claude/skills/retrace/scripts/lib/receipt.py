"""Validate the bounded receipt returned by capability batch agents."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .model import SCHEMA_RECEIPT

MAX_BYTES = 2048
REQUIRED_KEYS = {
    "schema",
    "capability",
    "page",
    "evidence_count",
    "requirement_ids",
    "finding_ids",
    "glossary_terms",
    "cross_cutting",
    "gaps",
}
MAX_ITEMS = 8
MAX_ITEM_CHARS = 140
ID_PATTERNS = {
    "requirement_ids": re.compile(r"^(?:FR|NFR|INV)-\d+$"),
    "finding_ids": re.compile(r"^F-\d+$"),
}


def validate_receipt_bytes(raw: bytes, max_bytes: int = MAX_BYTES) -> list[str]:
    errors: list[str] = []
    if len(raw) > max_bytes:
        errors.append(f"receipt is {len(raw)} bytes; limit is {max_bytes}")
    try:
        data: Any = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        return errors + [f"receipt is not valid JSON: {exc}"]
    if not isinstance(data, dict):
        return errors + ["receipt root must be an object"]
    keys = set(data)
    missing = sorted(REQUIRED_KEYS - keys)
    extra = sorted(keys - REQUIRED_KEYS)
    if missing:
        errors.append("missing keys: " + ", ".join(missing))
    if extra:
        errors.append("unexpected keys: " + ", ".join(extra))
    if data.get("schema") != SCHEMA_RECEIPT:
        errors.append(f"schema must be {SCHEMA_RECEIPT}")
    slug = data.get("capability")
    if not isinstance(slug, str) or not re.match(r"^[a-z0-9][a-z0-9-]*$", slug or ""):
        errors.append("capability must be a lowercase slug")
        slug = ""
    if data.get("page") != f"capabilities/{slug}.md":
        errors.append("page must be capabilities/<capability>.md")
    ev = data.get("evidence_count")
    if not isinstance(ev, int) or isinstance(ev, bool) or ev < 0:
        errors.append("evidence_count must be a non-negative integer")
    for field in ("requirement_ids", "finding_ids", "glossary_terms", "cross_cutting", "gaps"):
        value = data.get(field)
        if not isinstance(value, list) or not all(isinstance(x, str) for x in value):
            errors.append(f"{field} must be a list of strings")
            continue
        if len(value) > MAX_ITEMS:
            errors.append(f"{field} has {len(value)} items; limit is {MAX_ITEMS}")
        for item in value:
            if len(item) > MAX_ITEM_CHARS:
                errors.append(f"{field} item exceeds {MAX_ITEM_CHARS} characters")
            pattern = ID_PATTERNS.get(field)
            if pattern and not pattern.match(item):
                errors.append(f"{field} has invalid id {item!r}")
    return errors
