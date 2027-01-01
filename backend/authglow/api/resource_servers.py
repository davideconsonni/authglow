"""Admin API for Resource Servers (catalog, lifecycle, client grants)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query, status

from authglow.api.admin import require_user_with_permission
from authglow.api.dependencies import get_audit_service
from authglow.core.resource_uri import (
    ResourceUriImmutableError,
    ResourceUriReservedError,
    ResourceUriValidationError,
)
from authglow.models.audit_events import AuditEventType
from authglow.models.audit_metadata import (
    ResourceServerGrantMetadata,
    ResourceServerMetadata,
)
from authglow.models.resource_server import (
    IntrospectionClientCandidate,
    ResourceServerClientGrantCreate,
    ResourceServerClientGrantResponse,
    ResourceServerCreate,
    ResourceServerIntrospectionClientLink,
    ResourceServerIntrospectionClientResponse,
    ResourceServerResponse,
    ResourceServerUpdate,
    _resource_server_response,
)
from authglow.models.user import User
from authglow.services.audit import AuditService
from authglow.services.resource_server import (
    ResourceServerDeleteConflictError,
    ResourceServerNotFoundError,
    ResourceServerService,
    ResourceServerValidationError,
)

router = APIRouter(prefix="/api/resource-servers", tags=["Resource Servers"])

READ_PERMISSIONS = ["resource_servers.read", "resource_servers.manage", "admin.read"]
MANAGE_PERMISSION = "resource_servers.manage"


def get_resource_server_service() -> ResourceServerService:
    """FastAPI dependency for the Resource Server service."""
    return ResourceServerService()


def _raise_mapped(exc: Exception) -> None:
    if isinstance(exc, ResourceUriImmutableError):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    if isinstance(exc, ResourceUriReservedError):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    if isinstance(exc, ResourceServerDeleteConflictError):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    if isinstance(exc, ResourceServerNotFoundError):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resource Server not found") from exc
    if isinstance(exc, (ResourceServerValidationError, ResourceUriValidationError)):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    raise exc


def _server_metadata(
    server: Any,
    *,
    changed_fields: List[str],
    is_active: Optional[bool] = None,
    introspection_client_id: Any = ...,
    client_created: Optional[bool] = None,
) -> ResourceServerMetadata:
    if introspection_client_id is ...:
        introspection_client_id = getattr(server, "introspection_client_id", None)
    return ResourceServerMetadata(
        resource_server_id=server.resource_server_id,
        resource_uri=server.resource_uri,
        name=server.name,
        kind=server.kind,
        changed_fields=changed_fields,
        is_active=server.is_active if is_active is None else is_active,
        introspection_client_id=introspection_client_id,
        client_created=client_created,
    )


def _grant_metadata(
    server: Any,
    grant: Any,
    *,
    changed_fields: List[str],
) -> ResourceServerGrantMetadata:
    return ResourceServerGrantMetadata(
        resource_server_id=server.resource_server_id,
        resource_uri=server.resource_uri,
        grant_id=grant.grant_id,
        client_id=grant.client_id,
        scopes=list(grant.scopes),
        allow_user_delegation=grant.allow_user_delegation,
        allow_client_credentials=grant.allow_client_credentials,
        status=grant.status,
        changed_fields=changed_fields,
    )


@router.post("/preview-uri", response_model=None)
async def preview_resource_uri(
    payload: Dict[str, Any] = Body(...),
    current_user: User = require_user_with_permission(READ_PERMISSIONS),
    service: ResourceServerService = Depends(get_resource_server_service),
) -> Dict[str, Any]:
    """Return the canonical form of a resource URI for the live UI preview."""
    raw = payload.get("resource_uri")
    if not isinstance(raw, str):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="resource_uri is required",
        )
    try:
        canonical = await service.preview_resource_uri(raw)
    except (ResourceServerValidationError, ResourceUriValidationError) as exc:
        _raise_mapped(exc)
        raise  # pragma: no cover
    return {"resource_uri": canonical, "valid": True}


@router.get("", response_model=List[ResourceServerResponse])
async def list_resource_servers(
    active_only: bool = False,
    active: Optional[bool] = None,
    kind: Optional[str] = None,
    limit: int = 100,
    offset: int = 0,
    current_user: User = require_user_with_permission(READ_PERMISSIONS),
    service: ResourceServerService = Depends(get_resource_server_service),
) -> List[ResourceServerResponse]:
    """List Resource Servers (optionally filtered by active state / kind)."""
    effective_active_only = active if active is not None else active_only
    servers = await service.list_servers(
        limit=limit, offset=offset, active_only=effective_active_only, kind=kind
    )
    return [_resource_server_response(server) for server in servers]


@router.post("", response_model=ResourceServerResponse, status_code=status.HTTP_201_CREATED)
async def create_resource_server(
    data: ResourceServerCreate,
    current_user: User = require_user_with_permission(MANAGE_PERMISSION),
    service: ResourceServerService = Depends(get_resource_server_service),
    audit_service: AuditService = Depends(get_audit_service),
) -> ResourceServerResponse:
    """Create a Resource Server; registers its canonical URI permanently."""
    try:
        server = await service.create_server(data, actor_id=current_user.id)
    except Exception as exc:
        _raise_mapped(exc)
        raise  # pragma: no cover

    changed_fields = sorted(data.model_dump(exclude_none=True).keys())
    await audit_service.log_event(
        event_type=AuditEventType.RESOURCE_SERVER_CREATED,
        user_id=current_user.id,
        email=current_user.email,
        metadata=_server_metadata(server, changed_fields=changed_fields),
    )
    return _resource_server_response(server)


@router.get(
    "/introspection-clients",
    response_model=List[IntrospectionClientCandidate],
)
async def list_introspection_client_candidates(
    current_user: User = require_user_with_permission(READ_PERMISSIONS),
    service: ResourceServerService = Depends(get_resource_server_service),
) -> List[IntrospectionClientCandidate]:
    """List active confidential OAuth clients selectable as introspection client."""
    clients = await service.list_introspection_client_candidates()
    return [
        IntrospectionClientCandidate(
            client_id=client.client_id, client_name=client.client_name
        )
        for client in clients
    ]


@router.get("/{resource_server_id}", response_model=ResourceServerResponse)
async def get_resource_server(
    resource_server_id: str,
    current_user: User = require_user_with_permission(READ_PERMISSIONS),
    service: ResourceServerService = Depends(get_resource_server_service),
) -> ResourceServerResponse:
    """Get one Resource Server by id."""
    server = await service.get_server(resource_server_id)
    if server is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Resource Server not found"
        )
    return _resource_server_response(server)


@router.put("/{resource_server_id}", response_model=ResourceServerResponse)
async def update_resource_server(
    resource_server_id: str,
    data: ResourceServerUpdate,
    current_user: User = require_user_with_permission(MANAGE_PERMISSION),
    service: ResourceServerService = Depends(get_resource_server_service),
    audit_service: AuditService = Depends(get_audit_service),
) -> ResourceServerResponse:
    """Update mutable Resource Server fields; resource_uri changes → 409."""
    before = await service.get_server(resource_server_id)
    if before is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Resource Server not found"
        )
    before_dump = before.model_dump(mode="json")
    try:
        server = await service.update_server(
            resource_server_id, data, actor_id=current_user.id
        )
    except Exception as exc:
        _raise_mapped(exc)
        raise  # pragma: no cover

    after_dump = server.model_dump(mode="json")
    changed_fields = sorted(
        field
        for field in after_dump
        if field not in ("updated_at", "updated_by")
        and before_dump.get(field) != after_dump.get(field)
    )
    if changed_fields == ["is_active"]:
        event_type = (
            AuditEventType.RESOURCE_SERVER_ENABLED
            if server.is_active
            else AuditEventType.RESOURCE_SERVER_DISABLED
        )
        severity = "info" if server.is_active else "warning"
    else:
        event_type = AuditEventType.RESOURCE_SERVER_UPDATED
        severity = "info"
    await audit_service.log_event(
        event_type=event_type,
        user_id=current_user.id,
        email=current_user.email,
        metadata=_server_metadata(
            server,
            changed_fields=changed_fields,
            is_active=server.is_active,
        ),
        severity=severity,
    )
    return _resource_server_response(server)


@router.patch("/{resource_server_id}", response_model=ResourceServerResponse)
async def patch_resource_server(
    resource_server_id: str,
    data: ResourceServerUpdate,
    current_user: User = require_user_with_permission(MANAGE_PERMISSION),
    service: ResourceServerService = Depends(get_resource_server_service),
    audit_service: AuditService = Depends(get_audit_service),
) -> ResourceServerResponse:
    """Partial update (including active toggle)."""
    return await update_resource_server(
        resource_server_id, data, current_user, service, audit_service
    )


@router.delete("/{resource_server_id}", response_model=None)
async def delete_resource_server(
    resource_server_id: str,
    current_user: User = require_user_with_permission(MANAGE_PERMISSION),
    service: ResourceServerService = Depends(get_resource_server_service),
    audit_service: AuditService = Depends(get_audit_service),
) -> Dict[str, str]:
    """Delete a Resource Server when unreferenced; tombstones its URI forever."""
    try:
        server = await service.delete_server(resource_server_id, actor_id=current_user.id)
    except Exception as exc:
        _raise_mapped(exc)
        raise  # pragma: no cover

    await audit_service.log_event(
        event_type=AuditEventType.RESOURCE_SERVER_DELETED,
        user_id=current_user.id,
        email=current_user.email,
        metadata=_server_metadata(server, changed_fields=["deleted"]),
        severity="warning",
    )
    return {"message": "Resource Server deleted successfully"}


async def _set_active(
    resource_server_id: str,
    is_active: bool,
    current_user: User,
    service: ResourceServerService,
    audit_service: AuditService,
) -> ResourceServerResponse:
    try:
        server = await service.set_active(
            resource_server_id, is_active, actor_id=current_user.id
        )
    except Exception as exc:
        _raise_mapped(exc)
        raise  # pragma: no cover
    await audit_service.log_event(
        event_type=(
            AuditEventType.RESOURCE_SERVER_ENABLED
            if is_active
            else AuditEventType.RESOURCE_SERVER_DISABLED
        ),
        user_id=current_user.id,
        email=current_user.email,
        metadata=_server_metadata(
            server, changed_fields=["is_active"], is_active=is_active
        ),
        severity="info" if is_active else "warning",
    )
    return _resource_server_response(server)


@router.post(
    "/{resource_server_id}/introspection-client",
    response_model=ResourceServerIntrospectionClientResponse,
)
async def link_or_create_introspection_client(
    resource_server_id: str,
    data: ResourceServerIntrospectionClientLink,
    current_user: User = require_user_with_permission(MANAGE_PERMISSION),
    service: ResourceServerService = Depends(get_resource_server_service),
    audit_service: AuditService = Depends(get_audit_service),
) -> ResourceServerIntrospectionClientResponse:
    """Link an active confidential client or create a dedicated one inline."""
    try:
        if data.create_dedicated:
            server, client, plaintext_secret = (
                await service.create_dedicated_introspection_client(
                    resource_server_id,
                    client_name=data.client_name,
                    actor_id=current_user.id,
                )
            )
        else:
            assert data.client_id is not None
            server, client = await service.link_introspection_client(
                resource_server_id, data.client_id, actor_id=current_user.id
            )
            plaintext_secret = None
    except Exception as exc:
        _raise_mapped(exc)
        raise  # pragma: no cover

    server_meta = _server_metadata(
        server,
        changed_fields=["introspection_client_id"],
        introspection_client_id=client.client_id,
        client_created=True if data.create_dedicated else None,
    )
    await audit_service.log_event(
        event_type=AuditEventType.RESOURCE_SERVER_INTROSPECTION_CLIENT_LINKED,
        user_id=current_user.id,
        email=current_user.email,
        metadata=server_meta,
    )
    return ResourceServerIntrospectionClientResponse(
        resource_server_id=server.resource_server_id,
        introspection_client_id=client.client_id,
        client_id=client.client_id,
        client_name=client.client_name,
        client_secret=plaintext_secret,
    )


@router.delete(
    "/{resource_server_id}/introspection-client",
    response_model=ResourceServerResponse,
)
async def unlink_introspection_client(
    resource_server_id: str,
    current_user: User = require_user_with_permission(MANAGE_PERMISSION),
    service: ResourceServerService = Depends(get_resource_server_service),
    audit_service: AuditService = Depends(get_audit_service),
) -> ResourceServerResponse:
    """Unlink the introspection client (introspection disabled, JWKS-only)."""
    try:
        server = await service.unlink_introspection_client(
            resource_server_id, actor_id=current_user.id
        )
    except Exception as exc:
        _raise_mapped(exc)
        raise  # pragma: no cover
    await audit_service.log_event(
        event_type=AuditEventType.RESOURCE_SERVER_INTROSPECTION_CLIENT_UNLINKED,
        user_id=current_user.id,
        email=current_user.email,
        metadata=_server_metadata(
            server,
            changed_fields=["introspection_client_id"],
            introspection_client_id=None,
        ),
        severity="warning",
    )
    return _resource_server_response(server)


@router.post("/{resource_server_id}/enable", response_model=ResourceServerResponse)
async def enable_resource_server(
    resource_server_id: str,
    current_user: User = require_user_with_permission(MANAGE_PERMISSION),
    service: ResourceServerService = Depends(get_resource_server_service),
    audit_service: AuditService = Depends(get_audit_service),
) -> ResourceServerResponse:
    """Enable a disabled Resource Server."""
    return await _set_active(
        resource_server_id, True, current_user, service, audit_service
    )


@router.post("/{resource_server_id}/disable", response_model=ResourceServerResponse)
async def disable_resource_server(
    resource_server_id: str,
    current_user: User = require_user_with_permission(MANAGE_PERMISSION),
    service: ResourceServerService = Depends(get_resource_server_service),
    audit_service: AuditService = Depends(get_audit_service),
) -> ResourceServerResponse:
    """Disable a Resource Server (blocks all flows, including M2M)."""
    return await _set_active(
        resource_server_id, False, current_user, service, audit_service
    )


# ---------------------------------------------------------------------------
# Client grants
# ---------------------------------------------------------------------------


def _grant_response(grant: Any) -> ResourceServerClientGrantResponse:
    return ResourceServerClientGrantResponse.model_validate(grant.model_dump())


@router.get(
    "/{resource_server_id}/client-grants",
    response_model=List[ResourceServerClientGrantResponse],
)
async def list_client_grants(
    resource_server_id: str,
    include_revoked: bool = True,
    current_user: User = require_user_with_permission(READ_PERMISSIONS),
    service: ResourceServerService = Depends(get_resource_server_service),
) -> List[ResourceServerClientGrantResponse]:
    """List client grants for a Resource Server (revoked tombstones included)."""
    try:
        grants = await service.list_grants(
            resource_server_id, include_revoked=include_revoked
        )
    except Exception as exc:
        _raise_mapped(exc)
        raise  # pragma: no cover
    return [_grant_response(grant) for grant in grants]


async def _upsert_grant(
    resource_server_id: str,
    data: ResourceServerClientGrantCreate,
    current_user: User,
    service: ResourceServerService,
    audit_service: AuditService,
) -> ResourceServerClientGrantResponse:
    try:
        server = await service.get_server(resource_server_id)
        if server is None:
            raise ResourceServerNotFoundError(resource_server_id)
        grant, action = await service.create_or_update_grant(
            resource_server_id, data, actor_id=current_user.id
        )
    except Exception as exc:
        _raise_mapped(exc)
        raise  # pragma: no cover
    event = {
        "granted": AuditEventType.RESOURCE_SERVER_CLIENT_GRANT_GRANTED,
        "updated": AuditEventType.RESOURCE_SERVER_CLIENT_GRANT_UPDATED,
        "regranted": AuditEventType.RESOURCE_SERVER_CLIENT_GRANT_REGRANTED,
    }[action]
    await audit_service.log_event(
        event_type=event,
        user_id=current_user.id,
        email=current_user.email,
        metadata=_grant_metadata(server, grant, changed_fields=["client_id", "scopes"]),
    )
    return _grant_response(grant)


@router.post(
    "/{resource_server_id}/client-grants",
    response_model=ResourceServerClientGrantResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_client_grant(
    resource_server_id: str,
    data: ResourceServerClientGrantCreate,
    current_user: User = require_user_with_permission(MANAGE_PERMISSION),
    service: ResourceServerService = Depends(get_resource_server_service),
    audit_service: AuditService = Depends(get_audit_service),
) -> ResourceServerClientGrantResponse:
    """Create a client grant or explicitly re-grant a revoked tombstone."""
    return await _upsert_grant(
        resource_server_id, data, current_user, service, audit_service
    )


@router.put(
    "/{resource_server_id}/client-grants",
    response_model=ResourceServerClientGrantResponse,
)
async def put_client_grant(
    resource_server_id: str,
    data: ResourceServerClientGrantCreate,
    current_user: User = require_user_with_permission(MANAGE_PERMISSION),
    service: ResourceServerService = Depends(get_resource_server_service),
    audit_service: AuditService = Depends(get_audit_service),
) -> ResourceServerClientGrantResponse:
    """Create/update a client grant (explicit re-grant when revoked)."""
    return await _upsert_grant(
        resource_server_id, data, current_user, service, audit_service
    )


@router.put(
    "/{resource_server_id}/client-grants/{client_id:path}",
    response_model=ResourceServerClientGrantResponse,
)
async def put_client_grant_for_client(
    resource_server_id: str,
    client_id: str,
    data: ResourceServerClientGrantCreate,
    current_user: User = require_user_with_permission(MANAGE_PERMISSION),
    service: ResourceServerService = Depends(get_resource_server_service),
    audit_service: AuditService = Depends(get_audit_service),
) -> ResourceServerClientGrantResponse:
    """Path-addressed variant of PUT client-grants."""
    if data.client_id and data.client_id != client_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="client_id in path and body must match",
        )
    body = data.model_copy(update={"client_id": client_id})
    return await _upsert_grant(
        resource_server_id, body, current_user, service, audit_service
    )


async def _revoke_grant(
    resource_server_id: str,
    client_id: str,
    reason: Optional[str],
    current_user: User,
    service: ResourceServerService,
    audit_service: AuditService,
) -> ResourceServerClientGrantResponse:
    try:
        server = await service.get_server(resource_server_id)
        if server is None:
            raise ResourceServerNotFoundError(resource_server_id)
        grant = await service.revoke_grant(
            resource_server_id,
            client_id,
            actor_id=current_user.id,
            reason=reason,
        )
    except Exception as exc:
        _raise_mapped(exc)
        raise  # pragma: no cover
    await audit_service.log_event(
        event_type=AuditEventType.RESOURCE_SERVER_CLIENT_GRANT_REVOKED,
        user_id=current_user.id,
        email=current_user.email,
        metadata=_grant_metadata(
            server, grant, changed_fields=["status", "revoked_at"]
        ),
        severity="warning",
    )
    return _grant_response(grant)


@router.delete("/{resource_server_id}/client-grants", response_model=None)
async def revoke_client_grant_collection(
    resource_server_id: str,
    client_id: Optional[str] = Query(None),
    reason: Optional[str] = Query(None),
    payload: Optional[Dict[str, Any]] = Body(None),
    current_user: User = require_user_with_permission(MANAGE_PERMISSION),
    service: ResourceServerService = Depends(get_resource_server_service),
    audit_service: AuditService = Depends(get_audit_service),
) -> ResourceServerClientGrantResponse:
    """Soft-revoke a client grant (status=revoked tombstone)."""
    effective_client_id = client_id or (payload or {}).get("client_id")
    effective_reason = reason or (payload or {}).get("reason")
    if not isinstance(effective_client_id, str) or not effective_client_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="client_id is required",
        )
    return await _revoke_grant(
        resource_server_id,
        effective_client_id,
        effective_reason if isinstance(effective_reason, str) else None,
        current_user,
        service,
        audit_service,
    )


@router.delete(
    "/{resource_server_id}/client-grants/{client_id:path}",
    response_model=ResourceServerClientGrantResponse,
)
async def revoke_client_grant(
    resource_server_id: str,
    client_id: str,
    reason: Optional[str] = Query(None),
    current_user: User = require_user_with_permission(MANAGE_PERMISSION),
    service: ResourceServerService = Depends(get_resource_server_service),
    audit_service: AuditService = Depends(get_audit_service),
) -> ResourceServerClientGrantResponse:
    """Path-addressed soft-revoke of a client grant."""
    return await _revoke_grant(
        resource_server_id, client_id, reason, current_user, service, audit_service
    )
