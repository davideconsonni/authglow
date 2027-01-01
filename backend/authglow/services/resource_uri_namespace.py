"""Symmetric Resource URI namespace guard (spec §2.6 / §13.6)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Optional, Set

from authglow.core.config import Settings, get_settings

if TYPE_CHECKING:
    from authglow.repositories.protocols import (
        OAuth2ClientRepository,
        ResourceUriRepository,
    )


class ResourceUriReservedError(ValueError):
    """Canonical resource URI / client_id collides with the reserved namespace."""

    code = "resource_uri_reserved"


class ResourceUriImmutableError(ValueError):
    """Attempt to change ``resource_uri`` on an existing Resource Server."""

    code = "resource_uri_immutable"


class ResourceServerNotFoundError(LookupError):
    """Resource Server not found."""


class ResourceServerInUseError(ValueError):
    """Delete blocked by active consents or active grants."""

    code = "resource_server_in_use"


class ResourceServerConflictError(ValueError):
    """Generic admin lifecycle conflict (e.g. grant row already exists)."""


class ResourceUriNamespace:
    """Single guard shared by Resource Server and OAuth client paths.

    * Resource Server create/update rejects a canonical URI equal to the
      internal audience, the first-party client id, a CIMD protected
      identifier, an existing repository client id, or any active/tombstoned
      ``resource_uris`` registry row.
    * OAuth client create/update rejects a ``client_id`` exactly equal to any
      active/tombstoned registry row; the client resolver fails closed on a
      legacy row that collides with a reserved URI.
    """

    def __init__(
        self,
        settings: Optional[Settings] = None,
        *,
        resource_uri_repository: Optional["ResourceUriRepository"] = None,
        client_repository: Optional["OAuth2ClientRepository"] = None,
    ) -> None:
        self.settings = settings or get_settings()
        self._resource_uri_repository = resource_uri_repository
        self._client_repository = client_repository

    @property
    def uri_repository(self) -> "ResourceUriRepository":
        if self._resource_uri_repository is None:
            from authglow.repositories.dependencies import get_resource_uri_repository

            self._resource_uri_repository = get_resource_uri_repository(settings=self.settings)
        return self._resource_uri_repository

    @property
    def client_repository(self) -> "OAuth2ClientRepository":
        if self._client_repository is None:
            from authglow.repositories.dependencies import get_oauth2_client_repository

            self._client_repository = get_oauth2_client_repository(settings=self.settings)
        return self._client_repository

    def protected_identifiers(self) -> Set[str]:
        identifiers = {"authglow-internal"}
        first_party = getattr(self.settings, "oauth2_client_id", None)
        if isinstance(first_party, str) and first_party:
            identifiers.add(first_party)
        protected = getattr(self.settings, "cimd_protected_identifiers", None) or []
        if isinstance(protected, str):
            protected = [part.strip() for part in protected.split(",") if part.strip()]
        if isinstance(protected, (list, tuple, set, frozenset)):
            identifiers.update(str(item) for item in protected if item)
        return identifiers

    async def is_reserved_resource_uri(self, canonical_uri: str) -> bool:
        if canonical_uri in self.protected_identifiers():
            return True
        if await self.uri_repository.exists(canonical_uri):
            return True
        existing_client = await self.client_repository.get_by_id(canonical_uri)
        return existing_client is not None

    async def assert_resource_uri_available(self, canonical_uri: str) -> None:
        if await self.is_reserved_resource_uri(canonical_uri):
            raise ResourceUriReservedError(
                f"resource_uri_reserved: {canonical_uri!r} is reserved "
                "(existing Resource Server, tombstone, client id or protected identifier)"
            )

    async def is_reserved_client_id(self, client_id: str) -> bool:
        return await self.uri_repository.exists(client_id)

    async def assert_client_id_not_reserved(self, client_id: str) -> None:
        if await self.is_reserved_client_id(client_id):
            raise ResourceUriReservedError(
                f"resource_uri_reserved: client_id {client_id!r} equals an active "
                "or tombstoned resource URI"
            )
