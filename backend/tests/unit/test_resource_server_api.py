"""API tests for Resource Server catalog + admin lifecycle (issue #139)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from authglow.api.oauth_shared import get_current_user
from authglow.api.resource_servers import get_resource_server_service, router
from authglow.models.oauth_consent import OAuth2Consent
from authglow.models.oauth_client import OAuth2Client
from authglow.models.token import TokenData
from authglow.models.user import User
from authglow.repositories.file.oauth_client import FileOAuth2ClientRepository
from authglow.repositories.file.oauth_consent import FileOAuth2ConsentRepository
from authglow.services.audit import AuditService
from authglow.services.rbac import RBACService
from authglow.services.resource_server import ResourceServerService

ADMIN = User(
    id="admin-1",
    email="admin@example.com",
    hashed_password="not-a-real-hash",
    is_active=True,
    email_verified=True,
    scopes=["read", "write"],
)

ALL_PERMISSIONS = {
    "resource_servers.read",
    "resource_servers.manage",
    "admin.read",
}


@pytest.fixture
def permissions_holder():
    return {"permissions": set(ALL_PERMISSIONS)}


@pytest.fixture(autouse=True)
def _mock_rbac(permissions_holder):
    token_data = TokenData(
        sub="admin-1",
        email="admin@example.com",
        scopes=["read", "write"],
        token_type="access",
        exp=datetime.now(timezone.utc) + timedelta(hours=1),
        iat=datetime.now(timezone.utc),
        aud="authglow-internal",
    )
    fake_svc = MagicMock()
    fake_svc.decode_token = AsyncMock(return_value=token_data)
    with (
        patch("authglow.core.permissions.get_jwt_service", new_callable=AsyncMock) as mock_jwt,
        patch.object(RBACService, "get_user_permissions", new_callable=AsyncMock) as mock_perms,
    ):
        mock_jwt.return_value = fake_svc
        mock_perms.side_effect = lambda _uid: set(permissions_holder["permissions"])
        yield


def _build(test_settings):
    app = FastAPI()
    app.include_router(router)
    audit = MagicMock()
    audit.log_event = AsyncMock()
    service = ResourceServerService(settings=test_settings)
    app.dependency_overrides[get_current_user] = lambda: ADMIN
    app.dependency_overrides[get_resource_server_service] = lambda: service
    app.dependency_overrides[AuditService] = lambda: audit
    # get_audit_service is a plain factory used via Depends(get_audit_service);
    # override the imported symbol's dependency by replacing route dependency.
    from authglow.api import resource_servers as api_mod

    app.dependency_overrides[api_mod.get_audit_service] = lambda: audit
    client = TestClient(app, headers={"Authorization": "Bearer test-token"})
    return client, audit, service, test_settings


def _create(client, **overrides):
    payload = {
        "name": "MCP Tools",
        "resource_uri": "https://mcp.example.com/mcp",
        "kind": "mcp_server",
        "description": "MCP tools server",
        "allowed_scopes": [
            {"name": "mcp:tools", "display_name": "MCP tools", "description": "Call tools"}
        ],
    }
    payload.update(overrides)
    return client.post("/api/resource-servers", json=payload)


class TestResourceServerCrudApi:
    def test_create_list_get_edit_defaults_and_audit(self, test_settings):
        client, audit, _service, _ = _build(test_settings)
        resp = _create(client, resource_uri="HTTPS://MCP.Example.COM:443/mcp")
        assert resp.status_code == 201, resp.text
        body = resp.json()
        assert body["resource_uri"] == "https://mcp.example.com/mcp"
        assert body["client_access_policy"] == "any_client"
        assert body["is_active"] is True
        rs_id = body["resource_server_id"]

        assert audit.log_event.await_args.kwargs["event_type"] == "resource_server_created"
        meta = audit.log_event.await_args.kwargs["metadata"]
        assert meta.resource_server_id == rs_id
        assert meta.resource_uri == "https://mcp.example.com/mcp"
        assert meta.kind == "mcp_server"
        assert "name" in meta.changed_fields

        listed = client.get("/api/resource-servers").json()
        assert [s["resource_server_id"] for s in listed] == [rs_id]

        fetched = client.get(f"/api/resource-servers/{rs_id}")
        assert fetched.status_code == 200
        assert fetched.json()["name"] == "MCP Tools"

        updated = client.put(
            f"/api/resource-servers/{rs_id}",
            json={
                "name": "Renamed Tools",
                "access_token_lifetime": 900,
                "logo_uri": "https://example.com/logo.png",
                "documentation_uri": "https://docs.example.com",
                "policy_uri": "https://example.com/privacy",
                "tos_uri": "https://example.com/terms",
            },
        )
        assert updated.status_code == 200, updated.text
        assert updated.json()["access_token_lifetime"] == 900
        assert updated.json()["logo_uri"] == "https://example.com/logo.png"
        assert audit.log_event.await_args.kwargs["event_type"] == "resource_server_updated"
        meta = audit.log_event.await_args.kwargs["metadata"]
        assert "name" in meta.changed_fields
        assert "access_token_lifetime" in meta.changed_fields

    def test_api_kind_defaults_to_restricted_and_advanced_validation(self, test_settings):
        client, _audit, _service, _ = _build(test_settings)
        resp = _create(client, kind="api", resource_uri="https://api.example.com/v1")
        assert resp.status_code == 201, resp.text
        assert resp.json()["client_access_policy"] == "restricted"

        too_high = _create(client, resource_uri="https://api2.example.com", access_token_lifetime=86401)
        assert too_high.status_code == 422
        too_low = _create(client, resource_uri="https://api3.example.com", access_token_lifetime=299)
        assert too_low.status_code == 422

    def test_canonical_preview_endpoint(self, test_settings):
        client, _audit, _service, _ = _build(test_settings)
        resp = client.post(
            "/api/resource-servers/preview-uri",
            json={"resource_uri": "HTTPS://MCP.Example.COM:443/%7Euser/../mcp/"},
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["resource_uri"] == "https://mcp.example.com/mcp/"

        bad = client.post(
            "/api/resource-servers/preview-uri",
            json={"resource_uri": "https://mcp.example.com/a%2fb"},
        )
        assert bad.status_code == 422

    def test_invalid_uri_and_invalid_scopes_rejected(self, test_settings):
        client, _audit, _service, _ = _build(test_settings)
        assert _create(client, resource_uri="http://mcp.example.com/mcp").status_code == 422
        assert _create(client, resource_uri="https://mcp.example.com/a%2fb").status_code == 422
        assert (
            _create(
                client,
                resource_uri="https://mcp.example.com/mcp2",
                allowed_scopes=[
                    {"name": "openid", "description": "bad"},
                ],
            ).status_code
            == 422
        )
        assert (
            _create(
                client,
                resource_uri="https://mcp.example.com/mcp2",
                allowed_scopes=[
                    {"name": "mcp:tools", "description": "one"},
                    {"name": "mcp:tools", "description": "dup"},
                ],
            ).status_code
            == 422
        )
        assert (
            _create(
                client,
                resource_uri="https://mcp.example.com/mcp2",
                allowed_scopes=[{"name": "admin", "description": "reserved"}],
            ).status_code
            == 422
        )

    def test_resource_uri_immutable_and_reserved(self, test_settings):
        client, _audit, _service, _ = _build(test_settings)
        created = _create(client).json()
        rs_id = created["resource_server_id"]

        immutable = client.put(
            f"/api/resource-servers/{rs_id}",
            json={"resource_uri": "https://other.example.com/mcp"},
        )
        assert immutable.status_code == 409
        assert "resource_uri_immutable" in immutable.json()["detail"]

        duplicate = _create(client)
        assert duplicate.status_code == 409
        assert "resource_uri_reserved" in duplicate.json()["detail"]

        # Same canonical URI explicitly supplied on update is not a change.
        same = client.put(
            f"/api/resource-servers/{rs_id}",
            json={"resource_uri": "HTTPS://MCP.EXAMPLE.COM:443/mcp"},
        )
        assert same.status_code == 200, same.text

    def test_reserved_against_first_party_and_existing_client_and_cimd(self, test_settings, tmp_path):
        client, _audit, _service, _ = _build(test_settings)
        # Existing repository client id
        clients = FileOAuth2ClientRepository(settings=test_settings)
        import asyncio

        asyncio.run(
            clients.create(
                OAuth2Client(
                    client_id="https://client.example.com",
                    client_secret="hash",
                    client_name="Existing",
                )
            )
        )
        reserved = _create(client, resource_uri="https://client.example.com")
        assert reserved.status_code == 409
        assert "resource_uri_reserved" in reserved.json()["detail"]

        # First-party configured client id as URI? Not canonical URI, so use
        # cimd protected identifier instead.
        settings = test_settings.model_copy(
            update={"cimd_protected_identifiers": ["https://protected.example.com"]}
        )
        client2, _audit2, _service2, _ = _build(settings)
        protected = _create(client2, resource_uri="https://protected.example.com")
        assert protected.status_code == 409
        assert "resource_uri_reserved" in protected.json()["detail"]

    def test_client_id_collision_with_resource_uri_rejected_symmetrically(
        self, test_settings, permissions_holder
    ):
        permissions_holder["permissions"] = set(ALL_PERMISSIONS) | {"clients.manage"}
        client, _audit, service, _ = _build(test_settings)
        created = _create(client).json()
        reserved_id = created["resource_uri"]

        # Admin OAuth client create with a client_id equal to the active URI.
        from authglow.api.oauth_client import router as oauth_client_router

        app = FastAPI()
        app.include_router(oauth_client_router)
        app.dependency_overrides[get_current_user] = lambda: ADMIN
        oauth_client = TestClient(app, headers={"Authorization": "Bearer test-token"})
        resp = oauth_client.post(
            "/api/oauth-clients",
            json={
                "client_id": reserved_id,
                "client_name": "Colliding Client",
                "redirect_uris": ["https://rp.example.com/cb"],
            },
        )
        assert resp.status_code == 409, resp.text
        assert "resource_uri_reserved" in resp.json()["detail"]

        # Delete -> tombstone; still rejected for client create and resource recreate.
        assert client.delete(f"/api/resource-servers/{created['resource_server_id']}").status_code == 200
        tomb = oauth_client.post(
            "/api/oauth-clients",
            json={
                "client_id": reserved_id,
                "client_name": "Tombstone Collision",
                "redirect_uris": ["https://rp.example.com/cb"],
            },
        )
        assert tomb.status_code == 409
        recreate = _create(client)
        assert recreate.status_code == 409
        assert "resource_uri_reserved" in recreate.json()["detail"]


class TestResourceServerLifecycleApi:
    def test_disable_enable_and_audit(self, test_settings):
        client, audit, _service, _ = _build(test_settings)
        rs_id = _create(client).json()["resource_server_id"]

        disabled = client.post(f"/api/resource-servers/{rs_id}/disable")
        assert disabled.status_code == 200
        assert disabled.json()["is_active"] is False
        assert audit.log_event.await_args.kwargs["event_type"] == "resource_server_disabled"

        enabled = client.post(f"/api/resource-servers/{rs_id}/enable")
        assert enabled.status_code == 200
        assert enabled.json()["is_active"] is True
        assert audit.log_event.await_args.kwargs["event_type"] == "resource_server_enabled"

    def test_delete_blocked_by_active_grant_and_consent_then_allowed_after_revoke(self, test_settings):
        client, audit, service, _ = _build(test_settings)
        created = _create(client).json()
        rs_id = created["resource_server_id"]

        # Active grant blocks delete.
        grant_resp = client.post(
            f"/api/resource-servers/{rs_id}/client-grants",
            json={
                "client_id": "client-1",
                "scopes": ["mcp:tools"],
                "allow_user_delegation": True,
                "allow_client_credentials": False,
            },
        )
        assert grant_resp.status_code == 201, grant_resp.text
        blocked = client.delete(f"/api/resource-servers/{rs_id}")
        assert blocked.status_code == 409
        assert "disable" in blocked.json()["detail"].lower()

        # Soft revoke leaves tombstone visible; delete now allowed if no consent.
        revoked = client.delete(
            f"/api/resource-servers/{rs_id}/client-grants/client-1"
        )
        assert revoked.status_code == 200, revoked.text
        assert revoked.json()["status"] == "revoked"
        assert client.get(f"/api/resource-servers/{rs_id}/client-grants").json()[0]["status"] == "revoked"

        # Active consent blocks delete.
        consents = FileOAuth2ConsentRepository(settings=test_settings)
        import asyncio

        consent = OAuth2Consent(
            user_id="user-1",
            client_id="client-1",
            scopes=["mcp:tools"],
            resource_server_id=rs_id,
            resource_uri=created["resource_uri"],
        )
        asyncio.run(consents.create(consent))
        blocked_consent = client.delete(f"/api/resource-servers/{rs_id}")
        assert blocked_consent.status_code == 409
        assert "disable" in blocked_consent.json()["detail"].lower()

        consent.revoked = True
        asyncio.run(consents.update(consent))
        deleted = client.delete(f"/api/resource-servers/{rs_id}")
        assert deleted.status_code == 200, deleted.text

        # Revoked grant tombstone removed with resource; URI registry tombstoned.
        assert client.get(f"/api/resource-servers/{rs_id}").status_code == 404
        uris = asyncio.run(service.list_resource_uris())
        assert len(uris) == 1
        assert uris[0].state == "tombstoned"
        assert audit.log_event.await_args.kwargs["event_type"] == "resource_server_deleted"


class TestResourceServerGrantsApi:
    def test_grant_create_validate_revoke_tombstone_and_regrant_audit(self, test_settings):
        client, audit, _service, _ = _build(test_settings)
        rs_id = _create(client).json()["resource_server_id"]
        grants_url = f"/api/resource-servers/{rs_id}/client-grants"

        # Validation: unknown scope, empty scopes, no flow flag all rejected.
        widen = client.post(
            grants_url,
            json={
                "client_id": "c1",
                "scopes": ["not-a-scope"],
                "allow_user_delegation": True,
            },
        )
        assert widen.status_code == 422, widen.text
        empty = client.post(
            grants_url,
            json={
                "client_id": "c1",
                "scopes": [],
                "allow_user_delegation": True,
            },
        )
        assert empty.status_code == 422, empty.text
        no_flow = client.post(
            grants_url,
            json={
                "client_id": "c1",
                "scopes": ["mcp:tools"],
                "allow_user_delegation": False,
                "allow_client_credentials": False,
            },
        )
        assert no_flow.status_code == 422, no_flow.text

        created = client.post(
            grants_url,
            json={
                "client_id": "c1",
                "scopes": ["mcp:tools"],
                "allow_user_delegation": True,
                "allow_client_credentials": True,
            },
        )
        assert created.status_code == 201, created.text
        body = created.json()
        assert body["status"] == "active"
        assert body["allow_client_credentials"] is True
        assert audit.log_event.await_args.kwargs["event_type"] == (
            "resource_server_client_grant_granted"
        )

        # Active update (PUT path-addressed) narrows scopes/flags.
        updated = client.put(
            f"{grants_url}/c1",
            json={
                "client_id": "c1",
                "scopes": ["mcp:tools"],
                "allow_user_delegation": True,
                "allow_client_credentials": False,
            },
        )
        assert updated.status_code == 200, updated.text
        assert updated.json()["allow_client_credentials"] is False
        assert audit.log_event.await_args.kwargs["event_type"] == (
            "resource_server_client_grant_updated"
        )

        # DELETE is a soft revoke: tombstone stays listed with revocation
        # metadata and the unique slot remains occupied.
        revoked = client.delete(f"{grants_url}/c1?reason=compromised")
        assert revoked.status_code == 200, revoked.text
        assert revoked.json()["status"] == "revoked"
        assert revoked.json()["revoked_at"] is not None
        assert revoked.json()["revoked_by"] == "admin-1"
        assert revoked.json()["revoked_reason"] == "compromised"
        assert audit.log_event.await_args.kwargs["event_type"] == (
            "resource_server_client_grant_revoked"
        )
        listed = client.get(grants_url).json()
        assert len(listed) == 1 and listed[0]["status"] == "revoked"
        duplicate = client.post(
            grants_url,
            json={
                "client_id": "c1",
                "scopes": ["mcp:tools"],
                "allow_user_delegation": True,
            },
        )
        # Explicit POST on the tombstone re-grants the same row.
        assert duplicate.status_code == 201, duplicate.text
        assert duplicate.json()["status"] == "active"
        assert duplicate.json()["grant_id"] == body["grant_id"]
        assert duplicate.json()["revoked_at"] is None
        assert audit.log_event.await_args.kwargs["event_type"] == (
            "resource_server_client_grant_regranted"
        )

    def test_grant_mutations_require_manage_permission(self, test_settings, permissions_holder):
        client, _audit, _service, _ = _build(test_settings)
        rs_id = _create(client, resource_uri="https://readonly.example.com/mcp").json()[
            "resource_server_id"
        ]
        grants_url = f"/api/resource-servers/{rs_id}/client-grants"
        permissions_holder["permissions"] = {"resource_servers.read"}
        assert client.get(grants_url).status_code == 200
        assert (
            client.post(
                grants_url,
                json={"client_id": "c1", "scopes": ["mcp:tools"]},
            ).status_code
            == 403
        )


class TestIntrospectionClientApi:
    def _create_client(self, test_settings, client_id: str, **overrides):
        import asyncio

        from authglow.core.cache import _reset_cache_registry
        from authglow.services.oauth_client import OAuth2ClientStorage

        _reset_cache_registry()
        fields = dict(
            client_id=client_id,
            client_secret="placeholder",
            client_name=f"Client {client_id}",
            redirect_uris=[],
            allowed_scopes=[],
            grant_types=[],
            is_confidential=True,
            is_active=True,
        )
        fields.update(overrides)
        client = OAuth2Client(**fields)
        asyncio.run(
            OAuth2ClientStorage(settings=test_settings).create_client(client, "secret-value")
        )
        return client

    def test_candidates_lists_only_active_confidential_clients(self, test_settings):
        self._create_client(test_settings, "confidential-active")
        self._create_client(test_settings, "public-active", is_confidential=False)
        self._create_client(test_settings, "confidential-inactive", is_active=False)
        client, _audit, _service, _ = _build(test_settings)
        resp = client.get("/api/resource-servers/introspection-clients")
        assert resp.status_code == 200, resp.text
        ids = [item["client_id"] for item in resp.json()]
        assert ids == ["confidential-active"]

    def test_link_existing_active_confidential_client_and_audit(self, test_settings):
        import asyncio

        from authglow.core.cache import _reset_cache_registry
        from authglow.services.oauth_client import OAuth2ClientStorage

        _reset_cache_registry()
        self._create_client(test_settings, "introspect-existing")
        client, audit, _service, _ = _build(test_settings)
        created = _create(client).json()
        rs_id = created["resource_server_id"]

        linked = client.post(
            f"/api/resource-servers/{rs_id}/introspection-client",
            json={"client_id": "introspect-existing"},
        )
        assert linked.status_code == 200, linked.text
        body = linked.json()
        assert body["introspection_client_id"] == "introspect-existing"
        assert body["client_id"] == "introspect-existing"
        assert body["client_secret"] is None
        assert client.get(f"/api/resource-servers/{rs_id}").json()[
            "introspection_client_id"
        ] == "introspect-existing"

        assert audit.log_event.await_args.kwargs["event_type"] == (
            "resource_server_introspection_client_linked"
        )
        meta = audit.log_event.await_args.kwargs["metadata"]
        assert meta.resource_server_id == rs_id
        assert meta.introspection_client_id == "introspect-existing"
        assert "secret" not in str(meta.to_dict()).lower()

        # One-to-one: a second Resource Server cannot link the same client.
        other = _create(client, resource_uri="https://other.example.com/mcp").json()
        conflict = client.post(
            f"/api/resource-servers/{other['resource_server_id']}/introspection-client",
            json={"client_id": "introspect-existing"},
        )
        assert conflict.status_code == 422, conflict.text

        # Update path also enforces validation for payload-supplied links.
        public = self._create_client(
            test_settings, "public-client", is_confidential=False
        )
        assert public.is_confidential is False
        bad = client.put(
            f"/api/resource-servers/{other['resource_server_id']}",
            json={"introspection_client_id": "public-client"},
        )
        assert bad.status_code == 422, bad.text

        # Integrity: the stored client still verifies with its plaintext secret.
        stored = asyncio.run(
            OAuth2ClientStorage(settings=test_settings).get_client("introspect-existing")
        )
        assert stored is not None
        assert asyncio.run(
            OAuth2ClientStorage(settings=test_settings).verify_client_secret(
                stored, "secret-value"
            )
        )

    def test_create_dedicated_client_returns_secret_once_and_links(self, test_settings):
        import asyncio

        from authglow.core.cache import _reset_cache_registry
        from authglow.services.oauth_client import OAuth2ClientStorage

        _reset_cache_registry()
        client, audit, _service, _ = _build(test_settings)
        created = _create(client).json()
        rs_id = created["resource_server_id"]

        resp = client.post(
            f"/api/resource-servers/{rs_id}/introspection-client",
            json={"create_dedicated": True, "client_name": "Dedicated Introspection"},
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["introspection_client_id"] == body["client_id"]
        assert body["client_name"] == "Dedicated Introspection"
        secret = body["client_secret"]
        assert isinstance(secret, str) and len(secret) > 20

        meta = audit.log_event.await_args.kwargs["metadata"]
        assert audit.log_event.await_args.kwargs["event_type"] == (
            "resource_server_introspection_client_linked"
        )
        assert meta.client_created is True
        assert meta.introspection_client_id == body["client_id"]
        assert secret not in str(meta.to_dict())

        storage = OAuth2ClientStorage(settings=test_settings)
        stored = asyncio.run(storage.get_client(body["client_id"]))
        assert stored is not None
        assert stored.is_confidential is True
        assert stored.is_active is True
        assert asyncio.run(storage.verify_client_secret(stored, secret))
        assert stored.client_secret != secret  # hashed at rest

    def test_unlink_clears_field_and_audits(self, test_settings):
        from authglow.core.cache import _reset_cache_registry

        _reset_cache_registry()
        self._create_client(test_settings, "introspect-existing")
        client, audit, _service, _ = _build(test_settings)
        created = _create(client).json()
        rs_id = created["resource_server_id"]
        assert client.post(
            f"/api/resource-servers/{rs_id}/introspection-client",
            json={"client_id": "introspect-existing"},
        ).status_code == 200

        unlinked = client.delete(f"/api/resource-servers/{rs_id}/introspection-client")
        assert unlinked.status_code == 200, unlinked.text
        assert unlinked.json()["introspection_client_id"] is None
        assert audit.log_event.await_args.kwargs["event_type"] == (
            "resource_server_introspection_client_unlinked"
        )
        meta = audit.log_event.await_args.kwargs["metadata"]
        assert meta.introspection_client_id is None
        assert meta.changed_fields == ["introspection_client_id"]


class TestResourceServerRbac:
    def test_read_permission_vs_manage_and_admin_read(self, test_settings, permissions_holder):
        client, _audit, _service, _ = _build(test_settings)
        permissions_holder["permissions"] = {"resource_servers.read"}
        assert client.get("/api/resource-servers").status_code == 200
        assert client.post("/api/resource-servers/preview-uri", json={"resource_uri": "https://x.example.com"}).status_code == 200
        assert _create(client).status_code == 403

        permissions_holder["permissions"] = {"admin.read"}
        assert client.get("/api/resource-servers").status_code == 200
        assert _create(client).status_code == 403

        permissions_holder["permissions"] = {"resource_servers.manage"}
        created = _create(client)
        assert created.status_code == 201
        rs_id = created.json()["resource_server_id"]
        assert client.delete(f"/api/resource-servers/{rs_id}").status_code == 200

    def test_clients_manage_does_not_imply_resource_server_manage(
        self, test_settings, permissions_holder
    ):
        client, _audit, _service, _ = _build(test_settings)
        permissions_holder["permissions"] = {"clients.manage"}
        assert client.get("/api/resource-servers").status_code == 403
        assert _create(client).status_code == 403
