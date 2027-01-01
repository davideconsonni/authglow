"""Main FastAPI application for AuthGlow."""

import asyncio
import os
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager, suppress

import structlog
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from slowapi.middleware import SlowAPIMiddleware

from authglow.api.admin import router as admin_router
from authglow.api.admin_settings import router as admin_settings_router
from authglow.api.api_key import router as api_key_router
from authglow.api.auth import router as auth_router
from authglow.api.claim_policy import router as claim_policy_router
from authglow.api.demo import router as demo_router
from authglow.api.device_auth import router as device_auth_router
from authglow.api.email_verification import router as email_verification_router
from authglow.api.error_handlers import register_global_error_handler
from authglow.api.federation import router as federation_router
from authglow.api.meta import router as meta_router
from authglow.api.mfa import router as mfa_router
from authglow.api.oauth2_advanced import router as oauth2_advanced_router
from authglow.api.oauth_client import router as oauth_client_router
from authglow.api.oauth_consent_handler import router as consent_router
from authglow.api.oauth_errors import register_oauth2_error_handler
from authglow.api.oidc import router as oidc_router
from authglow.api.par import router as par_router
from authglow.api.passkey import router as passkey_router
from authglow.api.resource_servers import router as resource_servers_router
from authglow.api.password_reset import router as password_reset_router
from authglow.api.phone_verification import router as phone_verification_router
from authglow.api.rbac import router as rbac_router
from authglow.api.setup import router as setup_router
from authglow.api.user_profile import router as user_profile_router
from authglow.api.webhooks import router as webhooks_router
from authglow.core.config import get_settings
from authglow.core.rate_limit import limiter
from authglow.middleware.csrf import CSRFMiddleware
from authglow.middleware.https_enforcement import HttpsEnforcementMiddleware
from authglow.middleware.issuer_prefix import IssuerPrefixMiddleware
from authglow.middleware.proxy_headers import ProxyHeadersMiddleware
from authglow.middleware.request_body_size import MaxBodySizeMiddleware
from authglow.middleware.request_id import RequestIDMiddleware
from authglow.middleware.security_headers import SecurityHeadersMiddleware
from authglow.models.rbac import ADMIN_ROLE_NAME
from authglow.services.auth.token_blacklist import TokenBlacklist, token_blacklist

# Keyring bootstrap runs explicitly at startup (PG-01) — Settings no
# longer writes the keyring during instantiation.

settings = get_settings()

logger = structlog.get_logger("authglow.audit")

# Default ``ThreadPoolExecutor`` size used by ``asyncio.to_thread`` for
# off-loading blocking I/O (fsspec, PII decrypt, sync RSA parse).
# CPython's default is ``min(32, cpu+4)`` workers; we widen it to
# ``min(32, cpu*4)`` (Tier 2.1) so that bursts of concurrent
# ``/oauth2/token`` requests — each doing 5 PII decrypts — do
# not queue behind an undersized pool. Capped at 32 to stay within
# the documented asyncio ``ThreadPoolExecutor`` ceiling. CPU-bound
# bcrypt work lives on its own pool instead (``authglow.core.executors``),
# so login bursts cannot occupy these I/O workers.
_DEFAULT_EXECUTOR_WORKERS = min(32, (os.cpu_count() or 1) * 4)


async def _admin_config_refresher(*services) -> None:
    """Periodically re-apply persisted admin runtime configuration.

    Lets every worker (not just the one that handled the PUT) converge
    on the latest rate-limit config and settings overrides within
    ``admin_config_refresh_seconds``. Each tick re-reads the small
    config documents and re-applies them only when they actually
    changed (change detection inside the services). Errors are logged
    and swallowed: a failed refresh must never take the worker down.
    """
    interval = max(5, settings.admin_config_refresh_seconds)
    while True:
        await asyncio.sleep(interval)
        for service in services:
            try:
                await service.refresh_if_changed()
            except Exception:
                logger.warning(
                    "admin_config_refresh_failed",
                    service=type(service).__name__,
                )


