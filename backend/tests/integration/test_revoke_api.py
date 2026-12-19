"""Integration tests for the Token Revocation endpoint (RFC 7009)
and access token blacklist."""

import time
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from authglow.services.auth.token_blacklist import _reset_token_blacklist


@pytest.fixture(autouse=True)
def _clean_blacklist():
    """Reset the token blacklist before each test."""
    _reset_token_blacklist()
    yield
    _reset_token_blacklist()


@pytest.fixture
def _revoke_app():
    """Create a fresh FastAPI app with dependency overrides for each test."""
    from fastapi import FastAPI

    from authglow.api.oauth2_advanced import (
        get_audit_service,
        get_jwt_service,
        get_oauth2_service,
        get_refresh_token_service,
        router,
    )

    app = FastAPI()
    app.include_router(router)
    from authglow.api.oauth_errors import register_oauth2_error_handler

    register_oauth2_error_handler(app)

    mock_rt_svc = MagicMock()
    mock_rt_svc.get_refresh_token = AsyncMock(return_value=None)
    mock_rt_svc.revoke_token = AsyncMock(return_value=True)

    mock_jwt_svc = MagicMock()
    mock_jwt_svc.decode_token = AsyncMock(return_value=None)

    mock_oauth2_svc = MagicMock()
    mock_oauth2_svc.verify_client = AsyncMock(return_value=True)

    mock_audit = MagicMock()
    mock_audit.log_event = AsyncMock()

    app.dependency_overrides[get_refresh_token_service] = lambda: mock_rt_svc
    app.dependency_overrides[get_jwt_service] = lambda: mock_jwt_svc
    app.dependency_overrides[get_oauth2_service] = lambda: mock_oauth2_svc
    app.dependency_overrides[get_audit_service] = lambda: mock_audit

    client = TestClient(app)

    # Attach mocks to the client for assertions in tests
    client._mock_rt_svc = mock_rt_svc
    client._mock_jwt_svc = mock_jwt_svc
    client._mock_oauth2_svc = mock_oauth2_svc
    client._mock_audit = mock_audit

    return client


def _make_refresh_token(token_id="rt-revoke-001", user_id="user-1", client_id="test-client"):
    from datetime import timedelta

    from authglow.core.datetime import utcnow
    from authglow.models.refresh_token import RefreshToken

    return RefreshToken(
        token_id=token_id,
        user_id=user_id,
        client_id=client_id,
        scopes=["openid", "profile"],
        expires_at=utcnow() + timedelta(days=30),
    )


