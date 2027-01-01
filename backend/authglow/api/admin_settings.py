"""Admin settings + rate-limits API endpoints.

Settings: exposes a view of the application settings grouped by
category, with metadata for building a dynamic settings UI. Secrets
are excluded. ``PATCH /api/admin/settings`` persists admin updates to
the ``SettingsOverrideRepository`` and live-applies them onto the
process ``Settings`` singleton (see
``services/settings_override.py``); fields whose consumers capture
values at import time are flagged ``restart_required`` — the override
is persisted and applied at startup / on the periodic refresher, while
the badge warns that some components may only pick it up after a
restart.

Rate limits: exposes the effective per-route limits and lets admins
reconfigure them at runtime — the global enable flag and per-route
overrides are persisted to the ``RateLimitConfigRepository`` and
applied to the live slowapi limiter (see
``services/rate_limit_config.py``).
"""

from typing import Any, Dict, List, Optional

import structlog
from fastapi import APIRouter, Body, HTTPException, Query, Request, status
from pydantic import BaseModel

from authglow.api.admin import require_user_with_permission
from authglow.core.config import Settings, get_settings
from authglow.core.json_types import JsonDict
from authglow.core.rate_limit import limiter
from authglow.models.user import User
from authglow.services.rate_limit_config import (
    InvalidRateLimitError,
    RateLimitConfigService,
    iter_effective_routes,
)
from authglow.services.settings_override import (
    InvalidSettingUpdateError,
    SettingsOverrideService,
    _scalar_type_name,
    pristine_value,
)

logger = structlog.get_logger("authglow.audit")

router = APIRouter(prefix="/api/admin", tags=["Admin Settings"])


def _get_rate_limit_config_service() -> RateLimitConfigService:
    """Build a per-request ``RateLimitConfigService``.

    The instance shares the process-wide original-limits registry
    (populated at startup by ``bind_app``) so resets restore the
    decorator defaults.
    """
    return RateLimitConfigService()


def _get_settings_override_service() -> SettingsOverrideService:
    """Build a per-request ``SettingsOverrideService``."""
    return SettingsOverrideService()


