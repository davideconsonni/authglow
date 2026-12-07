"""Admin device authorization administration endpoints."""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from authglow.api.admin_helpers import (
    require_administrator as require_administrator,
)
from authglow.api.admin_helpers import (
    require_user_with_permission,
)
from authglow.api.admin_helpers import (
    user_has_admin_role as user_has_admin_role,
)
from authglow.api.admin_helpers import (
    user_has_any_permission as user_has_any_permission,
)
from authglow.api.admin_helpers import (
    user_has_permission as user_has_permission,
)
from authglow.api.admin_services import (
    get_audit_service,
)
from authglow.models.user import User
from authglow.services.audit import AuditService

router = APIRouter(prefix="/api/admin")


@router.get("/device-authorizations", response_model=None)
async def list_device_authorizations(
    status: Optional[str] = Query(None),
    current_user: User = require_user_with_permission(["sessions.manage", "admin.read"]),
) -> dict:
    """List all device authorizations, optionally filtered by status."""
    from authglow.services.device_auth import DeviceAuthorizationService

    service = DeviceAuthorizationService()
    auths = await service.list_all(status_filter=status)

    return {
        "device_authorizations": [
            {
                "device_code": a.device_code,
                "user_code": a.user_code,
                "client_id": a.client_id,
                "scope": a.scope,
                "status": a.status,
                "user_id": a.user_id,
                "created_at": a.created_at.isoformat(),
                "expires_at": a.expires_at.isoformat(),
                "authorized_at": a.authorized_at.isoformat() if a.authorized_at else None,
            }
            for a in auths
        ],
        "total": len(auths),
    }


@router.post("/device-authorizations/{device_code}/revoke", response_model=None)
async def revoke_device_authorization(
    device_code: str,
    request: Request,
    current_user: User = require_user_with_permission("sessions.manage"),
    audit_service: AuditService = Depends(get_audit_service),
) -> dict:
    """Revoke a device authorization (admin)."""
    from authglow.services.device_auth import DeviceAuthorizationService

    service = DeviceAuthorizationService()
    success = await service.revoke(device_code)

    if not success:
        raise HTTPException(
            status_code=404, detail="Device authorization not found or already finalized"
        )

    await audit_service.log_event(
        event_type="device_authorization_revoked",
        user_id=current_user.id,
        email=current_user.email,
        metadata={"device_code": device_code},
        severity="warning",
    )

    return {"message": "Device authorization revoked"}
