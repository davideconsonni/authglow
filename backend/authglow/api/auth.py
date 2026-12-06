"""Authentication API endpoints."""

import contextlib
from typing import Optional, Tuple

import structlog
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse

from authglow.api.oauth_authorize import authorize_post
from authglow.api.oauth_errors import (
    INVALID_CLIENT,
    OAuth2Error,
)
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
from authglow.core.config import Settings, get_settings
from authglow.core.jwt_singleton import get_jwt_service
from authglow.core.rate_limit import limiter
from authglow.models.audit_events import AuditEventType
from authglow.models.audit_metadata import (
    AdminRoleMetadata,
    LogoutMetadata,
    UserRegisteredMetadata,
)
from authglow.models.claim_policy import ClaimTarget
from authglow.models.oauth_client import OAuth2Client
from authglow.models.rbac import ADMIN_ROLE_NAME
from authglow.models.refresh_token import RefreshToken
from authglow.models.token import Token
from authglow.models.user import (
    InviteUser,
    RegisterUser,
    User,
    UserResponse,
)
from authglow.services.audit import AuditService
from authglow.services.claim_policy import ClaimPolicyService
from authglow.services.dpop import extract_dpop_proof
from authglow.services.email.factory import get_email_service
from authglow.services.email_verification import EmailVerificationService
from authglow.services.jwt import JWTService
from authglow.services.oauth.client_auth import (
    enforce_grant_allowed,
    require_dpop_proof_if_bound,
)
from authglow.services.oauth.grants.refresh_token import (
    audit_refresh_rotation,
)
from authglow.services.oauth2 import OAuth2Service
from authglow.services.oauth_client import FIRST_PARTY_OAUTH_SCOPES
from authglow.services.password import (
    PasswordValidator,
    hash_password_async,
)
from authglow.services.password_reset import PasswordResetService
from authglow.services.rbac import RBACService
from authglow.services.refresh_token import RefreshTokenService

