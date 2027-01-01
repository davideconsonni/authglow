"""File-backed persistence for Resource Servers, URL registry and grants."""

from __future__ import annotations

import hashlib
from datetime import datetime
from typing import List, Optional

from authglow.core.concurrency import named_lock
from authglow.core.config import Settings
from authglow.core.datetime import utcnow
from authglow.core.resource_uri import ResourceUriImmutableError
from authglow.models.resource_server import (
    ResourceServer,
    ResourceServerClientGrant,
)
from authglow.models.resource_uri import ResourceUriRecord
from authglow.repositories.exceptions import EntityAlreadyExistsError
from authglow.repositories.file.base import BaseFileRepository
from authglow.repositories.protocols import (
    ResourceServerClientGrantRepository,
    ResourceServerRepository,
    ResourceUriRepository,
)


def _uri_key(canonical_uri: str) -> str:
    """Path-safe deterministic key for a canonical URI (never raw path chars)."""
    return hashlib.sha256(canonical_uri.encode("utf-8")).hexdigest()


def _client_key(client_id: str) -> str:
    return hashlib.sha256(client_id.encode("utf-8")).hexdigest()


class FileResourceUriRepository(BaseFileRepository, ResourceUriRepository):
    """Permanent registry of canonical Resource URIs.

    File layout: ``<storage_path>/resource_uris/<sha256(canonical_uri)>.json``.
    Rows are never deleted — deletion only flips ``state`` to ``tombstoned``.
    """

    _subdir = "resource_uris"

    def __init__(self, settings: Optional[Settings] = None) -> None:
        super().__init__(settings)

    def _path_for(self, canonical_uri: str) -> str:
        return self._path(f"{_uri_key(canonical_uri)}.json")

    async def get(self, canonical_uri: str) -> Optional[ResourceUriRecord]:
        path = self._path_for(canonical_uri)
        if not await self._exists(path):
            return None
        data = await self._read_json(path)
        if data is None:
            return None
        try:
            record = ResourceUriRecord(**data)
        except Exception:
            return None
        if record.canonical_uri != canonical_uri:
            return None
        return record

    async def exists(self, canonical_uri: str) -> bool:
        return await self.get(canonical_uri) is not None

    async def register_active(
        self,
        canonical_uri: str,
        resource_server_id: str,
        *,
        created_by: Optional[str] = None,
    ) -> ResourceUriRecord:
        async with named_lock()("resource_uri_registry"):
            if await self.exists(canonical_uri):
                raise EntityAlreadyExistsError("resource_uri", canonical_uri)
            now = utcnow()
            record = ResourceUriRecord(
                canonical_uri=canonical_uri,
                state="active",
                resource_server_id=resource_server_id,
                created_at=now,
                updated_at=now,
            )
            await self._write_json(self._path_for(canonical_uri), record.model_dump(mode="json"))
            return record

    async def tombstone(
        self,
        canonical_uri: str,
        *,
        actor_id: Optional[str] = None,
        tombstoned_at: Optional[datetime] = None,
    ) -> bool:
        async with named_lock()("resource_uri_registry"):
            record = await self.get(canonical_uri)
            if record is None:
                return False
            if record.state == "tombstoned":
                return True
            now = tombstoned_at or utcnow()
            record.state = "tombstoned"
            record.tombstoned_at = now
            record.tombstoned_by = actor_id
            record.updated_at = now
            await self._write_json(
                self._path_for(canonical_uri), record.model_dump(mode="json")
            )
            return True

    async def list_all(self) -> List[ResourceUriRecord]:
        paths = await self._glob(f"{self._storage_path}/*.json")
        records: List[ResourceUriRecord] = []
        for path in paths:
            data = await self._read_json(path)
            if data is None:
                continue
            try:
                records.append(ResourceUriRecord(**data))
            except Exception:
                continue
        records.sort(key=lambda r: r.created_at)
        return records

    async def list_reserved(self) -> List[str]:
        return [record.canonical_uri for record in await self.list_all()]


