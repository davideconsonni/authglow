"""Resource Server catalog lifecycle service (spec §2, §4)."""

from __future__ import annotations

from typing import Any, List, Optional, Set, Tuple

from authglow.core.config import Settings, get_settings
from authglow.core.datetime import utcnow
from authglow.core.resource_uri import (
    ResourceUriImmutableError,
    ResourceUriReservedError,
    ResourceUriValidationError,
    canonicalize_resource_uri,
)
from authglow.core.scopes import validate_resource_scope_name
from authglow.models.oauth_client import OAuth2Client
from authglow.models.resource_server import (
    ResourceServer,
    ResourceServerClientGrant,
    ResourceServerClientGrantCreate,
    ResourceServerCreate,
    ResourceServerScope,
    ResourceServerUpdate,
    default_client_access_policy,
    validate_scope_definitions,
)
from authglow.repositories.exceptions import EntityAlreadyExistsError
from authglow.repositories.uow import transactional
from authglow.services.resource_uri_namespace import ResourceUriNamespace


class ResourceServerNotFoundError(LookupError):
    """Raised when a Resource Server id is unknown."""


class ResourceServerDeleteConflictError(Exception):
    """Raised when delete is blocked by active consents/grants."""

    code = "resource_server_in_use"


class ResourceServerValidationError(ResourceUriValidationError):
    """Validation error for Resource Server payloads."""


