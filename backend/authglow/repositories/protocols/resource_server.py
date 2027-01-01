"""Resource Server, URI registry and client grant repository contracts."""

from __future__ import annotations

from typing import List, Optional, Protocol, runtime_checkable

from authglow.models.resource_server import (
    ResourceServer,
    ResourceServerClientGrant,
    ResourceUriRecord,
)


@runtime_checkable
class ResourceServerRepository(Protocol):
    """Persistence for Resource Servers and their ordered scope definitions."""

    async def create(self, resource_server: ResourceServer) -> None:
        """Persist a new Resource Server and its scopes."""

    async def get_by_id(self, resource_server_id: str) -> Optional[ResourceServer]:
        """Return a Resource Server by internal id, or ``None``."""

    async def get_by_uri(self, canonical_uri: str) -> Optional[ResourceServer]:
        """Return a Resource Server by canonical resource URI, or ``None``."""

    async def update(self, resource_server: ResourceServer) -> None:
        """Persist mutable fields and the current scope list."""

    async def delete(self, resource_server_id: str) -> bool:
        """Delete the Resource Server and its scopes. Returns whether it existed."""

    async def list(
        self,
        *,
        limit: int = 100,
        offset: int = 0,
        active_only: bool = False,
        kind: Optional[str] = None,
    ) -> List[ResourceServer]:
        """Return a paginated slice of Resource Servers."""


@runtime_checkable
class ResourceUriRepository(Protocol):
    """Permanent canonical resource URI registry / tombstones.

    Registry rows are never deleted. There is intentionally no ``delete``
    method on this protocol.
    """

    async def create(self, record: ResourceUriRecord) -> None:
        """Insert a new registry row. Raises ``EntityAlreadyExistsError`` on reuse."""

    async def get(self, canonical_uri: str) -> Optional[ResourceUriRecord]:
        """Return the active or tombstoned registry row, or ``None``."""

    async def exists(self, canonical_uri: str) -> bool:
        """Return ``True`` when the canonical URI is reserved (active/tombstoned)."""

    async def tombstone(
        self,
        canonical_uri: str,
        *,
        tombstoned_by: Optional[str] = None,
    ) -> Optional[ResourceUriRecord]:
        """Transition an active row to tombstoned; never physically deletes it."""

    async def list_all(self) -> List[ResourceUriRecord]:
        """Return every registry row (active and tombstoned)."""


@runtime_checkable
class ResourceServerClientGrantRepository(Protocol):
    """Persistence for explicit Resource Server client grants.

    Revoked rows are tombstones preserved until explicit re-grant or
    Resource Server deletion.
    """

    async def create(self, grant: ResourceServerClientGrant) -> None:
        """Persist a new grant; unique ``(resource_server_id, client_id)``."""

    async def get_by_id(self, grant_id: str) -> Optional[ResourceServerClientGrant]:
        """Return a grant/tombstone by id."""

    async def get_for_resource_client(
        self, resource_server_id: str, client_id: str
    ) -> Optional[ResourceServerClientGrant]:
        """Return the row for ``(resource, client)``, including revoked tombstones."""

    async def update(self, grant: ResourceServerClientGrant) -> None:
        """Persist grant changes (scope/flag update or revoke tombstone)."""

    async def list_for_resource(
        self,
        resource_server_id: str,
        *,
        status: Optional[str] = None,
    ) -> List[ResourceServerClientGrant]:
        """Return grants for a Resource Server, optionally filtered by status."""

    async def delete(self, grant_id: str) -> bool:
        """Physically delete a single row (used only by Resource Server deletion)."""

    async def delete_for_resource(self, resource_server_id: str) -> int:
        """Physically delete every grant/tombstone belonging to a Resource Server."""
