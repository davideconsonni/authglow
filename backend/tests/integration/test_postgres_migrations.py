"""Postgres migration/startup integration tests (PG-09).

Skipped unless ``AUTHGLOW_TEST_DATABASE_URL`` points at a disposable Postgres
server/database (local: podman ``postgres:16`` container; CI: service
container). Each test creates and drops its own temporary database, so the
suite is safe under ``pytest -n auto``. Run from ``backend/``::

    AUTHGLOW_TEST_DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:55432/authglow_test \
        pytest tests/integration/test_postgres_migrations.py
"""

from __future__ import annotations

import os
import subprocess
import sys
import uuid
from typing import AsyncIterator

import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine

from authglow.repositories.postgres import db

TEST_DATABASE_URL = os.environ.get("AUTHGLOW_TEST_DATABASE_URL", "")

pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL,
    reason="AUTHGLOW_TEST_DATABASE_URL not set (needs a disposable PostgreSQL server)",
)


def _admin_url(url: str) -> str:
    """Return an asyncpg URL for the ``postgres`` maintenance database."""
    parsed = make_url(db.normalize_database_url(url))
    return parsed.set(database="postgres").render_as_string(hide_password=False)


async def _admin_execute(url: str, statement: str) -> None:
    engine = create_async_engine(url, isolation_level="AUTOCOMMIT")
    try:
        async with engine.connect() as connection:
            await connection.execute(text(statement))
    finally:
        await engine.dispose()


def _url_for_database(base_url: str, name: str) -> str:
    parsed = make_url(db.normalize_database_url(base_url))
    return parsed.set(database=name).render_as_string(hide_password=False)


@pytest.fixture
async def database_url() -> AsyncIterator[str]:
    """A fresh, empty database created for one test and dropped afterwards."""
    admin = _admin_url(TEST_DATABASE_URL)
    name = f"authglow_test_{uuid.uuid4().hex[:12]}"
    await _admin_execute(admin, f'CREATE DATABASE "{name}"')
    try:
        await db.shutdown_database()
        yield _url_for_database(TEST_DATABASE_URL, name)
    finally:
        await db.shutdown_database()
        await _admin_execute(admin, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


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
    async def test_unmigrated_database_fails_with_clear_error(self, database_url: str) -> None:
        with pytest.raises(db.DatabaseNotMigratedError, match="alembic upgrade head"):
            await db.init_database(database_url)
        assert db.is_initialized() is False

    async def test_unreachable_database_fails_with_clear_error(self) -> None:
        with pytest.raises(db.DatabaseUnavailableError, match="Cannot connect to PostgreSQL"):
            await db.init_database("postgresql://postgres:postgres@127.0.0.1:1/authglow_test")

    async def test_upgrade_head_then_init_and_healthcheck(self, database_url: str) -> None:
        result = _run_alembic(database_url, "upgrade", "head")
        assert result.returncode == 0, result.stderr
        # Second run is idempotent.
        again = _run_alembic(database_url, "upgrade", "head")
        assert again.returncode == 0, again.stderr

        database = await db.init_database(database_url)
        assert db.is_initialized() is True
        assert await database.healthcheck() is True
        await db.shutdown_database()
        assert db.is_initialized() is False

    async def test_upgrade_from_empty_is_reproducible_and_downgradable(
        self, database_url: str
    ) -> None:
        heads = db.expected_schema_heads()
        assert heads, "at least the baseline revision must exist"

        async def _recorded_revisions() -> set[str]:
            engine = db.create_postgres_engine(database_url)
            try:
                async with engine.connect() as connection:
                    rows = await connection.execute(
                        text("SELECT version_num FROM alembic_version")
                    )
                    return {str(row[0]) for row in rows}
            finally:
                await engine.dispose()

        result = _run_alembic(database_url, "upgrade", "head")
        assert result.returncode == 0, result.stderr
        assert await _recorded_revisions() == heads

        # Downgrade to base clears the recorded revision (table stays empty),
        # then upgrade head again reproduces the same head.
        down = _run_alembic(database_url, "downgrade", "base")
        assert down.returncode == 0, down.stderr
        assert await _recorded_revisions() == set()

        up_again = _run_alembic(database_url, "upgrade", "head")
        assert up_again.returncode == 0, up_again.stderr
        assert await _recorded_revisions() == heads

    async def test_behind_head_schema_fails_with_clear_error(self, database_url: str) -> None:
        # Simulate a database stamped with an older revision than head.
        engine = db.create_postgres_engine(database_url)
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
            await db.init_database(database_url)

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
