"""Unit tests for the Postgres engine/session stack (PG-09)."""

from __future__ import annotations

from typing import Any, List, Optional, Tuple

import pytest
from pydantic import SecretStr

from authglow.repositories.postgres import db


class _FakeConnection:
    def __init__(
        self,
        *,
        exists: Any = "alembic_version",
        rows: Optional[List[Tuple[str]]] = None,
        connect_error: Optional[Exception] = None,
        execute_error: Optional[Exception] = None,
    ) -> None:
        self._exists = exists
        self._rows = rows or []
        self._connect_error = connect_error
        self._execute_error = execute_error
        self.executed: List[Any] = []

    async def __aenter__(self) -> "_FakeConnection":
        if self._connect_error is not None:
            raise self._connect_error
        return self

    async def __aexit__(self, *exc_info: Any) -> bool:
        return False

    async def scalar(self, statement: Any) -> Any:
        return self._exists

    async def execute(self, statement: Any) -> Any:
        self.executed.append(statement)
        if self._execute_error is not None:
            raise self._execute_error
        return list(self._rows)


class _FakeEngine:
    def __init__(
        self,
        *,
        exists: Any = "alembic_version",
        rows: Optional[List[Tuple[str]]] = None,
        connect_error: Optional[Exception] = None,
        execute_error: Optional[Exception] = None,
    ) -> None:
        self._exists = exists
        self._rows = rows or []
        self._connect_error = connect_error
        self._execute_error = execute_error
        self.disposed = False

    def connect(self) -> _FakeConnection:
        return _FakeConnection(
            exists=self._exists,
            rows=self._rows,
            connect_error=self._connect_error,
            execute_error=self._execute_error,
        )

    async def dispose(self) -> None:
        self.disposed = True


@pytest.fixture(autouse=True)
async def _reset_global_database():
    """Keep the module-level handle isolated across tests/workers."""
    await db.shutdown_database()
    yield
    await db.shutdown_database()


class TestNormalizeDatabaseUrl:
    def test_postgresql_scheme_gets_asyncpg_driver(self) -> None:
        url = db.normalize_database_url("postgresql://u:p@localhost:5432/authglow")
        assert url == "postgresql+asyncpg://u:p@localhost:5432/authglow"

    def test_postgres_scheme_gets_asyncpg_driver(self) -> None:
        url = db.normalize_database_url("postgres://u:p@localhost/authglow")
        assert url == "postgresql+asyncpg://u:p@localhost/authglow"

    def test_asyncpg_url_is_preserved(self) -> None:
        raw = "postgresql+asyncpg://u:p@localhost/authglow"
        assert db.normalize_database_url(raw) == raw

    def test_empty_url_rejected(self) -> None:
        with pytest.raises(ValueError, match="empty"):
            db.normalize_database_url("   ")

    def test_unsupported_scheme_error_does_not_leak_secret(self) -> None:
        with pytest.raises(ValueError, match="Unsupported DATABASE_URL scheme") as excinfo:
            db.normalize_database_url("mysql://user:super-secret@host/db")
        assert "super-secret" not in str(excinfo.value)


class TestEngineCreation:
    def test_engine_is_lazy_and_uses_asyncpg(self) -> None:
        engine = db.create_postgres_engine("postgresql://u:p@localhost:5432/authglow")
        try:
            assert engine.url.drivername == "postgresql+asyncpg"
            # create_async_engine must not open a connection (no server running).
            assert engine.sync_engine.pool.checkedout() == 0
            assert engine.sync_engine.pool.size() == db._DEFAULT_POOL_SIZE
            assert engine.sync_engine.pool._max_overflow == db._DEFAULT_MAX_OVERFLOW
        finally:
            import asyncio

            asyncio.run(engine.dispose())

    def test_engine_pool_is_configurable(self) -> None:
        engine = db.create_postgres_engine(
            "postgresql://u:p@localhost:5432/authglow",
            pool_size=3,
            max_overflow=7,
            pool_timeout=5.0,
            pool_recycle=120,
        )
        try:
            assert engine.sync_engine.pool.size() == 3
            assert engine.sync_engine.pool._max_overflow == 7
            assert engine.sync_engine.pool._timeout == 5.0
            assert engine.sync_engine.pool._recycle == 120
        finally:
            import asyncio

            asyncio.run(engine.dispose())


class TestSchemaHeads:
    def test_expected_heads_reads_migrations_directory(self) -> None:
        heads = db.expected_schema_heads()
        assert heads
        assert all(isinstance(head, str) and head for head in heads)

    def test_missing_alembic_ini_fails_clearly(self, monkeypatch, tmp_path) -> None:
        monkeypatch.setattr(db, "backend_root", lambda: tmp_path)
        with pytest.raises(db.DatabaseStartupError, match=r"alembic\.ini"):
            db.expected_schema_heads()


