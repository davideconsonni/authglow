"""PostgreSQL repository for admin ``Settings`` overrides (PG-15)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Dict, Optional

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from authglow.core.datetime import utcnow
from authglow.core.json_types import JsonDict
from authglow.repositories.postgres.base import PostgresRepository, session_scope
from authglow.repositories.postgres.models import settings_overrides_table
from authglow.repositories.protocols import SettingsOverrideRepository

if TYPE_CHECKING:
    from authglow.core.config import Settings

_SINGLETON_ID = 1


class PostgresSettingsOverrideRepository(PostgresRepository, SettingsOverrideRepository):
    """SQL implementation of :class:`SettingsOverrideRepository` (one JSONB row)."""

    def __init__(self, settings: Optional["Settings"] = None) -> None:
        super().__init__(settings=settings)

    async def load(self) -> Optional[JsonDict]:
        async with session_scope() as session:
            row = (
                (
                    await session.execute(
                        select(settings_overrides_table).where(
                            settings_overrides_table.c.id == _SINGLETON_ID
                        )
                    )
                )
                .mappings()
                .first()
            )
        if row is None:
            return None
        return dict(row["overrides"] or {})

    async def save(self, overrides: JsonDict) -> None:
        values: Dict[str, object] = {
            "id": _SINGLETON_ID,
            "overrides": dict(overrides),
            "updated_at": utcnow(),
        }
        stmt = pg_insert(settings_overrides_table).values(**values)
        stmt = stmt.on_conflict_do_update(
            index_elements=[settings_overrides_table.c.id],
            set_={
                "overrides": stmt.excluded.overrides,
                "updated_at": stmt.excluded.updated_at,
            },
        )
        async with session_scope() as session:
            await session.execute(stmt)
