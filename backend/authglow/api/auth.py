"""Authentication API endpoints."""

import structlog
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse

from authglow.api.oauth_authorize import authorize_post
from authglow.api.oauth_helpers import (
    _MAX_STATE_LEN as _MAX_STATE_LEN,
)
from authglow.api.oauth_helpers import (
    _MIN_STATE_LEN as _MIN_STATE_LEN,
)
from authglow.api.oauth_helpers import (
    _STATE_OK as _STATE_OK,
)
from authglow.api.oauth_helpers import (
    _build_oauth_redirect as _build_oauth_redirect,
)
from authglow.api.oauth_helpers import (
    _clear_auth_cookies as _clear_auth_cookies,
)
from authglow.api.oauth_helpers import (
    _cookie_kwargs as _cookie_kwargs,
)
from authglow.api.oauth_helpers import (
    _extract_basic_auth as _extract_basic_auth,
)
from authglow.api.oauth_helpers import (
    _extract_bearer_auth as _extract_bearer_auth,
)
from authglow.api.oauth_helpers import (
    _first_party_oauth_client as _first_party_oauth_client,
)
from authglow.api.oauth_helpers import (
    _oauth_error_redirect as _oauth_error_redirect,
)
from authglow.api.oauth_helpers import (
    _set_auth_cookies as _set_auth_cookies,
)
from authglow.api.oauth_helpers import (
    _suspension_detail as _suspension_detail,
)
from authglow.api.oauth_helpers import (
    _validate_state as _validate_state,
)
from authglow.api.oauth_shared import (
    FIRST_PARTY_BROWSER_CLIENT_ID,
    UserStorage,
    get_api_key_service,
    get_audit_service,
    get_current_user,
    get_mfa_service,
    get_oauth2_service,
    get_optional_user,
    get_par_service,
    get_password_validator,
    get_session_service,
    get_user_storage,
    oauth2_scheme,
)
from authglow.api.oauth_token import (
    exchange_api_key_for_token,
    oauth2_mfa_verify,
    token_endpoint,
)
from authglow.api.session import (
    cookie_logout,
    cookie_refresh,
    get_my_token,
    read_users_me,
)
from authglow.core.config import get_settings
from authglow.core.jwt_singleton import get_jwt_service as get_jwt_service
from authglow.core.rate_limit import limiter
from authglow.models.audit_events import AuditEventType
from authglow.models.audit_metadata import (
    AdminRoleMetadata,
    UserRegisteredMetadata,
)
from authglow.models.token import Token
from authglow.models.user import (
    InviteUser,
    RegisterUser,
    User,
    UserResponse,
)
from authglow.services.audit import AuditService
from authglow.services.email.factory import get_email_service
from authglow.services.email_verification import EmailVerificationService
from authglow.services.oauth_client import FIRST_PARTY_OAUTH_SCOPES
from authglow.services.password import (
    PasswordValidator,
    hash_password_async,
)
from authglow.services.password_reset import PasswordResetService
from authglow.services.rbac import RBACService

# Re-exported for the other routers and for the test modules that still reach
# these through ``authglow.api.auth``.
__all__ = [
    "FIRST_PARTY_BROWSER_CLIENT_ID",
    "UserStorage",
    "cookie_logout",
    "cookie_refresh",
    "exchange_api_key_for_token",
    "get_api_key_service",
    "get_audit_service",
    "get_current_user",
    "get_jwt_service",
    "get_mfa_service",
    "get_my_token",
    "get_oauth2_service",
    "get_optional_user",
    "get_par_service",
    "get_password_validator",
    "get_session_service",
    "get_user_storage",
    "oauth2_mfa_verify",
    "oauth2_scheme",
    "read_users_me",
    "token_endpoint",
]

router = APIRouter(tags=["Authentication"])
router.add_api_route("/api/oauth2/authorize", authorize_post, methods=["POST"])


# OAuth2 Authorization Code Flow Endpoints


