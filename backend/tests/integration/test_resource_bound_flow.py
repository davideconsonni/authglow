"""End-to-end resource-bound Authorization Code + PKCE flow (issue #140).

Exercises the real authorization, consent, PAR and token routers with
test-bound file repositories: RFC 8707 binding, RFC 9068 token claims,
three-state grant model, consent isolation and legacy compatibility.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import secrets
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch
from urllib.parse import urlencode

import jwt as pyjwt
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from authglow.api.dependencies import (
    get_claim_policy_service,
    get_client_storage,
    get_oauth2_client_storage,
    get_oauth2_consent_service,
)
from authglow.api.oauth_errors import register_oauth2_error_handler
from authglow.core.datetime import utcnow
from authglow.core.resource_uri import canonicalize_resource_uri
from authglow.models.oauth_client import OAuth2Client
from authglow.models.resource_server import ResourceServerClientGrantCreate, ResourceServerCreate
from authglow.models.user import User
from authglow.repositories.file.oauth_client import FileOAuth2ClientRepository
from authglow.repositories.file.par import FilePushedAuthorizationRequestRepository
from authglow.repositories.file.resource_server import (
    FileResourceServerClientGrantRepository,
    FileResourceServerRepository,
    FileResourceUriRepository,
)
from authglow.services.claim_policy import ClaimPolicyService
from authglow.services.oauth_client import OAuth2ClientStorage
from authglow.services.oauth_consent import OAuth2ConsentService
from authglow.services.par import PushedAuthorizationService
from authglow.services.password import hash_password
from authglow.services.resource_server import ResourceServerService

PASSWORD = secrets.token_urlsafe(32)
RESOURCE_URI = "https://mcp.example.com/mcp"
REDIRECT_URI = "https://client.example.com/cb"
DEVICE_GRANT = "urn:ietf:params:oauth:grant-type:device_code"


def _pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode()).digest()
    challenge = base64.urlsafe_b64encode(digest).decode().rstrip("=")
    return verifier, challenge


def _create_client(test_settings, **fields) -> OAuth2Client:
    from unittest.mock import patch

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
    return asyncio.run(service.create_server(ResourceServerCreate(**defaults), actor_id="admin-1"))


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
    from authglow.api import device_auth as device_mod
    from authglow.api import oauth_consent_handler as consent_mod
    from authglow.api import oidc as oidc_mod
    from authglow.api import par as par_mod
    from authglow.api.oauth_shared import (
        get_audit_service,
        get_mfa_service,
        get_oauth2_service,
        get_par_service,
        get_session_service,
        get_user_storage,
    )
    from authglow.core.jwt_singleton import get_jwt_service

    mock_audit = MagicMock()
    mock_audit.log_event = AsyncMock()
    claim_policy = ClaimPolicyService(settings=test_settings)
    par_svc = PushedAuthorizationService(
        repository=FilePushedAuthorizationRequestRepository(settings=test_settings),
        settings=test_settings,
    )

    app = FastAPI()
    register_oauth2_error_handler(app)
    app.include_router(auth_mod.router)
    app.include_router(consent_mod.router)
    app.include_router(par_mod.router)
    app.include_router(oidc_mod.router)
    app.include_router(device_mod.router)

    app.dependency_overrides[get_user_storage] = lambda: storage
    app.dependency_overrides[get_oauth2_service] = lambda: oauth2_service
    app.dependency_overrides[get_jwt_service] = lambda: jwt_service
    app.dependency_overrides[get_mfa_service] = lambda: mfa_service
    app.dependency_overrides[get_session_service] = lambda: session_service
    app.dependency_overrides[get_audit_service] = lambda: mock_audit
    app.dependency_overrides[get_par_service] = lambda: par_svc
    app.dependency_overrides[get_claim_policy_service] = lambda: claim_policy
    app.dependency_overrides[get_oauth2_client_storage] = lambda: oauth_client_storage
    app.dependency_overrides[get_client_storage] = lambda: oauth_client_storage
    app.dependency_overrides[get_oauth2_consent_service] = lambda: oauth_consent_service
    app.dependency_overrides[par_mod.get_oauth2_service] = lambda: oauth2_service
    app.dependency_overrides[par_mod.get_par_service] = lambda: par_svc
    app.dependency_overrides[par_mod.get_audit_service] = lambda: mock_audit

    with ExitStack() as stack:
        stack.enter_context(patch.object(device_mod, "get_settings", return_value=test_settings))
        stack.enter_context(
            patch("authglow.services.device_auth.get_settings", return_value=test_settings)
        )
        stack.enter_context(
            patch("authglow.services.device_auth.AuditService", return_value=mock_audit)
        )
        stack.enter_context(
            patch.object(device_mod, "OAuth2Service", return_value=oauth2_service)
        )
        stack.enter_context(
            patch.object(device_mod, "AuditService", return_value=mock_audit)
        )
        yield TestClient(app, follow_redirects=False)


def _make_user(test_settings, storage) -> User:
    user = User(
        email=f"mcp-{secrets.token_hex(4)}@example.com",
        hashed_password=hash_password(PASSWORD),
        is_active=True,
        email_verified=True,
        scopes=["read"],
    )
    asyncio.run(storage.create_user(user))
    return user


def _authorize(
    client,
    test_settings,
    *,
    oauth_client_id: str,
    scope: str = "mcp:tools openid offline_access",
    resource: str | list[str] | None = RESOURCE_URI,
    email: str | None = None,
    code_verifier: str | None = None,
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
        if isinstance(resource, list):
            for value in resource:
                data.append(("resource", value))
        else:
            data.append(("resource", resource))
    if email is not None:
        data.append(("email", email))
        data.append(("password", PASSWORD))
    response = client.post(
        "/api/oauth2/authorize",
        content=urlencode(data),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    return response, _verifier, state


def _approve(client, session_token: str, remember: str = "true"):
    response = client.post(
        "/oauth2/consent",
        data={"session_token": session_token, "approved": "true", "remember": remember},
    )
    assert response.status_code == 200, response.text
    return response


def _code_from_redirect(response) -> str:
    assert response.status_code == 200, response.text
    body = response.json()
    redirect = body.get("redirect_url") or ""
    assert "code=" in redirect, body
    from urllib.parse import parse_qs, urlparse

    return parse_qs(urlparse(redirect).query)["code"][0]


def _token(client, *, client_id: str, code: str, verifier: str, resource=None):
    data: list[tuple[str, str]] = [
        ("grant_type", "authorization_code"),
        ("client_id", client_id),
        ("code", code),
        ("redirect_uri", REDIRECT_URI),
        ("code_verifier", verifier),
    ]
    if resource is not None:
        if isinstance(resource, list):
            for value in resource:
                data.append(("resource", value))
        else:
            data.append(("resource", resource))
    return client.post(
        "/oauth2/token",
        content=urlencode(data),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )


class TestBoundAuthorizationCodeFlow:
    def test_full_bound_flow_and_token_contract(self, bound_app, test_settings, storage):
        server = _create_resource_server(test_settings)
        oauth_client = _create_client(test_settings)
        user = _make_user(test_settings, storage)

        res, _verifier, state = _authorize(
            bound_app, test_settings, oauth_client_id=oauth_client.client_id, email=user.email
        )
        # First request shows the consent screen with the resource card.
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["consent_required"] is True
        assert body["resource"]["name"] == "MCP Example"
        assert body["resource"]["resource_uri"] == RESOURCE_URI
        assert any(s["name"] == "mcp:tools" and s["description"] == "Call MCP tools" for s in body["scopes"])
        session_token = body["session_token"]

        approved = _approve(bound_app, session_token)
        code = _code_from_redirect(approved)

        # Missing resource on a bound code is rejected without consuming it.
        missing = _token(
            bound_app, client_id=oauth_client.client_id, code=code, verifier=_verifier, resource=None
        )
        assert missing.status_code == 400, missing.text
        assert missing.json()["error"] == "invalid_target"

        tok = _token(
            bound_app,
            client_id=oauth_client.client_id,
            code=code,
            verifier=_verifier,
            resource="HTTPS://MCP.Example.COM:443/mcp",
        )
        assert tok.status_code == 200, tok.text
        payload = tok.json()
        assert payload["token_type"] == "Bearer"
        assert payload["expires_in"] == 900
        assert payload.get("refresh_token")
        assert payload.get("id_token")

        header = pyjwt.get_unverified_header(payload["access_token"])
        assert header["typ"] == "at+jwt"
        assert header["alg"] == "RS256"
        claims = pyjwt.decode(payload["access_token"], options={"verify_signature": False})
        assert claims["aud"] == RESOURCE_URI
        assert claims["client_id"] == oauth_client.client_id
        assert claims["azp"] == oauth_client.client_id
        assert claims["scope"] == "mcp:tools"
        assert "email" not in claims
        assert "cnf" not in claims
        assert claims["exp"] - claims["iat"] == 900
        assert "/" not in claims["scope"]

        id_header = pyjwt.get_unverified_header(payload["id_token"])
        assert id_header["typ"] == "JWT"
        id_claims = pyjwt.decode(payload["id_token"], options={"verify_signature": False})
        assert id_claims["aud"] == oauth_client.client_id
        assert id_claims["azp"] == oauth_client.client_id

        # Bound access token is rejected at /oauth2/userinfo (typ + no openid).
        ui = bound_app.get(
            "/oauth2/userinfo", headers={"Authorization": f"Bearer {payload['access_token']}"}
        )
        assert ui.status_code == 401

        # Refresh keeps the resource binding and the resource-bound contract.
        refreshed = bound_app.post(
            "/oauth2/token",
            data={
                "grant_type": "refresh_token",
                "client_id": oauth_client.client_id,
                "refresh_token": payload["refresh_token"],
                "resource": RESOURCE_URI,
            },
        )
        assert refreshed.status_code == 200, refreshed.text
        r_body = refreshed.json()
        r_claims = pyjwt.decode(r_body["access_token"], options={"verify_signature": False})
        assert r_claims["aud"] == RESOURCE_URI
        assert r_claims["client_id"] == oauth_client.client_id
        assert r_claims["scope"] == "mcp:tools"
        assert pyjwt.get_unverified_header(r_body["access_token"])["typ"] == "at+jwt"
        assert r_body.get("refresh_token")
        assert r_body["refresh_token"] != payload["refresh_token"]

        # Bound refresh with a mismatched resource is invalid_target.
        bad_refresh = bound_app.post(
            "/oauth2/token",
            data={
                "grant_type": "refresh_token",
                "client_id": oauth_client.client_id,
                "refresh_token": r_body["refresh_token"],
                "resource": "https://other.example.com/mcp",
            },
        )
        assert bad_refresh.status_code == 400
        assert bad_refresh.json()["error"] == "invalid_target"

    def test_legacy_flow_without_resource_is_unchanged(self, bound_app, test_settings, storage):
        _create_resource_server(test_settings)
        oauth_client = _create_client(test_settings)
        user = _make_user(test_settings, storage)

        res, verifier, _state = _authorize(
            bound_app,
            test_settings,
            oauth_client_id=oauth_client.client_id,
            email=user.email,
            resource=None,
            scope="openid read",
        )
        assert res.status_code == 200, res.text
        code = _code_from_redirect(_approve(bound_app, res.json()["session_token"]))
        tok = _token(bound_app, client_id=oauth_client.client_id, code=code, verifier=verifier, resource=None)
        assert tok.status_code == 200, tok.text
        payload = tok.json()
        header = pyjwt.get_unverified_header(payload["access_token"])
        assert header["typ"] == "JWT"
        claims = pyjwt.decode(payload["access_token"], options={"verify_signature": False})
        assert claims["aud"] == oauth_client.client_id
        assert "email" in claims
        # Legacy code + resource parameter at the token endpoint is rejected.
        # (Covered directly with a fresh code below.)

    def test_resource_errors_and_legacy_boundary(self, bound_app, test_settings, storage):
        server = _create_resource_server(test_settings)
        oauth_client = _create_client(test_settings)
        user = _make_user(test_settings, storage)

        # Multiple distinct resources -> invalid_target redirect with state+iss.
        res, _v, state = _authorize(
            bound_app,
            test_settings,
            oauth_client_id=oauth_client.client_id,
            resource=[RESOURCE_URI, "https://other.example.com/mcp"],
        )
        assert res.status_code == 302, res.text
        loc = res.headers["location"]
        assert "error=invalid_target" in loc
        assert f"state={state}" in loc
        assert "iss=" in loc

        # Malformed and unknown resources.
        for value in ["not-a-uri", "https://mcp.example.com/a%2fb", "https://unknown.example.com/mcp"]:
            res, _v, _s = _authorize(
                bound_app,
                test_settings,
                oauth_client_id=oauth_client.client_id,
                resource=value,
            )
            assert res.status_code == 302, res.text
            assert "error=invalid_target" in res.headers["location"]

        # Pre-validation error (unknown client) stays a non-redirect JSON 400.
        res, _v, _s = _authorize(
            bound_app,
            test_settings,
            oauth_client_id="unknown-client",
        )
        assert res.status_code == 400
        assert "Invalid client_id" in res.text

        # Disabled resource denies all bound flows.
        asyncio.run(ResourceServerService(settings=test_settings).disable_server(server.resource_server_id))
        res, _v, _s = _authorize(
            bound_app,
            test_settings,
            oauth_client_id=oauth_client.client_id,
            email=user.email,
        )
        assert res.status_code == 302
        assert "error=invalid_target" in res.headers["location"]

    def test_bound_pkce_is_strict_s256(self, bound_app, test_settings, storage):
        _create_resource_server(test_settings)
        oauth_client = _create_client(test_settings)
        user = _make_user(test_settings, storage)
        _verifier, challenge = _pkce_pair()
        res = bound_app.post(
            "/api/oauth2/authorize",
            data={
                "client_id": oauth_client.client_id,
                "redirect_uri": REDIRECT_URI,
                "response_type": "code",
                "scope": "mcp:tools",
                "state": secrets.token_urlsafe(32),
                "code_challenge": challenge,
                "code_challenge_method": "plain",
                "resource": RESOURCE_URI,
                "email": user.email,
                "password": PASSWORD,
            },
        )
        assert res.status_code == 400, res.text
        assert "S256" in res.text

        par = bound_app.post(
            "/oauth2/par",
            data={
                "client_id": oauth_client.client_id,
                "redirect_uri": REDIRECT_URI,
                "scope": "mcp:tools",
                "state": secrets.token_urlsafe(32),
                "code_challenge": challenge,
                "code_challenge_method": "plain",
                "resource": RESOURCE_URI,
            },
        )
        assert par.status_code == 400, par.text

    def test_scope_validation_and_unauthorized_scope(self, bound_app, test_settings, storage):
        _create_resource_server(test_settings)
        oauth_client = _create_client(test_settings)
        user = _make_user(test_settings, storage)
        res, _v, _s = _authorize(
            bound_app,
            test_settings,
            oauth_client_id=oauth_client.client_id,
            scope="mcp:tools not-a-scope",
            email=user.email,
        )
        assert res.status_code == 302, res.text
        assert "error=invalid_scope" in res.headers["location"]

    def test_three_state_grant_model_and_m2m(self, bound_app, test_settings, storage):
        server = _create_resource_server(test_settings, client_access_policy="any_client")
        conf_client = _create_client(
            test_settings,
            is_confidential=True,
            token_endpoint_auth_method="client_secret_post",
            client_id="m2m-client",
            allowed_scopes=[],
        )
        user = _make_user(test_settings, storage)

        # Never granted + any_client: user-delegated allowed (consent),
        # M2M always denied.
        cc = bound_app.post(
            "/oauth2/token",
            data={
                "grant_type": "client_credentials",
                "client_id": "m2m-client",
                "client_secret": "secret-placeholder",
                "scope": "mcp:tools",
                "resource": RESOURCE_URI,
            },
        )
        assert cc.status_code == 400, cc.text
        assert cc.json()["error"] in ("invalid_target", "invalid_client")

        # Explicit M2M grant with allow_client_credentials=true.
        service = ResourceServerService(settings=test_settings)
        asyncio.run(
            service.create_or_update_grant(
                server.resource_server_id,
                ResourceServerClientGrantCreate(
                    client_id="m2m-client",
                    scopes=["mcp:tools"],
                    allow_user_delegation=True,
                    allow_client_credentials=True,
                ),
                actor_id="admin-1",
            )
        )
        cc = bound_app.post(
            "/oauth2/token",
            data={
                "grant_type": "client_credentials",
                "client_id": "m2m-client",
                "client_secret": "secret-placeholder",
                "scope": "mcp:tools",
                "resource": RESOURCE_URI,
            },
        )
        assert cc.status_code == 200, cc.text
        cc_body = cc.json()
        cc_claims = pyjwt.decode(cc_body["access_token"], options={"verify_signature": False})
        assert cc_claims["aud"] == RESOURCE_URI
        assert cc_claims["sub"] == "m2m-client"
        assert cc_claims["client_id"] == "m2m-client"
        assert cc_claims["azp"] == "m2m-client"
        assert cc_claims["scope"] == "mcp:tools"
        assert "email" not in cc_claims
        assert pyjwt.get_unverified_header(cc_body["access_token"])["typ"] == "at+jwt"
        assert cc_body.get("refresh_token") is None
        assert cc_body["token_type"] == "Bearer"

        # client_access_policy=disabled does not block M2M with an active grant,
        # but denies user-delegated flows.
        asyncio.run(
            service.update_server(
                server.resource_server_id,
                {"client_access_policy": "disabled"},
                actor_id="admin-1",
            )
        )
        cc_ok = bound_app.post(
            "/oauth2/token",
            data={
                "grant_type": "client_credentials",
                "client_id": "m2m-client",
                "client_secret": "secret-placeholder",
                "scope": "mcp:tools",
                "resource": RESOURCE_URI,
            },
        )
        assert cc_ok.status_code == 200, cc_ok.text
        res, _v, _s = _authorize(
            bound_app,
            test_settings,
            oauth_client_id="m2m-client",
            email=user.email,
        )
        assert res.status_code == 302
        assert "error=invalid_target" in res.headers["location"]

        # Revoked grant tombstone denies all bound flows (no any_client fallback)
        # until explicit re-grant.
        asyncio.run(service.revoke_grant(server.resource_server_id, "m2m-client", actor_id="admin-1"))
        cc_rev = bound_app.post(
            "/oauth2/token",
            data={
                "grant_type": "client_credentials",
                "client_id": "m2m-client",
                "client_secret": "secret-placeholder",
                "scope": "mcp:tools",
                "resource": RESOURCE_URI,
            },
        )
        assert cc_rev.status_code == 400, cc_rev.text
        assert cc_rev.json()["error"] == "invalid_target"

    def test_consent_isolation_and_delta(self, bound_app, test_settings, storage):
        _create_resource_server(test_settings)
        _create_resource_server(
            test_settings,
            name="Other Resource",
            resource_uri="https://other.example.com/mcp",
            allowed_scopes=[{"name": "mcp:tools", "description": "Other tools"}],
        )
        oauth_client = _create_client(test_settings)
        user = _make_user(test_settings, storage)

        # Approve first request and remember consent for the first resource.
        res, _v, _s = _authorize(
            bound_app,
            test_settings,
            oauth_client_id=oauth_client.client_id,
            email=user.email,
            scope="mcp:tools openid",
        )
        body = res.json()
        assert body["consent_required"] is True
        first_session = body["session_token"]
        _approve(bound_app, first_session, remember="true")

        # Subset request does not re-prompt.
        res, _v, _s = _authorize(
            bound_app,
            test_settings,
            oauth_client_id=oauth_client.client_id,
            email=user.email,
            scope="mcp:tools",
        )
        assert res.status_code == 200
        body = res.json()
        assert body.get("redirect_url") and "code=" in body["redirect_url"]

        # Another resource is not covered by the first consent.
        res, _v, _s = _authorize(
            bound_app,
            test_settings,
            oauth_client_id=oauth_client.client_id,
            email=user.email,
            resource="https://other.example.com/mcp",
            scope="mcp:tools",
        )
        assert res.status_code == 200
        body = res.json()
        assert body["consent_required"] is True
        assert body["resource"]["name"] == "Other Resource"

        # prompt=none without matching bound consent -> consent_required.
        _verifier, challenge = _pkce_pair()
        res = bound_app.post(
            "/api/oauth2/authorize",
            data={
                "client_id": oauth_client.client_id,
                "redirect_uri": REDIRECT_URI,
                "response_type": "code",
                "scope": "files:read",
                "state": secrets.token_urlsafe(32),
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                "prompt": "none",
                "resource": RESOURCE_URI,
            },
        )
        assert res.status_code == 302, res.text
        assert "error=consent_required" in res.headers["location"]

    def test_bound_par_roundtrip_and_lifetime_override(self, bound_app, test_settings, storage, jwt_service):
        server = _create_resource_server(test_settings, access_token_lifetime=600)
        oauth_client = _create_client(test_settings, access_token_lifetime=3600)
        user = _make_user(test_settings, storage)
        verifier, challenge = _pkce_pair()
        state = secrets.token_urlsafe(32)
        pushed = bound_app.post(
            "/oauth2/par",
            data={
                "client_id": oauth_client.client_id,
                "redirect_uri": REDIRECT_URI,
                "scope": "mcp:tools openid offline_access",
                "state": state,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                "resource": "HTTPS://MCP.Example.COM:443/mcp",
            },
        )
        assert pushed.status_code == 201, pushed.text
        request_uri = pushed.json()["request_uri"]
        res = bound_app.post(
            "/api/oauth2/authorize",
            data={
                "client_id": oauth_client.client_id,
                "redirect_uri": REDIRECT_URI,
                "request_uri": request_uri,
                "email": user.email,
                "password": PASSWORD,
            },
        )
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["consent_required"] is True
        assert body["resource"]["resource_server_id"] == server.resource_server_id
        code = _code_from_redirect(_approve(bound_app, body["session_token"]))
        tok = _token(
            bound_app,
            client_id=oauth_client.client_id,
            code=code,
            verifier=verifier,
            resource=RESOURCE_URI,
        )
        assert tok.status_code == 200, tok.text
        payload = tok.json()
        assert payload["expires_in"] == 600
        claims = pyjwt.decode(payload["access_token"], options={"verify_signature": False})
        assert claims["exp"] - claims["iat"] == 600
        decoded = asyncio.run(jwt_service.decode_token(payload["access_token"]))
        assert decoded is not None
        assert decoded.email is None
        assert decoded.client_id == oauth_client.client_id
        assert decoded.typ == "at+jwt"

    def test_bound_refresh_live_policy_revocation_does_not_rotate(self, bound_app, test_settings, storage):
        server = _create_resource_server(test_settings)
        oauth_client = _create_client(test_settings)
        user = _make_user(test_settings, storage)
        res, verifier, _s = _authorize(
            bound_app,
            test_settings,
            oauth_client_id=oauth_client.client_id,
            email=user.email,
        )
        code = _code_from_redirect(_approve(bound_app, res.json()["session_token"]))
        tok = _token(
            bound_app,
            client_id=oauth_client.client_id,
            code=code,
            verifier=verifier,
            resource=RESOURCE_URI,
        )
        assert tok.status_code == 200, tok.text
        refresh_token = tok.json()["refresh_token"]

        # Revoke the consent: refresh returns invalid_grant and does not rotate.
        consents = asyncio.run(
            OAuth2ConsentService(settings=test_settings).list_user_consents(user.id)
        )
        bound_consent = next(
            c for c in consents if c.resource_server_id == server.resource_server_id
        )
        assert asyncio.run(
            OAuth2ConsentService(settings=test_settings).revoke_consent(bound_consent.consent_id)
        )
        refreshed = bound_app.post(
            "/oauth2/token",
            data={
                "grant_type": "refresh_token",
                "client_id": oauth_client.client_id,
                "refresh_token": refresh_token,
                "resource": RESOURCE_URI,
            },
        )
        assert refreshed.status_code == 400, refreshed.text
        assert refreshed.json()["error"] == "invalid_grant"

    def test_legacy_code_rejects_resource_upgrade(self, bound_app, test_settings, storage):
        _create_resource_server(test_settings)
        oauth_client = _create_client(test_settings)
        user = _make_user(test_settings, storage)
        res, verifier, _s = _authorize(
            bound_app,
            test_settings,
            oauth_client_id=oauth_client.client_id,
            email=user.email,
            resource=None,
            scope="openid read",
        )
        code = _code_from_redirect(_approve(bound_app, res.json()["session_token"]))
        upgraded = _token(
            bound_app,
            client_id=oauth_client.client_id,
            code=code,
            verifier=verifier,
            resource=RESOURCE_URI,
        )
        assert upgraded.status_code == 400, upgraded.text
        assert upgraded.json()["error"] == "invalid_target"
        # Code remains unconsumed and still works without resource.
        ok = _token(
            bound_app,
            client_id=oauth_client.client_id,
            code=code,
            verifier=verifier,
            resource=None,
        )
        assert ok.status_code == 200, ok.text


    def test_bound_code_exchange_live_grant_tombstone_no_fallback_and_regrant(
        self, bound_app, test_settings, storage
    ):
        server = _create_resource_server(test_settings, client_access_policy="any_client")
        service = ResourceServerService(settings=test_settings)
        oauth_client = _create_client(test_settings)
        user = _make_user(test_settings, storage)
        res, verifier, _s = _authorize(
            bound_app,
            test_settings,
            oauth_client_id=oauth_client.client_id,
            email=user.email,
        )
        code = _code_from_redirect(_approve(bound_app, res.json()["session_token"]))

        # Active grant, then revoke -> tombstone must deny the code exchange
        # with no any_client fallback, leaving the code unconsumed.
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
        revoked = _token(
            bound_app,
            client_id=oauth_client.client_id,
            code=code,
            verifier=verifier,
            resource=RESOURCE_URI,
        )
        assert revoked.status_code == 400, revoked.text
        assert revoked.json()["error"] == "invalid_target"

        # Explicit re-grant restores access; the code was not consumed.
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
        ok = _token(
            bound_app,
            client_id=oauth_client.client_id,
            code=code,
            verifier=verifier,
            resource=RESOURCE_URI,
        )
        assert ok.status_code == 200, ok.text
        claims = pyjwt.decode(ok.json()["access_token"], options={"verify_signature": False})
        assert claims["aud"] == RESOURCE_URI

    def test_bound_code_exchange_live_consent_recovery(
        self, bound_app, test_settings, storage
    ):
        server = _create_resource_server(test_settings)
        oauth_client = _create_client(test_settings)
        user = _make_user(test_settings, storage)
        res, verifier, _s = _authorize(
            bound_app,
            test_settings,
            oauth_client_id=oauth_client.client_id,
            email=user.email,
        )
        code = _code_from_redirect(_approve(bound_app, res.json()["session_token"]))

        consent_service = OAuth2ConsentService(settings=test_settings)
        consents = asyncio.run(consent_service.list_user_consents(user.id))
        bound_consent = next(
            c for c in consents if c.resource_server_id == server.resource_server_id
        )
        asyncio.run(consent_service.revoke_consent(bound_consent.consent_id))
        revoked = _token(
            bound_app,
            client_id=oauth_client.client_id,
            code=code,
            verifier=verifier,
            resource=RESOURCE_URI,
        )
        assert revoked.status_code == 400, revoked.text
        assert revoked.json()["error"] == "invalid_target"

        asyncio.run(
            consent_service.create_consent(
                user_id=user.id,
                client_id=oauth_client.client_id,
                scopes=["mcp:tools", "openid", "offline_access"],
                resource_server_id=server.resource_server_id,
                resource_uri=RESOURCE_URI,
            )
        )
        ok = _token(
            bound_app,
            client_id=oauth_client.client_id,
            code=code,
            verifier=verifier,
            resource=RESOURCE_URI,
        )
        assert ok.status_code == 200, ok.text

    def test_bound_refresh_live_policy_grant_and_server_state_matrix(
        self, bound_app, test_settings, storage, oauth_client_storage
    ):
        server = _create_resource_server(test_settings, client_access_policy="any_client")
        service = ResourceServerService(settings=test_settings)
        oauth_client = _create_client(test_settings)
        user = _make_user(test_settings, storage)
        res, verifier, _s = _authorize(
            bound_app,
            test_settings,
            oauth_client_id=oauth_client.client_id,
            email=user.email,
        )
        code = _code_from_redirect(_approve(bound_app, res.json()["session_token"]))
        tok = _token(
            bound_app,
            client_id=oauth_client.client_id,
            code=code,
            verifier=verifier,
            resource=RESOURCE_URI,
        )
        assert tok.status_code == 200, tok.text
        refresh_token = tok.json()["refresh_token"]

        def refresh(token_value: str):
            return bound_app.post(
                "/oauth2/token",
                data={
                    "grant_type": "refresh_token",
                    "client_id": oauth_client.client_id,
                    "refresh_token": token_value,
                    "resource": RESOURCE_URI,
                },
            )

        # Active grant then revoke tombstone: invalid_grant, no rotation.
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
        revoked = refresh(refresh_token)
        assert revoked.status_code == 400, revoked.text
        assert revoked.json()["error"] == "invalid_grant"

        # Explicit re-grant -> same refresh token still works (unconsumed).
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
        ok = refresh(refresh_token)
        assert ok.status_code == 200, ok.text
        refresh_token = ok.json()["refresh_token"]

        # Narrowed grant scopes -> invalid_grant; restore -> rotates.
        asyncio.run(
            service.create_or_update_grant(
                server.resource_server_id,
                ResourceServerClientGrantCreate(
                    client_id=oauth_client.client_id,
                    scopes=["files:read"],
                    allow_user_delegation=True,
                    allow_client_credentials=False,
                ),
                actor_id="admin-1",
            )
        )
        narrowed = refresh(refresh_token)
        assert narrowed.status_code == 400, narrowed.text
        assert narrowed.json()["error"] == "invalid_grant"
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
        ok = refresh(refresh_token)
        assert ok.status_code == 200, ok.text
        refresh_token = ok.json()["refresh_token"]

        # client_access_policy=disabled -> invalid_grant for user-delegated
        # refresh; restore -> works.
        asyncio.run(
            service.update_server(
                server.resource_server_id,
                {"client_access_policy": "disabled"},
                actor_id="admin-1",
            )
        )
        disabled = refresh(refresh_token)
        assert disabled.status_code == 400, disabled.text
        assert disabled.json()["error"] == "invalid_grant"
        asyncio.run(
            service.update_server(
                server.resource_server_id,
                {"client_access_policy": "any_client"},
                actor_id="admin-1",
            )
        )
        ok = refresh(refresh_token)
        assert ok.status_code == 200, ok.text
        refresh_token = ok.json()["refresh_token"]

        # is_active=false -> invalid_grant; enable -> works.
        asyncio.run(service.disable_server(server.resource_server_id, actor_id="admin-1"))
        inactive = refresh(refresh_token)
        assert inactive.status_code == 400, inactive.text
        assert inactive.json()["error"] == "invalid_grant"
        asyncio.run(service.enable_server(server.resource_server_id, actor_id="admin-1"))
        ok = refresh(refresh_token)
        assert ok.status_code == 200, ok.text
        refresh_token = ok.json()["refresh_token"]

        # Disabled OAuth client on a bound refresh -> invalid_grant (live
        # policy), not a generic invalid_client.
        disabled_client = asyncio.run(
            oauth_client_storage.get_client(oauth_client.client_id)
        )
        assert disabled_client is not None
        disabled_client.is_active = False
        asyncio.run(oauth_client_storage.update_client(disabled_client))
        client_disabled = refresh(refresh_token)
        assert client_disabled.status_code == 400, client_disabled.text
        assert client_disabled.json()["error"] == "invalid_grant"

    def test_bound_refresh_consent_scope_grant_flag_user_and_offline_matrix(
        self, bound_app, test_settings, storage, jwt_service
    ):
        server = _create_resource_server(test_settings, client_access_policy="any_client")
        service = ResourceServerService(settings=test_settings)
        oauth_client = _create_client(test_settings)
        user = _make_user(test_settings, storage)
        res, verifier, _s = _authorize(
            bound_app,
            test_settings,
            oauth_client_id=oauth_client.client_id,
            email=user.email,
        )
        code = _code_from_redirect(_approve(bound_app, res.json()["session_token"]))
        tok = _token(
            bound_app,
            client_id=oauth_client.client_id,
            code=code,
            verifier=verifier,
            resource=RESOURCE_URI,
        )
        assert tok.status_code == 200, tok.text
        access_token = tok.json()["access_token"]
        refresh_token = tok.json()["refresh_token"]

        def refresh(token_value: str):
            return bound_app.post(
                "/oauth2/token",
                data={
                    "grant_type": "refresh_token",
                    "client_id": oauth_client.client_id,
                    "refresh_token": token_value,
                    "resource": RESOURCE_URI,
                },
            )

        # Consent reduced to fewer scopes -> invalid_grant, no rotation.
        consent_service = OAuth2ConsentService(settings=test_settings)
        consents = asyncio.run(consent_service.list_user_consents(user.id))
        bound_consent = next(
            c for c in consents if c.resource_server_id == server.resource_server_id
        )
        original_scopes = list(bound_consent.scopes)
        bound_consent.scopes = ["files:read"]
        asyncio.run(consent_service.repository.update(bound_consent))
        reduced = refresh(refresh_token)
        assert reduced.status_code == 400, reduced.text
        assert reduced.json()["error"] == "invalid_grant"
        bound_consent.scopes = original_scopes
        asyncio.run(consent_service.repository.update(bound_consent))
        # The same refresh token is still unconsumed and rotates now.
        ok = refresh(refresh_token)
        assert ok.status_code == 200, ok.text
        refresh_token = ok.json()["refresh_token"]

        # Scope removed from Resource Server -> invalid_grant; restore -> rotates.
        asyncio.run(
            service.update_server(
                server.resource_server_id,
                {"allowed_scopes": [{"name": "files:read", "description": "Read files"}]},
                actor_id="admin-1",
            )
        )
        removed = refresh(refresh_token)
        assert removed.status_code == 400, removed.text
        assert removed.json()["error"] == "invalid_grant"
        asyncio.run(
            service.update_server(
                server.resource_server_id,
                {
                    "allowed_scopes": [
                        {"name": "mcp:tools", "description": "Call MCP tools"},
                        {"name": "files:read", "description": "Read files"},
                    ]
                },
                actor_id="admin-1",
            )
        )
        ok = refresh(refresh_token)
        assert ok.status_code == 200, ok.text
        refresh_token = ok.json()["refresh_token"]

        # Active grant with allow_user_delegation=false -> invalid_grant;
        # restore -> rotates.
        asyncio.run(
            service.create_or_update_grant(
                server.resource_server_id,
                ResourceServerClientGrantCreate(
                    client_id=oauth_client.client_id,
                    scopes=["mcp:tools"],
                    allow_user_delegation=False,
                    allow_client_credentials=True,
                ),
                actor_id="admin-1",
            )
        )
        flag_off = refresh(refresh_token)
        assert flag_off.status_code == 400, flag_off.text
        assert flag_off.json()["error"] == "invalid_grant"
        asyncio.run(
            service.create_or_update_grant(
                server.resource_server_id,
                ResourceServerClientGrantCreate(
                    client_id=oauth_client.client_id,
                    scopes=["mcp:tools"],
                    allow_user_delegation=True,
                    allow_client_credentials=True,
                ),
                actor_id="admin-1",
            )
        )
        ok = refresh(refresh_token)
        assert ok.status_code == 200, ok.text
        refresh_token = ok.json()["refresh_token"]

        # Disabled user -> invalid_grant; re-enable -> rotates.
        user.is_active = False
        asyncio.run(storage.update_user(user))
        disabled_user = refresh(refresh_token)
        assert disabled_user.status_code == 400, disabled_user.text
        assert disabled_user.json()["error"] == "invalid_grant"
        user.is_active = True
        asyncio.run(storage.update_user(user))
        ok = refresh(refresh_token)
        assert ok.status_code == 200, ok.text
        access_token = ok.json()["access_token"]
        refresh_token = ok.json()["refresh_token"]

        # Offline/signature-only verifier still accepts the unexpired bound
        # JWT after live-policy events (no grant_id cascade v1).
        offline_payload = jwt_service._decode_token(access_token)
        assert offline_payload is not None
        assert offline_payload["aud"] == RESOURCE_URI
        assert pyjwt.get_unverified_header(access_token)["typ"] == "at+jwt"

        # Revoking the refresh token blocks future refresh (no rotation) while
        # the already-issued access token stays valid offline until exp.
        from authglow.services.refresh_token import RefreshTokenService

        assert asyncio.run(
            RefreshTokenService().revoke_token(refresh_token, reason="test revoke")
        )
        revoked = refresh(refresh_token)
        assert revoked.status_code == 400, revoked.text
        assert revoked.json()["error"] == "invalid_grant"
        assert jwt_service._decode_token(access_token) is not None

    def test_bound_refresh_deleted_resource_tombstone_is_invalid_grant(
        self, bound_app, test_settings, storage
    ):
        server = _create_resource_server(test_settings)
        oauth_client = _create_client(test_settings)
        user = _make_user(test_settings, storage)
        res, verifier, _s = _authorize(
            bound_app,
            test_settings,
            oauth_client_id=oauth_client.client_id,
            email=user.email,
        )
        code = _code_from_redirect(_approve(bound_app, res.json()["session_token"]))
        tok = _token(
            bound_app,
            client_id=oauth_client.client_id,
            code=code,
            verifier=verifier,
            resource=RESOURCE_URI,
        )
        assert tok.status_code == 200, tok.text
        refresh_token = tok.json()["refresh_token"]

        consent_service = OAuth2ConsentService(settings=test_settings)
        for consent in asyncio.run(consent_service.list_user_consents(user.id)):
            if consent.resource_server_id == server.resource_server_id:
                asyncio.run(consent_service.revoke_consent(consent.consent_id))
        asyncio.run(
            ResourceServerService(settings=test_settings).delete_server(
                server.resource_server_id, actor_id="admin-1"
            )
        )
        refreshed = bound_app.post(
            "/oauth2/token",
            data={
                "grant_type": "refresh_token",
                "client_id": oauth_client.client_id,
                "refresh_token": refresh_token,
                "resource": RESOURCE_URI,
            },
        )
        assert refreshed.status_code == 400, refreshed.text
        assert refreshed.json()["error"] == "invalid_grant"

    def test_bound_client_credentials_dpop_disabled_and_legacy_claims(
        self, bound_app, test_settings, storage
    ):
        from authglow.services.jwt import INTERNAL_AUDIENCE

        server = _create_resource_server(test_settings, client_access_policy="disabled")
        service = ResourceServerService(settings=test_settings)
        conf_client = _create_client(
            test_settings,
            client_id="m2m-bound-client",
            is_confidential=True,
            token_endpoint_auth_method="client_secret_post",
            allowed_scopes=["read"],
        )
        asyncio.run(
            service.create_or_update_grant(
                server.resource_server_id,
                ResourceServerClientGrantCreate(
                    client_id=conf_client.client_id,
                    scopes=["mcp:tools"],
                    allow_user_delegation=False,
                    allow_client_credentials=True,
                ),
                actor_id="admin-1",
            )
        )

        def cc(client_id: str, *, resource=None, extra_headers=None, scope="mcp:tools"):
            data = {
                "grant_type": "client_credentials",
                "client_id": client_id,
                "client_secret": "secret-placeholder",
                "scope": scope,
            }
            if resource is not None:
                data["resource"] = resource
            return bound_app.post("/oauth2/token", data=data, headers=extra_headers or {})

        # Valid M2M grant works even under client_access_policy=disabled.
        valid = cc(conf_client.client_id, resource=RESOURCE_URI)
        assert valid.status_code == 200, valid.text
        # DPoP proof header is rejected for bound client_credentials.
        dpop_header = cc(
            conf_client.client_id,
            resource=RESOURCE_URI,
            extra_headers={"DPoP": "fake-proof"},
        )
        assert dpop_header.status_code == 400, dpop_header.text
        assert dpop_header.json()["error"] == "invalid_request"

        # A dpop_bound client requesting resource is invalid_request too.
        dpop_client = _create_client(
            test_settings,
            client_id="m2m-dpop-client",
            is_confidential=True,
            token_endpoint_auth_method="client_secret_post",
            dpop_bound=True,
            allowed_scopes=["read"],
        )
        asyncio.run(
            service.create_or_update_grant(
                server.resource_server_id,
                ResourceServerClientGrantCreate(
                    client_id=dpop_client.client_id,
                    scopes=["mcp:tools"],
                    allow_user_delegation=False,
                    allow_client_credentials=True,
                ),
                actor_id="admin-1",
            )
        )
        dpop_bound = cc(dpop_client.client_id, resource=RESOURCE_URI)
        assert dpop_bound.status_code == 400, dpop_bound.text
        assert dpop_bound.json()["error"] == "invalid_request"

        # is_active=false blocks M2M even with policy=disabled.
        asyncio.run(service.disable_server(server.resource_server_id, actor_id="admin-1"))
        inactive = cc(conf_client.client_id, resource=RESOURCE_URI)
        assert inactive.status_code == 400, inactive.text
        assert inactive.json()["error"] == "invalid_target"
        asyncio.run(service.enable_server(server.resource_server_id, actor_id="admin-1"))

        # Legacy client_credentials without resource keeps external behavior:
        # aud=authglow-internal, client_id claim set, typ=JWT, no refresh.
        legacy = cc(conf_client.client_id, scope="read")
        assert legacy.status_code == 200, legacy.text
        legacy_body = legacy.json()
        assert legacy_body["token_type"] == "Bearer"
        assert legacy_body.get("refresh_token") is None
        assert pyjwt.get_unverified_header(legacy_body["access_token"])["typ"] == "JWT"
        legacy_claims = pyjwt.decode(
            legacy_body["access_token"], options={"verify_signature": False}
        )
        assert legacy_claims["aud"] == INTERNAL_AUDIENCE
        assert legacy_claims["client_id"] == conf_client.client_id

        # Non-bound legacy client_credentials ignores a DPoP header as before.
        legacy_with_header = cc(
            conf_client.client_id,
            scope="read",
            extra_headers={"DPoP": "fake-proof"},
        )
        assert legacy_with_header.status_code == 200, legacy_with_header.text


def _par_submit(
    client,
    *,
    oauth_client_id: str,
    resources=None,
    scope: str = "mcp:tools openid offline_access",
    headers: dict | None = None,
):
    verifier, challenge = _pkce_pair()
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
    if resources is not None:
        if isinstance(resources, str):
            resources = [resources]
        for value in resources:
            data.append(("resource", value))
    response = client.post(
        "/oauth2/par",
        content=urlencode(data),
        headers={"Content-Type": "application/x-www-form-urlencoded", **(headers or {})},
    )
    return response, verifier, state


def _device_authorize(
    client,
    *,
    oauth_client_id: str,
    scope: str = "mcp:tools openid offline_access",
    resources=None,
    headers: dict | None = None,
):
    data: list[tuple[str, str]] = [
        ("client_id", oauth_client_id),
        ("scope", scope),
    ]
    if resources is not None:
        if isinstance(resources, str):
            resources = [resources]
        for value in resources:
            data.append(("resource", value))
    return client.post(
        "/oauth2/device/authorize",
        content=urlencode(data),
        headers={"Content-Type": "application/x-www-form-urlencoded", **(headers or {})},
    )


def _device_token(client, *, client_id: str, device_code: str, resource=None):
    data: list[tuple[str, str]] = [
        ("grant_type", DEVICE_GRANT),
        ("client_id", client_id),
        ("device_code", device_code),
    ]
    if resource is not None:
        if isinstance(resource, list):
            for value in resource:
                data.append(("resource", value))
        else:
            data.append(("resource", resource))
    return client.post(
        "/oauth2/token",
        content=urlencode(data),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )


def _par_files(test_settings) -> list[Path]:
    root = Path(test_settings.storage_path) / "par_requests"
    return list(root.glob("*.json")) if root.exists() else []


def _device_auths(test_settings):
    from authglow.services.device_auth import DeviceAuthorizationService

    return asyncio.run(DeviceAuthorizationService(settings=test_settings).list_all())


class TestBoundPARFlow:
    def test_par_repeated_identical_resource_canonicalizes_and_restores(
        self, bound_app, test_settings, storage
    ):
        from authglow.models.par import PushedAuthorizationRequest
        from authglow.repositories.file.par import FilePushedAuthorizationRequestRepository

        server = _create_resource_server(test_settings)
        oauth_client = _create_client(test_settings)
        user = _make_user(test_settings, storage)

        pushed, _verifier, _state = _par_submit(
            bound_app,
            oauth_client_id=oauth_client.client_id,
            resources=["HTTPS://MCP.Example.COM:443/mcp", RESOURCE_URI],
        )
        assert pushed.status_code == 201, pushed.text
        request_uri = pushed.json()["request_uri"]
        request_id = PushedAuthorizationRequest.request_id_from_uri(request_uri)
        stored = asyncio.run(
            FilePushedAuthorizationRequestRepository(settings=test_settings).get_by_request_id(
                request_id
            )
        )
        assert stored is not None
        assert stored.resource_uri == RESOURCE_URI
        assert stored.resource_server_id == server.resource_server_id

        res = bound_app.post(
            "/api/oauth2/authorize",
            data={
                "client_id": oauth_client.client_id,
                "redirect_uri": REDIRECT_URI,
                "request_uri": request_uri,
                "resource": "HTTPS://MCP.Example.COM:443/mcp",
                "email": user.email,
                "password": PASSWORD,
            },
        )
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["consent_required"] is True
        assert body["resource"]["resource_server_id"] == server.resource_server_id

    def test_par_rejects_invalid_multiple_and_tombstoned_resources(
        self, bound_app, test_settings
    ):
        server = _create_resource_server(test_settings)
        oauth_client = _create_client(test_settings)
        before = len(_par_files(test_settings))

        distinct, _v, _s = _par_submit(
            bound_app,
            oauth_client_id=oauth_client.client_id,
            resources=[RESOURCE_URI, "https://other.example.com/mcp"],
        )
        assert distinct.status_code == 400, distinct.text
        assert distinct.json()["error"] == "invalid_target"

        for value in (
            "not-a-uri",
            "https://mcp.example.com/a%2fb",
            "https://mcp.example.com/a%5Cb",
            "https://mcp.example.com/a%2",
            "https://unknown.example.com/mcp",
        ):
            res, _v, _s = _par_submit(
                bound_app,
                oauth_client_id=oauth_client.client_id,
                resources=value,
            )
            assert res.status_code == 400, (value, res.text)
            assert res.json()["error"] == "invalid_target", value

        doomed = _create_resource_server(
            test_settings,
            name="Doomed",
            resource_uri="https://tombstoned.example.com/mcp",
        )
        asyncio.run(
            ResourceServerService(settings=test_settings).delete_server(
                doomed.resource_server_id, actor_id="admin-1"
            )
        )
        tomb, _v, _s = _par_submit(
            bound_app,
            oauth_client_id=oauth_client.client_id,
            resources="https://tombstoned.example.com/mcp",
        )
        assert tomb.status_code == 400, tomb.text
        assert tomb.json()["error"] == "invalid_target"
        assert len(_par_files(test_settings)) == before

        # Server variable remains used so failures in setup are obvious.
        assert server.resource_server_id

    def test_par_rejects_revoked_grant_policy_disabled_and_bound_dpop(
        self, bound_app, test_settings
    ):
        server = _create_resource_server(test_settings, client_access_policy="any_client")
        service = ResourceServerService(settings=test_settings)
        oauth_client = _create_client(test_settings)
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
        before = len(_par_files(test_settings))
        revoked, _v, _s = _par_submit(
            bound_app,
            oauth_client_id=oauth_client.client_id,
            resources=RESOURCE_URI,
        )
        assert revoked.status_code == 400, revoked.text
        assert revoked.json()["error"] == "invalid_target"
        assert len(_par_files(test_settings)) == before

        # Re-grant then disable the resource server policy for user-delegated flows.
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
            service.update_server(
                server.resource_server_id,
                {"client_access_policy": "disabled"},
                actor_id="admin-1",
            )
        )
        disabled, _v, _s = _par_submit(
            bound_app,
            oauth_client_id=oauth_client.client_id,
            resources=RESOURCE_URI,
        )
        assert disabled.status_code == 400, disabled.text
        assert disabled.json()["error"] == "invalid_target"

        asyncio.run(
            service.update_server(
                server.resource_server_id,
                {"client_access_policy": "any_client"},
                actor_id="admin-1",
            )
        )

        # A bound PAR from a dpop_bound client is invalid_request, stores nothing.
        dpop_client = _create_client(test_settings, client_id="dpop-par-client", dpop_bound=True)
        before = len(_par_files(test_settings))
        dpop, _v, _s = _par_submit(
            bound_app,
            oauth_client_id=dpop_client.client_id,
            resources=RESOURCE_URI,
        )
        assert dpop.status_code == 400, dpop.text
        assert dpop.json()["error"] == "invalid_request"
        assert len(_par_files(test_settings)) == before

        # A DPoP proof header on a bound PAR is also rejected.
        dpop_header, _v, _s = _par_submit(
            bound_app,
            oauth_client_id=oauth_client.client_id,
            resources=RESOURCE_URI,
            headers={"DPoP": "header-proof"},
        )
        assert dpop_header.status_code == 400, dpop_header.text
        assert dpop_header.json()["error"] == "invalid_request"
        assert len(_par_files(test_settings)) == before

    def test_par_restore_rechecks_live_policy(self, bound_app, test_settings):
        server = _create_resource_server(
            test_settings,
            name="Ephemeral",
            resource_uri="https://ephemeral.example.com/mcp",
        )
        oauth_client = _create_client(test_settings)
        pushed, _v, _s = _par_submit(
            bound_app,
            oauth_client_id=oauth_client.client_id,
            resources="https://ephemeral.example.com/mcp",
            scope="mcp:tools",
        )
        assert pushed.status_code == 201, pushed.text
        asyncio.run(
            ResourceServerService(settings=test_settings).disable_server(
                server.resource_server_id, actor_id="admin-1"
            )
        )
        res = bound_app.post(
            "/api/oauth2/authorize",
            data={
                "client_id": oauth_client.client_id,
                "redirect_uri": REDIRECT_URI,
                "request_uri": pushed.json()["request_uri"],
            },
        )
        assert res.status_code == 302, res.text
        assert "error=invalid_target" in res.headers["location"]

    def test_par_binding_cannot_be_overridden_and_legacy_has_no_upgrade(
        self, bound_app, test_settings, storage
    ):
        _create_resource_server(test_settings)
        oauth_client = _create_client(test_settings)
        user = _make_user(test_settings, storage)

        bound, verifier, _state = _par_submit(
            bound_app,
            oauth_client_id=oauth_client.client_id,
            resources=RESOURCE_URI,
        )
        assert bound.status_code == 201, bound.text
        mismatch = bound_app.post(
            "/api/oauth2/authorize",
            data={
                "client_id": oauth_client.client_id,
                "redirect_uri": REDIRECT_URI,
                "request_uri": bound.json()["request_uri"],
                "resource": "https://other.example.com/mcp",
                "email": user.email,
                "password": PASSWORD,
            },
        )
        assert mismatch.status_code == 302, mismatch.text
        assert "error=invalid_target" in mismatch.headers["location"]

        bound_ok, verifier, _state = _par_submit(
            bound_app,
            oauth_client_id=oauth_client.client_id,
            resources=RESOURCE_URI,
        )
        assert bound_ok.status_code == 201, bound_ok.text
        missing = bound_app.post(
            "/api/oauth2/authorize",
            data={
                "client_id": oauth_client.client_id,
                "redirect_uri": REDIRECT_URI,
                "request_uri": bound_ok.json()["request_uri"],
                "email": user.email,
                "password": PASSWORD,
            },
        )
        assert missing.status_code == 200, missing.text
        assert missing.json()["consent_required"] is True
        assert missing.json()["resource"]["resource_uri"] == RESOURCE_URI

        legacy, _verifier, _state = _par_submit(
            bound_app,
            oauth_client_id=oauth_client.client_id,
            resources=None,
            scope="openid read",
        )
        assert legacy.status_code == 201, legacy.text
        upgrade = bound_app.post(
            "/api/oauth2/authorize",
            data={
                "client_id": oauth_client.client_id,
                "redirect_uri": REDIRECT_URI,
                "request_uri": legacy.json()["request_uri"],
                "resource": RESOURCE_URI,
                "email": user.email,
                "password": PASSWORD,
            },
        )
        assert upgrade.status_code == 302, upgrade.text
        assert "error=invalid_target" in upgrade.headers["location"]


class TestBoundDeviceFlow:
    def test_bound_device_flow_displays_resource_and_issues_bound_token(
        self, bound_app, test_settings, storage
    ):
        from authglow.api import device_auth as device_mod
        from authglow.services.device_auth import DeviceAuthorizationService

        server = _create_resource_server(test_settings, access_token_lifetime=600)
        oauth_client = _create_client(
            test_settings,
            grant_types=["authorization_code", "refresh_token", DEVICE_GRANT],
            access_token_lifetime=3600,
        )
        user = _make_user(test_settings, storage)
        bound_app.app.dependency_overrides[device_mod.get_current_user] = lambda: user

        authorized = _device_authorize(
            bound_app,
            oauth_client_id=oauth_client.client_id,
            resources="HTTPS://MCP.Example.COM:443/mcp",
        )
        assert authorized.status_code == 200, authorized.text
        device_body = authorized.json()
        device_code = device_body["device_code"]
        user_code = device_body["user_code"]

        stored = asyncio.run(
            DeviceAuthorizationService(settings=test_settings).verify_user_code(user_code)
        )
        assert stored is not None
        assert stored.resource_server_id == server.resource_server_id
        assert stored.resource_uri == RESOURCE_URI
        assert stored.scope == "mcp:tools openid offline_access"

        verify = bound_app.post("/api/oauth2/device/verify", json={"user_code": user_code})
        assert verify.status_code == 200, verify.text
        verify_body = verify.json()
        assert verify_body["client_id"] == oauth_client.client_id
        assert verify_body["resource_server_id"] == server.resource_server_id
        assert verify_body["resource_uri"] == RESOURCE_URI
        assert verify_body["resource"]["name"] == "MCP Example"
        assert verify_body["resource"]["resource_uri"] == RESOURCE_URI
        assert verify_body["resource"]["host"] == "mcp.example.com"

        approve = bound_app.post("/api/oauth2/device/approve", json={"user_code": user_code})
        assert approve.status_code == 200, approve.text

        missing = _device_token(
            bound_app,
            client_id=oauth_client.client_id,
            device_code=device_code,
            resource=None,
        )
        assert missing.status_code == 400, missing.text
        assert missing.json()["error"] == "invalid_target"

        mismatch = _device_token(
            bound_app,
            client_id=oauth_client.client_id,
            device_code=device_code,
            resource="https://other.example.com/mcp",
        )
        assert mismatch.status_code == 400, mismatch.text
        assert mismatch.json()["error"] == "invalid_target"

        still_there = asyncio.run(
            DeviceAuthorizationService(settings=test_settings).verify_user_code(user_code)
        )
        assert still_there is not None and still_there.status == "authorized"

        tok = _device_token(
            bound_app,
            client_id=oauth_client.client_id,
            device_code=device_code,
            resource="HTTPS://MCP.Example.COM:443/mcp",
        )
        assert tok.status_code == 200, tok.text
        payload = tok.json()
        assert payload["token_type"] == "Bearer"
        assert payload["expires_in"] == 600
        assert payload.get("refresh_token")
        header = pyjwt.get_unverified_header(payload["access_token"])
        assert header["typ"] == "at+jwt"
        assert header["alg"] == "RS256"
        claims = pyjwt.decode(payload["access_token"], options={"verify_signature": False})
        assert claims["aud"] == RESOURCE_URI
        assert claims["client_id"] == oauth_client.client_id
        assert claims["azp"] == oauth_client.client_id
        assert claims["scope"] == "mcp:tools"
        assert "email" not in claims
        assert "cnf" not in claims
        assert claims["exp"] - claims["iat"] == 600

    def test_device_legacy_without_resource_is_unchanged(
        self, bound_app, test_settings, storage
    ):
        from authglow.api import device_auth as device_mod

        _create_resource_server(test_settings)
        oauth_client = _create_client(
            test_settings,
            grant_types=["authorization_code", "refresh_token", DEVICE_GRANT],
        )
        user = _make_user(test_settings, storage)
        bound_app.app.dependency_overrides[device_mod.get_current_user] = lambda: user

        authorized = _device_authorize(
            bound_app,
            oauth_client_id=oauth_client.client_id,
            resources=None,
            scope="openid read",
        )
        assert authorized.status_code == 200, authorized.text
        device_body = authorized.json()

        verify = bound_app.post(
            "/api/oauth2/device/verify", json={"user_code": device_body["user_code"]}
        )
        assert verify.status_code == 200, verify.text
        verify_body = verify.json()
        assert verify_body.get("resource") is None
        assert verify_body.get("resource_uri") is None
        assert verify_body.get("resource_server_id") is None

        approve = bound_app.post(
            "/api/oauth2/device/approve", json={"user_code": device_body["user_code"]}
        )
        assert approve.status_code == 200, approve.text

        upgraded = _device_token(
            bound_app,
            client_id=oauth_client.client_id,
            device_code=device_body["device_code"],
            resource=RESOURCE_URI,
        )
        assert upgraded.status_code == 400, upgraded.text
        assert upgraded.json()["error"] == "invalid_target"

        tok = _device_token(
            bound_app,
            client_id=oauth_client.client_id,
            device_code=device_body["device_code"],
            resource=None,
        )
        assert tok.status_code == 200, tok.text
        payload = tok.json()
        header = pyjwt.get_unverified_header(payload["access_token"])
        assert header["typ"] == "JWT"
        claims = pyjwt.decode(payload["access_token"], options={"verify_signature": False})
        assert claims["aud"] == oauth_client.client_id

    def test_bound_device_denial_preserves_binding(
        self, bound_app, test_settings, storage
    ):
        from authglow.api import device_auth as device_mod
        from authglow.services.device_auth import DeviceAuthorizationService

        _create_resource_server(test_settings, client_access_policy="any_client")
        oauth_client = _create_client(
            test_settings,
            grant_types=["authorization_code", "refresh_token", DEVICE_GRANT],
        )
        user = _make_user(test_settings, storage)
        bound_app.app.dependency_overrides[device_mod.get_current_user] = lambda: user

        authorized = _device_authorize(
            bound_app,
            oauth_client_id=oauth_client.client_id,
            resources=RESOURCE_URI,
        )
        assert authorized.status_code == 200, authorized.text
        device_body = authorized.json()
        deny = bound_app.post(
            "/api/oauth2/device/deny", json={"user_code": device_body["user_code"]}
        )
        assert deny.status_code == 200, deny.text
        stored = asyncio.run(
            DeviceAuthorizationService(settings=test_settings).verify_user_code(
                device_body["user_code"]
            )
        )
        assert stored is not None
        assert stored.status == "denied"
        assert stored.resource_uri == RESOURCE_URI
        poll = _device_token(
            bound_app,
            client_id=oauth_client.client_id,
            device_code=device_body["device_code"],
            resource=RESOURCE_URI,
        )
        assert poll.status_code == 400, poll.text
        assert poll.json()["error"] == "access_denied"

    def test_device_bound_rejects_dpop_tombstone_revoked_and_disabled(
        self, bound_app, test_settings
    ):
        server = _create_resource_server(test_settings, client_access_policy="any_client")
        service = ResourceServerService(settings=test_settings)
        oauth_client = _create_client(
            test_settings,
            grant_types=["authorization_code", "refresh_token", DEVICE_GRANT],
        )
        dpop_client = _create_client(
            test_settings,
            client_id="dpop-device-client",
            dpop_bound=True,
            grant_types=["authorization_code", "refresh_token", DEVICE_GRANT],
        )
        assert _device_auths(test_settings) == []

        dpop = _device_authorize(
            bound_app,
            oauth_client_id=dpop_client.client_id,
            resources=RESOURCE_URI,
        )
        assert dpop.status_code == 400, dpop.text
        assert dpop.json()["error"] == "invalid_request"
        assert _device_auths(test_settings) == []

        dpop_header = _device_authorize(
            bound_app,
            oauth_client_id=oauth_client.client_id,
            resources=RESOURCE_URI,
            headers={"DPoP": "header-proof"},
        )
        assert dpop_header.status_code == 400, dpop_header.text
        assert dpop_header.json()["error"] == "invalid_request"
        assert _device_auths(test_settings) == []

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
        revoked = _device_authorize(
            bound_app,
            oauth_client_id=oauth_client.client_id,
            resources=RESOURCE_URI,
        )
        assert revoked.status_code == 400, revoked.text
        assert revoked.json()["error"] == "invalid_target"
        assert _device_auths(test_settings) == []

        disabled_server = _create_resource_server(
            test_settings,
            name="Disabled Resource",
            resource_uri="https://disabled.example.com/mcp",
            client_access_policy="disabled",
        )
        disabled = _device_authorize(
            bound_app,
            oauth_client_id=oauth_client.client_id,
            resources="https://disabled.example.com/mcp",
        )
        assert disabled.status_code == 400, disabled.text
        assert disabled.json()["error"] == "invalid_target"
        assert _device_auths(test_settings) == []

        doomed = _create_resource_server(
            test_settings,
            name="Doomed Device",
            resource_uri="https://tombstoned-device.example.com/mcp",
        )
        asyncio.run(
            service.delete_server(doomed.resource_server_id, actor_id="admin-1")
        )
        tomb = _device_authorize(
            bound_app,
            oauth_client_id=oauth_client.client_id,
            resources="https://tombstoned-device.example.com/mcp",
        )
        assert tomb.status_code == 400, tomb.text
        assert tomb.json()["error"] == "invalid_target"
        assert _device_auths(test_settings) == []
        assert disabled_server.resource_server_id

    def test_device_token_live_policy_and_dpop_before_consumption(
        self, bound_app, test_settings, storage
    ):
        from authglow.api import device_auth as device_mod
        from authglow.services.device_auth import DeviceAuthorizationService

        server = _create_resource_server(test_settings, client_access_policy="any_client")
        service = ResourceServerService(settings=test_settings)
        oauth_client = _create_client(
            test_settings,
            grant_types=["authorization_code", "refresh_token", DEVICE_GRANT],
        )
        user = _make_user(test_settings, storage)
        bound_app.app.dependency_overrides[device_mod.get_current_user] = lambda: user

        authorized = _device_authorize(
            bound_app,
            oauth_client_id=oauth_client.client_id,
            resources=RESOURCE_URI,
        )
        assert authorized.status_code == 200, authorized.text
        device_body = authorized.json()
        approve = bound_app.post(
            "/api/oauth2/device/approve", json={"user_code": device_body["user_code"]}
        )
        assert approve.status_code == 200, approve.text

        asyncio.run(service.disable_server(server.resource_server_id, actor_id="admin-1"))
        disabled_poll = _device_token(
            bound_app,
            client_id=oauth_client.client_id,
            device_code=device_body["device_code"],
            resource=RESOURCE_URI,
        )
        assert disabled_poll.status_code == 400, disabled_poll.text
        assert disabled_poll.json()["error"] == "invalid_target"

        stored = asyncio.run(
            DeviceAuthorizationService(settings=test_settings).verify_user_code(
                device_body["user_code"]
            )
        )
        assert stored is not None and stored.status == "authorized"

        asyncio.run(service.enable_server(server.resource_server_id, actor_id="admin-1"))
        # A DPoP header on a bound poll is invalid_request and consumes nothing.
        dpop_poll = bound_app.post(
            "/oauth2/token",
            content=urlencode(
                [
                    ("grant_type", DEVICE_GRANT),
                    ("client_id", oauth_client.client_id),
                    ("device_code", device_body["device_code"]),
                    ("resource", RESOURCE_URI),
                ]
            ),
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "DPoP": "header-proof",
            },
        )
        assert dpop_poll.status_code == 400, dpop_poll.text
        assert dpop_poll.json()["error"] == "invalid_request"

        stored = asyncio.run(
            DeviceAuthorizationService(settings=test_settings).verify_user_code(
                device_body["user_code"]
            )
        )
        assert stored is not None and stored.status == "authorized"

        ok = _device_token(
            bound_app,
            client_id=oauth_client.client_id,
            device_code=device_body["device_code"],
            resource=RESOURCE_URI,
        )
        assert ok.status_code == 200, ok.text
        claims = pyjwt.decode(ok.json()["access_token"], options={"verify_signature": False})
        assert claims["aud"] == RESOURCE_URI

    def test_device_token_revoked_grant_tombstone_is_invalid_target(
        self, bound_app, test_settings, storage
    ):
        from authglow.api import device_auth as device_mod

        server = _create_resource_server(test_settings, client_access_policy="any_client")
        service = ResourceServerService(settings=test_settings)
        oauth_client = _create_client(
            test_settings,
            grant_types=["authorization_code", "refresh_token", DEVICE_GRANT],
        )
        user = _make_user(test_settings, storage)
        bound_app.app.dependency_overrides[device_mod.get_current_user] = lambda: user

        authorized = _device_authorize(
            bound_app,
            oauth_client_id=oauth_client.client_id,
            resources=RESOURCE_URI,
        )
        assert authorized.status_code == 200, authorized.text
        device_body = authorized.json()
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
        approve = bound_app.post(
            "/api/oauth2/device/approve", json={"user_code": device_body["user_code"]}
        )
        assert approve.status_code == 200, approve.text
        asyncio.run(
            service.revoke_grant(
                server.resource_server_id, oauth_client.client_id, actor_id="admin-1"
            )
        )
        revoked_poll = _device_token(
            bound_app,
            client_id=oauth_client.client_id,
            device_code=device_body["device_code"],
            resource=RESOURCE_URI,
        )
        assert revoked_poll.status_code == 400, revoked_poll.text
        assert revoked_poll.json()["error"] == "invalid_target"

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
        ok = _device_token(
            bound_app,
            client_id=oauth_client.client_id,
            device_code=device_body["device_code"],
            resource=RESOURCE_URI,
        )
        assert ok.status_code == 200, ok.text
        claims = pyjwt.decode(ok.json()["access_token"], options={"verify_signature": False})
        assert claims["aud"] == RESOURCE_URI
