"""PostgreSQL engine/session lifecycle and schema readiness (PG-09).

No connection is created at import time. :func:`init_database` is called from
the application lifespan when ``REPOSITORY_BACKEND=postgres``; it builds the
async engine, verifies that the database is reachable and that the schema is
at the Alembic head, and stores the engine/session factory for the repository
implementations and the Unit of Work.

Migrations are explicit (``alembic upgrade head`` from ``backend/``): startup
never upgrades the schema, it fails with a clear :class:`DatabaseNotMigratedError`
when the ``alembic_version`` table is missing or behind head.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional, Set

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncConnection,
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

logger = structlog.get_logger("authglow.audit")

_ASYNC_PREFIX = "postgresql+asyncpg://"
_SUPPORTED_PREFIXES = ("postgresql://", "postgres://", _ASYNC_PREFIX)


class DatabaseStartupError(RuntimeError):
    """Base error for Postgres stack startup failures (clear, actionable)."""


class DatabaseUnavailableError(DatabaseStartupError):
    """Raised when PostgreSQL cannot be reached at startup."""


class DatabaseNotMigratedError(DatabaseStartupError):
    """Raised when the database schema is missing or not at Alembic head."""


def normalize_database_url(raw: str) -> str:
    """Return a SQLAlchemy asyncpg URL from a plain ``DATABASE_URL``.

    Accepts ``postgresql://``, ``postgres://`` and ``postgresql+asyncpg://``.
    The error message never includes the input value (it may contain a
    password).
    """
    url = raw.strip()
    if not url:
        raise ValueError("DATABASE_URL is empty")
    if url.startswith(_ASYNC_PREFIX):
        return url
    if url.startswith("postgresql://"):
        return _ASYNC_PREFIX + url[len("postgresql://") :]
    if url.startswith("postgres://"):
        return _ASYNC_PREFIX + url[len("postgres://") :]
    raise ValueError(
        "Unsupported DATABASE_URL scheme: expected postgresql://, postgres:// "
        "or postgresql+asyncpg://."
    )


_DEFAULT_POOL_SIZE = 10
_DEFAULT_MAX_OVERFLOW = 20
_DEFAULT_POOL_TIMEOUT = 30.0
_DEFAULT_POOL_RECYCLE = 1800


def create_postgres_engine(
    database_url: str,
    *,
    echo: bool = False,
    pool_size: int = _DEFAULT_POOL_SIZE,
    max_overflow: int = _DEFAULT_MAX_OVERFLOW,
    pool_timeout: float = _DEFAULT_POOL_TIMEOUT,
    pool_recycle: int = _DEFAULT_POOL_RECYCLE,
) -> AsyncEngine:
    """Create the async engine without opening any connection.

    ``pool_pre_ping`` detects stale connections after a database restart. The
    pool defaults keep enough headroom for concurrent async sessions instead
    of SQLAlchemy's small 5+10 default; operators can tune them via Settings.
    """
    return create_async_engine(
        normalize_database_url(database_url),
        echo=echo,
        pool_pre_ping=True,
        pool_size=pool_size,
        max_overflow=max_overflow,
        pool_timeout=pool_timeout,
        pool_recycle=pool_recycle,
    )


def backend_root() -> Path:
    """Return the ``backend/`` directory (contains ``alembic.ini``)."""
    return Path(__file__).resolve().parents[3]


def expected_schema_heads() -> Set[str]:
    """Return the Alembic head revision(s) from ``backend/migrations``.

    Reads only the migration scripts on disk; never connects to the database.
    """
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    alembic_ini = backend_root() / "alembic.ini"
    if not alembic_ini.is_file():
        raise DatabaseStartupError(
            f"Alembic configuration not found at {alembic_ini}. "
            "The Postgres repository backend needs backend/alembic.ini and backend/migrations."
        )
    script = ScriptDirectory.from_config(Config(str(alembic_ini)))
    return set(script.get_heads())


async def _read_schema_heads(connection: AsyncConnection) -> Optional[Set[str]]:
    """Return the revisions recorded in ``alembic_version`` (None if absent)."""
    exists = await connection.scalar(text("SELECT to_regclass('alembic_version')"))
    if exists is None:
        return None
    rows = await connection.execute(text("SELECT version_num FROM alembic_version"))
    return {str(row[0]) for row in rows}


class PostgresDatabase:
    """Initialized Postgres engine + async session factory."""

    def __init__(self, engine: AsyncEngine) -> None:
        self.engine = engine
        self.session_factory: async_sessionmaker[AsyncSession] = async_sessionmaker(
            engine,
            class_=AsyncSession,
            expire_on_commit=False,
        )

    async def healthcheck(self) -> bool:
        """Run ``SELECT 1`` on a fresh connection; raises on failure."""
        async with self.engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
        return True

    async def dispose(self) -> None:
        """Close pooled connections."""
        await self.engine.dispose()


_database: Optional[PostgresDatabase] = None


def is_initialized() -> bool:
    """True when :func:`init_database` has completed in this process."""
    return _database is not None


def get_database() -> PostgresDatabase:
    """Return the initialized database handle (fail-fast if not initialized)."""
    if _database is None:
        raise RuntimeError(
            "Postgres database is not initialized. "
            "Call init_database() from the application lifespan before using "
            "the postgres repository backend."
        )
    return _database


def get_engine() -> AsyncEngine:
    """Return the active async engine."""
    return get_database().engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    """Return the active async session factory."""
    return get_database().session_factory


async def init_database(
    database_url: str,
    *,
    expected_heads: Optional[Set[str]] = None,
    pool_size: int = _DEFAULT_POOL_SIZE,
    max_overflow: int = _DEFAULT_MAX_OVERFLOW,
    pool_timeout: float = _DEFAULT_POOL_TIMEOUT,
    pool_recycle: int = _DEFAULT_POOL_RECYCLE,
) -> PostgresDatabase:
    """Create the engine, verify connectivity and schema head, store handle.

    Raises :class:`DatabaseUnavailableError` when the server cannot be reached
    and :class:`DatabaseNotMigratedError` when ``alembic_version`` is missing
    or does not match the migrations on disk (run ``alembic upgrade head``).
    The engine is disposed on any failure.
    """
    engine = create_postgres_engine(
        database_url,
        pool_size=pool_size,
        max_overflow=max_overflow,
        pool_timeout=pool_timeout,
        pool_recycle=pool_recycle,
    )
    try:
        try:
            async with engine.connect() as connection:
                try:
                    current = await _read_schema_heads(connection)
                except Exception as exc:
                    raise DatabaseStartupError(
                        "Failed to inspect the PostgreSQL schema version "
                        "(alembic_version). Check the database user's permissions."
                    ) from exc
        except DatabaseStartupError:
            raise
        except Exception as exc:
            raise DatabaseUnavailableError(
                "Cannot connect to PostgreSQL for REPOSITORY_BACKEND='postgres'. "
                "Check DATABASE_URL, that the server is reachable, and that the "
                "credentials are valid."
            ) from exc

        heads = expected_heads if expected_heads is not None else expected_schema_heads()
        if not heads:
            raise DatabaseStartupError(
                "No Alembic migration revisions found under backend/migrations."
            )
        if current is None:
            raise DatabaseNotMigratedError(
                "PostgreSQL schema is not initialized (missing alembic_version table). "
                "Run 'alembic upgrade head' from the backend/ directory with DATABASE_URL "
                "set before starting AuthGlow with REPOSITORY_BACKEND=postgres."
            )
        if current != heads:
            raise DatabaseNotMigratedError(
                "PostgreSQL schema is not at head: database is at "
                f"{sorted(current)}, expected {sorted(heads)}. "
                "Run 'alembic upgrade head' from the backend/ directory with DATABASE_URL "
                "set before starting AuthGlow with REPOSITORY_BACKEND=postgres."
            )
    except Exception:
        await engine.dispose()
        raise

    database = PostgresDatabase(engine)
    global _database
    _database = database
    logger.info("postgres_database_initialized", schema_heads=sorted(heads))
    return database


async def shutdown_database() -> None:
    """Dispose the active engine and clear the process handle (idempotent)."""
    global _database
    database = _database
    _database = None
    if database is not None:
        await database.dispose()
        logger.info("postgres_database_disposed")
