"""User account endpoints extracted from ``api/auth.py`` (CLEAN-07).

``api/auth.py`` mounts these handlers with ``router.add_api_route(...)`` so
``auth.router`` stays the flat public aggregator.
"""

import secrets

import structlog
from fastapi import Depends, HTTPException, Request, status

from authglow.api.dependencies import (
    get_email_verification_service,
    get_password_reset_service,
    get_settings_dep,
)
from authglow.api.oauth_shared import (
    UserStorage,
    get_audit_service,
    get_current_user,
    get_password_validator,
    get_user_storage,
)
from authglow.core.config import Settings
from authglow.core.rate_limit import limiter
from authglow.models.audit_events import AuditEventType
from authglow.models.audit_metadata import (
    AdminRoleMetadata,
    UserRegisteredMetadata,
)
from authglow.models.user import (
    InviteUser,
    RegisterUser,
    User,
    UserResponse,
)
from authglow.services.audit import AuditService
from authglow.services.email.base import EmailService
from authglow.services.email.factory import get_email_service
from authglow.services.email_verification import EmailVerificationService
from authglow.services.password import (
    PasswordValidator,
    hash_password_async,
)
from authglow.services.password_reset import PasswordResetService
from authglow.services.rbac import RBACService


async def invite_user(
    invite: InviteUser,
    current_user: User = Depends(get_current_user),
    storage: UserStorage = Depends(get_user_storage),
    password_validator: PasswordValidator = Depends(get_password_validator),
    audit_service: AuditService = Depends(get_audit_service),
    settings: Settings = Depends(get_settings_dep),
    verification_service: EmailVerificationService = Depends(get_email_verification_service),
    reset_service: PasswordResetService = Depends(get_password_reset_service),
    email_service: EmailService = Depends(get_email_service),
) -> UserResponse:
    """Invite a new user (requires the users.manage permission)."""

    # Permission check inline (not the api.admin dependency): api.admin
    # imports this module, so a module-level import would be circular.
    if not await RBACService().user_has_permission(current_user.id, "users.manage"):
        raise HTTPException(status_code=403, detail="Requires the users.manage permission")

    # Check if user already exists
    existing_user = await storage.get_user_by_email(invite.email)
    if existing_user:
        raise HTTPException(status_code=400, detail="User already exists")

    # Generate temporary password (user should change it)
    temp_password = secrets.token_urlsafe(16)

    # Create user
    user = User(
        email=invite.email,
        hashed_password=await hash_password_async(temp_password),
        first_name=invite.first_name,
        last_name=invite.last_name,
        scopes=invite.scopes,
        is_invited=True,
        email_verified=False,  # Require email verification
    )

    user = await storage.create_user(user)

    # Optional RBAC role assignment (D9 UX). Unknown role names → 400.
    if invite.roles:
        try:
            assigned_roles = await RBACService().assign_role_names_to_user(
                user_id=user.id, role_names=invite.roles, actor_id=current_user.id
            )
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        for role_name in assigned_roles:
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

    # Create verification token
    token = await verification_service.create_verification_token(user)

    # Create password reset token so the invited user can set their own password
    _reset_token, _reset_plaintext, reset_code = await reset_service.create_reset_token(
        user_id=user.id,
        email=user.email,
        expires_in_minutes=1440,  # 24 hours for invitation
    )

    # Send welcome email with verification link and set-password link
    try:
        # VAPT-022: never embed the plaintext bearer token in a URL.
        # The ``set_password_url`` points to a clean page; the human-
        # friendly ``reset_code`` is rendered in the email body.
        context = {
            "user_name": user.first_name or user.email.split("@")[0],
            "email": user.email,
            "created_at": user.created_at.strftime("%Y-%m-%d %H:%M"),
            "login_url": f"{settings.frontend_base_url}/auth/login",
            "docs_url": f"{settings.base_url}/docs",
            "company_name": settings.company_name,
            "set_password_url": f"{settings.frontend_base_url}/auth/reset-password",
            "reset_code": reset_code,
        }

        await email_service.send_template(
            to=[user.email],
            subject=f"Welcome to {settings.company_name} - Verify your email",
            template_name="welcome",
            context=context,
        )

        # Also send verification email
        await verification_service.send_verification_email(user, token.verification_code)

    except Exception:
        # VAPT-083: route email-send failures through structlog so
        # the JSON audit stream is not polluted with plaintext
        # Python ``print()``.
        structlog.get_logger("authglow.email").warning(
            "send_email_failed",
            template="welcome_email",
            user_id=user.id if user else None,
            exc_info=True,
        )

    # Log user creation
    await audit_service.log_event(
        event_type="user_invited",
        user_id=current_user.id,
        email=current_user.email,
        metadata={"invited_user_id": user.id, "invited_email": user.email},
    )

    return UserResponse(**user.model_dump())


@limiter.limit("20/minute")
async def register_user(
    request: Request,
    user_data: RegisterUser,
    storage: UserStorage = Depends(get_user_storage),
    password_validator: PasswordValidator = Depends(get_password_validator),
    audit_service: AuditService = Depends(get_audit_service),
    settings: Settings = Depends(get_settings_dep),
    verification_service: EmailVerificationService = Depends(get_email_verification_service),
    email_service: EmailService = Depends(get_email_service),
) -> UserResponse:
    """Public self-registration endpoint."""

    if not settings.allow_public_registration:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Public registration is disabled",
        )

    errors = password_validator.validate(user_data.password)
    if not errors[0]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Password validation failed: {'; '.join(errors[1] or [])}",
        )

    existing_user = await storage.get_user_by_email(user_data.email)
    if existing_user:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A user with this email already exists",
        )

    user = User(
        email=user_data.email,
        hashed_password=await hash_password_async(user_data.password),
        first_name=user_data.first_name,
        last_name=user_data.last_name,
        scopes=["read"],
        is_active=True,
        is_invited=False,
        email_verified=False,
    )

    user = await storage.create_user(user)

    token = await verification_service.create_verification_token(user)
    await verification_service.send_verification_email(user, token.verification_code)

    try:
        context = {
            "user_name": user.first_name or user.email.split("@")[0],
            "email": user.email,
            "created_at": user.created_at.strftime("%Y-%m-%d %H:%M"),
            "login_url": f"{settings.frontend_base_url}/auth/login",
            "company_name": settings.company_name,
        }
        await email_service.send_template(
            to=[user.email],
            subject=f"Welcome to {settings.company_name} - Verify your email",
            template_name="welcome",
            context=context,
        )
    except Exception:
        pass

    await audit_service.log_event(
        event_type=AuditEventType.USER_REGISTERED,
        user_id=user.id,
        email=user.email,
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
        metadata=UserRegisteredMetadata(
            registration_method="self",
            email_verified=False,
            scopes=["read"],
        ),
    )

    return UserResponse(**user.model_dump())
