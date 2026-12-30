"""SQLAlchemy base and shared schema conventions for the Postgres backend.

PG-09 ships the empty declarative base so Alembic can target a stable metadata
object. PG-10 adds the shared conventions every entity model/migration uses:

* explicit constraint/index naming via :data:`NAMING_CONVENTION`;
* :data:`UtcDateTime` — ``TIMESTAMP WITH TIME ZONE`` for every timestamp
  (stored in UTC, never naive);
* :data:`JsonDocument` — ``JSONB`` for structured / free-form JSON fields;
* :class:`TimestampMixin` — ``created_at`` / ``updated_at`` with DB defaults.

Entity tables and revisions arrive with PG-12…PG-23 (one dedicated Alembic
revision per task); the full conventions are documented in
``docs/internals/architecture/postgres-schema.md``.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, MetaData, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# Deterministic constraint/index names so migrations are reproducible and
# downgrade/upgrade paths stay predictable.
NAMING_CONVENTION: dict[str, str] = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_N_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

# Shared column type instances. Reusable across models and migrations.
UtcDateTime = DateTime(timezone=True)
JsonDocument = JSONB()


class Base(DeclarativeBase):
    """Declarative base shared by every Postgres ORM model."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class TimestampMixin:
    """Standard ``created_at`` / ``updated_at`` columns (UTC-aware).

    Both default to the database clock (``now()``) as a fallback; application
    code normally writes explicit ``utcnow()`` values from the Pydantic model.
    ``updated_at`` is also refreshed on ORM updates via ``onupdate=func.now()``.
    """

    created_at: Mapped[datetime] = mapped_column(
        UtcDateTime,
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        UtcDateTime,
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
