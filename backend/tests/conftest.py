import os
import shutil
import tempfile
import uuid
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa


def _generate_rsa_keys(
    private_key_path: str,
    public_key_path: str,
    secret_key: str = "test-secret-key-for-authglow-testing-32chars!",
):
    from authglow.core.crypto import encrypt_private_key

    private_key = rsa.generate_private_key(
        public_exponent=65537, key_size=2048, backend=default_backend()
    )
    priv_path = Path(private_key_path)
    priv_path.parent.mkdir(parents=True, exist_ok=True)

    priv_bytes = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    pub_bytes = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )

    encrypted_priv = encrypt_private_key(priv_bytes, secret_key=secret_key)
    with open(priv_path, "wb") as f:
        f.write(encrypted_priv)
    with open(public_key_path, "wb") as f:
        f.write(pub_bytes)


@pytest.fixture(scope="session")
def session_tmp_dir():
    d = tempfile.mkdtemp(prefix="authglow_test_")
    yield d
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture(scope="session")
def test_keys_dir(session_tmp_dir):
    keys_dir = os.path.join(session_tmp_dir, "keys")
    os.makedirs(keys_dir, exist_ok=True)
    priv_path = os.path.join(keys_dir, "private_key.pem")
    pub_path = os.path.join(keys_dir, "public_key.pem")
    _generate_rsa_keys(priv_path, pub_path)
    # Explicit keyring bootstrap (PG-01): Settings no longer generates it
    # on instantiation, so tests that use JWTService need it before use.
    from authglow.core.keyring_bootstrap import get_or_generate_keyring

    get_or_generate_keyring(
        keys_dir,
        secret_key="test-secret-key-for-authglow-testing-32chars!",
        auto_rotate=False,
    )
    return keys_dir


@pytest.fixture
def test_settings(tmp_path, test_keys_dir):
    from authglow.core.config import Settings

    storage_path = str(tmp_path / "data" / "users")
    os.makedirs(storage_path, exist_ok=True)

    settings = Settings(
        secret_key="test-secret-key-for-authglow-testing-32chars!",
        storage_path=storage_path,
        storage_backend="file",
        keys_dir=test_keys_dir,
        private_key_path=os.path.join(test_keys_dir, "private_key.pem"),
        public_key_path=os.path.join(test_keys_dir, "public_key.pem"),
        app_name="AuthGlow Test",
        oauth2_client_id="test-client-id",
        oauth2_client_secret="test-client-secret",
        password_min_length=8,
        password_require_uppercase=True,
        password_require_lowercase=True,
        password_require_digits=True,
        password_require_special=True,
        # VAPT-038: drop bcrypt cost to the floor for tests so the
        # full suite stays under a few seconds. Production uses
        # the default 12 (see ``Settings.bcrypt_rounds``).
        bcrypt_rounds=4,
        jwt_auto_rotate=False,
        # Timing-leak protection (padding read + 0–50 ms jitter on
        # every email-index miss) is production behaviour; tests opt
        # out because the jitter is pure wall-clock with no assertion
        # on it. The production default staying enabled is guarded by
        # ``test_protection_defaults_to_enabled`` (class-level check).
        timing_leak_protection=False,
        # Phone verification: tests must never touch the real
        # provider — the developer's local .env may select
        # infobip_sms/infobip_whatsapp, which would attempt live
        # network calls. Individual tests opt into other backends
        # by mutating this field.
        phone_verification_backend="always_allow",
    )
    return settings


@pytest.fixture(autouse=True)
def _override_settings(test_settings):
    """Patch ``authglow.core.config.get_settings`` and ``Settings``
    to return the per-test ``test_settings`` instance, and clear the
    ``@lru_cache`` on the module-level ``get_settings`` so cached
    production Settings from a previous test (or test file) does
    not leak into this one.

    Without the ``cache_clear()`` call, the very first test in a
    worker that calls ``get_settings()`` (or any service that does
    so at ``__init__``) populates the cache with a production
    Settings instance. Subsequent tests in the same worker that
    call ``get_settings`` via a local ``from authglow.core.config
    import get_settings`` binding see the cached value — the
    ``with patch`` block does not invalidate an existing cache
    entry, it only intercepts future lookups by name.
    """
    from authglow.core import config as _config

    _config.get_settings.cache_clear()
    with patch("authglow.core.config.get_settings", return_value=test_settings):
        with patch("authglow.core.config.Settings", return_value=test_settings):
            yield