# Re-exported for the other routers and for the test modules that still reach
# these through ``authglow.api.auth``.
__all__ = [
    "FIRST_PARTY_BROWSER_CLIENT_ID",
    "UserStorage",
    "exchange_api_key_for_token",
    "get_api_key_service",
    "get_audit_service",
    "get_current_user",
    "get_mfa_service",
    "get_oauth2_service",
    "get_optional_user",
    "get_par_service",
    "get_password_validator",
    "get_session_service",
    "get_user_storage",
    "oauth2_mfa_verify",
    "oauth2_scheme",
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


# Cookie-based auth endpoints for browser clients


async def _resolve_cookie_refresh_owner(
    oauth2_service: OAuth2Service,
    refresh_token_service: RefreshTokenService,
    rt_cookie: str,
    settings: Settings,
) -> Tuple[Optional[RefreshToken], Optional[OAuth2Client]]:
    """OA-103: resolve the OAuth client owning a cookie refresh token.

    The cookie flow carries no client credentials, so the owner is
    derived from the token itself (single source of truth — the same
    ownership ``validate_and_rotate`` enforces). Unregistered ids fall
    back to the settings-derived first-party client, mirroring
    ``_authenticate_client_at_token_endpoint``.
    """
    rt_seen = await refresh_token_service.get_refresh_token(rt_cookie)
    if not rt_seen:
        return None, None
    owner = await oauth2_service.client_storage.get_client(rt_seen.client_id)
    if owner is None and rt_seen.client_id == settings.oauth2_client_id:
        owner = _first_party_oauth_client(settings)
    return rt_seen, owner


@router.post("/api/auth/refresh")
@limiter.limit("30/minute")
async def cookie_refresh(
    request: Request,
    response: Response,
    storage: UserStorage = Depends(get_user_storage),
    jwt_service: JWTService = Depends(get_jwt_service),
    refresh_token_service: RefreshTokenService = Depends(lambda: RefreshTokenService()),
    oauth2_service: OAuth2Service = Depends(get_oauth2_service),
    audit_service: AuditService = Depends(get_audit_service),
):
    """Refresh tokens using httpOnly cookie (no request body needed).

    Reads the refresh_token cookie, rotates it, and sets new cookies.
    The client must send `credentials: include` so the cookie is sent.

    OA-103: the cookie carries no client credentials, so the owning
    client is resolved from the token itself and the SAME policy gates
    as the standard refresh branch apply (DPoP proof when the owner is
    bound, first-party-only binding, grant registration). The DPoP gate
    runs before the first-party check so bound owners are held to key
    possession regardless of which session endpoint they hit. Token
    minting stays first-party session semantics (``INTERNAL`` audience,
    ``{"ok": True}``) — the response shape belongs to OA-301, the
    audience to OA-504.
    """
    settings = get_settings()
    rt_cookie = request.cookies.get(settings.auth_cookie_refresh_name)
    if not rt_cookie:
        raise HTTPException(status_code=401, detail="No refresh token cookie")

    _rt_seen, owner = await _resolve_cookie_refresh_owner(
        oauth2_service, refresh_token_service, rt_cookie, settings
    )
    if _rt_seen is None:
        _clear_auth_cookies(response, settings)
        raise HTTPException(status_code=401, detail="Invalid refresh token")
    if owner is None or not owner.is_active:
        _clear_auth_cookies(response, settings)
        raise OAuth2Error(INVALID_CLIENT, "Invalid OAuth client for this session", status_code=401)
    await require_dpop_proof_if_bound(
        owner,
        "POST",
        extract_dpop_proof(request),
        expected_htu=f"{settings.issuer.rstrip('/')}/api/auth/refresh",
    )
    if owner.client_id != settings.oauth2_client_id:
        _clear_auth_cookies(response, settings)
        raise OAuth2Error(
            INVALID_CLIENT,
            "Refresh cookies are limited to first-party sessions",
            status_code=401,
        )
    await enforce_grant_allowed(
        oauth2_service, client_id=owner.client_id, grant_type="refresh_token"
    )

    new_rt, error = await refresh_token_service.validate_and_rotate(
        token=rt_cookie,
        client_id=owner.client_id,
        ip_address=request.client.host if request.client else None,
    )

    if error or not new_rt:
        _clear_auth_cookies(response, settings)
        raise HTTPException(status_code=401, detail=error or "Invalid refresh token")

    user = await storage.get_user(new_rt.user_id)
    if not user or not user.is_active:
        _clear_auth_cookies(response, settings)
        raise HTTPException(status_code=401, detail="Invalid user")

    # VAPT-046: tag the rotated access token with the
    # internal-flow audience (same convention as the password
    # login + API-key paths). The claim policy is consulted
    # with ``client_id=None`` so the default first-party rule
    # set (namespaced RBAC roles + permissions) is applied.
    from authglow.services.jwt import INTERNAL_AUDIENCE

    claim_policy_service = ClaimPolicyService()
    extra_claims = await claim_policy_service.build_claims(
        user,
        client_id=None,  # first-party cookie-based flow
        scopes=list(new_rt.scopes),
        target=ClaimTarget.ACCESS_TOKEN,
    )

    access_token = jwt_service.create_access_token(
        user.id,
        user.email,
        new_rt.scopes,
        audience=INTERNAL_AUDIENCE,
        extra_claims=extra_claims,
    )
    _set_auth_cookies(response, access_token, new_rt.token, settings)

    # Audit: access token refreshed + refresh token rotated (OA-103:
    # same shape as the standard refresh branch).
    at_data = jwt_service.decode_token(access_token)
    access_token_id = at_data.jti if at_data and at_data.jti else "unknown"
    refresh_token_id: Optional[str] = None
    if new_rt.token:
        rt_data = jwt_service.decode_token(new_rt.token)
        refresh_token_id = rt_data.jti if rt_data and rt_data.jti else new_rt.token_id
    await audit_refresh_rotation(
        audit_service=audit_service,
        client_ip=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
        user=user,
        client_id=owner.client_id,
        old_token_truncated=rt_cookie[:32] + "...",
        access_token_id=access_token_id,
        refresh_token_id=refresh_token_id,
        refresh_token_family_id=new_rt.family_id if hasattr(new_rt, "family_id") else None,
        # OA-305: the cookie carries no token-endpoint client
        # credentials — "none" (no auth), never "unknown".
        client_auth_method="none",
    )

    return {"ok": True}


@router.post("/api/auth/logout")
async def cookie_logout(
    request: Request,
    response: Response,
    jwt_service: JWTService = Depends(get_jwt_service),
    refresh_token_service: RefreshTokenService = Depends(lambda: RefreshTokenService()),
    audit_service: AuditService = Depends(get_audit_service),
):
    """Logout — clears auth cookies, blacklists access/refresh JWT jti, revokes refresh tokens."""
    from authglow.services.auth.token_blacklist import token_blacklist as get_blacklist

    settings = get_settings()

    # Decode access token before revocation so we can extract its jti
    access_token = request.cookies.get(settings.auth_cookie_access_name)
    access_jti: Optional[str] = None
    access_exp: Optional[float] = None
    if access_token:
        at_data = jwt_service.decode_token(access_token)
        if at_data and at_data.jti:
            access_jti = at_data.jti
            access_exp = at_data.exp.timestamp()

    # Revoke disk-based refresh token and decode JWT refresh token for jti
    rt_cookie = request.cookies.get(settings.auth_cookie_refresh_name)
    rt_jti: Optional[str] = None
    rt_exp: Optional[float] = None
    if rt_cookie:
        with contextlib.suppress(Exception):
            await refresh_token_service.revoke_token(rt_cookie, reason="logout")
        # Also attempt JWT decode — JWT-based refresh tokens carry jti for blacklisting
        rt_data = jwt_service.decode_token(rt_cookie)
        if rt_data and rt_data.jti:
            rt_jti = rt_data.jti
            rt_exp = rt_data.exp.timestamp()

    # Blacklist access token JWT id so it cannot be replayed
    if access_jti and access_exp:
        await get_blacklist().revoke(access_jti, access_exp)

    # Blacklist refresh token JWT id if it was a JWT-based refresh token
    if rt_jti and rt_exp:
        await get_blacklist().revoke(rt_jti, rt_exp)

    _clear_auth_cookies(response, settings)

    # Audit: logout
    # Try to get user_id from access token
    logout_user_id: Optional[str] = None
    logout_email: Optional[str] = None
    if access_token:
        at_data = jwt_service.decode_token(access_token)
        if at_data:
            logout_user_id = at_data.sub
            logout_email = at_data.email

    await audit_service.log_event(
        event_type=AuditEventType.LOGOUT,
        user_id=logout_user_id,
        email=logout_email,
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
        metadata=LogoutMetadata(
            logout_type="user",
            session_id=access_jti,
        ),
    )

    return {"ok": True}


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


@router.get("/api/users/me", response_model=UserResponse)
async def read_users_me(current_user: User = Depends(get_current_user)):
    """Get current user info (with RBAC roles, permissions and the admin flag)."""
    rbac = RBACService()
    user_roles = await rbac.get_user_roles(current_user.id)
    role_names: list[str] = []
    for ur in user_roles:
        role = await rbac.get_role(ur.role_id)
        if role:
            role_names.append(role.name)
    return UserResponse(
        **current_user.model_dump(),
        roles=role_names,
        permissions=sorted(await rbac.get_user_permissions(current_user.id)),
        is_admin=ADMIN_ROLE_NAME in role_names,
    )


@router.get("/api/auth/my-token")
async def get_my_token(request: Request, current_user: User = Depends(get_current_user)):
    """Return the current access token (reads httpOnly cookie server-side)."""
    settings = get_settings()
    token = request.cookies.get(settings.auth_cookie_access_name, "")
    return {"access_token": token}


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
