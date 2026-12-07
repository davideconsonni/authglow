"""Admin session and refresh-token administration endpoints."""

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
    UserStorage,
    get_audit_service,
    get_refresh_token_service,
    get_user_storage,
)
from authglow.models.admin import (
    PaginatedResponse,
)
from authglow.models.audit_events import AuditEventType
from authglow.models.audit_metadata import (
    AdminTokenRevokedMetadata,
)
from authglow.models.user import User
from authglow.services.audit import AuditService
from authglow.services.refresh_token import RefreshTokenService

router = APIRouter(prefix="/api/admin")


@router.get("/sessions", response_model=None)
async def get_active_sessions(
    email: Optional[str] = Query(None),
    type: str = Query("all"),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    current_user: User = require_user_with_permission(["sessions.manage", "admin.read"]),
    refresh_token_service: RefreshTokenService = Depends(get_refresh_token_service),
    user_storage: UserStorage = Depends(get_user_storage),
) -> dict:
    """Get all active sessions and refresh tokens with pagination."""
    user_id = None
    if email:
        found_user = await user_storage.get_user_by_email(email)
        if not found_user:
            return {
                "sessions": [],
                "total_sessions": 0,
                "total_refresh_tokens": 0,
                "unique_users": 0,
                "limit": limit,
                "offset": offset,
            }
        user_id = found_user.id

    page_tokens, total_matching = await refresh_token_service.list_all_tokens(
        active_only=True, limit=limit, offset=offset, user_id=user_id
    )

    sessions_list = []
    unique_users = set()

    for rt in page_tokens:
        user = await user_storage.get_user(rt.user_id)
        if not user:
            continue

        unique_users.add(rt.user_id)
        sessions_list.append(
            {
                "id": rt.token_id,
                "type": "refresh",
                "user_email": user.email,
                "client": rt.client_id,
                "created_at": rt.created_at.isoformat(),
                "expires_at": rt.expires_at.isoformat() if rt.expires_at else None,
                "last_used_at": rt.used_at.isoformat() if rt.used_at else None,
                "ip_address": rt.issued_ip,
                "scopes": rt.scopes,
            }
        )

    return {
        "sessions": sessions_list,
        "total_sessions": total_matching,
        "total_refresh_tokens": total_matching,
        "unique_users": len(unique_users),
        "limit": limit,
        "offset": offset,
    }


@router.post("/tokens/refresh/{token_id}/revoke", response_model=None)
async def revoke_refresh_token_admin(
    token_id: str,
    current_user: User = require_user_with_permission("sessions.manage"),
    audit_service: AuditService = Depends(get_audit_service),
    refresh_token_service: RefreshTokenService = Depends(get_refresh_token_service),
    user_storage: UserStorage = Depends(get_user_storage),
) -> dict:
    """Revoke a refresh token (admin)."""
    rt = await refresh_token_service.get_refresh_token_by_id(token_id)
    if not rt:
        raise HTTPException(status_code=404, detail="Token not found")

    success = await refresh_token_service.revoke_token_by_id(token_id, reason="Revoked by admin")

    if success:
        await audit_service.log_event(
            event_type=AuditEventType.ADMIN_TOKEN_REVOKED,
            user_id=current_user.id,
            email=current_user.email,
            metadata=AdminTokenRevokedMetadata(
                token_id=token_id,
                token_type="refresh_token",
                target_user_id=rt.user_id,
                target_user_email_hash=rt.user_id,  # We don't have email here easily
                admin_user_id=current_user.id,
                admin_user_email_hash=current_user.email,
            ),
            severity="warning",
        )

        from authglow.services.admin_action import AdminActionService
        from authglow.services.security_event import SecurityEventService

        target_user = await user_storage.get_user(rt.user_id)
        await AdminActionService().record_action(
            admin_user_id=current_user.id,
            admin_email=current_user.email,
            action_type="session_revoked",
            target_user_id=rt.user_id,
            target_user_email=target_user.email if target_user else None,
            details={"token_id": token_id, "client_id": rt.client_id},
        )
        await SecurityEventService().record_event(
            user_id=rt.user_id,
            event_type="session_revoked_by_admin",
            email=target_user.email if target_user else None,
            description="Session revoked by admin",
            metadata={
                "admin_email": current_user.email,
                "token_id": token_id,
                "client_id": rt.client_id,
            },
        )

    return {"message": "Token revoked successfully"}


@router.get("/users/{user_id}/sessions", response_model=None)
async def get_user_sessions(
    user_id: str,
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    current_user: User = require_user_with_permission(["users.manage", "admin.read"]),
    refresh_token_service: RefreshTokenService = Depends(get_refresh_token_service),
) -> PaginatedResponse:
    """Get active sessions for a specific user."""
    page_tokens, total = await refresh_token_service.list_all_tokens(
        active_only=True, limit=limit, offset=offset, user_id=user_id
    )

    items = []
    for rt in page_tokens:
        items.append(
            {
                "id": rt.token_id,
                "client_id": rt.client_id,
                "scopes": rt.scopes,
                "created_at": rt.created_at.isoformat(),
                "expires_at": rt.expires_at.isoformat() if rt.expires_at else None,
                "last_used_at": rt.used_at.isoformat() if rt.used_at else None,
                "ip_address": rt.issued_ip,
            }
        )

    return PaginatedResponse(items=items, total=total, limit=limit, offset=offset)


@router.post("/users/{user_id}/sessions/revoke-all", response_model=None)
async def revoke_all_user_sessions(
    user_id: str,
    current_user: User = require_user_with_permission("users.manage"),
    audit_service: AuditService = Depends(get_audit_service),
    refresh_token_service: RefreshTokenService = Depends(get_refresh_token_service),
    user_storage: UserStorage = Depends(get_user_storage),
) -> dict:
    """Revoke all sessions for a specific user."""
    target_user = await user_storage.get_user(user_id)
    if not target_user:
        raise HTTPException(status_code=404, detail="User not found")

    revoked_count = await refresh_token_service.revoke_user_tokens(user_id)

    await audit_service.log_event(
        event_type="all_user_sessions_revoked_by_admin",
        user_id=current_user.id,
        email=current_user.email,
        metadata={
            "target_user_id": user_id,
            "target_email": target_user.email,
            "revoked_count": revoked_count,
        },
        severity="warning",
    )

    from authglow.services.admin_action import AdminActionService
    from authglow.services.security_event import SecurityEventService

    await AdminActionService().record_action(
        admin_user_id=current_user.id,
        admin_email=current_user.email,
        action_type="all_sessions_revoked",
        target_user_id=user_id,
        target_user_email=target_user.email,
        details={"revoked_count": revoked_count},
    )
    await SecurityEventService().record_event(
        user_id=user_id,
        event_type="all_sessions_revoked_by_admin",
        email=target_user.email,
        description="All sessions revoked by admin",
        metadata={"admin_email": current_user.email, "revoked_count": revoked_count},
    )

    return {"message": f"Revoked {revoked_count} session(s)", "revoked_count": revoked_count}


@router.post("/sessions/cleanup", response_model=None)
async def cleanup_expired_sessions(
    current_user: User = require_user_with_permission("sessions.manage"),
    refresh_token_service: RefreshTokenService = Depends(get_refresh_token_service),
) -> dict:
    """Clean up expired sessions and tokens."""
    deleted = await refresh_token_service.cleanup_expired_tokens()

    return {"deleted": deleted, "message": f"Cleaned up {deleted} expired tokens"}
