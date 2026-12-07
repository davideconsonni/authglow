"""Admin user administration endpoints."""

from datetime import datetime, timedelta
from typing import List, Optional, TypedDict

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request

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
    get_mfa_service,
    get_passkey_service,
    get_user_storage,
)
from authglow.api.dependencies import (
    PasswordHasher,
    get_email_verification_service,
    get_password_hasher,
    get_security_notification_service,
)
from authglow.core.config import get_settings
from authglow.core.datetime import utcnow
from authglow.core.json_types import JsonDict
from authglow.core.rate_limit import limiter
from authglow.models.admin import (
    AdminUserDetail,
    BulkUserOperation,
    PaginatedResponse,
    SetPasswordRequest,
    SuspendRequest,
    UserUpdate,
)
from authglow.models.audit_events import AuditEventType
from authglow.models.audit_metadata import (
    AdminActionMetadata,
    AdminPasswordResetMetadata,
    AdminRoleMetadata,
    AdminScopeMetadata,
    AdminUserMetadata,
)
from authglow.models.passkey import PasskeyResponse
from authglow.models.user import User, UserCreate, UserResponse
from authglow.services.audit import AuditService
from authglow.services.email_verification import EmailVerificationService
from authglow.services.mfa import MFAService
from authglow.services.oauth_consent import OAuth2ConsentService
from authglow.services.passkey import PasskeyService
from authglow.services.password import PasswordValidator, hash_password_async
from authglow.services.password_reset import PasswordResetService
from authglow.services.rbac import RBACService
from authglow.services.refresh_token import RefreshTokenService
from authglow.services.security_notifications import SecurityNotificationService

router = APIRouter(prefix="/api/admin")


@router.get("/users", response_model=None)
async def list_users_admin(
    search: Optional[str] = Query(None),
    is_active: Optional[bool] = Query(None),
    mfa_enabled: Optional[bool] = Query(None),
    email_verified: Optional[bool] = Query(None),
    scopes: Optional[str] = Query(None),
    created_after: Optional[datetime] = Query(None),
    created_before: Optional[datetime] = Query(None),
    last_login_after: Optional[datetime] = Query(None),
    last_login_before: Optional[datetime] = Query(None),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    sort: Optional[str] = Query(None),
    current_user: User = require_user_with_permission(["users.manage", "admin.read"]),
    storage: UserStorage = Depends(get_user_storage),
) -> PaginatedResponse:
    """List users with optional filters, pagination and sorting (admin only).

    Mirrors ``GET /api/admin/users/search`` but also supports a
    ``sort`` parameter (e.g. ``created_at:desc``). Sorting happens
    server-side over a fetch window so the returned page is
    globally ordered, not just page-ordered.
    """
    scope_list: Optional[list[str]] = None
    if scopes:
        scope_list = [s.strip() for s in scopes.split(",") if s.strip()]

    users, total = await storage.list_users(
        limit=500,
        offset=0,
        search=search,
        is_active=is_active,
        mfa_enabled=mfa_enabled,
        email_verified=email_verified,
        scopes=scope_list,
        created_after=created_after,
        created_before=created_before,
        last_login_after=last_login_after,
        last_login_before=last_login_before,
    )

    if sort:
        field, _, direction = sort.partition(":")
        if field == "created_at":
            users.sort(key=lambda u: u.created_at, reverse=(direction == "desc"))

    page = users[offset : offset + limit]
    items = [AdminUserDetail.from_user(user) for user in page]
    return PaginatedResponse(items=items, total=total, limit=limit, offset=offset)


@router.get("/users/search", response_model=None)
async def search_users(
    search: Optional[str] = Query(None),
    is_active: Optional[bool] = Query(None),
    mfa_enabled: Optional[bool] = Query(None),
    email_verified: Optional[bool] = Query(None),
    scopes: Optional[str] = Query(None),
    created_after: Optional[datetime] = Query(None),
    created_before: Optional[datetime] = Query(None),
    last_login_after: Optional[datetime] = Query(None),
    last_login_before: Optional[datetime] = Query(None),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    current_user: User = require_user_with_permission(["users.manage", "admin.read"]),
    storage: UserStorage = Depends(get_user_storage),
) -> PaginatedResponse:
    """Search and filter users with server-side pagination."""
    scope_list: Optional[list[str]] = None
    if scopes:
        scope_list = [s.strip() for s in scopes.split(",") if s.strip()]

    users, total = await storage.list_users(
        limit=limit,
        offset=offset,
        search=search,
        is_active=is_active,
        mfa_enabled=mfa_enabled,
        email_verified=email_verified,
        scopes=scope_list,
        created_after=created_after,
        created_before=created_before,
        last_login_after=last_login_after,
        last_login_before=last_login_before,
    )

    items = []
    for user in users:
        items.append(AdminUserDetail.from_user(user))

    return PaginatedResponse(items=items, total=total, limit=limit, offset=offset)


