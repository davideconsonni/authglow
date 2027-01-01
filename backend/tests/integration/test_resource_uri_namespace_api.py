"""Integration tests for the symmetric ResourceUriNamespace guard on admin/DCR/RFC 7592."""

from __future__ import annotations

import base64

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from authglow.api.oauth_client import router as oauth_client_router
from authglow.api.oidc import router as oidc_router
from authglow.api.resource_server import (
    get_resource_server_service,
    router as resource_server_router,
)
from authglow.services.resource_server import ResourceServerService


@pytest.fixture
def app_client(admin_auth_headers, test_settings) -> TestClient:
    app = FastAPI()
    app.include_router(resource_server_router)
    app.include_router(oauth_client_router)
    app.include_router(oidc_router)
    service = ResourceServerService(settings=test_settings)
    app.dependency_overrides[get_resource_server_service] = lambda: service
    return TestClient(app, headers=admin_auth_headers)


def _create_resource(client: TestClient, uri: str = "https://mcp.example.com/mcp") -> dict:
    response = client.post(
        "/api/resource-servers",
        json={"name": "MCP", "resource_uri": uri, "kind": "mcp_server"},
    )
    assert response.status_code == 201, response.text
    return response.json()


class TestSymmetricNamespaceApi:
    def test_admin_client_create_and_update_reject_reserved(self, app_client):
        resource = _create_resource(app_client)
        uri = resource["resource_uri"]

        create_reserved = app_client.post(
            "/api/oauth-clients",
            json={
                "client_id": uri,
                "client_name": "Reserved Client",
                "redirect_uris": ["https://example.com/cb"],
                "grant_types": ["authorization_code"],
            },
        )
        assert create_reserved.status_code == 409
        assert "resource_uri_reserved" in create_reserved.json()["detail"]

        normal = app_client.post(
            "/api/oauth-clients",
            json={
                "client_id": "normal-client",
                "client_name": "Normal Client",
                "redirect_uris": ["https://example.com/cb"],
                "grant_types": ["authorization_code"],
            },
        )
        assert normal.status_code == 201, normal.text

        update_reserved = app_client.put(
            "/api/oauth-clients/normal-client",
            json={"client_id": uri},
        )
        assert update_reserved.status_code == 409
        assert "resource_uri_reserved" in update_reserved.json()["detail"]

    def test_dcr_and_rfc7592_reject_reserved(self, app_client):
        resource = _create_resource(app_client, "https://dcr.example.com/mcp")
        uri = resource["resource_uri"]

        dcr = app_client.post(
            "/oauth2/register",
            json={
                "client_id": uri,
                "client_name": "DCR Reserved",
                "redirect_uris": ["https://example.com/cb"],
            },
        )
        assert dcr.status_code == 409, dcr.text
        assert "resource_uri_reserved" in dcr.json()["detail"]

        normal = app_client.post(
            "/api/oauth-clients",
            json={
                "client_id": "dcr-managed",
                "client_name": "Managed Client",
                "redirect_uris": ["https://example.com/cb"],
                "grant_types": ["authorization_code"],
            },
        )
        assert normal.status_code == 201, normal.text
        secret = normal.json()["client_secret"]
        basic = base64.b64encode(f"dcr-managed:{secret}".encode()).decode()
        rfc7592 = app_client.put(
            "/oauth2/register/dcr-managed",
            headers={"Authorization": f"Basic {basic}"},
            json={"client_id": uri},
        )
        assert rfc7592.status_code == 409, rfc7592.text
        assert "resource_uri_reserved" in rfc7592.json()["detail"]

    def test_tombstoned_uri_reserved_against_client_creation(self, app_client):
        resource = _create_resource(app_client, "https://gone.example.com/mcp")
        uri = resource["resource_uri"]
        delete = app_client.delete(f"/api/resource-servers/{resource['resource_server_id']}")
        assert delete.status_code == 200, delete.text
        create_reserved = app_client.post(
            "/api/oauth-clients",
            json={
                "client_id": uri,
                "client_name": "Reserved Client",
                "redirect_uris": ["https://example.com/cb"],
                "grant_types": ["authorization_code"],
            },
        )
        assert create_reserved.status_code == 409
        assert "resource_uri_reserved" in create_reserved.json()["detail"]
