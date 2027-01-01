"""Integration tests for DCR (RFC 7591) public-only hardening.

Anonymous DCR registers public clients only (spec §3.9/§13.4): omitted
``token_endpoint_auth_method`` defaults to ``none`` and no secret is returned;
explicit confidential / shared-secret auth methods are rejected. Existing
repository-backed confidential clients remain manageable via RFC 7592.
"""

import json
from unittest.mock import AsyncMock, MagicMock

import jwt
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI
from fastapi.testclient import TestClient

from authglow.api.dependencies import get_oauth2_client_storage
from authglow.api.oauth_shared import get_audit_service


def _rsa_keypair():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048, backend=default_backend())


def _jwk_dict(private_key) -> dict:
    return json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(private_key.public_key()))


def _build_app_and_storage():
    from authglow.api.oidc import router

    storage = MagicMock()
    storage.generate_client_secret.return_value = "fake-secret"

    created_clients = []

    async def _create(client, plaintext_secret):
        created_clients.append(client)
        from authglow.services.password import hash_password

        client.client_secret = hash_password(plaintext_secret)
        return client

    storage.create_client = AsyncMock(side_effect=_create)
    storage.get_client = AsyncMock(
        side_effect=lambda cid: next((c for c in created_clients if c.client_id == cid), None)
    )
    storage._created = created_clients

    audit = MagicMock()
    audit.log_event = AsyncMock()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_oauth2_client_storage] = lambda: storage
    app.dependency_overrides[get_audit_service] = lambda: audit
    return app, storage, audit


class TestDcrAuthMethodValidation:
    """The Pydantic schema rejects unknown ``token_endpoint_auth_method``."""

    def test_invalid_method_rejected(self):
        app, storage, audit = _build_app_and_storage()
        http = TestClient(app)
        res = http.post(
            "/oauth2/register",
            json={
                "redirect_uris": ["https://example.com/cb"],
                "token_endpoint_auth_method": "client_secret_tea",
            },
        )
        assert res.status_code == 422, res.text
        body = res.json()
        assert "token_endpoint_auth_method" in str(body)

    def test_default_method_is_none_public_no_secret(self):
        app, storage, audit = _build_app_and_storage()
        http = TestClient(app)
        res = http.post(
            "/oauth2/register",
            json={"redirect_uris": ["https://example.com/cb"]},
        )
        assert res.status_code == 201, res.text
        body = res.json()
        assert body["token_endpoint_auth_method"] == "none"
        assert "client_secret" not in body
        assert "client_secret_jwt_key" not in body
        created = storage._created[0]
        assert created.token_endpoint_auth_method == "none"
        assert created.is_confidential is False
        assert created.require_pkce is True
        assert created.require_consent is True

    def test_explicit_none_is_accepted(self):
        app, storage, audit = _build_app_and_storage()
        http = TestClient(app)
        res = http.post(
            "/oauth2/register",
            json={
                "redirect_uris": ["https://example.com/cb"],
                "token_endpoint_auth_method": "none",
            },
        )
        assert res.status_code == 201, res.text
        assert res.json()["token_endpoint_auth_method"] == "none"


class TestDcrConfidentialMethodsRejected:
    """Anonymous DCR must reject shared-secret / confidential auth methods."""

    def _post(self, method: str, extra=None):
        app, storage, audit = _build_app_and_storage()
        http = TestClient(app)
        payload = {
            "redirect_uris": ["https://example.com/cb"],
            "token_endpoint_auth_method": method,
        }
        if extra:
            payload.update(extra)
        res = http.post("/oauth2/register", json=payload)
        return res, storage, audit

    def test_client_secret_basic_rejected(self):
        res, storage, audit = self._post("client_secret_basic")
        assert res.status_code == 400, res.text
        assert "none" in res.json()["detail"].lower()
        storage.create_client.assert_not_called()
        # Rejection is audited without secrets.
        audit.log_event.assert_awaited()
        metadata = audit.log_event.await_args.kwargs["metadata"]
        assert metadata["outcome"] == "failure"
        assert metadata["reason"] == "confidential_not_allowed"
        assert "fake-secret" not in str(metadata)

    def test_client_secret_post_rejected(self):
        res, storage, _audit = self._post("client_secret_post")
        assert res.status_code == 400, res.text
        storage.create_client.assert_not_called()

    def test_client_secret_jwt_rejected(self):
        res, storage, _audit = self._post("client_secret_jwt")
        assert res.status_code == 400, res.text
        storage.create_client.assert_not_called()

    def test_private_key_jwt_rejected(self):
        jwk = _jwk_dict(_rsa_keypair())
        res, storage, _audit = self._post(
            "private_key_jwt",
            {"public_jwk": jwk},
        )
        assert res.status_code == 400, res.text
        storage.create_client.assert_not_called()


class TestDcrAuthMethodAuditLogging:
    """Registration outcomes are audited without secrets."""

    def test_audit_event_records_public_method(self):
        app, storage, audit = _build_app_and_storage()
        http = TestClient(app)
        res = http.post(
            "/oauth2/register",
            json={"redirect_uris": ["https://example.com/cb"]},
        )
        assert res.status_code == 201
        assert audit.log_event.await_count >= 1
        call_kwargs = audit.log_event.await_args.kwargs
        metadata = call_kwargs.get("metadata") or {}
        assert metadata.get("token_endpoint_auth_method") == "none"
        assert metadata.get("outcome") == "success"
        assert "fake-secret" not in str(metadata)
