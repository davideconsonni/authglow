"""Unit tests for the Resource Server service and namespace guard (file backend)."""

from __future__ import annotations

import asyncio

import pytest
from pydantic import ValidationError

from authglow.models.oauth_client import OAuth2Client
from authglow.models.oauth_consent import OAuth2Consent
from authglow.models.resource_server import (
    ResourceServerClientGrantCreate,
    ResourceServerCreate,
    ResourceServerScopeInput,
    ResourceServerUpdate,
)
from authglow.repositories.dependencies import (
    get_oauth2_client_repository,
    get_oauth2_consent_repository,
    get_resource_server_client_grant_repository,
    get_resource_server_repository,
    get_resource_uri_repository,
)
from authglow.services.oauth_client import OAuth2ClientStorage
from authglow.services.resource_server import ResourceServerService
from authglow.services.resource_uri_namespace import (
    ResourceServerInUseError,
    ResourceUriImmutableError,
    ResourceUriReservedError,
)


def _scope(name: str = "mcp:tools") -> ResourceServerScopeInput:
    return ResourceServerScopeInput(
        name=name, display_name="Tools", description="Use MCP tools"
    )


def _service(test_settings) -> ResourceServerService:
    return ResourceServerService(settings=test_settings)


class TestResourceServerCreate:
    async def test_defaults_by_kind(self, test_settings):
        service = _service(test_settings)
        mcp = await service.create_resource_server(
            ResourceServerCreate(
                name="MCP",
                resource_uri="HTTPS://MCP.Example.com:443/mcp",
                kind="mcp_server",
                allowed_scopes=[_scope()],
            ),
            created_by="admin-1",
        )
        assert mcp.resource_uri == "https://mcp.example.com/mcp"
        assert mcp.client_access_policy == "any_client"

        api = await service.create_resource_server(
            ResourceServerCreate(
                name="API",
                resource_uri="https://api.example.com/v1",
                kind="api",
                allowed_scopes=[_scope("files:read")],
            )
        )
        assert api.client_access_policy == "restricted"

        registry = await get_resource_uri_repository(settings=test_settings).get(
            mcp.resource_uri
        )
        assert registry is not None
        assert registry.state == "active"
        assert registry.resource_server_id == mcp.resource_server_id

    async def test_invalid_uri_and_scope_definitions_rejected(self, test_settings):
        service = _service(test_settings)
        with pytest.raises(ValueError):
            await service.create_resource_server(
                ResourceServerCreate(
                    name="Bad",
                    resource_uri="https://mcp.example.com/a%2Fb",
                )
            )
        for forbidden in ("openid", "offline_access", "admin", "email"):
            with pytest.raises(ValidationError):
                ResourceServerScopeInput(name=forbidden, description="forbidden")
        with pytest.raises(ValidationError):
            ResourceServerCreate(
                name="Dup",
                resource_uri="https://dup.example.com/mcp",
                allowed_scopes=[_scope("mcp:tools"), _scope("mcp:tools")],
            )

    async def test_reserved_namespace_collisions(self, test_settings):
        service = _service(test_settings)
        test_settings.cimd_protected_identifiers = ["https://protected.example.com/mcp"]
        for uri in (
            "authglow-internal",
            test_settings.oauth2_client_id,
            "https://protected.example.com/mcp",
        ):
            with pytest.raises(ResourceUriReservedError):
                # Bypass schema canonicalization constraints by using non-URI
                # identifiers through the canonicalizer-friendly branch below.
                if "://" not in uri:
                    # Use service internals directly: collision must be checked
                    # against the exact canonical string.
                    await service.namespace_guard.assert_resource_uri_available(uri)
                else:
                    await service.create_resource_server(
                        ResourceServerCreate(name="Collision", resource_uri=uri)
                    )

        client_repo = get_oauth2_client_repository(settings=test_settings)
        await client_repo.create(
            OAuth2Client(
                client_id="https://existing-client.example.com/mcp",
                client_secret="hash",
                client_name="Existing",
                redirect_uris=["https://existing-client.example.com/cb"],
            )
        )
        with pytest.raises(ResourceUriReservedError):
            await service.create_resource_server(
                ResourceServerCreate(
                    name="Reverse collision",
                    resource_uri="https://existing-client.example.com/mcp",
                )
            )

    async def test_concurrent_create_conflict(self, test_settings):
        service = _service(test_settings)
        payload = ResourceServerCreate(
            name="Race", resource_uri="https://race.example.com/mcp"
        )
        results = await asyncio.gather(
            service.create_resource_server(payload),
            service.create_resource_server(payload),
            return_exceptions=True,
        )
        assert sum(isinstance(r, ResourceUriReservedError) for r in results) == 1
        assert sum(r is not None and not isinstance(r, Exception) for r in results) == 1


