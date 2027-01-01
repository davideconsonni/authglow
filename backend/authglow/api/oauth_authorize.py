"""OAuth2 authorization endpoint (``POST /api/oauth2/authorize``).

Extracted from ``api/auth.py`` (CLEAN-23) so the endpoint can be tested
and refactored independently. ``api/auth.py`` mounts this router, which
keeps ``auth.router`` the public aggregator used by the tests and by
``main.py``.
"""

from typing import Annotated, FrozenSet, List, Optional, Tuple, Union

from fastapi import Depends, Form, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse, RedirectResponse

from authglow.api.dependencies import get_refresh_token_service, get_settings_dep
from authglow.api.oauth_authorize_request import (
    AuthorizeHttpError,
    AuthorizeRedirectError,
    prepare_authorize_request,
)
from authglow.api.oauth_helpers import (
    _build_oauth_redirect,
    _oauth_error_redirect,
    _set_auth_cookies,
    _suspension_detail,
)
from authglow.api.oauth_shared import (
    UserStorage,
    get_audit_service,
    get_mfa_service,
    get_oauth2_service,
    get_par_service,
    get_session_service,
    get_user_storage,
)
from authglow.core.config import Settings
from authglow.core.jwt_singleton import get_jwt_service
from authglow.core.permissions import is_internal_access_token
from authglow.core.rate_limit import limiter
from authglow.models.user import User
from authglow.services.audit import AuditService
from authglow.services.mfa import MFAService
from authglow.services.oauth.authorize_auth import (
    AccountSuspendedError,
    AuthorizeAuthError,
    AuthorizeContext,
    MfaRequired,
    PasswordExpired,
    authenticate_authorize_request,
)
from authglow.services.oauth.authorize_flow import (
    SilentAuthorization,
    authorize_silently,
    build_consent_payload,
    resolve_authorization,
)
from authglow.services.oauth2 import OAuth2Service
from authglow.services.par import PushedAuthorizationService
from authglow.services.refresh_token import RefreshTokenService
from authglow.services.session import SessionService


