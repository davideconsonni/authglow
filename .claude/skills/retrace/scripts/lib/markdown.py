"""Small, structure-aware Markdown parsers for retrace workspaces."""

from __future__ import annotations

import json
import re
from typing import Any, Optional

Heading = tuple[int, str, int]


def headings(text: str) -> list[Heading]:
    result: list[Heading] = []
    for idx, line in enumerate(text.splitlines()):
        match = re.match(r"^(#{1,6})\s+(.*?)\s*$", line)
        if match:
            result.append((len(match.group(1)), match.group(2).strip(), idx))
    return result


def section(text: str, title: str, level: Optional[int] = None) -> str:
    lines = text.splitlines()
    wanted = title.strip().lower()
    start = None
    found_level = None
    for idx, line in enumerate(lines):
        match = re.match(r"^(#{1,6})\s+(.*?)\s*$", line)
        if not match:
            continue
        lvl = len(match.group(1))
        if match.group(2).strip().lower() != wanted:
            continue
        if level is not None and lvl != level:
            continue
        start, found_level = idx, lvl
        break
    if start is None:
        return ""
    end = len(lines)
    for j in range(start + 1, len(lines)):
        match = re.match(r"^(#{1,6})\s+", lines[j])
        if match and len(match.group(1)) <= (found_level or 1):
            end = j
            break
    return "\n".join(lines[start + 1 : end])


def has_section(text: str, title: str, level: Optional[int] = None) -> bool:
    return section(text, title, level) != ""


def _cells(line: str) -> list[str]:
    raw = line.strip()
    if raw.startswith("|"):
        raw = raw[1:]
    if raw.endswith("|"):
        raw = raw[:-1]
    return [cell.strip() for cell in raw.split("|")]


def _norm_header(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", value.strip().lower()).strip("_")


def _is_separator(line: str) -> bool:
    cells = _cells(line)
    return bool(cells) and all(re.match(r"^:?-{3,}:?$", c) for c in cells)


def tables(text: str) -> list[list[dict[str, str]]]:
    """Return every pipe table in text as a list of row dicts (normalized headers)."""
    lines = text.splitlines()
    found: list[list[dict[str, str]]] = []
    i = 0
    while i < len(lines) - 1:
        if lines[i].lstrip().startswith("|") and _is_separator(lines[i + 1]):
            headers = [_norm_header(h) for h in _cells(lines[i])]
            rows: list[dict[str, str]] = []
            j = i + 2
            while j < len(lines) and lines[j].lstrip().startswith("|"):
                vals = _cells(lines[j])
                row = {}
                for idx, header in enumerate(headers):
                    row[header] = vals[idx].strip() if idx < len(vals) else ""
                rows.append(row)
                j += 1
            found.append(rows)
            i = j
        else:
            i += 1
    return found


def first_table(text: str) -> Optional[list[dict[str, str]]]:
    all_tables = tables(text)
    return all_tables[0] if all_tables else None


def json_block(text: str, tag: str) -> Optional[Any]:
    pattern = re.compile(rf"```{re.escape(tag)}\s*\n(.*?)\n```", re.S)
    match = pattern.search(text)
    if not match:
        return None
    return json.loads(match.group(1))


def strip_markdown_links(text: str) -> str:
    return re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
