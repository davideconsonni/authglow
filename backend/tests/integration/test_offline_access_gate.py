"""Integration tests for the OIDC Core §11 ``offline_access`` gate.

Refresh tokens on the ``authorization_code`` grant are issued only
when the granted scopes include ``offline_access``; clients without
it receive an access-token-only response (no error). The device_code
branch is covered in ``test_device_flow.py``.
"""

import base64
import hashlib
from unittest.mock import AsyncMock, MagicMock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from authglow.api.admin_services import get_refresh_token_service
from authglow.api.dependencies import get_claim_policy_service
from authglow.models.token import Token

_VERIFIER = "a" * 43
_CHALLENGE = (
    base64.urlsafe_b64encode(hashlib.sha256(_VERIFIER.encode()).digest()).decode().rstrip("=")
)


def _build_code_app(code_scope: str):
    """App with the token endpoint; the ``authorization_code`` happy
    path is stubbed up to the refresh-token issuance point. The granted
    scopes are what ``auth_code.scope`` carries (``process_scopes`` is
    a passthrough mock)."""
    from authglow.api.auth import router as auth_router
    from authglow.api.oauth_errors import register_oauth2_error_handler
    from authglow.api.oauth_shared import get_oauth2_service, get_user_storage
    from authglow.core.jwt_singleton import get_jwt_service

    client = MagicMock()
    client.is_confidential = False
    client.is_active = True
    client.dpop_bound = False

    auth_code = MagicMock()
    auth_code.client_id = "c1"
    auth_code.user_id = "user-1"
    auth_code.redirect_uri = "https://example.com/cb"
    auth_code.scope = code_scope
    auth_code.code_challenge = _CHALLENGE
    auth_code.code_challenge_method = "S256"
    # Audit metadata reads these — they must be real values, otherwise
    # pydantic (AuthorizationCodeMetadata) rejects the MagicMock attrs.
    auth_code.code = "auth-code-1"
    auth_code.nonce = ""
    auth_code.acr = ""
    auth_code.amr = []

    user = MagicMock(id="user-1", email="u@x.com", is_active=True)
    user.last_login = None
    # OA-203: the token endpoint rejects granted-but-not-held scopes with
    # ``invalid_scope`` — the mocked user must actually hold ``read``.
    user.scopes = ["read"]

    oauth2_service = MagicMock()
    oauth2_service.verify_grant_type = AsyncMock(return_value=True)
    oauth2_service.verify_client = AsyncMock(return_value=True)
    oauth2_service.get_authorization_code = AsyncMock(return_value=auth_code)
    oauth2_service.mark_code_as_used = AsyncMock()
    oauth2_service.record_issued_access_token = AsyncMock()
    oauth2_service.process_scopes = AsyncMock(side_effect=lambda cid, scopes: list(scopes))
    oauth2_service.client_storage.get_client = AsyncMock(return_value=client)

    storage = MagicMock()
    storage.get_user = AsyncMock(return_value=user)
    # Concurrent-session enforcement (authorize flow) must be awaitable.
    storage.check_and_enforce_concurrent_sessions = AsyncMock()

    jwt_svc = MagicMock()
    jwt_svc.create_token_response = MagicMock(
        return_value=Token(access_token="at-fake", token_type="Bearer", expires_in=300)
    )
    # Audit metadata reads decode_token(...).jti — must be a real string.
    from datetime import timedelta as _td

    from authglow.core.datetime import utcnow as _utcnow
    from authglow.models.token import TokenData as _TokenData

    jwt_svc.decode_token = AsyncMock(
        return_value=_TokenData(
            sub="user-1",
            email="u@x.com",
            scopes=["read"],
            token_type="access",
            exp=_utcnow() + _td(minutes=30),
            iat=_utcnow(),
            jti="offline-gate-jti",
        )
    )

    app = FastAPI()
    register_oauth2_error_handler(app)
    app.include_router(auth_router)
    app.dependency_overrides[get_oauth2_service] = lambda: oauth2_service
    app.dependency_overrides[get_user_storage] = lambda: storage
    app.dependency_overrides[get_jwt_service] = lambda: jwt_svc
    return app


def _code_request() -> dict:
    # The mocked client is public: no secret is sent (a public client
    # presenting one is rejected before the offline_access gate runs).
    return {
        "grant_type": "authorization_code",
        "client_id": "c1",
        "redirect_uri": "https://example.com/cb",
        "code": "auth-code-1",
        "code_verifier": _VERIFIER,
    }


def _post_token(app, *, with_refresh_svc=True):
    rt_svc = MagicMock()
    rt_svc.create_refresh_token = AsyncMock(return_value=MagicMock(token="rt-opaque"))

    claim_policy = MagicMock()
    claim_policy.build_claims = AsyncMock(return_value={})

    app.dependency_overrides[get_refresh_token_service] = lambda: rt_svc
    app.dependency_overrides[get_claim_policy_service] = lambda: claim_policy
    res = TestClient(app).post("/oauth2/token", data=_code_request())

    return res, rt_svc


class TestOfflineAccessGateAuthorizationCode:
    """OIDC Core §11: refresh tokens are gated on ``offline_access``."""

    def test_offline_access_granted_issues_refresh_token(self):
        app = _build_code_app(code_scope="read offline_access")

        res, rt_svc = _post_token(app)

        assert res.status_code == 200, res.text
        body = res.json()
        assert body["access_token"] == "at-fake"
        assert body["refresh_token"] == "rt-opaque"
        rt_svc.create_refresh_token.assert_awaited_once()

    def test_without_offline_access_access_token_only(self):
        app = _build_code_app(code_scope="read")

        res, rt_svc = _post_token(app)

        assert res.status_code == 200, res.text
        body = res.json()
        assert body["access_token"] == "at-fake"
        # No refresh token/id_token issued — and no error, per OIDC §11.
        # RFC 6749 §5.1: absent optional fields are omitted, not null.
        assert body.get("refresh_token") is None
        assert body.get("id_token") is None
        rt_svc.create_refresh_token.assert_not_awaited()
