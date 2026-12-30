"""baseline schema

Revision ID: 0001_baseline
Revises:
Create Date: 2026-12-30

Empty baseline: PG-09 wires Alembic and the schema-head check; PG-10 adds the
schema conventions and each entity task (PG-12…PG-23) adds its own tables in
a dedicated revision.
"""

from __future__ import annotations

from collections.abc import Sequence

revision: str = "0001_baseline"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Baseline revision: no tables yet (PG-10+)."""


def downgrade() -> None:
    """Nothing to downgrade."""
