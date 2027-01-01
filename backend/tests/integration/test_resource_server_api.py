"""Integration tests for the Resource Servers admin API."""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from authglow.api.dependencies import get_audit_service
from authglow.api.resource_server import (
    get_resource_server_service,
    router,
)
from authglow.services.resource_server import ResourceServerService


class _AuditSpy:
    def __init__(self) -> None:
        self.events: list[dict] = []
        self.log_event = AsyncMock(side_effect=self._record)

    async def _record(self, **kwargs):
        self.events.append(kwargs)


@pytest.fixture
def audit_spy() -> _AuditSpy:
    return _AuditSpy()


@pytest.fixture
def api_client(admin_auth_headers, test_settings, audit_spy) -> TestClient:
    app = FastAPI()
    app.include_router(router)
    service = ResourceServerService(settings=test_settings)
    app.dependency_overrides[get_resource_server_service] = lambda: service
    app.dependency_overrides[get_audit_service] = lambda: audit_spy
    return TestClient(app, headers=admin_auth_headers)


def _payload(resource_uri: str = "https://mcp.example.com/mcp", kind: str = "mcp_server"):
    return {
        "name": "MCP Server",
        "resource_uri": resource_uri,
        "kind": kind,
        "description": "Example",
        "allowed_scopes": [
            {"name": "mcp:tools", "display_name": "Tools", "description": "Use tools"}
        ],
    }


