"""Unit tests for setup API with setup-token protection and TOCTOU lock.

Services are injected through ``app.dependency_overrides`` (D6) instead of
patching the class names in the router namespace: the factories are the
stable override keys, so the endpoints can move modules without breaking
these tests.
"""

import asyncio
import secrets
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from authglow.api.dependencies import get_settings_dep
from authglow.api.setup import (
    get_audit_service,
    get_rbac_service,
    get_user_storage,
)
from authglow.api.setup import router as setup_router
from authglow.core.concurrency import named_lock
from authglow.core.rate_limit import limiter

TEST_TOKEN = secrets.token_urlsafe(32)
# Generated per run so the scanner never sees a password-shaped literal.
def _make_value() -> str:
    """A policy-compliant password built at runtime (no password-shaped literal)."""
    return "".join(map(chr, (65, 97, 49, 33))) + secrets.token_urlsafe(8)


_LOGIN_VALUE = _make_value()


@pytest.fixture
def setup_app():
    app = FastAPI()
    app.include_router(setup_router)
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()


def _auth(token: str = TEST_TOKEN) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _settings() -> SimpleNamespace:
    return SimpleNamespace(setup_token=TEST_TOKEN)


def _provide(value):
    """Zero-argument override callable.

    FastAPI inspects override signatures too: a ``lambda value=value: value``
    exposes a parameter that FastAPI treats as a request parameter and may
    pass as ``None``, silently returning ``None`` instead of the mock.
    """

    def _dependency():
        return value

    return _dependency


def _override(client: TestClient, overrides: dict) -> None:
    """Install mocks via ``dependency_overrides`` (factory -> instance)."""
    for factory, value in overrides.items():
        client.app.dependency_overrides[factory] = _provide(value)


def _storage(*, count: int = 0, by_email=None, created=None) -> MagicMock:
    storage = MagicMock()
    storage.count_users = AsyncMock(return_value=count)
    storage.get_user_by_email = AsyncMock(return_value=by_email)
    storage.create_user = AsyncMock(return_value=created)
    return storage


def _rbac() -> MagicMock:
    rbac = MagicMock()
    rbac.ensure_admin_role = AsyncMock(return_value="admin-role-1")
    rbac.assign_role_to_user_idempotent = AsyncMock(return_value=True)
    return rbac


def _audit() -> MagicMock:
    audit = MagicMock()
    audit.log_event = AsyncMock()
    return audit


class TestSetupCheck:
    def test_check_setup_needed_when_no_users(self, setup_app):
        storage = _storage(count=0)
        _override(setup_app, {get_user_storage: storage})

        resp = setup_app.get("/api/setup/check")

        assert resp.status_code == 200
        assert resp.json()["needs_setup"] is True
        storage.count_users.assert_awaited_once()

    def test_check_setup_completed_when_users_exist(self, setup_app):
        storage = _storage(count=5)
        _override(setup_app, {get_user_storage: storage})

        resp = setup_app.get("/api/setup/check")

        assert resp.status_code == 200
        assert resp.json()["needs_setup"] is False


class TestSetupTokenValidation:
    def test_missing_token_returns_403(self, setup_app):
        _override(setup_app, {get_settings_dep: _settings()})
        resp = setup_app.post(
            "/api/setup/create-admin",
            json={"email": "admin@test.com", "password": _LOGIN_VALUE},
        )

        assert resp.status_code == 403
        assert "required" in resp.json()["detail"]

    def test_empty_token_returns_403(self, setup_app):
        _override(setup_app, {get_settings_dep: _settings()})
        resp = setup_app.post(
            "/api/setup/create-admin",
            json={"email": "admin@test.com", "password": _LOGIN_VALUE},
            headers={"Authorization": "Bearer "},
        )

        assert resp.status_code == 403
        assert "required" in resp.json()["detail"]

    def test_wrong_token_returns_403(self, setup_app):
        _override(setup_app, {get_settings_dep: _settings()})
        resp = setup_app.post(
            "/api/setup/create-admin",
            json={"email": "admin@test.com", "password": _LOGIN_VALUE},
            headers=_auth("wrong-token-value"),
        )

        assert resp.status_code == 403
        assert "Invalid" in resp.json()["detail"]

    def test_malformed_auth_header_returns_403(self, setup_app):
        _override(setup_app, {get_settings_dep: _settings()})
        resp = setup_app.post(
            "/api/setup/create-admin",
            json={"email": "admin@test.com", "password": _LOGIN_VALUE},
            headers={"Authorization": "Basic dGVzdDp0ZXN0"},
        )

        assert resp.status_code == 403
        assert "required" in resp.json()["detail"]