class FileResourceServerRepository(BaseFileRepository, ResourceServerRepository):
    """File-backed Resource Server repository.

    Stores one JSON file per server at ``<storage_path>/resource_servers/<id>.json``
    and mirrors the permanent URI registry via :class:`FileResourceUriRepository`.
    """

    _subdir = "resource_servers"

    def __init__(self, settings: Optional[Settings] = None) -> None:
        super().__init__(settings)
        self._uris = FileResourceUriRepository(settings=self._settings)

    def _path_for(self, resource_server_id: str) -> str:
        return self._path(f"{resource_server_id}.json")

    async def create(self, server: ResourceServer, *, actor_id: Optional[str] = None) -> None:
        async with named_lock()("resource_server_catalog"):
            if await self._exists(self._path_for(server.resource_server_id)):
                raise EntityAlreadyExistsError("resource_server", server.resource_server_id)
            existing = await self._uris.get(server.resource_uri)
            if existing is not None:
                raise EntityAlreadyExistsError("resource_uri", server.resource_uri)
            await self._write_json(self._path_for(server.resource_server_id), server.model_dump(mode="json"))
            try:
                await self._uris.register_active(
                    server.resource_uri,
                    server.resource_server_id,
                    created_by=actor_id or server.created_by,
                )
            except Exception:
                await self._delete(self._path_for(server.resource_server_id))
                raise

    async def get_by_id(self, resource_server_id: str) -> Optional[ResourceServer]:
        path = self._path_for(resource_server_id)
        if not await self._exists(path):
            return None
        data = await self._read_json(path)
        if data is None:
            return None
        try:
            return ResourceServer(**data)
        except Exception:
            return None

    async def get_by_resource_uri(self, canonical_uri: str) -> Optional[ResourceServer]:
        record = await self._uris.get(canonical_uri)
        if record is None or record.state != "active" or not record.resource_server_id:
            return None
        return await self.get_by_id(record.resource_server_id)

    async def list(
        self,
        *,
        limit: int = 100,
        offset: int = 0,
        active_only: bool = False,
        kind: Optional[str] = None,
    ) -> List[ResourceServer]:
        paths = await self._glob(f"{self._storage_path}/*.json")
        servers: List[ResourceServer] = []
        for path in paths:
            data = await self._read_json(path)
            if data is None:
                continue
            try:
                server = ResourceServer(**data)
            except Exception:
                continue
            if active_only and not server.is_active:
                continue
            if kind is not None and server.kind != kind:
                continue
            servers.append(server)
        servers.sort(key=lambda s: (s.created_at, s.resource_server_id))
        return servers[offset : offset + limit]

    async def update(self, server: ResourceServer) -> None:
        async with named_lock()("resource_server_catalog"):
            existing = await self.get_by_id(server.resource_server_id)
            if existing is None:
                return
            if server.resource_uri != existing.resource_uri:
                raise ResourceUriImmutableError(server.resource_uri)
            # Never mutate immutable/creation provenance fields.
            server.resource_uri = existing.resource_uri
            server.created_at = existing.created_at
            server.created_by = existing.created_by
            await self._write_json(
                self._path_for(server.resource_server_id), server.model_dump(mode="json")
            )

    async def set_active(
        self,
        resource_server_id: str,
        is_active: bool,
        *,
        actor_id: Optional[str] = None,
    ) -> Optional[ResourceServer]:
        server = await self.get_by_id(resource_server_id)
        if server is None:
            return None
        server.is_active = is_active
        server.updated_at = utcnow()
        if actor_id is not None:
            server.updated_by = actor_id
        await self.update(server)
        return server

    async def delete(self, resource_server_id: str, *, actor_id: Optional[str] = None) -> bool:
        async with named_lock()("resource_server_catalog"):
            server = await self.get_by_id(resource_server_id)
            if server is None:
                return False
            grants = FileResourceServerClientGrantRepository(settings=self._settings)
            await grants.delete_for_resource(resource_server_id)
            await self._uris.tombstone(server.resource_uri, actor_id=actor_id)
            await self._delete(self._path_for(resource_server_id))
            return True

    async def list_resource_uris(self) -> List[ResourceUriRecord]:
        return await self._uris.list_all()