@limiter.limit("30/minute")
async def authorize_post(
    request: Request,
    response: Response,
    email: Optional[str] = Form(None),
    password: Optional[str] = Form(None),
    client_id: str = Form(...),
    redirect_uri: str = Form(...),
    # A5: ``response_type`` was historically not accepted at all — the
    # SPA validated it client-side, so direct API calls could skip
    # implicit-rejection. It is now a first-class server-side param.
    response_type: Optional[str] = Form(None),
    scope: str = Form("read"),
    state: Optional[str] = Form(None),
    code_challenge: Optional[str] = Form(None),
    code_challenge_method: Optional[str] = Form(None),
    nonce: Optional[str] = Form(None),
    prompt: Optional[str] = Form(None),
    max_age: Optional[int] = Form(None),
    id_token_hint: Optional[str] = Form(None),
    # OIDC Core §5.5 — ``claims`` request parameter, JSON-encoded
    # string. When present, the token endpoint applies the
    # ``id_token`` sub-dict to filter the ID token, and the
    # UserInfo endpoint applies the ``userinfo`` sub-dict to
    # filter the UserInfo response.
    claims: Optional[str] = Form(None),
    # OA-501 (RFC 9126): pushed request identifier — replaces the
    # individual parameters below when present.
    request_uri: Optional[str] = Form(None),
    # OA-502: JAR request objects (``request=``) are NOT supported — PAR
    # is the only integrity-protected path. Accepted here only to be
    # rejected explicitly, never silently ignored. ``request`` collides
    # with the Starlette ``request: Request`` arg, hence the alias.
    jar_request: Optional[str] = Form(None, alias="request"),
    # OA-502: only ``query`` is ever emitted (``_build_oauth_redirect``);
    # ``form_post`` stays unadvertised (OA-202) and rejected here.
    response_mode: Optional[str] = Form(None),
    # RFC 8707: repeated ``resource`` values; presence selects resource-bound mode.
    resource: Annotated[Optional[List[str]], Form()] = None,
    settings: Settings = Depends(get_settings_dep),
    storage: UserStorage = Depends(get_user_storage),
    oauth2_service: OAuth2Service = Depends(get_oauth2_service),
    mfa_service: MFAService = Depends(get_mfa_service),
    session_service: SessionService = Depends(get_session_service),
    audit_service: AuditService = Depends(get_audit_service),
    par_service: PushedAuthorizationService = Depends(get_par_service),
    refresh_token_service: RefreshTokenService = Depends(get_refresh_token_service),
) -> Union[dict, Response]:
    """Process login and create authorization code (or MFA challenge).

    Accepts either email+password credentials OR an existing session cookie.
    """
    client_ip = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")

    try:
        ctx = await prepare_authorize_request(
            settings=settings,
            oauth2_service=oauth2_service,
            par_service=par_service,
            storage=storage,
            client_id=client_id,
            redirect_uri=redirect_uri,
            response_type=response_type,
            scope=scope,
            state=state,
            code_challenge=code_challenge,
            code_challenge_method=code_challenge_method,
            nonce=nonce,
            prompt=prompt,
            max_age=max_age,
            claims=claims,
            id_token_hint=id_token_hint,
            request_uri=request_uri,
            jar_request=jar_request,
            response_mode=response_mode,
            email=email,
            client_ip=client_ip,
            user_agent=user_agent,
            resource=resource,
        )
    except AuthorizeRedirectError as exc:
        redirect = _oauth_error_redirect(
            redirect_uri,
            error=exc.error,
            description=exc.description,
            state=exc.state,
        )
        if _wants_json(request):
            return {"redirect_url": redirect.headers["location"]}
        return redirect
    except AuthorizeHttpError as exc:
        if exc.error:
            headers = {"Cache-Control": "no-store"} if exc.status_code == 503 else None
            return JSONResponse(
                status_code=exc.status_code,
                content={
                    "error": exc.error,
                    "error_description": exc.error_description,
                },
                headers=headers,
            )
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    user, session_acr, session_amr = await _session_user(
        request, settings, storage, ctx.prompts
    )

    try:
        # --- prompt=none (OIDC Core §3.1.2): no interaction permitted ---
        if "none" in ctx.prompts:
            silent_response = _silent_response(
                await authorize_silently(
                    ctx,
                    oauth2_service=oauth2_service,
                    user=user,
                    acr=session_acr,
                    amr=session_amr,
                ),
                ctx,
                settings,
            )
            if _wants_json(request):
                return {"redirect_url": silent_response.headers["location"]}
            return silent_response

        authenticated = await authenticate_authorize_request(
            ctx,
            user=user,
            email=ctx.email,
            password=password,
            storage=storage,
            audit_service=audit_service,
            mfa_service=mfa_service,
            session_service=session_service,
            settings=settings,
            session_acr=session_acr,
            session_amr=session_amr,
        )
    except AccountSuspendedError as exc:
        raise HTTPException(
            status_code=status.HTTP_423_LOCKED,
            detail=_suspension_detail(exc.suspended_until),
        ) from exc
    except AuthorizeAuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    if isinstance(authenticated, PasswordExpired):
        return {"password_expired": True, "email": authenticated.email}
    if isinstance(authenticated, MfaRequired):
        return {"mfa_required": True, "session_token": authenticated.session_token}

    if password:
        # Establish the AuthGlow browser session (OP SSO cookie) on an
        # interactive login, so subsequent authorization requests can use
        # prompt=none / max_age / id_token_hint without re-authenticating.
        await _establish_browser_session(
            response,
            user=authenticated.user,
            settings=settings,
            client_ip=client_ip,
            refresh_token_service=refresh_token_service,
            acr=authenticated.acr,
            amr=authenticated.amr,
        )

    decision = await resolve_authorization(
        ctx,
        user=authenticated.user,
        acr=authenticated.acr,
        amr=authenticated.amr,
        oauth2_service=oauth2_service,
        session_service=session_service,
        audit_service=audit_service,
    )
    if decision.code is not None:
        return {
            "redirect_url": _build_oauth_redirect(
                ctx.redirect_uri, code=decision.code, state=ctx.state, iss=settings.issuer
            )
        }

    return {
        "consent_required": True,
        "session_token": decision.consent_session_token,
        "redirect_uri": ctx.redirect_uri,
        **build_consent_payload(
            ctx.client,
            ctx.scope,
            resource_server=ctx.resource_server,
            client_id=ctx.client_id,
        ),
    }


