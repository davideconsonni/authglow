"""Shared OAuth2/OIDC HTTP helpers.

Cookie plumbing, client-credential extraction, ``state`` validation and
authorization-response redirect builders used by several routers.
Kept out of ``api/auth.py`` so the router does not double as a utility
module.
"""

import base64
import re
from datetime import datetime, timezone
from typing import Optional, Tuple
from urllib.parse import unquote, urlencode

from fastapi import Request, Response
from fastapi.responses import RedirectResponse

from authglow.core.config import Settings, get_settings
from authglow.models.oauth_client import OAuth2Client
from authglow.services.oauth_client import first_party_oauth_client


def _suspension_detail(suspended_until: datetime) -> dict:
    """Structured 423 payload the frontend renders as a local-time message."""
    return {
        "error": "account_suspended",
        "suspended_until": suspended_until.astimezone(timezone.utc).isoformat(),
    }


def _first_party_oauth_client(settings: Settings) -> OAuth2Client:
    """Build the configured public client used by the AuthGlow dashboard.

    Delegates to the service-layer builder (single source of truth —
    the same function used by the startup auto-persistence).
    """
    return first_party_oauth_client(settings)


def _cookie_kwargs(settings: Settings) -> dict:
    """Build standard kwargs for httpOnly auth cookies."""
    kw: dict = {
        "httponly": True,
        "secure": settings.auth_cookie_secure,
        "samesite": settings.auth_cookie_samesite,
        "path": settings.auth_cookie_path,
    }
    if settings.auth_cookie_domain:
        kw["domain"] = settings.auth_cookie_domain
    return kw


def _set_auth_cookies(
    response: Response,
    access_token: str,
    refresh_token: Optional[str],
    settings: Settings,
) -> None:
    """Set httpOnly auth cookies on the response."""
    kw = _cookie_kwargs(settings)
    response.set_cookie(
        key=settings.auth_cookie_access_name,
        value=access_token,
        max_age=settings.access_token_expire_minutes * 60,
        **kw,
    )
    if refresh_token:
        response.set_cookie(
            key=settings.auth_cookie_refresh_name,
            value=refresh_token,
            max_age=settings.refresh_token_expire_days * 86400,
            **kw,
        )


def _clear_auth_cookies(response: Response, settings: Settings) -> None:
    """Clear all auth cookies on every known path."""
    for path in ("/", settings.auth_cookie_path):
        kw = _cookie_kwargs(settings) | {"path": path}
        response.delete_cookie(settings.auth_cookie_access_name, **kw)
        response.delete_cookie(settings.auth_cookie_refresh_name, **kw)


def _extract_basic_auth(request: Request) -> Tuple[Optional[str], Optional[str]]:
    """Extract client_id and client_secret from HTTP Basic Auth header.

    Per RFC 6749 Section 2.3.1, clients MAY use HTTP Basic authentication.
    Format: Authorization: Basic base64(client_id:client_secret)
    """
    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Basic "):
        return None, None

    try:
        decoded = base64.b64decode(auth_header[6:]).decode("utf-8")
        if ":" not in decoded:
            return None, None
        cid, csec = decoded.split(":", 1)
        # RFC 6749 §2.3.1: client_id and client_secret are
        # ``application/x-www-form-urlencoded`` before being combined
        # into the Basic credentials — decode both sides before use.
        return unquote(cid), unquote(csec)
    except Exception:
        return None, None


def _extract_bearer_auth(request: Request) -> Optional[str]:
    """Extract a Bearer token from the ``Authorization`` header.

    Used by T.2 to support ``client_assertion`` JWTs on the
    DCR Management endpoints (RFC 7521 §2.2 — the JWT can travel
    in a ``Bearer`` header for HTTP transports that lack a request
    body, e.g. ``GET /oauth2/register/{client_id}``).
    """
    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        return None
    token = auth_header[len("Bearer ") :].strip()
    return token or None


