"""Symmetric Resource URI / client-ID namespace guard (spec §2.6/§13.6).

One guard shared by Resource Server create/update, OAuth client
create/update (admin/DCR/RFC 7592/repository), and the client resolver.
The comparison is exact raw-string against the canonical resource URI —
client IDs are never normalised or canonicalized.
"""

from __future__ import annotations

from typing import Any, Iterable, List, Optional, Set

from authglow.core.resource_uri import (
    ResourceUriImmutableError,
    ResourceUriReservedError,
    ResourceUriValidationError,
)
from authglow.models.resource_uri import ResourceUriRecord

INTERNAL_AUDIENCE_URI = "authglow-internal"


class ResourceUriNamespace:
    """Checks the reserved Resource URI / OAuth client ID namespace."""

    def __init__(
        self,
        *,
        settings: Any = None,
        resource_server_repository: Any = None,
        resource_uri_repository: Any = None,
        oauth_client_repository: Any = None,
    ) -> None:
        from authglow.core.config import get_settings

        self.settings = settings or get_settings()
        self._resource_server_repository = resource_server_repository
        self._resource_uri_repository = resource_uri_repository
        self._oauth_client_repository = oauth_client_repository

    @property
    def resource_uri_repository(self) -> Any:
        if self._resource_uri_repository is None:
            from authglow.repositories.dependencies import get_resource_uri_repository

            self._resource_uri_repository = get_resource_uri_repository(settings=self.settings)
        return self._resource_uri_repository

    @property
    def resource_server_repository(self) -> Any:
        if self._resource_server_repository is None:
            from authglow.repositories.dependencies import get_resource_server_repository

            self._resource_server_repository = get_resource_server_repository(settings=self.settings)
        return self._resource_server_repository

    @property
    def oauth_client_repository(self) -> Any:
        if self._oauth_client_repository is None:
            from authglow.repositories.dependencies import get_oauth2_client_repository

            self._oauth_client_repository = get_oauth2_client_repository(settings=self.settings)
        return self._oauth_client_repository

    def protected_identifiers(self) -> Set[str]:
        """Return the protected identifiers reserved against Resource URIs."""
        return set(self._protected_identifiers())

    def is_protected_identifier(self, value: str) -> bool:
        return isinstance(value, str) and value in self._protected_identifiers()

    def _protected_identifiers(self) -> Set[str]:
        protected: Set[str] = {INTERNAL_AUDIENCE_URI}
        first_party = getattr(self.settings, "oauth2_client_id", None)
        if isinstance(first_party, str) and first_party:
            protected.add(first_party)
        raw = getattr(self.settings, "cimd_protected_identifiers", []) or []
        if isinstance(raw, str):
            items: Iterable[str] = [part.strip() for part in raw.split(",") if part.strip()]
        else:
            items = [str(item) for item in raw if str(item)]
        protected.update(items)
        return protected

    def _cimd_protected_identifiers(self) -> Set[str]:
        raw = getattr(self.settings, "cimd_protected_identifiers", []) or []
        if isinstance(raw, str):
            return {part.strip() for part in raw.split(",") if part.strip()}
        return {str(item) for item in raw if str(item)}

    async def list_registry_rows(self) -> List[ResourceUriRecord]:
        repo = self.resource_uri_repository
        lister = getattr(repo, "list_all", None)
        if lister is not None:
            return list(await lister())
        server_repo = self.resource_server_repository
        return list(await server_repo.list_resource_uris())

    async def reserved_resource_uris(self) -> Set[str]:
        return {record.canonical_uri for record in await self.list_registry_rows()}

    async def is_reserved_resource_uri(self, canonical_uri: str) -> bool:
        return canonical_uri in await self.reserved_resource_uris()

    async def existing_client_ids(self) -> Set[str]:
        repo = self.oauth_client_repository
        ids: Set[str] = set()
        offset = 0
        page_size = 500
        while True:
            try:
                page = await repo.list(limit=page_size, offset=offset)
            except TypeError:
                page = await repo.list()
            for client in page:
                client_id = getattr(client, "client_id", None)
                if client_id:
                    ids.add(client_id)
            if len(page) < page_size:
                break
            offset += page_size
            if offset > 1_000_000:
                break
        return ids

    async def validate_resource_server_uri(
        self,
        canonical_uri: str,
        *,
        exclude_resource_server_id: Optional[str] = None,
    ) -> None:
        """Reject a canonical resource URI colliding with reserved names/IDs/registry."""
        if canonical_uri in self._protected_identifiers():
            raise ResourceUriReservedError(
                canonical_uri, "canonical resource URI collides with a protected identifier"
            )
        rows = await self.list_registry_rows()
        for record in rows:
            if record.canonical_uri != canonical_uri:
                continue
            if (
                exclude_resource_server_id is not None
                and record.resource_server_id == exclude_resource_server_id
                and record.state == "active"
            ):
                continue
            raise ResourceUriReservedError(
                canonical_uri,
                f"canonical resource URI is already reserved ({record.state}) in resource_uris",
            )
        existing_clients = await self.existing_client_ids()
        if canonical_uri in existing_clients:
            raise ResourceUriReservedError(
                canonical_uri, "canonical resource URI collides with an existing OAuth client_id"
            )

    # Intuitive alias used by callers/tests.
    async def ensure_resource_uri_available(
        self, canonical_uri: str, *, exclude_resource_server_id: Optional[str] = None
    ) -> None:
        await self.validate_resource_server_uri(
            canonical_uri, exclude_resource_server_id=exclude_resource_server_id
        )

    async def validate_client_id(self, client_id: str) -> None:
        """Reject an OAuth client_id equal to any active or tombstoned resource URI."""
        if not isinstance(client_id, str):
            return
        if client_id in self._cimd_protected_identifiers() or client_id == INTERNAL_AUDIENCE_URI:
            raise ResourceUriReservedError(
                client_id, "client_id collides with a protected/reserved identifier"
            )
        reserved = await self.reserved_resource_uris()
        if client_id in reserved:
            raise ResourceUriReservedError(
                client_id, "client_id equals a reserved active/tombstoned resource URI"
            )

    async def validate_cimd_client_id(self, client_id: str) -> None:
        """CIMD resolver guard: reject before allowlist evaluation or outbound fetch."""
        await self.validate_client_id(client_id)

    async def ensure_client_id_available(self, client_id: str) -> None:
        await self.validate_client_id(client_id)

    async def ensure_client_id_allowed(self, client_id: str) -> None:
        await self.validate_client_id(client_id)

    async def is_reserved_client_id(self, client_id: str) -> bool:
        try:
            await self.validate_client_id(client_id)
            return False
        except ResourceUriReservedError:
            return True

    async def is_reserved_uri(self, value: str) -> bool:
        """Return whether *value* is reserved as a resource URI or client ID."""
        return await self.is_reserved_resource_uri(value)


def get_resource_uri_namespace(settings: Any = None) -> ResourceUriNamespace:
    """Factory for :class:`ResourceUriNamespace`."""
    return ResourceUriNamespace(settings=settings)


__all__ = [
    "INTERNAL_AUDIENCE_URI",
    "ResourceUriImmutableError",
    "ResourceUriNamespace",
    "ResourceUriReservedError",
    "ResourceUriValidationError",
    "get_resource_uri_namespace",
]