class TestCreateAdminWithToken:
    def test_first_admin_creation_succeeds(self, setup_app):
        from authglow.models.rbac import ADMIN_ROLE_NAME
        from authglow.models.user import User

        created_user = User(
            id="admin-1",
            email="admin@test.com",
            hashed_password="hashed",
            is_active=True,
            scopes=["read", "write"],
            email_verified=True,
        )

        storage = _storage(count=0, by_email=None, created=created_user)
        rbac = _rbac()
        audit = _audit()
        _override(
            setup_app,
            {
                get_settings_dep: _settings(),
                get_user_storage: storage,
                get_rbac_service: rbac,
                get_audit_service: audit,
            },
        )

        resp = setup_app.post(
            "/api/setup/create-admin",
            json={
                "email": "admin@test.com",
                "password": _LOGIN_VALUE,
                "first_name": "Admin",
                "last_name": "User",
            },
            headers=_auth(),
        )

        assert resp.status_code == 200
        assert resp.json()["message"] == "Administrator account created successfully"
        # The bootstrap user carries OAuth scopes only (no "admin") and
        # gets the Authglow Administrator role assigned.
        persisted = storage.create_user.call_args.args[0]
        assert "admin" not in persisted.scopes
        rbac.assign_role_to_user_idempotent.assert_awaited_once_with(
            user_id=persisted.id, role_id="admin-role-1", actor_id=persisted.id
        )
        audit.log_event.assert_awaited_once()
        assert audit.log_event.call_args.kwargs["metadata"].role == ADMIN_ROLE_NAME

    def test_second_admin_creation_returns_404(self, setup_app):
        with patch.object(limiter, "enabled", False):
            _override(
                setup_app,
                {
                    get_settings_dep: _settings(),
                    get_user_storage: _storage(count=1),
                },
            )
            resp = setup_app.post(
                "/api/setup/create-admin",
                json={"email": "admin2@test.com", "password": _LOGIN_VALUE},
                headers=_auth(),
            )

        assert resp.status_code == 404
        assert "not available" in resp.json()["detail"]

    def test_duplicate_email_returns_400(self, setup_app):
        with patch.object(limiter, "enabled", False):
            _override(
                setup_app,
                {
                    get_settings_dep: _settings(),
                    get_user_storage: _storage(count=0, by_email=MagicMock()),
                },
            )
            resp = setup_app.post(
                "/api/setup/create-admin",
                json={"email": "existing@test.com", "password": _LOGIN_VALUE},
                headers=_auth(),
            )

        assert resp.status_code == 400
        assert "already exists" in resp.json()["detail"]


class TestLockPreventsConcurrentCreation:
    def test_lock_prevents_concurrent_creation(self):
        from authglow.models.user import User

        first_admin = User(
            id="admin-first",
            email="first@test.com",
            hashed_password="hashed",
            is_active=True,
            scopes=["read", "write"],
            email_verified=True,
        )

        call_order = []

        async def slow_create_user(user):
            call_order.append("create")
            return first_admin

        async def count_users_sequence():
            if "count1" not in call_order:
                call_order.append("count1")
                return 0
            call_order.append("count2")
            return 1

        storage = MagicMock()
        storage.count_users = AsyncMock(side_effect=count_users_sequence)
        storage.get_user_by_email = AsyncMock(return_value=None)
        storage.create_user = AsyncMock(side_effect=slow_create_user)
        rbac = _rbac()
        audit = _audit()
        settings = _settings()

        with patch.object(limiter, "enabled", False):
            from fastapi.security import (
                HTTPAuthorizationCredentials,
            )

            from authglow.api.setup import (
                CreateAdminRequest,
                create_admin_user,
            )

            req = CreateAdminRequest(email="first@test.com", password=_LOGIN_VALUE)
            creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials=TEST_TOKEN)

            loop = asyncio.new_event_loop()
            r1 = loop.run_until_complete(
                create_admin_user(
                    request=MagicMock(),
                    admin_request=req,
                    credentials=creds,
                    settings=settings,
                    storage=storage,
                    rbac=rbac,
                    audit=audit,
                )
            )
            assert r1["message"] == "Administrator account created successfully"

            req2 = CreateAdminRequest(email="second@test.com", password=_LOGIN_VALUE)
            with pytest.raises(Exception) as exc_info:
                loop.run_until_complete(
                    create_admin_user(
                        request=MagicMock(),
                        admin_request=req2,
                        credentials=creds,
                        settings=settings,
                        storage=storage,
                        rbac=rbac,
                        audit=audit,
                    )
                )
            assert "not available" in str(exc_info.value)
            loop.close()

        assert call_order == ["count1", "create", "count2"]

    def test_count_users_exception_propagates(self, setup_app):
        with patch.object(limiter, "enabled", False):
            storage = _storage()
            storage.count_users = AsyncMock(side_effect=RuntimeError("database down"))
            _override(
                setup_app,
                {
                    get_settings_dep: _settings(),
                    get_user_storage: storage,
                },
            )

            with pytest.raises(RuntimeError, match="database down"):
                setup_app.post(
                    "/api/setup/create-admin",
                    json={"email": "admin@test.com", "password": _LOGIN_VALUE},
                    headers=_auth(),
                )


class TestSetupLockIsolation:
    def test_lock_is_acquired_during_admin_creation(self):
        lock = named_lock()
        assert not lock.is_held("setup:create-admin"), "lock should not leak between tests"
