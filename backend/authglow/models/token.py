"""Token data models."""

import secrets
from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, Field

from authglow.core.datetime import utcnow
from authglow.core.json_types import JsonDict


class Token(BaseModel):
    """OAuth2 token response.

    ``refresh_token`` is present only when the ``offline_access`` scope
    was granted (OIDC Core §11, OA-304) — without it the response is
    access-token-only (plus ``id_token`` for ``openid``), with no error.
    """

    access_token: str
    token_type: str = "Bearer"
    expires_in: int
    refresh_token: Optional[str] = None  # Only with granted ``offline_access``.
    scope: Optional[str] = None
    id_token: Optional[str] = None  # OpenID Connect ID token
    password_expired: bool = False


class TokenData(BaseModel):
    """Data stored in JWT token."""

    sub: str  # user id
    email: Optional[str] = None
    scopes: List[str] = Field(default_factory=list)
    exp: datetime
    iat: datetime
    token_type: str = "access"  # access or refresh
    jti: Optional[str] = None  # JWT ID for revocation blacklist
    aud: Optional[str] = None  # audience — client_id for ID tokens, RP-initiated logout
    azp: Optional[str] = (
        None  # authorized party (OIDC Core §2) — the OAuth2 client that requested the token
    )
    # Authoritative OAuth client identity on resource-bound and
    # client_credentials tokens (reserved claim).
    client_id: Optional[str] = None
    # JOSE header ``typ`` of the decoded token (e.g. at+jwt / JWT).
    typ: Optional[str] = None
    # T.3 / RFC 9449 / RFC 7800: ``cnf`` confirmation claim binds the
    # token to a specific key. Present for DPoP-bound tokens
    # (e.g. ``{"jkt": "<thumbprint>"}``). ``None`` for legacy bearer.
    cnf: Optional[JsonDict] = None
    # OIDC authentication context carried on the browser session token so
    # cookie-authenticated authorization requests keep ``acr`` / ``amr``.
    acr: Optional[str] = None
    amr: Optional[List[str]] = None
    # All other claims emitted by the claim policy land here as
    # a free-form dict so the consumer (resource server, UI)
    # can iterate over them without the JWT layer having to
    # model each one. Reserved claims (iss, sub, exp, ...) are
    # kept on the typed fields above and never duplicated.
    extra_claims: Optional[JsonDict] = None


class AuthorizationCode(BaseModel):
    """OAuth2 authorization code (stored temporarily)."""

    code: str = Field(default_factory=lambda: secrets.token_urlsafe(32))
    client_id: str
    user_id: str
    redirect_uri: str
    scope: str
    created_at: datetime = Field(default_factory=utcnow)
    expires_at: datetime
    used: bool = False

    # PKCE support
    code_challenge: Optional[str] = None
    code_challenge_method: Optional[str] = None

    # OIDC support
    nonce: Optional[str] = None
    state: Optional[str] = None

    # acr/amr — OIDC authentication context
    acr: Optional[str] = None
    amr: Optional[List[str]] = None

    # OIDC Core §5.5 — ``claims`` request parameter, stored as the
    # parsed JSON object. The token endpoint applies the
    # ``id_token`` portion when minting the ID token, and the
    # ``/oauth2/userinfo`` endpoint applies the ``userinfo``
    # portion. ``None`` when the client did not send a
    # ``claims`` parameter (the legacy / common case).
    requested_claims: Optional[JsonDict] = None

    # Token bound to this code, recorded after redemption so a later reuse
    # attempt can revoke the previously issued access token (RFC 9700).
    issued_access_token_jti: Optional[str] = None

    # Resource binding (RFC 8707). Both None = legacy flow.
    resource_server_id: Optional[str] = None
    resource_uri: Optional[str] = None


class DeviceAuthorization(BaseModel):
    """OAuth 2.0 Device Authorization Grant (RFC 8628).

    Stored temporarily while the user completes the
    browser-based approval flow on a secondary device.
    """

    device_code: str = Field(default_factory=lambda: secrets.token_urlsafe(32))
    user_code: str  # 8-char human-friendly code, set by the service
    client_id: str
    scope: str
    verification_uri: str
    expires_at: datetime
    interval: int = 5  # minimum polling interval in seconds
    status: str = "pending"  # pending | authorized | denied | expired
    user_id: Optional[str] = None
    authorized_at: Optional[datetime] = None
    last_poll_at: Optional[datetime] = None
    created_at: datetime = Field(default_factory=utcnow)
    resource_server_id: Optional[str] = None
    resource_uri: Optional[str] = None


class OAuth2AuthorizationRequest(BaseModel):
    """OAuth2 authorization request parameters."""

    response_type: str = "code"
    client_id: str
    redirect_uri: str
    scope: Optional[str] = "read"
    state: Optional[str] = None


class OAuth2TokenRequest(BaseModel):
    """OAuth2 token request parameters."""

    grant_type: str
    code: Optional[str] = None  # For authorization_code
    redirect_uri: Optional[str] = None  # For authorization_code
    client_id: Optional[str] = None  # For client_credentials
    client_secret: Optional[str] = None  # For client_credentials
    refresh_token: Optional[str] = None  # For refresh_token
    scope: Optional[str] = None
