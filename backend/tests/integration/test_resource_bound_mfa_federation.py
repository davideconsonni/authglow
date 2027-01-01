"""Bound resource propagation through MFA and federated login (issue #143)."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import secrets
from contextlib import ExitStack
from unittest.mock import AsyncMock, MagicMock, patch
from urllib.parse import parse_qs, urlencode, urlparse

import jwt as pyjwt
import pyotp
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from authglow.api.dependencies import (
    get_audit_service,
    get_client_storage,
    get_claim_policy_service,
    get_mfa_service,
    get_oauth2_client_storage,
    get_oauth2_consent_service,
    get_oauth2_service,
    get_session_service,
    get_user_storage,
)
from authglow.api.oauth_errors import register_oauth2_error_handler
from authglow.core.crypto import encrypt_totp_secret
from authglow.models.federation import ExternalIdpConfig
from authglow.models.oauth_client import OAuth2Client
from authglow.models.resource_server import (
    ResourceServerClientGrantCreate,
    ResourceServerCreate,
)
from authglow.models.user import User
from authglow.repositories.file.oauth_client import FileOAuth2ClientRepository
from authglow.services.claim_policy import ClaimPolicyService
from authglow.services.federation_state import FederationStateToken
from authglow.services.oauth_client import OAuth2ClientStorage
from authglow.services.password import hash_password
from authglow.services.resource_server import ResourceServerService

PASSWORD = secrets.token_urlsafe(32)
TOTP_SECRET = "JBSWY3DPEHPK3PXP"
RESOURCE_URI = "https://mcp.example.com/mcp"
REDIRECT_URI = "https://client.example.com/cb"


def _pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode()).digest()
    challenge = base64.urlsafe_b64encode(digest).decode().rstrip("=")
    return verifier, challenge


def _create_client(test_settings, **fields) -> OAuth2Client:
    from authglow.core.cache import _reset_cache_registry

    _reset_cache_registry()
    repo = FileOAuth2ClientRepository(settings=test_settings)
    storage = OAuth2ClientStorage(repository=repo, settings=test_settings)
    defaults = dict(
        client_secret="placeholder",
        client_name="MCP Client",
        redirect_uris=[REDIRECT_URI],
        allowed_scopes=["read"],
        grant_types=["authorization_code", "refresh_token", "client_credentials"],
        is_confidential=False,
        require_pkce=True,
        require_consent=True,
        token_endpoint_auth_method="none",
    )
    defaults.update(fields)
    client = OAuth2Client(**defaults)
    with patch("authglow.services.password.get_settings", return_value=test_settings):
        return asyncio.run(storage.create_client(client, "secret-placeholder"))


def _create_resource_server(test_settings, **fields):
    service = ResourceServerService(settings=test_settings)
    defaults = dict(
        name="MCP Example",
        description="Example MCP server",
        resource_uri=RESOURCE_URI,
        kind="mcp_server",
        client_access_policy="any_client",
        allowed_scopes=[
            {
                "name": "mcp:tools",
                "display_name": "Tools",
                "description": "Call MCP tools",
            },
            {"name": "files:read", "description": "Read files"},
        ],
    )
    defaults.update(fields)
    return asyncio.run(
        service.create_server(ResourceServerCreate(**defaults), actor_id="admin-1")
    )


def _make_user(storage, *, mfa: bool = False) -> User:
    user = User(
        email=f"mfa-{secrets.token_hex(4)}@example.com",
        hashed_password=hash_password(PASSWORD),
        is_active=True,
        email_verified=True,
        scopes=["read"],
        mfa_enabled=mfa,
        mfa_verified=mfa,
        mfa_secret=encrypt_totp_secret(TOTP_SECRET) if mfa else None,
    )
    asyncio.run(storage.create_user(user))
    return user


def _authorize(
    client: TestClient,
    *,
    oauth_client_id: str,
    user: User | None = None,
    scope: str = "mcp:tools openid offline_access",
    resource: str | None = RESOURCE_URI,
):
    _verifier, challenge = _pkce_pair()
    state = secrets.token_urlsafe(32)
    data: list[tuple[str, str]] = [
        ("client_id", oauth_client_id),
        ("redirect_uri", REDIRECT_URI),
        ("response_type", "code"),
        ("scope", scope),
        ("state", state),
        ("code_challenge", challenge),
        ("code_challenge_method", "S256"),
    ]
    if resource is not None:
        data.append(("resource", resource))
    if user is not None:
        data.append(("email", user.email))
        data.append(("password", PASSWORD))
    response = client.post(
        "/api/oauth2/authorize",
        content=urlencode(data),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    return response, _verifier, state


def _code_from_redirect(response) -> str:
    assert response.status_code == 200, response.text
    body = response.json()
    redirect = body.get("redirect_url") or ""
    assert "code=" in redirect, body
    return parse_qs(urlparse(redirect).query)["code"][0]


def _exchange(client: TestClient, *, client_id: str, code: str, verifier: str, resource=None):
    data: list[tuple[str, str]] = [
        ("grant_type", "authorization_code"),
        ("client_id", client_id),
        ("code", code),
        ("redirect_uri", REDIRECT_URI),
        ("code_verifier", verifier),
    ]
    if resource is not None:
        data.append(("resource", resource))
    return client.post(
        "/oauth2/token",
        content=urlencode(data),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )


@pytest.fixture
def bound_app(
    test_settings,
    storage,
    jwt_service,
    oauth2_service,
    mfa_service,
    session_service,
    oauth_client_storage,
    oauth_consent_service,
):
    from authglow.api import auth as auth_mod
    from authglow.api import federation as fed_mod
    from authglow.api import mfa as mfa_mod
    from authglow.api import oauth_consent_handler as consent_mod
    from authglow.api import oidc as oidc_mod
    from authglow.api.oauth_shared import get_par_service
    from authglow.core.jwt_singleton import get_jwt_service

    mock_audit = MagicMock()
    mock_audit.log_event = AsyncMock()
    claim_policy = ClaimPolicyService(settings=test_settings)

    app = FastAPI()
    register_oauth2_error_handler(app)
    app.include_router(auth_mod.router)
    app.include_router(consent_mod.router)
    app.include_router(mfa_mod.router)
    app.include_router(oidc_mod.router)
    app.include_router(fed_mod.router)

    app.dependency_overrides[get_user_storage] = lambda: storage
    app.dependency_overrides[get_oauth2_service] = lambda: oauth2_service
    app.dependency_overrides[get_jwt_service] = lambda: jwt_service
    app.dependency_overrides[get_mfa_service] = lambda: mfa_service
    app.dependency_overrides[get_session_service] = lambda: session_service
    app.dependency_overrides[get_audit_service] = lambda: mock_audit
    app.dependency_overrides[get_claim_policy_service] = lambda: claim_policy
    app.dependency_overrides[get_oauth2_client_storage] = lambda: oauth_client_storage
    app.dependency_overrides[get_client_storage] = lambda: oauth_client_storage
    app.dependency_overrides[get_oauth2_consent_service] = lambda: oauth_consent_service
    app.dependency_overrides[get_par_service] = lambda: MagicMock()

    fed_storage = MagicMock()
    fed_storage.get_provider = AsyncMock()
    fed_service = MagicMock()
    fed_service.exchange_code = AsyncMock(return_value={"access_token": "idp-at"})
    fed_service.verify_id_token = AsyncMock()
    fed_service.fetch_userinfo = AsyncMock(
        return_value={"sub": "ext-1", "email": "fed@example.com", "email_verified": True}
    )
    fed_service.map_claims_to_user = AsyncMock(
        return_value={"external_id": "ext-1", "email": "fed@example.com"}
    )
    login_history = MagicMock()
    login_history.record_login = AsyncMock()
    app.dependency_overrides[fed_mod.get_federation_storage] = lambda: fed_storage
    app.dependency_overrides[fed_mod.get_federation_service] = lambda: fed_service
    app.dependency_overrides[fed_mod.get_login_history_service] = lambda: login_history

    with ExitStack() as stack:
        stack.enter_context(
            patch("authglow.services.oauth_client.get_settings", return_value=test_settings)
        )
        stack.enter_context(
            patch("authglow.services.oauth_consent.get_settings", return_value=test_settings)
        )
        stack.enter_context(
            patch("authglow.services.oauth2.get_settings", return_value=test_settings)
        )
        stack.enter_context(
            patch("authglow.services.claim_policy.get_settings", return_value=test_settings)
        )
        stack.enter_context(
            patch("authglow.services.refresh_token.get_settings", return_value=test_settings)
        )
        stack.enter_context(
            patch.object(
                fed_mod,
                "get_jwt_service",
                AsyncMock(return_value=jwt_service),
            )
        )
        client = TestClient(app, follow_redirects=False)
        client.app.state.mock_audit = mock_audit
        client.app.state.fed_storage = fed_storage
        client.app.state.fed_service = fed_service
        client.app.state.jwt_service = jwt_service
        client.app.state.storage = storage
        yield client


def _mfa_code() -> str:
    return pyotp.TOTP(TOTP_SECRET).now()


class TestBoundMfaPropagation:
    def test_bound_mfa_flow_propagates_binding_through_consent_and_token(
        self, bound_app, test_settings, storage, session_service, oauth2_service
    ):
        server = _create_resource_server(test_settings)
        oauth_client = _create_client(test_settings)
        user = _make_user(storage, mfa=True)

        res, verifier, _state = _authorize(
            bound_app, oauth_client_id=oauth_client.client_id, user=user
        )
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["mfa_required"] is True
        mfa_token = body["session_token"]

        mfa_session = asyncio.run(session_service.get_mfa_session(mfa_token))
        assert mfa_session is not None
        assert mfa_session.resource_server_id == server.resource_server_id
        assert mfa_session.resource_uri == RESOURCE_URI

        verified = bound_app.post(
            "/api/mfa/verify-oauth-login",
            json={"session_token": mfa_token, "code": _mfa_code()},
        )
        assert verified.status_code == 200, verified.text
        vbody = verified.json()
        assert vbody["consent_session_token"]
        assert vbody["resource"]["resource_uri"] == RESOURCE_URI
        assert vbody["resource"]["name"] == "MCP Example"
        assert any(
            s["name"] == "mcp:tools" and s["description"] == "Call MCP tools"
            for s in vbody["scopes"]
        )

        consent_session = asyncio.run(
            session_service.get_consent_session(vbody["consent_session_token"])
        )
        assert consent_session is not None
        assert consent_session["resource_server_id"] == server.resource_server_id
        assert consent_session["resource_uri"] == RESOURCE_URI

        approved = bound_app.post(
            "/oauth2/consent",
            data={
                "session_token": vbody["consent_session_token"],
                "approved": "true",
                "remember": "true",
            },
        )
        assert approved.status_code == 200, approved.text
        code = _code_from_redirect(approved)

        stored_code = asyncio.run(oauth2_service.get_authorization_code(code))
        assert stored_code is not None
        assert stored_code.resource_server_id == server.resource_server_id
        assert stored_code.resource_uri == RESOURCE_URI

        tok = _exchange(
            bound_app,
            client_id=oauth_client.client_id,
            code=code,
            verifier=verifier,
            resource=RESOURCE_URI,
        )
        assert tok.status_code == 200, tok.text
        payload = tok.json()
        assert payload["token_type"] == "Bearer"
        header = pyjwt.get_unverified_header(payload["access_token"])
        assert header["typ"] == "at+jwt"
        claims = pyjwt.decode(payload["access_token"], options={"verify_signature": False})
        assert claims["aud"] == RESOURCE_URI
        assert claims["client_id"] == oauth_client.client_id
        assert "cnf" not in claims

    def test_bound_mfa_existing_consent_issues_bound_code(
        self, bound_app, test_settings, storage, oauth_consent_service, session_service
    ):
        server = _create_resource_server(test_settings)
        oauth_client = _create_client(test_settings)
        user = _make_user(storage, mfa=True)
        asyncio.run(
            oauth_consent_service.create_consent(
                user_id=user.id,
                client_id=oauth_client.client_id,
                scopes=["mcp:tools", "openid", "offline_access"],
                resource_server_id=server.resource_server_id,
                resource_uri=RESOURCE_URI,
            )
        )

        res, verifier, _state = _authorize(
            bound_app, oauth_client_id=oauth_client.client_id, user=user
        )
        mfa_token = res.json()["session_token"]
        verified = bound_app.post(
            "/api/mfa/verify-oauth-login",
            json={"session_token": mfa_token, "code": _mfa_code()},
        )
        assert verified.status_code == 200, verified.text
        code = _code_from_redirect(verified)
        tok = _exchange(
            bound_app,
            client_id=oauth_client.client_id,
            code=code,
            verifier=verifier,
            resource=RESOURCE_URI,
        )
        assert tok.status_code == 200, tok.text
        claims = pyjwt.decode(tok.json()["access_token"], options={"verify_signature": False})
        assert claims["aud"] == RESOURCE_URI

    def test_bound_mfa_rejects_mismatch_disabled_and_tombstoned_without_consuming(
        self, bound_app, test_settings, storage, session_service
    ):
        server = _create_resource_server(test_settings)
        oauth_client = _create_client(test_settings)
        user = _make_user(storage, mfa=True)
        service = ResourceServerService(settings=test_settings)

        async def _new_session():
            return await session_service.create_mfa_session(
                user_id=user.id,
                client_id=oauth_client.client_id,
                redirect_uri=REDIRECT_URI,
                scope="mcp:tools openid offline_access",
                resource_server_id=server.resource_server_id,
                resource_uri=RESOURCE_URI,
            )

        mismatch_session = asyncio.run(_new_session())
        mismatch = bound_app.post(
            "/api/mfa/verify-oauth-login",
            json={
                "session_token": mismatch_session.session_token,
                "code": _mfa_code(),
                "resource": ["https://other.example.com/mcp"],
            },
        )
        assert mismatch.status_code == 400, mismatch.text
        assert mismatch.json()["error"] == "invalid_target"
        assert asyncio.run(
            session_service.get_mfa_session(mismatch_session.session_token)
        ) is not None

        disabled_session = asyncio.run(_new_session())
        asyncio.run(service.disable_server(server.resource_server_id, actor_id="admin-1"))
        disabled = bound_app.post(
            "/api/mfa/verify-oauth-login",
            json={"session_token": disabled_session.session_token, "code": _mfa_code()},
        )
        assert disabled.status_code == 400, disabled.text
        assert disabled.json()["error"] == "invalid_target"
        assert asyncio.run(
            session_service.get_mfa_session(disabled_session.session_token)
        ) is not None
        asyncio.run(service.enable_server(server.resource_server_id, actor_id="admin-1"))

        tombstoned_session = asyncio.run(_new_session())
        asyncio.run(service.delete_server(server.resource_server_id, actor_id="admin-1"))
        tomb = bound_app.post(
            "/api/mfa/verify-oauth-login",
            json={"session_token": tombstoned_session.session_token, "code": _mfa_code()},
        )
        assert tomb.status_code == 400, tomb.text
        assert tomb.json()["error"] == "invalid_target"
        assert asyncio.run(
            session_service.get_mfa_session(tombstoned_session.session_token)
        ) is not None

    def test_bound_mfa_rejects_revoked_grant_and_disabled_policy(
        self, bound_app, test_settings, storage, session_service
    ):
        server = _create_resource_server(test_settings)
        oauth_client = _create_client(test_settings)
        user = _make_user(storage, mfa=True)
        service = ResourceServerService(settings=test_settings)
        asyncio.run(
            service.create_or_update_grant(
                server.resource_server_id,
                ResourceServerClientGrantCreate(
                    client_id=oauth_client.client_id,
                    scopes=["mcp:tools"],
                    allow_user_delegation=True,
                    allow_client_credentials=False,
                ),
                actor_id="admin-1",
            )
        )
        session = asyncio.run(
            session_service.create_mfa_session(
                user_id=user.id,
                client_id=oauth_client.client_id,
                redirect_uri=REDIRECT_URI,
                scope="mcp:tools openid offline_access",
                resource_server_id=server.resource_server_id,
                resource_uri=RESOURCE_URI,
            )
        )
        asyncio.run(
            service.revoke_grant(
                server.resource_server_id, oauth_client.client_id, actor_id="admin-1"
            )
        )
        revoked = bound_app.post(
            "/api/mfa/verify-oauth-login",
            json={"session_token": session.session_token, "code": _mfa_code()},
        )
        assert revoked.status_code == 400, revoked.text
        assert revoked.json()["error"] == "invalid_target"
        assert asyncio.run(session_service.get_mfa_session(session.session_token)) is not None

        # A server with client_access_policy=disabled refuses user-delegated
        # continuation even when the authorize-time session was bound.
        disabled_server = _create_resource_server(
            test_settings,
            name="Disabled Policy",
            resource_uri="https://disabled.example.com/mcp",
            client_access_policy="disabled",
        )
        disabled_session = asyncio.run(
            session_service.create_mfa_session(
                user_id=user.id,
                client_id=oauth_client.client_id,
                redirect_uri=REDIRECT_URI,
                scope="mcp:tools openid offline_access",
                resource_server_id=disabled_server.resource_server_id,
                resource_uri="https://disabled.example.com/mcp",
            )
        )
        disabled = bound_app.post(
            "/api/mfa/verify-oauth-login",
            json={"session_token": disabled_session.session_token, "code": _mfa_code()},
        )
        assert disabled.status_code == 400, disabled.text
        assert disabled.json()["error"] == "invalid_target"
        assert asyncio.run(
            session_service.get_mfa_session(disabled_session.session_token)
        ) is not None

    def test_bound_mfa_rejects_dpop_client_and_proof_without_consuming(
        self, bound_app, test_settings, storage, session_service
    ):
        server = _create_resource_server(test_settings)
        dpop_client = _create_client(test_settings, dpop_bound=True)
        user = _make_user(storage, mfa=True)
        session = asyncio.run(
            session_service.create_mfa_session(
                user_id=user.id,
                client_id=dpop_client.client_id,
                redirect_uri=REDIRECT_URI,
                scope="mcp:tools openid offline_access",
                resource_server_id=server.resource_server_id,
                resource_uri=RESOURCE_URI,
            )
        )
        rejected = bound_app.post(
            "/api/mfa/verify-oauth-login",
            json={"session_token": session.session_token, "code": _mfa_code()},
        )
        assert rejected.status_code == 400, rejected.text
        assert rejected.json()["error"] == "invalid_request"
        assert asyncio.run(session_service.get_mfa_session(session.session_token)) is not None

        oauth_client = _create_client(test_settings)
        session2 = asyncio.run(
            session_service.create_mfa_session(
                user_id=user.id,
                client_id=oauth_client.client_id,
                redirect_uri=REDIRECT_URI,
                scope="mcp:tools openid offline_access",
                resource_server_id=server.resource_server_id,
                resource_uri=RESOURCE_URI,
            )
        )
        with_proof = bound_app.post(
            "/api/mfa/verify-oauth-login",
            json={"session_token": session2.session_token, "code": _mfa_code()},
            headers={"DPoP": "proof"},
        )
        assert with_proof.status_code == 400, with_proof.text
        assert with_proof.json()["error"] == "invalid_request"
        assert asyncio.run(session_service.get_mfa_session(session2.session_token)) is not None

    def test_legacy_mfa_state_stays_null_and_flow_unchanged(
        self, bound_app, test_settings, storage, session_service
    ):
        oauth_client = _create_client(test_settings, require_consent=False)
        user = _make_user(storage, mfa=True)
        res, verifier, _state = _authorize(
            bound_app,
            oauth_client_id=oauth_client.client_id,
            user=user,
            scope="openid read",
            resource=None,
        )
        assert res.status_code == 200, res.text
        mfa_token = res.json()["session_token"]
        mfa_session = asyncio.run(session_service.get_mfa_session(mfa_token))
        assert mfa_session is not None
        assert mfa_session.resource_server_id is None
        assert mfa_session.resource_uri is None

        verified = bound_app.post(
            "/api/mfa/verify-oauth-login",
            json={"session_token": mfa_token, "code": _mfa_code()},
        )
        assert verified.status_code == 200, verified.text
        code = _code_from_redirect(verified)
        tok = _exchange(
            bound_app,
            client_id=oauth_client.client_id,
            code=code,
            verifier=verifier,
            resource=None,
        )
        assert tok.status_code == 200, tok.text
        claims = pyjwt.decode(tok.json()["access_token"], options={"verify_signature": False})
        assert claims["aud"] == oauth_client.client_id


class TestBoundFederationPropagation:
    def _provider(self) -> ExternalIdpConfig:
        return ExternalIdpConfig(
            id="google",
            label="Google",
            issuer="https://idp.example.com",
            client_id="idp-client",
            client_secret="idp-secret",
            enabled=True,
        )

    def _state(
        self,
        *,
        client_id: str,
        scope: str = "mcp:tools openid offline_access",
        resource_server_id: str | None,
        resource_uri: str | None,
        code_challenge: str = "challenge",
    ) -> str:
        ctx = {
            "client_id": client_id,
            "oauth_redirect_uri": REDIRECT_URI,
            "scope": scope,
            "app_state": "st-1",
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
            "response_type": "code",
            "oidc_nonce": "n-1",
        }
        if resource_server_id is not None and resource_uri is not None:
            ctx["resource_server_id"] = resource_server_id
            ctx["resource_uri"] = resource_uri
        signed = FederationStateToken().sign(
            provider_id="google",
            redirect_uri="https://app.example.com/api/federation/callback",
            oauth2_context=ctx,
        )
        return signed["state"]

    def _callback(self, client: TestClient, state: str):
        return client.get(
            "/api/federation/callback",
            params={"code": "idp-code", "state": state, "provider_id": "google"},
            follow_redirects=False,
        )

    def _link_user(self, storage, email: str = "fed@example.com") -> User:
        user = User(
            email=email,
            hashed_password="x",
            is_active=True,
            email_verified=True,
            scopes=["read"],
        )
        asyncio.run(storage.create_user(user))
        asyncio.run(storage.link_federated_identity(user.id, "google", "ext-1"))
        return user

    def test_bound_federation_existing_consent_creates_bound_code_and_token(
        self, bound_app, test_settings, storage, oauth_consent_service
    ):
        server = _create_resource_server(test_settings)
        oauth_client = _create_client(test_settings)
        user = self._link_user(storage)
        asyncio.run(
            oauth_consent_service.create_consent(
                user_id=user.id,
                client_id=oauth_client.client_id,
                scopes=["mcp:tools", "openid", "offline_access"],
                resource_server_id=server.resource_server_id,
                resource_uri=RESOURCE_URI,
            )
        )
        verifier, challenge = _pkce_pair()
        bound_app.app.state.fed_storage.get_provider = AsyncMock(return_value=self._provider())
        state = self._state(
            client_id=oauth_client.client_id,
            resource_server_id=server.resource_server_id,
            resource_uri=RESOURCE_URI,
            code_challenge=challenge,
        )
        response = self._callback(bound_app, state)
        assert response.status_code == 302, response.text
        location = response.headers["location"]
        assert "code=" in location
        code = parse_qs(urlparse(location).query)["code"][0]
        tok = _exchange(
            bound_app,
            client_id=oauth_client.client_id,
            code=code,
            verifier=verifier,
            resource=RESOURCE_URI,
        )
        assert tok.status_code == 200, tok.text
        payload = tok.json()
        assert payload["token_type"] == "Bearer"
        header = pyjwt.get_unverified_header(payload["access_token"])
        assert header["typ"] == "at+jwt"
        claims = pyjwt.decode(payload["access_token"], options={"verify_signature": False})
        assert claims["aud"] == RESOURCE_URI
        assert claims["client_id"] == oauth_client.client_id
        assert "cnf" not in claims

    def test_bound_federation_consent_and_token_flow(
        self, bound_app, test_settings, storage, session_service
    ):
        server = _create_resource_server(test_settings)
        oauth_client = _create_client(test_settings)
        self._link_user(storage)
        verifier, challenge = _pkce_pair()
        bound_app.app.state.fed_storage.get_provider = AsyncMock(return_value=self._provider())
        state = self._state(
            client_id=oauth_client.client_id,
            resource_server_id=server.resource_server_id,
            resource_uri=RESOURCE_URI,
            code_challenge=challenge,
        )
        response = self._callback(bound_app, state)
        assert response.status_code == 302, response.text
        assert "/oauth2/authorize?fed=1" in response.headers["location"]
        consent_cookie = response.cookies.get("__Host-authglow-consent-session")
        assert consent_cookie
        consent_session = asyncio.run(session_service.get_consent_session(consent_cookie))
        assert consent_session is not None
        assert consent_session["resource_server_id"] == server.resource_server_id
        assert consent_session["resource_uri"] == RESOURCE_URI

        bound_app.cookies.set("__Host-authglow-consent-session", consent_cookie)
        consent_info = bound_app.post("/api/oauth2/federated-consent")
        assert consent_info.status_code == 200, consent_info.text
        payload = consent_info.json()
        assert payload["consent_required"] is True
        assert payload["resource"]["resource_uri"] == RESOURCE_URI
        assert payload["resource"]["name"] == "MCP Example"
        assert any(
            s["name"] == "mcp:tools" and s["description"] == "Call MCP tools"
            for s in payload["scopes"]
        )

        approved = bound_app.post(
            "/oauth2/consent",
            data={
                "session_token": consent_cookie,
                "approved": "true",
                "remember": "true",
            },
        )
        assert approved.status_code == 200, approved.text
        code = _code_from_redirect(approved)
        tok = _exchange(
            bound_app,
            client_id=oauth_client.client_id,
            code=code,
            verifier=verifier,
            resource=RESOURCE_URI,
        )
        assert tok.status_code == 200, tok.text
        claims = pyjwt.decode(tok.json()["access_token"], options={"verify_signature": False})
        assert claims["aud"] == RESOURCE_URI
        assert claims["client_id"] == oauth_client.client_id

    def test_bound_federation_rejects_tombstoned_disabled_revoked_grant_and_dpop(
        self, bound_app, test_settings, storage
    ):
        server = _create_resource_server(test_settings)
        oauth_client = _create_client(test_settings)
        self._link_user(storage)
        service = ResourceServerService(settings=test_settings)
        bound_app.app.state.fed_storage.get_provider = AsyncMock(return_value=self._provider())

        asyncio.run(service.disable_server(server.resource_server_id, actor_id="admin-1"))
        state = self._state(
            client_id=oauth_client.client_id,
            resource_server_id=server.resource_server_id,
            resource_uri=RESOURCE_URI,
        )
        response = self._callback(bound_app, state)
        assert response.status_code == 400, response.text

        asyncio.run(service.enable_server(server.resource_server_id, actor_id="admin-1"))
        asyncio.run(
            service.create_or_update_grant(
                server.resource_server_id,
                ResourceServerClientGrantCreate(
                    client_id=oauth_client.client_id,
                    scopes=["mcp:tools"],
                    allow_user_delegation=True,
                    allow_client_credentials=False,
                ),
                actor_id="admin-1",
            )
        )
        asyncio.run(
            service.revoke_grant(
                server.resource_server_id, oauth_client.client_id, actor_id="admin-1"
            )
        )
        response = self._callback(bound_app, state)
        assert response.status_code == 400, response.text

        # DPoP-bound client and a DPoP proof header are refused in bound mode.
        other_server = _create_resource_server(
            test_settings,
            name="DPoP Resource",
            resource_uri="https://dpop.example.com/mcp",
        )
        dpop_client = _create_client(test_settings, dpop_bound=True)
        dpop_state = self._state(
            client_id=dpop_client.client_id,
            resource_server_id=other_server.resource_server_id,
            resource_uri="https://dpop.example.com/mcp",
        )
        response = self._callback(bound_app, dpop_state)
        assert response.status_code == 400, response.text

        state_for_proof = self._state(
            client_id=oauth_client.client_id,
            resource_server_id=other_server.resource_server_id,
            resource_uri="https://dpop.example.com/mcp",
        )
        response = bound_app.get(
            "/api/federation/callback",
            params={"code": "idp-code", "state": state_for_proof, "provider_id": "google"},
            headers={"DPoP": "proof"},
            follow_redirects=False,
        )
        assert response.status_code == 400, response.text

        # Tombstone after delete.
        doomed = _create_resource_server(
            test_settings,
            name="Doomed Federation",
            resource_uri="https://doomed.example.com/mcp",
        )
        asyncio.run(service.delete_server(doomed.resource_server_id, actor_id="admin-1"))
        doomed_state = self._state(
            client_id=oauth_client.client_id,
            resource_server_id=doomed.resource_server_id,
            resource_uri="https://doomed.example.com/mcp",
        )
        response = self._callback(bound_app, doomed_state)
        assert response.status_code == 400, response.text

    def test_legacy_federation_consent_has_no_resource_and_unchanged(
        self, bound_app, test_settings, storage, session_service
    ):
        oauth_client = _create_client(test_settings)
        self._link_user(storage)
        bound_app.app.state.fed_storage.get_provider = AsyncMock(return_value=self._provider())
        state = self._state(
            client_id=oauth_client.client_id,
            scope="openid read",
            resource_server_id=None,
            resource_uri=None,
        )
        response = self._callback(bound_app, state)
        assert response.status_code == 302, response.text
        consent_cookie = response.cookies.get("__Host-authglow-consent-session")
        assert consent_cookie
        bound_app.cookies.set("__Host-authglow-consent-session", consent_cookie)
        payload = bound_app.post("/api/oauth2/federated-consent").json()
        assert payload["consent_required"] is True
        assert "resource" not in payload
        assert payload["scopes"][0]["name"] == "openid"
