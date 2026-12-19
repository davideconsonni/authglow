from __future__ import annotations

import json
from pathlib import Path

import pytest

from conftest import run_script
from lib.core import excerpt_fingerprint, file_fingerprint, read_lines
from lib.locators import LocatorError, resolve_locator


def test_crlf_and_lf_files_have_the_same_fingerprint(tmp_path: Path) -> None:
    lf = tmp_path / "lf.txt"
    crlf = tmp_path / "crlf.txt"
    lf.write_bytes(b"one\ntwo\n")
    crlf.write_bytes(b"one\r\ntwo\r\n")
    assert file_fingerprint(lf) == file_fingerprint(crlf)


def test_excerpt_has_no_trailing_newline_and_differs_from_whole_file(tmp_path: Path) -> None:
    path = tmp_path / "sample.py"
    path.write_bytes(b"one\ntwo\nthree\n")
    lines = read_lines(path)
    excerpt = excerpt_fingerprint(lines, 1, 2)
    assert excerpt != file_fingerprint(path)
    # Explicit expected hash of b"one\ntwo" (no final newline).
    import hashlib

    assert excerpt == "sha256:" + hashlib.sha256(b"one\ntwo").hexdigest()


def test_fingerprint_cli_matches_library(tmp_path: Path) -> None:
    path = tmp_path / "sample.py"
    path.write_bytes(b"one\r\ntwo\r\n")
    proc = run_script("retrace.py", "fingerprint", str(path), "--lines", "1:2")
    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout)
    assert data["fingerprint"] == excerpt_fingerprint(read_lines(path), 1, 2)
    assert data["file_fingerprint"] == file_fingerprint(path)


def test_symbol_locator_resolves_indented_block(tmp_path: Path) -> None:
    (tmp_path / "mod.py").write_text(
        "class A:\n    def login(self):\n        return 1\n\ndef other():\n    pass\n",
        encoding="utf-8",
    )
    result = resolve_locator(tmp_path, ".", "mod.py", "symbol", "A.login")
    assert result["lines"] == [2, 3]


def test_ambiguous_symbol_requires_line_range(tmp_path: Path) -> None:
    (tmp_path / "mod.py").write_text("def dup():\n    pass\n\ndef dup():\n    pass\n", encoding="utf-8")
    with pytest.raises(LocatorError, match="ambiguous"):
        resolve_locator(tmp_path, ".", "mod.py", "symbol", "dup")
    explicit = resolve_locator(tmp_path, ".", "mod.py", "symbol", "dup", [4, 5])
    assert explicit["lines"] == [4, 5]


def test_route_and_doc_section_locators(tmp_path: Path) -> None:
    (tmp_path / "routes.py").write_text(
        "@router.post('/login')\ndef login():\n    return 1\n", encoding="utf-8"
    )
    route = resolve_locator(tmp_path, ".", "routes.py", "route", "POST /login")
    assert route["lines"] == [1, 3]
    doc = tmp_path / "spec.md"
    doc.write_text("# Title\n\n## Login flow\none\n\n## Other\ntwo\n", encoding="utf-8")
    section = resolve_locator(tmp_path, ".", "spec.md", "doc-section", "Login flow")
    assert section["lines"] == [3, 5]


def test_locator_fails_for_missing_file_symbol_and_bad_lines(tmp_path: Path) -> None:
    (tmp_path / "mod.py").write_text("def login():\n    pass\n", encoding="utf-8")
    with pytest.raises(LocatorError, match="file missing"):
        resolve_locator(tmp_path, ".", "nope.py", "symbol", "login")
    with pytest.raises(LocatorError, match="symbol not found"):
        resolve_locator(tmp_path, ".", "mod.py", "symbol", "ghost")
    with pytest.raises(LocatorError, match="not in cited lines"):
        resolve_locator(tmp_path, ".", "mod.py", "symbol", "login", [2, 2])


def test_module_relative_resolution(tmp_path: Path) -> None:
    (tmp_path / "backend").mkdir()
    (tmp_path / "backend" / "auth.py").write_text("def login():\n    return True\n", encoding="utf-8")
    result = resolve_locator(tmp_path, "backend", "auth.py", "symbol", "login")
    assert result["lines"] == [1, 2]