_FIELD_META: Dict[str, JsonDict] = {
    # --- General ---
    "app_name": {"category": "general", "label": "Application name", "restart_required": False},
    "app_env": {"category": "general", "label": "Environment", "restart_required": True},
    "debug": {"category": "general", "label": "Debug mode", "restart_required": True},
    # ``enable_docs`` is intentionally NOT admin-editable: the docs routes
    # (``/docs``, ``/redoc``, ``/openapi.json``) are bound at app creation
    # from the ``ENABLE_DOCS`` environment variable, so a runtime override
    # would be a no-op. Configure it in ``.env`` only.
    "company_name": {"category": "general", "label": "Company name", "restart_required": False},
    "base_url": {"category": "general", "label": "Base server URL", "restart_required": True},
    "frontend_base_url": {
        "category": "general",
        "label": "Frontend base URL",
        "restart_required": True,
    },
    "logo_url": {"category": "general", "label": "Logo URL", "restart_required": False},
    "favicon_url": {"category": "general", "label": "Favicon URL", "restart_required": False},
    # --- Security ---
    "jwt_algorithm": {"category": "security", "label": "JWT algorithm", "restart_required": True},
    "jwt_key_rotation_days": {
        "category": "security",
        "label": "JWT key rotation (days)",
        "restart_required": True,
    },
    "jwt_auto_rotate": {
        "category": "security",
        "label": "Auto-rotate JWT keys",
        "restart_required": False,
    },
    "jwt_keyring_refresh_seconds": {
        "category": "security",
        "label": "JWT keyring refresh interval (seconds, 0 = off)",
        "restart_required": False,
    },
    "storage_index_refresh_seconds": {
        "category": "security",
        "label": "Storage index staleness probe interval (seconds, 0 = off)",
        "restart_required": False,
    },
    "timing_leak_protection": {
        "category": "security",
        "label": "Timing leak protection",
        "restart_required": True,
    },
    "enforce_hsts": {"category": "security", "label": "Enforce HSTS", "restart_required": True},
    "hsts_max_age": {
        "category": "security",
        "label": "HSTS max age (seconds)",
        "restart_required": True,
    },
    "hsts_include_subdomains": {
        "category": "security",
        "label": "HSTS include subdomains",
        "restart_required": True,
    },
    "enforce_https": {"category": "security", "label": "Enforce HTTPS", "restart_required": True},
    "https_redirect_status": {
        "category": "security",
        "label": "HTTPS redirect status",
        "restart_required": True,
    },
    "trusted_proxies": {
        "category": "security",
        "label": "Trusted proxies (comma-separated)",
        "restart_required": True,
    },
    "api_key_max_failed_attempts": {
        "category": "security",
        "label": "API key max failed attempts",
        "restart_required": True,
    },
    "api_key_lockout_minutes": {
        "category": "security",
        "label": "API key lockout minutes",
        "restart_required": True,
    },
    "backup_code_max_failed_attempts": {
        "category": "security",
        "label": "Backup code max failed attempts",
        "restart_required": True,
    },
    "backup_code_lockout_seconds": {
        "category": "security",
        "label": "Backup code lockout seconds",
        "restart_required": True,
    },
    "blacklist_backend": {
        "category": "security",
        "label": "Token blacklist backend",
        "restart_required": True,
    },
    # --- Sessions ---
    "access_token_expire_minutes": {
        "category": "sessions",
        "label": "Access token expiry (min)",
        "restart_required": False,
    },
    "refresh_token_expire_days": {
        "category": "sessions",
        "label": "Refresh token expiry (days)",
        "restart_required": False,
    },
    "auth_cookie_access_name": {
        "category": "sessions",
        "label": "Access cookie name",
        "restart_required": True,
    },
    "auth_cookie_refresh_name": {
        "category": "sessions",
        "label": "Refresh cookie name",
        "restart_required": True,
    },
    "auth_cookie_path": {
        "category": "sessions",
        "label": "Auth cookie path",
        "restart_required": True,
    },
    "auth_cookie_samesite": {
        "category": "sessions",
        "label": "Auth cookie SameSite",
        "restart_required": True,
    },
    "auth_cookie_domain": {
        "category": "sessions",
        "label": "Auth cookie domain",
        "restart_required": True,
    },
    "max_concurrent_sessions": {
        "category": "sessions",
        "label": "Max concurrent sessions per user (0 = unlimited)",
        "restart_required": False,
    },
    # --- CORS ---
    "cors_allowed_origins": {
        "category": "cors",
        "label": "Allowed origins (comma-separated)",
        "restart_required": True,
    },
    "cors_allow_credentials": {
        "category": "cors",
        "label": "Allow credentials",
        "restart_required": True,
    },
    "cors_allowed_methods": {
        "category": "cors",
        "label": "Allowed methods",
        "restart_required": True,
    },
    "cors_allowed_headers": {
        "category": "cors",
        "label": "Allowed headers",
        "restart_required": True,
    },
    # --- Security Headers ---
    "csp_header": {
        "category": "headers",
        "label": "Content-Security-Policy",
        "restart_required": True,
    },
    "x_frame_options": {
        "category": "headers",
        "label": "X-Frame-Options",
        "restart_required": True,
    },
    "x_content_type_options": {
        "category": "headers",
        "label": "X-Content-Type-Options",
        "restart_required": True,
    },
    "referrer_policy": {
        "category": "headers",
        "label": "Referrer-Policy",
        "restart_required": True,
    },
    "x_permitted_cross_domain_policies": {
        "category": "headers",
        "label": "X-Permitted-Cross-Domain-Policies",
        "restart_required": True,
    },
    "permissions_policy": {
        "category": "headers",
        "label": "Permissions-Policy",
        "restart_required": True,
    },
    # --- Password Policy ---
    "password_min_length": {
        "category": "password_policy",
        "label": "Minimum password length",
        "restart_required": False,
    },
    "password_require_uppercase": {
        "category": "password_policy",
        "label": "Require uppercase",
        "restart_required": False,
    },
    "password_require_lowercase": {
        "category": "password_policy",
        "label": "Require lowercase",
        "restart_required": False,
    },
    "password_require_digits": {
        "category": "password_policy",
        "label": "Require digits",
        "restart_required": False,
    },
    "password_require_special": {
        "category": "password_policy",
        "label": "Require special chars",
        "restart_required": False,
    },
    "bcrypt_rounds": {
        "category": "password_policy",
        "label": "Bcrypt cost factor (VAPT-038)",
        "restart_required": True,
    },
    # --- Registration ---
    "allow_public_registration": {
        "category": "registration",
        "label": "Allow public registration",
        "restart_required": False,
    },
    # --- OAuth2 ---
    "oauth2_authorization_code_expire_minutes": {
        "category": "oauth2",
        "label": "Auth code expiry (min)",
        "restart_required": True,
    },
    "par_request_uri_ttl_seconds": {
        "category": "oauth2",
        "label": "PAR request_uri TTL (seconds, OA-501)",
        "restart_required": True,
    },
    "enforce_pkce": {"category": "oauth2", "label": "Enforce PKCE", "restart_required": False},
    "oauth2_state_min_length": {
        "category": "oauth2",
        "label": "Minimum OAuth2 state length",
        "restart_required": False,
    },
    "oauth2_reject_unknown_scopes": {
        "category": "oauth2",
        "label": "Reject unknown scopes",
        "restart_required": True,
    },
    "dcr_enabled": {
        "category": "oauth2",
        "label": "Enable Dynamic Client Registration (RFC 7591)",
        "restart_required": False,
    },
    "dcr_max_request_bytes": {
        "category": "oauth2",
        "label": "DCR maximum request size (bytes)",
        "restart_required": False,
    },
    # Client ID Metadata Documents (CIMD) — opt-in, defaults per spec §3.10.
    "cimd_enabled": {
        "category": "oauth2",
        "label": "Enable Client ID Metadata Documents (CIMD)",
        "restart_required": False,
    },
    "cimd_mode": {
        "category": "oauth2",
        "label": "CIMD host policy mode (allowlist/open)",
        "restart_required": False,
    },
    "cimd_allowed_hosts": {
        "category": "oauth2",
        "label": "CIMD allowed metadata hosts (list)",
        "restart_required": False,
    },
    "cimd_allow_loopback": {
        "category": "oauth2",
        "label": "CIMD allow loopback (dev only)",
        "restart_required": False,
    },
    "cimd_connect_timeout_seconds": {
        "category": "oauth2",
        "label": "CIMD connect/TLS timeout (seconds)",
        "restart_required": False,
    },
    "cimd_total_timeout_seconds": {
        "category": "oauth2",
        "label": "CIMD total fetch timeout (seconds)",
        "restart_required": False,
    },
    "cimd_max_response_bytes": {
        "category": "oauth2",
        "label": "CIMD maximum response size (bytes)",
        "restart_required": False,
    },
    "cimd_cache_default_ttl": {
        "category": "oauth2",
        "label": "CIMD cache default TTL (seconds)",
        "restart_required": False,
    },
    "cimd_cache_min_ttl": {
        "category": "oauth2",
        "label": "CIMD cache minimum TTL (seconds)",
        "restart_required": False,
    },
    "cimd_cache_max_ttl": {
        "category": "oauth2",
        "label": "CIMD cache maximum TTL (seconds)",
        "restart_required": False,
    },
    "cimd_cache_stale_if_error_seconds": {
        "category": "oauth2",
        "label": "CIMD stale-if-error grace (seconds)",
        "restart_required": False,
    },
    "cimd_default_allowed_scopes": {
        "category": "oauth2",
        "label": "CIMD default allowed scopes (when document omits scope)",
        "restart_required": False,
    },
    "cimd_protected_identifiers": {
        "category": "oauth2",
        "label": "CIMD protected client identifiers (list)",
        "restart_required": False,
    },
    "issuer": {"category": "oauth2", "label": "OIDC Issuer URL", "restart_required": True},
    "oidc_claims_supported": {
        "category": "oauth2",
        "label": "OIDC claims supported (csv)",
        "restart_required": True,
    },
    "oidc_scopes_supported": {
        "category": "oauth2",
        "label": "OIDC scopes supported (csv)",
        "restart_required": True,
    },
    "oidc_grant_types_supported": {
        "category": "oauth2",
        "label": "OIDC grant types supported (csv)",
        "restart_required": True,
    },
    "oidc_response_types_supported": {
        "category": "oauth2",
        "label": "OIDC response types (csv)",
        "restart_required": True,
    },
    "oidc_service_documentation": {
        "category": "oauth2",
        "label": "OIDC service documentation URI",
        "restart_required": True,
    },
    "oidc_op_policy_uri": {
        "category": "oauth2",
        "label": "OIDC policy URI",
        "restart_required": True,
    },
    "oidc_op_tos_uri": {
        "category": "oauth2",
        "label": "OIDC terms of service URI",
        "restart_required": True,
    },
    # --- OAuth2 Client Defaults ---
    "oauth2_client_id": {
        "category": "oauth2_client",
        "label": "Default OAuth2 Client ID",
        "restart_required": True,
    },
    "cache_backend": {
        "category": "cache",
        "label": "Cache backend",
        "restart_required": True,
    },
    "redis_url": {
        "category": "cache",
        "label": "Redis URL",
        "restart_required": True,
        "sensitive": True,
    },
    "redis_key_prefix": {
        "category": "cache",
        "label": "Redis key prefix",
        "restart_required": True,
    },
    "oauth2_first_party_redirect_uri": {
        "category": "oauth2_client",
        "label": "First-party dashboard redirect URI",
        "restart_required": True,
    },
    # --- Device Auth ---
    "device_code_expire_seconds": {
        "category": "devices",
        "label": "Device code expiry (seconds)",
        "restart_required": True,
    },
    "device_poll_interval_seconds": {
        "category": "devices",
        "label": "Device poll interval (seconds)",
        "restart_required": True,
    },
    "claim_namespace": {
        "category": "oauth2",
        "label": "OIDC claim namespace",
        "restart_required": True,
    },
    # --- Email ---
    "email_backend": {"category": "email", "label": "Email backend", "restart_required": True},
    "email_provider": {"category": "email", "label": "Email provider", "restart_required": True},
    "email_from_address": {"category": "email", "label": "From address", "restart_required": False},
    "email_from_name": {"category": "email", "label": "From name", "restart_required": False},
    "email_storage_path": {
        "category": "email",
        "label": "Email storage path",
        "restart_required": True,
    },
    "smtp_host": {"category": "email", "label": "SMTP host", "restart_required": True},
    "smtp_port": {"category": "email", "label": "SMTP port", "restart_required": True},
    "smtp_use_tls": {"category": "email", "label": "SMTP use TLS", "restart_required": True},
    "mailgun_base_url": {
        "category": "email",
        "label": "Mailgun API base URL",
        "restart_required": True,
    },
    "resend_api_key": {
        "category": "email",
        "label": "Resend API key",
        "restart_required": True,
    },
    "resend_base_url": {
        "category": "email",
        "label": "Resend API base URL",
        "restart_required": True,
    },
    # --- Storage ---
    "storage_backend": {
        "category": "storage",
        "label": "Storage backend",
        "restart_required": True,
    },
    "storage_path": {"category": "storage", "label": "Storage path", "restart_required": True},
    "repository_backend": {
        "category": "storage",
        "label": "Repository backend",
        "restart_required": True,
    },
    "database_pool_size": {
        "category": "storage",
        "label": "PostgreSQL pool size",
        "restart_required": True,
    },
    "database_max_overflow": {
        "category": "storage",
        "label": "PostgreSQL max overflow connections",
        "restart_required": True,
    },
    "database_pool_timeout": {
        "category": "storage",
        "label": "PostgreSQL pool checkout timeout (s)",
        "restart_required": True,
    },
    "database_pool_recycle_seconds": {
        "category": "storage",
        "label": "PostgreSQL pool connection recycle (s)",
        "restart_required": True,
    },
    # --- Cache ---
    "cache_refresh_token_maxsize": {
        "category": "cache",
        "label": "Refresh token cache max size",
        "restart_required": True,
    },
    "cache_refresh_token_ttl": {
        "category": "cache",
        "label": "Refresh token cache TTL (s)",
        "restart_required": True,
    },
    "cache_user_maxsize": {
        "category": "cache",
        "label": "User cache max size",
        "restart_required": True,
    },
    "cache_user_ttl": {
        "category": "cache",
        "label": "User cache TTL (s)",
        "restart_required": True,
    },
    "cache_user_by_id_maxsize": {
        "category": "cache",
        "label": "User-by-ID cache max size",
        "restart_required": True,
    },
    "cache_user_by_id_ttl": {
        "category": "cache",
        "label": "User-by-ID cache TTL (s)",
        "restart_required": True,
    },
    "cache_oauth_client_maxsize": {
        "category": "cache",
        "label": "OAuth2 client cache max size",
        "restart_required": True,
    },
    "cache_oauth_client_ttl": {
        "category": "cache",
        "label": "OAuth2 client cache TTL (s)",
        "restart_required": True,
    },
    "cache_api_key_maxsize": {
        "category": "cache",
        "label": "API key cache max size",
        "restart_required": True,
    },
    "cache_api_key_ttl": {
        "category": "cache",
        "label": "API key cache TTL (s)",
        "restart_required": True,
    },
    # --- Passkey ---
    "passkey_rp_id": {"category": "passkey", "label": "WebAuthn RP ID", "restart_required": True},
    "passkey_rp_name": {
        "category": "passkey",
        "label": "WebAuthn RP name",
        "restart_required": False,
    },
    "passkey_origin": {"category": "passkey", "label": "WebAuthn origin", "restart_required": True},
    # --- Audit ---
    "audit_enabled": {
        "category": "audit",
        "label": "Enable audit logging",
        "restart_required": False,
    },
    "audit_email_log_level": {
        "category": "audit",
        "label": "Audit email log level",
        "restart_required": True,
    },
    "audit_sample_rate": {
        "category": "audit",
        "label": "Audit sampling rate (0.0-1.0)",
        "restart_required": False,
    },
    "audit_retention_days_auth": {
        "category": "audit",
        "label": "Audit retention auth events (days)",
        "restart_required": False,
    },
    "audit_retention_days_oauth2": {
        "category": "audit",
        "label": "Audit retention OAuth2 events (days)",
        "restart_required": False,
    },
    "audit_retention_days_admin": {
        "category": "audit",
        "label": "Audit retention admin events (days)",
        "restart_required": False,
    },
    "audit_retention_days_security": {
        "category": "audit",
        "label": "Audit retention security events (days)",
        "restart_required": False,
    },
    "audit_retention_days_lifecycle": {
        "category": "audit",
        "label": "Audit retention lifecycle events (days)",
        "restart_required": False,
    },
    "audit_retention_days_mfa": {
        "category": "audit",
        "label": "Audit retention MFA events (days)",
        "restart_required": False,
    },
    "audit_retention_days_federation": {
        "category": "audit",
        "label": "Audit retention federation events (days)",
        "restart_required": False,
    },
    "audit_retention_days_api_key": {
        "category": "audit",
        "label": "Audit retention API key events (days)",
        "restart_required": False,
    },
    # --- Request ---
    "max_request_body_size_mb": {
        "category": "general",
        "label": "Max request body size (MB)",
        "restart_required": True,
    },
    # --- Client JWT auth replay-protection cache (T.2) ---
    "cache_jti_maxsize": {
        "category": "cache",
        "label": "JTI replay-protection cache max entries",
        "restart_required": True,
    },
    "cache_jti_ttl": {
        "category": "cache",
        "label": "JTI replay-protection cache TTL (seconds)",
        "restart_required": True,
    },
    # --- Demo ---
    "demo_mode": {"category": "demo", "label": "Demo mode", "restart_required": True},
    "demo_banner_text": {
        "category": "demo",
        "label": "Demo warning banner text",
        "restart_required": False,
    },
    "demo_user_email": {
        "category": "demo",
        "label": "Demo admin user email",
        "restart_required": True,
    },
    # --- Phone verification ---
    "phone_verification_backend": {
        "category": "phone",
        "label": "Phone verification backend",
        "restart_required": True,
    },
    "phone_message_template": {
        "category": "phone",
        "label": "OTP message template ({code})",
        "restart_required": False,
    },
    "phone_code_length": {
        "category": "phone",
        "label": "OTP code length (digits)",
        "restart_required": False,
    },
    "phone_code_expire_minutes": {
        "category": "phone",
        "label": "OTP expiry (minutes)",
        "restart_required": False,
    },
    "phone_max_attempts": {
        "category": "phone",
        "label": "OTP max verify attempts",
        "restart_required": False,
    },
    "phone_max_sends_per_hour": {
        "category": "phone",
        "label": "OTP max sends per number per hour",
        "restart_required": False,
    },
    "phone_resend_cooldown_seconds": {
        "category": "phone",
        "label": "OTP resend cooldown (seconds)",
        "restart_required": False,
    },
    "infobip_api_key": {
        "category": "phone",
        "label": "Infobip API key",
        "restart_required": True,
    },
    "infobip_base_url": {
        "category": "phone",
        "label": "Infobip API base URL",
        "restart_required": True,
    },
    "infobip_sms_sender": {
        "category": "phone",
        "label": "Infobip SMS sender",
        "restart_required": True,
    },
    "infobip_whatsapp_sender": {
        "category": "phone",
        "label": "Infobip WhatsApp sender",
        "restart_required": True,
    },
    "infobip_whatsapp_template_name": {
        "category": "phone",
        "label": "Infobip WhatsApp template name",
        "restart_required": True,
    },
    "infobip_whatsapp_template_lang": {
        "category": "phone",
        "label": "Infobip WhatsApp template language",
        "restart_required": True,
    },
    "infobip_timeout": {
        "category": "phone",
        "label": "Infobip API timeout (seconds)",
        "restart_required": True,
    },
}

