"""Canonical hashing, JSON and small filesystem helpers (stdlib only)."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional


def normalize_bytes(data: bytes) -> bytes:
    """Normalize line endings so fingerprints are stable across platforms."""
    return data.replace(b"\r\n", b"\n")


def fingerprint_bytes(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(normalize_bytes(data)).hexdigest()


def file_fingerprint(path: Path) -> str:
    return fingerprint_bytes(path.read_bytes())


def read_lines(path: Path) -> list[str]:
    text = normalize_bytes(path.read_bytes()).decode("utf-8", errors="replace")
    return text.splitlines()


def excerpt_bytes(lines: list[str], start: int, end: int) -> bytes:
    """Return 1-based inclusive lines joined by LF, without a trailing newline."""
    if start < 1 or end < start:
        return b""
    selected = lines[start - 1 : end]
    return "\n".join(selected).encode("utf-8")


def excerpt_fingerprint(lines: list[str], start: int, end: int) -> str:
    return fingerprint_bytes(excerpt_bytes(lines, start, end))


def utcnow_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def load_json(path: Path, default: Any = None) -> Any:
    if not path.is_file():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data: Any) -> None:
    write_text(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".retrace-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def parse_line_range(value: Optional[str]) -> Optional[list[int]]:
    if not value:
        return None
    if ":" not in value:
        raise ValueError("line range must look like START:END")
    start, end = value.split(":", 1)
    return [int(start), int(end)]


def rel_posix(path: Path, base: Path) -> str:
    try:
        return path.resolve().relative_to(base.resolve()).as_posix()
    except ValueError:
        return path.as_posix()