class TestRevokeEndpoint:
    """POST /oauth2/revoke per RFC 7009."""

    def test_revoke_refresh_token_success(self, _revoke_app):
        mock_rt = _make_refresh_token()
        _revoke_app._mock_rt_svc.get_refresh_token = AsyncMock(return_value=mock_rt)
        _revoke_app._mock_rt_svc.revoke_token = AsyncMock(return_value=True)

        response = _revoke_app.post(
            "/oauth2/revoke",
            data={
                "token": "refresh-token-value",
                "token_type_hint": "refresh_token",
                "client_id": "test-client",
                "client_secret": "test-secret",
            },
        )

        assert response.status_code == 200
        assert response.json() == {}
        _revoke_app._mock_rt_svc.get_refresh_token.assert_awaited_once_with("refresh-token-value")
        _revoke_app._mock_rt_svc.revoke_token.assert_awaited_once()
        _revoke_app._mock_audit.log_event.assert_awaited_once()

    def test_revoke_refresh_token_auto_detect(self, _revoke_app):
        mock_rt = _make_refresh_token()
        _revoke_app._mock_rt_svc.get_refresh_token = AsyncMock(return_value=mock_rt)
        _revoke_app._mock_rt_svc.revoke_token = AsyncMock(return_value=True)

        response = _revoke_app.post(
            "/oauth2/revoke",
            data={
                "token": "refresh-token-value",
                "client_id": "test-client",
                "client_secret": "test-secret",
            },
        )

        assert response.status_code == 200
        assert response.json() == {}
        _revoke_app._mock_rt_svc.get_refresh_token.assert_awaited_once_with("refresh-token-value")
        _revoke_app._mock_rt_svc.revoke_token.assert_awaited_once()
        _revoke_app._mock_audit.log_event.assert_awaited_once()

    async def test_revoke_access_token(self, _revoke_app):
        from datetime import timedelta

        from authglow.core.datetime import utcnow
        from authglow.models.token import TokenData
        from authglow.services.auth.token_blacklist import token_blacklist

        future = utcnow() + timedelta(minutes=30)
        mock_token_data = TokenData(
            sub="user-1",
            email="user-1@example.com",
            scopes=["openid", "profile"],
            exp=future,
            iat=utcnow(),
            jti="test-jti-revoke-001",
            aud="test-client",
        )
        _revoke_app._mock_jwt_svc.decode_token = AsyncMock(return_value=mock_token_data)

        response = _revoke_app.post(
            "/oauth2/revoke",
            data={
                "token": "access-token-value",
                "token_type_hint": "access_token",
                "client_id": "test-client",
                "client_secret": "test-secret",
            },
        )

        assert response.status_code == 200
        assert response.json() == {}
        _revoke_app._mock_jwt_svc.decode_token.assert_called_once_with("access-token-value")
        _revoke_app._mock_audit.log_event.assert_awaited_once()
        assert await token_blacklist().is_revoked("test-jti-revoke-001")

    def test_revoke_access_token_without_jti_skipped(self, _revoke_app):
        from datetime import timedelta

        from authglow.core.datetime import utcnow
        from authglow.models.token import TokenData

        future = utcnow() + timedelta(minutes=30)
        mock_token_data = TokenData(
            sub="user-1",
            email="user-1@example.com",
            scopes=["openid", "profile"],
            exp=future,
            iat=utcnow(),
            jti=None,
        )
        _revoke_app._mock_jwt_svc.decode_token = AsyncMock(return_value=mock_token_data)

        response = _revoke_app.post(
            "/oauth2/revoke",
            data={
                "token": "legacy-access-token",
                "token_type_hint": "access_token",
                "client_id": "test-client",
                "client_secret": "test-secret",
            },
        )

        assert response.status_code == 200
        assert response.json() == {}

    async def test_revoke_cross_client_access_token_noop(self, _revoke_app):
        """A client MUST NOT revoke an access token whose aud is another client."""
        from datetime import timedelta

        from authglow.core.datetime import utcnow
        from authglow.models.token import TokenData
        from authglow.services.auth.token_blacklist import token_blacklist

        future = utcnow() + timedelta(minutes=30)
        mock_token_data = TokenData(
            sub="user-1",
            email="user-1@example.com",
            scopes=["openid"],
            exp=future,
            iat=utcnow(),
            jti="cross-client-at-jti",
            aud="victim-client",
        )
        _revoke_app._mock_jwt_svc.decode_token = AsyncMock(return_value=mock_token_data)

        response = _revoke_app.post(
            "/oauth2/revoke",
            data={
                "token": "victim-access-token",
                "token_type_hint": "access_token",
                "client_id": "test-client",
                "client_secret": "test-secret",
            },
        )

        assert response.status_code == 200
        assert response.json() == {}
        assert not await token_blacklist().is_revoked("cross-client-at-jti")

    def test_revoke_with_client_credentials(self, _revoke_app):
        mock_rt = _make_refresh_token()
        _revoke_app._mock_rt_svc.get_refresh_token = AsyncMock(return_value=mock_rt)
        _revoke_app._mock_rt_svc.revoke_token = AsyncMock(return_value=True)

        response = _revoke_app.post(
            "/oauth2/revoke",
            data={
                "token": "refresh-token-value",
                "client_id": "test-client",
                "client_secret": "test-secret",
            },
        )

        assert response.status_code == 200
        _revoke_app._mock_oauth2_svc.verify_client.assert_awaited_once_with(
            "test-client", "test-secret", auth_method="client_secret_post"
        )
        _revoke_app._mock_rt_svc.get_refresh_token.assert_awaited_once()

    def test_revoke_with_invalid_client_returns_401(self, _revoke_app):
        """RFC 7009 §2.1: bad client credentials → RFC 6749 §5.2 invalid_client."""
        mock_rt = _make_refresh_token()
        _revoke_app._mock_rt_svc.get_refresh_token = AsyncMock(return_value=mock_rt)
        _revoke_app._mock_oauth2_svc.verify_client = AsyncMock(return_value=False)

        response = _revoke_app.post(
            "/oauth2/revoke",
            data={
                "token": "some-token",
                "client_id": "invalid-client",
                "client_secret": "invalid-secret",
            },
        )

        assert response.status_code == 401
        body = response.json()
        assert body["error"] == "invalid_client"
        _revoke_app._mock_oauth2_svc.verify_client.assert_awaited_once_with(
            "invalid-client", "invalid-secret", auth_method="client_secret_post"
        )
        _revoke_app._mock_rt_svc.get_refresh_token.assert_not_awaited()

    def test_revoke_unknown_token_returns_200(self, _revoke_app):
        mock_rt = _make_refresh_token(client_id="unknown-client")
        _revoke_app._mock_rt_svc.get_refresh_token = AsyncMock(return_value=mock_rt)
        _revoke_app._mock_rt_svc.revoke_token = AsyncMock(return_value=True)

        response = _revoke_app.post(
            "/oauth2/revoke",
            data={
                "token": "nonexistent-token",
                "client_id": "unknown-client",
                "client_secret": "test-secret",
            },
        )

        assert response.status_code == 200
        assert response.json() == {}

    def test_revoke_missing_token_returns_422(self, _revoke_app):
        response = _revoke_app.post("/oauth2/revoke", data={})
        assert response.status_code == 422

    def test_revoke_without_credentials_returns_401(self, _revoke_app):
        """RFC 7009 §2.1: missing client credentials → invalid_client (401)."""
        mock_rt = _make_refresh_token()
        _revoke_app._mock_rt_svc.get_refresh_token = AsyncMock(return_value=mock_rt)
        _revoke_app._mock_rt_svc.revoke_token = AsyncMock(return_value=True)

        response = _revoke_app.post(
            "/oauth2/revoke",
            data={"token": "refresh-token-value"},
        )

        assert response.status_code == 401
        assert response.json()["error"] == "invalid_client"
        _revoke_app._mock_rt_svc.get_refresh_token.assert_not_awaited()
        _revoke_app._mock_rt_svc.revoke_token.assert_not_awaited()

    def test_revoke_cross_client_token_noops(self, _revoke_app):
        mock_rt = _make_refresh_token(client_id="other-client")
        _revoke_app._mock_rt_svc.get_refresh_token = AsyncMock(return_value=mock_rt)
        _revoke_app._mock_rt_svc.revoke_token = AsyncMock(return_value=True)

        response = _revoke_app.post(
            "/oauth2/revoke",
            data={
                "token": "cross-client-token",
                "client_id": "test-client",
                "client_secret": "test-secret",
            },
        )

        assert response.status_code == 200
        assert response.json() == {}
        _revoke_app._mock_rt_svc.get_refresh_token.assert_awaited_once()
        _revoke_app._mock_rt_svc.revoke_token.assert_not_awaited()

    def test_revoke_with_basic_auth(self, _revoke_app):
        mock_rt = _make_refresh_token()
        _revoke_app._mock_rt_svc.get_refresh_token = AsyncMock(return_value=mock_rt)
        _revoke_app._mock_rt_svc.revoke_token = AsyncMock(return_value=True)

        import base64

        auth_value = base64.b64encode(b"test-client:test-secret").decode("ascii")
        response = _revoke_app.post(
            "/oauth2/revoke",
            data={
                "token": "refresh-token-value",
                "token_type_hint": "refresh_token",
            },
            headers={"Authorization": f"Basic {auth_value}"},
        )

        assert response.status_code == 200
        _revoke_app._mock_oauth2_svc.verify_client.assert_awaited_once_with(
            "test-client", "test-secret", auth_method="client_secret_basic"
        )
        _revoke_app._mock_rt_svc.get_refresh_token.assert_awaited_once()
        _revoke_app._mock_rt_svc.revoke_token.assert_awaited_once()