class TestResourceServerApiLifecycle:
    def test_create_list_get_update_disable_delete(self, api_client, audit_spy):
        created = api_client.post("/api/resource-servers", json=_payload())
        assert created.status_code == 201, created.text
        body = created.json()
        resource_id = body["resource_server_id"]
        assert body["resource_uri"] == "https://mcp.example.com/mcp"
        assert body["kind"] == "mcp_server"
        assert body["client_access_policy"] == "any_client"
        assert body["allowed_scopes"][0]["description"] == "Use tools"
        assert body["is_active"] is True

        listed = api_client.get("/api/resource-servers?kind=mcp_server&active_only=true")
        assert listed.status_code == 200
        assert [r["resource_server_id"] for r in listed.json()] == [resource_id]

        fetched = api_client.get(f"/api/resource-servers/{resource_id}")
        assert fetched.status_code == 200
        assert fetched.json()["name"] == "MCP Server"

        updated = api_client.put(
            f"/api/resource-servers/{resource_id}",
            json={
                "name": "Renamed",
                "description": "New description",
                "client_access_policy": "restricted",
                "allowed_scopes": [
                    {"name": "mcp:tools", "display_name": "Tools", "description": "Changed"}
                ],
                "logo_uri": "https://cdn.example.com/logo.png",
                "documentation_uri": "https://docs.example.com",
                "policy_uri": "https://example.com/policy",
                "tos_uri": "https://example.com/tos",
                "access_token_lifetime": 900,
            },
        )
        assert updated.status_code == 200, updated.text
        assert updated.json()["name"] == "Renamed"
        assert updated.json()["access_token_lifetime"] == 900
        assert updated.json()["policy_uri"] == "https://example.com/policy"

        immutable = api_client.put(
            f"/api/resource-servers/{resource_id}",
            json={"resource_uri": "https://other.example.com/mcp"},
        )
        assert immutable.status_code == 409
        assert "resource_uri_immutable" in immutable.json()["detail"]

        disabled = api_client.post(f"/api/resource-servers/{resource_id}/disable")
        assert disabled.status_code == 200
        assert disabled.json()["is_active"] is False
        assert api_client.get(f"/api/resource-servers/{resource_id}").json()["is_active"] is False
        enabled = api_client.post(f"/api/resource-servers/{resource_id}/enable")
        assert enabled.json()["is_active"] is True

        deleted = api_client.delete(f"/api/resource-servers/{resource_id}")
        assert deleted.status_code == 200
        assert api_client.get(f"/api/resource-servers/{resource_id}").status_code == 404

        # Tombstoned URI cannot be reused (create or client id).
        again = api_client.post("/api/resource-servers", json=_payload())
        assert again.status_code == 409
        assert "resource_uri_reserved" in again.json()["detail"]

        event_types = [event["event_type"] for event in audit_spy.events]
        assert "resource_server_created" in event_types
        assert "resource_server_updated" in event_types
        assert "resource_server_disabled" in event_types
        assert "resource_server_enabled" in event_types
        assert "resource_server_deleted" in event_types
        created_event = next(
            e for e in audit_spy.events if e["event_type"] == "resource_server_created"
        )
        assert created_event["metadata"]["resource_server_id"] == resource_id
        assert created_event["metadata"]["resource_uri"] == "https://mcp.example.com/mcp"
        assert created_event["metadata"]["kind"] == "mcp_server"
        assert "changed_fields" in created_event["metadata"]
        updated_event = next(
            e for e in audit_spy.events if e["event_type"] == "resource_server_updated"
        )
        assert "name" in updated_event["metadata"]["changed_fields"]
        assert "resource_uri" not in str(updated_event["metadata"].get("secrets", ""))
        assert "client_secret" not in str(created_event["metadata"])

    def test_create_defaults_and_validation(self, api_client):
        api = api_client.post(
            "/api/resource-servers",
            json={
                "name": "API",
                "resource_uri": "HTTPS://API.Example.COM:443/v1/",
                "kind": "api",
            },
        )
        assert api.status_code == 201, api.text
        assert api.json()["resource_uri"] == "https://api.example.com/v1/"
        assert api.json()["client_access_policy"] == "restricted"

        existing = api_client.post(
            "/api/resource-servers",
            json={"name": "Dup", "resource_uri": "https://api.example.com/v1/"},
        )
        assert existing.status_code == 409
        assert "resource_uri_reserved" in existing.json()["detail"]

        invalid_uri = api_client.post(
            "/api/resource-servers",
            json={"name": "Bad", "resource_uri": "https://mcp.example.com/a%2Fb"},
        )
        assert invalid_uri.status_code == 422

        invalid_scope = api_client.post(
            "/api/resource-servers",
            json={
                "name": "BadScope",
                "resource_uri": "https://badscope.example.com/mcp",
                "allowed_scopes": [
                    {"name": "offline_access", "description": "not allowed"}
                ],
            },
        )
        assert invalid_scope.status_code == 422

        reserved = api_client.post(
            "/api/resource-servers",
            json={"name": "Internal", "resource_uri": "authglow-internal"},
        )
        assert reserved.status_code == 409
        assert "resource_uri_reserved" in reserved.json()["detail"]

        test_first_party = api_client.post(
            "/api/resource-servers",
            json={"name": "FirstParty", "resource_uri": "test-client-id"},
        )
        assert test_first_party.status_code == 409
        assert "resource_uri_reserved" in test_first_party.json()["detail"]

        bad_lifetime = api_client.post(
            "/api/resource-servers",
            json={
                "name": "Lifetime",
                "resource_uri": "https://lifetime.example.com/mcp",
                "access_token_lifetime": 10,
            },
        )
        assert bad_lifetime.status_code == 422


class TestResourceServerGrantLifecycleApi:
    def test_grant_revoke_delete_block_and_tombstone(self, api_client):
        created = api_client.post("/api/resource-servers", json=_payload())
        resource_id = created.json()["resource_server_id"]
        grant_resp = api_client.post(
            f"/api/resource-servers/{resource_id}/client-grants",
            json={
                "client_id": "client-1",
                "scopes": ["mcp:tools"],
                "allow_user_delegation": True,
                "allow_client_credentials": True,
            },
        )
        assert grant_resp.status_code == 201, grant_resp.text
        grant_id = grant_resp.json()["grant_id"]
        assert grant_resp.json()["status"] == "active"

        blocked = api_client.delete(f"/api/resource-servers/{resource_id}")
        assert blocked.status_code == 409
        assert "disable" in blocked.json()["detail"].lower()

        revoked = api_client.delete(
            f"/api/resource-servers/{resource_id}/client-grants/{grant_id}"
        )
        assert revoked.status_code == 200
        assert revoked.json()["status"] == "revoked"

        unblocked = api_client.delete(f"/api/resource-servers/{resource_id}")
        assert unblocked.status_code == 200
