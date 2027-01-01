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

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    PrimaryKeyConstraint,
    String,
    Table,
    Text,
    UniqueConstraint,
    false,
    func,
    text,
    true,
)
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


# ---------------------------------------------------------------------------
# Identity tables (PG-12): users, email_index, federated_identities
# ---------------------------------------------------------------------------

users = Table(
    "users",
    Base.metadata,
    Column("id", String(64), primary_key=True),
    # PII columns (email, first_name, last_name, phone, avatar_url) hold
    # AES-GCM ciphertext; email_lookup is the HMAC-SHA256 unique lookup key.
    Column("email", Text, nullable=False),
    Column("email_lookup", String(64), nullable=False),
    Column("hashed_password", Text, nullable=False),
    Column("is_active", Boolean, nullable=False, server_default=true()),
    Column("is_invited", Boolean, nullable=False, server_default=true()),
    Column("created_at", UtcDateTime, nullable=False, server_default=func.now()),
    Column("updated_at", UtcDateTime, nullable=False, server_default=func.now()),
    Column("last_login", UtcDateTime, nullable=True),
    Column("login_count", Integer, nullable=False, server_default=text("0")),
    Column("failed_login_count", Integer, nullable=False, server_default=text("0")),
    Column("first_name", Text, nullable=True),
    Column("last_name", Text, nullable=True),
    Column("middle_name", Text, nullable=True),
    Column("nickname", Text, nullable=True),
    Column("profile_url", Text, nullable=True),
    Column("website", Text, nullable=True),
    Column("gender", Text, nullable=True),
    Column("birthdate", String(32), nullable=True),
    Column("zoneinfo", Text, nullable=True),
    Column("locale", String(32), nullable=True),
    Column("phone", Text, nullable=True),
    Column("avatar_url", Text, nullable=True),
    Column("address", JsonDocument, nullable=True),
    Column("scopes", JsonDocument, nullable=False, server_default=text("'[]'::jsonb")),
    Column("api_key_scopes", JsonDocument, nullable=True),
    Column("is_federated", Boolean, nullable=False, server_default=false()),
    Column("mfa_enabled", Boolean, nullable=False, server_default=false()),
    Column("mfa_secret", Text, nullable=True),
    Column("mfa_verified", Boolean, nullable=False, server_default=false()),
    Column("failed_login_attempts", Integer, nullable=False, server_default=text("0")),
    Column("locked_until", UtcDateTime, nullable=True),
    Column("password_expired", Boolean, nullable=False, server_default=false()),
    Column("password_changed_at", UtcDateTime, nullable=True),
    Column("email_verified", Boolean, nullable=False, server_default=false()),
    Column("email_verified_at", UtcDateTime, nullable=True),
    Column("phone_verified", Boolean, nullable=False, server_default=false()),
    Column("phone_verified_at", UtcDateTime, nullable=True),
    Column("suspended_until", UtcDateTime, nullable=True),
    Column("is_bootstrap", Boolean, nullable=False, server_default=false()),
    UniqueConstraint("email_lookup", name="uq_users_email_lookup"),
    Index("ix_users_created_at", "created_at"),
    Index("ix_users_last_login", "last_login"),
    Index("ix_users_scopes", "scopes", postgresql_using="gin"),
)

email_index_table = Table(
    "email_index",
    Base.metadata,
    Column("email_lookup", String(64), primary_key=True),
    Column("user_id", String(64), nullable=False),
    Index("ix_email_index_user_id", "user_id"),
)

federated_identities_table = Table(
    "federated_identities",
    Base.metadata,
    Column("provider_id", String(255), nullable=False),
    Column("external_id", String(255), nullable=False),
    Column("user_id", String(64), nullable=False),
    PrimaryKeyConstraint("provider_id", "external_id", name="pk_federated_identities"),
    Index("ix_federated_identities_user_id", "user_id"),
)


# ---------------------------------------------------------------------------
# RBAC tables (PG-13): permissions, roles, user_roles
# ---------------------------------------------------------------------------

permissions_table = Table(
    "permissions",
    Base.metadata,
    Column("permission_id", String(64), primary_key=True),
    Column("name", Text, nullable=False),
    Column("description", Text, nullable=True),
    Column("resource", Text, nullable=False),
    Column("action", Text, nullable=False),
    Column("created_at", UtcDateTime, nullable=False, server_default=func.now()),
    UniqueConstraint("name", name="uq_permissions_name"),
)

