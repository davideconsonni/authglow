"""PostgreSQL repository for the JWT revocation blacklist (PG-21).

Stores only the HMAC-SHA256 pseudonym of the JTI (never the plaintext JTI),
keyed by `hmac_index_filename(jti, secret_key)`, with the epoch expiry and an
index on `expires_at` for the periodic cleanup.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Dict, Optional

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from authglow.core.crypto import hmac_index_filename
from authglow.repositories.postgres.base import PostgresRepository, session_scope
from authglow.repositories.postgres.models import token_blacklist_table
from authglow.repositories.protocols import TokenBlacklistRepository

if TYPE_CHECKING:
    from authglow.core.config import Settings


class PostgresTokenBlacklistRepository(PostgresRepository, TokenBlacklistRepository):
    """SQL implementation of :class:`TokenBlacklistRepository`."""

    def __init__(self, settings: Optional["Settings"] = None) -> None:
        super().__init__(settings=settings)

    def _key(self, jti: str) -> str:
        return hmac_index_filename(jti, self.settings.secret_key)

    async def save(self, jti: str, expires_at: float) -> None:
        key = self._key(jti)
        stmt = pg_insert(token_blacklist_table).values(jti_hash=key, expires_at=expires_at)
        stmt = stmt.on_conflict_do_update(
            index_elements=[token_blacklist_table.c.jti_hash],
            set_={"expires_at": stmt.excluded.expires_at},
        )
        async with session_scope() as session:
            await session.execute(stmt)

    async def load_all(self) -> Dict[str, float]:
        async with session_scope() as session:
            rows = (
                await session.execute(
                    select(
                        token_blacklist_table.c.jti_hash,
                        token_blacklist_table.c.expires_at,
                    )
                )
            ).all()
        return {str(key): float(expires_at) for key, expires_at in rows}

    async def exists(self, jti: str) -> bool:
        key = self._key(jti)
        async with session_scope() as session:
            found = (
                await session.execute(
                    select(token_blacklist_table.c.jti_hash)
                    .where(token_blacklist_table.c.jti_hash == key)
                    .limit(1)
                )
            ).first()
        return found is not None

    async def delete(self, jti: str) -> bool:
        key = self._key(jti)
        async with session_scope() as session:
            result = await session.execute(
                delete(token_blacklist_table).where(token_blacklist_table.c.jti_hash == key)
            )
            return int(getattr(result, "rowcount", 0) or 0) > 0

    async def cleanup_expired(self) -> int:
        now = time.time()
        async with session_scope() as session:
            result = await session.execute(
                delete(token_blacklist_table).where(token_blacklist_table.c.expires_at <= now)
            )
            return int(getattr(result, "rowcount", 0) or 0)
