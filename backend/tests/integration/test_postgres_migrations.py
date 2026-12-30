"""Postgres migration/startup integration tests (PG-09/PG-10/PG-11).

Skipped unless ``AUTHGLOW_TEST_DATABASE_URL`` points at a disposable Postgres
server/database (local: podman ``postgres:16`` container; CI: service
container). Each test gets its own temporary database from the
``postgres_database_url`` fixture (root ``conftest.py``), so the suite is safe
under ``pytest -n auto``. Run from ``backend/``::

    AUTHGLOW_TEST_DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:55432/authglow_test \
        pytest tests/integration/test_postgres_migrations.py
"""

from __future__ import annotations

import os
import subprocess
import sys

import pytest
from sqlalchemy import text

from authglow.repositories.postgres import db

TEST_DATABASE_URL = os.environ.get("AUTHGLOW_TEST_DATABASE_URL", "")

pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL,
    reason="AUTHGLOW_TEST_DATABASE_URL not set (needs a disposable PostgreSQL server)",
)


def _run_alembic(url: str, *args: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["DATABASE_URL"] = url
    return subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=db.backend_root(),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


class TestPostgresStartup:
    async def test_unmigrated_database_fails_with_clear_error(
        self, postgres_database_url: str
    ) -> None:
        with pytest.raises(db.DatabaseNotMigratedError, match="alembic upgrade head"):
            await db.init_database(postgres_database_url)
        assert db.is_initialized() is False

    async def test_unreachable_database_fails_with_clear_error(self) -> None:
        with pytest.raises(db.DatabaseUnavailableError, match="Cannot connect to PostgreSQL"):
            await db.init_database("postgresql://postgres:postgres@127.0.0.1:1/authglow_test")

    async def test_upgrade_head_then_init_and_healthcheck(
        self, postgres_database_url: str
    ) -> None:
        result = _run_alembic(postgres_database_url, "upgrade", "head")
        assert result.returncode == 0, result.stderr
        # Second run is idempotent.
        again = _run_alembic(postgres_database_url, "upgrade", "head")
        assert again.returncode == 0, again.stderr

        database = await db.init_database(postgres_database_url)
        assert db.is_initialized() is True
        assert await database.healthcheck() is True
        await db.shutdown_database()
        assert db.is_initialized() is False

    async def test_upgrade_from_empty_is_reproducible_and_downgradable(
        self, postgres_database_url: str
    ) -> None:
        heads = db.expected_schema_heads()
        assert heads, "at least the baseline revision must exist"

        async def _recorded_revisions() -> set[str]:
            engine = db.create_postgres_engine(postgres_database_url)
            try:
                async with engine.connect() as connection:
                    rows = await connection.execute(
                        text("SELECT version_num FROM alembic_version")
                    )
                    return {str(row[0]) for row in rows}
            finally:
                await engine.dispose()

        result = _run_alembic(postgres_database_url, "upgrade", "head")
        assert result.returncode == 0, result.stderr
        assert await _recorded_revisions() == heads

        # Downgrade to base clears the recorded revision (table stays empty),
        # then upgrade head again reproduces the same head.
        down = _run_alembic(postgres_database_url, "downgrade", "base")
        assert down.returncode == 0, down.stderr
        assert await _recorded_revisions() == set()

        up_again = _run_alembic(postgres_database_url, "upgrade", "head")
        assert up_again.returncode == 0, up_again.stderr
        assert await _recorded_revisions() == heads

    async def test_behind_head_schema_fails_with_clear_error(
        self, postgres_database_url: str
    ) -> None:
        # Simulate a database stamped with an older revision than head.
        engine = db.create_postgres_engine(postgres_database_url)
        try:
            async with engine.begin() as connection:
                await connection.execute(
                    text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)")
                )
                await connection.execute(
                    text("INSERT INTO alembic_version (version_num) VALUES ('0000_old')")
                )
        finally:
            await engine.dispose()

        with pytest.raises(db.DatabaseNotMigratedError, match="not at head"):
            await db.init_database(postgres_database_url)

    def test_missing_database_url_for_alembic_is_clear(self) -> None:
        env = os.environ.copy()
        env.pop("DATABASE_URL", None)
        result = subprocess.run(
            [sys.executable, "-m", "alembic", "current"],
            cwd=db.backend_root(),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode != 0
        assert "DATABASE_URL is required" in result.stderr


class TestPostgresSettingsSmoke:
    """PG-11 smoke: Settings(repository_backend='postgres') drives a real DB."""

    async def test_postgres_settings_start_and_healthcheck(
        self, postgres_database_url: str, test_settings
    ) -> None:
        # ``test_settings.__class__`` is the real Settings class: the autouse
        # fixture patches ``authglow.core.config.Settings`` to return the
        # pre-built test_settings instance for every call.
        settings = test_settings.__class__(
            **{
                **test_settings.model_dump(),
                "repository_backend": "postgres",
                "database_url": postgres_database_url,
            }
        )
        assert settings.repository_backend == "postgres"
        assert settings.database_url is not None
        assert settings.database_url.get_secret_value() == postgres_database_url

        migrated = _run_alembic(postgres_database_url, "upgrade", "head")
        assert migrated.returncode == 0, migrated.stderr

        database = await db.init_database(settings.database_url.get_secret_value())
        try:
            assert await database.healthcheck() is True
            assert db.is_initialized() is True
        finally:
            await db.shutdown_database()
            assert db.is_initialized() is False