class FileResourceServerClientGrantRepository(
    BaseFileRepository, ResourceServerClientGrantRepository
):
    """File-backed Resource Server client grants (including revoked tombstones)."""

    _subdir = "resource_server_client_grants"

    def __init__(self, settings: Optional[Settings] = None) -> None:
        super().__init__(settings)

    def _path_for(self, resource_server_id: str, client_id: str) -> str:
        return self._path(f"{resource_server_id}/{_client_key(client_id)}.json")

    async def create(self, grant: ResourceServerClientGrant) -> None:
        async with named_lock()("resource_server_grants"):
            path = self._path_for(grant.resource_server_id, grant.client_id)
            if await self._exists(path):
                raise EntityAlreadyExistsError(
                    "resource_server_client_grant",
                    f"{grant.resource_server_id}:{grant.client_id}",
                )
            await self._write_json(path, grant.model_dump(mode="json"))

    async def get_by_id(self, grant_id: str) -> Optional[ResourceServerClientGrant]:
        paths = await self._glob(f"{self._storage_path}/*/*.json")
        for path in paths:
            data = await self._read_json(path)
            if data is None:
                continue
            if data.get("grant_id") == grant_id:
                try:
                    return ResourceServerClientGrant(**data)
                except Exception:
                    return None
        return None

    async def get_for_resource_client(
        self, resource_server_id: str, client_id: str
    ) -> Optional[ResourceServerClientGrant]:
        path = self._path_for(resource_server_id, client_id)
        if not await self._exists(path):
            return None
        data = await self._read_json(path)
        if data is None:
            return None
        try:
            grant = ResourceServerClientGrant(**data)
        except Exception:
            return None
        if grant.client_id != client_id:
            return None
        return grant

    async def list_for_resource(
        self,
        resource_server_id: str,
        *,
        include_revoked: bool = True,
    ) -> List[ResourceServerClientGrant]:
        paths = await self._glob(f"{self._storage_path}/{resource_server_id}/*.json")
        grants: List[ResourceServerClientGrant] = []
        for path in paths:
            data = await self._read_json(path)
            if data is None:
                continue
            try:
                grant = ResourceServerClientGrant(**data)
            except Exception:
                continue
            if not include_revoked and grant.status != "active":
                continue
            grants.append(grant)
        grants.sort(key=lambda g: g.client_id)
        return grants

    async def update(self, grant: ResourceServerClientGrant) -> None:
        async with named_lock()("resource_server_grants"):
            path = self._path_for(grant.resource_server_id, grant.client_id)
            await self._write_json(path, grant.model_dump(mode="json"))

    async def revoke(
        self,
        grant_id: str,
        *,
        revoked_by: Optional[str] = None,
        reason: Optional[str] = None,
        revoked_at: Optional[datetime] = None,
    ) -> Optional[ResourceServerClientGrant]:
        async with named_lock()("resource_server_grants"):
            grant = await self.get_by_id(grant_id)
            if grant is None:
                return None
            now = revoked_at or utcnow()
            grant.status = "revoked"
            grant.revoked_at = now
            grant.revoked_by = revoked_by
            grant.revoked_reason = reason
            grant.updated_at = now
            await self._write_json(
                self._path_for(grant.resource_server_id, grant.client_id),
                grant.model_dump(mode="json"),
            )
            return grant

    async def delete_for_resource(self, resource_server_id: str) -> int:
        async with named_lock()("resource_server_grants"):
            paths = await self._glob(f"{self._storage_path}/{resource_server_id}/*.json")
            deleted = 0
            for path in paths:
                if await self._delete(path):
                    deleted += 1
            return deleted