roles_table = Table(
    "roles",
    Base.metadata,
    Column("role_id", String(64), primary_key=True),
    Column("name", Text, nullable=False),
    Column("description", Text, nullable=True),
    Column("permissions", JsonDocument, nullable=False, server_default=text("'[]'::jsonb")),
    Column("is_system", Boolean, nullable=False, server_default=false()),
    Column("created_at", UtcDateTime, nullable=False, server_default=func.now()),
    Column("updated_at", UtcDateTime, nullable=False, server_default=func.now()),
    UniqueConstraint("name", name="uq_roles_name"),
)

user_roles_table = Table(
    "user_roles",
    Base.metadata,
    Column("assignment_id", String(64), primary_key=True),
    Column("user_id", String(64), nullable=False),
    Column("role_id", String(64), nullable=False),
    Column("assigned_by", String(64), nullable=False),
    Column("assigned_at", UtcDateTime, nullable=False, server_default=func.now()),
    Column("expires_at", UtcDateTime, nullable=True),
    UniqueConstraint("user_id", "role_id", name="uq_user_roles_user_id_role_id"),
    Index("ix_user_roles_user_id", "user_id"),
    Index("ix_user_roles_role_id", "role_id"),
    Index("ix_user_roles_expires_at", "expires_at"),
)


# ---------------------------------------------------------------------------
# Preferences, federation providers and claim policies (PG-14)
# ---------------------------------------------------------------------------

user_preferences_table = Table(
    "user_preferences",
    Base.metadata,
    Column("user_id", String(64), primary_key=True),
    Column("preferences_id", String(64), nullable=False),
    Column("email_notifications", Boolean, nullable=False, server_default=true()),
    Column("security_alerts", Boolean, nullable=False, server_default=true()),
    Column("marketing_emails", Boolean, nullable=False, server_default=false()),
    Column("theme", String(64), nullable=False, server_default=text("'professional'")),
    Column("language", String(32), nullable=False, server_default=text("'en'")),
    Column("timezone", String(64), nullable=False, server_default=text("'UTC'")),
    Column("profile_visibility", String(32), nullable=False, server_default=text("'private'")),
    Column("show_email", Boolean, nullable=False, server_default=false()),
    Column("session_timeout", Integer, nullable=False, server_default=text("3600")),
    Column("require_mfa_always", Boolean, nullable=False, server_default=false()),
    Column("created_at", UtcDateTime, nullable=False, server_default=func.now()),
    Column("updated_at", UtcDateTime, nullable=False, server_default=func.now()),
)

federation_providers_table = Table(
    "federation_providers",
    Base.metadata,
    Column("id", String(64), primary_key=True),
    Column("label", Text, nullable=False),
    Column("description", Text, nullable=True),
    Column("issuer", Text, nullable=False),
    Column("client_id", Text, nullable=False),
    Column("client_secret", Text, nullable=False),
    Column("scopes", JsonDocument, nullable=False, server_default=text("'[]'::jsonb")),
    Column("icon_uri", Text, nullable=True),
    Column("logo_uri", Text, nullable=True),
    Column("enabled", Boolean, nullable=False, server_default=true()),
    Column("auth_levels", JsonDocument, nullable=True),
    Column(
        "visible_contexts",
        JsonDocument,
        nullable=False,
        server_default=text('\'["dashboard", "oauth2"]\'::jsonb'),
    ),
    Column("claims_mapping", JsonDocument, nullable=False, server_default=text("'{}'::jsonb")),
    Column("rate_limit_per_minute", Integer, nullable=True),
    Column("created_at", UtcDateTime, nullable=False, server_default=func.now()),
    Column("updated_at", UtcDateTime, nullable=False, server_default=func.now()),
    Column("created_by", Text, nullable=True),
    Index("ix_federation_providers_enabled", "enabled"),
)

client_claim_policies_table = Table(
    "client_claim_policies",
    Base.metadata,
    Column("client_id", String(255), primary_key=True),
    Column("policy_id", String(64), nullable=False),
    Column("rules", JsonDocument, nullable=False, server_default=text("'[]'::jsonb")),
    Column("schema_version", Integer, nullable=False, server_default=text("1")),
    Column("created_at", UtcDateTime, nullable=False, server_default=func.now()),
    Column("updated_at", UtcDateTime, nullable=False, server_default=func.now()),
)

api_key_claim_policies_table = Table(
    "api_key_claim_policies",
    Base.metadata,
    Column("api_key_id", String(255), primary_key=True),
    Column("policy_id", String(64), nullable=False),
    Column("rules", JsonDocument, nullable=False, server_default=text("'[]'::jsonb")),
    Column("schema_version", Integer, nullable=False, server_default=text("1")),
    Column("created_at", UtcDateTime, nullable=False, server_default=func.now()),
    Column("updated_at", UtcDateTime, nullable=False, server_default=func.now()),
)


