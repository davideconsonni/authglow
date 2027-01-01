"""Configuration management for AuthGlow."""

import contextlib
import os
import secrets
import warnings
from functools import lru_cache
from pathlib import Path
from typing import Any, List, Literal, Optional
from urllib.parse import urlparse

import structlog
from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Re-exports for tests / external code that imports these
# helpers from ``authglow.core.config``. The implementation lives in
# ``authglow.repositories.file.keystore`` (and the explicit keyring
# bootstrap in ``authglow.core.keyring_bootstrap``); we re-export via
# module-level ``__getattr__`` to avoid the circular import (the
# repository imports from ``authglow.core.config``). The names are
# only bound at first access, so F822 has nothing to see at import
# time.
__all__ = [  # noqa: F822
    "_KEYRING_FILENAME",
    "Settings",
    "_generate_key_pair",
    "_new_kid",
    "get_or_generate_keyring",
    "get_or_generate_setup_token",
    "get_settings",
]

_ISSUER_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


def __getattr__(name: str) -> Any:
    if name == "get_or_generate_keyring":
        from authglow.core.keyring_bootstrap import get_or_generate_keyring as _fn

        globals()[name] = _fn
        return _fn
    if name in {"_KEYRING_FILENAME", "_generate_key_pair", "_new_kid"}:
        from authglow.repositories.file.keystore import (
            _KEYRING_FILENAME as _kr_filename,
        )
        from authglow.repositories.file.keystore import (
            _generate_key_pair as _kr_gen,
        )
        from authglow.repositories.file.keystore import (
            _new_kid as _kr_new_kid,
        )

        globals()["_KEYRING_FILENAME"] = _kr_filename
        globals()["_generate_key_pair"] = _kr_gen
        globals()["_new_kid"] = _kr_new_kid
        return globals()[name]
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def get_or_generate_setup_token(keys_dir: str) -> str:
    """Return the one-time setup token, persisting it on first call.

    The token is stored at ``<keys_dir>/setup_token`` so that every
    subsequent boot (notably uvicorn's reloader subprocess, which
    re-imports ``main.py`` and rebuilds ``Settings``) returns the
    same value instead of regenerating one. This prevents the
    reloader parent from leaking a stale token to the logs while
    the worker uses a different one.

    The file is written atomically via ``os.replace`` (POSIX and
    Windows both guarantee rename-atomicity at the filesystem
    level). On the very first boot the new token is emitted once
    via ``structlog`` at WARNING level so the operator can copy
    it; later boots are silent.

    Security: the file is written in plaintext inside ``keys_dir``
    alongside the encrypted keyring. The directory is expected to
    be protected at the OS level (same as the keyring itself). For
    CI/CD, prefer setting ``SETUP_TOKEN`` in the environment
    instead of relying on auto-generation.
    """
    keys_path = Path(keys_dir)
    token_file = keys_path / "setup_token"

    if token_file.exists():
        try:
            existing = token_file.read_text(encoding="utf-8").strip()
            if existing:
                return existing
        except OSError:
            # Corrupt / unreadable file: fall through to regenerate
            # so the operator isn't permanently locked out of setup.
            pass

    keys_path.mkdir(parents=True, exist_ok=True)
    new_token = secrets.token_urlsafe(32)

    tmp_file = token_file.with_name(token_file.name + ".tmp")
    try:
        tmp_file.write_text(new_token, encoding="utf-8")
        os.replace(tmp_file, token_file)
    except OSError:
        with contextlib.suppress(OSError):
            tmp_file.unlink()
        raise

    structlog.get_logger("authglow.setup").warning(
        "setup_token_generated",
        token=new_token,
    )
    return new_token


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", case_sensitive=False, extra="ignore"
    )

    # Application Settings
    app_name: str = "AuthGlow"
    app_env: str = "development"
    debug: bool = False
    enable_docs: bool = False
    secret_key: str = Field(
        ...,
        min_length=32,
        description=(
            "Encryption key for sessions, signed cookies, and JWT keyring at rest. "
            "Set via the SECRET_KEY environment variable. "
            'Generate: python -c "import secrets; print(secrets.token_urlsafe(48))"'
        ),
    )
    jwt_algorithm: str = "RS256"
    keys_dir: str = "data/keys"
    private_key_path: str = "data/keys/private_key.pem"
    public_key_path: str = "data/keys/public_key.pem"
    jwt_key_rotation_days: int = 90
    jwt_auto_rotate: bool = True
    jwt_keyring_refresh_seconds: int = 60
    # Staleness probe interval for the process-cached storage-root
    # indexes (email index, federated identities). Same semantics as
    # jwt_keyring_refresh_seconds: writes made by another replica
    # become visible to cached reads within this many seconds.
    # ``0`` disables the probe — cached reads then never refresh from
    # disk in this process (single-replica deployments only).
    storage_index_refresh_seconds: int = 60
    # Periodic disk sweep for expired JWT-revocation blacklist entries.
    # Revoked tokens live as one small file each; without a sweeper the
    # directory only shrinks under in-memory cache pressure, so startup
    # hydration grows unboundedly with deploy age. ``0`` disables the
    # background task entirely.
    token_blacklist_cleanup_seconds: int = 900
    access_token_expire_minutes: int = 30
    refresh_token_expire_days: int = 7

    def __init__(self, **values: Any) -> None:
        super().__init__(**values)
        # Keyring bootstrap is explicit at startup (main.lifespan ->
        # ``core.keyring_bootstrap.bootstrap_keyring``); Settings no
        # longer performs filesystem I/O and stays independent of the
        # repository backend (PG-01 / D1).
        if not self.setup_token:
            self.setup_token = get_or_generate_setup_token(self.keys_dir)
        if self.cors_allow_credentials and self.cors_allowed_headers == "*":
            warnings.warn(
                "CORS misconfiguration: cors_allow_credentials=true combined with "
                "cors_allowed_headers='*' (wildcard). Browsers reject this combination "
                "per the Fetch standard — the wildcard is ignored when credentials=true. "
                "Set cors_allowed_headers to explicit comma-separated headers such as "
                "'Authorization, Content-Type, X-Requested-With, Accept'.",
                UserWarning,
                stacklevel=2,
            )

    # Server Settings
    host: str = "0.0.0.0"
    port: int = 8000

    # Storage Settings
    storage_backend: str = "file"
    storage_path: str = "./data/users"
    repository_backend: Literal["file", "postgres"] = Field(
        default="file",
        description=(
            "Repository backend selector (entity storage). "
            "'file' uses repositories/file/ via fsspec. "
            "'postgres' selects the SQLAlchemy/asyncpg backend (requires "
            "DATABASE_URL and an explicitly migrated schema; run "
            "'alembic upgrade head' before startup). "
            "Distinct from storage_backend (fsspec file/s3/gcs/abfs). "
            "Set via the REPOSITORY_BACKEND environment variable."
        ),
    )
    database_url: Optional[SecretStr] = Field(
        default=None,
        description=(
            "PostgreSQL connection URL (postgresql://user:password@host:5432/dbname). "
            "Required when repository_backend='postgres'; never logged."
        ),
    )
    database_pool_size: int = Field(
        default=10,
        ge=1,
        le=200,
        description=(
            "SQLAlchemy async connection pool size per process (REPOSITORY_BACKEND=postgres)."
        ),
    )
    database_max_overflow: int = Field(
        default=20,
        ge=0,
        le=400,
        description=(
            "Additional temporary SQLAlchemy connections above database_pool_size "
            "before requests queue for a connection."
        ),
    )
    database_pool_timeout: float = Field(
        default=30.0,
        gt=0,
        le=300,
        description="Seconds a request waits for a free PostgreSQL connection.",
    )
    database_pool_recycle_seconds: int = Field(
        default=1800,
        ge=60,
        le=86400,
        description="Age (seconds) after which pooled PostgreSQL connections are recycled.",
    )

    # Cloud provider credentials (optional)
    aws_access_key_id: Optional[str] = None
    aws_secret_access_key: Optional[str] = None
    aws_region: Optional[str] = None
    google_application_credentials: Optional[str] = None
    azure_storage_account_name: Optional[str] = None
    azure_storage_account_key: Optional[str] = None

    # Password Policy
    password_min_length: int = 8
    password_require_uppercase: bool = True
    password_require_lowercase: bool = True
    password_require_digits: bool = True
    password_require_special: bool = True
    # VAPT-038: bcrypt cost factor for all newly-issued hashes (user
    # passwords, backup codes, API keys, refresh tokens, OAuth client
    # secrets, password reset tokens). Default 12 matches the
    # pre-fix behaviour; raise to 13+ in production over time.
    # Stored hashes below the configured cost are transparently
    # re-hashed on the next successful login (see
    # ``UserService.verify_and_maybe_rehash_password``).
    bcrypt_rounds: int = 12

    # Registration
    allow_public_registration: bool = True

    # OAuth2 Settings
    oauth2_authorization_code_expire_minutes: int = 10
    oauth2_client_id: str = Field(
        default="change-me-in-production",
        description="OAuth2 client ID. Must be overridden in production.",
    )
    oauth2_client_secret: SecretStr = Field(
        default=SecretStr("change-me-in-production"),
        description="OAuth2 client secret. Must be overridden in production.",
    )
    oauth2_first_party_redirect_uri: str = "http://localhost:5173/auth/callback"
    oauth2_reject_unknown_scopes: bool = False
    enforce_pkce: bool = True
    # Resource Server catalog (MCP authorization, spec §2.6/§13.5).
    # Loopback http:// Resource URIs are accepted only when this explicit
    # non-production dev switch is enabled; production always requires https.
    resource_server_allow_loopback_http: bool = False
    # Dynamic Client Registration (RFC 7591) toggle and request size cap
    # (MCP authorization spec §3.9). DCR is enabled by default; admins can
    # disable it at runtime and the anonymous registration endpoint accepts
    # public clients only.
    dcr_enabled: bool = True
    dcr_max_request_bytes: int = 16384
    # Protected client identifiers for CIMD / namespace collision checks
    # (spec §3.10): client IDs must not equal any of these exact strings.
    cimd_protected_identifiers: List[str] = Field(default_factory=list)
    # Client ID Metadata Documents (CIMD) — opt-in, defaults per spec §3.10.
    cimd_enabled: bool = False
    cimd_mode: Literal["allowlist", "open"] = "allowlist"
    cimd_allowed_hosts: List[str] = Field(default_factory=list)
    cimd_allow_loopback: bool = False
    cimd_connect_timeout_seconds: float = 3
    cimd_total_timeout_seconds: float = 5
    cimd_max_response_bytes: int = 5120
    cimd_cache_default_ttl: int = 300
    cimd_cache_min_ttl: int = 60
    cimd_cache_max_ttl: int = 3600
    cimd_cache_stale_if_error_seconds: int = 86400
    cimd_default_allowed_scopes: str = "openid profile email read"
    # Minimum length accepted for the OAuth2 ``state`` parameter
    # (VAPT-044 / RFC 6819 §4.4.1.8 hardening). Default 16 chars; lower it
    # only for interoperability testing (e.g. the OpenID conformance
    # suite sends 10-char states by default).
    oauth2_state_min_length: int = Field(default=16, ge=8, le=512)
    blacklist_backend: str = "persistent"

    # Device Authorization Grant (RFC 8628)
    device_code_expire_seconds: int = 600  # 10 minutes
    device_poll_interval_seconds: int = 5

    # Pushed Authorization Requests (RFC 9126, OA-501)
    par_request_uri_ttl_seconds: int = 90

    # CORS Security Settings
    cors_allowed_origins: str = (
        "http://localhost:3000,http://localhost:5173,http://localhost:6060,http://localhost:8080"
    )
    cors_allow_credentials: bool = True
    cors_allowed_methods: str = "GET,POST,PUT,PATCH,DELETE,OPTIONS"  # Comma-separated list
    cors_allowed_headers: str = (
        "Authorization, Content-Type, X-Requested-With, Accept, X-CSRF-Token"
    )

    # OpenID Connect Settings
    issuer: str = "http://localhost:8000"  # Must match the actual server URL

    # Default URI namespace for custom JWT claims emitted by the
    # Claim Policy system. Per OIDC Core §5.1.2, any claim not
    # in the OIDC standard list MUST be namespaced. The built-in
    # templates ("rbac-roles", "rbac-permissions", "user-tenant",
    # ...) resolve their relative claim names against this
    # prefix at apply time. Operators should set this to a URI
    # they control (e.g. "https://authglow.example.com/claims")
    # so the namespacing satisfies §5.1.2 in production.
    claim_namespace: str = "https://authglow.example.com/claims"

    # OIDC Discovery customization (None = use built-in defaults)
    oidc_claims_supported: Optional[str] = None  # Comma-separated, e.g. "sub,email,name"
    oidc_scopes_supported: Optional[str] = None  # Comma-separated, e.g. "openid,profile,email"
    oidc_grant_types_supported: Optional[str] = None  # Comma-separated
    oidc_response_types_supported: Optional[str] = None  # Comma-separated
    oidc_service_documentation: Optional[str] = None
    oidc_op_policy_uri: Optional[str] = None
    oidc_op_tos_uri: Optional[str] = None

    # Request Body Size Limit
    max_request_body_size_mb: int = 10

    # Timing Side-Channel Protection
    timing_leak_protection: bool = True

    # Security Headers Settings
    # img-src data: — MFA enrollment renders the TOTP QR code as an
    # inline data: URL (services/mfa.generate_qr_code). Safe: images
    # cannot execute script. Without it the browser falls back to
    # default-src 'self' and blocks the QR in prod (SPA served by the
    # backend inherits this CSP).
    csp_header: str = (
        "default-src 'self'; "
        "script-src 'self'; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src 'self' https://fonts.gstatic.com; "
        "img-src 'self' data:; "
        "frame-ancestors 'none'; "
        "object-src 'none'; "
        "base-uri 'self'"
    )
    x_frame_options: str = "DENY"
    x_content_type_options: str = "nosniff"
    referrer_policy: str = "strict-origin-when-cross-origin"
    x_permitted_cross_domain_policies: str = "none"
    permissions_policy: str = ""
    hsts_max_age: int = 31536000
    hsts_include_subdomains: bool = True
    enforce_hsts: bool = True

    # API Key Brute-Force Lockout
    api_key_max_failed_attempts: int = 5
    api_key_lockout_minutes: int = 15

    # Backup Code Brute-Force Lockout
    backup_code_max_failed_attempts: int = 3
    backup_code_lockout_seconds: int = 30

    # Auth cookie settings (httpOnly cookies for secure token storage)
    auth_cookie_access_name: str = "access_token"
    auth_cookie_refresh_name: str = "refresh_token"
    auth_cookie_path: str = "/api"
    auth_cookie_samesite: Literal["lax", "strict", "none"] = "lax"
    auth_cookie_domain: Optional[str] = None

    @property
    def auth_cookie_secure(self) -> bool:
        """Secure flag: True in production (HTTPS), False for local dev (HTTP)."""
        return self.is_production

    # HTTPS Enforcement
    enforce_https: bool = True
    https_redirect_status: int = 301
    trusted_proxies: str = ""  # Comma-separated IPs/CIDR ranges of trusted reverse proxies

    # Cache Settings
    cache_backend: str = "memory"  # memory or redis
    redis_url: str = "redis://localhost:6379/0"
    redis_key_prefix: str = "authglow"
    cache_refresh_token_maxsize: int = 5000
    cache_refresh_token_ttl: int = 60
    cache_user_maxsize: int = 2000
    cache_user_ttl: int = 300
    # User-by-ID cache (get_current_user hot path). Shorter TTL than
    # the email-keyed user cache because every authenticated request
    # reads through it — a 60 s window keeps the user fresh without
    # hammering the file system.
    cache_user_by_id_maxsize: int = 5000
    cache_user_by_id_ttl: int = 60
    # OAuth2 client cross-request cache. Clients change rarely; a
    # 300 s TTL covers every authorize + token exchange in a session
    # without re-reading from the fsspec backend.
    cache_oauth_client_maxsize: int = 500
    cache_oauth_client_ttl: int = 300
    # API key cache. Key metadata (scopes, active flag, expiry) is
    # read on every request authenticated with an API key. 60 s TTL
    # because lockout counters change with every failed attempt and
    # the service invalidates on mutation.
    cache_api_key_maxsize: int = 2000
    cache_api_key_ttl: int = 60
    # JTI replay-protection cache for client_assertion JWTs (T.2). Bounds
    # the in-process state of recently-seen ``jti`` claims — entries evict
    # automatically when the JWT expires.
    cache_jti_maxsize: int = 10000
    cache_jti_ttl: int = 3600

    # Session Settings
    max_concurrent_sessions: int = 5  # Maximum concurrent sessions per user (0 = unlimited)

    # Audit Logging Settings
    audit_enabled: bool = True
    audit_email_log_level: str = (
        "hash"  # none, mask, hash (VAPT-080: none not allowed in production)
    )
    audit_sample_rate: float = 1.0  # Sampling rate for high-volume events (0.0-1.0)
    audit_retention_days_auth: int = 90
    audit_retention_days_oauth2: int = 90
    audit_retention_days_admin: int = 365
    audit_retention_days_security: int = 730
    audit_retention_days_lifecycle: int = 365
    audit_retention_days_mfa: int = 365
    audit_retention_days_federation: int = 365
    audit_retention_days_api_key: int = 365

    # Admin runtime config refresh. Every node re-reads the persisted
    # rate-limit config and settings overrides this often, so admin
    # changes made on one worker converge on the others without a
    # restart. Change detection makes a tick a no-op when nothing
    # changed. Not exposed in the admin UI (self-referential footgun).
    admin_config_refresh_seconds: int = 60

    @property
    def is_production(self) -> bool:
        return self.app_env.lower() == "production"

    # Passkey/WebAuthn Settings
    passkey_rp_id: str = "localhost"
    passkey_rp_name: str = "AuthGlow"
    passkey_origin: str = "http://localhost:8000"

    # Email settings
    email_backend: str = "console"  # console, file_storage, smtp, sendgrid, mailgun, resend
    email_provider: Optional[str] = None  # Deprecated alias; use email_backend
    email_from_address: str = "noreply@authglow.example.com"
    email_from_name: str = "AuthGlow"
    email_storage_path: str = "data/users/emails"

    # SMTP Settings (if email_backend = "smtp")
    smtp_host: Optional[str] = None
    smtp_port: int = 587
    smtp_username: Optional[str] = None
    smtp_password: Optional[str] = None
    smtp_use_tls: bool = True

    # SendGrid Settings (if email_backend = "sendgrid")
    sendgrid_api_key: Optional[str] = None

    # Mailgun Settings (if email_backend = "mailgun")
    mailgun_api_key: Optional[str] = None
    mailgun_domain: Optional[str] = None
    mailgun_base_url: str = "https://api.mailgun.net"

    # Resend Settings (if email_backend = "resend")
    resend_api_key: Optional[str] = None
    resend_base_url: str = "https://api.resend.com"

    # Phone verification settings (OTP via pluggable provider).
    # 'always_allow': accept every code without sending (development default).
    # 'infobip_sms': send OTP via Infobip SMS (POST {base}/sms/3/messages).
    # 'infobip_whatsapp': send OTP via Infobip WhatsApp. Template-first
    # (POST {base}/whatsapp/1/message/template) so codes are delivered
    # immediately, outside the 24-hour customer-service window; free-form
    # text is only a fallback when no template is configured. The
    # AuthGlow message template (phone_message_template) is still used
    # for SMS and every other channel.
    phone_verification_backend: str = "always_allow"
    # Default OTP message. "{code}" is replaced with the numeric code.
    # Overridable at runtime via the admin settings UI (wins over this value).
    phone_message_template: str = "Your AuthGlow code is {code}. It expires in 10 minutes."
    phone_code_length: int = 6
    phone_code_expire_minutes: int = 10
    phone_max_attempts: int = 5
    phone_max_sends_per_hour: int = 5
    phone_resend_cooldown_seconds: int = 60

    # Infobip Settings (if phone_verification_backend = "infobip_sms"
    # or "infobip_whatsapp"). The base URL is the per-account host
    # (e.g. "k98x68.api.infobip.com"); "https://" is added by the provider.
    infobip_api_key: Optional[str] = None
    infobip_base_url: Optional[str] = None
    infobip_sms_sender: Optional[str] = None
    infobip_whatsapp_sender: Optional[str] = None
    infobip_whatsapp_template_name: Optional[str] = None
    infobip_whatsapp_template_lang: str = "en_GB"
    infobip_timeout: float = 30.0

    # Base URL for links in emails
    base_url: str = "http://localhost:8000"
    frontend_base_url: str = "http://localhost:5173"
    # Directory holding the built frontend (vite build output, i.e. the ``dist``
    # folder). When set and present, FastAPI also serves the SPA and its static
    # assets so a single container can expose both the API and the UI on one
    # port. Leave empty for a backend-only deployment. In the container this is
    # ``/app/frontend/dist`` (see the combined Dockerfile).
    frontend_dist_dir: str = ""
    company_name: str = "AuthGlow"

    # UI Customization
    logo_url: Optional[str] = None
    favicon_url: Optional[str] = None

    # Setup / Bootstrap
    # One-time token required to call POST /api/setup/create-admin (RFC 7591 Initial Access Token pattern).
    # If not set via environment variable, a token is generated on the first
    # boot, persisted to ``<keys_dir>/setup_token`` and logged once. Subsequent
    # boots (including uvicorn's reloader subprocess) read the same value
    # instead of regenerating. Set SETUP_TOKEN=<value> in your .env to supply
    # a fixed token (e.g. for CI/CD or to reset the persisted one).
    setup_token: Optional[str] = None

    # ------------------------------------------------------------------
    # Demo Mode (INTENTIONAL public sandbox — not a security hole)
    #
    # ``demo_mode`` is ORTHOGONAL to ``app_env``. A demo deployment keeps
    # ``app_env=production`` so every production security validator below
    # (SECRET_KEY strength, OAuth2 defaults, DEBUG) still applies. Demo
    # mode only adds two behaviours on top:
    #
    #   1. A well-known demo admin user (``demo_user_email``) is seeded at
    #      boot with a freshly generated password and ``admin`` scope. The
    #      plaintext password is exposed via ``GET /api/meta`` so anonymous
    #      visitors can log in and try the product. It is NEVER logged.
    #   2. A warning banner tells every visitor that the environment is a
    #      sandbox and that data is ephemeral.
    #
    # This is intentional: the demo instance has NO persistent storage
    # (Render free tier, /app/data resets on restart), so a compromised or
    # misused admin account cannot cause lasting damage — all state is
    # wiped on the next restart/redeploy. Disabled by default.
    # ------------------------------------------------------------------
    demo_mode: bool = False
    demo_banner_text: str = (
        "Demo environment — accounts and data are reset on every server restart."
    )
    demo_user_email: str = "admin@example.com"

    @field_validator("bcrypt_rounds")
    @classmethod
    def validate_bcrypt_rounds(cls, v: int) -> int:
        """VAPT-038: enforce bcrypt's hard cost-factor range.

        bcrypt accepts cost factors in ``[4, 31]``; values above
        ~16 take seconds per verify and make login impractical, so
        we cap the operational range at 16. Values below 4 are
        rejected because they defeat bcrypt's purpose.
        """
        if v < 4 or v > 16:
            raise ValueError(
                f"bcrypt_rounds must be between 4 and 16 (got {v}). "
                "Values below 4 are too weak; values above 16 make "
                "login impractical (>5s per verify on 2026 hardware)."
            )
        return v

    @field_validator("secret_key")
    @classmethod
    def validate_secret_key(cls, v: str) -> str:
        if len(v) < 32:
            raise ValueError("Key must be at least 32 characters long")
        placeholder_markers = [
            "change-in-production",
            "change_in_production",
            "change-me",
            "change_me",
            "your-secret",
            "your_secret",
            "your-jwt",
            "your_jwt",
            "your-",
            "your_",
            "placeholder",
            "example",
            "replace-me",
            "replace_me",
        ]
        if any(marker in v.lower() for marker in placeholder_markers):
            warnings.warn(
                "SECRET_KEY appears to be a placeholder (e.g. 'change-in-production'). "
                "Generate a real cryptographic key with: openssl rand -hex 32",
                UserWarning,
                stacklevel=2,
            )
        return v

    @model_validator(mode="before")
    @classmethod
    def _validate_secret_key_present(cls, data: Any) -> Any:
        if isinstance(data, dict) and not data.get("secret_key"):
            raise ValueError(
                "SECRET_KEY is required and must be at least 32 characters.\n"
                "Set it via the SECRET_KEY environment variable or in your .env file.\n"
                'Generate: python -c "import secrets; print(secrets.token_urlsafe(48))"'
            )
        return data

    @model_validator(mode="before")
    @classmethod
    def _warn_enable_docs_in_production(cls, data: Any) -> Any:
        """VAPT-070: docs are off by default (opt-in via ``ENABLE_DOCS=true``).

        ``/docs``, ``/redoc`` and ``/openapi.json`` expose the full API
        surface — including destructive admin endpoints — without
        authentication. Enabling them in production is honored but
        surfaced as a warning so the deviation from the safe default is
        visible in the boot logs.
        """
        if not isinstance(data, dict):
            return data
        app_env = str(data.get("app_env") or "development").lower()
        if app_env == "production" and data.get("enable_docs"):
            warnings.warn(
                "ENABLE_DOCS is explicitly enabled while app_env is "
                "'production'. /docs, /redoc and /openapi.json expose the "
                "full API surface without authentication — make sure this "
                "deployment is not internet-facing.",
                UserWarning,
                stacklevel=2,
            )
        return data

    @model_validator(mode="after")
    def _validate_debug_not_enabled_in_production(self) -> "Settings":
        if self.is_production and self.debug:
            raise ValueError(
                "DEBUG must be 'false' when app_env is 'production'. "
                "Debug mode enables auto-reload and may leak tracebacks "
                "via HTTP responses."
            )
        return self

    @model_validator(mode="after")
    def _validate_cimd_loopback_not_production(self) -> "Settings":
        """CIMD loopback support is a non-production dev-only switch."""
        if self.cimd_allow_loopback and self.is_production:
            raise ValueError(
                "CIMD_ALLOW_LOOPBACK must be false when app_env is 'production' "
                "(loopback CIMD client IDs are a development-only policy)."
            )
        return self

    @model_validator(mode="after")
    def _validate_database_url_for_repository_backend(self) -> "Settings":
        """PG-08: REPOSITORY_BACKEND=postgres requires DATABASE_URL."""
        if self.repository_backend == "postgres" and (
            self.database_url is None or not self.database_url.get_secret_value().strip()
        ):
            raise ValueError(
                "DATABASE_URL is required when REPOSITORY_BACKEND='postgres'. "
                "Set DATABASE_URL=postgresql://USER:PASSWORD@HOST:5432/DBNAME."
            )
        return self

    @field_validator("auth_cookie_samesite", mode="before")
    @classmethod
    def validate_auth_cookie_samesite(cls, v: object) -> object:
        """Accept case-insensitive SameSite values from env (back-compat)."""
        return v.lower() if isinstance(v, str) else v

    @field_validator("issuer")
    @classmethod
    def validate_issuer(cls, v: str) -> str:
        """Validate and canonicalize the external issuer URL (spec §3.1).

        The issuer is the single source of truth for discovery metadata,
        token ``iss`` and authorization-response ``iss`` (RFC 9207). It must
        be an absolute HTTP(S) URL, HTTPS outside localhost, without query,
        fragment, userinfo or trailing slash, preserving any path prefix.
        """
        if not isinstance(v, str) or not v:
            raise ValueError("ISSUER must be an absolute http(s) URL")
        if v != v.strip():
            raise ValueError("ISSUER must not have leading or trailing whitespace")
        if any(ord(ch) < 0x20 or ord(ch) == 0x7F or ch.isspace() for ch in v):
            raise ValueError("ISSUER must not contain whitespace or control characters")
        if "?" in v or "#" in v:
            raise ValueError("ISSUER must not contain a query or fragment")
        if "\\" in v:
            raise ValueError("ISSUER must not contain backslashes")
        parsed = urlparse(v)
        scheme = parsed.scheme.lower()
        if scheme not in ("http", "https"):
            raise ValueError("ISSUER must be an absolute http(s) URL")
        if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
            raise ValueError("ISSUER must not contain userinfo")
        if not parsed.hostname:
            raise ValueError("ISSUER must include a host")
        host = parsed.hostname.lower()
        if scheme == "http" and host not in _ISSUER_LOOPBACK_HOSTS:
            raise ValueError("ISSUER must use https outside localhost")
        if parsed.path.endswith("/"):
            raise ValueError("ISSUER must not have a trailing slash")
        if "//" in parsed.path:
            raise ValueError("ISSUER path must not contain empty segments")
        try:
            port = parsed.port
        except ValueError as exc:
            raise ValueError("ISSUER has an invalid port") from exc
        host_part = f"[{host}]" if ":" in host else host
        default_port = 443 if scheme == "https" else 80
        if port is not None and port != default_port:
            host_part = f"{host_part}:{port}"
        path = parsed.path
        if path == "/":
            path = ""
        return f"{scheme}://{host_part}{path}"

    @model_validator(mode="after")
    def _validate_auth_cookie_policy(self) -> "Settings":
        """Reject unsafe or internally inconsistent cookie policies."""
        if self.auth_cookie_samesite == "none" and not self.auth_cookie_secure:
            raise ValueError("AUTH_COOKIE_SAMESITE=none requires HTTPS and Secure cookies")
        return self

    @model_validator(mode="after")
    def _validate_secret_key_for_environment(self) -> "Settings":
        """Hard-fail in production if SECRET_KEY is a known placeholder.

        A UserWarning is too easy to miss in production logs — for an
        auth server this is a deploy-blocker, not a footnote.
        """
        if not self.app_env or self.app_env.lower() != "production":
            return self
        placeholder_markers = [
            "change-in-production",
            "change_in_production",
            "change-me",
            "change_me",
            "your-secret",
            "your_secret",
            "your-jwt",
            "your_jwt",
            "your-",
            "your_",
            "placeholder",
            "example",
            "replace-me",
            "replace_me",
        ]
        if any(marker in self.secret_key.lower() for marker in placeholder_markers):
            raise ValueError(
                "SECRET_KEY appears to be a placeholder value but app_env is "
                f"'{self.app_env}'. Generate a real cryptographic key with "
                "openssl rand -hex 32 and set it in the environment before "
                "starting the service."
            )
        return self

    @model_validator(mode="after")
    def _validate_oauth2_defaults_for_production(self) -> "Settings":
        """Hard-fail in production if OAuth2 client credentials use known defaults.

        The default client-id / client-secret are public knowledge. In production,
        an operator must override them with unique, generated values.
        """
        if not self.app_env or self.app_env.lower() != "production":
            return self

        known_defaults = (
            "default-client-id",
            "default-client-secret",
            "change-me",
            "change_me",
            "change-me-in-production",
            "change_me_in_production",
            "replace-me",
            "replace_me",
        )
        client_id_lower = self.oauth2_client_id.lower()
        client_secret_val = self.oauth2_client_secret.get_secret_value()
        client_secret_lower = client_secret_val.lower()
        if any(d in client_id_lower for d in known_defaults):
            raise ValueError(
                "OAUTH2_CLIENT_ID appears to be a placeholder or default value "
                f"('{self.oauth2_client_id}') but app_env is "
                f"'{self.app_env}'. Generate unique OAuth2 credentials with "
                'python -c "import secrets; print(secrets.token_urlsafe(16))" '
                "and set OAUTH2_CLIENT_ID / OAUTH2_CLIENT_SECRET."
            )
        if any(d in client_secret_lower for d in known_defaults):
            raise ValueError(
                "OAUTH2_CLIENT_SECRET appears to be a placeholder or default value "
                f"(matches a known default pattern) but app_env is "
                f"'{self.app_env}'. Generate unique OAuth2 credentials with "
                'python -c "import secrets; print(secrets.token_urlsafe(32))" '
                "and set OAUTH2_CLIENT_ID / OAUTH2_CLIENT_SECRET."
            )
        return self

    @model_validator(mode="after")
    def _validate_passkey_defaults_for_production(self) -> "Settings":
        """VAPT-069: hard-fail in production on localhost passkey defaults.

        ``passkey_rp_id`` / ``passkey_origin`` default to localhost
        values for local development. The live WebAuthn ceremonies
        derive RP ID and origin dynamically from request headers
        (``api/passkey.py``), so the settings are inert for ceremony
        verification today — but the admin settings UI exposes them as
        if they drove the ceremonies, and a future refactor could wire
        them back in. Shipping production with localhost defaults would
        then silently break (or mis-scope) every passkey ceremony, so
        an operator must set real values before booting production.
        """
        if not self.app_env or self.app_env.lower() != "production":
            return self

        def _is_localhost(value: str) -> bool:
            return value.strip().lower() in ("", "localhost", "127.0.0.1", "::1")

        if _is_localhost(self.passkey_rp_id):
            raise ValueError(
                "PASSKEY_RP_ID is empty or a localhost default "
                f"('{self.passkey_rp_id}') but app_env is "
                f"'{self.app_env}'. Set it to the production domain "
                "users see (e.g. 'idp.example.com')."
            )

        origin = (self.passkey_origin or "").strip()
        origin_host = urlparse(origin).hostname if origin else ""
        if _is_localhost(origin_host or ""):
            raise ValueError(
                "PASSKEY_ORIGIN is empty or a localhost default "
                f"('{self.passkey_origin}') but app_env is "
                f"'{self.app_env}'. Set it to the production origin "
                "users see (e.g. 'https://idp.example.com')."
            )
        return self

    @model_validator(mode="after")
    def _validate_cors_wildcard_credentials(self) -> "Settings":
        """Fail fast in production on CORS wildcard origins + credentials.

        Starlette's CORSMiddleware with ``allowed_origins=["*"]`` and
        ``allow_credentials=True`` reflects the request's ``Origin``
        header, effectively allowing ANY origin to make credentialed
        (httpOnly-cookie) requests. The comparison is intentionally
        strict (``== "*"``) so the guard blocks exactly what
        :meth:`get_cors_origins` interprets as the wildcard at runtime.
        In non-production environments the same combination only emits
        a non-blocking ``UserWarning`` (mirroring the
        ``cors_allowed_headers`` check in ``__init__``). Runtime
        overrides applied through the admin Settings API bypass model
        validators — this guard protects the boot path, which is the
        primary configuration surface.
        """
        wildcard_credentials = self.cors_allow_credentials and self.cors_allowed_origins == "*"
        if wildcard_credentials:
            if self.is_production:
                raise ValueError(
                    "CORS misconfiguration: cors_allowed_origins='*' combined with "
                    "cors_allow_credentials=true allows any origin to make credentialed "
                    "requests. Set explicit origins or disable credentials."
                )
            warnings.warn(
                "CORS misconfiguration: cors_allowed_origins='*' combined with "
                "cors_allow_credentials=true allows any origin to make credentialed "
                "requests (non-production only). Set explicit origins or disable "
                "credentials.",
                UserWarning,
                stacklevel=2,
            )
        return self

    def get_storage_options(self) -> dict[str, object]:
        """Get storage options based on backend."""
        options: dict[str, object] = {}

        if self.storage_backend == "s3":
            if self.aws_access_key_id and self.aws_secret_access_key:
                options = {
                    "key": self.aws_access_key_id,
                    "secret": self.aws_secret_access_key,
                }
                if self.aws_region:
                    options["client_kwargs"] = {"region_name": self.aws_region}

        elif self.storage_backend == "gcs":
            if self.google_application_credentials:
                options = {"token": self.google_application_credentials}

        elif (
            self.storage_backend == "abfs"
            and self.azure_storage_account_name
            and self.azure_storage_account_key
        ):
            options = {
                "account_name": self.azure_storage_account_name,
                "account_key": self.azure_storage_account_key,
            }

        return options

    def get_cors_origins(self) -> list[str]:
        """Get CORS allowed origins as a list."""
        if self.cors_allowed_origins == "*":
            return ["*"]
        return [origin.strip() for origin in self.cors_allowed_origins.split(",") if origin.strip()]

    def get_cors_methods(self) -> list[str]:
        """Get CORS allowed methods as a list."""
        return [method.strip() for method in self.cors_allowed_methods.split(",") if method.strip()]

    def get_cors_headers(self) -> list[str]:
        """Get CORS allowed headers as a list."""
        if self.cors_allowed_headers == "*":
            return ["*"]
        return [header.strip() for header in self.cors_allowed_headers.split(",") if header.strip()]

    def get_trusted_proxies(self) -> list[str]:
        """Get trusted proxy IPs/CIDR ranges as a list."""
        if not self.trusted_proxies:
            return []
        return [addr.strip() for addr in self.trusted_proxies.split(",") if addr.strip()]


@lru_cache
def get_settings() -> Settings:
    """Get cached settings instance."""
    return Settings()