# VAPT-044: minimum length + character set for the OAuth 2.0
# ``state`` parameter. RFC 6819 §4.4.1.8 + RFC 9700 (OAuth 2.0
# Security BCP, July 2025) require the server to validate
# ``state`` is high-entropy to defend against CSRF on the
# authorization-code flow. A short or predictable state is the
# classic Mix-Up / authorization-code-injection vector.
#
# Constants:
#   * ``_MIN_STATE_LEN`` — 16 printable chars. The OAuth 2.0
#     Security BCP recommends ≥ 128 bits of entropy; a 16-char
#     base64url nonce already provides 96 bits and the
#     recommended implementation pattern is a 32-byte
#     ``secrets.token_urlsafe(32)`` which produces 43 chars
#     (192 bits). 16 is the floor — anything shorter is almost
#     certainly a misconfiguration.
#   * ``_MAX_STATE_LEN`` — 512 chars. Defensive cap to prevent
#     a malicious client from forcing the server to
#     URL-encode megabytes of state into the redirect.
#   * ``_STATE_OK`` — printable ASCII excluding whitespace
#     and shell metacharacters. The character set is a
#     superset of "anything a UUID, hex digest, base64url, or
#     ULID might look like" so legitimate clients are never
#     blocked, while the no-whitespace rule protects the
#     audit log + redirect URL from log-injection attacks.
_MIN_STATE_LEN = 16
_MAX_STATE_LEN = 512
# Character-set check only; length bounds are enforced in
# ``_validate_state`` because the floor is configurable via
# ``Settings.oauth2_state_min_length`` (default ``_MIN_STATE_LEN``).
_STATE_OK = re.compile(r"^[A-Za-z0-9_\-.:~+/=]+\Z")


def _validate_state(
    state: Optional[str], min_length: Optional[int] = None
) -> Optional[str]:
    """OA-201 (ex VAPT-044): echo-safety check for ``state``.

    Returns the state unchanged when it is a valid opaque nonce
    (``min_length``..512 chars, safe character set; the floor defaults
    to ``_MIN_STATE_LEN``). Returns ``None`` when the state is missing,
    too short, too long, or contains characters that could break the
    redirect URL or the audit log (whitespace, control chars, shell
    metacharacters).

    The function never raises. Callers echo the return value
    (``None`` simply omits the parameter) and — for a PRESENT
    but invalid state — refuse via redirect without echoing.
    An absent state is not an error (RFC 6749 §4.1.2.1:
    RECOMMENDED, not required).
    """
    if not state:
        return None
    floor = _MIN_STATE_LEN if min_length is None else min_length
    if len(state) < floor or len(state) > _MAX_STATE_LEN:
        return None
    if not _STATE_OK.match(state):
        return None
    return state


def _build_oauth_redirect(redirect_uri: str, **parameters: Optional[str]) -> str:
    """Append OAuth response parameters without changing their values."""
    values = {key: value for key, value in parameters.items() if value is not None}
    if not values:
        return redirect_uri
    separator = "&" if "?" in redirect_uri else "?"
    return f"{redirect_uri}{separator}{urlencode(values)}"


def _oauth_error_redirect(
    redirect_uri: str,
    error: str,
    description: Optional[str] = None,
    state: Optional[str] = None,
) -> RedirectResponse:
    """RFC 6749 §4.1.2.1 error redirect (302 with ``error`` params).

    Used once ``client_id`` + ``redirect_uri`` are validated — every
    later authorization-request failure MUST be reported by
    redirecting back to the client rather than a bare JSON 400.
    A tainted/absent ``state`` is simply not echoed.
    """
    # Defense in depth: never echo a tainted state even if a caller
    # passes one raw — the redirect URL is a reflection sink.
    state = _validate_state(state, get_settings().oauth2_state_min_length)
    return RedirectResponse(
        url=_build_oauth_redirect(
            redirect_uri,
            error=error,
            error_description=description,
            state=state,
            # RFC 9207 §2: every authorization response (success and
            # error) carries ``iss`` so a client talking to multiple
            # authorization servers can attribute the response and
            # mitigate mix-up attacks (FAPI 2.0 prerequisite).
            iss=get_settings().issuer,
        ),
        status_code=302,
    )
