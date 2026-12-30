"""Unit tests for the Postgres schema conventions (PG-10)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, ForeignKeyConstraint, MetaData, String
from sqlalchemy.dialects import postgresql
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.schema import CreateTable

from authglow.repositories.postgres import models

NAMING_KEYS = {"ix", "uq", "ck", "fk", "pk"}


class _ProbeBase(DeclarativeBase):
    metadata = MetaData(naming_convention=models.NAMING_CONVENTION)


class _ProbeParent(_ProbeBase):
    __tablename__ = "probe_parents"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    email_lookup: Mapped[str] = mapped_column(String(64), unique=True)
    slug: Mapped[str] = mapped_column(String(64), index=True)


class _ProbeChild(models.TimestampMixin, _ProbeBase):
    __tablename__ = "probe_children"
    __table_args__ = (CheckConstraint("length(id) > 0", name="id_not_empty"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    parent_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("probe_parents.id", ondelete="CASCADE")
    )
    payload: Mapped[dict] = mapped_column(models.JsonDocument)
    scheduled_at: Mapped[datetime] = mapped_column(models.UtcDateTime, nullable=True)


class TestNamingConvention:
    def test_base_metadata_uses_naming_convention(self) -> None:
        assert models.Base.metadata.naming_convention == models.NAMING_CONVENTION
        assert set(models.NAMING_CONVENTION) == NAMING_KEYS

    def test_constraints_get_deterministic_names(self) -> None:
        assert _ProbeParent.__table__.primary_key.name == "pk_probe_parents"
        assert _ProbeChild.__table__.primary_key.name == "pk_probe_children"

        unique_names = {
            c.name for c in _ProbeParent.__table__.constraints if c.__class__.__name__ == "UniqueConstraint"
        }
        assert unique_names == {"uq_probe_parents_email_lookup"}

        index_names = {i.name for i in _ProbeParent.__table__.indexes}
        assert index_names == {"ix_probe_parents_slug"}

        fk = next(
            c for c in _ProbeChild.__table__.constraints if isinstance(c, ForeignKeyConstraint)
        )
        assert fk.name == "fk_probe_children_parent_id_probe_parents"
        assert fk.ondelete == "CASCADE"

        check_names = {
            c.name for c in _ProbeChild.__table__.constraints if c.__class__.__name__ == "CheckConstraint"
        }
        assert check_names == {"ck_probe_children_id_not_empty"}


class TestSharedTypesAndMixin:
    def test_utc_datetime_is_timestamptz(self) -> None:
        assert models.UtcDateTime.timezone is True

    def test_json_document_is_jsonb(self) -> None:
        assert isinstance(models.JsonDocument, JSONB)

    def test_timestamp_mixin_columns_are_utc_aware_with_server_defaults(self) -> None:
        table = _ProbeChild.__table__
        assert "created_at" in table.columns
        assert "updated_at" in table.columns
        for name in ("created_at", "updated_at"):
            col = table.columns[name]
            assert col.nullable is False
            assert col.type.timezone is True
            assert col.server_default is not None
        assert table.columns["updated_at"].onupdate is not None

    def test_compiled_ddl_uses_postgres_types(self) -> None:
        ddl = str(CreateTable(_ProbeChild.__table__).compile(dialect=postgresql.dialect()))
        assert "TIMESTAMP WITH TIME ZONE" in ddl
        assert "JSONB" in ddl
        assert "ON DELETE CASCADE" in ddl
        assert "CONSTRAINT ck_probe_children_id_not_empty" in ddl
        assert "DEFAULT now()" in ddl