class TestTokenBlacklist:
    """Regression tests for the access token blacklist."""

    async def test_revoked_token_is_rejected_on_decode(self, test_settings):
        """After revocation, the same jti must return None from decode_token."""
        from authglow.services.auth.token_blacklist import (
            _reset_token_blacklist,
            token_blacklist,
        )
        from authglow.services.jwt import JWTService

        _reset_token_blacklist()

        with patch("authglow.services.jwt.get_settings", return_value=test_settings):
            svc = await JWTService.new()

        token = svc.create_access_token(
            user_id="user-revoke", email="revoke@test.com", scopes=["read"]
        )
        decoded = await svc.decode_token(token)
        assert decoded is not None
        assert decoded.jti is not None

        await token_blacklist().revoke(decoded.jti, decoded.exp.timestamp())
        assert await token_blacklist().is_revoked(decoded.jti)

        assert await svc.decode_token(token) is None

    def test_non_revoked_token_still_works(self, test_settings):
        """Non-revoked tokens must still decode successfully."""
        import asyncio

        from authglow.services.auth.token_blacklist import _reset_token_blacklist
        from authglow.services.jwt import JWTService

        _reset_token_blacklist()

        with patch("authglow.services.jwt.get_settings", return_value=test_settings):
            svc = asyncio.run(JWTService.new())

        token = svc.create_access_token(user_id="user-ok", email="ok@test.com", scopes=["read"])
        decoded = asyncio.run(svc.decode_token(token))
        assert decoded is not None
        assert decoded.jti is not None

    async def test_revoke_expired_token_silently_ignored(self):
        """Revoking a token with past expiry is a no-op."""
        from authglow.services.auth.token_blacklist import (
            _reset_token_blacklist,
            token_blacklist,
        )

        _reset_token_blacklist()
        bl = token_blacklist()
        await bl.revoke("expired-jti", time.time() - 3600)
        assert not await bl.is_revoked("expired-jti")

    async def test_introspect_revoked_token_returns_inactive(self):
        """Introspection must return active=false for revoked tokens."""
        from datetime import timedelta

        from fastapi import FastAPI

        from authglow.api.oauth2_advanced import (
            get_jwt_service,
            get_oauth2_service,
            get_refresh_token_service,
            get_user_storage,
            router,
        )
        from authglow.core.datetime import utcnow
        from authglow.models.token import TokenData
        from authglow.services.auth.token_blacklist import (
            _reset_token_blacklist,
            token_blacklist,
        )

        _reset_token_blacklist()

        app = FastAPI()
        app.include_router(router)
        from authglow.api.oauth_errors import register_oauth2_error_handler

        register_oauth2_error_handler(app)

        future = utcnow() + timedelta(minutes=30)
        mock_token_data = TokenData(
            sub="user-1",
            email="u@x.com",
            scopes=["read"],
            # aud-bearing: the caller below is the token's audience.
            # (Without aud the F2 audience restriction would answer
            # {"active": false} before the blacklist is even reached.)
            aud="valid-client",
            exp=future,
            iat=utcnow(),
            jti="introspect-jti-revoked",
        )

        mock_rt_svc = MagicMock()
        mock_rt_svc.get_refresh_token = AsyncMock(return_value=None)
        mock_jwt_svc = MagicMock()
        mock_jwt_svc.decode_token = AsyncMock(return_value=mock_token_data)
        mock_oauth2_svc = MagicMock()
        mock_oauth2_svc.verify_client = AsyncMock(return_value=True)
        mock_user_svc = MagicMock()
        mock_user_svc.get_user = AsyncMock(return_value=None)

        app.dependency_overrides[get_refresh_token_service] = lambda: mock_rt_svc
        app.dependency_overrides[get_jwt_service] = lambda: mock_jwt_svc
        app.dependency_overrides[get_oauth2_service] = lambda: mock_oauth2_svc
        app.dependency_overrides[get_user_storage] = lambda: mock_user_svc

        client = TestClient(app)

        # Before revocation: active=true
        resp = client.post(
            "/oauth2/introspect",
            data={"token": "test-token", "token_type_hint": "access_token"},
            auth=("valid-client", "valid-secret"),
        )
        assert resp.json()["active"] is True

        # Revoke
        await token_blacklist().revoke("introspect-jti-revoked", mock_token_data.exp.timestamp())

        # After revocation: active=false
        resp = client.post(
            "/oauth2/introspect",
            data={"token": "test-token", "token_type_hint": "access_token"},
            auth=("valid-client", "valid-secret"),
        )
        assert resp.json()["active"] is False

    async def test_http_revoke_refresh_token_jti(self, test_settings):
        """POST /oauth2/revoke with a JWT refresh token must blacklist its jti."""
        from unittest.mock import AsyncMock, MagicMock

        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        from authglow.services.auth.token_blacklist import (
            _reset_token_blacklist,
            token_blacklist,
        )
        from authglow.services.jwt import JWTService

        _reset_token_blacklist()

        with patch("authglow.services.jwt.get_settings", return_value=test_settings):
            real_jwt_svc = await JWTService.new()

        real_token = real_jwt_svc.create_refresh_token(
            user_id="u-revoke-rt", email="rt-jti@test.com", scopes=["read"]
        )
        decoded = await real_jwt_svc.decode_token(real_token)
        assert decoded is not None
        assert decoded.jti is not None

        from authglow.api.oauth2_advanced import (
            get_audit_service,
            get_jwt_service,
            get_oauth2_service,
            get_refresh_token_service,
            router,
        )
        from authglow.core.config import get_settings

        app = FastAPI()
        app.include_router(router)
        from authglow.api.oauth_errors import register_oauth2_error_handler

        register_oauth2_error_handler(app)

        mock_rt_svc = MagicMock()
        mock_rt_svc.get_refresh_token = AsyncMock(return_value=None)
        mock_oauth2_svc = MagicMock()
        mock_oauth2_svc.verify_client = AsyncMock(return_value=True)
        mock_audit = MagicMock()
        mock_audit.log_event = AsyncMock()

        app.dependency_overrides[get_refresh_token_service] = lambda: mock_rt_svc
        app.dependency_overrides[get_jwt_service] = lambda: real_jwt_svc
        app.dependency_overrides[get_oauth2_service] = lambda: mock_oauth2_svc
        app.dependency_overrides[get_audit_service] = lambda: mock_audit

        client = TestClient(app)

        resp = client.post(
            "/oauth2/revoke",
            data={"token": real_token, "token_type_hint": "access_token"},
            # Legacy internal tokens (no ``aud``) may only be revoked by
            # the configured first-party client.
            auth=(get_settings().oauth2_client_id, "unused-mock"),
        )

        assert resp.status_code == 200
        assert await token_blacklist().is_revoked(decoded.jti)

    async def test_http_revoke_mfa_session_token_jti(self, test_settings):
        """POST /oauth2/revoke with an MFA session JWT must blacklist its jti."""
        from unittest.mock import AsyncMock, MagicMock

        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        from authglow.services.auth.token_blacklist import (
            _reset_token_blacklist,
            token_blacklist,
        )
        from authglow.services.jwt import JWTService

        _reset_token_blacklist()

        with patch("authglow.services.jwt.get_settings", return_value=test_settings):
            real_jwt_svc = await JWTService.new()

        real_token = real_jwt_svc.create_mfa_session_token(
            user_id="u-revoke-mfa", email="mfa-jti@test.com"
        )
        decoded = await real_jwt_svc.decode_token(real_token)
        assert decoded is not None
        assert decoded.jti is not None

        from authglow.api.oauth2_advanced import (
            get_audit_service,
            get_jwt_service,
            get_oauth2_service,
            get_refresh_token_service,
            router,
        )
        from authglow.core.config import get_settings

        app = FastAPI()
        app.include_router(router)
        from authglow.api.oauth_errors import register_oauth2_error_handler

        register_oauth2_error_handler(app)

        mock_rt_svc = MagicMock()
        mock_rt_svc.get_refresh_token = AsyncMock(return_value=None)
        mock_oauth2_svc = MagicMock()
        mock_oauth2_svc.verify_client = AsyncMock(return_value=True)
        mock_audit = MagicMock()
        mock_audit.log_event = AsyncMock()

        app.dependency_overrides[get_refresh_token_service] = lambda: mock_rt_svc
        app.dependency_overrides[get_jwt_service] = lambda: real_jwt_svc
        app.dependency_overrides[get_oauth2_service] = lambda: mock_oauth2_svc
        app.dependency_overrides[get_audit_service] = lambda: mock_audit

        client = TestClient(app)

        resp = client.post(
            "/oauth2/revoke",
            data={"token": real_token, "token_type_hint": "access_token"},
            # Legacy internal tokens (no ``aud``) may only be revoked by
            # the configured first-party client.
            auth=(get_settings().oauth2_client_id, "unused-mock"),
        )

        assert resp.status_code == 200
        assert await token_blacklist().is_revoked(decoded.jti)


