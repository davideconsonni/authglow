"""Shared fixtures and backend builders for the contract suite.

A backend builder receives ``(base_settings, tmp_path)`` and returns a
:class:`ContractBackend` (sync or awaitable). The fixture is async so the
``postgres`` builder can create a temporary database, migrate it to Alembic
head, initialize the engine, and pass a ``cleanup`` awaitable that drops the
database after each test. Adding a backend means registering one builder in
``_BACKEND_BUILDERS``; the behavioral contracts themselves are not duplicated.

Backends implementing only a subset of protocols are supported: ``repo()``
skips a contract test when the backend has no repository for the requested
entity yet (the Postgres mapping grows task by task, PG-12…PG-23).
"""

from __future__ import annotations

import asyncio
import inspect
import os
import uuid
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, Optional, Union

import pytest


class ContractBackend:
    """Builds repositories for one backend against an isolated store."""

    name: str = ""

    def __init__(
        self,
        name: str,
        settings: Any,
        cleanup: Optional[Callable[[], Any]] = None,
    ) -> None:
        self.name = name
        self.settings = settings
        self._cleanup = cleanup

    def repo(self, entity: str) -> Any:
        """Resolve *entity*'s repository for this backend."""
        from authglow.repositories import dependencies as deps

        mapping = deps._REGISTRY.get(self.name, {})
        if entity not in mapping:
            pytest.skip(f"{self.name!r} backend has no repository for entity {entity!r} yet")
        return deps._resolve(entity, self.settings)

    async def aclose(self) -> None:
        """Run the builder-supplied cleanup (no-op for the file backend)."""
        if self._cleanup is None:
            return
        result = self._cleanup()
        if inspect.isawaitable(result):
            await result


def _make_file_backend(base_settings, tmp_path: Path) -> ContractBackend:
    storage = tmp_path / "storage"
    settings = base_settings.model_copy(
        update={
            "storage_path": str(storage),
            "repository_backend": "file",
        }
    )
    return ContractBackend("file", settings)


async def _admin_execute(admin_url: str, statement: str) -> None:
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    engine = create_async_engine(admin_url, isolation_level="AUTOCOMMIT")
    try:
        async with engine.connect() as connection:
            await connection.execute(text(statement))
    finally:
        await engine.dispose()


def _upgrade_database_to_head(database_url: str) -> None:
    from alembic import command
    from alembic.config import Config

    from authglow.repositories.postgres import db

    config = Config(str(db.backend_root() / "alembic.ini"))
    config.attributes["database_url"] = database_url
    command.upgrade(config, "head")


async def _make_postgres_backend(base_settings, tmp_path: Path) -> ContractBackend:
    from sqlalchemy.engine import make_url

    from authglow.repositories.postgres import db

    base_url = os.environ.get("AUTHGLOW_TEST_DATABASE_URL", "").strip()
    if not base_url:
        pytest.skip("AUTHGLOW_TEST_DATABASE_URL not set (needs a disposable PostgreSQL server)")

    parsed = make_url(db.normalize_database_url(base_url))
    admin_url = parsed.set(database="postgres").render_as_string(hide_password=False)
    name = f"authglow_test_{uuid.uuid4().hex[:12]}"
    database_url = parsed.set(database=name).render_as_string(hide_password=False)

    async def _drop() -> None:
        await db.shutdown_database()
        await _admin_execute(admin_url, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')

    await _admin_execute(admin_url, f'CREATE DATABASE "{name}"')
    try:
        # Alembic's async env calls asyncio.run(), so run it in a worker thread.
        await asyncio.to_thread(_upgrade_database_to_head, database_url)
        await db.init_database(database_url)
    except Exception:
        await _drop()
        raise

    # ``base_settings.__class__`` is the real Settings class (the autouse test
    # fixture patches ``authglow.core.config.Settings`` to return test_settings).
    settings = base_settings.__class__(
        **{
            **base_settings.model_dump(),
            "repository_backend": "postgres",
            "database_url": database_url,
        }
    )
    return ContractBackend("postgres", settings, cleanup=_drop)


_BuilderResult = Union[ContractBackend, Awaitable[ContractBackend]]
_BACKEND_BUILDERS: Dict[str, Callable[[Any, Path], _BuilderResult]] = {
    "file": _make_file_backend,
    "postgres": _make_postgres_backend,
}


@pytest.fixture(params=sorted(_BACKEND_BUILDERS))
async def backend(request, test_settings, tmp_path):
    """Return an isolated ContractBackend (one per test / backend)."""
    builder = _BACKEND_BUILDERS[request.param]
    built = builder(test_settings, tmp_path)
    if inspect.isawaitable(built):
        built = await built
    try:
        yield built
    finally:
        await built.aclose()