# ---------------------------------------------------------------------------
# Admin runtime config singletons (PG-15)
# ---------------------------------------------------------------------------

rate_limit_config_table = Table(
    "rate_limit_config",
    Base.metadata,
    Column("id", Integer, primary_key=True),
    Column("enabled", Boolean, nullable=False, server_default=text("true")),
    Column("overrides", JsonDocument, nullable=False, server_default=text("'{}'::jsonb")),
    Column("updated_at", UtcDateTime, nullable=False, server_default=func.now()),
)

settings_overrides_table = Table(
    "settings_overrides",
    Base.metadata,
    Column("id", Integer, primary_key=True),
    Column("overrides", JsonDocument, nullable=False, server_default=text("'{}'::jsonb")),
    Column("updated_at", UtcDateTime, nullable=False, server_default=func.now()),
)


# ---------------------------------------------------------------------------
# OAuth2 clients, consents, device authorizations, PAR (PG-16)
# ---------------------------------------------------------------------------

oauth2_clients_table = Table(
    "oauth2_clients",
    Base.metadata,
    Column("client_id", Text, primary_key=True),
    Column("client_secret", Text, nullable=False),
    Column("client_name", Text, nullable=False),
    Column("redirect_uris", JsonDocument, nullable=False, server_default=text("'[]'::jsonb")),
    Column(
        "allowed_post_logout_redirect_uris",
        JsonDocument,
        nullable=False,
        server_default=text("'[]'::jsonb"),
    ),
    Column("allowed_scopes", JsonDocument, nullable=False, server_default=text("'[]'::jsonb")),
    Column("grant_types", JsonDocument, nullable=False, server_default=text("'[]'::jsonb")),
    Column("is_confidential", Boolean, nullable=False, server_default=true()),
    Column("description", Text, nullable=True),
    Column("logo_uri", Text, nullable=True),
    Column("homepage_uri", Text, nullable=True),
    Column("terms_uri", Text, nullable=True),
    Column("privacy_uri", Text, nullable=True),
    Column("branding", JsonDocument, nullable=True),
    Column("is_active", Boolean, nullable=False, server_default=true()),
    Column("created_at", UtcDateTime, nullable=False, server_default=func.now()),
    Column("created_by", Text, nullable=True),
    Column("require_pkce", Boolean, nullable=False, server_default=true()),
    Column("require_consent", Boolean, nullable=False, server_default=true()),
    Column("backchannel_logout_uri", Text, nullable=True),
    Column("frontchannel_logout_uri", Text, nullable=True),
    Column("last_used_at", UtcDateTime, nullable=True),
    Column("access_token_lifetime", Integer, nullable=False, server_default=text("3600")),
    Column("refresh_token_lifetime", Integer, nullable=False, server_default=text("2592000")),
    Column(
        "token_endpoint_auth_method",
        String(64),
        nullable=False,
        server_default=text("'client_secret_basic'"),
    ),
    Column("client_secret_jwt_key", Text, nullable=True),
    Column("public_jwk", JsonDocument, nullable=True),
    Column("dpop_bound", Boolean, nullable=False, server_default=false()),
    Column("require_par", Boolean, nullable=False, server_default=false()),
    Column("version", Integer, nullable=False, server_default=text("0")),
    Index("ix_oauth2_clients_is_active", "is_active"),
    Index("ix_oauth2_clients_created_at", "created_at"),
)

oauth2_consents_table = Table(
    "oauth2_consents",
    Base.metadata,
    Column("consent_id", String(64), nullable=False),
    Column("user_id", String(64), nullable=False),
    Column("client_id", Text, nullable=False),
    Column("scopes", JsonDocument, nullable=False, server_default=text("'[]'::jsonb")),
    Column("resource_server_id", String(64), nullable=True),
    Column("resource_uri", Text, nullable=True),
    Column("granted_at", UtcDateTime, nullable=False, server_default=func.now()),
    Column("expires_at", UtcDateTime, nullable=True),
    Column("revoked", Boolean, nullable=False, server_default=false()),
    Column("revoked_at", UtcDateTime, nullable=True),
    UniqueConstraint("user_id", "client_id", name="uq_oauth2_consents_user_client"),
    Index("ix_oauth2_consents_user_id_granted_at", "user_id", "granted_at"),
    Index("ix_oauth2_consents_granted_at", "granted_at"),
    Index("ix_oauth2_consents_resource_server_id", "resource_server_id"),
)

