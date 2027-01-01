"""Front-channel validation for the OAuth2 authorization endpoint.

Extracted from ``api/oauth_authorize.py`` (CLEAN-09, step 2b) and
extended in step 2c with the ``id_token_hint`` pre-identification and the
parsing of ``prompt`` and ``claims``. The router keeps every HTTP
response: this module either returns the resolved
``AuthorizeContext`` or raises an error the router renders, preserving
the historical order of the gates and their messages.
"""

from typing import FrozenSet, List, Optional

from authglow.api.oauth_errors import OAuth2Error
from authglow.api.oauth_helpers import (
    _first_party_oauth_client,
    _validate_state,
)
from authglow.core.config import Settings
from authglow.core.json_types import JsonDict
from authglow.core.jwt_singleton import get_jwt_service
from authglow.services.cimd import CIMDResolutionError
from authglow.services.oauth.authorize_auth import AuthorizeContext
from authglow.services.oauth.client_resolver import resolve_protocol_client
from authglow.services.oauth.authorize_flow import (
    resolve_pushed_request,
    validate_pkce,
)
from authglow.services.oauth.resource_binding import (
    ResourceBindingError,
    canonicalize_resource_values,
    evaluate_bound_transaction,
    is_bound_value,
    resolve_bound_authorization,
)
from authglow.services.oauth2 import OAuth2Service
from authglow.services.oidc_claims import (
    ClaimsParameterError,
    parse_claims_parameter,
)
from authglow.services.par import PushedAuthorizationService
from authglow.services.user import UserService

_VALID_PROMPT_VALUES = {"none", "login", "consent", "select_account"}


class AuthorizeRedirectError(Exception):
    """Report the failure by redirecting back to the client (RFC 6749)."""

    def __init__(self, error: str, description: str, state: Optional[str]) -> None:
        super().__init__(description)
        self.error = error
        self.description = description
        self.state = state


class AuthorizeHttpError(Exception):
    """Report the failure as a JSON 400 (not redirectable, or pre-redirect)."""

    def __init__(
        self,
        detail: str,
        status_code: int = 400,
        *,
        error: Optional[str] = None,
        error_description: Optional[str] = None,
    ) -> None:
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code
        self.error = error
        self.error_description = error_description or detail


def _cimd_authorize_error(exc: CIMDResolutionError) -> AuthorizeHttpError:
    if exc.terminal:
        return AuthorizeHttpError(
            "Invalid client",
            400,
            error="invalid_client",
            error_description="Invalid client",
        )
    return AuthorizeHttpError(
        "Client metadata is temporarily unavailable",
        503,
        error="temporarily_unavailable",
        error_description="Client metadata is temporarily unavailable",
    )


def _oauth_authorize_error(exc: OAuth2Error) -> AuthorizeHttpError:
    body = exc.body if isinstance(exc.body, dict) else {}
    error = body.get("error") or getattr(exc, "error", "invalid_client")
    description = body.get("error_description") or (
        "Client metadata is temporarily unavailable"
        if error == "temporarily_unavailable"
        else "Invalid client"
    )
    return AuthorizeHttpError(
        str(description),
        int(getattr(exc, "status_code", 400) or 400),
        error=str(error),
        error_description=str(description),
    )