_CATEGORY_ORDER = [
    "general",
    "demo",
    "security",
    "sessions",
    "cors",
    "headers",
    "password_policy",
    "registration",
    "oauth2",
    "oauth2_client",
    "devices",
    "email",
    "phone",
    "storage",
    "cache",
    "passkey",
    "audit",
]

_EXCLUDED_FIELDS = frozenset(
    {
        "secret_key",
        "setup_token",
        "oauth2_client_secret",
        "smtp_password",
        "sendgrid_api_key",
        "mailgun_api_key",
        "mailgun_domain",
        "resend_api_key",
        "infobip_api_key",
        "aws_access_key_id",
        "aws_secret_access_key",
        "aws_region",
        "google_application_credentials",
        "azure_storage_account_name",
        "azure_storage_account_key",
        "host",
        "port",
        "keys_dir",
        "private_key_path",
        "public_key_path",
        "frontend_dist_dir",
        # Connection URLs may embed DB credentials; env-only, restart required.
        "database_url",
        # Resource Server namespace control: env-only deployment setting.
        "resource_server_allow_loopback_http",
    }
)


def _get_settings_fields(
    settings: Settings, overrides: Optional[JsonDict] = None
) -> List[JsonDict]:
    """Build a list of setting objects with metadata.

    ``overrides`` (the persisted admin override map) drives the
    ``overridden`` flag and the ``env_value`` shown by the UI so admins
    can see — and restore — the environment-derived value.
    """
    overrides = overrides or {}
    fields: List[JsonDict] = []
    for field_name, meta in _FIELD_META.items():
        if field_name in _EXCLUDED_FIELDS:
            continue
        raw_value = getattr(settings, field_name, None)
        field_type = _type_name(raw_value)
        overridden = field_name in overrides
        fields.append(
            {
                "key": field_name,
                "value": raw_value,
                "type": field_type,
                "default": meta.get("default"),
                "label": meta["label"],
                "category": meta["category"],
                "restart_required": meta["restart_required"],
                "editable": _scalar_type_name(raw_value) != "other",
                "overridden": overridden,
                "env_value": pristine_value(field_name, raw_value),
            }
        )
    return fields


