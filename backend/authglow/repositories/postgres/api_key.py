"""PostgreSQL repository for API keys (PG-19).

Native `key_prefix` index replaces the File prefix-index file; rotation simply
updates the prefix column in place, and `cleanup_expired` removes expired AND
inactive keys as required by the protocol/service.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, List, Optional

from sqlalchemy import and_, delete, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from authglow.core.datetime import utcnow
from authglow.models.api_key import APIKey
from authglow.repositories.postgres.base import PostgresRepository, session_scope
from authglow.repositories.postgres.models import api_keys_table
from authglow.repositories.protocols import APIKeyRepository

if TYPE_CHECKING:
    from authglow.core.config import Settings


class PostgresAPIKeyRepository(PostgresRepository, APIKeyRepository):
    """SQL implementation of :class:`APIKeyRepository`."""

    def __init__(self, settings: Optional["Settings"] = None) -> None:
        super().__init__(settings=settings)

    @staticmethod
    def _from_row(row: Any) -> APIKey:
        return APIKey(**dict(row))

    async def create(self, key: APIKey) -> None:
        values = key.model_dump(mode="python")
        async with session_scope() as session:
            await session.execute(pg_insert(api_keys_table).values(**values))

    async def get_by_id(self, key_id: str) -> Optional[APIKey]:
        async with session_scope() as session:
            row = (
                (
                    await session.execute(
                        select(api_keys_table).where(api_keys_table.c.key_id == key_id)
                    )
                )
                .mappings()
                .first()
            )
        return self._from_row(row) if row is not None else None

    async def get_by_prefix(self, prefix: str) -> List[APIKey]:
        async with session_scope() as session:
            rows = (
                (
                    await session.execute(
                        select(api_keys_table).where(api_keys_table.c.key_prefix == prefix)
                    )
                )
                .mappings()
                .all()
            )
        return [self._from_row(row) for row in rows]

    async def update(self, key: APIKey) -> None:
        values = key.model_dump(mode="python")
        values.pop("key_id", None)
        async with session_scope() as session:
            await session.execute(
                update(api_keys_table).where(api_keys_table.c.key_id == key.key_id).values(**values)
            )

    async def delete(self, key_id: str) -> bool:
        async with session_scope() as session:
            result = await session.execute(
                delete(api_keys_table).where(api_keys_table.c.key_id == key_id)
            )
            return int(getattr(result, "rowcount", 0) or 0) > 0

    async def list_for_user(self, user_id: str) -> List[APIKey]:
        async with session_scope() as session:
            rows = (
                (
                    await session.execute(
                        select(api_keys_table)
                        .where(api_keys_table.c.user_id == user_id)
                        .order_by(api_keys_table.c.created_at.desc())
                    )
                )
                .mappings()
                .all()
            )
        return [self._from_row(row) for row in rows]

    async def list_all(
        self, *, limit: int = 100, offset: int = 0, active_only: bool = False
    ) -> List[APIKey]:
        stmt = select(api_keys_table)
        if active_only:
            stmt = stmt.where(api_keys_table.c.is_active.is_(True))
        stmt = stmt.order_by(api_keys_table.c.created_at.desc()).limit(limit).offset(offset)
        async with session_scope() as session:
            rows = (await session.execute(stmt)).mappings().all()
        return [self._from_row(row) for row in rows]

    async def cleanup_expired(self) -> int:
        now = utcnow()
        async with session_scope() as session:
            result = await session.execute(
                delete(api_keys_table).where(
                    and_(
                        api_keys_table.c.expires_at.is_not(None),
                        api_keys_table.c.expires_at < now,
                        api_keys_table.c.is_active.is_(False),
                    )
                )
            )
            return int(getattr(result, "rowcount", 0) or 0)
