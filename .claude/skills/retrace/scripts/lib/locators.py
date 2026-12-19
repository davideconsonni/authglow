"""Resolve evidence locators to real lines and canonical fingerprints.

Universal locators are ``file`` and ``lines``. Convenience locators
(``symbol``, ``route``, ``test``, ``migration``) resolve through declarative
profiles in ``scripts/profiles`` and optional project profiles in
``<root>/.retrace/profiles``. Unknown extensions use the generic line profile,
so every text file remains citable.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

from .codegraph import CodeGraphError, find_route, find_symbol, require_codegraph
from .core import excerpt_fingerprint, file_fingerprint, read_lines

LOCATOR_KINDS = {"symbol", "route", "test", "migration", "doc-section", "file", "lines"}
PROFILES_DIR = Path(__file__).resolve().parent.parent / "profiles"


class LocatorError(Exception):
    pass


@lru_cache(maxsize=16)
def _load_profile_dir(directory: str) -> tuple[dict[str, Any], ...]:
    base = Path(directory)
    if not base.is_dir():
        return ()
    profiles: list[dict[str, Any]] = []
    for path in sorted(base.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise LocatorError(f"cannot load locator profile {path}: {exc}") from exc
        if not isinstance(data, dict) or data.get("schema") != 1 or not data.get("id"):
            raise LocatorError(f"invalid locator profile schema in {path}")
        if not isinstance(data.get("extensions"), list):
            raise LocatorError(f"profile {data.get('id')!r} must declare an extensions list")
        profiles.append(data)
    return tuple(profiles)


def _profiles_for(root: Optional[Path]) -> list[dict[str, Any]]:
    by_id: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    directories = [str(PROFILES_DIR)]
    if root is not None:
        local = root / ".retrace" / "profiles"
        if local.is_dir():
            directories.append(str(local.resolve()))
    for directory in directories:
        for profile in _load_profile_dir(directory):
            pid = str(profile["id"])
            if pid not in by_id:
                order.append(pid)
            by_id[pid] = profile
    return [by_id[pid] for pid in order]


def profile_for(path: str, root: Optional[Path] = None) -> Optional[dict[str, Any]]:
    suffix = Path(path).suffix.lower()
    generic: Optional[dict[str, Any]] = None
    for profile in _profiles_for(root):
        extensions = {str(e).lower() for e in profile.get("extensions", [])}
        if suffix in extensions:
            return profile
        if "*" in extensions:
            generic = profile
    return generic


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


def _definition_patterns(token: str, profile: Optional[dict[str, Any]]) -> list[str]:
    if not profile:
        return []
    escaped = re.escape(token)
    return [
        str(pattern).replace("{token}", escaped)
        for pattern in profile.get("definition_patterns", [])
    ]


def _parse_lines_value(value: str) -> Optional[tuple[int, int]]:
    match = re.match(r"^\s*(\d+)\s*[-:]\s*(\d+)\s*$", value or "")
    if not match:
        return None
    return int(match.group(1)), int(match.group(2))


def _find_line(
    lines: list[str],
    kind: str,
    value: str,
    path: str,
    profile: Optional[dict[str, Any]],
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
                    return _block(lines, idx, profile)
        if kind == "migration":
            stem = Path(val).stem.lower()
            if stem and stem in Path(path).stem.lower():
                return 0, max(0, len(lines) - 1)
        raise LocatorError(f"{kind} locator not found: {value!r}")

    if kind == "symbol":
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


def _starts_with_any(line: str, prefixes: list[str]) -> bool:
    stripped = line.strip()
    return any(prefix and stripped.startswith(prefix) for prefix in prefixes)


def _strip_comment(line: str, prefixes: list[str]) -> str:
    cut = len(line)
    for prefix in prefixes:
        if prefix:
            pos = line.find(prefix)
            if 0 <= pos < cut:
                cut = pos
    return line[:cut]


def _end_keyword_block(
    lines: list[str], idx: int, start: int, profile: dict[str, Any]
) -> tuple[int, int]:
    stripped = lines[idx]
    for pattern in profile.get("one_line_patterns", []):
        if re.search(str(pattern), stripped):
            return start, idx
    openers = [re.compile(str(p)) for p in profile.get("block_openers", [])]
    closers = [re.compile(str(p)) for p in profile.get("block_closers", [r"\bend\b"])]
    comment_prefixes = [str(p) for p in profile.get("comment_prefixes", [])]
    depth = 0
    for j in range(idx, len(lines)):
        text = _strip_comment(lines[j], comment_prefixes)
        opened = sum(len(rx.findall(text)) for rx in openers)
        closed = sum(len(rx.findall(text)) for rx in closers)
        if j == idx and opened == 0:
            return start, idx
        depth += opened - closed
        if depth <= 0:
            return start, j
    return start, max(idx, len(lines) - 1)


def _block(
    lines: list[str], idx: int, profile: Optional[dict[str, Any]]
) -> tuple[int, int]:
    """Resolve a symbol/route block around a match using a declarative profile."""
    if not lines:
        return 0, 0
    if profile is None:
        return idx, idx
    prefixes = [str(p) for p in profile.get("annotation_prefixes", [])]
    if prefixes and _starts_with_any(lines[idx], prefixes):
        target = idx + 1
        while target < len(lines) and (
            not lines[target].strip() or _starts_with_any(lines[target], prefixes)
        ):
            target += 1
        if target < len(lines):
            _start, end = _block(lines, target, profile)
            return idx, end
    start = idx
    while start > 0 and prefixes and _starts_with_any(lines[start - 1], prefixes):
        start -= 1

    style = str(profile.get("block", "line"))
    if style == "line":
        return start, idx

    if style == "indent":
        indent = len(lines[idx]) - len(lines[idx].lstrip(" "))
        end = idx
        comment_prefixes = [str(p) for p in profile.get("comment_prefixes", ["#"])]
        for j in range(idx + 1, len(lines)):
            line = lines[j]
            if not line.strip():
                continue
            current = len(line) - len(line.lstrip(" "))
            if current <= indent and not _starts_with_any(line, prefixes + comment_prefixes):
                break
            end = j
        return start, max(idx, end)

    if style == "brace":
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

    if style == "end_keyword":
        return _end_keyword_block(lines, idx, start, profile)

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
    try:
        require_codegraph(root)
    except CodeGraphError as exc:
        raise LocatorError(str(exc)) from exc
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
        profile = profile_for(path, root)
        s_idx = -1
        e_idx = -1
        if kind in ("symbol", "route"):
            try:
                nodes = (
                    find_symbol(root, resolved, value)
                    if kind == "symbol"
                    else find_route(root, resolved, value)
                )
            except CodeGraphError as exc:
                raise LocatorError(str(exc)) from exc
            if len(nodes) > 1:
                raise LocatorError(
                    f"{kind} {value!r} is ambiguous in CodeGraph ({len(nodes)} matches); "
                    "cite a line range"
                )
            if len(nodes) == 1:
                node = nodes[0]
                start_line = int(node.get("startLine") or 0)
                end_line = int(node.get("endLine") or start_line)
                if 1 <= start_line <= len(lines) and end_line >= start_line:
                    cand_s = start_line - 1
                    cand_e = min(end_line, len(lines)) - 1
                    if kind == "route":
                        cand_s, cand_e = _block(lines, cand_s, profile)
                        cand_e = min(cand_e, len(lines) - 1)
                    excerpt = lines[cand_s : cand_e + 1]
                    try:
                        _verify_value(excerpt, kind, value, path)
                    except LocatorError:
                        pass
                    else:
                        s_idx, e_idx = cand_s, cand_e
        if s_idx < 0 or e_idx < 0:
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
