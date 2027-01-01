"""Integration checks for CIMD clients through the real protocol routers."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import secrets
from contextlib import ExitStack
from unittest.mock import AsyncMock, MagicMock, patch
from urllib.parse import urlencode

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
from authglow.models.resource_server import ResourceServerCreate
from authglow.models.user import User
from authglow.services.cimd import CIMDResolutionError, CIMDResolver
from authglow.services.claim_policy import ClaimPolicyService
from authglow.services.oauth_client import OAuth2ClientStorage
from authglow.services.password import hash_password
from authglow.services.resource_server import ResourceServerService

PASSWORD = secrets.token_urlsafe(32)
CLIENT_URL = "https://client.example.com/app.json"
REDIRECT_URI = "https://client.example.com/callback"
RESOURCE_URI = "https://mcp.example.com/mcp"


def _pkce_pair():
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode()).digest()
    return verifier, base64.urlsafe_b64encode(digest).decode().rstrip("=")


def _document(**overrides):
    doc = {
        "client_id": CLIENT_URL,
        "client_name": "CIMD MCP Client",
        "redirect_uris": [REDIRECT_URI],
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "token_endpoint_auth_method": "none",
        "scope": "openid profile email read",
    }
    doc.update(overrides)
    return doc


def _create_resource_server(test_settings, **fields):
    service = ResourceServerService(settings=test_settings)
    defaults = dict(
        name="MCP Example",
        resource_uri=RESOURCE_URI,
        kind="mcp_server",
        client_access_policy="any_client",
        allowed_scopes=[
            {"name": "mcp:tools", "description": "Call MCP tools"},
        ],
    )
    defaults.update(fields)
    return asyncio.run(
        service.create_server(ResourceServerCreate(**defaults), actor_id="admin-1")
    )


def _make_user(storage):
    user = User(
        email=f"cimd-{secrets.token_hex(4)}@example.com",
        hashed_password=hash_password(PASSWORD),
        is_active=True,
        email_verified=True,
        scopes=["read"],
    )
    asyncio.run(storage.create_user(user))
    return user


@pytest.fixture
def cimd_app(
    test_settings,
    storage,
    jwt_service,
    oauth2_service,
    mfa_service,
    session_service,
    oauth_client_storage,
    oauth_consent_service,
    refresh_token_service,
):
    from authglow.api import auth as auth_mod
    from authglow.api import device_auth as device_mod
    from authglow.api import oauth2_advanced as advanced_mod
    from authglow.api import oauth_consent_handler as consent_mod
    from authglow.api import oidc as oidc_mod
    from authglow.api import par as par_mod
    from authglow.api.admin_services import get_refresh_token_service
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

    app = FastAPI()
    register_oauth2_error_handler(app)
    app.include_router(auth_mod.router)
    app.include_router(consent_mod.router)
    app.include_router(par_mod.router)
    app.include_router(oidc_mod.router)
    app.include_router(device_mod.router)
    app.include_router(advanced_mod.router)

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
    app.dependency_overrides[get_refresh_token_service] = lambda: refresh_token_service
    app.dependency_overrides[par_mod.get_oauth2_service] = lambda: oauth2_service
    app.dependency_overrides[par_mod.get_audit_service] = lambda: mock_audit
    app.dependency_overrides[advanced_mod.get_jwt_service] = lambda: jwt_service
    app.dependency_overrides[advanced_mod.get_oauth2_service] = lambda: oauth2_service
    app.dependency_overrides[advanced_mod.get_refresh_token_service] = (
        lambda: refresh_token_service
    )
    app.dependency_overrides[advanced_mod.get_audit_service] = lambda: mock_audit
    app.dependency_overrides[advanced_mod.get_settings_dep] = lambda: test_settings
    app.dependency_overrides[advanced_mod.get_user_storage] = lambda: storage

    with ExitStack() as stack:
        stack.enter_context(patch.object(device_mod, "get_settings", return_value=test_settings))
        stack.enter_context(
            patch("authglow.services.device_auth.get_settings", return_value=test_settings)
        )
        stack.enter_context(
            patch.object(device_mod, "OAuth2Service", return_value=oauth2_service)
        )
        stack.enter_context(
            patch.object(device_mod, "AuditService", return_value=mock_audit)
        )
        yield TestClient(app, follow_redirects=False)


def _authorize(
    client,
    user,
    *,
    scope: str = "openid read offline_access",
    resource: str | None = None,
):
    _verifier, challenge = _pkce_pair()
    state = secrets.token_urlsafe(32)
    data = [
        ("client_id", CLIENT_URL),
        ("redirect_uri", REDIRECT_URI),
        ("response_type", "code"),
        ("scope", scope),
        ("state", state),
        ("code_challenge", challenge),
        ("code_challenge_method", "S256"),
        ("email", user.email),
        ("password", PASSWORD),
    ]
    if resource is not None:
        data.append(("resource", resource))
    response = client.post(
        "/api/oauth2/authorize",
        content=urlencode(data),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    return response, _verifier, state


def _complete_authorization(client, user, **kwargs):
    response, verifier, _state = _authorize(client, user, **kwargs)
    assert response.status_code == 200, response.text
    body = response.json()
    if body.get("redirect_url"):
        return body["redirect_url"], verifier
    assert body.get("consent_required") is True, body
    session_token = body["session_token"]
    approved = client.post(
        "/oauth2/consent",
        data={"session_token": session_token, "approved": "true", "remember": "true"},
    )
    assert approved.status_code == 200, approved.text
    return approved.json()["redirect_url"], verifier


class TestCIMDProtocolFlows:
    def test_legacy_cimd_flow_and_userinfo(self, cimd_app, test_settings, storage):
        test_settings.cimd_enabled = True
        test_settings.cimd_mode = "open"
        user = _make_user(storage)
        resolver = CIMDResolver(
            settings=test_settings,
            fetch_document=AsyncMock(return_value=_document()),
        )
        with patch(
            "authglow.services.cimd.get_cimd_resolver",
            return_value=resolver,
        ):
            redirect_url, verifier = _complete_authorization(
                cimd_app, user, scope="openid read offline_access"
            )
            assert redirect_url.startswith(REDIRECT_URI)
            code = redirect_url.split("code=", 1)[1].split("&", 1)[0]
            token_response = cimd_app.post(
                "/oauth2/token",
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": REDIRECT_URI,
                    "client_id": CLIENT_URL,
                    "code_verifier": verifier,
                },
            )
            assert token_response.status_code == 200, token_response.text
            body = token_response.json()
            assert body["access_token"]
            assert body["refresh_token"]
            # Legacy mode keeps aud=client_id for a CIMD client without resource.
            access_token = body["access_token"]
            payload = json.loads(
                base64.urlsafe_b64decode(
                    access_token.split(".")[1] + "=="
                ).decode()
            )
            assert payload["aud"] == CLIENT_URL
            userinfo = cimd_app.get(
                "/oauth2/userinfo", headers={"Authorization": f"Bearer {access_token}"}
            )
            assert userinfo.status_code == 200, userinfo.text
            assert userinfo.json()["sub"] == user.id
        # Ephemeral: never persisted in the OAuth2 client repository.
        assert asyncio.run(
            OAuth2ClientStorage(settings=test_settings).get_client(CLIENT_URL)
        ) is None

    def test_bound_cimd_flow_with_resource(self, cimd_app, test_settings, storage):
        test_settings.cimd_enabled = True
        test_settings.cimd_mode = "open"
        _create_resource_server(test_settings)
        user = _make_user(storage)
        resolver = CIMDResolver(
            settings=test_settings,
            fetch_document=AsyncMock(return_value=_document()),
        )
        with patch(
            "authglow.services.cimd.get_cimd_resolver",
            return_value=resolver,
        ):
            redirect_url, verifier = _complete_authorization(
                cimd_app,
                user,
                scope="openid mcp:tools offline_access",
                resource=RESOURCE_URI,
            )
            code = redirect_url.split("code=", 1)[1].split("&", 1)[0]
            token_response = cimd_app.post(
                "/oauth2/token",
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": REDIRECT_URI,
                    "client_id": CLIENT_URL,
                    "code_verifier": verifier,
                    "resource": RESOURCE_URI,
                },
            )
        assert token_response.status_code == 200, token_response.text
        access_token = token_response.json()["access_token"]
        header = json.loads(base64.urlsafe_b64decode(access_token.split(".")[0] + "=="))
        payload = json.loads(base64.urlsafe_b64decode(access_token.split(".")[1] + "=="))
        assert header["typ"] == "at+jwt"
        assert payload["aud"] == RESOURCE_URI
        assert payload["client_id"] == CLIENT_URL
        assert payload["azp"] == CLIENT_URL
        assert "cnf" not in payload

    def test_authorize_terminal_and_transient_cimd_failures_are_non_redirect_json(
        self, cimd_app, test_settings, storage
    ):
        test_settings.cimd_enabled = True
        test_settings.cimd_mode = "open"
        user = _make_user(storage)

        for terminal, expected_status, expected_error in (
            (True, 400, "invalid_client"),
            (False, 503, "temporarily_unavailable"),
        ):
            resolver = CIMDResolver(
                settings=test_settings,
                fetch_document=AsyncMock(
                    side_effect=CIMDResolutionError(
                        "fetch_failed",
                        "boom",
                        terminal=terminal,
                    )
                ),
            )
            with patch(
                "authglow.services.cimd.get_cimd_resolver",
                return_value=resolver,
            ):
                response, _v, _s = _authorize(cimd_app, user)
            assert response.status_code == expected_status, response.text
            assert "location" not in {k.lower() for k in response.headers}
            body = response.json()
            assert body["error"] == expected_error

    def test_metadata_change_invalidates_live_introspection_and_refresh(
        self, cimd_app, test_settings, storage, oauth_client_storage
    ):
        from authglow.models.oauth_client import OAuth2Client

        class _Clock:
            def __init__(self):
                self.now = 1000.0

            def __call__(self):
                return self.now

            def advance(self, seconds):
                self.now += seconds

        test_settings.cimd_enabled = True
        test_settings.cimd_mode = "open"
        linked = OAuth2Client(
            client_id="rs-introspect-client",
            client_secret="placeholder",
            client_name="Introspection client",
            redirect_uris=["https://rs.example.com/cb"],
            allowed_scopes=["read"],
            grant_types=["client_credentials"],
            is_confidential=True,
            token_endpoint_auth_method="client_secret_basic",
        )
        asyncio.run(oauth_client_storage.create_client(linked, "linked-secret"))
        _create_resource_server(
            test_settings,
            introspection_client_id=linked.client_id,
            allowed_scopes=[{"name": "mcp:tools", "description": "Call tools"}],
        )
        user = _make_user(storage)
        clock = _Clock()
        doc_box = {"doc": _document()}
        resolver = CIMDResolver(
            settings=test_settings,
            fetch_document=AsyncMock(side_effect=lambda url: doc_box["doc"]),
            clock=clock,
        )
        with patch(
            "authglow.services.cimd.get_cimd_resolver",
            return_value=resolver,
        ):
            redirect_url, verifier = _complete_authorization(
                cimd_app,
                user,
                scope="openid mcp:tools offline_access",
                resource=RESOURCE_URI,
            )
            code = redirect_url.split("code=", 1)[1].split("&", 1)[0]
            token_response = cimd_app.post(
                "/oauth2/token",
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": REDIRECT_URI,
                    "client_id": CLIENT_URL,
                    "code_verifier": verifier,
                    "resource": RESOURCE_URI,
                },
            )
            assert token_response.status_code == 200, token_response.text
            tokens = token_response.json()
            active = cimd_app.post(
                "/oauth2/introspect",
                data={
                    "token": tokens["access_token"],
                    "token_type_hint": "access_token",
                },
                auth=(linked.client_id, "linked-secret"),
            )
            assert active.status_code == 200, active.text
            assert active.json()["active"] is True
            assert active.json()["client_id"] == CLIENT_URL
            assert "email" not in active.json() and "username" not in active.json()

            clock.advance(301)
            doc_box["doc"] = _document(
                redirect_uris=["https://client.example.com/changed-callback"]
            )
            inactive = cimd_app.post(
                "/oauth2/introspect",
                data={
                    "token": tokens["access_token"],
                    "token_type_hint": "access_token",
                },
                auth=(linked.client_id, "linked-secret"),
            )
            assert inactive.status_code == 200, inactive.text
            assert inactive.json() == {"active": False}

            refreshed = cimd_app.post(
                "/oauth2/token",
                data={
                    "grant_type": "refresh_token",
                    "refresh_token": tokens["refresh_token"],
                    "client_id": CLIENT_URL,
                    "resource": RESOURCE_URI,
                },
            )
            assert refreshed.status_code == 400, refreshed.text
            assert refreshed.json()["error"] == "invalid_grant"

    def test_cimd_disabled_path_makes_zero_outbound_fetches(
        self, cimd_app, test_settings, storage
    ):
        test_settings.cimd_enabled = False
        user = _make_user(storage)
        with patch(
            "authglow.services.cimd.get_cimd_resolver",
            side_effect=AssertionError("CIMD resolver must not be called when disabled"),
        ):
            response, _v, _s = _authorize(cimd_app, user)
        assert response.status_code == 400
        assert response.json()["detail"] == "Invalid client_id"

    def test_dcr_coexists_when_cimd_enabled(self, cimd_app, test_settings):
        test_settings.cimd_enabled = True
        test_settings.cimd_mode = "open"
        response = cimd_app.post(
            "/oauth2/register",
            json={
                "redirect_uris": ["https://dcr.example.com/cb"],
                "client_name": "DCR fallback",
                "grant_types": ["authorization_code", "refresh_token"],
            },
        )
        assert response.status_code == 201, response.text
        body = response.json()
        assert body["client_id"]
        assert body["token_endpoint_auth_method"] == "none"
        assert "client_secret" not in body

    def test_par_and_token_wire_failures(self, cimd_app, test_settings):
        test_settings.cimd_enabled = True
        test_settings.cimd_mode = "open"
        for terminal, expected_status, expected_error in (
            (True, 400, "invalid_client"),
            (False, 503, "temporarily_unavailable"),
        ):
            resolver = CIMDResolver(
                settings=test_settings,
                fetch_document=AsyncMock(
                    side_effect=CIMDResolutionError(
                        "fetch_failed",
                        "boom",
                        terminal=terminal,
                    )
                ),
            )
            with patch(
                "authglow.services.cimd.get_cimd_resolver",
                return_value=resolver,
            ):
                par_response = cimd_app.post(
                    "/oauth2/par",
                    data={
                        "client_id": CLIENT_URL,
                        "redirect_uri": REDIRECT_URI,
                        "response_type": "code",
                        "scope": "openid read",
                        "code_challenge": "abc",
                        "code_challenge_method": "S256",
                    },
                )
                token_response = cimd_app.post(
                    "/oauth2/token",
                    data={
                        "grant_type": "refresh_token",
                        "refresh_token": "not-a-real-token",
                        "client_id": CLIENT_URL,
                    },
                )
            assert par_response.status_code == expected_status, par_response.text
            assert par_response.json()["error"] == expected_error
            assert token_response.status_code == expected_status, token_response.text
            assert token_response.json()["error"] == expected_error
            if not terminal:
                assert token_response.headers.get("cache-control") == "no-store"