@router.get("/api/oauth2/csrf-token")
async def csrf_token_endpoint(request: Request):
    """Issue a CSRF token bound to a ``csrf_session_id`` cookie."""
    from authglow.core.config import get_settings
    from authglow.services.csrf import (
        SESSION_ID_COOKIE,
        CSRFTokenService,
        get_or_create_session_id,
    )

    settings = get_settings()
    session_id = get_or_create_session_id(request)
    csrf_service = CSRFTokenService(settings=settings)
    token = await csrf_service.generate_token(session_id)

    response = JSONResponse(content={"csrf_token": token})
    response.set_cookie(
        key=SESSION_ID_COOKIE,
        value=session_id,
        httponly=True,
        samesite=settings.auth_cookie_samesite,
        secure=settings.auth_cookie_secure,
        domain=settings.auth_cookie_domain,
        path="/",
        max_age=1800,
    )
    return response


@router.get("/api/auth/oidc/config")
async def first_party_oidc_config():
    """Return public OIDC configuration for the AuthGlow dashboard client."""
    settings = get_settings()
    return {
        "client_id": settings.oauth2_client_id,
        "redirect_uri": settings.oauth2_first_party_redirect_uri,
        "scopes": FIRST_PARTY_OAUTH_SCOPES,
        "authorization_endpoint": f"{settings.issuer}/oauth2/authorize",
        "token_endpoint": f"{settings.issuer}/oauth2/token",
    }


@router.get("/api/scopes")
async def list_available_scopes():
    """Return the list of available OAuth scopes.

    This endpoint helps frontend components (like scope pickers) know
    which scopes are available for selection.
    """
    return {
        "scopes": FIRST_PARTY_OAUTH_SCOPES.split(),
    }


# Token endpoints live in ``api/oauth_token.py``. They are mounted with
# ``add_api_route`` (not ``include_router``) so ``auth.router`` stays flat
# for the route introspection the tests rely on.
router.add_api_route("/oauth2/token", token_endpoint, methods=["POST"], response_model=Token)
router.add_api_route("/api/token/api-key", exchange_api_key_for_token, methods=["POST"])


# Cookie-session endpoints live in ``api/session.py`` (mounted flat).
router.add_api_route("/api/auth/refresh", cookie_refresh, methods=["POST"])
router.add_api_route("/api/auth/logout", cookie_logout, methods=["POST"])


# User management endpoints
@router.post(
    "/api/users/invite",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
)
async def invite_user(
    invite: InviteUser,
    current_user: User = Depends(get_current_user),
    storage: UserStorage = Depends(get_user_storage),
    password_validator: PasswordValidator = Depends(get_password_validator),
    audit_service: AuditService = Depends(get_audit_service),
):
    """Invite a new user (requires the users.manage permission)."""
    settings = get_settings()

    # Permission check inline (not the api.admin dependency): api.admin
    # imports this module, so a module-level import would be circular.
    if not await RBACService().user_has_permission(current_user.id, "users.manage"):
        raise HTTPException(status_code=403, detail="Requires the users.manage permission")

    # Check if user already exists
    existing_user = await storage.get_user_by_email(invite.email)
    if existing_user:
        raise HTTPException(status_code=400, detail="User already exists")

    # Generate temporary password (user should change it)
    import secrets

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
    verification_service = EmailVerificationService()
    token = await verification_service.create_verification_token(user)

    # Create password reset token so the invited user can set their own password
    reset_service = PasswordResetService()
    _reset_token, _reset_plaintext, reset_code = await reset_service.create_reset_token(
        user_id=user.id,
        email=user.email,
        expires_in_minutes=1440,  # 24 hours for invitation
    )

    # Send welcome email with verification link and set-password link
    email_service = get_email_service()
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


router.add_api_route("/oauth2/mfa-verify", oauth2_mfa_verify, methods=["POST"])


router.add_api_route("/api/users/me", read_users_me, methods=["GET"], response_model=UserResponse)
router.add_api_route("/api/auth/my-token", get_my_token, methods=["GET"])


@router.post("/api/users", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit("20/minute")
async def register_user(
    request: Request,
    user_data: RegisterUser,
    storage: UserStorage = Depends(get_user_storage),
    password_validator: PasswordValidator = Depends(get_password_validator),
    audit_service: AuditService = Depends(get_audit_service),
):
    """Public self-registration endpoint."""
    settings = get_settings()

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

    verification_service = EmailVerificationService()
    token = await verification_service.create_verification_token(user)
    await verification_service.send_verification_email(user, token.verification_code)

    email_service = get_email_service()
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


# NOTE: the legacy admin-scoped ``GET /api/users`` list endpoint was removed
# (Fase 7 cleanup) — ``GET /api/admin/users`` supersedes it with filtering
# and pagination. The path now 404s like any unknown route.
