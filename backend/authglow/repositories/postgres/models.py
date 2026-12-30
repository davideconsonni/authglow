"""SQLAlchemy declarative base for the Postgres repository backend.

PG-09 ships the empty base so Alembic can target a stable metadata object.
PG-10 adds the schema conventions and the first tables; every entity task
(PG-12…PG-23) adds its own tables in a dedicated Alembic revision.
"""

from __future__ import annotations

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Declarative base shared by every Postgres ORM model."""
