"""Public endpoints used by the sign-in SPA, extracted from ``api/auth.py``.

None of these require authentication: the login page needs the CSRF token,
the dashboard needs the first-party OIDC configuration and the scope picker
needs the scope catalogue. ``api/auth.py`` mounts them on its router.
"""

from fastapi import Depends, Request
from fastapi.responses import JSONResponse

from authglow.api.dependencies import get_settings_dep
from authglow.core.config import Settings
from authglow.services.csrf import (
    SESSION_ID_COOKIE,
    CSRFTokenService,
    get_or_create_session_id,
)
from authglow.services.oauth_client import FIRST_PARTY_OAUTH_SCOPES


async def csrf_token_endpoint(
    request: Request,
    settings: Settings = Depends(get_settings_dep),
) -> JSONResponse:
    """Issue a CSRF token bound to a ``csrf_session_id`` cookie."""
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


async def first_party_oidc_config(settings: Settings = Depends(get_settings_dep)) -> dict:
    """Return public OIDC configuration for the AuthGlow dashboard client."""
    return {
        "client_id": settings.oauth2_client_id,
        "redirect_uri": settings.oauth2_first_party_redirect_uri,
        "scopes": FIRST_PARTY_OAUTH_SCOPES,
        "authorization_endpoint": f"{settings.issuer}/oauth2/authorize",
        "token_endpoint": f"{settings.issuer}/oauth2/token",
    }


async def list_available_scopes() -> dict:
    """Return the list of available OAuth scopes.

    This endpoint helps frontend components (like scope pickers) know
    which scopes are available for selection.
    """
    return {
        "scopes": FIRST_PARTY_OAUTH_SCOPES.split(),
    }
