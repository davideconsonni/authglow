"""Audit trail tables (PG-22)

Revision ID: 0012_pg22_tables
Revises: 0011_pg21_tables
Create Date: 2026-12-30
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0012_pg22_tables"
down_revision: str | Sequence[str] | None = "0011_pg21_tables"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "login_history",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.String(length=64), nullable=False),
        sa.Column("email", sa.Text(), nullable=False),
        sa.Column("success", sa.Boolean(), nullable=False),
        sa.Column("ip_address", sa.Text(), nullable=True),
        sa.Column("user_agent", sa.Text(), nullable=True),
        sa.Column("failure_reason", sa.Text(), nullable=True),
        sa.Column(
            "timestamp",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.PrimaryKeyConstraint("id", name="pk_login_history"),
    )
    op.create_index(
        "ix_login_history_user_id_timestamp",
        "login_history",
        ["user_id", "timestamp"],
    )
    op.create_index("ix_login_history_timestamp", "login_history", ["timestamp"])

    op.create_table(
        "admin_actions",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("admin_user_id", sa.String(length=64), nullable=False),
        sa.Column("admin_email", sa.Text(), nullable=False),
        sa.Column("action_type", sa.Text(), nullable=False),
        sa.Column("target_user_id", sa.String(length=64), nullable=False),
        sa.Column("target_user_email", sa.Text(), nullable=True),
        sa.Column(
            "details",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("ip_address", sa.Text(), nullable=True),
        sa.Column(
            "timestamp",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.PrimaryKeyConstraint("id", name="pk_admin_actions"),
    )
    op.create_index(
        "ix_admin_actions_target_user_id_timestamp",
        "admin_actions",
        ["target_user_id", "timestamp"],
    )
    op.create_index("ix_admin_actions_timestamp", "admin_actions", ["timestamp"])

    op.create_table(
        "security_events",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.String(length=64), nullable=False),
        sa.Column("event_type", sa.Text(), nullable=False),
        sa.Column("email", sa.Text(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("ip_address", sa.Text(), nullable=True),
        sa.Column(
            "metadata",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "timestamp",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.PrimaryKeyConstraint("id", name="pk_security_events"),
    )
    op.create_index(
        "ix_security_events_user_id_timestamp",
        "security_events",
        ["user_id", "timestamp"],
    )
    op.create_index("ix_security_events_timestamp", "security_events", ["timestamp"])


def downgrade() -> None:
    op.drop_index("ix_security_events_timestamp", table_name="security_events")
    op.drop_index("ix_security_events_user_id_timestamp", table_name="security_events")
    op.drop_table("security_events")

    op.drop_index("ix_admin_actions_timestamp", table_name="admin_actions")
    op.drop_index("ix_admin_actions_target_user_id_timestamp", table_name="admin_actions")
    op.drop_table("admin_actions")

    op.drop_index("ix_login_history_timestamp", table_name="login_history")
    op.drop_index("ix_login_history_user_id_timestamp", table_name="login_history")
    op.drop_table("login_history")