device_authorizations_table = Table(
    "device_authorizations",
    Base.metadata,
    Column("device_code", String(255), primary_key=True),
    Column("user_code", String(64), nullable=False),
    Column("client_id", Text, nullable=False),
    Column("scope", Text, nullable=False),
    Column("verification_uri", Text, nullable=False),
    Column("expires_at", UtcDateTime, nullable=False),
    Column("interval", Integer, nullable=False, server_default=text("5")),
    Column("status", String(32), nullable=False, server_default=text("'pending'")),
    Column("user_id", String(64), nullable=True),
    Column("resource_server_id", String(64), nullable=True),
    Column("resource_uri", Text, nullable=True),
    Column("authorized_at", UtcDateTime, nullable=True),
    Column("last_poll_at", UtcDateTime, nullable=True),
    Column("created_at", UtcDateTime, nullable=False, server_default=func.now()),
    UniqueConstraint("user_code", name="uq_device_authorizations_user_code"),
    Index("ix_device_authorizations_expires_at", "expires_at"),
    Index("ix_device_authorizations_status", "status"),
)

pushed_authorization_requests_table = Table(
    "pushed_authorization_requests",
    Base.metadata,
    Column("request_id", String(255), primary_key=True),
    Column("client_id", Text, nullable=False),
    Column("redirect_uri", Text, nullable=False),
    Column("scope", Text, nullable=False, server_default=text("'read'")),
    Column("response_type", String(64), nullable=False, server_default=text("'code'")),
    Column("state", Text, nullable=True),
    Column("code_challenge", Text, nullable=True),
    Column("code_challenge_method", String(32), nullable=True),
    Column("nonce", Text, nullable=True),
    Column("prompt", Text, nullable=True),
    Column("max_age", Integer, nullable=True),
    Column("claims", Text, nullable=True),
    Column("resource_server_id", String(64), nullable=True),
    Column("resource_uri", Text, nullable=True),
    Column("created_at", UtcDateTime, nullable=False, server_default=func.now()),
    Column("expires_at", UtcDateTime, nullable=False),
    Column("used", Boolean, nullable=False, server_default=false()),
    Index("ix_pushed_authorization_requests_expires_at", "expires_at"),
)


# ---------------------------------------------------------------------------
# Authorization codes and refresh tokens (PG-17)
# ---------------------------------------------------------------------------

authorization_codes_table = Table(
    "authorization_codes",
    Base.metadata,
    Column("code", String(255), primary_key=True),
    Column("client_id", Text, nullable=False),
    Column("user_id", String(64), nullable=False),
    Column("redirect_uri", Text, nullable=False),
    Column("scope", Text, nullable=False),
    Column("created_at", UtcDateTime, nullable=False, server_default=func.now()),
    Column("expires_at", UtcDateTime, nullable=False),
    Column("used", Boolean, nullable=False, server_default=false()),
    Column("code_challenge", Text, nullable=True),
    Column("code_challenge_method", String(32), nullable=True),
    Column("nonce", Text, nullable=True),
    Column("state", Text, nullable=True),
    Column("acr", Text, nullable=True),
    Column("amr", JsonDocument, nullable=True),
    Column("requested_claims", JsonDocument, nullable=True),
    Column("issued_access_token_jti", Text, nullable=True),
    Column("resource_server_id", String(64), nullable=True),
    Column("resource_uri", Text, nullable=True),
    Index("ix_authorization_codes_expires_at", "expires_at"),
    Index("ix_authorization_codes_user_client", "user_id", "client_id"),
)

refresh_tokens_table = Table(
    "refresh_tokens",
    Base.metadata,
    Column("token_id", String(255), primary_key=True),
    Column("token_hash", Text, nullable=False),
    Column("token_lookup", String(255), nullable=False),
    Column("user_id", String(64), nullable=False),
    Column("client_id", Text, nullable=False),
    Column("scopes", JsonDocument, nullable=False, server_default=text("'[]'::jsonb")),
    Column("created_at", UtcDateTime, nullable=False, server_default=func.now()),
    Column("expires_at", UtcDateTime, nullable=False),
    Column("used", Boolean, nullable=False, server_default=false()),
    Column("used_at", UtcDateTime, nullable=True),
    Column("replaced_by", Text, nullable=True),
    Column("parent_token_id", Text, nullable=True),
    Column("revoked", Boolean, nullable=False, server_default=false()),
    Column("revoked_at", UtcDateTime, nullable=True),
    Column("revoked_reason", Text, nullable=True),
    Column("issued_ip", Text, nullable=True),
    Column("last_used_ip", Text, nullable=True),
    Column("resource_server_id", String(64), nullable=True),
    Column("resource_uri", Text, nullable=True),
    UniqueConstraint("token_lookup", name="uq_refresh_tokens_token_lookup"),
    Index("ix_refresh_tokens_user_id", "user_id"),
    Index("ix_refresh_tokens_client_id", "client_id"),
    Index("ix_refresh_tokens_expires_at", "expires_at"),
    Index("ix_refresh_tokens_active", "used", "revoked", "expires_at"),
)


