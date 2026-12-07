#!/usr/bin/env python3
"""Fail when the documentation drifts from the code.

Read-only checks, standard library only:

1. every relative Markdown link resolves;
2. every documented HTTP endpoint (method + path) exists in
   ``backend/authglow/api``, ``backend/main.py`` or the SPA route table;
3. ``backend/.env.example`` documents every ``Settings`` field;
4. root, product and internals docs do not mention known-removed paths.

Run from the repository root::

    python backend/scripts/check_docs.py

Exit code is 1 when any check fails. ``docs/project/`` is treated as a
historical record and is excluded from the stale-phrase check; its links are
still validated.
"""

from __future__ import annotations

import argparse
import ast
import re
import sys
from pathlib import Path

LINK_RE = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
DECORATOR_RE = re.compile(
    r"@(?:router|app)\.(get|post|put|patch|delete)\(\s*[\"']([^\"']*)[\"']",
    re.IGNORECASE,
)
ROUTER_PREFIX_RE = re.compile(
    r"APIRouter\([^)]*?prefix\s*=\s*[\"']([^\"']*)",
    re.DOTALL,
)
ADD_ROUTE_RE = re.compile(
    r"add_api_route\(\s*[\"']([^\"']+)[\"'][\s\S]*?methods\s*=\s*\[([^\]]*)\]"
)
SPA_ROUTE_RE = re.compile(r"[\"'](/[A-Za-z0-9_\-./{}:]*)['\"]")
DOC_METHOD_RE = re.compile(r"`(GET|POST|PUT|PATCH|DELETE)\s+(/[^`\s]+)`", re.IGNORECASE)
DOC_TABLE_RE = re.compile(r"^\|\s*`(/[^`]+)`\s*\|\s*([A-Za-z, ]+)\s*\|", re.MULTILINE)
ENV_KEY_RE = re.compile(r"^#?\s*([A-Z][A-Z0-9_]*)=", re.MULTILINE)

SKIP_LINK_PREFIXES = ("http://", "https://", "mailto:", "#", "<")

# Routes served outside ``api/`` that the docs may legitimately mention.
EXTRA_HTTP_ROUTES = {"/", "/health", "/docs", "/redoc", "/openapi.json"}

# Environment keys consumed by the container images, not by ``Settings``.
ALLOWED_ENV_EXTRAS = {"UVICORN_WORKERS"}

# High-signal strings that must not reappear outside historical plans.
STALE_PHRASES = {
    "No tagged releases": "release status is stale",
    "repositories/protocols.py": "the protocols are a package now",
    "api/login.py": "module does not exist",
    "api/token.py": "module does not exist",
    "auth.py:1395": "line reference moved during the router split",
}

FEATURES_DOC = Path("docs/product/reference/features.md")
ENV_EXAMPLE = Path("backend/.env.example")
SETTINGS_MODULE = Path("backend/authglow/core/config.py")
ROUTER_DIR = Path("backend/authglow/api")
CONSTANTS_MODULE = Path("frontend/src/lib/constants.ts")


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="ignore")


def markdown_files(root: Path) -> list[Path]:
    """Every Markdown file under the root and ``docs/`` (no duplicate)."""
    files = sorted(root.glob("*.md"))
    docs = root / "docs"
    if docs.is_dir():
        files.extend(sorted(docs.rglob("*.md")))
    return files


def check_links(root: Path) -> list[str]:
    issues: list[str] = []
    for md in markdown_files(root):
        for match in LINK_RE.finditer(_read(md)):
            target = match.group(1)
            if target.startswith(SKIP_LINK_PREFIXES):
                continue
            target = target.split("#", 1)[0].strip()
            if not target:
                continue
            if not (md.parent / target).resolve().exists():
                issues.append(f"broken link: {md.relative_to(root).as_posix()} -> {target}")
    return issues


def collect_api_routes(root: Path) -> set[tuple[str, str]]:
    """(METHOD, path) pairs declared with decorators or ``add_api_route``."""
    routes: set[tuple[str, str]] = set()
    router_dir = root / ROUTER_DIR
    if router_dir.is_dir():
        for module in sorted(router_dir.glob("*.py")):
            text = _read(module)
            prefix_match = ROUTER_PREFIX_RE.search(text)
            prefix = prefix_match.group(1) if prefix_match else ""
            for match in DECORATOR_RE.finditer(text):
                routes.add((match.group(1).upper(), prefix + match.group(2)))
            for match in ADD_ROUTE_RE.finditer(text):
                path = match.group(1)
                for method in re.findall(r"[A-Za-z]+", match.group(2)):
                    routes.add((method.upper(), path))

    main_module = root / "backend/main.py"
    if main_module.exists():
        for match in DECORATOR_RE.finditer(_read(main_module)):
            routes.add((match.group(1).upper(), match.group(2)))
    return routes