async def prepare_authorize_request(
    *,
    settings: Settings,
    oauth2_service: OAuth2Service,
    par_service: PushedAuthorizationService,
    storage: UserService,
    client_id: str,
    redirect_uri: str,
    response_type: Optional[str],
    scope: str,
    state: Optional[str],
    code_challenge: Optional[str],
    code_challenge_method: Optional[str],
    nonce: Optional[str],
    prompt: Optional[str],
    max_age: Optional[int],
    claims: Optional[str],
    id_token_hint: Optional[str],
    request_uri: Optional[str],
    jar_request: Optional[str],
    response_mode: Optional[str],
    email: Optional[str],
    client_ip: Optional[str],
    user_agent: Optional[str],
    resource: Optional[List[str]] = None,
) -> AuthorizeContext:
    """Validate the client, redirect URI, PAR/PKCE, state, type and scope.

    Then resolve ``id_token_hint`` into an email, parse ``prompt`` and
    ``claims``, and return everything the later stages need.
    """
    # Verify client and redirect_uri before processing login.
    try:
        resolved = await resolve_protocol_client(
            settings,
            client_id,
            storage=oauth2_service.client_storage,
            first_party_builder=_first_party_oauth_client,
        )
    except CIMDResolutionError as exc:
        raise _cimd_authorize_error(exc) from exc
    client = resolved.client if resolved is not None else None
    if not client:
        raise AuthorizeHttpError("Invalid client_id")
    if not getattr(client, "is_active", True):
        raise AuthorizeHttpError("Invalid client_id")

    try:
        redirect_ok = await oauth2_service.verify_redirect_uri(client_id, redirect_uri)
    except OAuth2Error as exc:
        raise _oauth_authorize_error(exc) from exc
    if not redirect_ok:
        raise AuthorizeHttpError("Invalid redirect_uri")

    # OA-502: JAR (``request=``) is not supported — PAR is the only
    # integrity-protected path (FAPI 2.0 direction). Reject explicitly
    # via redirect, never silently ignore. ``response_mode``: only
    # ``query`` is emitted; anything else (e.g. ``form_post``) is
    # rejected — advertised modes stay exactly what is shipped (OA-202).
    if jar_request is not None:
        # OIDC Core §3.1.2.6: an unsupported ``request`` parameter MUST be
        # answered with ``request_not_supported`` (not generic invalid_request).
        raise AuthorizeRedirectError(
            error="request_not_supported",
            description=(
                "JWT-secured request objects ('request=') are not supported. "
                "Push the request via POST /oauth2/par (RFC 9126) instead."
            ),
            state=_validate_state(state, settings.oauth2_state_min_length),
        )
    if response_mode is not None and response_mode != "query":
        raise AuthorizeRedirectError(
            error="invalid_request",
            description="Unsupported response_mode. Only 'query' is supported.",
            state=_validate_state(state, settings.oauth2_state_min_length),
        )

    # OA-501 (RFC 9126): a pushed ``request_uri`` replaces the
    # individual front-channel parameters with the stored ones. It
    # resolves here — before the PKCE gates — so the gates evaluate
    # the pushed values, not the (absent) form ones. The stored
    # ``redirect_uri`` was validated at push time against the same
    # client; the presented ``client_id`` must own the request
    # (binding), and consumption is single-use.
    pushed_resource_server_id: Optional[str] = None
    pushed_resource_uri: Optional[str] = None
    if request_uri is not None:
        pushed = await resolve_pushed_request(par_service, client_id, request_uri)
        if pushed is None:
            raise AuthorizeRedirectError(
                error="invalid_request",
                description=(
                    "Unknown, expired, already-used, or foreign "
                    "request_uri (RFC 9126). Push a fresh request."
                ),
                state=_validate_state(state, settings.oauth2_state_min_length),
            )
        response_type = pushed.response_type
        scope = pushed.scope
        state = pushed.state
        code_challenge = pushed.code_challenge
        code_challenge_method = pushed.code_challenge_method
        nonce = pushed.nonce
        prompt = pushed.prompt
        max_age = pushed.max_age
        claims = pushed.claims
        pushed_resource_server_id = pushed.resource_server_id
        pushed_resource_uri = pushed.resource_uri
    elif getattr(client, "require_par", False):
        raise AuthorizeRedirectError(
            error="invalid_request",
            description=(
                "This client requires a pushed request_uri "
                "(RFC 9126, FAPI). Push the request first."
            ),
            state=_validate_state(state, settings.oauth2_state_min_length),
        )

    pkce_error = validate_pkce(settings, client, code_challenge, code_challenge_method)
    if pkce_error:
        raise AuthorizeHttpError(pkce_error)

    # OA-201: ``state`` is RECOMMENDED, not required (RFC 6749
    # §4.1.2.1). A valid state is echoed back verbatim everywhere
    # below; a missing state simply completes without echo, while a
    # present-but-weak state is rejected via redirect (never echoed,
    # never a bare JSON oracle). Single choke point — every ``state=``
    # below takes ``valid_state``.
    valid_state = _validate_state(state, settings.oauth2_state_min_length)

    # A5 / RFC 6749 §4.1.2.1 + OIDC Core §3.1.2.1: with client_id and
    # redirect_uri validated, further request errors are reported by
    # redirecting back with ``error``/``error_description``.
    # ``response_type`` is REQUIRED (OIDC Core §3.1.2.1); a missing value
    # is ``invalid_request``, any explicit non-``code`` value (implicit,
    # hybrid) is ``unsupported_response_type``. The first-party SPA always
    # sends ``response_type=code``.
    if not response_type:
        raise AuthorizeRedirectError(
            error="invalid_request",
            description="The response_type parameter is required.",
            state=valid_state,
        )
    if response_type != "code":
        raise AuthorizeRedirectError(
            error="unsupported_response_type",
            description="Only the 'code' response_type is supported (implicit flow disabled).",
            state=valid_state,
        )

    # OA-201 (ex VAPT-044 hard gate): a PRESENT but weak state
    # (too short/long, unsafe charset) loses CSRF protection and
    # risks redirect/audit injection (RFC 6819 §4.4.1.8, RFC 9700).
    # It is refused via redirect — never echoed, never a JSON 400.
    # Clients should send ``secrets.token_urlsafe(32)``; an absent
    # state completes normally (the client simply forgoes CSRF
    # binding — its choice, per RFC 6749). An empty string counts
    # as absent (the first-party SPA always sends the field).
    if state and valid_state is None:
        raise AuthorizeRedirectError(
            error="invalid_request",
            description=(
                "The state parameter must be an opaque nonce of at least "
                f"{settings.oauth2_state_min_length} characters (RFC 6819 §4.4.1.8, RFC 9700 "
                "OAuth 2.0 Security BCP). Generate a fresh value with "
                "secrets.token_urlsafe(32) and retry."
            ),
            state=None,
        )

    requested_scopes = scope.split() if scope else []
    bound_resource_server_id: Optional[str] = None
    bound_resource_uri: Optional[str] = None
    bound_resource_server = None

    stored_bound = is_bound_value(pushed_resource_server_id) and is_bound_value(
        pushed_resource_uri
    )
    if request_uri is not None and (
        is_bound_value(pushed_resource_server_id) != is_bound_value(pushed_resource_uri)
    ):
        raise AuthorizeRedirectError(
            error="invalid_target",
            description="Invalid or unknown resource",
            state=valid_state,
        )

    if request_uri is not None and stored_bound:
        bound_resource_server_id = pushed_resource_server_id
        bound_resource_uri = pushed_resource_uri
        if resource:
            try:
                supplied = canonicalize_resource_values(resource, settings)
            except ResourceBindingError as exc:
                raise AuthorizeRedirectError(
                    error=exc.error, description=exc.description, state=valid_state
                ) from exc
            if supplied != bound_resource_uri:
                raise AuthorizeRedirectError(
                    error="invalid_target",
                    description="Invalid or unknown resource",
                    state=valid_state,
                )
        if getattr(client, "dpop_bound", None) is True:
            raise AuthorizeRedirectError(
                error="invalid_request",
                description="DPoP is not supported for resource-bound flows",
                state=valid_state,
            )
        try:
            decision = await evaluate_bound_transaction(
                settings,
                stored_resource_server_id=bound_resource_server_id,
                stored_resource_uri=bound_resource_uri,
                resource_values=[bound_resource_uri],
                client_id=client_id,
                requested_scopes=requested_scopes,
                flow="user",
                allow_oidc_control=True,
            )
        except ResourceBindingError as exc:
            raise AuthorizeRedirectError(
                error=exc.error, description=exc.description, state=valid_state
            ) from exc
        bound_resource_server = decision.resource_server
        validated_scope = " ".join(decision.allowed_scopes)
    elif request_uri is not None:
        # Pushed legacy request: a resource parameter cannot upgrade it.
        if resource:
            raise AuthorizeRedirectError(
                error="invalid_target",
                description="Invalid or unknown resource",
                state=valid_state,
            )
        try:
            processed_scopes = await oauth2_service.process_scopes(client_id, requested_scopes)
            validated_scope = " ".join(processed_scopes)
        except ValueError as exc:
            raise AuthorizeHttpError("Invalid scope") from exc
        except OAuth2Error as exc:
            raise _oauth_authorize_error(exc) from exc
    else:
        try:
            decision = await resolve_bound_authorization(
                settings,
                resource,
                client_id=client_id,
                requested_scopes=requested_scopes,
                flow="user",
                allow_oidc_control=True,
            )
        except ResourceBindingError as exc:
            raise AuthorizeRedirectError(
                error=exc.error, description=exc.description, state=valid_state
            ) from exc
        if decision is None:
            try:
                processed_scopes = await oauth2_service.process_scopes(
                    client_id, requested_scopes
                )
                validated_scope = " ".join(processed_scopes)
            except ValueError as exc:
                raise AuthorizeHttpError("Invalid scope") from exc
            except OAuth2Error as exc:
                raise _oauth_authorize_error(exc) from exc
        else:
            if getattr(client, "dpop_bound", None) is True:
                raise AuthorizeRedirectError(
                    error="invalid_request",
                    description="DPoP is not supported for resource-bound flows",
                    state=valid_state,
                )
            bound_resource_server = decision.resource_server
            bound_resource_server_id = decision.resource_server_id
            bound_resource_uri = decision.resource_uri
            validated_scope = " ".join(decision.allowed_scopes)

    email = await _apply_id_token_hint(storage, client_id, id_token_hint, email)
    prompts = _parse_prompts(prompt)
    parsed_claims = _parse_claims(claims)

    return AuthorizeContext(
        client=client,
        client_id=client_id,
        redirect_uri=redirect_uri,
        scope=validated_scope,
        state=valid_state,
        code_challenge=code_challenge,
        code_challenge_method=code_challenge_method,
        nonce=nonce,
        max_age=max_age,
        prompts=prompts,
        claims=parsed_claims,
        email=email,
        client_ip=client_ip,
        user_agent=user_agent,
        resource_server_id=bound_resource_server_id,
        resource_uri=bound_resource_uri,
        resource_server=bound_resource_server,
    )


