"""preferences, federation providers and claim policies (PG-14)

Revision ID: 0004_pg14_tables
Revises: 0003_rbac_tables
Create Date: 2026-12-30

Revision id kept <= 32 chars (alembic_version.version_num is VARCHAR(32)).
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004_pg14_tables"
down_revision: str | Sequence[str] | None = "0003_rbac_tables"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "user_preferences",
        sa.Column("user_id", sa.String(length=64), nullable=False),
        sa.Column("preferences_id", sa.String(length=64), nullable=False),
        sa.Column("email_notifications", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("security_alerts", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("marketing_emails", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("theme", sa.String(length=64), server_default=sa.text("'professional'"), nullable=False),
        sa.Column("language", sa.String(length=32), server_default=sa.text("'en'"), nullable=False),
        sa.Column("timezone", sa.String(length=64), server_default=sa.text("'UTC'"), nullable=False),
        sa.Column(
            "profile_visibility",
            sa.String(length=32),
            server_default=sa.text("'private'"),
            nullable=False,
        ),
        sa.Column("show_email", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("session_timeout", sa.Integer(), server_default=sa.text("3600"), nullable=False),
        sa.Column("require_mfa_always", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column(
            "created_at",
            sa.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("user_id", name="pk_user_preferences"),
    )

    op.create_table(
        "federation_providers",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("label", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("issuer", sa.Text(), nullable=False),
        sa.Column("client_id", sa.Text(), nullable=False),
        sa.Column("client_secret", sa.Text(), nullable=False),
        sa.Column(
            "scopes",
            postgresql.JSONB(),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("icon_uri", sa.Text(), nullable=True),
        sa.Column("logo_uri", sa.Text(), nullable=True),
        sa.Column("enabled", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("auth_levels", postgresql.JSONB(), nullable=True),
        sa.Column(
            "visible_contexts",
            postgresql.JSONB(),
            server_default=sa.text("'[\"dashboard\", \"oauth2\"]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "claims_mapping",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("rate_limit_per_minute", sa.Integer(), nullable=True),
        sa.Column(
            "created_at",
            sa.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("created_by", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_federation_providers"),
    )
    op.create_index("ix_federation_providers_enabled", "federation_providers", ["enabled"])

    for table_name in ("client_claim_policies", "api_key_claim_policies"):
        owner_col = "client_id" if table_name == "client_claim_policies" else "api_key_id"
        op.create_table(
            table_name,
            sa.Column(owner_col, sa.String(length=255), nullable=False),
            sa.Column("policy_id", sa.String(length=64), nullable=False),
            sa.Column(
                "rules",
                postgresql.JSONB(),
                server_default=sa.text("'[]'::jsonb"),
                nullable=False,
            ),
            sa.Column("schema_version", sa.Integer(), server_default=sa.text("1"), nullable=False),
            sa.Column(
                "created_at",
                sa.TIMESTAMP(timezone=True),
                server_default=sa.text("now()"),
                nullable=False,
            ),
            sa.Column(
                "updated_at",
                sa.TIMESTAMP(timezone=True),
                server_default=sa.text("now()"),
                nullable=False,
            ),
            sa.PrimaryKeyConstraint(owner_col, name=f"pk_{table_name}"),
        )


def downgrade() -> None:
    op.drop_table("api_key_claim_policies")
    op.drop_table("client_claim_policies")
    op.drop_index("ix_federation_providers_enabled", table_name="federation_providers")
    op.drop_table("federation_providers")
    op.drop_table("user_preferences")