# ---------------------------------------------------------------------------
# MFA sessions, backup codes, trusted devices, passkeys (PG-18)
# ---------------------------------------------------------------------------

mfa_sessions_table = Table(
    "mfa_sessions",
    Base.metadata,
    Column("token_lookup", String(255), primary_key=True),
    Column("user_id", String(64), nullable=False),
    Column("client_id", Text, nullable=False),
    Column("redirect_uri", Text, nullable=False),
    Column("scope", Text, nullable=False),
    Column("state", Text, nullable=True),
    Column("code_challenge", Text, nullable=True),
    Column("code_challenge_method", String(32), nullable=True),
    Column("nonce", Text, nullable=True),
    Column("resource_server_id", String(64), nullable=True),
    Column("resource_uri", Text, nullable=True),
    Column("created_at", UtcDateTime, nullable=False, server_default=func.now()),
    Column("expires_at", UtcDateTime, nullable=False),
    Index("ix_mfa_sessions_expires_at", "expires_at"),
    Index("ix_mfa_sessions_user_id", "user_id"),
)

consent_sessions_table = Table(
    "consent_sessions",
    Base.metadata,
    Column("token_lookup", String(255), primary_key=True),
    Column("data", JsonDocument, nullable=False),
)

backup_codes_table = Table(
    "backup_codes",
    Base.metadata,
    Column("user_id", String(64), primary_key=True),
    Column("codes", JsonDocument, nullable=False, server_default=text("'[]'::jsonb")),
    Column("created_at", UtcDateTime, nullable=False, server_default=func.now()),
    Column("used_count", Integer, nullable=False, server_default=text("0")),
)

backup_code_attempts_table = Table(
    "backup_code_attempts",
    Base.metadata,
    Column("user_id", String(64), primary_key=True),
    Column("failed_attempts", Integer, nullable=False, server_default=text("0")),
    Column("locked_until", UtcDateTime, nullable=True),
    Column("last_attempt_at", UtcDateTime, nullable=False, server_default=func.now()),
)

trusted_devices_table = Table(
    "trusted_devices",
    Base.metadata,
    Column("id", String(64), primary_key=True),
    Column("user_id", String(64), nullable=False),
    Column("device_fingerprint", Text, nullable=False),
    Column("name", Text, nullable=True),
    Column("created_at", UtcDateTime, nullable=False, server_default=func.now()),
    Column("expires_at", UtcDateTime, nullable=False),
    Column("last_used", UtcDateTime, nullable=False, server_default=func.now()),
    Index("ix_trusted_devices_user_id", "user_id"),
    Index("ix_trusted_devices_user_fingerprint", "user_id", "device_fingerprint"),
    Index("ix_trusted_devices_expires_at", "expires_at"),
)

passkeys_table = Table(
    "passkeys",
    Base.metadata,
    Column("user_id", String(64), nullable=False),
    Column("credential_id", Text, nullable=False),
    Column("public_key", Text, nullable=False),
    Column("sign_count", Integer, nullable=False, server_default=text("0")),
    Column("transports", JsonDocument, nullable=False, server_default=text("'[]'::jsonb")),
    Column("aaguid", Text, nullable=False),
    Column("name", Text, nullable=False, server_default=text("'My Passkey'")),
    Column("created_at", UtcDateTime, nullable=False, server_default=func.now()),
    Column("last_used_at", UtcDateTime, nullable=True),
    Column("device_type", Text, nullable=True),
    Column("backup_eligible", Boolean, nullable=False, server_default=false()),
    Column("backup_state", Boolean, nullable=False, server_default=false()),
    PrimaryKeyConstraint("user_id", "credential_id", name="pk_passkeys"),
    Index("ix_passkeys_user_id_created_at", "user_id", "created_at"),
)

webauthn_challenges_table = Table(
    "webauthn_challenges",
    Base.metadata,
    Column("challenge", String(255), primary_key=True),
    Column("user_id", String(64), nullable=False),
    Column("expires_at", UtcDateTime, nullable=False),
    Column("type", String(32), nullable=False),
    Index("ix_webauthn_challenges_expires_at", "expires_at"),
)


# ---------------------------------------------------------------------------
# API keys (PG-19)
# ---------------------------------------------------------------------------

