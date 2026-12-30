"""Shared base helpers for Postgres repositories (PG-12).

Every repository operation runs through :func:`session_scope`:

* if a :class:`PostgresUnitOfWork` is active in the current context (a service
  flow wrapped by ``@transactional``), the repository uses its shared
  ``AsyncSession`` and flushes — the outermost unit of work commits/rolls back;
* otherwise a short-lived session is opened from the process session factory
  and committed on success / rolled back on error.

The process engine/session factory is initialized once by
:func:`authglow.repositories.postgres.db.init_database` in the lifespan (or by
test fixtures) — repositories never create connections at import time.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import TYPE_CHECKING, Any, AsyncIterator, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from authglow.repositories.postgres import db
from authglow.repositories.uow import current_unit_of_work

if TYPE_CHECKING:
    from authglow.core.config import Settings


def active_session() -> Optional[AsyncSession]:
    """Return the session of the active Postgres unit of work, if any."""
    unit = current_unit_of_work()
    if unit is None:
        return None
    getter = getattr(unit, "active_session", None)
    if not callable(getter):
        return None
    session = getter()
    return session if isinstance(session, AsyncSession) else None


@asynccontextmanager
async def session_scope() -> AsyncIterator[AsyncSession]:
    """Yield the active shared session or a fresh transactional one."""
    shared = active_session()
    if shared is not None:
        yield shared
        await shared.flush()
        return

    factory = db.get_session_factory()
    session = factory()
    try:
        yield session
        await session.commit()
    except Exception:
        await session.rollback()
        raise
    finally:
        await session.close()


class PostgresRepository:
    """Base for Postgres repository implementations."""

    def __init__(self, settings: Optional["Settings"] = None) -> None:
        if settings is None:
            from authglow.core.config import get_settings

            settings = get_settings()
        self._settings = settings

    @property
    def settings(self) -> "Settings":
        return self._settings

    @property
    def secret_key(self) -> str:
        """Secret key used for HMAC lookup keys and PII encryption."""
        secret: Any = getattr(self._settings, "secret_key", "")
        return secret if isinstance(secret, str) else str(secret)
