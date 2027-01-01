"""Resource Servers, URI registry and client grants (MCP authorization)

Revision ID: 0014_mcp_resource_servers
Revises: 0013_pg23_tables
Create Date: 2027-01-01
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0014_mcp_resource_servers"
down_revision: str | Sequence[str] | None = "0013_pg23_tables"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Widen OAuth client_id columns so URL-shaped CIMD client IDs fit.
    op.alter_column(
        "oauth2_clients",
        "client_id",
        existing_type=sa.String(length=128),
        type_=sa.Text(),
        existing_nullable=False,
    )
    op.alter_column(
        "oauth2_consents",
        "client_id",
        existing_type=sa.String(length=128),
        type_=sa.Text(),
        existing_nullable=False,
    )
    op.alter_column(
        "device_authorizations",
        "client_id",
        existing_type=sa.String(length=128),
        type_=sa.Text(),
        existing_nullable=False,
    )
    op.alter_column(
        "pushed_authorization_requests",
        "client_id",
        existing_type=sa.String(length=128),
        type_=sa.Text(),
        existing_nullable=False,
    )
    op.alter_column(
        "authorization_codes",
        "client_id",
        existing_type=sa.String(length=128),
        type_=sa.Text(),
        existing_nullable=False,
    )
    op.alter_column(
        "refresh_tokens",
        "client_id",
        existing_type=sa.String(length=128),
        type_=sa.Text(),
        existing_nullable=False,
    )
    op.alter_column(
        "mfa_sessions",
        "client_id",
        existing_type=sa.String(length=128),
        type_=sa.Text(),
        existing_nullable=False,
    )

    # Nullable resource binding on consents (legacy rows stay NULL).
    op.add_column(
        "oauth2_consents",
        sa.Column("resource_server_id", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "oauth2_consents",
        sa.Column("resource_uri", sa.Text(), nullable=True),
    )
    op.create_index(
        "ix_oauth2_consents_resource_server_id",
        "oauth2_consents",
        ["resource_server_id"],
    )

    # Nullable resource binding on persisted flow entities (legacy rows NULL).
    for table_name in (
        "authorization_codes",
        "pushed_authorization_requests",
        "device_authorizations",
        "refresh_tokens",
        "mfa_sessions",
    ):
        op.add_column(
            table_name,
            sa.Column("resource_server_id", sa.String(length=64), nullable=True),
        )
        op.add_column(
            table_name,
            sa.Column("resource_uri", sa.Text(), nullable=True),
        )

    op.create_table(
        "resource_servers",
        sa.Column("resource_server_id", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("resource_uri", sa.Text(), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False, server_default=sa.text("'api'")),
        sa.Column(
            "client_access_policy",
            sa.String(length=32),
            nullable=False,
            server_default=sa.text("'restricted'"),
        ),
        sa.Column("introspection_client_id", sa.Text(), nullable=True),
        sa.Column("logo_uri", sa.Text(), nullable=True),
        sa.Column("documentation_uri", sa.Text(), nullable=True),
        sa.Column("policy_uri", sa.Text(), nullable=True),
        sa.Column("tos_uri", sa.Text(), nullable=True),
        sa.Column("access_token_lifetime", sa.Integer(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("created_by", sa.String(length=64), nullable=True),
        sa.Column("updated_by", sa.String(length=64), nullable=True),
        sa.PrimaryKeyConstraint("resource_server_id", name="pk_resource_servers"),
        sa.UniqueConstraint("resource_uri", name="uq_resource_servers_resource_uri"),
        sa.CheckConstraint(
            "kind IN ('mcp_server', 'api')",
            name="ck_resource_servers_kind",
        ),
        sa.CheckConstraint(
            "client_access_policy IN ('restricted', 'any_client', 'disabled')",
            name="ck_resource_servers_client_access_policy",
        ),
        sa.CheckConstraint(
            "access_token_lifetime IS NULL OR "
            "(access_token_lifetime >= 300 AND access_token_lifetime <= 86400)",
            name="ck_resource_servers_access_token_lifetime",
        ),
        sa.ForeignKeyConstraint(
            ["introspection_client_id"],
            ["oauth2_clients.client_id"],
            name="fk_resource_servers_introspection_client_id_oauth2_clients",
            ondelete="SET NULL",
        ),
    )
    op.create_index("ix_resource_servers_is_active", "resource_servers", ["is_active"])
    op.create_index("ix_resource_servers_kind", "resource_servers", ["kind"])
    op.create_index("ix_resource_servers_resource_uri", "resource_servers", ["resource_uri"])
    op.create_index(
        "ix_resource_servers_introspection_client_id",
        "resource_servers",
        ["introspection_client_id"],
    )

    op.create_table(
        "resource_server_scopes",
        sa.Column("resource_server_id", sa.String(length=64), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("display_name", sa.String(length=100), nullable=True),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.PrimaryKeyConstraint(
            "resource_server_id",
            "name",
            name="pk_resource_server_scopes",
        ),
        sa.ForeignKeyConstraint(
            ["resource_server_id"],
            ["resource_servers.resource_server_id"],
            name="fk_resource_server_scopes_resource_server_id_resource_servers",
            ondelete="CASCADE",
        ),
    )

    # Permanent registry / tombstones. resource_server_id is historical only:
    # deliberately NO restrictive FK so the tombstone survives deletion.
    op.create_table(
        "resource_uris",
        sa.Column("canonical_uri", sa.Text(), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False, server_default=sa.text("'active'")),
        sa.Column("resource_server_id", sa.String(length=64), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("tombstoned_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("tombstoned_by", sa.String(length=64), nullable=True),
        sa.PrimaryKeyConstraint("canonical_uri", name="pk_resource_uris"),
        sa.CheckConstraint(
            "state IN ('active', 'tombstoned')",
            name="ck_resource_uris_state",
        ),
    )
    op.create_index("ix_resource_uris_resource_server_id", "resource_uris", ["resource_server_id"])
    op.create_index("ix_resource_uris_state", "resource_uris", ["state"])

    op.create_table(
        "resource_server_client_grants",
        sa.Column("grant_id", sa.String(length=64), nullable=False),
        sa.Column("resource_server_id", sa.String(length=64), nullable=False),
        sa.Column("client_id", sa.Text(), nullable=False),
        sa.Column(
            "scopes",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "allow_user_delegation",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
        sa.Column(
            "allow_client_credentials",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("status", sa.String(length=16), nullable=False, server_default=sa.text("'active'")),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_by", sa.String(length=64), nullable=True),
        sa.Column("revoked_reason", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("created_by", sa.String(length=64), nullable=True),
        sa.PrimaryKeyConstraint("grant_id", name="pk_resource_server_client_grants"),
        sa.UniqueConstraint(
            "resource_server_id",
            "client_id",
            name="uq_resource_server_client_grants_resource_server_client",
        ),
        sa.CheckConstraint(
            "status IN ('active', 'revoked')",
            name="ck_resource_server_client_grants_status",
        ),
        sa.ForeignKeyConstraint(
            ["resource_server_id"],
            ["resource_servers.resource_server_id"],
            name="fk_resource_server_client_grants_resource_server_id",
            ondelete="CASCADE",
        ),
    )
    op.create_index(
        "ix_resource_server_client_grants_resource_server_id",
        "resource_server_client_grants",
        ["resource_server_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_resource_server_client_grants_resource_server_id",
        table_name="resource_server_client_grants",
    )
    op.drop_table("resource_server_client_grants")

    op.drop_index("ix_resource_uris_state", table_name="resource_uris")
    op.drop_index("ix_resource_uris_resource_server_id", table_name="resource_uris")
    op.drop_table("resource_uris")

    op.drop_table("resource_server_scopes")
    op.drop_index("ix_resource_servers_introspection_client_id", table_name="resource_servers")
    op.drop_index("ix_resource_servers_resource_uri", table_name="resource_servers")
    op.drop_index("ix_resource_servers_kind", table_name="resource_servers")
    op.drop_index("ix_resource_servers_is_active", table_name="resource_servers")
    op.drop_table("resource_servers")

    for table_name in (
        "mfa_sessions",
        "refresh_tokens",
        "device_authorizations",
        "pushed_authorization_requests",
        "authorization_codes",
    ):
        op.drop_column(table_name, "resource_uri")
        op.drop_column(table_name, "resource_server_id")

    op.drop_index("ix_oauth2_consents_resource_server_id", table_name="oauth2_consents")
    op.drop_column("oauth2_consents", "resource_uri")
    op.drop_column("oauth2_consents", "resource_server_id")

    for table_name in (
        "mfa_sessions",
        "refresh_tokens",
        "authorization_codes",
        "pushed_authorization_requests",
        "device_authorizations",
        "oauth2_consents",
        "oauth2_clients",
    ):
        op.alter_column(
            table_name,
            "client_id",
            existing_type=sa.Text(),
            type_=sa.String(length=128),
            existing_nullable=False,
        )