def collect_spa_routes(root: Path) -> set[str]:
    constants = root / CONSTANTS_MODULE
    if not constants.exists():
        return set()
    return {
        match.group(1)
        for match in SPA_ROUTE_RE.finditer(_read(constants))
        if match.group(1) not in {"//", "/"}
    } | {"/"}


def normalize_path(path: str) -> str:
    path = path.split("?", 1)[0].split("#", 1)[0].rstrip(".,;:")
    path = re.sub(r"\{[^}]+\}", "{param}", path)
    return path.rstrip("/") or "/"


def documented_endpoints(root: Path) -> list[tuple[str, str]]:
    features = root / FEATURES_DOC
    if not features.exists():
        return []
    text = _read(features)
    pairs: set[tuple[str, str]] = set()
    for match in DOC_METHOD_RE.finditer(text):
        pairs.add((match.group(1).upper(), match.group(2)))
    for match in DOC_TABLE_RE.finditer(text):
        for method in match.group(2).split(","):
            method = method.strip().upper()
            if method in {"GET", "POST", "PUT", "PATCH", "DELETE"}:
                pairs.add((method, match.group(1)))
    return sorted(pairs)


def check_endpoints(root: Path) -> list[str]:
    api = {(method, normalize_path(path)) for method, path in collect_api_routes(root)}
    spa = {normalize_path(path) for path in collect_spa_routes(root)}
    issues: list[str] = []
    for method, path in documented_endpoints(root):
        key = (method, normalize_path(path))
        if key in api:
            continue
        if key[1] in spa or key[1] in EXTRA_HTTP_ROUTES:
            continue
        issues.append(f"documented endpoint not found: {method} {path}")
    return issues


def collect_settings_fields(root: Path) -> list[str]:
    module = root / SETTINGS_MODULE
    if not module.exists():
        return []
    tree = ast.parse(_read(module))
    fields: list[str] = []

    class Visitor(ast.NodeVisitor):
        def visit_ClassDef(self, node: ast.ClassDef) -> None:
            if node.name != "Settings":
                self.generic_visit(node)
                return
            for statement in node.body:
                if isinstance(statement, ast.AnnAssign) and isinstance(
                    statement.target, ast.Name
                ):
                    fields.append(statement.target.id)

    Visitor().visit(tree)
    return fields


def check_env(root: Path) -> list[str]:
    example = root / ENV_EXAMPLE
    if not example.exists():
        return []
    env_keys = set(ENV_KEY_RE.findall(_read(example)))
    issues = [
        f"setting not documented in .env.example: {field.upper()}"
        for field in collect_settings_fields(root)
        if field.upper() not in env_keys
    ]
    issues.extend(
        f"env key without a Settings field: {key}"
        for key in sorted(env_keys - ALLOWED_ENV_EXTRAS)
        if key.lower() not in {field.lower() for field in collect_settings_fields(root)}
    )
    return issues


def check_stale_phrases(root: Path) -> list[str]:
    scopes = [root]
    for name in ("docs/product", "docs/internals"):
        scope = root / name
        if scope.is_dir():
            scopes.append(scope)
    issues: list[str] = []
    for scope in scopes:
        files = sorted(scope.glob("*.md")) if scope == root else sorted(scope.rglob("*.md"))
        for md in files:
            text = _read(md)
            for phrase, reason in STALE_PHRASES.items():
                if phrase in text:
                    issues.append(
                        f"stale phrase in {md.relative_to(root).as_posix()}: "
                        f"{phrase!r} ({reason})"
                    )
    return issues


def run_checks(root: Path) -> dict[str, list[str]]:
    root = root.resolve()
    return {
        "links": check_links(root),
        "endpoints": check_endpoints(root),
        "env": check_env(root),
        "stale": check_stale_phrases(root),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check documentation against the code.")
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(__file__).resolve().parents[2],
        help="repository root (default: two levels above this script)",
    )
    args = parser.parse_args(argv)

    report = run_checks(args.root)
    total = sum(len(issues) for issues in report.values())
    labels = {
        "links": "relative links",
        "endpoints": "documented endpoints",
        "env": ".env.example coverage",
        "stale": "stale phrases",
    }
    for name, issues in report.items():
        status = "ok" if not issues else f"{len(issues)} issue(s)"
        print(f"{labels[name]:<24} {status}")
        for issue in issues:
            print(f"  - {issue}")

    if total:
        print(f"\nFAIL: {total} documentation drift issue(s)")
        return 1
    print("\nOK: documentation matches the code")
    return 0


if __name__ == "__main__":
    sys.exit(main())