@router.get("/users/{user_id}", response_model=AdminUserDetail)
async def get_user_detail(
    user_id: str,
    current_user: User = require_user_with_permission(["users.manage", "admin.read"]),
    storage: UserStorage = Depends(get_user_storage),
) -> AdminUserDetail:
    """Get detailed user information."""
    user = await storage.get_user(user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    return AdminUserDetail.from_user(user)


@router.put("/users/{user_id}", response_model=UserResponse)
async def update_user(
    user_id: str,
    update_data: UserUpdate,
    current_user: User = require_user_with_permission("users.manage"),
    storage: UserStorage = Depends(get_user_storage),
    audit_service: AuditService = Depends(get_audit_service),
    verification_service: EmailVerificationService = Depends(get_email_verification_service),
) -> UserResponse:
    """Update user details."""
    user = await storage.get_user(user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    if update_data.is_active is False and user.is_bootstrap:
        raise HTTPException(
            status_code=400,
            detail="The bootstrap admin account cannot be deactivated",
        )

    if update_data.is_active is not None:
        user.is_active = update_data.is_active
    if update_data.email_verified is not None:
        user.email_verified = update_data.email_verified
    if update_data.scopes is not None:
        user.scopes = update_data.scopes
    if update_data.first_name is not None:
        user.first_name = update_data.first_name
    if update_data.last_name is not None:
        user.last_name = update_data.last_name
    if update_data.phone is not None and update_data.phone != user.phone:
        user.phone = update_data.phone
        # A changed phone number is unverified until proven via OTP.
        user.phone_verified = False
        user.phone_verified_at = None
    if update_data.avatar_url is not None:
        user.avatar_url = update_data.avatar_url

    email_changed = update_data.email is not None and update_data.email != user.email
    if email_changed:
        new_email = update_data.email
        assert new_email is not None  # narrowed by email_changed
        try:
            updated_user = await storage.update_email(user_id, new_email)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e

        if updated_user is None:
            raise HTTPException(status_code=404, detail="User not found")
        user = updated_user

        if not update_data.email_verified:
            token = await verification_service.create_verification_token(user)
            await verification_service.send_verification_email(user, token.verification_code)
    else:
        user = await storage.update_user(user)

    # Determine fields changed
    changed_fields = list(update_data.model_dump(exclude_none=True).keys())

    await audit_service.log_event(
        event_type=AuditEventType.ADMIN_USER_UPDATED,
        user_id=current_user.id,
        email=current_user.email,
        metadata=AdminUserMetadata(
            target_user_id=user_id,
            target_user_email_hash=user.email,
            admin_user_id=current_user.id,
            admin_user_email_hash=current_user.email,
            fields_changed=changed_fields,
            old_values_hash=None,
        ),
    )

    from authglow.services.admin_action import AdminActionService

    await AdminActionService().record_action(
        admin_user_id=current_user.id,
        admin_email=current_user.email,
        action_type="user_updated",
        target_user_id=user_id,
        target_user_email=user.email,
        details=update_data.model_dump(exclude_none=True),
    )

    from authglow.services.security_event import SecurityEventService

    if email_changed:
        await SecurityEventService().record_event(
            user_id=user_id,
            event_type="email_changed_by_admin",
            email=user.email,
            description="Email changed by admin",
            metadata={"admin_email": current_user.email, "new_email": update_data.email},
        )
    else:
        await SecurityEventService().record_event(
            user_id=user_id,
            event_type="user_updated_by_admin",
            email=user.email,
            description="User updated by admin",
            metadata={"admin_email": current_user.email, "fields_changed": changed_fields},
        )

    return UserResponse(**user.model_dump())


@router.post("/users/create", status_code=201, response_model=None)
async def create_user(
    body: UserCreate,
    current_user: User = require_user_with_permission("users.manage"),
    storage: UserStorage = Depends(get_user_storage),
    audit_service: AuditService = Depends(get_audit_service),
    password_hasher: PasswordHasher = Depends(get_password_hasher),
    verification_service: EmailVerificationService = Depends(get_email_verification_service),
) -> UserResponse:
    """Create a new user with a password (admin only)."""
    existing = await storage.get_user_by_email(body.email)
    if existing:
        raise HTTPException(status_code=400, detail="User with this email already exists")

    validator = PasswordValidator()
    is_valid, errors = validator.validate(body.password)
    if not is_valid:
        raise HTTPException(
            status_code=400,
            detail=f"Password does not meet requirements: {'; '.join(errors or [])}",
        )

    user = User(
        email=body.email,
        hashed_password=await password_hasher(body.password),
        first_name=body.first_name,
        last_name=body.last_name,
        phone=body.phone,
        avatar_url=body.avatar_url,
        scopes=body.scopes,
        is_invited=False,
        email_verified=body.email_verified,
    )

    try:
        user = await storage.create_user(user)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e

    if not body.email_verified:
        token = await verification_service.create_verification_token(user)
        await verification_service.send_verification_email(user, token.verification_code)

    # Optional RBAC role assignment at creation (D9 UX). Unknown role
    # names become a 400; each newly-assigned role is audited.
    if body.roles:
        try:
            assigned = await RBACService().assign_role_names_to_user(
                user_id=user.id, role_names=body.roles, actor_id=current_user.id
            )
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        for role_name in assigned:
            await audit_service.log_event(
                event_type=AuditEventType.ADMIN_ROLE_ASSIGNED,
                user_id=current_user.id,
                email=current_user.email,
                metadata=AdminRoleMetadata(
                    target_user_id=user.id,
                    target_user_email_hash=user.email,
                    admin_user_id=current_user.id,
                    admin_user_email_hash=current_user.email,
                    role=role_name,
                ),
            )

    await audit_service.log_event(
        event_type=AuditEventType.ADMIN_USER_CREATED,
        user_id=current_user.id,
        email=current_user.email,
        metadata=AdminUserMetadata(
            target_user_id=user.id,
            target_user_email_hash=user.email,
            admin_user_id=current_user.id,
            admin_user_email_hash=current_user.email,
            fields_changed=None,
            old_values_hash=None,
        ),
        severity="info",
    )

    from authglow.services.admin_action import AdminActionService
    from authglow.services.security_event import SecurityEventService

    await AdminActionService().record_action(
        admin_user_id=current_user.id,
        admin_email=current_user.email,
        action_type="user_created",
        target_user_id=user.id,
        target_user_email=user.email,
    )
    await SecurityEventService().record_event(
        user_id=user.id,
        event_type="user_created_by_admin",
        email=user.email,
        description="User created by admin",
        metadata={"admin_email": current_user.email},
    )

    return UserResponse(**user.model_dump())


@router.delete("/users/{user_id}", response_model=None)
@limiter.limit("60/minute")  # Max 20 user deletions per minute per IP
async def delete_user(
    request: Request,
    user_id: str,
    current_user: User = require_user_with_permission("users.manage"),
    storage: UserStorage = Depends(get_user_storage),
    audit_service: AuditService = Depends(get_audit_service),
    mfa_service: MFAService = Depends(get_mfa_service),
) -> dict:
    """Delete a user."""
    if user_id == current_user.id:
        raise HTTPException(status_code=400, detail="Cannot delete your own account")

    user = await storage.get_user(user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    if user.is_federated:
        raise HTTPException(
            status_code=400,
            detail="Federated accounts are managed externally and cannot be deleted from AuthGlow",
        )

    # Delete user and associated data
    await storage.delete_user(user_id)
    await mfa_service.delete_backup_codes(user_id)

    # Log action
    await audit_service.log_event(
        event_type=AuditEventType.ADMIN_USER_DELETED,
        user_id=current_user.id,
        email=current_user.email,
        metadata=AdminUserMetadata(
            target_user_id=user_id,
            target_user_email_hash=user.email,
            admin_user_id=current_user.id,
            admin_user_email_hash=current_user.email,
            fields_changed=None,
            old_values_hash=None,
        ),
        severity="warning",
    )

    from authglow.services.admin_action import AdminActionService
    from authglow.services.security_event import SecurityEventService

    await AdminActionService().record_action(
        admin_user_id=current_user.id,
        admin_email=current_user.email,
        action_type="user_deleted",
        target_user_id=user_id,
        target_user_email=user.email,
    )
    await SecurityEventService().record_event(
        user_id=user_id,
        event_type="user_deleted_by_admin",
        email=user.email,
        description="User deleted by admin",
        metadata={"admin_email": current_user.email},
    )

    return {"message": "User deleted successfully"}


@router.get("/users/{user_id}/passkeys", response_model=None)
async def get_user_passkey_count(
    user_id: str,
    current_user: User = require_user_with_permission(["users.manage", "admin.read"]),
    passkey_service: PasskeyService = Depends(get_passkey_service),
) -> dict:
    """Get passkey count for a user."""
    passkeys = await passkey_service.get_user_passkeys(user_id)
    return {"count": len(passkeys)}


@router.get("/users/{user_id}/passkeys/list", response_model=None)
async def get_user_passkeys_list(
    user_id: str,
    current_user: User = require_user_with_permission(["users.manage", "admin.read"]),
    passkey_service: PasskeyService = Depends(get_passkey_service),
) -> List[PasskeyResponse]:
    """Get full list of passkeys for a user."""
    passkeys = await passkey_service.get_user_passkeys(user_id)
    return [
        PasskeyResponse(
            credential_id=pk.credential_id,
            name=pk.name,
            created_at=pk.created_at,
            last_used_at=pk.last_used_at,
            device_type=pk.device_type,
            transports=pk.transports,
            backup_eligible=pk.backup_eligible,
            backup_state=pk.backup_state,
        )
        for pk in passkeys
    ]


@router.delete("/users/{user_id}/passkeys/{credential_id}", response_model=None)
@limiter.limit("60/minute")  # Max 30 passkey deletions per minute per IP
async def delete_user_passkey(
    request: Request,
    user_id: str,
    credential_id: str,
    current_user: User = require_user_with_permission("users.manage"),
    passkey_service: PasskeyService = Depends(get_passkey_service),
    audit_service: AuditService = Depends(get_audit_service),
    storage: UserStorage = Depends(get_user_storage),
) -> dict:
    """Delete a user's passkey (admin only)."""
    user = await storage.get_user(user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    success = await passkey_service.delete_passkey(user_id, credential_id)

    if not success:
        raise HTTPException(status_code=404, detail="Passkey not found")

    # Log action
    await audit_service.log_event(
        event_type="admin_deleted_passkey",
        user_id=current_user.id,
        email=current_user.email,
        metadata={
            "target_user_id": user_id,
            "target_user_email": user.email,
            "credential_id": credential_id,
        },
        severity="warning",
    )

    from authglow.services.admin_action import AdminActionService
    from authglow.services.security_event import SecurityEventService

    await AdminActionService().record_action(
        admin_user_id=current_user.id,
        admin_email=current_user.email,
        action_type="passkey_deleted",
        target_user_id=user_id,
        target_user_email=user.email,
        details={"credential_id": credential_id},
    )
    await SecurityEventService().record_event(
        user_id=user_id,
        event_type="passkey_removed_by_admin",
        email=user.email,
        description="Passkey removed by admin",
        metadata={"admin_email": current_user.email, "credential_id": credential_id},
    )

    return {"message": "Passkey deleted successfully"}


@router.post("/users/{user_id}/reset-mfa", response_model=None)
@limiter.limit("60/minute")  # Max 20 MFA resets per minute per IP
async def reset_user_mfa(
    request: Request,
    user_id: str,
    background_tasks: BackgroundTasks,
    current_user: User = require_user_with_permission("users.manage"),
    storage: UserStorage = Depends(get_user_storage),
    audit_service: AuditService = Depends(get_audit_service),
    mfa_service: MFAService = Depends(get_mfa_service),
    security_notifications: SecurityNotificationService = Depends(
        get_security_notification_service
    ),
) -> dict:
    """Reset MFA for a user."""
    user = await storage.get_user(user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    if user.is_federated:
        raise HTTPException(
            status_code=400,
            detail="MFA for federated accounts is managed by the identity provider",
        )

    # Reset MFA
    user.mfa_enabled = False
    user.mfa_secret = None
    user.mfa_verified = False
    await storage.update_user(user)
    await mfa_service.delete_backup_codes(user_id)

    # Log action
    await audit_service.log_event(
        event_type="mfa_reset_by_admin",
        user_id=current_user.id,
        email=current_user.email,
        metadata={"target_user_id": user_id, "target_user_email": user.email},
        severity="warning",
    )

    from authglow.services.admin_action import AdminActionService
    from authglow.services.security_event import SecurityEventService

    await AdminActionService().record_action(
        admin_user_id=current_user.id,
        admin_email=current_user.email,
        action_type="mfa_reset",
        target_user_id=user_id,
        target_user_email=user.email,
    )
    await SecurityEventService().record_event(
        user_id=user_id,
        event_type="mfa_reset_by_admin",
        email=user.email,
        description="MFA reset by admin",
        metadata={"admin_email": current_user.email},
    )

    # An admin-driven reset carries the same account-takeover risk as a
    # self-service disable â€” the user gets the same disabled-alert email.
    background_tasks.add_task(
        security_notifications.send_mfa_disabled_alert,
        user,
        ip_address=request.client.host if request.client else None,
    )

    return {"message": "MFA reset successfully"}


@router.post("/users/{user_id}/disable-mfa", response_model=None)
async def disable_user_mfa(
    request: Request,
    user_id: str,
    background_tasks: BackgroundTasks,
    current_user: User = require_user_with_permission("users.manage"),
    storage: UserStorage = Depends(get_user_storage),
    audit_service: AuditService = Depends(get_audit_service),
    mfa_service: MFAService = Depends(get_mfa_service),
    security_notifications: SecurityNotificationService = Depends(
        get_security_notification_service
    ),
) -> dict:
    """Disable MFA for a user without deleting backup codes."""
    user = await storage.get_user(user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    if not user.mfa_enabled:
        raise HTTPException(status_code=400, detail="MFA is not enabled for this user")

    if user.is_federated:
        raise HTTPException(
            status_code=400,
            detail="MFA for federated accounts is managed by the identity provider",
        )

    # Disable MFA (keep backup codes intact)
    user.mfa_enabled = False
    user.mfa_secret = None
    user.mfa_verified = False
    await storage.update_user(user)

    await audit_service.log_event(
        event_type="mfa_disabled_by_admin",
        user_id=current_user.id,
        email=current_user.email,
        metadata={"target_user_id": user_id, "target_user_email": user.email},
        severity="warning",
    )

    from authglow.services.admin_action import AdminActionService
    from authglow.services.security_event import SecurityEventService

    await AdminActionService().record_action(
        admin_user_id=current_user.id,
        admin_email=current_user.email,
        action_type="mfa_disabled",
        target_user_id=user_id,
        target_user_email=user.email,
    )
    await SecurityEventService().record_event(
        user_id=user_id,
        event_type="mfa_disabled_by_admin",
        email=user.email,
        description="MFA disabled by admin",
        metadata={"admin_email": current_user.email},
    )

    # The user must know their second factor was removed â€” same
    # disabled-alert email as the self-service flow.
    background_tasks.add_task(
        security_notifications.send_mfa_disabled_alert,
        user,
        ip_address=request.client.host if request.client else None,
    )

    return {"message": "MFA disabled successfully"}


@router.post("/users/{user_id}/regenerate-backup-codes", response_model=None)
async def regenerate_user_backup_codes(
    user_id: str,
    current_user: User = require_user_with_permission("users.manage"),
    storage: UserStorage = Depends(get_user_storage),
    audit_service: AuditService = Depends(get_audit_service),
    mfa_service: MFAService = Depends(get_mfa_service),
) -> dict:
    """Regenerate backup codes for a user."""
    user = await storage.get_user(user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    if user.is_federated:
        raise HTTPException(
            status_code=400,
            detail="MFA for federated accounts is managed by the identity provider",
        )

    # Generate new backup codes
    backup_codes = mfa_service.generate_backup_codes(10)

    # Save new backup codes (replaces old ones)
    await mfa_service.save_backup_codes(user_id, backup_codes)

    await audit_service.log_event(
        event_type="backup_codes_regenerated_by_admin",
        user_id=current_user.id,
        email=current_user.email,
        metadata={"target_user_id": user_id, "target_user_email": user.email},
        severity="warning",
    )

    from authglow.services.admin_action import AdminActionService
    from authglow.services.security_event import SecurityEventService

    await AdminActionService().record_action(
        admin_user_id=current_user.id,
        admin_email=current_user.email,
        action_type="backup_codes_regenerated",
        target_user_id=user_id,
        target_user_email=user.email,
    )
    await SecurityEventService().record_event(
        user_id=user_id,
        event_type="backup_codes_regenerated_by_admin",
        email=user.email,
        description="Backup codes regenerated by admin",
        metadata={"admin_email": current_user.email},
    )

    return {
        "message": "Backup codes regenerated successfully",
        "backup_codes": backup_codes,
    }


@router.post("/users/{user_id}/set-password", response_model=None)
@limiter.limit("60/minute")
async def set_user_password(
    request: Request,
    user_id: str,
    body: SetPasswordRequest,
    current_user: User = require_user_with_permission("users.manage"),
    storage: UserStorage = Depends(get_user_storage),
    audit_service: AuditService = Depends(get_audit_service),
) -> dict:
    """Set a new password for a user (admin only)."""
    user = await storage.get_user(user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    if user.is_federated:
        raise HTTPException(
            status_code=400,
            detail="Federated accounts are managed externally. This operation is not applicable.",
        )

    validator = PasswordValidator()
    is_valid, errors = validator.validate(body.password)
    if not is_valid:
        raise HTTPException(
            status_code=400,
            detail=f"Password does not meet requirements: {'; '.join(errors or [])}",
        )

    hashed = await hash_password_async(body.password)
    updated = await storage.set_password(user_id, hashed, require_change=body.require_change)
    if not updated:
        raise HTTPException(status_code=404, detail="User not found")

    await audit_service.log_event(
        event_type=AuditEventType.ADMIN_PASSWORD_RESET,
        user_id=current_user.id,
        email=current_user.email,
        metadata=AdminPasswordResetMetadata(
            target_user_id=user_id,
            target_user_email_hash=user.email,
            admin_user_id=current_user.id,
            admin_user_email_hash=current_user.email,
            require_change=body.require_change,
            temporary_password=False,
        ),
        severity="warning",
    )

    from authglow.services.admin_action import AdminActionService
    from authglow.services.security_event import SecurityEventService

    await AdminActionService().record_action(
        admin_user_id=current_user.id,
        admin_email=current_user.email,
        action_type="password_set",
        target_user_id=user_id,
        target_user_email=user.email,
        details={"require_change": body.require_change},
    )
    await SecurityEventService().record_event(
        user_id=user_id,
        event_type="password_changed_by_admin",
        email=user.email,
        description="Password set by admin",
        metadata={"admin_email": current_user.email},
    )

    return {"message": "Password set successfully"}


@router.post("/users/{user_id}/send-password-reset", response_model=None)
@limiter.limit("30/minute")
async def send_password_reset(
    request: Request,
    user_id: str,
    current_user: User = require_user_with_permission("users.manage"),
    storage: UserStorage = Depends(get_user_storage),
    audit_service: AuditService = Depends(get_audit_service),
) -> dict:
    """Send a password reset email to a user (admin only)."""
    user = await storage.get_user(user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    if user.is_federated:
        raise HTTPException(
            status_code=400,
            detail="Federated accounts are managed externally. This operation is not applicable.",
        )

    reset_service = PasswordResetService()
    _token, _plaintext, reset_code = await reset_service.create_reset_token(
        user_id=user.id,
        email=user.email,
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
    )

    from authglow.services.email.factory import get_email_service

    email_service = get_email_service()
    reset_page_url = f"{get_settings().frontend_base_url}/auth/reset-password"
    await email_service.send_template(
        to=[user.email],
        subject="Password Reset Request - AuthGlow",
        template_name="password_reset",
        context={
            "user_name": user.first_name or user.email.split("@")[0],
            "reset_page_url": reset_page_url,
            "reset_code": reset_code,
            "company_name": get_settings().company_name,
            "expires_in_minutes": 30,
        },
    )

    await audit_service.log_event(
        event_type="password_reset_sent_by_admin",
        user_id=current_user.id,
        email=current_user.email,
        metadata={
            "target_user_id": user_id,
            "target_user_email": user.email,
        },
        severity="warning",
    )

    from authglow.services.admin_action import AdminActionService
    from authglow.services.security_event import SecurityEventService

    await AdminActionService().record_action(
        admin_user_id=current_user.id,
        admin_email=current_user.email,
        action_type="password_reset_sent",
        target_user_id=user_id,
        target_user_email=user.email,
    )
    await SecurityEventService().record_event(
        user_id=user_id,
        event_type="password_reset_sent_by_admin",
        email=user.email,
        description="Password reset email sent by admin",
        metadata={"admin_email": current_user.email},
    )

    return {"message": "Password reset email sent"}


@router.post("/users/{user_id}/expire-password", response_model=None)
@limiter.limit("60/minute")
async def expire_user_password(
    request: Request,
    user_id: str,
    current_user: User = require_user_with_permission("users.manage"),
    storage: UserStorage = Depends(get_user_storage),
    audit_service: AuditService = Depends(get_audit_service),
) -> dict:
    """Force a user's password to expire (admin only)."""
    user = await storage.get_user(user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    if user.is_federated:
        raise HTTPException(
            status_code=400,
            detail="Federated accounts are managed externally. This operation is not applicable.",
        )

    user.password_expired = True
    await storage.update_user(user)

    await audit_service.log_event(
        event_type="password_expired_by_admin",
        user_id=current_user.id,
        email=current_user.email,
        metadata={"target_user_id": user_id, "target_user_email": user.email},
        severity="warning",
    )

    from authglow.services.admin_action import AdminActionService
    from authglow.services.security_event import SecurityEventService

    await AdminActionService().record_action(
        admin_user_id=current_user.id,
        admin_email=current_user.email,
        action_type="password_expired",
        target_user_id=user_id,
        target_user_email=user.email,
    )
    await SecurityEventService().record_event(
        user_id=user_id,
        event_type="password_expired_by_admin",
        email=user.email,
        description="Password expired by admin",
        metadata={"admin_email": current_user.email},
    )

    return {"message": "Password expired successfully"}


@router.post("/users/{user_id}/unlock", response_model=None)
@limiter.limit("60/minute")
async def unlock_user_account(
    request: Request,
    user_id: str,
    current_user: User = require_user_with_permission("users.manage"),
    storage: UserStorage = Depends(get_user_storage),
    audit_service: AuditService = Depends(get_audit_service),
) -> dict:
    """Unlock a user's account (admin only)."""
    user = await storage.get_user(user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    await storage.reset_failed_login_attempts(user_id)

    await audit_service.log_event(
        event_type="account_unlocked_by_admin",
        user_id=current_user.id,
        email=current_user.email,
        metadata={"target_user_id": user_id, "target_user_email": user.email},
        severity="warning",
    )

    from authglow.services.admin_action import AdminActionService
    from authglow.services.security_event import SecurityEventService

    await AdminActionService().record_action(
        admin_user_id=current_user.id,
        admin_email=current_user.email,
        action_type="account_unlocked",
        target_user_id=user_id,
        target_user_email=user.email,
    )
    await SecurityEventService().record_event(
        user_id=user_id,
        event_type="account_unlocked_by_admin",
        email=user.email,
        description="Account unlocked by admin",
        metadata={"admin_email": current_user.email},
    )

    return {"message": "Account unlocked successfully"}


@router.post("/users/{user_id}/reset-failed-attempts", response_model=None)
@limiter.limit("60/minute")
async def reset_failed_attempts(
    request: Request,
    user_id: str,
    current_user: User = require_user_with_permission("users.manage"),
    storage: UserStorage = Depends(get_user_storage),
    audit_service: AuditService = Depends(get_audit_service),
) -> dict:
    """Reset failed login attempts for a user without unlocking (admin only)."""
    user = await storage.get_user(user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    await storage.clear_failed_login_attempts(user_id)

    await audit_service.log_event(
        event_type="failed_attempts_reset_by_admin",
        user_id=current_user.id,
        email=current_user.email,
        metadata={"target_user_id": user_id, "target_user_email": user.email},
        severity="info",
    )

    from authglow.services.admin_action import AdminActionService
    from authglow.services.security_event import SecurityEventService

    await AdminActionService().record_action(
        admin_user_id=current_user.id,
        admin_email=current_user.email,
        action_type="failed_attempts_reset",
        target_user_id=user_id,
        target_user_email=user.email,
    )
    await SecurityEventService().record_event(
        user_id=user_id,
        event_type="failed_attempts_reset_by_admin",
        email=user.email,
        description="Failed login attempts reset by admin",
        metadata={"admin_email": current_user.email},
    )

    return {"message": "Failed attempts reset successfully"}


class _BulkResults(TypedDict):
    success: int
    failed: int
    errors: list[str]


@router.post("/users/bulk", response_model=dict)
@limiter.limit("30/minute")  # Max 10 bulk operations per minute per IP
async def bulk_user_operation(
    request: Request,
    operation: BulkUserOperation,
    current_user: User = require_user_with_permission("users.manage"),
    storage: UserStorage = Depends(get_user_storage),
    audit_service: AuditService = Depends(get_audit_service),
) -> _BulkResults:
    """Perform bulk operations on users."""

    results: _BulkResults = {"success": 0, "failed": 0, "errors": []}

    from authglow.services.admin_action import AdminActionService
    from authglow.services.security_event import SecurityEventService

    _BULK_SECURITY_EVENTS = {
        "activate": "user_activated_by_admin",
        "deactivate": "user_deactivated_by_admin",
        "assign_scope": "scope_assigned_by_admin",
        "remove_scope": "scope_removed_by_admin",
        "delete": "user_deleted_by_admin",
    }
    _BULK_ADMIN_ACTIONS = {
        "activate": "user_activated",
        "deactivate": "user_deactivated",
        "assign_scope": "scope_assigned",
        "remove_scope": "scope_removed",
        "delete": "user_deleted",
    }

    async def _record_bulk_user_event(
        target_user: User, action_details: Optional[JsonDict] = None
    ) -> None:
        await AdminActionService().record_action(
            admin_user_id=current_user.id,
            admin_email=current_user.email,
            action_type=_BULK_ADMIN_ACTIONS[operation.operation],
            target_user_id=target_user.id,
            target_user_email=target_user.email,
            details=action_details,
        )
        await SecurityEventService().record_event(
            user_id=target_user.id,
            event_type=_BULK_SECURITY_EVENTS[operation.operation],
            email=target_user.email,
            description=f"Bulk {operation.operation} by admin",
            metadata={
                "admin_email": current_user.email,
                **(action_details or {}),
            },
        )

    for user_id in operation.user_ids:
        try:
            user = await storage.get_user(user_id)
            if not user:
                results["failed"] += 1
                results["errors"].append(f"User {user_id} not found")
                continue

            if operation.operation == "activate":
                user.is_active = True
            elif operation.operation == "deactivate":
                if user_id == current_user.id:
                    results["failed"] += 1
                    results["errors"].append("Cannot deactivate your own account")
                    continue
                if user.is_bootstrap:
                    results["failed"] += 1
                    results["errors"].append(f"Bootstrap admin {user.email} cannot be deactivated")
                    continue
                if user.is_federated:
                    results["failed"] += 1
                    results["errors"].append(
                        f"Federated user {user.email}: deactivation is managed externally"
                    )
                    continue
                user.is_active = False
            elif operation.operation == "assign_scope":
                if operation.scope and operation.scope not in user.scopes:
                    user.scopes.append(operation.scope)
            elif operation.operation == "remove_scope":
                if operation.scope and operation.scope in user.scopes:
                    user.scopes.remove(operation.scope)
            elif operation.operation == "delete":
                if user_id == current_user.id:
                    results["failed"] += 1
                    results["errors"].append("Cannot delete your own account")
                    continue
                if user.is_federated:
                    results["failed"] += 1
                    results["errors"].append(
                        f"Federated user {user.email}: cannot be deleted from AuthGlow"
                    )
                    continue
                await storage.delete_user(user_id)
                await _record_bulk_user_event(user)
                results["success"] += 1
                continue

            await storage.update_user(user)
            scope_details = {"scope": operation.scope} if operation.scope else None
            await _record_bulk_user_event(user, action_details=scope_details)
            results["success"] += 1

        except Exception as e:
            results["failed"] += 1
            results["errors"].append(f"Error processing {user_id}: {e!s}")

    # Log action
    if operation.operation in ("assign_scope", "remove_scope"):
        event_type = (
            AuditEventType.ADMIN_SCOPE_ASSIGNED
            if operation.operation == "assign_scope"
            else AuditEventType.ADMIN_SCOPE_REMOVED
        )
        _last_user = locals().get("user")
        await audit_service.log_event(
            event_type=event_type,
            user_id=current_user.id,
            email=current_user.email,
            metadata=AdminScopeMetadata(
                target_user_id=user_id,
                target_user_email_hash=_last_user.email
                if isinstance(_last_user, User)
                else "unknown",
                admin_user_id=current_user.id,
                admin_user_email_hash=current_user.email,
                scopes=[operation.scope] if operation.scope else [],
            ),
        )
    else:
        _last_user = locals().get("user")
        await audit_service.log_event(
            event_type=AuditEventType.ADMIN_USER_UPDATED,
            user_id=current_user.id,
            email=current_user.email,
            metadata=AdminActionMetadata(
                target_user_id=user_id,
                target_user_email_hash=_last_user.email
                if isinstance(_last_user, User)
                else "unknown",
                admin_user_id=current_user.id,
                admin_user_email_hash=current_user.email,
            ),
        )

    return results


@router.get("/users/{user_id}/login-history", response_model=None)
async def get_user_login_history(
    user_id: str,
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    current_user: User = require_user_with_permission(["users.manage", "admin.read"]),
    storage: UserStorage = Depends(get_user_storage),
) -> PaginatedResponse:
    """Get login history for a specific user."""
    user = await storage.get_user(user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    from authglow.services.login_history import LoginHistoryService

    login_svc = LoginHistoryService()
    items, total = await login_svc.get_login_history(user_id, limit=limit, offset=offset)

    return PaginatedResponse(items=items, total=total, limit=limit, offset=offset)


@router.get("/users/{user_id}/security-events", response_model=None)
async def get_user_security_events(
    user_id: str,
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    current_user: User = require_user_with_permission(["users.manage", "admin.read"]),
    storage: UserStorage = Depends(get_user_storage),
) -> PaginatedResponse:
    """Get security events for a specific user."""
    user = await storage.get_user(user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    from authglow.services.security_event import SecurityEventService

    event_svc = SecurityEventService()
    items, total = await event_svc.get_security_events(user_id, limit=limit, offset=offset)

    return PaginatedResponse(items=items, total=total, limit=limit, offset=offset)


@router.get("/users/{user_id}/oauth-consents", response_model=None)
async def get_user_oauth_consents(
    user_id: str,
    current_user: User = require_user_with_permission(["users.manage", "admin.read"]),
    storage: UserStorage = Depends(get_user_storage),
) -> List[JsonDict]:
    """Get OAuth2 consents for a specific user."""
    user = await storage.get_user(user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    consent_svc = OAuth2ConsentService()
    consents = await consent_svc.list_user_consents(user_id)

    result = []

    from authglow.services.oauth_client import OAuth2ClientStorage

    client_storage = OAuth2ClientStorage()

    for c in consents:
        client = await client_storage.get_client(c.client_id)
        result.append(
            {
                "consent_id": c.consent_id,
                "client_id": c.client_id,
                "client_name": client.client_name if client else c.client_id,
                "scopes": c.scopes,
                "granted_at": c.granted_at.isoformat(),
                "expires_at": c.expires_at.isoformat() if c.expires_at else None,
                "revoked": c.revoked,
                "revoked_at": c.revoked_at.isoformat() if c.revoked_at else None,
            }
        )

    return result


@router.get("/users/{user_id}/export", response_model=None)
async def export_user_data(
    user_id: str,
    current_user: User = require_user_with_permission(["users.manage", "admin.read"]),
    storage: UserStorage = Depends(get_user_storage),
) -> dict:
    """Export all data for a specific user as JSON."""
    user = await storage.get_user(user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    from authglow.core.config import get_settings as _get_settings
    from authglow.services.admin_action import AdminActionService
    from authglow.services.login_history import LoginHistoryService
    from authglow.services.oauth_client import OAuth2ClientStorage
    from authglow.services.passkey import PasskeyService
    from authglow.services.security_event import SecurityEventService

    login_history, lh_total = await LoginHistoryService().get_login_history(user_id, limit=500)
    security_events, se_total = await SecurityEventService().get_security_events(user_id, limit=500)
    admin_actions, aa_total = await AdminActionService().get_admin_actions(user_id, limit=500)

    page_tokens, sessions_total = await RefreshTokenService().list_all_tokens(
        active_only=False, limit=500, user_id=user_id
    )

    settings = _get_settings()
    passkey_svc = PasskeyService(
        rp_id=settings.passkey_rp_id,
        rp_name=settings.passkey_rp_name,
        origin=settings.passkey_origin,
    )
    passkeys = [
        {
            "credential_id": pk.credential_id,
            "name": pk.name,
            "device_type": pk.device_type,
            "created_at": pk.created_at.isoformat(),
            "last_used_at": pk.last_used_at.isoformat() if pk.last_used_at else None,
        }
        for pk in await passkey_svc.get_user_passkeys(user_id)
    ]

    consent_svc = OAuth2ConsentService()
    client_storage = OAuth2ClientStorage()
    consents = []
    for c in await consent_svc.list_user_consents(user_id):
        client = await client_storage.get_client(c.client_id)
        consents.append(
            {
                "consent_id": c.consent_id,
                "client_id": c.client_id,
                "client_name": client.client_name if client else c.client_id,
                "scopes": c.scopes,
                "granted_at": c.granted_at.isoformat(),
                "revoked": c.revoked,
            }
        )

    return {
        "exported_at": utcnow().isoformat(),
        "user": user.model_dump(mode="json"),
        "login_history": {"items": login_history, "total": lh_total},
        "security_events": {"items": security_events, "total": se_total},
        "admin_actions": {"items": admin_actions, "total": aa_total},
        "sessions": {
            "items": [
                {
                    "id": rt.token_id,
                    "client": rt.client_id,
                    "scopes": rt.scopes,
                    "created_at": rt.created_at.isoformat(),
                    "last_used_at": rt.used_at.isoformat() if rt.used_at else None,
                    "ip_address": rt.issued_ip,
                    "revoked": rt.revoked,
                }
                for rt in page_tokens
            ],
            "total": sessions_total,
        },
        "passkeys": passkeys,
        "oauth_consents": consents,
    }


@router.get("/users/{user_id}/admin-actions", response_model=None)
async def get_user_admin_actions(
    user_id: str,
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    current_user: User = require_user_with_permission(["users.manage", "admin.read"]),
    storage: UserStorage = Depends(get_user_storage),
) -> PaginatedResponse:
    """Get admin actions for a specific user."""
    user = await storage.get_user(user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    from authglow.services.admin_action import AdminActionService

    svc = AdminActionService()
    items, total = await svc.get_admin_actions(user_id, limit=limit, offset=offset)

    return PaginatedResponse(items=items, total=total, limit=limit, offset=offset)


@router.post("/users/{user_id}/suspend", response_model=None)
async def suspend_user(
    user_id: str,
    body: SuspendRequest,
    current_user: User = require_user_with_permission("users.manage"),
    storage: UserStorage = Depends(get_user_storage),
    audit_service: AuditService = Depends(get_audit_service),
) -> dict:
    """Temporarily suspend a user's account."""
    user = await storage.get_user(user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    suspended_until = utcnow() + timedelta(hours=body.duration_hours)
    user.suspended_until = suspended_until
    await storage.update_user(user)

    await audit_service.log_event(
        event_type=AuditEventType.ADMIN_USER_UPDATED,
        user_id=current_user.id,
        email=current_user.email,
        metadata=AdminUserMetadata(
            target_user_id=user_id,
            target_user_email_hash=user.email,
            admin_user_id=current_user.id,
            admin_user_email_hash=current_user.email,
            fields_changed=["suspended_until"],
            old_values_hash=None,
        ),
        severity="warning",
    )

    from authglow.services.admin_action import AdminActionService
    from authglow.services.security_event import SecurityEventService

    await AdminActionService().record_action(
        admin_user_id=current_user.id,
        admin_email=current_user.email,
        action_type="user_suspended",
        target_user_id=user_id,
        target_user_email=user.email,
        details={
            "duration_hours": body.duration_hours,
            "suspended_until": suspended_until.isoformat(),
        },
    )
    await SecurityEventService().record_event(
        user_id=user_id,
        event_type="account_suspended_by_admin",
        email=user.email,
        description="Account suspended by admin",
        metadata={
            "admin_email": current_user.email,
            "duration_hours": body.duration_hours,
            "suspended_until": suspended_until.isoformat(),
        },
    )

    return {
        "message": "User suspended successfully",
        "suspended_until": suspended_until.isoformat(),
    }


@router.post("/users/{user_id}/unsuspend", response_model=None)
async def unsuspend_user(
    user_id: str,
    current_user: User = require_user_with_permission("users.manage"),
    storage: UserStorage = Depends(get_user_storage),
    audit_service: AuditService = Depends(get_audit_service),
) -> dict:
    """Remove temporary suspension from a user's account."""
    user = await storage.get_user(user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    if not user.suspended_until:
        raise HTTPException(status_code=400, detail="User is not suspended")

    user.suspended_until = None
    await storage.update_user(user)

    await audit_service.log_event(
        event_type=AuditEventType.ADMIN_USER_UPDATED,
        user_id=current_user.id,
        email=current_user.email,
        metadata=AdminUserMetadata(
            target_user_id=user_id,
            target_user_email_hash=user.email,
            admin_user_id=current_user.id,
            admin_user_email_hash=current_user.email,
            fields_changed=["suspended_until"],
            old_values_hash=None,
        ),
        severity="info",
    )

    from authglow.services.admin_action import AdminActionService
    from authglow.services.security_event import SecurityEventService

    await AdminActionService().record_action(
        admin_user_id=current_user.id,
        admin_email=current_user.email,
        action_type="user_unsuspended",
        target_user_id=user_id,
        target_user_email=user.email,
    )
    await SecurityEventService().record_event(
        user_id=user_id,
        event_type="account_unsuspended_by_admin",
        email=user.email,
        description="Account suspension removed by admin",
        metadata={"admin_email": current_user.email},
    )

    return {"message": "User unsuspended successfully"}