api_keys_table = Table(
    "api_keys",
    Base.metadata,
    Column("key_id", String(64), primary_key=True),
    Column("user_id", String(64), nullable=False),
    Column("name", Text, nullable=False),
    Column("description", Text, nullable=True),
    Column("key_prefix", String(64), nullable=False),
    Column("key_hash", Text, nullable=False),
    Column("scopes", JsonDocument, nullable=False, server_default=text("'[]'::jsonb")),
    Column("is_active", Boolean, nullable=False, server_default=true()),
    Column("failed_validation_attempts", Integer, nullable=False, server_default=text("0")),
    Column("locked_until", UtcDateTime, nullable=True),
    Column("expires_at", UtcDateTime, nullable=True),
    Column("never_expires", Boolean, nullable=False, server_default=false()),
    Column("last_used_at", UtcDateTime, nullable=True),
    Column("total_requests", Integer, nullable=False, server_default=text("0")),
    Column("last_used_ip", Text, nullable=True),
    Column("last_used_ua", Text, nullable=True),
    Column("created_at", UtcDateTime, nullable=False, server_default=func.now()),
    Column("created_by", Text, nullable=False),
    Column("revoked_at", UtcDateTime, nullable=True),
    Column("revoked_by", Text, nullable=True),
    Column("allowed_ips", JsonDocument, nullable=False, server_default=text("'[]'::jsonb")),
    Column("tier", Text, nullable=True),
    Index("ix_api_keys_key_prefix", "key_prefix"),
    Index("ix_api_keys_user_id_created_at", "user_id", "created_at"),
    Index("ix_api_keys_expires_at", "expires_at"),
    Index("ix_api_keys_created_at", "created_at"),
)


# ---------------------------------------------------------------------------
# Verification / reset tokens and CSRF tokens (PG-20)
# ---------------------------------------------------------------------------

email_verifications_table = Table(
    "email_verifications",
    Base.metadata,
    Column("code_lookup", String(128), primary_key=True),
    Column("token_id", String(64), nullable=False),
    Column("verification_code", Text, nullable=False, server_default=text("''")),
    Column("user_id", String(64), nullable=False),
    Column("email", Text, nullable=False),
    Column("created_at", UtcDateTime, nullable=False, server_default=func.now()),
    Column("expires_at", UtcDateTime, nullable=False),
    Column("used", Boolean, nullable=False, server_default=false()),
    Column("used_at", UtcDateTime, nullable=True),
    Index("ix_email_verifications_expires_at", "expires_at"),
    Index("ix_email_verifications_user_id", "user_id"),
)

phone_verifications_table = Table(
    "phone_verifications",
    Base.metadata,
    Column("code_lookup", String(128), primary_key=True),
    Column("token_id", String(64), nullable=False),
    Column("code", Text, nullable=False, server_default=text("''")),
    Column("user_id", String(64), nullable=False),
    Column("phone", Text, nullable=False),
    Column("created_at", UtcDateTime, nullable=False, server_default=func.now()),
    Column("expires_at", UtcDateTime, nullable=False),
    Column("attempts", Integer, nullable=False, server_default=text("0")),
    Column("used", Boolean, nullable=False, server_default=false()),
    Column("used_at", UtcDateTime, nullable=True),
    Index("ix_phone_verifications_phone", "phone"),
    Index("ix_phone_verifications_expires_at", "expires_at"),
)

password_resets_table = Table(
    "password_resets",
    Base.metadata,
    Column("token_lookup", String(255), primary_key=True),
    Column("token_id", String(64), nullable=False),
    Column("user_id", String(64), nullable=False),
    Column("email", Text, nullable=False),
    Column("token_hash", Text, nullable=False),
    Column("reset_code", Text, nullable=False, server_default=text("''")),
    Column("code_lookup", String(128), nullable=True),
    Column("created_at", UtcDateTime, nullable=False, server_default=func.now()),
    Column("expires_at", UtcDateTime, nullable=False),
    Column("used_at", UtcDateTime, nullable=True),
    Column("is_used", Boolean, nullable=False, server_default=false()),
    Column("ip_address", Text, nullable=True),
    Column("user_agent", Text, nullable=True),
    UniqueConstraint("code_lookup", name="uq_password_resets_code_lookup"),
    Index("ix_password_resets_user_id", "user_id"),
    Index("ix_password_resets_expires_at", "expires_at"),
    Index("ix_password_resets_created_at", "created_at"),
)

csrf_tokens_table = Table(
    "csrf_tokens",
    Base.metadata,
    Column("session_lookup", String(128), primary_key=True),
    Column("token_hash", Text, nullable=False),
    Column("expires_at", Float, nullable=False),
    Column("created_at", Float, nullable=False),
    Index("ix_csrf_tokens_expires_at", "expires_at"),
)


# ---------------------------------------------------------------------------
# JWT revocation blacklist (PG-21)
# ---------------------------------------------------------------------------

