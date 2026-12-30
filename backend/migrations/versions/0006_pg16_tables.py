"""OAuth2 clients, consents, device authorizations and PAR (PG-16)

Revision ID: 0006_pg16_tables
Revises: 0005_pg15_tables
Create Date: 2026-12-30
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006_pg16_tables"
down_revision: str | Sequence[str] | None = "0005_pg15_tables"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _ts(name: str, nullable: bool = False, default_now: bool = False) -> sa.Column:
    return sa.Column(
        name,
        sa.TIMESTAMP(timezone=True),
        server_default=sa.text("now()") if default_now else None,
        nullable=nullable,
    )


def upgrade() -> None:
    op.create_table(
        "oauth2_clients",
        sa.Column("client_id", sa.String(length=128), nullable=False),
        sa.Column("client_secret", sa.Text(), nullable=False),
        sa.Column("client_name", sa.Text(), nullable=False),
        sa.Column(
            "redirect_uris",
            postgresql.JSONB(),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "allowed_post_logout_redirect_uris",
            postgresql.JSONB(),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "allowed_scopes",
            postgresql.JSONB(),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "grant_types",
            postgresql.JSONB(),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("is_confidential", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("logo_uri", sa.Text(), nullable=True),
        sa.Column("homepage_uri", sa.Text(), nullable=True),
        sa.Column("terms_uri", sa.Text(), nullable=True),
        sa.Column("privacy_uri", sa.Text(), nullable=True),
        sa.Column("branding", postgresql.JSONB(), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
        _ts("created_at", default_now=True),
        sa.Column("created_by", sa.Text(), nullable=True),
        sa.Column("require_pkce", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("require_consent", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("backchannel_logout_uri", sa.Text(), nullable=True),
        sa.Column("frontchannel_logout_uri", sa.Text(), nullable=True),
        _ts("last_used_at", nullable=True),
        sa.Column("access_token_lifetime", sa.Integer(), server_default=sa.text("3600"), nullable=False),
        sa.Column(
            "refresh_token_lifetime", sa.Integer(), server_default=sa.text("2592000"), nullable=False
        ),
        sa.Column(
            "token_endpoint_auth_method",
            sa.String(length=64),
            server_default=sa.text("'client_secret_basic'"),
            nullable=False,
        ),
        sa.Column("client_secret_jwt_key", sa.Text(), nullable=True),
        sa.Column("public_jwk", postgresql.JSONB(), nullable=True),
        sa.Column("dpop_bound", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("require_par", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("version", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.PrimaryKeyConstraint("client_id", name="pk_oauth2_clients"),
    )
    op.create_index("ix_oauth2_clients_is_active", "oauth2_clients", ["is_active"])
    op.create_index("ix_oauth2_clients_created_at", "oauth2_clients", ["created_at"])

    op.create_table(
        "oauth2_consents",
        sa.Column("consent_id", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.String(length=64), nullable=False),
        sa.Column("client_id", sa.String(length=128), nullable=False),
        sa.Column(
            "scopes",
            postgresql.JSONB(),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        _ts("granted_at", default_now=True),
        _ts("expires_at", nullable=True),
        sa.Column("revoked", sa.Boolean(), server_default=sa.false(), nullable=False),
        _ts("revoked_at", nullable=True),
        sa.UniqueConstraint("user_id", "client_id", name="uq_oauth2_consents_user_client"),
    )
    op.create_index(
        "ix_oauth2_consents_user_id_granted_at",
        "oauth2_consents",
        ["user_id", "granted_at"],
    )
    op.create_index("ix_oauth2_consents_granted_at", "oauth2_consents", ["granted_at"])

    op.create_table(
        "device_authorizations",
        sa.Column("device_code", sa.String(length=255), nullable=False),
        sa.Column("user_code", sa.String(length=64), nullable=False),
        sa.Column("client_id", sa.String(length=128), nullable=False),
        sa.Column("scope", sa.Text(), nullable=False),
        sa.Column("verification_uri", sa.Text(), nullable=False),
        sa.Column("expires_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("interval", sa.Integer(), server_default=sa.text("5"), nullable=False),
        sa.Column("status", sa.String(length=32), server_default=sa.text("'pending'"), nullable=False),
        sa.Column("user_id", sa.String(length=64), nullable=True),
        sa.Column("authorized_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("last_poll_at", sa.TIMESTAMP(timezone=True), nullable=True),
        _ts("created_at", default_now=True),
        sa.PrimaryKeyConstraint("device_code", name="pk_device_authorizations"),
        sa.UniqueConstraint("user_code", name="uq_device_authorizations_user_code"),
    )
    op.create_index(
        "ix_device_authorizations_expires_at", "device_authorizations", ["expires_at"]
    )
    op.create_index("ix_device_authorizations_status", "device_authorizations", ["status"])

    op.create_table(
        "pushed_authorization_requests",
        sa.Column("request_id", sa.String(length=255), nullable=False),
        sa.Column("client_id", sa.String(length=128), nullable=False),
        sa.Column("redirect_uri", sa.Text(), nullable=False),
        sa.Column("scope", sa.Text(), server_default=sa.text("'read'"), nullable=False),
        sa.Column("response_type", sa.String(length=64), server_default=sa.text("'code'"), nullable=False),
        sa.Column("state", sa.Text(), nullable=True),
        sa.Column("code_challenge", sa.Text(), nullable=True),
        sa.Column("code_challenge_method", sa.String(length=32), nullable=True),
        sa.Column("nonce", sa.Text(), nullable=True),
        sa.Column("prompt", sa.Text(), nullable=True),
        sa.Column("max_age", sa.Integer(), nullable=True),
        sa.Column("claims", sa.Text(), nullable=True),
        _ts("created_at", default_now=True),
        sa.Column("expires_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("used", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.PrimaryKeyConstraint("request_id", name="pk_pushed_authorization_requests"),
    )
    op.create_index(
        "ix_pushed_authorization_requests_expires_at",
        "pushed_authorization_requests",
        ["expires_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_pushed_authorization_requests_expires_at",
        table_name="pushed_authorization_requests",
    )
    op.drop_table("pushed_authorization_requests")
    op.drop_index("ix_device_authorizations_status", table_name="device_authorizations")
    op.drop_index("ix_device_authorizations_expires_at", table_name="device_authorizations")
    op.drop_table("device_authorizations")
    op.drop_index("ix_oauth2_consents_granted_at", table_name="oauth2_consents")
    op.drop_index("ix_oauth2_consents_user_id_granted_at", table_name="oauth2_consents")
    op.drop_table("oauth2_consents")
    op.drop_index("ix_oauth2_clients_created_at", table_name="oauth2_clients")
    op.drop_index("ix_oauth2_clients_is_active", table_name="oauth2_clients")
    op.drop_table("oauth2_clients")