def _type_name(value: Any) -> str:
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "number"
    if isinstance(value, float):
        return "number"
    return "string"


def _format_limit_list(limit_list: Any) -> str:
    """Convert a slowapi Limit list to human-readable string."""
    if not limit_list:
        return "none"
    if not isinstance(limit_list, (list, tuple)):
        return str(limit_list)
    parts = []
    for limit in limit_list:
        limit_str = getattr(limit, "limit", None)
        if callable(limit_str):
            limit_str = limit_str()
        parts.append(str(limit_str) if limit_str else str(limit))
    return ", ".join(parts) if parts else "none"


@router.get("/settings", response_model=None)
@limiter.limit("60/minute")
async def get_settings_list(
    request: Request,
    category: Optional[str] = Query(None),
    _admin: User = require_user_with_permission(["system.manage", "admin.read"]),
) -> dict:
    """List all application settings grouped by category."""
    settings = get_settings()
    overrides = await _get_settings_override_service().load_overrides()
    fields = _get_settings_fields(settings, overrides)

    if category:
        fields = [f for f in fields if f["category"] == category]

    return {
        "categories": _CATEGORY_ORDER,
        "settings": fields,
    }


@router.get("/settings/schema", response_model=None)
@limiter.limit("60/minute")
async def get_settings_schema(
    request: Request,
    _admin: User = require_user_with_permission(["system.manage", "admin.read"]),
) -> dict:
    """Return settings schema metadata for building a dynamic UI."""
    settings = get_settings()
    overrides = await _get_settings_override_service().load_overrides()
    fields = _get_settings_fields(settings, overrides)

    categories: Dict[str, List[JsonDict]] = {}
    for field in fields:
        cat = field["category"]
        categories.setdefault(cat, []).append(field)

    return {
        "categories": _CATEGORY_ORDER,
        "settings_by_category": categories,
    }


