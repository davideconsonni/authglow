"""DCR public-only hardening tests (issue #141 / spec §3.9, §13.4)."""

import asyncio
import base64
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from authglow.api.dependencies import get_oauth2_client_storage
from authglow.api.oauth_shared import get_audit_service


def _mock_storage():
    storage = MagicMock()
    storage.generate_client_secret.return_value = "fake-secret-value"
    created = []

    async def _create(client, plaintext_secret):
        created.append((client, plaintext_secret))
        from authglow.services.password import hash_password

        client.client_secret = hash_password(plaintext_secret)
        return client

    storage.create_client = AsyncMock(side_effect=_create)
    storage.created = created
    return storage


def _mock_audit():
    audit = MagicMock()
    audit.log_event = AsyncMock()
    return audit


def _build_app(storage=None, audit=None, *, with_limiter: bool = False):
    from authglow.api.oidc import router

    app = FastAPI()
    if with_limiter:
        from slowapi.middleware import SlowAPIMiddleware

        from authglow.core.rate_limit import limiter

        app.state.limiter = limiter
        app.add_middleware(SlowAPIMiddleware)
    app.include_router(router)
    app.dependency_overrides[get_oauth2_client_storage] = lambda: storage or _mock_storage()
    app.dependency_overrides[get_audit_service] = lambda: audit or _mock_audit()
    return app


def _register_payload(**overrides):
    payload = {"redirect_uris": ["https://client.example.com/cb"]}
    payload.update(overrides)
    return payload


class TestDcrPublicOnly:
    def test_omitted_auth_method_registers_public_none_without_secret(self):
        storage = _mock_storage()
        audit = _mock_audit()
        http = TestClient(_build_app(storage, audit))
        res = http.post("/oauth2/register", json=_register_payload())
        assert res.status_code == 201, res.text
        body = res.json()
        assert body["token_endpoint_auth_method"] == "none"
        assert "client_secret" not in body
        assert "client_secret_expires_at" not in body
        # RFC 7591: optional metadata not supplied is omitted, not null.
        for omitted in ("client_uri", "logo_uri", "tos_uri", "policy_uri"):
            assert omitted not in body
        assert body["scope"] == "read"
        client, plaintext = storage.created[0]
        assert client.is_confidential is False
        assert client.token_endpoint_auth_method == "none"
        assert client.require_pkce is True
        assert client.require_consent is True
        assert plaintext == "fake-secret-value"
        assert "fake-secret-value" not in str(audit.log_event.await_args.kwargs["metadata"])

    @pytest.mark.parametrize(
        "method",
        ["client_secret_basic", "client_secret_post", "client_secret_jwt", "private_key_jwt"],
    )
    def test_confidential_auth_methods_are_rejected(self, method):
        storage = _mock_storage()
        audit = _mock_audit()
        http = TestClient(_build_app(storage, audit))
        res = http.post(
            "/oauth2/register",
            json=_register_payload(token_endpoint_auth_method=method),
        )
        assert res.status_code == 400, res.text
        storage.create_client.assert_not_called()
        metadata = audit.log_event.await_args.kwargs["metadata"]
        assert metadata["outcome"] == "failure"
        assert metadata["reason"] == "confidential_not_allowed"

    def test_audit_records_success_without_secrets(self):
        storage = _mock_storage()
        audit = _mock_audit()
        http = TestClient(_build_app(storage, audit))
        res = http.post("/oauth2/register", json=_register_payload(client_name="Public App"))
        assert res.status_code == 201, res.text
        calls = [c.kwargs["metadata"] for c in audit.log_event.await_args_list]
        success = [m for m in calls if m.get("outcome") == "success"]
        assert success, calls
        metadata = success[-1]
        assert metadata["client_id"] == res.json()["client_id"]
        assert metadata["client_name"] == "Public App"
        assert metadata["token_endpoint_auth_method"] == "none"
        assert "fake-secret-value" not in str(metadata)
        assert "client_secret" not in str(metadata.get("reason"))