async def _token_blacklist_sweeper(blacklist: TokenBlacklist, interval: int) -> None:
    """Periodically delete expired revocation entries from disk.

    The in-memory cache already ignores expired entries; this keeps the
    on-disk directory bounded so startup hydration cost does not grow
    with deploy age. Every replica runs its own sweeper: removals are
    idempotent, so a shared volume is safe. Errors are logged and
    swallowed — a failed sweep must never take the worker down.
    """
    while True:
        await asyncio.sleep(interval)
        try:
            removed = await blacklist.cleanup_expired()
            if removed:
                logger.info("token_blacklist_cleanup", removed=removed)
        except Exception:
            logger.warning("token_blacklist_cleanup_failed")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Widen the default ``ThreadPoolExecutor`` for this event loop. Must run
    # before the first ``asyncio.to_thread`` call so the new pool is used
    # by the subsequent ``startup_hydrate`` and all request handling.
    # No explicit shutdown — Python >=3.9 (``asyncio.Runner``) closes the
    # default executor when the loop closes, so HUP/SIGTERM cleans up
    # automatically.
    asyncio.get_running_loop().set_default_executor(
        ThreadPoolExecutor(max_workers=_DEFAULT_EXECUTOR_WORKERS),
    )
    # PostgreSQL repository backend stack (PG-09): lazy engine creation and
    # explicit schema-head verification. Migrations are never applied here;
    # a missing/stale schema fails fast with DatabaseNotMigratedError.
    postgres_initialized = False
    if settings.repository_backend == "postgres":
        from authglow.repositories.postgres.db import init_database

        if settings.database_url is None:
            raise RuntimeError("DATABASE_URL is required when REPOSITORY_BACKEND='postgres'")
        await init_database(
            settings.database_url.get_secret_value(),
            pool_size=settings.database_pool_size,
            max_overflow=settings.database_max_overflow,
            pool_timeout=settings.database_pool_timeout,
            pool_recycle=settings.database_pool_recycle_seconds,
        )
        postgres_initialized = True

    # Ensure the JWT keyring exists / auto-rotate it before serving any
    # request (PG-01: explicit startup bootstrap, independent of the
    # configured repository backend).
    from authglow.core.keyring_bootstrap import bootstrap_keyring

    await bootstrap_keyring(settings)

    await token_blacklist().startup_hydrate()

    # Periodic disk sweep for expired blacklist entries; the task is
    # cancelled on shutdown below. Exposed on ``app.state`` so tests can
    # assert the wiring without reaching into lifespan locals.
    blacklist_sweeper_task: asyncio.Task | None = None
    if settings.token_blacklist_cleanup_seconds > 0:
        blacklist_sweeper_task = asyncio.create_task(
            _token_blacklist_sweeper(token_blacklist(), settings.token_blacklist_cleanup_seconds)
        )
    app.state.blacklist_sweeper_task = blacklist_sweeper_task

    # ------------------------------------------------------------------
    # Admin runtime configuration (rate limits + settings overrides).
    #
    # Applied BEFORE serving requests so persisted admin changes
    # survive deploys/restarts: the limiter gets its persisted enabled
    # flag and per-route overrides; the Settings singleton gets its
    # persisted admin overrides. A background refresher then re-reads
    # both documents every ``admin_config_refresh_seconds`` so every
    # node converges without a restart.
    # ------------------------------------------------------------------
    from authglow.services.rate_limit_config import RateLimitConfigService
    from authglow.services.settings_override import (
        SettingsOverrideService,
        capture_pristine,
    )

    rate_limit_config_service = RateLimitConfigService()
    rate_limit_config_service.bind_app(app)
    await rate_limit_config_service.refresh_if_changed()

    settings_override_service = SettingsOverrideService()
    # Snapshot env-derived values BEFORE overrides are applied so that
    # "remove override" can restore the env-derived value later.
    capture_pristine(settings_override_service.settings)
    await settings_override_service.refresh_if_changed()

    # Auto-persist the first-party dashboard client. It is a normal,
    # persisted client — just created automatically on first boot (and
    # after a data reset), like the demo user below. Endpoints must be
    # able to rely on a strict repository lookup.
    # RBAC defaults are seeded FIRST so the "Authglow Administrator"
    # role exists before any user (first-party setup or demo) is
    # created and can be assigned to it.
    from authglow.services.oauth_client import ensure_first_party_client
    from authglow.services.rbac import RBACService

    rbac_service = RBACService()
    await rbac_service.initialize_defaults()
    administrator_role = await rbac_service.get_role_by_name(ADMIN_ROLE_NAME)
    if administrator_role is not None and await rbac_service.list_roles():
        logger.info("RBAC_DEFAULTS_SEEDED", admin_role_id=administrator_role.role_id)

    if await ensure_first_party_client():
        logger.info(
            "FIRST_PARTY_OAUTH_CLIENT_CREATED",
            client_id=settings.oauth2_client_id,
        )

    refresher_task = asyncio.create_task(
        _admin_config_refresher(rate_limit_config_service, settings_override_service)
    )

    # ------------------------------------------------------------------
    # Demo mode bootstrap (INTENTIONAL public sandbox — see
    # ``authglow.services.demo`` for the security rationale).
    #
    # Seeds the well-known demo admin and stores its plaintext password
    # on ``app.state`` so the rate-limited ``GET /api/meta`` endpoint can
    # expose it to anonymous visitors. The password is generated at boot
    # (rotates on every restart) and is NEVER logged.
    # ------------------------------------------------------------------
    if settings.demo_mode:
        from authglow.services.demo import seed_demo_user

        app.state.demo_password = await seed_demo_user(settings=settings)
        logger.warning(
            "DEMO_MODE_ENABLED",
            demo_user_email=settings.demo_user_email,
            demo_banner_text=settings.demo_banner_text,
            note=(
                "Public sandbox admin; password exposed via GET /api/meta only; "
                "data is ephemeral and reset on restart."
            ),
        )
    else:
        app.state.demo_password = None
    yield

    refresher_task.cancel()
    with suppress(asyncio.CancelledError):
        await refresher_task

    app.state.blacklist_sweeper_task = None
    if blacklist_sweeper_task is not None:
        blacklist_sweeper_task.cancel()
        with suppress(asyncio.CancelledError):
            await blacklist_sweeper_task

    if postgres_initialized:
        from authglow.repositories.postgres.db import shutdown_database

        await shutdown_database()