@router.patch("/settings", response_model=None)
@limiter.limit("60/minute")
async def patch_admin_settings(
    request: Request,
    updates: JsonDict = Body(...),
    _admin: User = require_user_with_permission("system.manage"),
) -> dict:
    """Persist and live-apply admin settings updates.

    Only keys exposed by ``GET /api/admin/settings`` (i.e. in
    ``_FIELD_META`` minus ``_EXCLUDED_FIELDS``) are accepted. Updates
    are persisted to the ``SettingsOverrideRepository`` and applied to
    the live ``Settings`` singleton; keys flagged ``restart_required``
    take full effect at the next startup / deploy (the periodic
    refresher re-applies the persisted document on every node).

    A ``null`` value removes the persisted override for that key and
    restores the environment-derived value.
    """
    exposed = {key for key in _FIELD_META if key not in _EXCLUDED_FIELDS}
    unknown = sorted(key for key in updates if key not in exposed)
    if unknown:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unknown or non-editable settings: {', '.join(unknown)}",
        )

    service = _get_settings_override_service()

    # Removals: a null value restores the environment-derived value.
    removals = sorted(key for key, value in updates.items() if value is None)
    for key in removals:
        await service.remove_override(key)

    # Value updates: existing validate + set + apply flow.
    updates_with_values = {k: v for k, v in updates.items() if v is not None}
    if updates_with_values:
        try:
            validated = service.validate_updates(updates_with_values)
        except InvalidSettingUpdateError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

        persisted = await service.set_overrides(validated)
        service.apply_overrides(validated)
        service.mark_synced(persisted)
    else:
        validated = {}
        persisted = await service.load_overrides()

    # All persisted keys are applied live via setattr (the periodic
    # refresher does the same on every node); the flag warns that
    # import-time consumers (lru_cache / TTLCache construction) only
    # pick the new value up after a restart / deploy.
    restart_required = sorted(
        key for key in validated if _FIELD_META.get(key, {}).get("restart_required", False)
    )
    logger.info(
        "settings_updated",
        actor=_admin.email,
        keys=sorted(validated.keys()),
        removed=removals,
        restart_required=restart_required,
    )
    return {
        "updated": sorted(validated.keys()),
        "removed": removals,
        "restart_required": restart_required,
        "settings": _get_settings_fields(service.settings, persisted),
    }


