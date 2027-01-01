"""File-backed persistence for Resource Servers, URI registry and grants."""

from __future__ import annotations

import hashlib
from typing import List, Optional

from authglow.core.config import Settings
from authglow.core.datetime import utcnow
from authglow.models.resource_server import (
    ResourceServer,
    ResourceServerClientGrant,
    ResourceUriRecord,
)
from authglow.repositories.exceptions import EntityAlreadyExistsError
from authglow.repositories.file.base import BaseFileRepository
from authglow.repositories.protocols import (
    ResourceServerClientGrantRepository,
    ResourceServerRepository,
    ResourceUriRepository,
)


class FileResourceServerRepository(BaseFileRepository, ResourceServerRepository):
    """Persists each Resource Server (with its ordered scopes) as JSON."""

    _subdir = "resource_servers"

    def __init__(self, settings: Optional[Settings] = None) -> None:
        super().__init__(settings)

    def _path_for(self, resource_server_id: str) -> str:
        return self._path(f"{resource_server_id}.json")

    async def create(self, resource_server: ResourceServer) -> None:
        async with self._lock(f"resource_server:{resource_server.resource_server_id}"):
            if await self._exists(self._path_for(resource_server.resource_server_id)):
                raise EntityAlreadyExistsError(
                    "resource_server", resource_server.resource_server_id
                )
            existing_by_uri = await self.get_by_uri(resource_server.resource_uri)
            if existing_by_uri is not None:
                raise EntityAlreadyExistsError("resource_server", resource_server.resource_uri)
            await self._write_json(
                self._path_for(resource_server.resource_server_id),
                resource_server.model_dump(mode="json"),
            )

    async def get_by_id(self, resource_server_id: str) -> Optional[ResourceServer]:
        data = await self._read_json(self._path_for(resource_server_id))
        if not isinstance(data, dict):
            return None
        try:
            return ResourceServer(**data)
        except Exception:
            return None

    async def get_by_uri(self, canonical_uri: str) -> Optional[ResourceServer]:
        for resource_server in await self._list_all():
            if resource_server.resource_uri == canonical_uri:
                return resource_server
        return None

    async def update(self, resource_server: ResourceServer) -> None:
        path = self._path_for(resource_server.resource_server_id)
        if not await self._exists(path):
            raise FileNotFoundError(resource_server.resource_server_id)
        async with self._lock(f"resource_server:{resource_server.resource_server_id}"):
            await self._write_json(path, resource_server.model_dump(mode="json"))

    async def delete(self, resource_server_id: str) -> bool:
        return await self._delete(self._path_for(resource_server_id))

    async def _list_all(self) -> List[ResourceServer]:
        paths = await self._glob(f"{self._storage_path}/*.json")
        items: List[ResourceServer] = []
        for path in paths:
            data = await self._read_json(path)
            if not isinstance(data, dict):
                continue
            try:
                items.append(ResourceServer(**data))
            except Exception:
                continue
        return items

    async def list(
        self,
        *,
        limit: int = 100,
        offset: int = 0,
        active_only: bool = False,
        kind: Optional[str] = None,
    ) -> List[ResourceServer]:
        items = await self._list_all()
        if active_only:
            items = [item for item in items if item.is_active]
        if kind is not None:
            items = [item for item in items if item.kind == kind]
        items.sort(key=lambda item: (item.created_at, item.resource_server_id))
        return items[offset : offset + limit]


class FileResourceUriRepository(BaseFileRepository, ResourceUriRepository):
    """Permanent canonical URI registry mirrored as permanent JSON files."""

    _subdir = "resource_uris"

    def __init__(self, settings: Optional[Settings] = None) -> None:
        super().__init__(settings)

    @staticmethod
    def _filename(canonical_uri: str) -> str:
        digest = hashlib.sha256(canonical_uri.encode("utf-8")).hexdigest()
        return f"{digest}.json"

    def _path_for(self, canonical_uri: str) -> str:
        return self._path(self._filename(canonical_uri))

    async def create(self, record: ResourceUriRecord) -> None:
        path = self._path_for(record.canonical_uri)
        async with self._lock(f"resource_uri:{record.canonical_uri}"):
            if await self._exists(path):
                raise EntityAlreadyExistsError("resource_uri", record.canonical_uri)
            await self._ensure_parent(path)
            await self._write_json_atomic(path, record.model_dump(mode="json"))

    async def get(self, canonical_uri: str) -> Optional[ResourceUriRecord]:
        data = await self._read_json(self._path_for(canonical_uri))
        if not isinstance(data, dict):
            return None
        try:
            return ResourceUriRecord(**data)
        except Exception:
            return None

    async def exists(self, canonical_uri: str) -> bool:
        return await self._exists(self._path_for(canonical_uri))

    async def tombstone(
        self,
        canonical_uri: str,
        *,
        tombstoned_by: Optional[str] = None,
    ) -> Optional[ResourceUriRecord]:
        async with self._lock(f"resource_uri:{canonical_uri}"):
            record = await self.get(canonical_uri)
            if record is None:
                return None
            if record.state != "tombstoned":
                now = utcnow()
                record.state = "tombstoned"
                record.tombstoned_at = now
                record.tombstoned_by = tombstoned_by
                record.updated_at = now
                await self._write_json_atomic(
                    self._path_for(canonical_uri), record.model_dump(mode="json")
                )
            return record

    async def list_all(self) -> List[ResourceUriRecord]:
        paths = await self._glob(f"{self._storage_path}/*.json")
        items: List[ResourceUriRecord] = []
        for path in paths:
            data = await self._read_json(path)
            if not isinstance(data, dict):
                continue
            try:
                items.append(ResourceUriRecord(**data))
            except Exception:
                continue
        items.sort(key=lambda item: item.canonical_uri)
        return items