app = FastAPI(
    title=settings.app_name,
    description="AuthGlow - A lightweight, self-hostable CIAM and OAuth2/OIDC provider.",
    version="1.0.0",
    docs_url="/docs" if settings.enable_docs else None,
    redoc_url="/redoc" if settings.enable_docs else None,
    openapi_url="/openapi.json" if settings.enable_docs else None,
    lifespan=lifespan,
)

app.state.limiter = limiter

# RFC 6749 §5.2: protocol endpoints answer with a top-level
# {"error": ..., "error_description": ...} body instead of FastAPI's
# default {"detail": ...} envelope.
register_oauth2_error_handler(app)
register_global_error_handler(app)

app.add_middleware(ProxyHeadersMiddleware)

app.add_middleware(SlowAPIMiddleware)

app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(MaxBodySizeMiddleware)
app.add_middleware(HttpsEnforcementMiddleware)
app.add_middleware(CSRFMiddleware)
# CORSMiddleware sits OUTSIDE the CSRF gate but inside RequestID.
# Middleware responses generated above CORS (CSRF 403 rejections,
# rate-limit 429s, HTTPS redirects) leave the server without an
# ``Access-Control-Allow-Origin`` header, so the browser blocks them
# and the SPA sees a generic CORS failure instead of the real status —
# which also silently defeats api.ts's retry-on-403-CSRF logic. With
# CORS here, every response the browser can observe carries the CORS
# headers whenever the Origin is allow-listed.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.get_cors_origins(),
    allow_credentials=settings.cors_allow_credentials,
    allow_methods=settings.get_cors_methods(),
    allow_headers=settings.get_cors_headers(),
)
# VAPT-042: RequestIDMiddleware is added LAST so it is the
# outermost wrapper. The contextvar is set before any other
# middleware or the app code runs, so every structlog
# log line emitted during the request lifecycle
# (including the audit service) carries the correlation
# ID. The response header is appended to ``http.response.start``
# on the way out, after the downstream stack has run.
app.add_middleware(RequestIDMiddleware)
# Outermost path-prefix normalizer for path-bearing issuers behind a
# reverse proxy that forwards the external prefix unchanged.
app.add_middleware(IssuerPrefixMiddleware)

