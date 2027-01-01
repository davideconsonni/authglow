"""CIMD namespace gate: reserved resource URIs rejected before allowlist/fetch."""

from __future__ import annotations

from unittest.mock import AsyncMock

from authglow.models.resource_server import ResourceServerCreate
from authglow.services.cimd import CIMDResolver
from authglow.services.resource_server import ResourceServerService


class TestCimdNamespaceGate:
    async def test_reserved_resource_uri_rejected_before_allowlist_or_fetch(self, test_settings):
        service = ResourceServerService(settings=test_settings)
        resource = await service.create_resource_server(
            ResourceServerCreate(
                name="MCP", resource_uri="https://mcp.example.com/mcp", kind="mcp_server"
            )
        )
        test_settings.cimd_enabled = True
        test_settings.cimd_mode = "open"
        fetch = AsyncMock(return_value={"client_id": resource.resource_uri})
        resolver = CIMDResolver(settings=test_settings, fetch_document=fetch)
        assert await resolver.resolve(resource.resource_uri) is None
        fetch.assert_not_awaited()

    async def test_protected_identifier_rejected_before_fetch(self, test_settings):
        test_settings.cimd_enabled = True
        test_settings.cimd_mode = "open"
        test_settings.cimd_protected_identifiers = ["https://protected.example.com/client"]
        fetch = AsyncMock(return_value={})
        resolver = CIMDResolver(settings=test_settings, fetch_document=fetch)
        assert await resolver.resolve("https://protected.example.com/client") is None
        fetch.assert_not_awaited()