token_blacklist_table = Table(
    "token_blacklist",
    Base.metadata,
    Column("jti_hash", String(64), primary_key=True),
    Column("expires_at", Float, nullable=False),
    Index("ix_token_blacklist_expires_at", "expires_at"),
)


# ---------------------------------------------------------------------------
# Audit trail: login history, admin actions, security events (PG-22)
# ---------------------------------------------------------------------------

login_history_table = Table(
    "login_history",
    Base.metadata,
    Column("id", String(64), primary_key=True),
    Column("user_id", String(64), nullable=False),
    Column("email", Text, nullable=False),
    Column("success", Boolean, nullable=False),
    Column("ip_address", Text, nullable=True),
    Column("user_agent", Text, nullable=True),
    Column("failure_reason", Text, nullable=True),
    Column("timestamp", UtcDateTime, nullable=False, server_default=func.now()),
    Index("ix_login_history_user_id_timestamp", "user_id", "timestamp"),
    Index("ix_login_history_timestamp", "timestamp"),
)

admin_actions_table = Table(
    "admin_actions",
    Base.metadata,
    Column("id", String(64), primary_key=True),
    Column("admin_user_id", String(64), nullable=False),
    Column("admin_email", Text, nullable=False),
    Column("action_type", Text, nullable=False),
    Column("target_user_id", String(64), nullable=False),
    Column("target_user_email", Text, nullable=True),
    Column("details", JsonDocument, nullable=False, server_default=text("'{}'::jsonb")),
    Column("ip_address", Text, nullable=True),
    Column("timestamp", UtcDateTime, nullable=False, server_default=func.now()),
    Index("ix_admin_actions_target_user_id_timestamp", "target_user_id", "timestamp"),
    Index("ix_admin_actions_timestamp", "timestamp"),
)

security_events_table = Table(
    "security_events",
    Base.metadata,
    Column("id", String(64), primary_key=True),
    Column("user_id", String(64), nullable=False),
    Column("event_type", Text, nullable=False),
    Column("email", Text, nullable=True),
    Column("description", Text, nullable=True),
    Column("ip_address", Text, nullable=True),
    Column("metadata", JsonDocument, nullable=False, server_default=text("'{}'::jsonb")),
    Column("timestamp", UtcDateTime, nullable=False, server_default=func.now()),
    Index("ix_security_events_user_id_timestamp", "user_id", "timestamp"),
    Index("ix_security_events_timestamp", "timestamp"),
)


# ---------------------------------------------------------------------------
# Webhooks and delivery attempts (PG-23)
# ---------------------------------------------------------------------------

webhooks_table = Table(
    "webhooks",
    Base.metadata,
    Column("id", String(64), primary_key=True),
    Column("url", Text, nullable=False),
    Column("events", JsonDocument, nullable=False, server_default=text("'[]'::jsonb")),
    # Signing Secret encrypted at rest with the same AES-GCM field envelope
    # used for User PII (plaintext stays in the domain model).
    Column("secret", Text, nullable=False),
    Column("active", Boolean, nullable=False, server_default=true()),
    Column("insecure", Boolean, nullable=False, server_default=false()),
    Column("created_at", UtcDateTime, nullable=False, server_default=func.now()),
    Column("updated_at", UtcDateTime, nullable=False, server_default=func.now()),
    Index("ix_webhooks_created_at", "created_at"),
)

webhook_deliveries_table = Table(
    "webhook_deliveries",
    Base.metadata,
    Column("seq", BigInteger, primary_key=True, autoincrement=True),
    Column("id", String(64), nullable=False),
    Column("webhook_id", String(64), nullable=False),
    Column("event_type", Text, nullable=False),
    Column("attempt", Integer, nullable=False),
    Column("ok", Boolean, nullable=False),
    Column("status_code", Integer, nullable=True),
    Column("error", Text, nullable=True),
    Column("duration_ms", Integer, nullable=False, server_default=text("0")),
    Column("delivered_at", UtcDateTime, nullable=False, server_default=func.now()),
    Index("ix_webhook_deliveries_webhook_id_seq", "webhook_id", "seq"),
)


# ---------------------------------------------------------------------------
# Resource Servers, URI registry and client grants (MCP authorization)
# ---------------------------------------------------------------------------

