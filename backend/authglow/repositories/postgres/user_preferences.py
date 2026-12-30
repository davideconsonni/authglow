"""PostgreSQL repository for per-user UI / notification preferences (PG-14)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Dict, Optional

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from authglow.models.user_profile import UserPreferences
from authglow.repositories.postgres.base import PostgresRepository, session_scope
from authglow.repositories.postgres.models import user_preferences_table
from authglow.repositories.protocols import UserPreferencesRepository

if TYPE_CHECKING:
    from authglow.core.config import Settings


def _preferences_from_row(row: Any) -> UserPreferences:
    return UserPreferences(
        preferences_id=row["preferences_id"],
        user_id=row["user_id"],
        email_notifications=row["email_notifications"],
        security_alerts=row["security_alerts"],
        marketing_emails=row["marketing_emails"],
        theme=row["theme"],
        language=row["language"],
        timezone=row["timezone"],
        profile_visibility=row["profile_visibility"],
        show_email=row["show_email"],
        session_timeout=row["session_timeout"],
        require_mfa_always=row["require_mfa_always"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


class PostgresUserPreferencesRepository(PostgresRepository, UserPreferencesRepository):
    """SQL implementation of :class:`UserPreferencesRepository` (PK user_id)."""

    def __init__(self, settings: Optional["Settings"] = None) -> None:
        super().__init__(settings=settings)

    @staticmethod
    def _values(preferences: UserPreferences) -> Dict[str, Any]:
        return preferences.model_dump()

    async def get(self, user_id: str) -> Optional[UserPreferences]:
        async with session_scope() as session:
            row = (
                (
                    await session.execute(
                        select(user_preferences_table).where(
                            user_preferences_table.c.user_id == user_id
                        )
                    )
                )
                .mappings()
                .first()
            )
        return _preferences_from_row(row) if row is not None else None

    async def save(self, preferences: UserPreferences) -> None:
        values = self._values(preferences)
        stmt = pg_insert(user_preferences_table).values(**values)
        update_cols = {col: stmt.excluded[col] for col in values if col != "user_id"}
        stmt = stmt.on_conflict_do_update(
            index_elements=[user_preferences_table.c.user_id],
            set_=update_cols,
        )
        async with session_scope() as session:
            await session.execute(stmt)

    async def delete(self, user_id: str) -> None:
        async with session_scope() as session:
            await session.execute(
                delete(user_preferences_table).where(user_preferences_table.c.user_id == user_id)
            )
