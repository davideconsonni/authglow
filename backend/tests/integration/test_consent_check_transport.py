"""Transport-level tests for the consent auto-check endpoint.

ZAP-006: the consent ``session_token`` is a bearer credential and must
never travel in the URL (browser history, server access logs, Referer).
It is accepted only in the POST body; the legacy GET query transport is
gone (405).
"""

from unittest.mock import AsyncMock, MagicMock

from fastapi import FastAPI
from fastapi.testclient import TestClient


def _session():
    return {
        "session_token": "consent-token",
        "user_id": "user-1",
        "client_id": "client-1",
        "redirect_uri": "https://client.example/callback",
        "scope": "openid profile",
        "state": "state-value",
    }


def _build_app():
    from slowapi.middleware import SlowAPIMiddleware

    from authglow.api.oauth_consent_handler import router
    from authglow.core.rate_limit import limiter

    app = FastAPI()
    app.state.limiter = limiter
    app.add_middleware(SlowAPIMiddleware)
    app.include_router(router)
    return app


def _overrides():
    """Stub the handler's services through dependency overrides."""
    from authglow.api.dependencies import (
        get_client_storage,
        get_oauth2_consent_service,
        get_session_service,
        get_user_storage,
    )

    session_service = MagicMock()
    session_service.get_consent_session = AsyncMock(
        side_effect=lambda token: _session() if token == "consent-token" else None
    )
    user = MagicMock()
    user.id = "user-1"
    user_storage = MagicMock()
    user_storage.get_user = AsyncMock(return_value=user)
    consent_service = MagicMock()
    consent_service.check_consent = AsyncMock(return_value=(False, None))
    client = MagicMock()
    client.client_name = "Test client"
    client.client_id = "client-1"
    client.description = None
    client.logo_uri = None
    client.homepage_uri = None
    client.terms_uri = None
    client.privacy_uri = None
    client.branding = None
    client_storage = MagicMock()
    client_storage.get_client = AsyncMock(return_value=client)
    return {
        get_session_service: lambda: session_service,
        get_user_storage: lambda: user_storage,
        get_oauth2_consent_service: lambda: consent_service,
        get_client_storage: lambda: client_storage,
    }


def _client() -> TestClient:
    app = _build_app()
    app.dependency_overrides.update(_overrides())
    return TestClient(app)


def test_post_accepts_token_in_body():
    client = _client()
    response = client.post("/api/oauth2/consent/check", data={"session_token": "consent-token"})

    assert response.status_code == 200
    body = response.json()
    assert body["consent_required"] is True
    assert body["session_token"] == "consent-token"


def test_get_query_transport_is_gone():
    client = _client()
    response = client.get("/api/oauth2/consent/check?session_token=consent-token")

    assert response.status_code == 405


def test_post_invalid_token_returns_400_without_leak():
    client = _client()
    response = client.post("/api/oauth2/consent/check", data={"session_token": "bogus-token"})

    assert response.status_code == 400
    assert "bogus-token" not in response.text
