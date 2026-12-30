"""Postgres Unit of Work: one shared ``AsyncSession`` per ``@transactional`` flow.

Registered as the ``postgres`` UoW builder in
:mod:`authglow.repositories.dependencies`. Services stay unchanged: the
outermost ``@transactional`` method opens the session, repositories resolve it
through :func:`authglow.repositories.postgres.base.active_session`, and the
boundary commits on success or rolls back on error, then closes the session.
"""

from __future__ import annotations

from typing import Any, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from authglow.repositories.postgres import db
from authglow.repositories.uow import UnitOfWork


class PostgresUnitOfWork(UnitOfWork):
    """Transaction boundary backed by a single SQLAlchemy ``AsyncSession``."""

    def __init__(self, settings: Any = None) -> None:
        self.settings = settings
        self._session: Optional[AsyncSession] = None

    def active_session(self) -> Optional[AsyncSession]:
        """Return the current session (None before begin / after close)."""
        return self._session

    @property
    def session(self) -> AsyncSession:
        if self._session is None:
            raise RuntimeError("PostgresUnitOfWork has no active session")
        return self._session

    async def begin(self) -> None:
        factory = db.get_session_factory()
        self._session = factory()

    async def commit(self) -> None:
        if self._session is not None:
            await self._session.commit()

    async def rollback(self) -> None:
        if self._session is not None:
            await self._session.rollback()

    async def __aenter__(self) -> "PostgresUnitOfWork":
        await self.begin()
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        session = self._session
        self._session = None
        if session is None:
            return
        try:
            if exc_type is None:
                await session.commit()
            else:
                await session.rollback()
        finally:
            await session.close()
