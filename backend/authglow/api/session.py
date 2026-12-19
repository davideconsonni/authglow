"""Cookie-session endpoints extracted from ``api/auth.py`` (CLEAN-07).

``api/auth.py`` mounts these handlers with ``router.add_api_route(...)`` so
the public ``auth.router`` stays a flat aggregator.
"""

import contextlib
from typing import Optional, Tuple

from fastapi import Depends, HTTPException, Request, Response

from authglow.api.admin_services import get_refresh_token_service
from authglow.api.dependencies import get_claim_policy_service, get_settings_dep
from authglow.api.oauth_errors import INVALID_CLIENT, OAuth2Error
from authglow.api.oauth_helpers import (
    _clear_auth_cookies,
    _first_party_oauth_client,
    _set_auth_cookies,
)
from authglow.api.oauth_shared import (
    UserStorage,
    get_audit_service,
    get_current_user,
    get_oauth2_service,
    get_user_storage,
)
from authglow.core.config import Settings
from authglow.core.jwt_singleton import get_jwt_service
from authglow.core.rate_limit import limiter
from authglow.models.audit_events import AuditEventType
from authglow.models.audit_metadata import LogoutMetadata
from authglow.models.claim_policy import ClaimTarget
from authglow.models.oauth_client import OAuth2Client
from authglow.models.rbac import ADMIN_ROLE_NAME
from authglow.models.refresh_token import RefreshToken
from authglow.models.user import User, UserResponse
from authglow.services.audit import AuditService
from authglow.services.claim_policy import ClaimPolicyService
from authglow.services.dpop import extract_dpop_proof
from authglow.services.jwt import JWTService
from authglow.services.oauth.client_auth import (
    enforce_grant_allowed,
    require_dpop_proof_if_bound,
)
from authglow.services.oauth.grants.refresh_token import audit_refresh_rotation
from authglow.services.oauth2 import OAuth2Service
from authglow.services.rbac import RBACService
from authglow.services.refresh_token import RefreshTokenService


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


@limiter.limit("30/minute")
async def cookie_refresh(
    request: Request,
    response: Response,
    settings: Settings = Depends(get_settings_dep),
    storage: UserStorage = Depends(get_user_storage),
    jwt_service: JWTService = Depends(get_jwt_service),
    refresh_token_service: RefreshTokenService = Depends(get_refresh_token_service),
    oauth2_service: OAuth2Service = Depends(get_oauth2_service),
    claim_policy_service: ClaimPolicyService = Depends(get_claim_policy_service),
    audit_service: AuditService = Depends(get_audit_service),
) -> dict:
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
    at_data = await jwt_service.decode_token(access_token)
    access_token_id = at_data.jti if at_data and at_data.jti else "unknown"
    refresh_token_id: Optional[str] = None
    if new_rt.token:
        rt_data = await jwt_service.decode_token(new_rt.token)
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


async def cookie_logout(
    request: Request,
    response: Response,
    settings: Settings = Depends(get_settings_dep),
    jwt_service: JWTService = Depends(get_jwt_service),
    refresh_token_service: RefreshTokenService = Depends(get_refresh_token_service),
    audit_service: AuditService = Depends(get_audit_service),
) -> dict:
    """Logout — clears auth cookies, blacklists access/refresh JWT jti, revokes refresh tokens."""
    from authglow.services.auth.token_blacklist import token_blacklist as get_blacklist

    # Decode access token before revocation so we can extract its jti
    access_token = request.cookies.get(settings.auth_cookie_access_name)
    access_jti: Optional[str] = None
    access_exp: Optional[float] = None
    if access_token:
        at_data = await jwt_service.decode_token(access_token)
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
        rt_data = await jwt_service.decode_token(rt_cookie)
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
        at_data = await jwt_service.decode_token(access_token)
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


async def read_users_me(current_user: User = Depends(get_current_user)) -> UserResponse:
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


async def get_my_token(
    request: Request,
    current_user: User = Depends(get_current_user),
    settings: Settings = Depends(get_settings_dep),
) -> dict:
    """Return the current access token (reads httpOnly cookie server-side)."""
    token = request.cookies.get(settings.auth_cookie_access_name, "")
    return {"access_token": token}
