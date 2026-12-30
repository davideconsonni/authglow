"""PostgreSQL repository for the admin rate-limit configuration singleton (PG-15)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Dict, Optional

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from authglow.core.datetime import utcnow
from authglow.models.rate_limit_config import RateLimitConfig
from authglow.repositories.postgres.base import PostgresRepository, session_scope
from authglow.repositories.postgres.models import rate_limit_config_table
from authglow.repositories.protocols import RateLimitConfigRepository

if TYPE_CHECKING:
    from authglow.core.config import Settings

_SINGLETON_ID = 1


class PostgresRateLimitConfigRepository(PostgresRepository, RateLimitConfigRepository):
    """SQL implementation of :class:`RateLimitConfigRepository` (one row, id=1)."""

    def __init__(self, settings: Optional["Settings"] = None) -> None:
        super().__init__(settings=settings)

    async def load(self) -> Optional[RateLimitConfig]:
        async with session_scope() as session:
            row = (
                (
                    await session.execute(
                        select(rate_limit_config_table).where(
                            rate_limit_config_table.c.id == _SINGLETON_ID
                        )
                    )
                )
                .mappings()
                .first()
            )
        if row is None:
            return None
        return RateLimitConfig(
            enabled=bool(row["enabled"]),
            overrides=dict(row["overrides"] or {}),
            updated_at=row["updated_at"],
        )

    async def save(self, config: RateLimitConfig) -> None:
        values: Dict[str, Any] = {
            "id": _SINGLETON_ID,
            "enabled": config.enabled,
            "overrides": dict(config.overrides),
            "updated_at": utcnow(),
        }
        stmt = pg_insert(rate_limit_config_table).values(**values)
        stmt = stmt.on_conflict_do_update(
            index_elements=[rate_limit_config_table.c.id],
            set_={
                "enabled": stmt.excluded.enabled,
                "overrides": stmt.excluded.overrides,
                "updated_at": stmt.excluded.updated_at,
            },
        )
        async with session_scope() as session:
            await session.execute(stmt)