@pytest.fixture(autouse=True)
def _reset_shared_caches():
    """Drop ALL process-wide lazy cache namespaces around every test.

    The ``_CacheProxy`` namespaces (user, oauth_client, api_key, …) are
    TTL-backed singletons that survive across tests within a worker: a
    test that stores a client (or user) under a well-known id poisons
    later tests that read the same id — the classic symptom is the
    order-dependent ``test_verify_client_with_settings_defaults``
    flake under ``-n auto``. Resetting the registry around every test
    makes the isolation explicit instead of depending on which
    fixtures a test happens to request.
    """
    from authglow.core.cache import _reset_cache_registry

    _reset_cache_registry()
    yield
    _reset_cache_registry()


@pytest.fixture(autouse=True)
def _reset_jwt_singleton():
    """Drop the process-wide :func:`authglow.core.jwt_singleton.get_jwt_service`
    cache between tests so each case reloads the keyring against the
    ``test_settings`` patched by :func:`_override_settings`.
    """
    import asyncio

    from authglow.core.jwt_singleton import reset_jwt_singleton

    yield
    asyncio.run(reset_jwt_singleton())


@pytest.fixture(autouse=True)
def _reset_file_index_repositories():
    """Drop the process-wide root-index repositories (email index,
    federated identities) around every test.

    Their parsed index caches are shared across requests on purpose
    in production; between tests the same storage path would leak a
    cache built against a previous case's on-disk state.
    """
    from authglow.repositories.file.index_registry import reset_shared_index_repositories

    reset_shared_index_repositories()
    yield
    reset_shared_index_repositories()


@pytest.fixture(autouse=True)
def _reset_http_client():
    """Close the :func:`authglow.core.http_client.get_http_client` cache
    between tests so the singleton is rebound to the current event
    loop on next call (the httpx client is loop-bound).
    """
    import asyncio

    from authglow.core.http_client import reset_http_client

    yield
    asyncio.run(reset_http_client())


@pytest.fixture(autouse=True)
def _clear_crypto_caches():
    """Drop the process-wide ``lru_cache`` on the four crypto
    primitives between tests so each case reloads the key
    derivation / lookup hashes against the ``test_settings``
    patched by :func:`_override_settings`.

    Without this, a test that calls e.g.
    :func:`authglow.core.crypto.reset_code_lookup_key` with one
    secret will pollute the cache for every other test in the
    same worker — including parallel workers. The pre-existing
    ``test_password_reset_service::TestVapt022ResetCodeFlow``
    tests were failing in ``-n auto`` because the cache was
    populated by an earlier test (e.g. ``test_cache.py`` with
    ``secret_key="a" * 32``) and never reset between workers.
    """
    from authglow.core import crypto

    crypto._derive_key.cache_clear()
    crypto.hash_index_key.cache_clear()
    crypto.reset_code_lookup_key.cache_clear()
    crypto.verification_code_lookup_key.cache_clear()


@pytest.fixture(autouse=True)
def _reset_rate_limit():
    """Clear the process-wide slowapi in-memory budget between tests.

    ``auth.py`` rate-limits ``POST /api/oauth2/authorize`` at 10/minute
    via the central :class:`Limiter` singleton
    (``authglow.core.rate_limit``), whose ``MemoryStorage`` is global
    to the worker and is never cleared by pytest. Tests that include
    ``auth.router`` and call that endpoint (mock PKCE / VAPT-048 suites)
    each draw from the same shared budget — once too many authorize
    calls happen across a worker, later tests get a 429 instead of the
    expected 401/423/400. ``reset()`` wipes the storage/events/locks so
    every test starts with a clean budget. Tests that deliberately
    exercise limiting (``test_proxy_headers``, ``test_rate_limit``) use
    their own local :class:`Limiter`, so they are unaffected.

    ``Limiter`` keeps the storage in two places: ``_storage`` and the copy
    captured by the strategy that actually records hits
    (``limiter.limiter.storage``). Resetting only ``_storage`` is a no-op once
    the two diverge — a test that reassigns ``limiter._storage`` leaves every
    later test in the process counting against the strategy's storage. Heal the
    split and reset the storage that is really in use.
    """
    from authglow.core.rate_limit import limiter

    strategy_storage = limiter.limiter.storage
    if strategy_storage is not limiter._storage:
        limiter._storage = strategy_storage

    limiter.reset()
    limiter.enabled = True
    yield
    limiter.reset()