class ResourceServerService:
    """CRUD, lifecycle and client grants for Resource Servers."""

    def __init__(
        self,
        *,
        settings: Optional[Settings] = None,
        resource_server_repository: Any = None,
        resource_uri_repository: Any = None,
        grant_repository: Any = None,
        consent_repository: Any = None,
        oauth_client_repository: Any = None,
        namespace: Optional[ResourceUriNamespace] = None,
    ) -> None:
        from authglow.repositories.dependencies import (
            get_oauth2_client_repository,
            get_oauth2_consent_repository,
            get_resource_server_client_grant_repository,
            get_resource_server_repository,
            get_resource_uri_repository,
        )

        self.settings = settings or get_settings()
        self._servers = (
            resource_server_repository
            if resource_server_repository is not None
            else get_resource_server_repository(settings=self.settings)
        )
        self._uris = (
            resource_uri_repository
            if resource_uri_repository is not None
            else get_resource_uri_repository(settings=self.settings)
        )
        self._grants = (
            grant_repository
            if grant_repository is not None
            else get_resource_server_client_grant_repository(settings=self.settings)
        )
        self._consents = (
            consent_repository
            if consent_repository is not None
            else get_oauth2_consent_repository(settings=self.settings)
        )
        self._clients = (
            oauth_client_repository
            if oauth_client_repository is not None
            else get_oauth2_client_repository(settings=self.settings)
        )
        self.namespace = namespace or ResourceUriNamespace(
            settings=self.settings,
            resource_server_repository=self._servers,
            resource_uri_repository=self._uris,
            oauth_client_repository=self._clients,
        )

    # ------------------------------------------------------------------
    # Canonicalization / validation helpers
    # ------------------------------------------------------------------

    def allow_loopback_http(self) -> bool:
        return bool(
            getattr(self.settings, "resource_server_allow_loopback_http", False)
            and not getattr(self.settings, "is_production", False)
        )

    def canonicalize_resource_uri(self, raw: str) -> str:
        try:
            return canonicalize_resource_uri(
                raw, allow_loopback_http=self.allow_loopback_http()
            )
        except ResourceUriValidationError as exc:
            raise ResourceServerValidationError(str(exc)) from exc

    async def preview_resource_uri(self, raw: str) -> str:
        return self.canonicalize_resource_uri(raw)

    async def _validate_introspection_client(
        self,
        client_id: Optional[str],
        *,
        exclude_resource_server_id: Optional[str] = None,
    ) -> OAuth2Client:
        if client_id is None:
            raise ResourceServerValidationError("introspection_client_id is required")
        client = await self._clients.get_by_id(client_id)
        if client is None:
            raise ResourceServerValidationError(
                f"introspection_client_id {client_id!r} does not reference an existing OAuth client"
            )
        if not getattr(client, "is_active", False):
            raise ResourceServerValidationError("introspection client must be active")
        if not getattr(client, "is_confidential", False):
            raise ResourceServerValidationError("introspection client must be confidential")
        # One-to-one link: the same OAuth client cannot be the introspection
        # client of two Resource Servers (spec §2.1).
        servers = await self._servers.list(limit=10_000, offset=0)
        for server in servers:
            if (
                getattr(server, "introspection_client_id", None) == client_id
                and server.resource_server_id != exclude_resource_server_id
            ):
                raise ResourceServerValidationError(
                    "introspection client is already linked to another Resource Server"
                )
        return client

    async def _validate_optional_introspection_client(
        self,
        client_id: Optional[str],
        *,
        exclude_resource_server_id: Optional[str] = None,
    ) -> None:
        if client_id is None:
            return
        await self._validate_introspection_client(
            client_id, exclude_resource_server_id=exclude_resource_server_id
        )

    @staticmethod
    def _validate_scopes_list(scopes: List[ResourceServerScope]) -> List[ResourceServerScope]:
        try:
            return validate_scope_definitions(scopes)
        except ValueError as exc:
            raise ResourceServerValidationError(str(exc)) from exc

    # ------------------------------------------------------------------
    # Resource Server CRUD / lifecycle
    # ------------------------------------------------------------------

    @transactional
    async def create_server(
        self, data: ResourceServerCreate | dict, *, actor_id: Optional[str] = None
    ) -> ResourceServer:
        if isinstance(data, dict):
            data = ResourceServerCreate(**data)
        if self.namespace.is_protected_identifier(data.resource_uri):
            raise ResourceUriReservedError(
                data.resource_uri,
                "canonical resource URI collides with a protected identifier",
            )
        if data.resource_uri in await self.namespace.existing_client_ids():
            raise ResourceUriReservedError(
                data.resource_uri,
                "canonical resource URI collides with an existing OAuth client_id",
            )
        canonical_uri = self.canonicalize_resource_uri(data.resource_uri)
        scopes = self._validate_scopes_list(list(data.allowed_scopes or []))
        await self._validate_optional_introspection_client(data.introspection_client_id)
        await self.namespace.validate_resource_server_uri(canonical_uri)

        now = utcnow()
        server = ResourceServer(
            name=data.name,
            description=data.description,
            resource_uri=canonical_uri,
            kind=data.kind,
            client_access_policy=data.client_access_policy
            or default_client_access_policy(data.kind),
            allowed_scopes=scopes,
            introspection_client_id=data.introspection_client_id,
            logo_uri=data.logo_uri,
            documentation_uri=data.documentation_uri,
            policy_uri=data.policy_uri,
            tos_uri=data.tos_uri,
            access_token_lifetime=data.access_token_lifetime,
            is_active=True,
            created_at=now,
            updated_at=now,
            created_by=actor_id,
            updated_by=actor_id,
        )
        try:
            await self._servers.create(server, actor_id=actor_id)
        except EntityAlreadyExistsError as exc:
            raise ResourceUriReservedError(
                canonical_uri, "canonical resource URI is already reserved in resource_uris"
            ) from exc
        return server

    # Common alias.
    async def create_resource_server(
        self, data: ResourceServerCreate, *, actor_id: Optional[str] = None
    ) -> ResourceServer:
        return await self.create_server(data, actor_id=actor_id)

    async def get_server(self, resource_server_id: str) -> Optional[ResourceServer]:
        return await self._servers.get_by_id(resource_server_id)

    async def get_resource_server(self, resource_server_id: str) -> Optional[ResourceServer]:
        return await self.get_server(resource_server_id)

    async def get_by_resource_uri(self, canonical_uri: str) -> Optional[ResourceServer]:
        try:
            canonical = self.canonicalize_resource_uri(canonical_uri)
        except ResourceUriValidationError:
            return None
        return await self._servers.get_by_resource_uri(canonical)

    async def get_by_uri(self, canonical_uri: str) -> Optional[ResourceServer]:
        return await self.get_by_resource_uri(canonical_uri)

    async def list_servers(
        self,
        *,
        limit: int = 100,
        offset: int = 0,
        active_only: bool = False,
        kind: Optional[str] = None,
    ) -> List[ResourceServer]:
        return await self._servers.list(
            limit=limit, offset=offset, active_only=active_only, kind=kind
        )

    @transactional
    async def update_server(
        self,
        resource_server_id: str,
        data: ResourceServerUpdate | dict,
        *,
        actor_id: Optional[str] = None,
    ) -> ResourceServer:
        if isinstance(data, dict):
            data = ResourceServerUpdate(**data)
        server = await self._servers.get_by_id(resource_server_id)
        if server is None:
            raise ResourceServerNotFoundError(resource_server_id)

        updates = data.model_dump(exclude_unset=True)
        incoming_uri = updates.pop("resource_uri", None)
        if incoming_uri is not None:
            if self.namespace.is_protected_identifier(incoming_uri):
                raise ResourceUriReservedError(
                    incoming_uri,
                    "canonical resource URI collides with a protected identifier",
                )
            if incoming_uri in await self.namespace.existing_client_ids():
                raise ResourceUriReservedError(
                    incoming_uri,
                    "canonical resource URI collides with an existing OAuth client_id",
                )
            canonical = self.canonicalize_resource_uri(incoming_uri)
            # A colliding URI is reported as reserved even on update; a
            # non-colliding change is reported as immutable (spec §2.6).
            await self.namespace.validate_resource_server_uri(
                canonical, exclude_resource_server_id=server.resource_server_id
            )
            if canonical != server.resource_uri:
                raise ResourceUriImmutableError(canonical)

        if "allowed_scopes" in updates:
            raw_scopes = data.allowed_scopes
            scopes = list(raw_scopes) if raw_scopes is not None else []
            updates["allowed_scopes"] = self._validate_scopes_list(scopes)

        if "introspection_client_id" in updates:
            await self._validate_optional_introspection_client(
                updates["introspection_client_id"],
                exclude_resource_server_id=server.resource_server_id,
            )

        for field, value in updates.items():
            if value is None and field in (
                "name",
                "kind",
                "client_access_policy",
                "is_active",
            ):
                continue
            setattr(server, field, value)
        server.updated_at = utcnow()
        server.updated_by = actor_id
        try:
            await self._servers.update(server)
        except ResourceUriImmutableError:
            raise
        return server

    async def update_resource_server(
        self,
        resource_server_id: str,
        data: ResourceServerUpdate,
        *,
        actor_id: Optional[str] = None,
    ) -> ResourceServer:
        return await self.update_server(resource_server_id, data, actor_id=actor_id)

    @transactional
    async def set_active(
        self,
        resource_server_id: str,
        is_active: bool,
        *,
        actor_id: Optional[str] = None,
    ) -> ResourceServer:
        server = await self._servers.get_by_id(resource_server_id)
        if server is None:
            raise ResourceServerNotFoundError(resource_server_id)
        server.is_active = is_active
        server.updated_at = utcnow()
        server.updated_by = actor_id
        await self._servers.update(server)
        return server

    async def enable_server(
        self, resource_server_id: str, *, actor_id: Optional[str] = None
    ) -> ResourceServer:
        return await self.set_active(resource_server_id, True, actor_id=actor_id)

    async def disable_server(
        self, resource_server_id: str, *, actor_id: Optional[str] = None
    ) -> ResourceServer:
        return await self.set_active(resource_server_id, False, actor_id=actor_id)

    @transactional
    async def delete_server(
        self, resource_server_id: str, *, actor_id: Optional[str] = None
    ) -> ResourceServer:
        server = await self._servers.get_by_id(resource_server_id)
        if server is None:
            raise ResourceServerNotFoundError(resource_server_id)

        grants = await self._grants.list_for_resource(resource_server_id, include_revoked=True)
        if any(grant.status == "active" for grant in grants):
            raise ResourceServerDeleteConflictError(
                "Resource Server cannot be deleted while active client grants reference it; "
                "disable the Resource Server instead"
            )
        lister = getattr(self._consents, "list_active_for_resource_server", None)
        if lister is not None:
            active_consents = await lister(resource_server_id)
        else:
            all_consents = await self._consents.list_all(limit=10_000, offset=0)
            active_consents = [
                consent
                for consent in all_consents
                if getattr(consent, "resource_server_id", None) == resource_server_id
                and not getattr(consent, "revoked", False)
            ]
        if active_consents:
            raise ResourceServerDeleteConflictError(
                "Resource Server cannot be deleted while active consents reference it; "
                "disable the Resource Server instead"
            )
        deleted = await self._servers.delete(resource_server_id, actor_id=actor_id)
        if not deleted:
            raise ResourceServerNotFoundError(resource_server_id)
        return server

    async def delete_resource_server(
        self, resource_server_id: str, *, actor_id: Optional[str] = None
    ) -> ResourceServer:
        return await self.delete_server(resource_server_id, actor_id=actor_id)

    async def list_resource_uris(self) -> List[Any]:
        return await self._servers.list_resource_uris()

    # ------------------------------------------------------------------
    # Introspection client (link / create dedicated / unlink)
    # ------------------------------------------------------------------

    async def list_introspection_client_candidates(self) -> List[OAuth2Client]:
        """Return active confidential clients eligible for introspection linking."""
        clients = await self._clients.list(limit=10_000, offset=0, active_only=True)
        return [client for client in clients if getattr(client, "is_confidential", False)]

    async def link_introspection_client(
        self,
        resource_server_id: str,
        client_id: str,
        *,
        actor_id: Optional[str] = None,
    ) -> Tuple[ResourceServer, OAuth2Client]:
        server = await self._servers.get_by_id(resource_server_id)
        if server is None:
            raise ResourceServerNotFoundError(resource_server_id)
        client = await self._validate_introspection_client(
            client_id, exclude_resource_server_id=server.resource_server_id
        )
        server.introspection_client_id = client_id
        server.updated_at = utcnow()
        server.updated_by = actor_id
        await self._servers.update(server)
        return server, client

    async def unlink_introspection_client(
        self,
        resource_server_id: str,
        *,
        actor_id: Optional[str] = None,
    ) -> ResourceServer:
        server = await self._servers.get_by_id(resource_server_id)
        if server is None:
            raise ResourceServerNotFoundError(resource_server_id)
        server.introspection_client_id = None
        server.updated_at = utcnow()
        server.updated_by = actor_id
        await self._servers.update(server)
        return server

    @transactional
    async def create_dedicated_introspection_client(
        self,
        resource_server_id: str,
        *,
        client_name: Optional[str] = None,
        actor_id: Optional[str] = None,
    ) -> Tuple[ResourceServer, OAuth2Client, str]:
        """Create a 1:1 confidential client and link it as introspection client.

        Returns ``(server, client, plaintext_secret)``; the plaintext secret is
        only ever returned once and the stored copy is bcrypt-hashed.
        """
        from authglow.services.oauth_client import OAuth2ClientStorage

        server = await self._servers.get_by_id(resource_server_id)
        if server is None:
            raise ResourceServerNotFoundError(resource_server_id)
        storage = OAuth2ClientStorage(repository=self._clients, settings=self.settings)
        plaintext_secret = storage.generate_client_secret()
        resolved_name = (client_name or f"{server.name} Introspection").strip()
        if not resolved_name:
            resolved_name = f"{server.name} Introspection"
        client = OAuth2Client(
            client_name=resolved_name[:100],
            client_secret=plaintext_secret,
            redirect_uris=[],
            allowed_scopes=[],
            grant_types=[],
            is_confidential=True,
            require_pkce=True,
            require_consent=False,
            token_endpoint_auth_method="client_secret_basic",
            created_by=actor_id,
        )
        await storage.create_client(client, plaintext_secret)
        server.introspection_client_id = client.client_id
        server.updated_at = utcnow()
        server.updated_by = actor_id
        await self._servers.update(server)
        return server, client, plaintext_secret

    # ------------------------------------------------------------------
    # Client grants
    # ------------------------------------------------------------------

    async def list_grants(
        self, resource_server_id: str, *, include_revoked: bool = True
    ) -> List[ResourceServerClientGrant]:
        server = await self._servers.get_by_id(resource_server_id)
        if server is None:
            raise ResourceServerNotFoundError(resource_server_id)
        return await self._grants.list_for_resource(
            resource_server_id, include_revoked=include_revoked
        )

    def _validate_grant_payload(
        self, server: ResourceServer, data: ResourceServerClientGrantCreate
    ) -> List[str]:
        allowed = {scope.name for scope in server.allowed_scopes}
        if not data.scopes:
            raise ResourceServerValidationError("A grant must include at least one scope")
        if len(set(data.scopes)) != len(data.scopes):
            raise ResourceServerValidationError("Duplicate scopes in grant payload")
        for scope in data.scopes:
            try:
                validate_resource_scope_name(scope)
            except ValueError as exc:
                raise ResourceServerValidationError(str(exc)) from exc
            if scope not in allowed:
                raise ResourceServerValidationError(
                    f"Grant scope {scope!r} is not declared by the Resource Server"
                )
        if not (data.allow_user_delegation or data.allow_client_credentials):
            raise ResourceServerValidationError(
                "A grant must allow at least one flow "
                "(allow_user_delegation or allow_client_credentials)"
            )
        return list(data.scopes)

    @transactional
    async def create_or_update_grant(
        self,
        resource_server_id: str,
        data: ResourceServerClientGrantCreate | dict,
        *,
        actor_id: Optional[str] = None,
    ) -> Tuple[ResourceServerClientGrant, str]:
        if isinstance(data, dict):
            data = ResourceServerClientGrantCreate(**data)
        server = await self._servers.get_by_id(resource_server_id)
        if server is None:
            raise ResourceServerNotFoundError(resource_server_id)
        scopes = self._validate_grant_payload(server, data)
        now = utcnow()
        existing = await self._grants.get_for_resource_client(
            resource_server_id, data.client_id
        )
        if existing is None:
            grant = ResourceServerClientGrant(
                resource_server_id=resource_server_id,
                client_id=data.client_id,
                scopes=scopes,
                allow_user_delegation=data.allow_user_delegation,
                allow_client_credentials=data.allow_client_credentials,
                status="active",
                created_at=now,
                updated_at=now,
                created_by=actor_id,
            )
            await self._grants.create(grant)
            return grant, "granted"
        action = "regranted" if existing.status == "revoked" else "updated"
        existing.scopes = scopes
        existing.allow_user_delegation = data.allow_user_delegation
        existing.allow_client_credentials = data.allow_client_credentials
        existing.status = "active"
        existing.revoked_at = None
        existing.revoked_by = None
        existing.revoked_reason = None
        existing.updated_at = now
        await self._grants.update(existing)
        return existing, action

    async def upsert_grant(
        self,
        resource_server_id: str,
        data: ResourceServerClientGrantCreate,
        *,
        actor_id: Optional[str] = None,
    ) -> ResourceServerClientGrant:
        grant, _action = await self.create_or_update_grant(
            resource_server_id, data, actor_id=actor_id
        )
        return grant

    @transactional
    async def revoke_grant(
        self,
        resource_server_id: str,
        client_id: str,
        *,
        actor_id: Optional[str] = None,
        reason: Optional[str] = None,
    ) -> ResourceServerClientGrant:
        server = await self._servers.get_by_id(resource_server_id)
        if server is None:
            raise ResourceServerNotFoundError(resource_server_id)
        grant = await self._grants.get_for_resource_client(resource_server_id, client_id)
        if grant is None:
            raise ResourceServerNotFoundError(f"{resource_server_id}:{client_id}")
        if grant.status == "revoked":
            return grant
        now = utcnow()
        grant.status = "revoked"
        grant.revoked_at = now
        grant.revoked_by = actor_id
        grant.revoked_reason = reason
        grant.updated_at = now
        updater = getattr(self._grants, "update", None)
        if updater is not None:
            await updater(grant)
        return grant


BOUND_ACCESS_TOKEN_DEFAULT_LIFETIME = 900  # 15 minutes (spec §13.1)


def resolve_bound_access_token_lifetime(server: Optional[ResourceServer]) -> int:
    """Bound-token lifetime: Resource Server override else 15-minute default.

    ``OAuth2Client.access_token_lifetime`` is intentionally ignored for
    resource-bound tokens (spec §13.1).
    """
    if server is not None and server.access_token_lifetime is not None:
        return int(server.access_token_lifetime)
    return BOUND_ACCESS_TOKEN_DEFAULT_LIFETIME


__all__ = [
    "BOUND_ACCESS_TOKEN_DEFAULT_LIFETIME",
    "ResourceServerDeleteConflictError",
    "ResourceUriNamespace",
    "ResourceServerNotFoundError",
    "ResourceServerService",
    "ResourceServerValidationError",
    "ResourceUriImmutableError",
    "ResourceUriReservedError",
    "ResourceUriValidationError",
    "resolve_bound_access_token_lifetime",
]