@router.get("/rate-limits", response_model=None)
@limiter.limit("60/minute")
async def get_rate_limits(
    request: Request,
    _admin: User = require_user_with_permission(["system.manage", "admin.read"]),
) -> dict:
    """List all rate-limited routes with their limits."""
    limiter_obj = request.app.state.limiter
    results: List[JsonDict] = []
    config = await _get_rate_limit_config_service().load_config()
    overrides = config.overrides

    # Build a lookup: (path, method) from FastAPI route -> handler name.
    # Uses iter_effective_routes so lazily-included routers (FastAPI
    # >= 0.141 _IncludedRouter placeholders) resolve to real paths.
    handler_to_route: Dict[str, Dict[str, str]] = {}
    for route_path, endpoint, methods in iter_effective_routes(request.app):
        handler_to_route[endpoint.__name__] = {
            "path": route_path,
            "method": next(iter(methods), "*") if methods else "*",
        }

    # Per-route limits (from @limiter.limit decorators)
    route_limits: Dict = getattr(limiter_obj, "_route_limits", {})
    for key, limit_list in route_limits.items():
        limits_str = _format_limit_list(limit_list)
        func_name = key.rsplit(".", 1)[-1] if isinstance(key, str) and "." in key else str(key)
        route_info = handler_to_route.get(func_name, {})
        row_path = route_info.get("path")
        results.append(
            {
                "route": row_path or str(key),
                "method": route_info.get("method", "*"),
                "limit": limits_str,
                "source": "override" if row_path in overrides else "decorator",
                "path": row_path,
                "override": overrides.get(row_path) if row_path else None,
            }
        )

    # Per-route dynamic limits
    dynamic_limits: Dict = getattr(limiter_obj, "_dynamic_route_limits", {})
    for key, limit_list in dynamic_limits.items():
        limits_str = _format_limit_list(limit_list)
        func_name = key.rsplit(".", 1)[-1] if isinstance(key, str) and "." in key else str(key)
        route_info = handler_to_route.get(func_name, {})
        row_path = route_info.get("path")
        results.append(
            {
                "route": row_path or str(key),
                "method": route_info.get("method", "*"),
                "limit": limits_str,
                "source": "override" if row_path in overrides else "dynamic",
                "path": row_path,
                "override": overrides.get(row_path) if row_path else None,
            }
        )

    # Application-wide default limits
    default_limits: list = getattr(limiter_obj, "_default_limits", [])
    default_str = _format_limit_list(default_limits)
    if default_str != "none":
        results.append(
            {
                "route": "*",
                "method": "*",
                "limit": default_str,
                "source": "default",
                "path": None,
                "override": None,
            }
        )

    return {
        "total_routes": len(results),
        "rate_limits": results,
    }