@pytest.fixture
def jwt_service(test_settings):
    import asyncio

    from authglow.services.jwt import JWTService

    with patch("authglow.services.jwt.get_settings", return_value=test_settings):
        svc = asyncio.run(JWTService.new())
        return svc


@pytest.fixture
def storage(tmp_path, test_settings):
    from authglow.services.user import UserService as UserStorage

    with patch("authglow.services.user.get_settings", return_value=test_settings):
        svc = UserStorage()
        return svc


@pytest.fixture
def test_user():
    from authglow.models.user import User
    from authglow.services.password import hash_password

    return User(
        id="test-user-001",
        email="test@example.com",
        hashed_password=hash_password("TestP@ss123!"),
        is_active=True,
        scopes=["read", "write"],
        mfa_enabled=False,
        mfa_verified=False,
        email_verified=True,
    )


@pytest.fixture
def test_admin_user(test_settings, rbac_service):
    """A user holding the ``Authglow Administrator`` RBAC role.

    Admin gating is RBAC-driven: the OAuth ``admin`` scope no longer
    exists on users (rejected at ingestion). Any test hitting an
    admin-gated endpoint must persist this user AND rely on the role
    assignment written here (per-test RBAC store).
    """
    import asyncio

    from authglow.models.user import User
    from authglow.services.password import hash_password

    user = User(
        id="admin-user-001",
        email="admin@example.com",
        hashed_password=hash_password("AdminP@ss123!"),
        is_active=True,
        scopes=["read", "write"],
        email_verified=True,
    )
    role_id = asyncio.run(rbac_service.ensure_admin_role())
    asyncio.run(
        rbac_service.assign_role_to_user_idempotent(
            user_id=user.id, role_id=role_id, actor_id=user.id
        )
    )
    return user


@pytest.fixture
def admin_user_with_role(test_settings, rbac_service, storage):
    """Persist ``admin-test-1`` and grant it the Administrator role.

    For integration tests that hit admin-gated endpoints through a
    real ``TestClient`` (no dependency overrides): the endpoint
    resolves the caller via ``get_current_user`` (needs the user in
    the per-test store) and the permission via the RBAC store.
    """
    import asyncio

    from authglow.models.user import User
    from authglow.services.password import hash_password

    user = User(
        id="admin-test-1",
        email="admin@authglow.io",
        hashed_password=hash_password("NotUsed123!"),
        is_active=True,
        email_verified=True,
        scopes=["read", "write"],
    )
    try:
        asyncio.run(storage.create_user(user))
    except ValueError:
        pass  # already persisted within this test
    role_id = asyncio.run(rbac_service.ensure_admin_role())
    asyncio.run(
        rbac_service.assign_role_to_user_idempotent(
            user_id=user.id, role_id=role_id, actor_id=user.id
        )
    )
    return user


@pytest.fixture
def admin_auth_headers(admin_user_with_role, jwt_service):
    """Bearer headers for the persisted admin (real JWT, per-test keys)."""
    token = jwt_service.create_access_token(
        user_id=admin_user_with_role.id,
        email=admin_user_with_role.email,
        scopes=admin_user_with_role.scopes,
    )
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def mfa_service(test_settings):
    from authglow.services.mfa import MFAService

    with patch("authglow.services.mfa.get_settings", return_value=test_settings):
        yield MFAService()


@pytest.fixture
def audit_service(test_settings):
    from authglow.services.audit import AuditService

    with patch("authglow.services.audit.get_settings", return_value=test_settings):
        svc = AuditService()
        return svc


