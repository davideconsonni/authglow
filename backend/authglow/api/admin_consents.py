"""Admin oauth consent administration endpoints."""

import inspect
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query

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
from authglow.models.admin import (
    PaginatedResponse,
)
from authglow.core.config import get_settings
from authglow.models.audit_events import AuditEventType
from authglow.models.user import User
from authglow.services.audit import AuditService
from authglow.services.oauth_consent import (
    OAuth2ConsentService,
    nonempty_str,
    resolve_resource_server_display,
)

router = APIRouter(prefix="/api/admin")


async def _safe_get_consent(consent_service: object, consent_id: str) -> object | None:
    """Fetch a consent for audit enrichment without breaking test doubles."""
    getter = getattr(consent_service, "get_consent", None)
    if getter is None:
        return None
    try:
        value = getter(consent_id)
        if inspect.isawaitable(value):
            value = await value
        return value
    except Exception:
        return None


@router.get("/oauth-consents", response_model=None)
async def get_oauth_consents_admin(
    email: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    resource_server_id: Optional[str] = None,
    resource_uri: Optional[str] = None,
    resource: Optional[str] = None,
    current_user: User = require_user_with_permission(["sessions.manage", "admin.read"]),
) -> PaginatedResponse:
    """Get all OAuth2 consents with pagination."""
    consent_service = OAuth2ConsentService()
    items, total = await consent_service.list_all_for_admin(
        limit=limit,
        offset=offset,
        email=email if isinstance(email, str) else None,
        resource_server_id=nonempty_str(resource_server_id),
        resource_uri=nonempty_str(resource_uri),
        resource=nonempty_str(resource),
    )
    return PaginatedResponse(items=items, total=total, limit=limit, offset=offset)


@router.post("/oauth-consents/{consent_id}/revoke", response_model=None)
async def revoke_consent_admin(
    consent_id: str,
    current_user: User = require_user_with_permission("sessions.manage"),
    audit_service: AuditService = Depends(get_audit_service),
) -> dict:
    """Revoke an OAuth2 consent (admin)."""
    consent_service = OAuth2ConsentService()

    success = await consent_service.revoke_consent(consent_id)

    if not success:
        raise HTTPException(status_code=404, detail="Consent not found")

    metadata: dict = {
        "consent_id": consent_id,
        "revoked_by": current_user.id,
    }
    consent = await _safe_get_consent(consent_service, consent_id)
    if consent is not None:
        client_id = nonempty_str(getattr(consent, "client_id", None))
        if client_id is not None:
            metadata["client_id"] = client_id
        target_user_id = nonempty_str(getattr(consent, "user_id", None))
        if target_user_id is not None:
            metadata["target_user_id"] = target_user_id
        resource_server_id = nonempty_str(getattr(consent, "resource_server_id", None))
        if resource_server_id is not None:
            snapshot_uri = nonempty_str(getattr(consent, "resource_uri", None))
            server_name, resolved_uri = await resolve_resource_server_display(
                get_settings(), resource_server_id, snapshot_uri
            )
            metadata["resource_server_id"] = resource_server_id
            if server_name is not None:
                metadata["resource_server_name"] = server_name
                metadata["resource_name"] = server_name
            resource_uri = resolved_uri or snapshot_uri
            if resource_uri is not None:
                metadata["resource_uri"] = resource_uri

    await audit_service.log_event(
        event_type=AuditEventType.ADMIN_CONSENT_REVOKED,
        user_id=current_user.id,
        email=current_user.email,
        metadata=metadata,
        severity="warning",
    )

    return {"message": "Consent revoked successfully"}