class TestDcrRedirectUriValidation:
    @pytest.mark.parametrize(
        "uri",
        [
            "https://client.example.com/cb",
            "http://localhost:8080/cb",
            "http://127.0.0.1:8080/cb",
            "http://[::1]:8080/cb",
            "https://client.example.com/cb?x=1",
        ],
    )
    def test_valid_redirect_uris_accepted(self, uri):
        storage = _mock_storage()
        http = TestClient(_build_app(storage, _mock_audit()))
        res = http.post("/oauth2/register", json=_register_payload(redirect_uris=[uri]))
        assert res.status_code == 201, res.text
        assert storage.created[0][0].redirect_uris == [uri]

    @pytest.mark.parametrize(
        "uri",
        [
            "http://evil.example.com/cb",
            "https://client.example.com/cb#frag",
            "https://user:pass@client.example.com/cb",
            "https://*.example.com/cb",
            "https://client.example.com/cb\\x",
            " https://client.example.com/cb",
            "https://client.example.com/cb ",
            "javascript:alert(1)",
            "https:///cb",
            "",
        ],
    )
    def test_invalid_redirect_uris_rejected(self, uri):
        storage = _mock_storage()
        audit = _mock_audit()
        http = TestClient(_build_app(storage, audit))
        res = http.post("/oauth2/register", json=_register_payload(redirect_uris=[uri]))
        assert res.status_code in (400, 422), res.text
        storage.create_client.assert_not_called()
        if res.status_code == 400:
            metadata = audit.log_event.await_args.kwargs["metadata"]
            assert metadata["outcome"] == "failure"

    def test_metadata_uri_strict_validation(self):
        storage = _mock_storage()
        http = TestClient(_build_app(storage, _mock_audit()))
        res = http.post(
            "/oauth2/register",
            json=_register_payload(client_uri="http://evil.example.com/app"),
        )
        assert res.status_code == 400, res.text
        storage.create_client.assert_not_called()


class TestDcrLimitsAndAudit:
    def test_request_body_size_limit(self, test_settings):
        test_settings.dcr_max_request_bytes = 2048
        storage = _mock_storage()
        audit = _mock_audit()
        http = TestClient(_build_app(storage, audit))
        res = http.post(
            "/oauth2/register",
            json=_register_payload(contacts=["a" * 100 for _ in range(200)]),
        )
        assert res.status_code == 413, res.text
        storage.create_client.assert_not_called()
        metadata = audit.log_event.await_args.kwargs["metadata"]
        assert metadata["reason"] == "request_too_large"

    def test_scope_tokens_validated_and_default_conservative(self):
        storage = _mock_storage()
        http = TestClient(_build_app(storage, _mock_audit()))
        bad = http.post("/oauth2/register", json=_register_payload(scope="admin"))
        assert bad.status_code == 400, bad.text
        storage.create_client.assert_not_called()

        ok = http.post("/oauth2/register", json=_register_payload())
        assert ok.status_code == 201, ok.text
        assert ok.json()["scope"] == "read"
        assert storage.created[0][0].allowed_scopes == ["read"]

    def test_rate_limited_per_ip(self):
        storage = _mock_storage()
        audit = _mock_audit()
        app = _build_app(storage, audit, with_limiter=True)
        http = TestClient(app)
        statuses = []
        for _ in range(12):
            res = http.post("/oauth2/register", json=_register_payload())
            statuses.append(res.status_code)
        assert statuses.count(201) >= 1
        assert 429 in statuses, statuses
        assert statuses[-1] == 429

    def test_dcr_can_be_disabled_by_settings(self, test_settings):
        test_settings.dcr_enabled = False
        storage = _mock_storage()
        audit = _mock_audit()
        http = TestClient(_build_app(storage, audit))
        res = http.post("/oauth2/register", json=_register_payload())
        assert res.status_code == 404, res.text
        storage.create_client.assert_not_called()
        metadata = audit.log_event.await_args.kwargs["metadata"]
        assert metadata["reason"] == "dcr_disabled"

        # Discovery hides the registration endpoint when DCR is disabled.
        from authglow.api.oidc import router

        disc_app = FastAPI()
        disc_app.include_router(router)
        body = TestClient(disc_app).get("/.well-known/openid-configuration").json()
        assert "registration_endpoint" not in body