class TestIntrospectAudienceRestriction:
    """F2 / RFC 7662 §2.2: introspection applies the same audience
    binding as revocation — aud-bearing tokens only to their audience,
    aud-less tokens only to the configured first-party client — and
    answers unauthorized introspections with ``{"active": false}``
    instead of an error (the response must not reveal *why* a token
    is inactive).
    """

    def _build_app(self, *, token_data=None, refresh_token=None):
        from fastapi import FastAPI

        from authglow.api.oauth2_advanced import (
            get_jwt_service,
            get_oauth2_service,
            get_refresh_token_service,
            get_user_storage,
            router,
        )
        from authglow.api.oauth_errors import register_oauth2_error_handler

        _reset_token_blacklist()

        if token_data is None and refresh_token is None:
            token_data = self._token_data()

        app = FastAPI()
        app.include_router(router)
        register_oauth2_error_handler(app)

        mock_rt_svc = MagicMock()
        mock_rt_svc.get_refresh_token = AsyncMock(return_value=refresh_token)
        mock_jwt_svc = MagicMock()
        mock_jwt_svc.decode_token = AsyncMock(return_value=token_data)
        mock_oauth2_svc = MagicMock()
        mock_oauth2_svc.verify_client = AsyncMock(return_value=True)
        mock_user_svc = MagicMock()
        mock_user_svc.get_user = AsyncMock(return_value=None)

        app.dependency_overrides[get_refresh_token_service] = lambda: mock_rt_svc
        app.dependency_overrides[get_jwt_service] = lambda: mock_jwt_svc
        app.dependency_overrides[get_oauth2_service] = lambda: mock_oauth2_svc
        app.dependency_overrides[get_user_storage] = lambda: mock_user_svc

        return TestClient(app)

    @staticmethod
    def _token_data(aud=None):
        from datetime import timedelta

        from authglow.core.datetime import utcnow
        from authglow.models.token import TokenData

        return TokenData(
            sub="user-1",
            email="u@x.com",
            scopes=["read"],
            aud=aud,
            exp=utcnow() + timedelta(minutes=30),
            iat=utcnow(),
            jti="introspect-aud-jti",
        )

    @staticmethod
    def _refresh_token(client_id):
        from datetime import timedelta

        from authglow.core.datetime import utcnow

        rt = MagicMock()
        rt.client_id = client_id
        rt.user_id = "user-1"
        rt.scopes = ["read"]
        rt.revoked = False
        rt.used = False
        rt.expires_at = utcnow() + timedelta(minutes=30)
        rt.created_at = utcnow()
        # Audit metadata reads this — must be a real string.
        rt.token_id = "introspect-rt-1"
        return rt

    def test_aud_less_token_rejected_for_third_party_client(self):
        """aud-less token + third-party caller → {"active": false} (F2)."""
        client = self._build_app(token_data=self._token_data(aud=None))

        resp = client.post(
            "/oauth2/introspect",
            data={"token": "t", "token_type_hint": "access_token"},
            auth=("some-third-party-client", "secret"),
        )

        assert resp.status_code == 200
        assert resp.json() == {"active": False}

    def test_aud_less_token_allowed_for_first_party_client(self):
        """aud-less token + configured first-party caller → active."""
        from authglow.core.config import get_settings

        client = self._build_app(token_data=self._token_data(aud=None))

        resp = client.post(
            "/oauth2/introspect",
            data={"token": "t", "token_type_hint": "access_token"},
            auth=(get_settings().oauth2_client_id, "secret"),
        )

        body = resp.json()
        assert body["active"] is True
        assert body["sub"] == "user-1"

    def test_aud_bearing_token_allows_audience_client(self):
        """aud-bearing token + its audience → active (regression)."""
        client = self._build_app(token_data=self._token_data(aud="client-a"))

        resp = client.post(
            "/oauth2/introspect",
            data={"token": "t", "token_type_hint": "access_token"},
            auth=("client-a", "secret"),
        )

        assert resp.json()["active"] is True

    def test_aud_bearing_token_rejected_for_other_client(self):
        """aud-bearing token + non-audience caller → {"active": false}."""
        client = self._build_app(token_data=self._token_data(aud="client-a"))

        resp = client.post(
            "/oauth2/introspect",
            data={"token": "t", "token_type_hint": "access_token"},
            auth=("client-b", "secret"),
        )

        assert resp.json() == {"active": False}

    def test_refresh_token_rejected_for_other_client(self):
        """Refresh token owned by client-a + caller client-b → {"active": false}."""
        client = self._build_app(refresh_token=self._refresh_token("client-a"))

        resp = client.post(
            "/oauth2/introspect",
            data={"token": "rt", "token_type_hint": "refresh_token"},
            auth=("client-b", "secret"),
        )

        assert resp.status_code == 200
        assert resp.json() == {"active": False}

    def test_refresh_token_allows_owning_client(self):
        """Refresh token + its owning client → full metadata."""
        client = self._build_app(refresh_token=self._refresh_token("client-a"))

        resp = client.post(
            "/oauth2/introspect",
            data={"token": "rt", "token_type_hint": "refresh_token"},
            auth=("client-a", "secret"),
        )

        body = resp.json()
        assert body["active"] is True
        assert body["client_id"] == "client-a"
        assert body["sub"] == "user-1"
        assert body["scope"] == "read"
