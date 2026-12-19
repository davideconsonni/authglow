"""Resolve evidence locators to real lines and canonical fingerprints.

Universal locators are ``file`` and ``lines``. Other locator kinds add
convenience search; symbol/block extraction uses a small language profile when
the file extension is known, and otherwise asks for an explicit line range.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Optional

from .core import excerpt_fingerprint, file_fingerprint, read_lines

LOCATOR_KINDS = {"symbol", "route", "test", "migration", "doc-section", "file", "lines"}

PYTHON_EXTS = {".py", ".pyi"}
BRACE_EXTS = {
    ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".go", ".java", ".kt", ".kts",
    ".cs", ".rs", ".swift", ".scala", ".php", ".vue", ".svelte",
}


class LocatorError(Exception):
    pass


def profile_for(path: str) -> Optional[str]:
    suffix = Path(path).suffix.lower()
    if suffix in PYTHON_EXTS:
        return "python"
    if suffix in BRACE_EXTS:
        return "brace"
    return None


def resolve_evidence_path(root: Path, module: str, path: str) -> Optional[Path]:
    raw = Path(path)
    if raw.is_absolute():
        return raw if raw.is_file() else None
    candidates = [root / raw]
    if module and module not in (".", "./"):
        candidates.append(root / module / raw)
    seen: set[str] = set()
    for candidate in candidates:
        key = str(candidate.resolve()) if candidate.exists() else str(candidate)
        if key in seen:
            continue
        seen.add(key)
        if candidate.is_file():
            return candidate
    return None


def _last_symbol(value: str) -> str:
    parts = [p for p in re.split(r"::|\.", value.strip()) if p]
    return parts[-1] if parts else value.strip()


def _definition_patterns(token: str, profile: str) -> list[str]:
    escaped = re.escape(token)
    patterns = [
        rf"^\s*(?:async\s+)?def\s+{escaped}\b",
        rf"^\s*class\s+{escaped}\b",
        rf"\b(?:function|const|let|var|class|interface|type)\s+{escaped}\b",
        rf"^\s*(?:export\s+)?(?:async\s+)?function\s+{escaped}\b",
        rf"^\s*(?:func|fun|fn)\s+(?:\([^)]*\)\s*)?{escaped}\s*\(",
        rf"^\s*(?:[\w<>\[\],.?]+\s+)+{escaped}\s*\(",
        rf"\b{escaped}\s*=\s*(?:async\s*)?\(",
    ]
    if profile == "python":
        return patterns[:2]
    return patterns[2:]


def _parse_lines_value(value: str) -> Optional[tuple[int, int]]:
    match = re.match(r"^\s*(\d+)\s*[-:]\s*(\d+)\s*$", value or "")
    if not match:
        return None
    return int(match.group(1)), int(match.group(2))


def _find_line(
    lines: list[str], kind: str, value: str, path: str, profile: Optional[str]
) -> tuple[int, int]:
    """Return 0-based inclusive start/end indexes for a locator search."""
    val = value.strip()
    if kind == "doc-section":
        wanted = val.lstrip("#").strip().lower()
        for idx, line in enumerate(lines):
            match = re.match(r"^(#{1,6})\s+(.*?)\s*$", line)
            if match and match.group(2).strip().lower() == wanted:
                level = len(match.group(1))
                end = len(lines) - 1
                for j in range(idx + 1, len(lines)):
                    nxt = re.match(r"^(#{1,6})\s+", lines[j])
                    if nxt and len(nxt.group(1)) <= level:
                        end = j - 1
                        break
                return idx, max(idx, end)
        raise LocatorError(f"doc-section not found: {value!r}")

    if kind in ("route", "test", "migration"):
        needles = [val]
        if kind == "route" and " " in val:
            needles.append(val.rsplit(" ", 1)[-1])
        for needle in needles:
            if not needle:
                continue
            for idx, line in enumerate(lines):
                if needle in line:
                    if profile in ("python", "brace"):
                        return _block(lines, idx, profile)
                    return idx, idx
        if kind == "migration":
            stem = Path(val).stem.lower()
            if stem and stem in Path(path).stem.lower():
                return 0, max(0, len(lines) - 1)
        raise LocatorError(f"{kind} locator not found: {value!r}")

    if kind == "symbol":
        if profile is None:
            raise LocatorError(
                f"no language profile for {Path(path).suffix or path}; "
                "cite an explicit line range or use kind 'lines'"
            )
        token = _last_symbol(val)
        defs = [
            idx
            for idx, line in enumerate(lines)
            if any(re.search(p, line) for p in _definition_patterns(token, profile))
        ]
        if len(defs) == 1:
            return _block(lines, defs[0], profile)
        if len(defs) > 1:
            raise LocatorError(
                f"symbol {value!r} is ambiguous ({len(defs)} definitions); cite a line range"
            )
        escaped = re.escape(token)
        hits = [i for i, line in enumerate(lines) if re.search(rf"\b{escaped}\b", line)]
        if len(hits) == 1:
            return _block(lines, hits[0], profile)
        if len(hits) > 1:
            raise LocatorError(
                f"symbol {value!r} is ambiguous ({len(hits)} occurrences); cite a line range"
            )
        raise LocatorError(f"symbol not found: {value!r}")

    if kind == "file":
        return 0, max(0, len(lines) - 1)
    raise LocatorError(f"unsupported locator kind: {kind!r}")


def _block(lines: list[str], idx: int, profile: str) -> tuple[int, int]:
    """Language-profile block around a match."""
    if not lines:
        return 0, 0
    if lines[idx].strip().startswith("@"):
        target = idx + 1
        while target < len(lines) and not lines[target].strip():
            target += 1
        if target < len(lines):
            _start, end = _block(lines, target, profile)
            return idx, end
    start = idx
    while start > 0 and lines[start - 1].strip().startswith("@"):
        start -= 1

    if profile == "python":
        indent = len(lines[idx]) - len(lines[idx].lstrip(" "))
        end = idx
        for j in range(idx + 1, len(lines)):
            line = lines[j]
            if not line.strip():
                continue
            current = len(line) - len(line.lstrip(" "))
            if current <= indent and not line.strip().startswith(("#", "@")):
                break
            end = j
        return start, max(idx, end)

    # Brace profile (C-like, Go, Java, Kotlin, C#, Rust, PHP, JS/TS).
    stripped = lines[idx].strip()
    if "{" in stripped or (idx + 1 < len(lines) and lines[idx + 1].strip().startswith("{")):
        depth = 0
        seen = False
        for j in range(start, min(len(lines), start + 2000)):
            for ch in lines[j]:
                if ch == "{":
                    depth += 1
                    seen = True
                elif ch == "}":
                    depth -= 1
            if seen and depth <= 0:
                return start, j
        if seen:
            return start, min(len(lines), start + 200) - 1
    return start, max(start, idx)


def resolve_locator(
    root: Path,
    module: str,
    path: str,
    kind: str,
    value: str,
    lines_range: Optional[list[Any]] = None,
) -> dict[str, Any]:
    if kind not in LOCATOR_KINDS:
        raise LocatorError(f"unsupported locator kind: {kind!r}")
    resolved = resolve_evidence_path(root, module, path)
    if resolved is None:
        raise LocatorError(f"evidence file missing: {path}")
    lines = read_lines(resolved)
    file_fp = file_fingerprint(resolved)

    if kind == "lines" and lines_range is None:
        parsed = _parse_lines_value(value)
        if parsed is None:
            raise LocatorError("lines locator must look like START-END")
        lines_range = [parsed[0], parsed[1]]

    if lines_range is not None:
        if not isinstance(lines_range, (list, tuple)) or len(lines_range) != 2:
            raise LocatorError(f"invalid line range for {path}")
        start, end = int(lines_range[0]), int(lines_range[1])
        if start < 1 or end < start or start > max(1, len(lines)):
            raise LocatorError(f"line range out of bounds for {path}: {start}:{end}")
        s_idx, e_idx = start - 1, min(end, len(lines)) - 1
        excerpt_lines = lines[s_idx : e_idx + 1]
        if kind not in ("file", "lines"):
            _verify_value(excerpt_lines, kind, value, path)
    else:
        profile = profile_for(path)
        s_idx, e_idx = _find_line(lines, kind, value, path, profile)
        excerpt_lines = lines[s_idx : e_idx + 1]

    start_line = s_idx + 1
    end_line = e_idx + 1 if excerpt_lines else 0
    locator_fp = excerpt_fingerprint(lines, start_line, end_line) if lines else ""
    return {
        "lines": [start_line, end_line],
        "file_fingerprint": file_fp,
        "fingerprint": locator_fp,
    }


def _verify_value(excerpt_lines: list[str], kind: str, value: str, path: str) -> None:
    text = "\n".join(excerpt_lines)
    val = value.strip()
    if kind in ("file", "lines"):
        return
    if kind == "doc-section":
        wanted = re.escape(val.lstrip("#").strip())
        if not re.search(rf"^#{{1,6}}\s+.*{wanted}.*$", text, flags=re.I | re.M):
            raise LocatorError(f"doc-section {value!r} not in cited lines of {path}")
        return
    if kind == "symbol":
        token = _last_symbol(val)
        if not re.search(rf"\b{re.escape(token)}\b", text):
            raise LocatorError(f"symbol {value!r} not in cited lines of {path}")
        return
    if kind == "route" and " " in val:
        path_only = val.rsplit(" ", 1)[-1]
        if path_only in text:
            return
    if val not in text:
        raise LocatorError(f"{kind} {value!r} not in cited lines of {path}")
