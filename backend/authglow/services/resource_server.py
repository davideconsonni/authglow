"""Resource Server admin lifecycle and canonicalization service."""

from __future__ import annotations

from typing import TYPE_CHECKING, List, Optional, Tuple
from uuid import uuid4

from authglow.core.config import Settings, get_settings
from authglow.core.datetime import utcnow
from authglow.core.resource_uri import canonicalize_resource_uri
from authglow.core.scopes import validate_scope_tokens
from authglow.models.oauth_client import OAuth2Client
from authglow.models.resource_server import (
    ResourceServer,
    ResourceServerClientGrant,
    ResourceServerClientGrantCreate,
    ResourceServerClientGrantUpdate,
    ResourceServerCreate,
    ResourceServerScope,
    ResourceServerUpdate,
    ResourceUriRecord,
)
from authglow.repositories.exceptions import EntityAlreadyExistsError
from authglow.repositories.uow import transactional
from authglow.services.oauth_client import OAuth2ClientStorage
from authglow.services.resource_uri_namespace import (
    ResourceServerConflictError,
    ResourceServerInUseError,
    ResourceServerNotFoundError,
    ResourceUriImmutableError,
    ResourceUriNamespace,
    ResourceUriReservedError,
)

if TYPE_CHECKING:
    from authglow.repositories.protocols import (
        OAuth2ClientRepository,
        OAuth2ConsentRepository,
        ResourceServerClientGrantRepository,
        ResourceServerRepository,
        ResourceUriRepository,
    )


