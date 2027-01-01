"""Pure steps of the OAuth2 authorization endpoint.

Extracted from ``api/oauth_authorize.py`` (CLEAN-09). The router keeps
form parsing, error redirects, HTTP responses and the session-cookie
work; these helpers only build values or report a rejection reason.
"""

from dataclasses import dataclass
from typing import List, Literal, Optional

from authglow.core.config import Settings
from authglow.core.json_types import JsonDict
from authglow.models.audit_events import AuditEventType
from authglow.models.audit_metadata import AuthorizationCodeMetadata
from authglow.models.oauth_client import OAuth2Client
from authglow.models.user import User
from authglow.services.audit import AuditService
from authglow.services.oauth.authorize_auth import (
    AuthorizeContext,
    ensure_can_authenticate,
)
from authglow.services.oauth.resource_binding import (
    consent_scope_items,
    is_bound_value,
    resource_card_payload,
)
from authglow.services.oauth2 import OAuth2Service
from authglow.services.par import PushedAuthorizationService
from authglow.services.session import SessionService

_SCOPE_LABELS = {
    "openid": "Verify your identity",
    "profile": "Access your profile information (name, picture)",
    "email": "Access your email address",
    "offline_access": "Allow offline access (refresh tokens)",
    "read": "Read access to your data",
    "write": "Write access to your data",
}


@dataclass(frozen=True)
class PushedRequest:
    """Front-channel parameters stored by a PAR request (RFC 9126)."""

    response_type: Optional[str]
    scope: str
    state: Optional[str]
    code_challenge: Optional[str]
    code_challenge_method: Optional[str]
    nonce: Optional[str]
    prompt: Optional[str]
    max_age: Optional[int]
    claims: Optional[str]
    resource_server_id: Optional[str] = None
    resource_uri: Optional[str] = None


async def resolve_pushed_request(
    par_service: PushedAuthorizationService,
    client_id: str,
    request_uri: str,
) -> Optional[PushedRequest]:
    """Consume a ``request_uri`` and return its stored parameters.

    ``None`` means unknown, expired, already used, or bound to another
    client; the router turns that into the RFC 9126 error redirect.
    """
    par = await par_service.consume_request(client_id, request_uri)
    if par is None:
        return None
    return PushedRequest(
        response_type=par.response_type,
        scope=par.scope,
        state=par.state,
        code_challenge=par.code_challenge,
        code_challenge_method=par.code_challenge_method,
        nonce=par.nonce,
        prompt=par.prompt,
        max_age=par.max_age,
        claims=par.claims,
        resource_server_id=(
            par.resource_server_id if is_bound_value(par.resource_server_id) else None
        ),
        resource_uri=par.resource_uri if is_bound_value(par.resource_uri) else None,
    )


def validate_pkce(
    settings: Settings,
    client: OAuth2Client,
    code_challenge: Optional[str],
    code_challenge_method: Optional[str] = "S256",
) -> Optional[str]:
    """Return the rejection message when PKCE is missing/non-S256, else ``None``.

    The router raises the 400 with the returned text, preserving the
    historical error messages. PKCE S256 is mandatory for all clients
    (including confidential ones): ``plain`` and an absent method on a
    provided challenge are rejected at authorization time.
    """
    if not code_challenge:
        if client.require_pkce:
            return "PKCE is required for this client, but code_challenge was not provided."
        return "PKCE is required for all OAuth 2.0 clients (RFC 7636, Security BCP)."
    if code_challenge_method != "S256":
        return "PKCE code_challenge_method must be S256 (RFC 7636, Security BCP)."
    return None


async def build_authorization_result(
    *,
    oauth2_service: OAuth2Service,
    audit_service: AuditService,
    client_id: str,
    user: User,
    redirect_uri: str,
    scope: str,
    code_challenge: Optional[str],
    code_challenge_method: Optional[str],
    nonce: Optional[str],
    state: Optional[str],
    acr: Optional[str],
    amr: List[str],
    claims: Optional[JsonDict],
    client_ip: Optional[str],
    user_agent: Optional[str],
    resource_server_id: Optional[str] = None,
    resource_uri: Optional[str] = None,
) -> str:
    """Create the authorization code and audit its issuance.

    Returns the code; building the redirect URL stays in the router,
    which owns the HTTP response.
    """
    extra_bound: dict = {}
    if resource_server_id is not None and resource_uri is not None:
        extra_bound = {
            "resource_server_id": resource_server_id,
            "resource_uri": resource_uri,
        }
    auth_code = await oauth2_service.create_authorization_code(
        client_id=client_id,
        user_id=user.id,
        redirect_uri=redirect_uri,
        scope=scope,
        code_challenge=code_challenge,
        code_challenge_method=code_challenge_method,
        nonce=nonce,
        acr=acr,
        amr=amr,
        state=state,
        requested_claims=claims,
        **extra_bound,
    )
    await audit_service.log_event(
        event_type=AuditEventType.AUTHORIZATION_CODE_ISSUED,
        user_id=user.id,
        email=user.email,
        client_id=client_id,
        ip_address=client_ip,
        user_agent=user_agent,
        metadata=AuthorizationCodeMetadata(
            code_id=auth_code.code,
            client_id=client_id,
            redirect_uri=redirect_uri,
            scopes=scope.split() if scope else ["read"],
            pkce_method=code_challenge_method,
            nonce=nonce,
            acr_values=[acr] if acr else [],
            amr=amr,
            auth_time=user.last_login,
        ),
    )
    return auth_code.code


