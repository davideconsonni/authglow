"""Tests for the documentation drift checker."""

from __future__ import annotations

from pathlib import Path

from scripts import check_docs


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_repository_documentation_is_in_sync() -> None:
    root = Path(check_docs.__file__).resolve().parents[2]
    report = check_docs.run_checks(root)
    assert report == {name: [] for name in report}, report


def test_broken_link_is_reported(tmp_path: Path) -> None:
    _write(tmp_path / "README.md", "[missing](nope.md)\n")

    issues = check_docs.check_links(tmp_path)

    assert issues == ["broken link: README.md -> nope.md"]


def test_endpoint_checker_matches_api_and_spa(tmp_path: Path) -> None:
    _write(
        tmp_path / "backend/authglow/api/demo.py",
        'router = APIRouter(prefix="/api")\n\n'
        '@router.get("/ok")\n'
        "async def ok() -> None: ...\n",
    )
    _write(
        tmp_path / "frontend/src/lib/constants.ts",
        "export const ROUTES = { HOME: '/spa' } as const\n",
    )
    _write(
        tmp_path / "docs/product/reference/features.md",
        "`GET /api/ok`\n`GET /spa`\n`GET /api/missing`\n",
    )

    issues = check_docs.check_endpoints(tmp_path)

    assert issues == ["documented endpoint not found: GET /api/missing"]


def test_router_with_empty_path_is_collected(tmp_path: Path) -> None:
    _write(
        tmp_path / "backend/authglow/api/clients.py",
        'router = APIRouter(prefix="/api/clients")\n\n'
        '@router.post("")\n'
        "async def create() -> None: ...\n",
    )

    assert ("POST", "/api/clients") in check_docs.collect_api_routes(tmp_path)


def test_env_example_missing_setting_is_reported(tmp_path: Path) -> None:
    _write(
        tmp_path / "backend/authglow/core/config.py",
        "class Settings:\n"
        "    app_name: str = 'AuthGlow'\n"
        "    company_name: str = 'AuthGlow'\n",
    )
    _write(tmp_path / "backend/.env.example", "APP_NAME=AuthGlow\n")

    issues = check_docs.check_env(tmp_path)

    assert issues == ["setting not documented in .env.example: COMPANY_NAME"]


def test_env_example_unknown_key_is_reported(tmp_path: Path) -> None:
    _write(
        tmp_path / "backend/authglow/core/config.py",
        "class Settings:\n    app_name: str = 'AuthGlow'\n",
    )
    _write(tmp_path / "backend/.env.example", "APP_NAME=AuthGlow\nTOTALLY_UNKNOWN=1\n")

    issues = check_docs.check_env(tmp_path)

    assert any("TOTALLY_UNKNOWN" in issue for issue in issues)


def test_stale_phrases_skip_historical_plans(tmp_path: Path) -> None:
    _write(
        tmp_path / "docs/project/plans/archive/old.md",
        "repositories/protocols.py\n",
    )
    _write(
        tmp_path / "docs/internals/architecture/current.md",
        "repositories/protocols.py\n",
    )

    issues = check_docs.check_stale_phrases(tmp_path)

    assert len(issues) == 1
    assert "docs/internals/architecture/current.md" in issues[0]
