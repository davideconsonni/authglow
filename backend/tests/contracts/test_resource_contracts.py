"""Contract tests: Resource Server, permanent URI registry and client grants."""

from __future__ import annotations

import asyncio

import pytest

from authglow.models.oauth_client import OAuth2Client
from authglow.models.resource_server import (
    ResourceServer,
    ResourceServerClientGrant,
    ResourceServerScope,
)
from authglow.repositories.exceptions import EntityAlreadyExistsError
from authglow.repositories.protocols import (
    ResourceServerClientGrantRepository,
    ResourceServerRepository,
    ResourceUriRepository,
)

FAKE_HASH = "$2b$04$placeholder.not.a.real.hash"


def make_server(
    server_id: str = "rs-1",
    uri: str = "https://mcp.example.com/mcp",
    kind: str = "mcp_server",
) -> ResourceServer:
    return ResourceServer(
        resource_server_id=server_id,
        name=f"Server {server_id}",
        resource_uri=uri,
        kind=kind,  # type: ignore[arg-type]
        client_access_policy="any_client" if kind == "mcp_server" else "restricted",
        allowed_scopes=[ResourceServerScope(name="mcp:tools", description="Call tools")],
    )


class TestResourceServerRepositoryContract:
    async def test_create_get_update_list_delete_and_tombstone(self, backend):
        repo = backend.repo("resource_server")
        uris = backend.repo("resource_uri")
        assert isinstance(repo, ResourceServerRepository)
        assert isinstance(uris, ResourceUriRepository)

        server = make_server()
        await repo.create(server, actor_id="admin-1")

        loaded = await repo.get_by_id("rs-1")
        assert loaded is not None
        assert loaded.resource_uri == "https://mcp.example.com/mcp"
        assert [s.name for s in loaded.allowed_scopes] == ["mcp:tools"]
        by_uri = await repo.get_by_resource_uri("https://mcp.example.com/mcp")
        assert by_uri is not None and by_uri.resource_server_id == "rs-1"

        record = await uris.get("https://mcp.example.com/mcp")
        assert record is not None
        assert record.state == "active"
        assert record.resource_server_id == "rs-1"

        loaded.name = "Renamed"
        loaded.allowed_scopes = [
            ResourceServerScope(name="files:read", description="Read files")
        ]
        await repo.update(loaded)
        assert (await repo.get_by_id("rs-1")).name == "Renamed"
        assert [s.name for s in (await repo.get_by_id("rs-1")).allowed_scopes] == [
            "files:read"
        ]

        listed = await repo.list(active_only=True, kind="mcp_server")
        assert [s.resource_server_id for s in listed] == ["rs-1"]
        assert await repo.list(kind="api") == []

        assert await repo.delete("rs-1", actor_id="admin-del") is True
        assert await repo.get_by_id("rs-1") is None
        tombstone = await uris.get("https://mcp.example.com/mcp")
        assert tombstone is not None
        assert tombstone.state == "tombstoned"
        assert tombstone.tombstoned_by == "admin-del"
        assert tombstone.tombstoned_at is not None

        # Registry row is permanent: creation with the same URI is rejected.
        with pytest.raises(EntityAlreadyExistsError):
            await repo.create(make_server("rs-2"))

    async def test_concurrent_create_conflict(self, backend):
        repo = backend.repo("resource_server")
        results = await asyncio.gather(
            repo.create(make_server("rs-a", "https://race.example.com/mcp")),
            repo.create(make_server("rs-b", "https://race.example.com/mcp")),
            return_exceptions=True,
        )
        failures = [r for r in results if isinstance(r, Exception)]
        successes = [r for r in results if not isinstance(r, Exception)]
        assert len(successes) == 1
        assert len(failures) == 1
        assert isinstance(failures[0], EntityAlreadyExistsError)


class TestResourceUriRepositoryContract:
    async def test_register_tombstone_and_survive(self, backend):
        uris = backend.repo("resource_uri")
        record = await uris.register_active("https://api.example.com", "rs-1")
        assert record.state == "active"
        assert await uris.exists("https://api.example.com") is True
        with pytest.raises(EntityAlreadyExistsError):
            await uris.register_active("https://api.example.com", "rs-2")

        assert await uris.tombstone("https://api.example.com", actor_id="admin") is True
        loaded = await uris.get("https://api.example.com")
        assert loaded is not None and loaded.state == "tombstoned"
        assert "https://api.example.com" in await uris.list_reserved()
        # Tombstoned rows still block registration.
        with pytest.raises(EntityAlreadyExistsError):
            await uris.register_active("https://api.example.com", "rs-3")


class TestResourceServerClientGrantRepositoryContract:
    async def test_grant_tombstone_persistence(self, backend):
        servers = backend.repo("resource_server")
        grants = backend.repo("resource_server_client_grant")
        assert isinstance(grants, ResourceServerClientGrantRepository)
        await servers.create(make_server())

        grant = ResourceServerClientGrant(
            resource_server_id="rs-1",
            client_id="client-1",
            scopes=["mcp:tools"],
            allow_user_delegation=True,
            allow_client_credentials=True,
        )
        await grants.create(grant)
        loaded = await grants.get_for_resource_client("rs-1", "client-1")
        assert loaded is not None and loaded.status == "active"

        revoked = await grants.revoke(
            grant.grant_id, revoked_by="admin-1", reason="abuse"
        )
        assert revoked is not None
        assert revoked.status == "revoked"
        assert revoked.revoked_by == "admin-1"
        assert revoked.revoked_reason == "abuse"
        assert revoked.revoked_at is not None

        # Tombstone remains visible and occupies the unique (resource, client) slot.
        fetched = await grants.get_for_resource_client("rs-1", "client-1")
        assert fetched is not None and fetched.status == "revoked"
        assert len(await grants.list_for_resource("rs-1")) == 1
        assert await grants.list_for_resource("rs-1", include_revoked=False) == []
        with pytest.raises(EntityAlreadyExistsError):
            await grants.create(
                ResourceServerClientGrant(
                    resource_server_id="rs-1",
                    client_id="client-1",
                    scopes=["mcp:tools"],
                )
            )

        # Re-grant is explicit and clears revocation fields.
        fetched.status = "active"
        fetched.revoked_at = None
        fetched.revoked_by = None
        fetched.revoked_reason = None
        await grants.update(fetched)
        regranted = await grants.get_for_resource_client("rs-1", "client-1")
        assert regranted is not None and regranted.status == "active"

        # Revoke again, then delete Resource Server: tombstones removed with resource.
        await grants.revoke(grant.grant_id, revoked_by="admin-1")
        assert await grants.delete_for_resource("rs-1") == 1
        assert await grants.get_for_resource_client("rs-1", "client-1") is None


class TestClientNamespaceRepositoryGuardContract:
    async def test_client_create_rejects_active_and_tombstoned_resource_uri(self, backend):
        servers = backend.repo("resource_server")
        clients = backend.repo("oauth2_client")
        await servers.create(make_server())

        reserved_client = OAuth2Client(
            client_id="https://mcp.example.com/mcp",
            client_secret=FAKE_HASH,
            client_name="Colliding",
            redirect_uris=["https://rp.example.com/cb"],
        )
        from authglow.core.resource_uri import ResourceUriReservedError

        with pytest.raises(ResourceUriReservedError):
            await clients.create(reserved_client)

        await servers.delete("rs-1")
        with pytest.raises(ResourceUriReservedError):
            await clients.create(reserved_client)