class TestDcrNamespaceCollision:
    @pytest.fixture
    def resource_service(self, test_settings):
        from authglow.services.resource_server import ResourceServerService

        return ResourceServerService(settings=test_settings)

    def _create_server(self, service, uri: str = "https://mcp.example.com/mcp"):
        from authglow.models.resource_server import ResourceServerCreate

        return asyncio.run(
            service.create_server(
                ResourceServerCreate(
                    name="MCP Example",
                    resource_uri=uri,
                    kind="mcp_server",
                    allowed_scopes=[{"name": "mcp:tools", "description": "Tools"}],
                ),
                actor_id="admin-1",
            )
        )

    def test_active_resource_uri_cannot_be_client_id(self, resource_service):
        server = self._create_server(resource_service)
        storage = _mock_storage()
        http = TestClient(_build_app(storage, _mock_audit()))
        res = http.post(
            "/oauth2/register",
            json=_register_payload(client_id=server.resource_uri),
        )
        assert res.status_code == 409, res.text
        storage.create_client.assert_not_called()

    def test_tombstoned_resource_uri_cannot_be_client_id(self, resource_service):
        server = self._create_server(resource_service)
        asyncio.run(resource_service.delete_server(server.resource_server_id, actor_id="admin-1"))
        storage = _mock_storage()
        http = TestClient(_build_app(storage, _mock_audit()))
        res = http.post(
            "/oauth2/register",
            json=_register_payload(client_id=server.resource_uri),
        )
        assert res.status_code == 409, res.text
        storage.create_client.assert_not_called()

    def test_generated_client_id_is_checked(self, resource_service, monkeypatch):
        server = self._create_server(resource_service)
        import authglow.api.oidc as oidc_module

        monkeypatch.setattr(oidc_module, "uuid4", lambda: server.resource_uri)
        storage = _mock_storage()
        http = TestClient(_build_app(storage, _mock_audit()))
        res = http.post("/oauth2/register", json=_register_payload())
        assert res.status_code == 409, res.text
        storage.create_client.assert_not_called()

    def test_rfc7592_cannot_change_client_id_or_use_reserved_uri(self, resource_service):
        server = self._create_server(resource_service)
        from authglow.models.oauth_client import OAuth2Client
        from authglow.services.password import hash_password

        plaintext = "repo-client-secret"
        client = OAuth2Client(
            client_id="repo-client-1",
            client_secret=hash_password(plaintext),
            client_name="Repository Client",
            redirect_uris=["https://client.example.com/cb"],
            grant_types=["authorization_code"],
            allowed_scopes=["read"],
            is_active=True,
            token_endpoint_auth_method="client_secret_basic",
        )
        storage = MagicMock()
        storage.settings = None
        storage.get_client = AsyncMock(return_value=client)
        storage.update_client = AsyncMock()
        storage.delete_client = AsyncMock(return_value=True)
        storage.generate_client_secret.return_value = "secret"
        app = _build_app(storage, _mock_audit())
        http = TestClient(app)
        headers = {
            "Authorization": "Basic "
            + base64.b64encode(f"repo-client-1:{plaintext}".encode()).decode()
        }

        changed = http.put(
            "/oauth2/register/repo-client-1",
            headers=headers,
            json={"client_id": "different-client-id"},
        )
        assert changed.status_code == 400, changed.text
        storage.update_client.assert_not_called()

        reserved = http.put(
            "/oauth2/register/repo-client-1",
            headers=headers,
            json={"client_id": server.resource_uri},
        )
        assert reserved.status_code == 409, reserved.text
        storage.update_client.assert_not_called()

    def test_rfc7592_rejects_unknown_non_repository_client(self):
        storage = MagicMock()
        storage.get_client = AsyncMock(return_value=None)
        app = _build_app(storage, _mock_audit())
        http = TestClient(app)
        cid = "https://client.example.com/client.json"
        headers = {
            "Authorization": "Basic "
            + base64.b64encode(f"{cid}:whatever".encode()).decode()
        }
        res = http.get(f"/oauth2/register/{cid}", headers=headers)
        assert res.status_code == 404, res.text