# Router prefixes and OpenAPI tags live on the router itself (see
# ``authglow/api/*.py``), so ``include_router`` only mounts them.
app.include_router(setup_router)
app.include_router(auth_router)
app.include_router(mfa_router)
app.include_router(admin_router)
app.include_router(admin_settings_router)
app.include_router(passkey_router)
app.include_router(oauth_client_router)
app.include_router(resource_servers_router)
app.include_router(api_key_router)
app.include_router(password_reset_router)
app.include_router(phone_verification_router)
app.include_router(email_verification_router)
app.include_router(consent_router)
app.include_router(rbac_router)
app.include_router(user_profile_router)
app.include_router(webhooks_router)
app.include_router(oidc_router)
app.include_router(par_router)
app.include_router(oauth2_advanced_router)
app.include_router(federation_router)
app.include_router(device_auth_router)
app.include_router(claim_policy_router)
app.include_router(meta_router)
app.include_router(demo_router)


@app.get("/")
def root():
    if _enable_frontend:
        index = os.path.join(_dist, "index.html")
        if os.path.isfile(index):
            return FileResponse(index)
    return {"status": "ok", "app": "AuthGlow API"}


@app.get("/health")
async def health_check():
    return {"status": "healthy"}


@app.get("/health/ready")
async def readiness_check():
    """Readiness probe: checks the Postgres connection when that backend is selected."""
    if settings.repository_backend == "postgres":
        from authglow.repositories.postgres.db import get_database

        try:
            await get_database().healthcheck()
        except Exception:
            return JSONResponse(
                status_code=503,
                content={"status": "not_ready", "database": "unavailable"},
            )
    return {"status": "ready"}


# ---------------------------------------------------------------------------
# Single-container mode (backend + frontend): serve the built SPA.
#
# Started only when ``FRONTEND_DIST_DIR`` is set and points to a directory
# (done by the combined image). This enables the hashed ``/assets`` mount and
# a SPA catch-all for client-side routes, WITHOUT touching the API. The
# catch-all is registered last so every router above keeps matching first;
# backend-only namespaces still 404 on unknown paths instead of returning the
# HTML shell. When ``frontend_dist_dir`` is empty the block is a no-op.
# ---------------------------------------------------------------------------
_dist = settings.frontend_dist_dir
_enable_frontend = bool(_dist and os.path.isdir(_dist))
if _dist and not _enable_frontend:
    logger.warning(
        "FRONTEND_DIST_DIR is set but the directory is missing; running API-only",
        frontend_dist_dir=_dist,
    )
if _dist and os.path.isdir(_dist):
    _dist = os.path.abspath(_dist)
    _assets = os.path.join(_dist, "assets")
    if os.path.isdir(_assets):
        app.mount("/assets", StaticFiles(directory=_assets), name="assets")

    # SPA client-side pages that live under the REST /oauth2 namespace and must
    # be served by the shell; every other /oauth2 path is a server endpoint.
    _SPA_OAUTH_PAGES = {"/oauth2/authorize", "/oauth2/device/verify"}

    @app.get("/{path:path}", include_in_schema=False)
    def spa_fallback(path: str):
        # Sync on purpose: the handler stats the dist directory, and a sync
        # endpoint runs in the threadpool instead of blocking the event loop.
        first = path.split("/", 1)[0].lower() if path else ""
        if first in ("api", "well-known", "docs", "redoc", "openapi.json") or (
            first == "oauth2" and "/" + path not in _SPA_OAUTH_PAGES
        ):
            raise HTTPException(status_code=404, detail="Not Found")
        if path and os.path.isfile(os.path.join(_dist, path)):
            return FileResponse(os.path.join(_dist, path))
        index = os.path.join(_dist, "index.html")
        if os.path.isfile(index):
            return FileResponse(index)
        raise HTTPException(status_code=404, detail="Not Found")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host=settings.host, port=settings.port, reload=settings.debug)
