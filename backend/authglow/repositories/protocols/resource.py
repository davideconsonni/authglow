"""Repository protocols for Resource Servers, scopes, grants and URI registry."""

from __future__ import annotations

from datetime import datetime
from typing import List, Optional, Protocol, runtime_checkable

from authglow.models.resource_server import (
    ResourceServer,
    ResourceServerClientGrant,
)
from authglow.models.resource_uri import ResourceUriRecord


@runtime_checkable
class ResourceUriRepository(Protocol):
    """Permanent ``resource_uris`` registry (active and tombstoned rows).

    Rows are created on Resource Server creation and are never deleted;
    deletion only transitions ``state`` to ``tombstoned``.
    """

    async def get(self, canonical_uri: str) -> Optional[ResourceUriRecord]:
        """Return the registry row for *canonical_uri*, or ``None``."""

    async def exists(self, canonical_uri: str) -> bool:
        """Whether a row exists (active or tombstoned)."""

    async def register_active(
        self,
        canonical_uri: str,
        resource_server_id: str,
        *,
        created_by: Optional[str] = None,
    ) -> ResourceUriRecord:
        """Insert an active registry row. Raises ``EntityAlreadyExistsError`` on conflict."""

    async def tombstone(
        self,
        canonical_uri: str,
        *,
        actor_id: Optional[str] = None,
        tombstoned_at: Optional[datetime] = None,
    ) -> bool:
        """Transition the row to ``tombstoned``; never deletes it."""

    async def list_all(self) -> List[ResourceUriRecord]:
        """Return every registry row (active and tombstoned)."""

    async def list_reserved(self) -> List[str]:
        """Return canonical URIs reserved by the registry (active + tombstoned)."""


@runtime_checkable
class ResourceServerRepository(Protocol):
    """Persistence for Resource Server entities (including scopes and URI registry)."""

    async def create(self, server: ResourceServer, *, actor_id: Optional[str] = None) -> None:
        """Create the Resource Server, its scopes and the active ``resource_uris`` row.

        Raises ``EntityAlreadyExistsError`` when the canonical URI is already
        in the registry (including tombstoned rows) or the id already exists.
        """

    async def get_by_id(self, resource_server_id: str) -> Optional[ResourceServer]:
        """Return the Resource Server by id, or ``None``."""

    async def get_by_resource_uri(self, canonical_uri: str) -> Optional[ResourceServer]:
        """Return the active Resource Server matching the canonical URI, or ``None``."""

    async def list(
        self,
        *,
        limit: int = 100,
        offset: int = 0,
        active_only: bool = False,
        kind: Optional[str] = None,
    ) -> List[ResourceServer]:
        """Return Resource Servers with optional active/kind filters."""

    async def update(self, server: ResourceServer) -> None:
        """Persist mutable fields. Never changes ``resource_uri`` or the registry."""

    async def set_active(
        self,
        resource_server_id: str,
        is_active: bool,
        *,
        actor_id: Optional[str] = None,
    ) -> Optional[ResourceServer]:
        """Enable/disable a Resource Server, returning the updated entity or ``None``."""

    async def delete(self, resource_server_id: str, *, actor_id: Optional[str] = None) -> bool:
        """Delete the server + scopes + grants and tombstone its registry row.

        The registry row is preserved as ``tombstoned`` and never deleted.
        """

    async def list_resource_uris(self) -> List[ResourceUriRecord]:
        """Convenience access to the permanent registry rows."""


@runtime_checkable
class ResourceServerClientGrantRepository(Protocol):
    """Persistence for explicit Resource Server client grants (with tombstones)."""

    async def create(self, grant: ResourceServerClientGrant) -> None:
        """Insert a grant row; rejects a duplicate ``(resource_server_id, client_id)`` pair."""

    async def get_by_id(self, grant_id: str) -> Optional[ResourceServerClientGrant]:
        """Return a grant by id."""

    async def get_for_resource_client(
        self, resource_server_id: str, client_id: str
    ) -> Optional[ResourceServerClientGrant]:
        """Return the row for ``(resource_server_id, client_id)`` including revoked tombstones."""

    async def list_for_resource(
        self,
        resource_server_id: str,
        *,
        include_revoked: bool = True,
    ) -> List[ResourceServerClientGrant]:
        """Return grants for a Resource Server (active and, by default, revoked tombstones)."""

    async def update(self, grant: ResourceServerClientGrant) -> None:
        """Persist changes (scopes/flags/revocation/regrant)."""

    async def revoke(
        self,
        grant_id: str,
        *,
        revoked_by: Optional[str] = None,
        reason: Optional[str] = None,
        revoked_at: Optional[datetime] = None,
    ) -> Optional[ResourceServerClientGrant]:
        """Soft-revoke a grant (status=revoked tombstone), preserving the row."""

    async def delete_for_resource(self, resource_server_id: str) -> int:
        """Remove every grant row (including tombstones) for a deleted Resource Server."""
