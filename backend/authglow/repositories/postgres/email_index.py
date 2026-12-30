"""PostgreSQL repository for the email -> user_id index (PG-12).

Backed by the ``email_index`` table keyed by the HMAC-SHA256
``email_lookup_key(secret_key, email.lower())`` digest. The canonical user
unicity/lookup remains ``users.email_lookup`` (D3); ``PostgresUserRepository``
keeps this table in sync on create/update/delete as well, so direct
``EmailIndexRepository`` callers and the service-level flows stay consistent.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Dict, Optional

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from authglow.core.crypto import email_lookup_key
from authglow.repositories.postgres.base import PostgresRepository, session_scope
from authglow.repositories.postgres.models import email_index_table
from authglow.repositories.protocols import EmailIndexRepository

if TYPE_CHECKING:
    from authglow.core.config import Settings


class PostgresEmailIndexRepository(PostgresRepository, EmailIndexRepository):
    """SQL implementation of :class:`EmailIndexRepository`."""

    def __init__(self, settings: Optional["Settings"] = None) -> None:
        super().__init__(settings=settings)
        self._secret_key = self.secret_key

    def _key(self, email: str) -> str:
        return email_lookup_key(self._secret_key, email)

    async def lookup(self, email: str) -> Optional[str]:
        key = self._key(email)
        async with session_scope() as session:
            value = await session.scalar(
                select(email_index_table.c.user_id).where(email_index_table.c.email_lookup == key)
            )
        return str(value) if value is not None else None

    async def insert(self, email: str, user_id: str) -> None:
        key = self._key(email)
        async with session_scope() as session:
            stmt = pg_insert(email_index_table).values(email_lookup=key, user_id=user_id)
            stmt = stmt.on_conflict_do_update(
                index_elements=[email_index_table.c.email_lookup],
                set_={"user_id": stmt.excluded.user_id},
            )
            await session.execute(stmt)

    async def remove(self, email: str) -> None:
        key = self._key(email)
        async with session_scope() as session:
            await session.execute(
                delete(email_index_table).where(email_index_table.c.email_lookup == key)
            )

    async def all(self) -> Dict[str, str]:
        async with session_scope() as session:
            rows = (
                await session.execute(
                    select(email_index_table.c.email_lookup, email_index_table.c.user_id)
                )
            ).all()
        return {str(key): str(user_id) for key, user_id in rows}