class RateLimitConfigUpdate(BaseModel):
    """Request body for ``PUT /api/admin/rate-limits/config``.

    ``enabled`` toggles the global limiter; ``overrides`` maps a route
    path to a new limit string, or to ``None`` to remove the override
    (reset to the decorator default).
    """

    enabled: Optional[bool] = None
    overrides: Optional[Dict[str, Optional[str]]] = None


@router.put("/rate-limits/config", response_model=None)
@limiter.limit("30/minute")
async def put_rate_limits_config(
    request: Request,
    update: RateLimitConfigUpdate,
    _admin: User = require_user_with_permission("system.manage"),
) -> dict:
    """Persist and apply the admin rate-limit configuration.

    Validation happens before any mutation: an invalid limit string
    rejects the whole update with ``400`` and leaves the persisted
    document and the live limiter untouched.
    """
    if update.enabled is None and not update.overrides:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Nothing to update: provide 'enabled' and/or 'overrides'.",
        )

    service = _get_rate_limit_config_service()
    try:
        config = await service.set_config(
            enabled=update.enabled,
            overrides_update=update.overrides,
        )
    except InvalidRateLimitError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    logger.info(
        "rate_limit_config_updated",
        actor=_admin.email,
        enabled=config.enabled,
        overrides_count=len(config.overrides),
    )
    return {
        "enabled": config.enabled,
        "overrides": config.overrides,
        "updated_at": config.updated_at,
    }


@router.get("/rate-limits/status", response_model=None)
@limiter.limit("60/minute")
async def get_rate_limits_status(
    request: Request,
    _admin: User = require_user_with_permission(["system.manage", "admin.read"]),
) -> dict:
    """Return global rate-limit statistics."""
    limiter_obj = request.app.state.limiter
    route_limits: Dict = getattr(limiter_obj, "_route_limits", {})
    dynamic_limits: Dict = getattr(limiter_obj, "_dynamic_route_limits", {})
    default_limits: list = getattr(limiter_obj, "_default_limits", [])
    exempt_routes: list = getattr(limiter_obj, "_exempt_routes", [])

    return {
        "total_routes_limited": len(route_limits) + len(dynamic_limits),
        "default_limits_count": len(default_limits),
        "exempt_routes_count": len(exempt_routes),
        "storage_type": type(limiter_obj._storage).__name__
        if hasattr(limiter_obj, "_storage")
        else "unknown",
        "enabled": getattr(limiter_obj, "enabled", True),
    }