def build_consent_payload(
    client: OAuth2Client,
    scope: str,
    *,
    resource_server: object | None = None,
    client_id: Optional[str] = None,
) -> JsonDict:
    """The client/scopes part of the consent-screen response."""
    requested = scope.split() if scope else ["read"]
    scope_items = consent_scope_items(requested, resource_server)  # type: ignore[arg-type]
    payload: JsonDict = {
        "client_name": client.client_name,
        "client_description": client.description,
        "client_logo_uri": client.logo_uri,
        "client_homepage_uri": client.homepage_uri,
        "client_terms_uri": client.terms_uri,
        "client_privacy_uri": client.privacy_uri,
        "branding": client.branding.model_dump() if client.branding else None,
        "scopes": scope_items,
    }
    if resource_server is not None:
        if client_id is not None:
            payload["client_id"] = client_id
        payload["resource"] = resource_card_payload(resource_server)  # type: ignore[arg-type]
    return payload


@dataclass(frozen=True)
class SilentAuthorization:
    """Outcome of ``prompt=none``: a silently minted code or a refusal."""

    kind: Literal["code", "login_required", "consent_required"]
    code: Optional[str] = None


@dataclass(frozen=True)
class AuthorizationDecision:
    """Final consent/code decision: a minted code or a consent session."""

    code: Optional[str] = None
    consent_session_token: Optional[str] = None


async def has_client_consent(
    *,
    user_id: str,
    client_id: str,
    scope: str,
    resource_server_id: Optional[str] = None,
) -> bool:
    """Whether an on-record consent already covers ``scope``.

    The service is imported here on purpose: tests patch the class on
    ``authglow.services.oauth_consent``.
    """
    from authglow.services.oauth_consent import OAuth2ConsentService

    kwargs: dict = {}
    if resource_server_id is not None:
        kwargs["resource_server_id"] = resource_server_id
    has_consent, _ = await OAuth2ConsentService().check_consent(
        user_id=user_id,
        client_id=client_id,
        required_scopes=scope.split() if scope else ["read"],
        **kwargs,
    )
    return has_consent


async def authorize_silently(
    ctx: AuthorizeContext,
    *,
    oauth2_service: OAuth2Service,
    user: Optional[User],
    acr: Optional[str] = None,
    amr: Optional[List[str]] = None,
) -> SilentAuthorization:
    """Serve ``prompt=none`` without any interaction (OIDC Core §3.1.2).

    No audit event is emitted on this path — the historical behavior is
    preserved. A client that requires consent but has no covering grant
    yields ``consent_required`` instead of showing the screen.
    """
    if user is None:
        return SilentAuthorization(kind="login_required")

    ensure_can_authenticate(user)

    bound = is_bound_value(ctx.resource_server_id)
    consent_required = bool(ctx.client.require_consent) or bound
    if consent_required and not await has_client_consent(
        user_id=user.id,
        client_id=ctx.client_id,
        scope=ctx.scope,
        resource_server_id=ctx.resource_server_id if bound else None,
    ):
        return SilentAuthorization(kind="consent_required")

    extra_bound: dict = {}
    if bound and is_bound_value(ctx.resource_uri):
        extra_bound = {
            "resource_server_id": ctx.resource_server_id,
            "resource_uri": ctx.resource_uri,
        }
    auth_code = await oauth2_service.create_authorization_code(
        client_id=ctx.client_id,
        user_id=user.id,
        redirect_uri=ctx.redirect_uri,
        scope=ctx.scope,
        code_challenge=ctx.code_challenge,
        code_challenge_method=ctx.code_challenge_method,
        nonce=ctx.nonce,
        state=ctx.state,
        requested_claims=ctx.claims,
        acr=acr,
        amr=amr,
        **extra_bound,
    )
    return SilentAuthorization(kind="code", code=auth_code.code)


async def resolve_authorization(
    ctx: AuthorizeContext,
    *,
    user: User,
    acr: Optional[str],
    amr: Optional[List[str]],
    oauth2_service: OAuth2Service,
    session_service: SessionService,
    audit_service: AuditService,
) -> AuthorizationDecision:
    """Mint the code when consent is covered, else open a consent session."""
    bound = is_bound_value(ctx.resource_server_id)
    if "consent" not in ctx.prompts:
        consent_required = bool(ctx.client.require_consent) or bound
        has_consent = not consent_required or await has_client_consent(
            user_id=user.id,
            client_id=ctx.client_id,
            scope=ctx.scope,
            resource_server_id=ctx.resource_server_id if bound else None,
        )
        if has_consent:
            code = await build_authorization_result(
                oauth2_service=oauth2_service,
                audit_service=audit_service,
                client_id=ctx.client_id,
                user=user,
                redirect_uri=ctx.redirect_uri,
                scope=ctx.scope,
                code_challenge=ctx.code_challenge,
                code_challenge_method=ctx.code_challenge_method,
                nonce=ctx.nonce,
                state=ctx.state,
                acr=acr,
                amr=amr or [],
                claims=ctx.claims,
                client_ip=ctx.client_ip,
                user_agent=ctx.user_agent,
                resource_server_id=ctx.resource_server_id if bound else None,
                resource_uri=ctx.resource_uri if bound else None,
            )
            return AuthorizationDecision(code=code)

    session_kwargs: dict = {}
    if bound and is_bound_value(ctx.resource_uri):
        session_kwargs = {
            "resource_server_id": ctx.resource_server_id,
            "resource_uri": ctx.resource_uri,
        }
    consent_session = await session_service.create_consent_session(
        user_id=user.id,
        client_id=ctx.client_id,
        redirect_uri=ctx.redirect_uri,
        scope=ctx.scope,
        state=ctx.state,
        code_challenge=ctx.code_challenge,
        code_challenge_method=ctx.code_challenge_method,
        nonce=ctx.nonce,
        **session_kwargs,
    )
    return AuthorizationDecision(consent_session_token=consent_session["session_token"])