def _wants_json(request: Request) -> bool:
    """SPA fetch callers get ``{"redirect_url": ...}`` instead of a 302.

    A browser fetch that follows a cross-origin 302 is blocked by the page's
    CSP / CORS; the SPA navigates to the URL itself instead (CSP allows
    ``window.location`` navigation). Test clients / plain browsers that do
    not send the marker header keep the RFC 6749 302 behaviour.
    """
    return request.headers.get("x-requested-with", "").lower() == "xmlhttprequest"


async def _establish_browser_session(
    response: Response,
    *,
    user: User,
    settings: Settings,
    client_ip: Optional[str],
    refresh_token_service: RefreshTokenService,
    acr: Optional[str] = None,
    amr: Optional[List[str]] = None,
) -> None:
    """Mint first-party session cookies after an interactive OP login."""
    from authglow.services.oauth_client import FIRST_PARTY_OAUTH_SCOPES

    scopes = FIRST_PARTY_OAUTH_SCOPES.split()
    session_claims: dict = {}
    if acr:
        session_claims["acr"] = acr
    if amr:
        session_claims["amr"] = amr
    jwt_svc = await get_jwt_service()
    token_response = jwt_svc.create_token_response(
        user.id,
        user.email,
        scopes,
        include_refresh=False,
        audience=settings.oauth2_client_id,
        azp=settings.oauth2_client_id,
        extra_claims=session_claims or None,
    )
    rt = await refresh_token_service.create_refresh_token(
        user_id=user.id,
        client_id=settings.oauth2_client_id,
        scopes=scopes,
        issued_ip=client_ip,
        expires_in_days=settings.refresh_token_expire_days,
    )
    _set_auth_cookies(response, token_response.access_token, rt.token, settings)


async def _session_user(
    request: Request,
    settings: Settings,
    storage: UserStorage,
    prompts: FrozenSet[str],
) -> Tuple[Optional[User], Optional[str], Optional[List[str]]]:
    """Resolve the user (and its acr/amr) from the auth cookie.

    ``prompt=login`` suppresses the cookie session. The cookie is session
    state, not a service concern (CLEAN-09), so it stays in the API layer.
    A malformed or expired token is ignored.
    """
    none: Tuple[Optional[User], Optional[str], Optional[List[str]]] = (None, None, None)
    access_token = request.cookies.get(settings.auth_cookie_access_name)
    if not access_token or "login" in prompts:
        return none
    try:
        jwt_svc = await get_jwt_service()
        token_data = await jwt_svc.decode_token(access_token)
        if token_data and is_internal_access_token(token_data, settings):
            user = await storage.get_user(token_data.sub)
            return user, token_data.acr, token_data.amr
    except Exception:
        pass
    return none


def _silent_response(
    silent: SilentAuthorization,
    ctx: AuthorizeContext,
    settings: Settings,
) -> Response:
    """Render the outcome of ``prompt=none`` without any interaction."""
    if silent.kind == "login_required":
        return RedirectResponse(
            url=_build_oauth_redirect(
                ctx.redirect_uri,
                error="login_required",
                error_description="User is not authenticated",
                state=ctx.state,
                iss=settings.issuer,
            ),
            status_code=302,
        )
    if silent.kind == "consent_required":
        return _oauth_error_redirect(
            ctx.redirect_uri,
            error="consent_required",
            description="Consent has not been granted for this client and scope",
            state=ctx.state,
        )
    return RedirectResponse(
        url=_build_oauth_redirect(
            ctx.redirect_uri, code=silent.code, state=ctx.state, iss=settings.issuer
        ),
        status_code=302,
    )
