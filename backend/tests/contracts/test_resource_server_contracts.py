"""Contract tests: Resource Server, URI registry and client grant repositories."""

from __future__ import annotations

import asyncio

import pytest

from authglow.repositories.exceptions import EntityAlreadyExistsError
from authglow.repositories.protocols import (
    ResourceServerClientGrantRepository,
    ResourceServerRepository,
    ResourceUriRepository,
)

from .factories import (
    make_resource_grant,
    make_resource_server,
    make_resource_uri,
)


class TestResourceServerRepositoryContract:
    async def test_crud_list_and_scopes_round_trip(self, backend):
        repo = backend.repo("resource_server")
        assert isinstance(repo, ResourceServerRepository)
        server = make_resource_server("rs-crud")
        await repo.create(server)

        fetched = await repo.get_by_id("rs-crud")
        assert fetched is not None
        assert fetched.resource_uri == "https://resource.example.com/mcp"
        assert [s.name for s in fetched.allowed_scopes] == ["mcp:tools"]
        assert fetched.allowed_scopes[0].display_name == "Tools"

        by_uri = await repo.get_by_uri("https://resource.example.com/mcp")
        assert by_uri is not None
        assert by_uri.resource_server_id == "rs-crud"

        fetched.name = "Renamed"
        fetched.allowed_scopes[0].description = "Updated"
        await repo.update(fetched)
        updated = await repo.get_by_id("rs-crud")
        assert updated is not None and updated.name == "Renamed"
        assert updated.allowed_scopes[0].description == "Updated"

        listed = await repo.list(limit=10, offset=0)
        assert [r.resource_server_id for r in listed] == ["rs-crud"]
        assert await repo.list(active_only=True) == listed
        assert await repo.list(kind="api") == []

        assert await repo.delete("rs-crud") is True
        assert await repo.get_by_id("rs-crud") is None
        assert await repo.delete("rs-crud") is False

    async def test_duplicate_create_raises(self, backend):
        repo = backend.repo("resource_server")
        await repo.create(make_resource_server("rs-dup"))
        with pytest.raises(EntityAlreadyExistsError):
            await repo.create(make_resource_server("rs-dup-2"))


class TestResourceUriRepositoryContract:
    async def test_permanent_tombstone_never_deleted(self, backend):
        repo = backend.repo("resource_uri")
        assert isinstance(repo, ResourceUriRepository)
        record = make_resource_uri()
        await repo.create(record)
        assert await repo.exists(record.canonical_uri) is True
        assert (await repo.get(record.canonical_uri)).state == "active"

        tombstoned = await repo.tombstone(record.canonical_uri, tombstoned_by="admin-1")
        assert tombstoned is not None
        assert tombstoned.state == "tombstoned"
        assert tombstoned.tombstoned_by == "admin-1"
        assert tombstoned.tombstoned_at is not None
        # Still present forever and blocks reuse.
        assert await repo.exists(record.canonical_uri) is True
        assert (await repo.get(record.canonical_uri)).state == "tombstoned"
        with pytest.raises(EntityAlreadyExistsError):
            await repo.create(make_resource_uri(state="active"))
        assert not hasattr(repo, "delete")

    async def test_concurrent_create_conflict(self, backend):
        repo_one = backend.repo("resource_uri")
        repo_two = backend.repo("resource_uri")
        first = make_resource_uri("https://race.example.com/mcp", resource_server_id="rs-a")
        second = make_resource_uri("https://race.example.com/mcp", resource_server_id="rs-b")
        results = await asyncio.gather(
            repo_one.create(first),
            repo_two.create(second),
            return_exceptions=True,
        )
        successes = [r for r in results if r is None]
        conflicts = [r for r in results if isinstance(r, EntityAlreadyExistsError)]
        assert len(successes) == 1
        assert len(conflicts) == 1

    async def test_list_all_contains_active_and_tombstoned(self, backend):
        repo = backend.repo("resource_uri")
        await repo.create(make_resource_uri("https://a.example.com/mcp", resource_server_id="rs-a"))
        await repo.create(make_resource_uri("https://b.example.com/mcp", resource_server_id="rs-b"))
        await repo.tombstone("https://a.example.com/mcp", tombstoned_by="admin-1")
        rows = await repo.list_all()
        assert {row.canonical_uri for row in rows} == {
            "https://a.example.com/mcp",
            "https://b.example.com/mcp",
        }
        states = {row.canonical_uri: row.state for row in rows}
        assert states["https://a.example.com/mcp"] == "tombstoned"
        assert states["https://b.example.com/mcp"] == "active"


class TestResourceServerClientGrantRepositoryContract:
    async def test_grant_and_revoked_tombstone_persistence(self, backend):
        await backend.repo("resource_server").create(make_resource_server("rs-1"))
        repo = backend.repo("resource_server_client_grant")
        assert isinstance(repo, ResourceServerClientGrantRepository)
        grant = make_resource_grant()
        await repo.create(grant)
        loaded = await repo.get_by_id("grant-1")
        assert loaded is not None
        assert loaded.client_id == "client-1"
        assert loaded.scopes == ["mcp:tools"]

        # Revocation tombstone keeps the row and the unique slot.
        loaded.status = "revoked"
        await repo.update(loaded)
        tombstone = await repo.get_for_resource_client("rs-1", "client-1")
        assert tombstone is not None and tombstone.status == "revoked"
        with pytest.raises(EntityAlreadyExistsError):
            await repo.create(make_resource_grant("grant-2"))

        listed = await repo.list_for_resource("rs-1")
        assert [g.grant_id for g in listed] == ["grant-1"]
        assert await repo.list_for_resource("rs-1", status="active") == []
        assert len(await repo.list_for_resource("rs-1", status="revoked")) == 1

        # Explicit re-grant reuses the same row.
        tombstone.status = "active"
        await repo.update(tombstone)
        regranted = await repo.get_for_resource_client("rs-1", "client-1")
        assert regranted is not None and regranted.status == "active"

        await repo.create(make_resource_grant("grant-3", client_id="client-2"))
        deleted = await repo.delete_for_resource("rs-1")
        assert deleted == 2
        assert await repo.list_for_resource("rs-1") == []