class ResourceServerService:
    """CRUD, lifecycle, URI registry and grant management for Resource Servers."""

    def __init__(
        self,
        resource_server_repository: Optional["ResourceServerRepository"] = None,
        resource_uri_repository: Optional["ResourceUriRepository"] = None,
        grant_repository: Optional["ResourceServerClientGrantRepository"] = None,
        client_repository: Optional["OAuth2ClientRepository"] = None,
        consent_repository: Optional["OAuth2ConsentRepository"] = None,
        *,
        settings: Optional[Settings] = None,
    ) -> None:
        self.settings: Settings = settings or get_settings()
        from authglow.repositories.dependencies import (
            get_oauth2_client_repository,
            get_oauth2_consent_repository,
            get_resource_server_client_grant_repository,
            get_resource_server_repository,
            get_resource_uri_repository,
        )

        self._resource_repo: "ResourceServerRepository" = (
            resource_server_repository
            if resource_server_repository is not None
            else get_resource_server_repository(settings=self.settings)
        )
        self._uri_repo: "ResourceUriRepository" = (
            resource_uri_repository
            if resource_uri_repository is not None
            else get_resource_uri_repository(settings=self.settings)
        )
        self._grant_repo: "ResourceServerClientGrantRepository" = (
            grant_repository
            if grant_repository is not None
            else get_resource_server_client_grant_repository(settings=self.settings)
        )
        self._client_repo: "OAuth2ClientRepository" = (
            client_repository
            if client_repository is not None
            else get_oauth2_client_repository(settings=self.settings)
        )
        self._consent_repo: "OAuth2ConsentRepository" = (
            consent_repository
            if consent_repository is not None
            else get_oauth2_consent_repository(settings=self.settings)
        )
        self.namespace_guard = ResourceUriNamespace(
            settings=self.settings,
            resource_uri_repository=self._uri_repo,
            client_repository=self._client_repo,
        )
        self._client_storage: Optional[OAuth2ClientStorage] = None

    @property
    def client_storage(self) -> OAuth2ClientStorage:
        if self._client_storage is None:
            self._client_storage = OAuth2ClientStorage(
                repository=self._client_repo, settings=self.settings
            )
        return self._client_storage

    # ------------------------------------------------------------------
    # Canonicalization
    # ------------------------------------------------------------------

    def _allow_loopback_http(self) -> bool:
        enabled = getattr(self.settings, "resource_uri_allow_loopback_http", False)
        if enabled is not True:
            return False
        is_production = getattr(self.settings, "is_production", False)
        return is_production is not True

    def canonicalize_uri(self, value: str) -> str:
        """Canonicalize *value* under this deployment's loopback-dev policy."""
        return canonicalize_resource_uri(
            value, allow_loopback_http=self._allow_loopback_http()
        )

    # ------------------------------------------------------------------
    # CRUD
    # ------------------------------------------------------------------

    async def list_resource_servers(
        self,
        *,
        limit: int = 100,
        offset: int = 0,
        active_only: bool = False,
        kind: Optional[str] = None,
    ) -> List[ResourceServer]:
        return await self._resource_repo.list(
            limit=limit, offset=offset, active_only=active_only, kind=kind
        )

    async def get_resource_server(self, resource_server_id: str) -> Optional[ResourceServer]:
        return await self._resource_repo.get_by_id(resource_server_id)

    async def get_resource_server_by_uri(self, resource_uri: str) -> Optional[ResourceServer]:
        canonical = self.canonicalize_uri(resource_uri)
        record = await self._uri_repo.get(canonical)
        if record is not None and record.state == "tombstoned":
            return None
        return await self._resource_repo.get_by_uri(canonical)

    async def _validate_introspection_client(
        self, client_id: Optional[str], *, resource_server_id: Optional[str] = None
    ) -> None:
        if client_id is None:
            return
        client = await self._client_repo.get_by_id(client_id)
        if client is None or not client.is_active or not client.is_confidential:
            raise ValueError(
                "introspection_client_id must reference an active confidential OAuth client"
            )
        others = await self._resource_repo.list(limit=10_000, offset=0)
        for other in others:
            if (
                other.introspection_client_id == client_id
                and other.resource_server_id != resource_server_id
            ):
                raise ResourceServerConflictError(
                    "introspection client is already linked to another Resource Server"
                )

    @transactional
    async def create_resource_server(
        self,
        data: ResourceServerCreate,
        *,
        created_by: Optional[str] = None,
    ) -> ResourceServer:
        # Reject exact collisions with non-URI reserved identifiers (internal
        # audience, first-party client id, protected identifiers, existing
        # client ids) before canonicalization turns them into a generic
        # invalid-URI error, so the admin surface returns 409 reserved.
        raw_uri = data.resource_uri
        if raw_uri in self.namespace_guard.protected_identifiers():
            raise ResourceUriReservedError(
                f"resource_uri_reserved: {raw_uri!r} is a reserved identifier"
            )
        if await self._client_repo.get_by_id(raw_uri) is not None:
            raise ResourceUriReservedError(
                f"resource_uri_reserved: {raw_uri!r} is an existing client id"
            )
        canonical = self.canonicalize_uri(raw_uri)
        await self.namespace_guard.assert_resource_uri_available(canonical)
        await self._validate_introspection_client(data.introspection_client_id)

        now = utcnow()
        scopes = [ResourceServerScope(**scope.model_dump()) for scope in data.allowed_scopes]
        policy = data.client_access_policy or (
            "any_client" if data.kind == "mcp_server" else "restricted"
        )
        resource = ResourceServer(
            resource_server_id=str(uuid4()),
            name=data.name,
            description=data.description,
            resource_uri=canonical,
            kind=data.kind,
            client_access_policy=policy,
            allowed_scopes=scopes,
            introspection_client_id=data.introspection_client_id,
            logo_uri=data.logo_uri,
            documentation_uri=data.documentation_uri,
            policy_uri=data.policy_uri,
            tos_uri=data.tos_uri,
            access_token_lifetime=data.access_token_lifetime,
            is_active=data.is_active,
            created_at=now,
            updated_at=now,
            created_by=created_by,
            updated_by=created_by,
        )
        registry = ResourceUriRecord(
            canonical_uri=canonical,
            state="active",
            resource_server_id=resource.resource_server_id,
            created_at=now,
            updated_at=now,
        )
        try:
            await self._uri_repo.create(registry)
        except EntityAlreadyExistsError as exc:
            raise ResourceUriReservedError(
                f"resource_uri_reserved: {canonical!r} is already registered"
            ) from exc
        try:
            await self._resource_repo.create(resource)
        except EntityAlreadyExistsError as exc:
            raise ResourceUriReservedError(
                f"resource_uri_reserved: {canonical!r} is already in use"
            ) from exc
        return resource

    async def update_resource_server(
        self,
        resource_server_id: str,
        data: ResourceServerUpdate,
        *,
        updated_by: Optional[str] = None,
    ) -> ResourceServer:
        existing = await self._resource_repo.get_by_id(resource_server_id)
        if existing is None:
            raise ResourceServerNotFoundError(resource_server_id)

        updates = data.model_dump(exclude_unset=True)
        if "resource_uri" in updates:
            requested_uri = updates.pop("resource_uri")
            if requested_uri is not None:
                canonical = self.canonicalize_uri(requested_uri)
                if canonical != existing.resource_uri:
                    raise ResourceUriImmutableError(
                        "resource_uri_immutable: resource_uri cannot be changed after creation"
                    )

        non_nullable = {"name", "kind", "client_access_policy", "allowed_scopes", "is_active"}
        for field in non_nullable:
            if field in updates and updates[field] is None:
                updates.pop(field)

        if "introspection_client_id" in updates:
            await self._validate_introspection_client(
                updates["introspection_client_id"],
                resource_server_id=resource_server_id,
            )

        if "allowed_scopes" in updates:
            updates["allowed_scopes"] = [
                ResourceServerScope(**scope) for scope in updates["allowed_scopes"]
            ]

        payload = existing.model_dump()
        payload.update(updates)
        payload["updated_at"] = utcnow()
        payload["updated_by"] = updated_by
        updated = ResourceServer.model_validate(payload)
        await self._resource_repo.update(updated)
        return updated

    async def set_resource_server_active(
        self,
        resource_server_id: str,
        active: bool,
        *,
        updated_by: Optional[str] = None,
    ) -> ResourceServer:
        existing = await self._resource_repo.get_by_id(resource_server_id)
        if existing is None:
            raise ResourceServerNotFoundError(resource_server_id)
        existing.is_active = active
        existing.updated_at = utcnow()
        existing.updated_by = updated_by
        await self._resource_repo.update(existing)
        return existing

    @transactional
    async def delete_resource_server(
        self,
        resource_server_id: str,
        *,
        deleted_by: Optional[str] = None,
    ) -> ResourceServer:
        existing = await self._resource_repo.get_by_id(resource_server_id)
        if existing is None:
            raise ResourceServerNotFoundError(resource_server_id)

        active_consents = await self._consent_repo.list_for_resource_server(
            resource_server_id, active_only=True
        )
        if not active_consents:
            # Defensive lookup for consents that carry only the canonical URI
            # snapshot (e.g. imported/legacy rows): they still block deletion.
            now = utcnow()
            for consent in await self._consent_repo.list_all(limit=10_000, offset=0):
                if consent.resource_uri != existing.resource_uri:
                    continue
                if consent.revoked:
                    continue
                if consent.expires_at is not None and consent.expires_at <= now:
                    continue
                active_consents.append(consent)
        if active_consents:
            raise ResourceServerInUseError(
                "resource_server_in_use: active consents reference this Resource Server; "
                "disable it instead of deleting"
            )
        active_grants = await self._grant_repo.list_for_resource(
            resource_server_id, status="active"
        )
        if active_grants:
            raise ResourceServerInUseError(
                "resource_server_in_use: active client grants reference this Resource Server; "
                "disable it instead of deleting"
            )

        # Revoked grant tombstones do not block deletion; they are removed with
        # the Resource Server while audit records remain.
        await self._grant_repo.delete_for_resource(resource_server_id)
        await self._resource_repo.delete(resource_server_id)

        # Permanently tombstone the URI registry row; never delete it.
        tombstoned = await self._uri_repo.tombstone(
            existing.resource_uri, tombstoned_by=deleted_by
        )
        if tombstoned is None:
            now = utcnow()
            try:
                await self._uri_repo.create(
                    ResourceUriRecord(
                        canonical_uri=existing.resource_uri,
                        state="tombstoned",
                        resource_server_id=resource_server_id,
                        created_at=now,
                        updated_at=now,
                        tombstoned_at=now,
                        tombstoned_by=deleted_by,
                    )
                )
            except EntityAlreadyExistsError:
                pass
        return existing

    # ------------------------------------------------------------------
    # Client grants
    # ------------------------------------------------------------------

    async def _validate_grant(
        self,
        resource: ResourceServer,
        scopes: List[str],
        allow_user_delegation: bool,
        allow_client_credentials: bool,
        *,
        status: str = "active",
    ) -> None:
        validate_scope_tokens(scopes)
        if not scopes:
            raise ValueError("a client grant must contain at least one scope")
        if len(scopes) != len(set(scopes)):
            raise ValueError("duplicate scopes are not allowed on a client grant")
        allowed = {scope.name for scope in resource.allowed_scopes}
        unknown = [scope for scope in scopes if scope not in allowed]
        if unknown:
            raise ValueError(
                "grant scopes must be a subset of the Resource Server scopes; "
                f"unknown: {', '.join(unknown)}"
            )
        if status == "active" and not (allow_user_delegation or allow_client_credentials):
            raise ValueError(
                "an active client grant must allow user delegation or client credentials"
            )

    async def list_client_grants(
        self, resource_server_id: str, *, status: Optional[str] = None
    ) -> List[ResourceServerClientGrant]:
        resource = await self._resource_repo.get_by_id(resource_server_id)
        if resource is None:
            raise ResourceServerNotFoundError(resource_server_id)
        return await self._grant_repo.list_for_resource(resource_server_id, status=status)

    async def create_client_grant(
        self,
        resource_server_id: str,
        data: ResourceServerClientGrantCreate,
        *,
        actor_id: Optional[str] = None,
    ) -> Tuple[ResourceServerClientGrant, str]:
        """Create a grant, update an active one, or explicitly re-grant a tombstone."""
        resource = await self._resource_repo.get_by_id(resource_server_id)
        if resource is None:
            raise ResourceServerNotFoundError(resource_server_id)
        await self._validate_grant(
            resource,
            data.scopes,
            data.allow_user_delegation,
            data.allow_client_credentials,
        )
        now = utcnow()
        existing = await self._grant_repo.get_for_resource_client(
            resource_server_id, data.client_id
        )
        if existing is None:
            grant = ResourceServerClientGrant(
                grant_id=str(uuid4()),
                resource_server_id=resource_server_id,
                client_id=data.client_id,
                scopes=list(data.scopes),
                allow_user_delegation=data.allow_user_delegation,
                allow_client_credentials=data.allow_client_credentials,
                status="active",
                created_at=now,
                updated_at=now,
                created_by=actor_id,
            )
            try:
                await self._grant_repo.create(grant)
            except EntityAlreadyExistsError as exc:
                raise ResourceServerConflictError(
                    "client grant already exists for this Resource Server and client"
                ) from exc
            return grant, "granted"

        action = "regranted" if existing.status == "revoked" else "updated"
        existing.scopes = list(data.scopes)
        existing.allow_user_delegation = data.allow_user_delegation
        existing.allow_client_credentials = data.allow_client_credentials
        existing.status = "active"
        existing.revoked_at = None
        existing.revoked_by = None
        existing.revoked_reason = None
        existing.updated_at = now
        await self._grant_repo.update(existing)
        return existing, action

    async def update_client_grant(
        self,
        resource_server_id: str,
        grant_id: str,
        data: ResourceServerClientGrantUpdate,
        *,
        actor_id: Optional[str] = None,
    ) -> Tuple[ResourceServerClientGrant, str]:
        resource = await self._resource_repo.get_by_id(resource_server_id)
        if resource is None:
            raise ResourceServerNotFoundError(resource_server_id)
        grant = await self._grant_repo.get_by_id(grant_id)
        if grant is None or grant.resource_server_id != resource_server_id:
            raise ResourceServerNotFoundError(grant_id)

        updates = data.model_dump(exclude_unset=True)
        if updates.get("revoke") is True:
            return await self.revoke_client_grant(
                resource_server_id,
                grant_id,
                actor_id=actor_id,
                reason=updates.get("revoked_reason"),
            )

        if "client_id" in updates and updates["client_id"] is not None:
            if updates["client_id"] != grant.client_id:
                raise ValueError("client_id is immutable on an existing client grant")
        scopes = updates.get("scopes")
        if scopes is None:
            scopes = grant.scopes
        allow_user = (
            updates["allow_user_delegation"]
            if "allow_user_delegation" in updates
            and updates["allow_user_delegation"] is not None
            else grant.allow_user_delegation
        )
        allow_cc = (
            updates["allow_client_credentials"]
            if "allow_client_credentials" in updates
            and updates["allow_client_credentials"] is not None
            else grant.allow_client_credentials
        )
        action = "regranted" if grant.status == "revoked" else "updated"
        await self._validate_grant(resource, scopes, allow_user, allow_cc)
        grant.scopes = list(scopes)
        grant.allow_user_delegation = allow_user
        grant.allow_client_credentials = allow_cc
        grant.status = "active"
        grant.revoked_at = None
        grant.revoked_by = None
        grant.revoked_reason = None
        grant.updated_at = utcnow()
        await self._grant_repo.update(grant)
        return grant, action

    async def revoke_client_grant(
        self,
        resource_server_id: str,
        grant_id: str,
        *,
        actor_id: Optional[str] = None,
        reason: Optional[str] = None,
    ) -> Tuple[ResourceServerClientGrant, str]:
        grant = await self._grant_repo.get_by_id(grant_id)
        if grant is None or grant.resource_server_id != resource_server_id:
            raise ResourceServerNotFoundError(grant_id)
        if grant.status != "revoked":
            now = utcnow()
            grant.status = "revoked"
            grant.revoked_at = now
            grant.revoked_by = actor_id
            grant.revoked_reason = reason
            grant.updated_at = now
            await self._grant_repo.update(grant)
        return grant, "revoked"

    # ------------------------------------------------------------------
    # Introspection client link
    # ------------------------------------------------------------------

    async def link_introspection_client(
        self,
        resource_server_id: str,
        client_id: str,
        *,
        updated_by: Optional[str] = None,
    ) -> ResourceServer:
        await self._validate_introspection_client(
            client_id, resource_server_id=resource_server_id
        )
        return await self.update_resource_server(
            resource_server_id,
            ResourceServerUpdate(introspection_client_id=client_id),
            updated_by=updated_by,
        )

    async def unlink_introspection_client(
        self,
        resource_server_id: str,
        *,
        updated_by: Optional[str] = None,
    ) -> ResourceServer:
        return await self.update_resource_server(
            resource_server_id,
            ResourceServerUpdate(introspection_client_id=None),
            updated_by=updated_by,
        )

    # Convenience aliases used by some callers/tests.
    async def create(self, data: ResourceServerCreate, *, created_by: Optional[str] = None) -> ResourceServer:
        return await self.create_resource_server(data, created_by=created_by)

    async def get(self, resource_server_id: str) -> Optional[ResourceServer]:
        return await self.get_resource_server(resource_server_id)

    async def list(
        self,
        *,
        limit: int = 100,
        offset: int = 0,
        active_only: bool = False,
        kind: Optional[str] = None,
    ) -> List[ResourceServer]:
        return await self.list_resource_servers(
            limit=limit, offset=offset, active_only=active_only, kind=kind
        )

    async def update(
        self,
        resource_server_id: str,
        data: ResourceServerUpdate,
        *,
        updated_by: Optional[str] = None,
    ) -> ResourceServer:
        return await self.update_resource_server(
            resource_server_id, data, updated_by=updated_by
        )

    async def delete(
        self, resource_server_id: str, *, deleted_by: Optional[str] = None
    ) -> ResourceServer:
        return await self.delete_resource_server(resource_server_id, deleted_by=deleted_by)

    async def get_by_uri(self, resource_uri: str) -> Optional[ResourceServer]:
        return await self.get_resource_server_by_uri(resource_uri)

    async def create_dedicated_introspection_client(
        self,
        resource_server_id: str,
        *,
        name: Optional[str] = None,
        actor_id: Optional[str] = None,
    ) -> Tuple[ResourceServer, OAuth2Client, str]:
        resource = await self._resource_repo.get_by_id(resource_server_id)
        if resource is None:
            raise ResourceServerNotFoundError(resource_server_id)
        plaintext_secret = self.client_storage.generate_client_secret()
        client = OAuth2Client(
            client_name=name or f"{resource.name} Introspection Client",
            client_secret=plaintext_secret,
            grant_types=["client_credentials"],
            allowed_scopes=[],
            is_confidential=True,
            require_pkce=False,
            require_consent=False,
            token_endpoint_auth_method="client_secret_basic",
            created_by=actor_id,
        )
        await self.client_storage.create_client(client, plaintext_secret)
        updated = await self.update_resource_server(
            resource_server_id,
            ResourceServerUpdate(introspection_client_id=client.client_id),
            updated_by=actor_id,
        )
        return updated, client, plaintext_secret