class FileResourceServerClientGrantRepository(
    BaseFileRepository, ResourceServerClientGrantRepository
):
    """Persists client grants under their Resource Server directory."""

    _subdir = "resource_server_client_grants"

    def __init__(self, settings: Optional[Settings] = None) -> None:
        super().__init__(settings)

    def _resource_dir(self, resource_server_id: str) -> str:
        return self._path(resource_server_id)

    def _path_for(self, resource_server_id: str, grant_id: str) -> str:
        return self._path(f"{resource_server_id}/{grant_id}.json")

    async def create(self, grant: ResourceServerClientGrant) -> None:
        async with self._lock(f"resource_grant:{grant.resource_server_id}"):
            existing = await self.get_for_resource_client(
                grant.resource_server_id, grant.client_id
            )
            if existing is not None:
                raise EntityAlreadyExistsError(
                    "resource_server_client_grant",
                    f"{grant.resource_server_id}:{grant.client_id}",
                )
            path = self._path_for(grant.resource_server_id, grant.grant_id)
            await self._ensure_parent(path)
            await self._write_json(path, grant.model_dump(mode="json"))

    async def get_by_id(self, grant_id: str) -> Optional[ResourceServerClientGrant]:
        paths = await self._glob(f"{self._storage_path}/*/{grant_id}.json")
        if not paths:
            paths = await self._glob(f"{self._storage_path}/**/{grant_id}.json")
        for path in paths:
            data = await self._read_json(path)
            if not isinstance(data, dict):
                continue
            try:
                return ResourceServerClientGrant(**data)
            except Exception:
                continue
        return None

    async def get_for_resource_client(
        self, resource_server_id: str, client_id: str
    ) -> Optional[ResourceServerClientGrant]:
        for grant in await self._list_for(resource_server_id):
            if grant.client_id == client_id:
                return grant
        return None

    async def update(self, grant: ResourceServerClientGrant) -> None:
        path = self._path_for(grant.resource_server_id, grant.grant_id)
        if not await self._exists(path):
            raise FileNotFoundError(grant.grant_id)
        async with self._lock(f"resource_grant:{grant.resource_server_id}"):
            await self._write_json(path, grant.model_dump(mode="json"))

    async def _list_for(self, resource_server_id: str) -> List[ResourceServerClientGrant]:
        paths = await self._glob(f"{self._resource_dir(resource_server_id)}/*.json")
        grants: List[ResourceServerClientGrant] = []
        for path in paths:
            data = await self._read_json(path)
            if not isinstance(data, dict):
                continue
            try:
                grants.append(ResourceServerClientGrant(**data))
            except Exception:
                continue
        grants.sort(key=lambda grant: (grant.created_at, grant.grant_id))
        return grants

    async def list_for_resource(
        self,
        resource_server_id: str,
        *,
        status: Optional[str] = None,
    ) -> List[ResourceServerClientGrant]:
        grants = await self._list_for(resource_server_id)
        if status is not None:
            grants = [grant for grant in grants if grant.status == status]
        return grants

    async def delete(self, grant_id: str) -> bool:
        grant = await self.get_by_id(grant_id)
        if grant is None:
            return False
        return await self._delete(self._path_for(grant.resource_server_id, grant_id))

    async def delete_for_resource(self, resource_server_id: str) -> int:
        paths = await self._glob(f"{self._resource_dir(resource_server_id)}/*.json")
        deleted = 0
        for path in paths:
            if await self._delete(path):
                deleted += 1
        return deleted
