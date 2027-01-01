"""Resource Servers catalog, permanent resource URI registry and grants (0014).

Revision ID: 0014_resource_servers
Revises: 0013_pg23_tables
Create Date: 2027-01-01
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0014_resource_servers"
down_revision: str | Sequence[str] | None = "0013_pg23_tables"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # --- Widen client_id columns for CIMD URL client identifiers ---
    for table in (
        "oauth2_clients",
        "oauth2_consents",
        "device_authorizations",
        "pushed_authorization_requests",
        "authorization_codes",
        "refresh_tokens",
        "mfa_sessions",
    ):
        op.alter_column(
            table,
            "client_id",
            existing_type=sa.String(length=128),
            type_=sa.String(length=2048),
            existing_nullable=False,
        )

    # --- Resource Servers, scopes, client grants, permanent URI registry ---
    op.create_table(
        "resource_servers",
        sa.Column("resource_server_id", sa.String(length=64), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("resource_uri", sa.String(length=2048), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False, server_default=sa.text("'api'")),
        sa.Column(
            "client_access_policy",
            sa.String(length=32),
            nullable=False,
            server_default=sa.text("'restricted'"),
        ),
        sa.Column("introspection_client_id", sa.String(length=2048), nullable=True),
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
        sa.Column("created_by", sa.Text(), nullable=True),
        sa.Column("updated_by", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("resource_server_id", name="pk_resource_servers"),
        sa.UniqueConstraint("resource_uri", name="uq_resource_servers_resource_uri"),
        sa.ForeignKeyConstraint(
            ["introspection_client_id"],
            ["oauth2_clients.client_id"],
            name="fk_resource_servers_introspection_client",
            ondelete="SET NULL",
        ),
    )
    op.create_index("ix_resource_servers_is_active", "resource_servers", ["is_active"])
    op.create_index("ix_resource_servers_kind", "resource_servers", ["kind"])

    op.create_table(
        "resource_server_scopes",
        sa.Column("resource_server_id", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("display_name", sa.Text(), nullable=True),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.PrimaryKeyConstraint(
            "resource_server_id", "name", name="pk_resource_server_scopes"
        ),
        sa.ForeignKeyConstraint(
            ["resource_server_id"],
            ["resource_servers.resource_server_id"],
            name="fk_resource_server_scopes_resource_server",
            ondelete="CASCADE",
        ),
    )

    op.create_table(
        "resource_server_client_grants",
        sa.Column("grant_id", sa.String(length=64), nullable=False),
        sa.Column("resource_server_id", sa.String(length=64), nullable=False),
        sa.Column("client_id", sa.String(length=2048), nullable=False),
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
        sa.Column(
            "status", sa.String(length=16), nullable=False, server_default=sa.text("'active'")
        ),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_by", sa.Text(), nullable=True),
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
        sa.Column("created_by", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("grant_id", name="pk_resource_server_client_grants"),
        sa.UniqueConstraint(
            "resource_server_id",
            "client_id",
            name="uq_resource_server_client_grants_resource_server_id_client_id",
        ),
        sa.ForeignKeyConstraint(
            ["resource_server_id"],
            ["resource_servers.resource_server_id"],
            name="fk_resource_server_client_grants_resource_server",
            ondelete="CASCADE",
        ),
    )
    op.create_index(
        "ix_resource_server_client_grants_resource_server_id",
        "resource_server_client_grants",
        ["resource_server_id"],
    )
    op.create_index(
        "ix_resource_server_client_grants_client_id",
        "resource_server_client_grants",
        ["client_id"],
    )
    op.create_index(
        "ix_resource_server_client_grants_status",
        "resource_server_client_grants",
        ["status"],
    )

    # Permanent URI registry/tombstones. ``resource_server_id`` is a
    # historical reference with NO foreign key so tombstones survive
    # deletion; rows are never deleted.
    op.create_table(
        "resource_uris",
        sa.Column("canonical_uri", sa.String(length=2048), nullable=False),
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
        sa.Column("tombstoned_by", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("canonical_uri", name="pk_resource_uris"),
    )
    op.create_index("ix_resource_uris_state", "resource_uris", ["state"])
    op.create_index("ix_resource_uris_resource_server_id", "resource_uris", ["resource_server_id"])

    # --- Nullable resource binding on persisted OAuth flows / consents ---
    for table in (
        "oauth2_consents",
        "authorization_codes",
        "pushed_authorization_requests",
        "device_authorizations",
        "refresh_tokens",
        "mfa_sessions",
    ):
        op.add_column(table, sa.Column("resource_server_id", sa.String(length=64), nullable=True))
        op.add_column(table, sa.Column("resource_uri", sa.Text(), nullable=True))

    # Per-(user, client, resource) consent uniqueness (legacy NULL key
    # treated as a single value via NULLS NOT DISTINCT).
    op.drop_constraint("uq_oauth2_consents_user_client", "oauth2_consents", type_="unique")
    op.execute(
        "ALTER TABLE oauth2_consents ADD CONSTRAINT "
        "uq_oauth2_consents_user_client_resource UNIQUE NULLS NOT DISTINCT "
        "(user_id, client_id, resource_server_id)"
    )
    op.create_index(
        "ix_oauth2_consents_resource_server_id", "oauth2_consents", ["resource_server_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_oauth2_consents_resource_server_id", table_name="oauth2_consents")
    op.drop_constraint(
        "uq_oauth2_consents_user_client_resource", "oauth2_consents", type_="unique"
    )
    op.create_unique_constraint(
        "uq_oauth2_consents_user_client", "oauth2_consents", ["user_id", "client_id"]
    )
    for table in (
        "mfa_sessions",
        "refresh_tokens",
        "device_authorizations",
        "pushed_authorization_requests",
        "authorization_codes",
        "oauth2_consents",
    ):
        op.drop_column(table, "resource_uri")
        op.drop_column(table, "resource_server_id")

    op.drop_index("ix_resource_uris_resource_server_id", table_name="resource_uris")
    op.drop_index("ix_resource_uris_state", table_name="resource_uris")
    op.drop_table("resource_uris")

    op.drop_index(
        "ix_resource_server_client_grants_status", table_name="resource_server_client_grants"
    )
    op.drop_index(
        "ix_resource_server_client_grants_client_id", table_name="resource_server_client_grants"
    )
    op.drop_index(
        "ix_resource_server_client_grants_resource_server_id",
        table_name="resource_server_client_grants",
    )
    op.drop_table("resource_server_client_grants")

    op.drop_table("resource_server_scopes")

    op.drop_index("ix_resource_servers_kind", table_name="resource_servers")
    op.drop_index("ix_resource_servers_is_active", table_name="resource_servers")
    op.drop_table("resource_servers")

    for table in (
        "oauth2_clients",
        "oauth2_consents",
        "device_authorizations",
        "pushed_authorization_requests",
        "authorization_codes",
        "refresh_tokens",
        "mfa_sessions",
    ):
        op.alter_column(
            table,
            "client_id",
            existing_type=sa.String(length=2048),
            type_=sa.String(length=128),
            existing_nullable=False,
        )