@pytest.fixture
def oauth2_service(test_settings):
    from authglow.services.oauth2 import OAuth2Service

    with patch("authglow.services.oauth2.get_settings", return_value=test_settings):
        with patch("authglow.services.oauth_client.get_settings", return_value=test_settings):
            with patch("authglow.services.password.get_settings", return_value=test_settings):
                svc = OAuth2Service()
                return svc


@pytest.fixture
def api_key_service(test_settings):
    from authglow.core.cache import _reset_cache_registry
    from authglow.services.api_key import APIKeyService

    _reset_cache_registry()
    with patch("authglow.services.api_key.get_settings", return_value=test_settings):
        svc = APIKeyService()
        return svc


@pytest.fixture
def refresh_token_service(test_settings):
    from authglow.core.cache import _reset_cache_registry
    from authglow.services.refresh_token import RefreshTokenService

    _reset_cache_registry()
    with patch("authglow.services.refresh_token.get_settings", return_value=test_settings):
        svc = RefreshTokenService()
        return svc


@pytest.fixture
def password_validator(test_settings):
    from authglow.services.password import PasswordValidator

    with patch("authglow.services.password.get_settings", return_value=test_settings):
        return PasswordValidator()


@pytest.fixture
def session_service(test_settings):
    from authglow.services.session import SessionService

    with patch("authglow.services.session.get_settings", return_value=test_settings):
        return SessionService()


@pytest.fixture
def password_reset_service(test_settings):
    """Fixture for ``PasswordResetService``.

    VAPT-022 cleanup: must use ``yield`` (not ``return``) so the
    ``patch`` on ``authglow.services.password_reset.get_settings``
    stays active for the whole test. ``password_reset.py:47``
    imports ``get_settings`` at module level, so the function
    ``_reset_code_lookup_key`` binds to the local name. The
    ``_override_settings`` autouse fixture patches
    ``authglow.core.config.get_settings`` but does NOT reach
    the per-service local binding — without this yield-based
    patch, the test fails with ``found is None`` because the
    HMAC is computed with the production ``SECRET_KEY``.
    """
    from authglow.services.password_reset import PasswordResetService

    with patch("authglow.services.password_reset.get_settings", return_value=test_settings):
        yield PasswordResetService()


@pytest.fixture
def oauth_client_storage(test_settings):
    from authglow.core.cache import _reset_cache_registry
    from authglow.services.oauth_client import OAuth2ClientStorage

    _reset_cache_registry()
    with patch("authglow.services.oauth_client.get_settings", return_value=test_settings):
        with patch("authglow.services.password.get_settings", return_value=test_settings):
            return OAuth2ClientStorage()


@pytest.fixture
def oauth_consent_service(test_settings):
    from authglow.services.oauth_consent import OAuth2ConsentService

    with patch("authglow.services.oauth_consent.get_settings", return_value=test_settings):
        yield OAuth2ConsentService()


@pytest.fixture
def email_verification_service(test_settings):
    from authglow.services.email_verification import EmailVerificationService

    with patch("authglow.services.email_verification.get_settings", return_value=test_settings):
        with patch("authglow.services.email_verification.UserStorage"):
            svc = EmailVerificationService()
            svc.user_storage = MagicMock()
            yield svc


@pytest.fixture
def phone_verification_service(test_settings):
    from authglow.services.phone_verification import PhoneVerificationService

    with patch("authglow.services.phone_verification.get_settings", return_value=test_settings):
        with patch("authglow.services.phone_verification.UserStorage"):
            svc = PhoneVerificationService(settings=test_settings)
            svc.user_storage = MagicMock()
            yield svc


@pytest.fixture
def rbac_service(test_settings):
    from authglow.services.rbac import RBACService

    with patch("authglow.services.rbac.get_settings", return_value=test_settings):
        yield RBACService()


@pytest.fixture
def user_profile_service(test_settings):
    from authglow.services.user_profile import UserProfileService

    with patch("authglow.services.user_profile.get_settings", return_value=test_settings):
        with patch("authglow.services.user_profile.EmailVerificationService"):
            with patch("authglow.services.user_profile.SecurityNotificationService"):
                svc = UserProfileService()
                svc.user_storage = MagicMock()
                svc.email_service = MagicMock()
                svc.security_service = MagicMock()
                return svc


@pytest.fixture
def oidc_service():
    from authglow.services.oidc import OIDCService

    with patch("authglow.services.oidc.UserStorage"):
        return OIDCService()