class TestInitDatabase:
    async def test_get_database_before_init_fails_fast(self) -> None:
        assert db.is_initialized() is False
        with pytest.raises(RuntimeError, match="not initialized"):
            db.get_database()

    async def test_missing_alembic_version_is_clear(self, monkeypatch) -> None:
        engine = _FakeEngine(exists=None)
        monkeypatch.setattr(db, "create_postgres_engine", lambda raw, **kw: engine)

        with pytest.raises(db.DatabaseNotMigratedError, match="alembic upgrade head"):
            await db.init_database("postgresql://u:p@localhost/db", expected_heads={"head"})

        assert engine.disposed is True
        assert db.is_initialized() is False

    async def test_schema_behind_head_is_clear(self, monkeypatch) -> None:
        engine = _FakeEngine(rows=[("old",)])
        monkeypatch.setattr(db, "create_postgres_engine", lambda raw, **kw: engine)

        with pytest.raises(db.DatabaseNotMigratedError, match="not at head") as excinfo:
            await db.init_database("postgresql://u:p@localhost/db", expected_heads={"new"})
        assert "old" in str(excinfo.value)
        assert "new" in str(excinfo.value)
        assert engine.disposed is True

    async def test_connection_failure_is_wrapped_without_leaking_dsn(self, monkeypatch) -> None:
        engine = _FakeEngine(connect_error=OSError("connection refused"))
        monkeypatch.setattr(db, "create_postgres_engine", lambda raw, **kw: engine)

        with pytest.raises(
            db.DatabaseUnavailableError, match="Cannot connect to PostgreSQL"
        ) as exc:
            await db.init_database(
                "postgresql://user:super-secret@localhost:5432/db", expected_heads={"head"}
            )
        assert "super-secret" not in str(exc.value)
        assert engine.disposed is True

    async def test_success_stores_handle_and_shutdown_disposes(self, monkeypatch) -> None:
        engine = _FakeEngine(rows=[("head",)])
        monkeypatch.setattr(db, "create_postgres_engine", lambda raw, **kw: engine)

        database = await db.init_database("postgresql://u:p@localhost/db", expected_heads={"head"})
        assert db.is_initialized() is True
        assert db.get_database() is database
        assert db.get_engine() is engine
        assert db.get_session_factory() is database.session_factory
        assert engine.disposed is False

        await db.shutdown_database()
        assert engine.disposed is True
        assert db.is_initialized() is False
        # Idempotent shutdown.
        await db.shutdown_database()

    async def test_expected_heads_defaults_to_migrations_on_disk(self, monkeypatch) -> None:
        head = next(iter(db.expected_schema_heads()))
        engine = _FakeEngine(rows=[(head,)])
        monkeypatch.setattr(db, "create_postgres_engine", lambda raw, **kw: engine)

        await db.init_database("postgresql://u:p@localhost/db")
        assert db.is_initialized() is True

    async def test_healthcheck_runs_select_one(self, monkeypatch) -> None:
        engine = _FakeEngine(rows=[("head",)])
        monkeypatch.setattr(db, "create_postgres_engine", lambda raw, **kw: engine)
        database = await db.init_database("postgresql://u:p@localhost/db", expected_heads={"head"})
        assert await database.healthcheck() is True


class TestLifespanWiring:
    async def test_postgres_lifespan_initializes_and_disposes(self, monkeypatch) -> None:
        import main
        from authglow.repositories import dependencies as deps
        from authglow.repositories import uow

        calls: List[str] = []

        async def fake_init(url: str, **kwargs: object) -> object:
            calls.append(f"init:{url}")
            return object()

        async def fake_shutdown() -> None:
            calls.append("shutdown")

        monkeypatch.setattr(main.settings, "repository_backend", "postgres")
        monkeypatch.setattr(
            main.settings,
            "database_url",
            SecretStr("postgresql://u:p@localhost/db"),
        )
        monkeypatch.setattr(db, "init_database", fake_init)
        monkeypatch.setattr(db, "shutdown_database", fake_shutdown)
        # The real Postgres mapping only covers identities so far (PG-12);
        # swap in the file implementations so the lifespan can boot fully.
        original_registry = deps._REGISTRY["postgres"]
        original_uow = uow._BUILDERS["postgres"]
        deps.register_backend("postgres", deps._FILE_BACKEND)
        uow.register_unit_of_work("postgres", lambda settings: uow.NullUnitOfWork())
        try:
            async with main.app.router.lifespan_context(main.app):
                assert calls == ["init:postgresql://u:p@localhost/db"]
            assert calls == ["init:postgresql://u:p@localhost/db", "shutdown"]
        finally:
            deps._REGISTRY["postgres"] = original_registry
            uow._BUILDERS["postgres"] = original_uow

    async def test_postgres_lifespan_propagates_migration_error(self, monkeypatch) -> None:
        import main
        from authglow.repositories import dependencies as deps
        from authglow.repositories import uow

        async def failing_init(url: str, **kwargs: object) -> object:
            raise db.DatabaseNotMigratedError("Run 'alembic upgrade head'")

        monkeypatch.setattr(main.settings, "repository_backend", "postgres")
        monkeypatch.setattr(
            main.settings,
            "database_url",
            SecretStr("postgresql://u:p@localhost/db"),
        )
        monkeypatch.setattr(db, "init_database", failing_init)
        original_registry = deps._REGISTRY["postgres"]
        original_uow = uow._BUILDERS["postgres"]
        deps.register_backend("postgres", deps._FILE_BACKEND)
        uow.register_unit_of_work("postgres", lambda settings: uow.NullUnitOfWork())
        try:
            with pytest.raises(db.DatabaseNotMigratedError, match="alembic upgrade head"):
                async with main.app.router.lifespan_context(main.app):
                    pass
        finally:
            deps._REGISTRY["postgres"] = original_registry
            uow._BUILDERS["postgres"] = original_uow

    async def test_readiness_on_file_backend_is_ready(self) -> None:
        import main

        assert await main.readiness_check() == {"status": "ready"}

    async def test_readiness_on_postgres_failure_returns_503(self, monkeypatch) -> None:
        import main

        class _FailingDatabase:
            async def healthcheck(self) -> bool:
                raise RuntimeError("db down")

        monkeypatch.setattr(main.settings, "repository_backend", "postgres")
        monkeypatch.setattr(db, "get_database", lambda: _FailingDatabase())

        response = await main.readiness_check()
        assert response.status_code == 503
