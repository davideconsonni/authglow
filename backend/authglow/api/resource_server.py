"""Admin REST API for Resource Servers (MCP authorization specification §4.2)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from authglow.api.admin_helpers import require_user_with_permission
from authglow.api.dependencies import get_audit_service
from authglow.core.rate_limit import limiter
from authglow.core.resource_uri import ResourceUriError
from authglow.models.audit_events import AuditEventType
from authglow.models.resource_server import (
    ResourceServer,
    ResourceServerClientGrant,
    ResourceServerClientGrantCreate,
    ResourceServerClientGrantUpdate,
    ResourceServerCreate,
    ResourceServerIntrospectionClientLink,
    ResourceServerUpdate,
)
from authglow.models.user import User
from authglow.services.audit import AuditService
from authglow.services.resource_server import ResourceServerService
from authglow.services.resource_uri_namespace import (
    ResourceServerConflictError,
    ResourceServerInUseError,
    ResourceServerNotFoundError,
    ResourceUriImmutableError,
    ResourceUriReservedError,
)

router = APIRouter(prefix="/api/resource-servers", tags=["Resource Servers"])

READ_PERMISSIONS = ["resource_servers.read", "admin.read"]
MANAGE_PERMISSION = "resource_servers.manage"


def get_resource_server_service() -> ResourceServerService:
    """Per-request Resource Server service (overridable in tests)."""
    return ResourceServerService()


def _raise_http(exc: Exception) -> None:
    if isinstance(exc, ResourceServerNotFoundError):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resource Server not found") from exc
    if isinstance(
        exc,
        (ResourceUriReservedError, ResourceUriImmutableError, ResourceServerInUseError, ResourceServerConflictError),
    ):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    if isinstance(exc, ResourceUriError):
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if isinstance(exc, ValueError):
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    raise exc


def _resource_audit_metadata(
    resource: ResourceServer,
    *,
    changed_fields: Optional[List[str]] = None,
) -> Dict[str, Any]:
    return {
        "resource_server_id": resource.resource_server_id,
        "resource_uri": resource.resource_uri,
        "name": resource.name,
        "kind": resource.kind,
        "changed_fields": changed_fields or [],
    }


def _grant_audit_metadata(
    grant: ResourceServerClientGrant,
    resource: Optional[ResourceServer] = None,
) -> Dict[str, Any]:
    return {
        "resource_server_id": grant.resource_server_id,
        "resource_uri": resource.resource_uri if resource is not None else None,
        "client_id": grant.client_id,
        "scopes": list(grant.scopes),
        "allow_user_delegation": grant.allow_user_delegation,
        "allow_client_credentials": grant.allow_client_credentials,
        "status": grant.status,
        "revoked_by": grant.revoked_by,
        "revoked_reason": grant.revoked_reason,
    }


def _changed_fields(before: ResourceServer, after: ResourceServer) -> List[str]:
    before_data = before.model_dump()
    after_data = after.model_dump()
    changed: List[str] = []
    for key in after_data:
        if key in ("updated_at", "updated_by"):
            continue
        if before_data.get(key) != after_data.get(key):
            changed.append(key)
    return changed


@router.get("", response_model=List[ResourceServer])
async def list_resource_servers(
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    active_only: bool = Query(False),
    active: Optional[bool] = Query(None),
    kind: Optional[str] = Query(None),
    current_user: User = require_user_with_permission(READ_PERMISSIONS),
    service: ResourceServerService = Depends(get_resource_server_service),
) -> List[ResourceServer]:
    """List Resource Servers (optionally filtered by active state and kind)."""
    effective_active_only = active if active is not None else active_only
    return await service.list_resource_servers(
        limit=limit, offset=offset, active_only=effective_active_only, kind=kind
    )


@router.post("", response_model=ResourceServer, status_code=status.HTTP_201_CREATED)
@limiter.limit("120/hour")
async def create_resource_server(
    request: Request,
    payload: ResourceServerCreate,
    current_user: User = require_user_with_permission(MANAGE_PERMISSION),
    service: ResourceServerService = Depends(get_resource_server_service),
    audit_service: AuditService = Depends(get_audit_service),
) -> ResourceServer:
    """Create a Resource Server and permanently register its canonical URI."""
    try:
        resource = await service.create_resource_server(payload, created_by=current_user.id)
    except Exception as exc:  # noqa: BLE001 - mapped to HTTP below
        _raise_http(exc)
        raise
    await audit_service.log_event(
        event_type=AuditEventType.RESOURCE_SERVER_CREATED,
        user_id=current_user.id,
        email=current_user.email,
        metadata=_resource_audit_metadata(
            resource, changed_fields=sorted(payload.model_dump().keys())
        ),
    )
    return resource


@router.get("/{resource_server_id}", response_model=ResourceServer)
async def get_resource_server(
    resource_server_id: str,
    current_user: User = require_user_with_permission(READ_PERMISSIONS),
    service: ResourceServerService = Depends(get_resource_server_service),
) -> ResourceServer:
    """Return one Resource Server."""
    resource = await service.get_resource_server(resource_server_id)
    if resource is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resource Server not found")
    return resource


@router.put("/{resource_server_id}", response_model=ResourceServer)
@limiter.limit("120/hour")
async def update_resource_server(
    request: Request,
    resource_server_id: str,
    payload: ResourceServerUpdate,
    current_user: User = require_user_with_permission(MANAGE_PERMISSION),
    service: ResourceServerService = Depends(get_resource_server_service),
    audit_service: AuditService = Depends(get_audit_service),
) -> ResourceServer:
    """Update mutable Resource Server fields; changing resource_uri is 409."""
    before = await service.get_resource_server(resource_server_id)
    if before is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resource Server not found")
    try:
        updated = await service.update_resource_server(
            resource_server_id, payload, updated_by=current_user.id
        )
    except Exception as exc:  # noqa: BLE001
        _raise_http(exc)
        raise
    changed = _changed_fields(before, updated)
    await audit_service.log_event(
        event_type=AuditEventType.RESOURCE_SERVER_UPDATED,
        user_id=current_user.id,
        email=current_user.email,
        metadata=_resource_audit_metadata(updated, changed_fields=changed),
    )
    return updated


@router.delete("/{resource_server_id}", response_model=None)
@limiter.limit("60/hour")
async def delete_resource_server(
    request: Request,
    resource_server_id: str,
    current_user: User = require_user_with_permission(MANAGE_PERMISSION),
    service: ResourceServerService = Depends(get_resource_server_service),
    audit_service: AuditService = Depends(get_audit_service),
) -> dict:
    """Delete a Resource Server, permanently tombstoning its URI."""
    try:
        deleted = await service.delete_resource_server(
            resource_server_id, deleted_by=current_user.id
        )
    except Exception as exc:  # noqa: BLE001
        _raise_http(exc)
        raise
    await audit_service.log_event(
        event_type=AuditEventType.RESOURCE_SERVER_DELETED,
        user_id=current_user.id,
        email=current_user.email,
        metadata=_resource_audit_metadata(deleted, changed_fields=["deleted"]),
        severity="warning",
    )
    return {"message": "Resource Server deleted successfully"}


@router.post("/{resource_server_id}/disable", response_model=ResourceServer)
@limiter.limit("120/hour")
async def disable_resource_server(
    request: Request,
    resource_server_id: str,
    current_user: User = require_user_with_permission(MANAGE_PERMISSION),
    service: ResourceServerService = Depends(get_resource_server_service),
    audit_service: AuditService = Depends(get_audit_service),
) -> ResourceServer:
    """Disable a Resource Server (blocks all flows including M2M)."""
    try:
        updated = await service.set_resource_server_active(
            resource_server_id, False, updated_by=current_user.id
        )
    except Exception as exc:  # noqa: BLE001
        _raise_http(exc)
        raise
    await audit_service.log_event(
        event_type=AuditEventType.RESOURCE_SERVER_DISABLED,
        user_id=current_user.id,
        email=current_user.email,
        metadata=_resource_audit_metadata(updated, changed_fields=["is_active"]),
        severity="warning",
    )
    return updated


@router.post("/{resource_server_id}/enable", response_model=ResourceServer)
@limiter.limit("120/hour")
async def enable_resource_server(
    request: Request,
    resource_server_id: str,
    current_user: User = require_user_with_permission(MANAGE_PERMISSION),
    service: ResourceServerService = Depends(get_resource_server_service),
    audit_service: AuditService = Depends(get_audit_service),
) -> ResourceServer:
    """Enable a Resource Server."""
    try:
        updated = await service.set_resource_server_active(
            resource_server_id, True, updated_by=current_user.id
        )
    except Exception as exc:  # noqa: BLE001
        _raise_http(exc)
        raise
    await audit_service.log_event(
        event_type=AuditEventType.RESOURCE_SERVER_ENABLED,
        user_id=current_user.id,
        email=current_user.email,
        metadata=_resource_audit_metadata(updated, changed_fields=["is_active"]),
    )
    return updated


# ---------------------------------------------------------------------------
# Client grants
# ---------------------------------------------------------------------------


@router.get("/{resource_server_id}/client-grants", response_model=List[ResourceServerClientGrant])
async def list_client_grants(
    resource_server_id: str,
    status_filter: Optional[str] = Query(None, alias="status"),
    current_user: User = require_user_with_permission(READ_PERMISSIONS),
    service: ResourceServerService = Depends(get_resource_server_service),
) -> List[ResourceServerClientGrant]:
    """List explicit client grants, including revoked tombstones."""
    try:
        return await service.list_client_grants(resource_server_id, status=status_filter)
    except Exception as exc:  # noqa: BLE001
        _raise_http(exc)
        raise


@router.post(
    "/{resource_server_id}/client-grants",
    response_model=ResourceServerClientGrant,
    status_code=status.HTTP_201_CREATED,
)
@limiter.limit("120/hour")
async def create_client_grant(
    request: Request,
    resource_server_id: str,
    payload: ResourceServerClientGrantCreate,
    current_user: User = require_user_with_permission(MANAGE_PERMISSION),
    service: ResourceServerService = Depends(get_resource_server_service),
    audit_service: AuditService = Depends(get_audit_service),
) -> ResourceServerClientGrant:
    """Create, update, or explicitly re-grant a client grant."""
    try:
        grant, action = await service.create_client_grant(
            resource_server_id, payload, actor_id=current_user.id
        )
        resource = await service.get_resource_server(resource_server_id)
    except Exception as exc:  # noqa: BLE001
        _raise_http(exc)
        raise
    event_map = {
        "granted": AuditEventType.RESOURCE_SERVER_CLIENT_GRANT_GRANTED,
        "updated": AuditEventType.RESOURCE_SERVER_CLIENT_GRANT_UPDATED,
        "regranted": AuditEventType.RESOURCE_SERVER_CLIENT_GRANT_REGRANTED,
    }
    await audit_service.log_event(
        event_type=event_map[action],
        user_id=current_user.id,
        email=current_user.email,
        metadata=_grant_audit_metadata(grant, resource),
    )
    return grant


@router.put("/{resource_server_id}/client-grants", response_model=ResourceServerClientGrant)
@limiter.limit("120/hour")
async def put_client_grant_collection(
    request: Request,
    resource_server_id: str,
    payload: ResourceServerClientGrantCreate,
    current_user: User = require_user_with_permission(MANAGE_PERMISSION),
    service: ResourceServerService = Depends(get_resource_server_service),
    audit_service: AuditService = Depends(get_audit_service),
) -> ResourceServerClientGrant:
    """Upsert / explicit re-grant identified by client_id."""
    try:
        grant, action = await service.create_client_grant(
            resource_server_id, payload, actor_id=current_user.id
        )
        resource = await service.get_resource_server(resource_server_id)
    except Exception as exc:  # noqa: BLE001
        _raise_http(exc)
        raise
    event_map = {
        "granted": AuditEventType.RESOURCE_SERVER_CLIENT_GRANT_GRANTED,
        "updated": AuditEventType.RESOURCE_SERVER_CLIENT_GRANT_UPDATED,
        "regranted": AuditEventType.RESOURCE_SERVER_CLIENT_GRANT_REGRANTED,
    }
    await audit_service.log_event(
        event_type=event_map[action],
        user_id=current_user.id,
        email=current_user.email,
        metadata=_grant_audit_metadata(grant, resource),
    )
    return grant


@router.put(
    "/{resource_server_id}/client-grants/{grant_id}",
    response_model=ResourceServerClientGrant,
)
@limiter.limit("120/hour")
async def update_client_grant(
    request: Request,
    resource_server_id: str,
    grant_id: str,
    payload: ResourceServerClientGrantUpdate,
    current_user: User = require_user_with_permission(MANAGE_PERMISSION),
    service: ResourceServerService = Depends(get_resource_server_service),
    audit_service: AuditService = Depends(get_audit_service),
) -> ResourceServerClientGrant:
    """Update an active grant or explicitly re-grant a revoked tombstone."""
    try:
        grant, action = await service.update_client_grant(
            resource_server_id, grant_id, payload, actor_id=current_user.id
        )
        resource = await service.get_resource_server(resource_server_id)
    except Exception as exc:  # noqa: BLE001
        _raise_http(exc)
        raise
    event_map = {
        "updated": AuditEventType.RESOURCE_SERVER_CLIENT_GRANT_UPDATED,
        "regranted": AuditEventType.RESOURCE_SERVER_CLIENT_GRANT_REGRANTED,
        "revoked": AuditEventType.RESOURCE_SERVER_CLIENT_GRANT_REVOKED,
    }
    await audit_service.log_event(
        event_type=event_map[action],
        user_id=current_user.id,
        email=current_user.email,
        metadata=_grant_audit_metadata(grant, resource),
    )
    return grant


@router.delete("/{resource_server_id}/client-grants/{grant_id}", response_model=None)
@limiter.limit("120/hour")
async def revoke_client_grant(
    request: Request,
    resource_server_id: str,
    grant_id: str,
    reason: Optional[str] = Query(None),
    current_user: User = require_user_with_permission(MANAGE_PERMISSION),
    service: ResourceServerService = Depends(get_resource_server_service),
    audit_service: AuditService = Depends(get_audit_service),
) -> dict:
    """Soft-revoke a client grant (status=revoked tombstone, never deleted)."""
    try:
        grant, _ = await service.revoke_client_grant(
            resource_server_id, grant_id, actor_id=current_user.id, reason=reason
        )
        resource = await service.get_resource_server(resource_server_id)
    except Exception as exc:  # noqa: BLE001
        _raise_http(exc)
        raise
    await audit_service.log_event(
        event_type=AuditEventType.RESOURCE_SERVER_CLIENT_GRANT_REVOKED,
        user_id=current_user.id,
        email=current_user.email,
        metadata=_grant_audit_metadata(grant, resource),
        severity="warning",
    )
    return grant.model_dump(mode="json")


@router.delete("/{resource_server_id}/client-grants", response_model=None)
@limiter.limit("120/hour")
async def revoke_client_grant_by_client(
    request: Request,
    resource_server_id: str,
    client_id: str = Query(...),
    reason: Optional[str] = Query(None),
    current_user: User = require_user_with_permission(MANAGE_PERMISSION),
    service: ResourceServerService = Depends(get_resource_server_service),
    audit_service: AuditService = Depends(get_audit_service),
) -> dict:
    """Soft-revoke the grant identified by client_id (compat convenience)."""
    try:
        grants = await service.list_client_grants(resource_server_id)
        target = next((grant for grant in grants if grant.client_id == client_id), None)
        if target is None:
            raise ResourceServerNotFoundError(client_id)
        grant, _ = await service.revoke_client_grant(
            resource_server_id, target.grant_id, actor_id=current_user.id, reason=reason
        )
        resource = await service.get_resource_server(resource_server_id)
    except Exception as exc:  # noqa: BLE001
        _raise_http(exc)
        raise
    await audit_service.log_event(
        event_type=AuditEventType.RESOURCE_SERVER_CLIENT_GRANT_REVOKED,
        user_id=current_user.id,
        email=current_user.email,
        metadata=_grant_audit_metadata(grant, resource),
        severity="warning",
    )
    return grant.model_dump(mode="json")


# ---------------------------------------------------------------------------
# Introspection client link
# ---------------------------------------------------------------------------


@router.post("/{resource_server_id}/introspection-client", response_model=None)
@limiter.limit("120/hour")
async def link_introspection_client(
    request: Request,
    resource_server_id: str,
    payload: ResourceServerIntrospectionClientLink,
    current_user: User = require_user_with_permission(MANAGE_PERMISSION),
    service: ResourceServerService = Depends(get_resource_server_service),
    audit_service: AuditService = Depends(get_audit_service),
) -> dict:
    """Link an existing confidential client or create a dedicated one."""
    try:
        if payload.create_dedicated:
            resource, client, plaintext_secret = (
                await service.create_dedicated_introspection_client(
                    resource_server_id, name=payload.name, actor_id=current_user.id
                )
            )
            await audit_service.log_event(
                event_type=AuditEventType.RESOURCE_SERVER_INTROSPECTION_CLIENT_LINKED,
                user_id=current_user.id,
                email=current_user.email,
                metadata={
                    "resource_server_id": resource.resource_server_id,
                    "resource_uri": resource.resource_uri,
                    "introspection_client_id": client.client_id,
                },
            )
            body = resource.model_dump(mode="json")
            body["client_id"] = client.client_id
            body["client_secret"] = plaintext_secret
            return body
        if not payload.client_id:
            raise ValueError("client_id is required unless create_dedicated is true")
        resource = await service.link_introspection_client(
            resource_server_id, payload.client_id, updated_by=current_user.id
        )
    except Exception as exc:  # noqa: BLE001
        _raise_http(exc)
        raise
    await audit_service.log_event(
        event_type=AuditEventType.RESOURCE_SERVER_INTROSPECTION_CLIENT_LINKED,
        user_id=current_user.id,
        email=current_user.email,
        metadata={
            "resource_server_id": resource.resource_server_id,
            "resource_uri": resource.resource_uri,
            "introspection_client_id": resource.introspection_client_id,
        },
    )
    return resource.model_dump(mode="json")


@router.delete("/{resource_server_id}/introspection-client", response_model=ResourceServer)
async def unlink_introspection_client(
    resource_server_id: str,
    current_user: User = require_user_with_permission(MANAGE_PERMISSION),
    service: ResourceServerService = Depends(get_resource_server_service),
    audit_service: AuditService = Depends(get_audit_service),
) -> ResourceServer:
    """Unlink the introspection client (drops to documented JWKS-only mode)."""
    try:
        resource = await service.unlink_introspection_client(
            resource_server_id, updated_by=current_user.id
        )
    except Exception as exc:  # noqa: BLE001
        _raise_http(exc)
        raise
    await audit_service.log_event(
        event_type=AuditEventType.RESOURCE_SERVER_INTROSPECTION_CLIENT_UNLINKED,
        user_id=current_user.id,
        email=current_user.email,
        metadata={
            "resource_server_id": resource.resource_server_id,
            "resource_uri": resource.resource_uri,
            "introspection_client_id": None,
        },
    )
    return resource