@pytest.fixture
def security_notification_service(test_settings):
    from authglow.services.security_notifications import SecurityNotificationService

    with patch(
        "authglow.services.security_notifications.get_settings",
        return_value=test_settings,
    ):
        with patch("authglow.services.security_notifications.get_email_service") as mock:
            mock_email = MagicMock()
            mock.return_value = mock_email
            svc = SecurityNotificationService()
            return svc


@pytest.fixture(autouse=True)
def _ensure_event_loop(request):
    """Ensure an event loop exists for each sync test (Python 3.12+ compat).

    Creates a fresh loop per sync test function.  Async tests are skipped
    because pytest-asyncio manages their loops.
    """
    import asyncio
    import inspect

    if inspect.iscoroutinefunction(request.node.function):
        yield
        return

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    yield
    loop.close()


@pytest.fixture
def http_request():
    """A minimal real Starlette request for direct FastAPI handler tests.

    Handlers validate the ``request`` parameter type at call time, so a
    plain ``MagicMock`` raises before the body runs; slowapi expects a
    ``view_rate_limit`` state attribute when the middleware stack is
    bypassed. See "Testing Pitfalls" in the root ``AGENTS.md``.
    """
    from starlette.requests import Request

    request = Request({"type": "http", "method": "POST", "path": "/", "headers": []})
    request.state.view_rate_limit = None
    return request


@pytest.fixture
def cpu_pool_probe():
    """Async helper returning the thread name a CPU-pool job ran on.

    Canonical assertion for "this dispatch went to the dedicated
    ``core.executors`` pool" without touching wall-clock timing.
    """
    import threading

    from authglow.core.executors import run_cpu_bound

    async def _probe() -> str:
        thread = await run_cpu_bound(threading.current_thread)
        return thread.name

    return _probe


@pytest.fixture
async def postgres_database_url():
    """Yield a fresh temporary PostgreSQL database URL, dropped afterwards.

    Requires ``AUTHGLOW_TEST_DATABASE_URL`` pointing at a disposable PostgreSQL
    server/database whose user can create and drop databases (local: podman
    ``postgres:16``; CI: the postgres service container). The fixture skips
    when the variable is unset, so local file-backend runs need no database.
    Each test gets its own database name, making it safe under ``-n auto``.
    """
    base_url = os.environ.get("AUTHGLOW_TEST_DATABASE_URL", "").strip()
    if not base_url:
        pytest.skip("AUTHGLOW_TEST_DATABASE_URL not set (needs a disposable PostgreSQL server)")

    from sqlalchemy import text
    from sqlalchemy.engine import make_url
    from sqlalchemy.ext.asyncio import create_async_engine

    from authglow.repositories.postgres import db

    parsed = make_url(db.normalize_database_url(base_url))
    admin_url = parsed.set(database="postgres").render_as_string(hide_password=False)
    name = f"authglow_test_{uuid.uuid4().hex[:12]}"
    temp_url = parsed.set(database=name).render_as_string(hide_password=False)

    async def _admin_execute(statement: str) -> None:
        engine = create_async_engine(admin_url, isolation_level="AUTOCOMMIT")
        try:
            async with engine.connect() as connection:
                await connection.execute(text(statement))
        finally:
            await engine.dispose()

    await _admin_execute(f'CREATE DATABASE "{name}"')
    try:
        await db.shutdown_database()
        yield temp_url
    finally:
        await db.shutdown_database()
        await _admin_execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


def _upgrade_database_to_head(database_url: str) -> None:
    """Run ``alembic upgrade head`` synchronously (call via ``asyncio.to_thread``)."""
    from alembic import command
    from alembic.config import Config

    from authglow.repositories.postgres import db

    config = Config(str(db.backend_root() / "alembic.ini"))
    config.attributes["database_url"] = database_url
    command.upgrade(config, "head")


@pytest.fixture
async def postgres_migrated_database_url(postgres_database_url):
    """Like ``postgres_database_url`` but with Alembic upgraded to head first."""
    import asyncio

    await asyncio.to_thread(_upgrade_database_to_head, postgres_database_url)
    yield postgres_database_url