resource_servers_table = Table(
    "resource_servers",
    Base.metadata,
    Column("resource_server_id", String(64), primary_key=True),
    Column("name", String(200), nullable=False),
    Column("description", Text, nullable=True),
    Column("resource_uri", Text, nullable=False),
    Column("kind", String(32), nullable=False, server_default=text("'api'")),
    Column(
        "client_access_policy",
        String(32),
        nullable=False,
        server_default=text("'restricted'"),
    ),
    Column(
        "introspection_client_id",
        Text,
        ForeignKey(
            "oauth2_clients.client_id",
            name="fk_resource_servers_introspection_client_id_oauth2_clients",
            ondelete="SET NULL",
        ),
        nullable=True,
    ),
    Column("logo_uri", Text, nullable=True),
    Column("documentation_uri", Text, nullable=True),
    Column("policy_uri", Text, nullable=True),
    Column("tos_uri", Text, nullable=True),
    Column("access_token_lifetime", Integer, nullable=True),
    Column("is_active", Boolean, nullable=False, server_default=true()),
    Column("created_at", UtcDateTime, nullable=False, server_default=func.now()),
    Column("updated_at", UtcDateTime, nullable=False, server_default=func.now()),
    Column("created_by", String(64), nullable=True),
    Column("updated_by", String(64), nullable=True),
    UniqueConstraint("resource_uri", name="uq_resource_servers_resource_uri"),
    CheckConstraint(
        "kind IN ('mcp_server', 'api')",
        name="kind",
    ),
    CheckConstraint(
        "client_access_policy IN ('restricted', 'any_client', 'disabled')",
        name="client_access_policy",
    ),
    CheckConstraint(
        "access_token_lifetime IS NULL OR "
        "(access_token_lifetime >= 300 AND access_token_lifetime <= 86400)",
        name="access_token_lifetime",
    ),
    Index("ix_resource_servers_is_active", "is_active"),
    Index("ix_resource_servers_kind", "kind"),
    Index("ix_resource_servers_resource_uri", "resource_uri"),
    Index("ix_resource_servers_introspection_client_id", "introspection_client_id"),
)

resource_server_scopes_table = Table(
    "resource_server_scopes",
    Base.metadata,
    Column(
        "resource_server_id",
        String(64),
        ForeignKey(
            "resource_servers.resource_server_id",
            name="fk_resource_server_scopes_resource_server_id_resource_servers",
            ondelete="CASCADE",
        ),
        nullable=False,
    ),
    Column("name", Text, nullable=False),
    Column("display_name", String(100), nullable=True),
    Column("description", Text, nullable=False),
    Column("position", Integer, nullable=False, server_default=text("0")),
    PrimaryKeyConstraint("resource_server_id", "name", name="pk_resource_server_scopes"),
)

resource_uris_table = Table(
    "resource_uris",
    Base.metadata,
    Column("canonical_uri", Text, primary_key=True),
    Column("state", String(16), nullable=False, server_default=text("'active'")),
    # Historical reference only: intentionally NO foreign key so the
    # permanent tombstone survives Resource Server deletion.
    Column("resource_server_id", String(64), nullable=True),
    Column("created_at", UtcDateTime, nullable=False, server_default=func.now()),
    Column("updated_at", UtcDateTime, nullable=False, server_default=func.now()),
    Column("tombstoned_at", UtcDateTime, nullable=True),
    Column("tombstoned_by", String(64), nullable=True),
    CheckConstraint(
        "state IN ('active', 'tombstoned')",
        name="state",
    ),
    Index("ix_resource_uris_resource_server_id", "resource_server_id"),
    Index("ix_resource_uris_state", "state"),
)

resource_server_client_grants_table = Table(
    "resource_server_client_grants",
    Base.metadata,
    Column("grant_id", String(64), primary_key=True),
    Column(
        "resource_server_id",
        String(64),
        ForeignKey(
            "resource_servers.resource_server_id",
            name="fk_resource_server_client_grants_resource_server_id",
            ondelete="CASCADE",
        ),
        nullable=False,
    ),
    Column("client_id", Text, nullable=False),
    Column("scopes", JsonDocument, nullable=False, server_default=text("'[]'::jsonb")),
    Column("allow_user_delegation", Boolean, nullable=False, server_default=true()),
    Column("allow_client_credentials", Boolean, nullable=False, server_default=false()),
    Column("status", String(16), nullable=False, server_default=text("'active'")),
    Column("revoked_at", UtcDateTime, nullable=True),
    Column("revoked_by", String(64), nullable=True),
    Column("revoked_reason", Text, nullable=True),
    Column("created_at", UtcDateTime, nullable=False, server_default=func.now()),
    Column("updated_at", UtcDateTime, nullable=False, server_default=func.now()),
    Column("created_by", String(64), nullable=True),
    UniqueConstraint(
        "resource_server_id",
        "client_id",
        name="uq_resource_server_client_grants_resource_server_client",
    ),
    CheckConstraint(
        "status IN ('active', 'revoked')",
        name="status",
    ),
    Index(
        "ix_resource_server_client_grants_resource_server_id",
        "resource_server_id",
    ),
)
