"""Markdown section parsing and chunking.

The parser is intentionally deterministic: every chunk is a contiguous slice of the
source file, so the `line_start`/`line_end` metadata can be used for exact citations.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import yaml

HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
FENCE_RE = re.compile(r"^\s*(```|~~~)")
BLANK_LINE_RE = re.compile(r"\n[ \t]*\n")
SENTENCE_RE = re.compile(r"(?<=[.!?])\s+")

APPROX_CHARS_PER_TOKEN = 4


@dataclass(frozen=True)
class Section:
    """A single markdown heading and its body."""

    heading_path: str
    level: int
    start_line: int
    end_line: int
    text: str

    @property
    def heading(self) -> str:
        return self.heading_path.split(" / ")[-1] if self.heading_path else ""


@dataclass(frozen=True)
class Chunk:
    """A retrieval unit derived from a section."""

    text: str
    heading_path: str
    line_start: int
    line_end: int
    ordinal: int


def approx_tokens(text: str) -> int:
    return max(1, len(text) // APPROX_CHARS_PER_TOKEN)


def read_markdown(path: Path) -> str:
    return (
        path.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n")
    )


def parse_markdown(text: str) -> tuple[dict, list[Section]]:
    """Split markdown into an intro section plus one section per heading.

    Code fences are respected: `#` lines inside a fenced block are not headings.
    YAML frontmatter is parsed and excluded from the sections.
    """
    lines = text.split("\n")
    frontmatter, body_start = _parse_frontmatter(lines)

    headings: list[tuple[int, int, str]] = []
    in_fence = False
    for index in range(body_start, len(lines)):
        line = lines[index]
        if FENCE_RE.match(line):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        match = HEADING_RE.match(line)
        if match:
            headings.append((index, len(match.group(1)), match.group(2).strip()))

    sections: list[Section] = []
    if not headings:
        section = _make_section(lines, body_start, len(lines), "", 0)
        if section is not None:
            sections.append(section)
        return frontmatter, sections

    first_heading = headings[0][0]
    intro = _make_section(lines, body_start, first_heading, "", 0)
    if intro is not None:
        sections.append(intro)

    stack: list[tuple[int, str]] = []
    for position, (line_index, level, title) in enumerate(headings):
        while stack and stack[-1][0] >= level:
            stack.pop()
        stack.append((level, title))
        heading_path = " / ".join(name for _, name in stack)
        next_line = headings[position + 1][0] if position + 1 < len(headings) else len(lines)
        section = _make_section(lines, line_index, next_line, heading_path, level)
        if section is not None:
            sections.append(section)
    return frontmatter, sections


def _make_section(
    lines: list[str], start_index: int, end_index: int, heading_path: str, level: int
) -> Section | None:
    while start_index < end_index and not lines[start_index].strip():
        start_index += 1
    while end_index > start_index and not lines[end_index - 1].strip():
        end_index -= 1
    if start_index >= end_index:
        return None
    return Section(
        heading_path=heading_path,
        level=level,
        start_line=start_index + 1,
        end_line=end_index,
        text="\n".join(lines[start_index:end_index]),
    )


def chunk_markdown(
    text: str,
    *,
    chunk_size: int = 512,
    chunk_overlap: int = 64,
) -> list[Chunk]:
    """Split a markdown document into overlapping chunks with stable line ranges."""
    _, sections = parse_markdown(text)
    chunks: list[Chunk] = []
    ordinal = 0
    for section in sections:
        for chunk_text, line_start, line_end in _chunk_section(
            section, chunk_size=chunk_size, chunk_overlap=chunk_overlap
        ):
            chunks.append(
                Chunk(
                    text=chunk_text,
                    heading_path=section.heading_path,
                    line_start=line_start,
                    line_end=line_end,
                    ordinal=ordinal,
                )
            )
            ordinal += 1
    return chunks


def _chunk_section(
    section: Section, *, chunk_size: int, chunk_overlap: int
) -> list[tuple[str, int, int]]:
    text = section.text
    if not text.strip():
        return []
    if approx_tokens(text) <= chunk_size:
        sliced = _slice_section(section, 0, len(text))
        return [sliced] if sliced else []

    pieces = _pieces(text, chunk_size)
    if len(pieces) <= 1:
        sliced = _slice_section(section, 0, len(text))
        return [sliced] if sliced else []

    groups: list[tuple[int, int]] = []
    current: list[tuple[int, int]] = []
    current_tokens = 0
    for piece in pieces:
        piece_tokens = approx_tokens(text[piece[0] : piece[1]])
        if current and current_tokens + piece_tokens > chunk_size:
            groups.append((current[0][0], current[-1][1]))
            overlap: list[tuple[int, int]] = []
            overlap_tokens = 0
            for previous in reversed(current):
                previous_tokens = approx_tokens(text[previous[0] : previous[1]])
                if overlap_tokens + previous_tokens > chunk_overlap:
                    break
                overlap.insert(0, previous)
                overlap_tokens += previous_tokens
            current = overlap
            current_tokens = overlap_tokens
        current.append(piece)
        current_tokens += piece_tokens
    if current:
        groups.append((current[0][0], current[-1][1]))

    result: list[tuple[str, int, int]] = []
    for start, end in groups:
        sliced = _slice_section(section, start, end)
        if sliced is not None:
            result.append(sliced)
    return result


def _slice_section(section: Section, start: int, end: int) -> tuple[str, int, int] | None:
    raw = section.text[start:end]
    body = raw.strip("\n")
    if not body.strip():
        return None
    leading_newlines = len(raw) - len(raw.lstrip("\n"))
    line_start = section.start_line + section.text[: start + leading_newlines].count("\n")
    line_end = line_start + body.count("\n")
    return body, line_start, line_end


def _pieces(text: str, chunk_size: int) -> list[tuple[int, int]]:
    pieces: list[tuple[int, int]] = []
    cursor = 0
    for match in BLANK_LINE_RE.finditer(text):
        _append_block(text, cursor, match.start(), chunk_size, pieces)
        cursor = match.end()
    _append_block(text, cursor, len(text), chunk_size, pieces)
    return pieces


def _append_block(
    text: str,
    start: int,
    end: int,
    chunk_size: int,
    pieces: list[tuple[int, int]],
) -> None:
    start = _skip_whitespace(text, start, end)
    end = _trim_whitespace(text, start, end)
    if start >= end:
        return
    if approx_tokens(text[start:end]) <= chunk_size:
        pieces.append((start, end))
        return
    for piece_start, piece_end in _split_sentences(text, start, end, chunk_size):
        pieces.append((piece_start, piece_end))


def _split_sentences(text: str, start: int, end: int, chunk_size: int) -> list[tuple[int, int]]:
    boundaries = [start]
    for match in SENTENCE_RE.finditer(text, start, end):
        boundaries.append(match.end())
    boundaries.append(end)

    pieces: list[tuple[int, int]] = []
    cursor = boundaries[0]
    for boundary in boundaries[1:]:
        chunk_start = _skip_whitespace(text, cursor, boundary)
        chunk_end = _trim_whitespace(text, chunk_start, boundary)
        if chunk_start >= chunk_end:
            cursor = boundary
            continue
        if approx_tokens(text[chunk_start:chunk_end]) <= chunk_size:
            pieces.append((chunk_start, chunk_end))
        else:
            pieces.extend(_hard_split(text, chunk_start, chunk_end, chunk_size))
        cursor = boundary
    return pieces


def _hard_split(text: str, start: int, end: int, chunk_size: int) -> list[tuple[int, int]]:
    budget = max(1, chunk_size * APPROX_CHARS_PER_TOKEN)
    pieces: list[tuple[int, int]] = []
    cursor = start
    while cursor < end:
        limit = min(cursor + budget, end)
        if limit < end:
            space = text.rfind(" ", cursor, limit)
            if space > cursor + budget // 2:
                limit = space
        chunk_start = _skip_whitespace(text, cursor, limit)
        chunk_end = _trim_whitespace(text, chunk_start, limit)
        if chunk_start < chunk_end:
            pieces.append((chunk_start, chunk_end))
        cursor = limit
    return pieces


def _skip_whitespace(text: str, start: int, end: int) -> int:
    while start < end and text[start].isspace():
        start += 1
    return start


def _trim_whitespace(text: str, start: int, end: int) -> int:
    while end > start and text[end - 1].isspace():
        end -= 1
    return end


def _parse_frontmatter(lines: list[str]) -> tuple[dict, int]:
    if not lines or lines[0].strip() != "---":
        return {}, 0
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            raw = "\n".join(lines[1:index])
            try:
                parsed = yaml.safe_load(raw) or {}
            except yaml.YAMLError:
                parsed = {}
            if not isinstance(parsed, dict):
                parsed = {}
            return parsed, index + 1
    return {}, 0