class TestResourceServerUpdateLifecycle:
    async def test_update_and_immutable_uri(self, test_settings):
        service = _service(test_settings)
        created = await service.create_resource_server(
            ResourceServerCreate(
                name="MCP",
                resource_uri="https://mcp.example.com/mcp",
                kind="mcp_server",
                allowed_scopes=[_scope()],
            )
        )
        updated = await service.update_resource_server(
            created.resource_server_id,
            ResourceServerUpdate(
                name="Renamed",
                description="Updated",
                client_access_policy="restricted",
                logo_uri="https://cdn.example.com/logo.png",
                documentation_uri="https://docs.example.com",
                policy_uri="https://example.com/privacy",
                tos_uri="https://example.com/terms",
                access_token_lifetime=600,
            ),
            updated_by="admin-2",
        )
        assert updated.name == "Renamed"
        assert updated.access_token_lifetime == 600
        assert updated.logo_uri == "https://cdn.example.com/logo.png"

        with pytest.raises(ResourceUriImmutableError):
            await service.update_resource_server(
                created.resource_server_id,
                ResourceServerUpdate(resource_uri="https://other.example.com/mcp"),
            )
        # Supplying the same canonical URI is not a change.
        same = await service.update_resource_server(
            created.resource_server_id,
            ResourceServerUpdate(resource_uri="HTTPS://MCP.EXAMPLE.COM:443/mcp"),
        )
        assert same.resource_uri == "https://mcp.example.com/mcp"

    async def test_disable_and_enable_persist(self, test_settings):
        service = _service(test_settings)
        created = await service.create_resource_server(
            ResourceServerCreate(name="MCP", resource_uri="https://mcp.example.com/mcp")
        )
        disabled = await service.set_resource_server_active(
            created.resource_server_id, False, updated_by="admin-1"
        )
        assert disabled.is_active is False
        assert (await service.get_resource_server(created.resource_server_id)).is_active is False
        enabled = await service.set_resource_server_active(
            created.resource_server_id, True, updated_by="admin-1"
        )
        assert enabled.is_active is True

    async def test_delete_tombstones_uri_forever(self, test_settings):
        service = _service(test_settings)
        created = await service.create_resource_server(
            ResourceServerCreate(name="MCP", resource_uri="https://mcp.example.com/mcp")
        )
        await service.delete_resource_server(created.resource_server_id, deleted_by="admin-1")
        assert await service.get_resource_server(created.resource_server_id) is None
        assert await service.get_resource_server_by_uri("https://mcp.example.com/mcp") is None

        registry = await get_resource_uri_repository(settings=test_settings).get(
            "https://mcp.example.com/mcp"
        )
        assert registry is not None
        assert registry.state == "tombstoned"
        assert registry.tombstoned_by == "admin-1"
        assert registry.tombstoned_at is not None

        with pytest.raises(ResourceUriReservedError):
            await service.create_resource_server(
                ResourceServerCreate(name="Again", resource_uri="https://mcp.example.com/mcp")
            )
        storage = OAuth2ClientStorage(settings=test_settings)
        with pytest.raises(ResourceUriReservedError):
            await storage.create_client(
                OAuth2Client(
                    client_id="https://mcp.example.com/mcp",
                    client_secret="hash",
                    client_name="Reserved",
                ),
                "secret",
            )

    async def test_delete_blocked_by_active_consent_or_grant(self, test_settings):
        service = _service(test_settings)
        server = await service.create_resource_server(
            ResourceServerCreate(
                name="MCP",
                resource_uri="https://mcp.example.com/mcp",
                allowed_scopes=[_scope()],
            )
        )
        grant, action = await service.create_client_grant(
            server.resource_server_id,
            ResourceServerClientGrantCreate(client_id="c-1", scopes=["mcp:tools"]),
        )
        assert action == "granted"
        with pytest.raises(ResourceServerInUseError, match="disable"):
            await service.delete_resource_server(server.resource_server_id)

        # Revoking the grant leaves a tombstone that does not block deletion.
        revoked, _ = await service.revoke_client_grant(
            server.resource_server_id, grant.grant_id, actor_id="admin-1"
        )
        assert revoked.status == "revoked"
        # Re-grant explicitly transitions the tombstone back to active.
        regranted, regrant_action = await service.create_client_grant(
            server.resource_server_id,
            ResourceServerClientGrantCreate(client_id="c-1", scopes=["mcp:tools"]),
        )
        assert regrant_action == "regranted"
        assert regranted.status == "active"
        await service.revoke_client_grant(server.resource_server_id, grant.grant_id)

        consent_repo = get_oauth2_consent_repository(settings=test_settings)
        await consent_repo.create(
            OAuth2Consent(
                user_id="u-1",
                client_id="c-1",
                scopes=["mcp:tools"],
                resource_server_id=server.resource_server_id,
                resource_uri=server.resource_uri,
            )
        )
        with pytest.raises(ResourceServerInUseError):
            await service.delete_resource_server(server.resource_server_id)

        # Remove the active consent; revoked grant tombstone no longer blocks.
        await consent_repo.delete_for_user_client("u-1", "c-1")
        await service.delete_resource_server(server.resource_server_id, deleted_by="admin-1")
        grants = await get_resource_server_client_grant_repository(
            settings=test_settings
        ).list_for_resource(server.resource_server_id)
        assert grants == []
        assert (await get_resource_server_repository(settings=test_settings).get_by_id(
            server.resource_server_id
        )) is None


class TestResourceServerNamespaceSymmetry:
    async def test_client_create_and_resolver_reject_reserved_uri(self, test_settings):
        service = _service(test_settings)
        resource = await service.create_resource_server(
            ResourceServerCreate(name="MCP", resource_uri="https://mcp.example.com/mcp")
        )
        storage = OAuth2ClientStorage(settings=test_settings)
        with pytest.raises(ResourceUriReservedError):
            await storage.create_client(
                OAuth2Client(
                    client_id=resource.resource_uri,
                    client_secret="hash",
                    client_name="Bad",
                ),
                "secret",
            )

        # Legacy pre-existing row colliding with a reserved URI fails closed.
        client_repo = get_oauth2_client_repository(settings=test_settings)
        await get_resource_uri_repository(settings=test_settings).create(
            __import__(
                "authglow.models.resource_server", fromlist=["ResourceUriRecord"]
            ).ResourceUriRecord(canonical_uri="https://legacy.example.com/mcp", state="tombstoned")
        )
        await client_repo.create(
            OAuth2Client(
                client_id="https://legacy.example.com/mcp",
                client_secret="hash",
                client_name="Legacy",
            )
        )
        assert await storage.get_client("https://legacy.example.com/mcp") is None