async def _apply_id_token_hint(
    storage: UserService,
    client_id: str,
    id_token_hint: Optional[str],
    email: Optional[str],
) -> Optional[str]:
    """Pre-identify the user from ``id_token_hint`` (OIDC Core §3.1.2.1).

    An invalid or foreign hint is silently ignored; the explicit
    ``email`` always wins.
    """
    if not id_token_hint:
        return email
    try:
        jwt_svc = await get_jwt_service()
        hint_token = jwt_svc.decode_id_token(id_token_hint, expected_aud=client_id)
        if hint_token and not email:
            hint_user = await storage.get_user(hint_token.sub)
            if hint_user:
                return hint_user.email
    except Exception:
        pass
    return email


def _parse_prompts(prompt: Optional[str]) -> FrozenSet[str]:
    """Parse ``prompt`` (OIDC Core §3.1.2) into its values."""
    if not prompt:
        return frozenset()

    prompts = frozenset(prompt.split())
    invalid = prompts - _VALID_PROMPT_VALUES
    if invalid:
        raise AuthorizeHttpError(
            f"Invalid prompt value(s): {', '.join(sorted(invalid))}. "
            "Allowed: none, login, consent, select_account."
        )
    if "none" in prompts and len(prompts) > 1:
        raise AuthorizeHttpError("'none' cannot be combined with other prompt values.")
    return prompts


def _parse_claims(claims: Optional[str]) -> Optional[JsonDict]:
    """Parse the ``claims`` request parameter (OIDC Core §5.5)."""
    try:
        return parse_claims_parameter(claims)
    except ClaimsParameterError as exc:
        raise AuthorizeHttpError(str(exc)) from exc
