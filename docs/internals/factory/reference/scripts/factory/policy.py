#!/usr/bin/env python3
"""Single source of truth for factory denylisted paths.

Files matching these patterns may not be modified by a factory branch. The
publish job rejects a branch whose diff against the base touches any path
here, before pushing or opening a pull request.
"""

from __future__ import annotations

import fnmatch

DENYLIST_PATTERNS: tuple[str, ...] = (
    "backend/scripts/verify.py",
    "backend/scripts/affected_tests.py",
    "backend/scripts/check_docs.py",
    "backend/scripts/factory_result_check.py",
    "backend/scripts/factory/**",
    "backend/scripts/codegraph_warmup.py",
    "backend/scripts/export_factory_kit.py",
    ".github/**",
    ".opencode/**",
    "opencode.json",
)


def is_denied(path: str) -> bool:
    """True when a repository-relative path is covered by the denylist."""
    normalized = path.strip().replace("\\", "/")
    return any(fnmatch.fnmatchcase(normalized, pattern) for pattern in DENYLIST_PATTERNS)


def denied_paths(paths: list[str]) -> list[str]:
    """Return the subset of *paths* that the factory may not touch."""
    return [path for path in paths if is_denied(path)]
