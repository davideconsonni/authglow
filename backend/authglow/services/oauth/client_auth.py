"""Client authentication helpers for the OAuth2 token endpoint.

Extracted from ``api/oauth_shared.py`` (CLEAN-08). Every function
takes values the router has already resolved from the request - never
a Starlette ``Request`` - so the grant handlers can reuse them
without depending on the web framework.

The token endpoint authenticates the client at a different point of
each grant: the device flow resolves the device code *before* client
authentication, while the other flows authenticate first. That
ordering is deliberate and the conformance suite pins it, so these
helpers stay per-call primitives rather than becoming a single
pre-dispatch step.
"""

import inspect
from typing import Any, Optional

import jwt

from authglow.api.oauth_errors import (
    INVALID_CLIENT,
    INVALID_REQUEST,
    UNAUTHORIZED_CLIENT,
    OAuth2Error,
)
from authglow.core import config as config_module
from authglow.core.config import Settings
from authglow.core.json_types import JsonDict
from authglow.models.oauth_client import OAuth2Client
from authglow.services.cimd import CIMDResolutionError
from authglow.services.client_jwt_auth import verify_client_assertion
from authglow.services.oauth.client_resolver import (
    cimd_error_to_oauth,
    resolve_protocol_client,
)
from authglow.services.oauth2 import OAuth2Service
from authglow.services.oauth_client import first_party_oauth_client


def get_settings() -> Settings:
    """Resolve settings at call time.

    The wrapper keeps a module-level ``get_settings`` attribute for
    callers/tests that patch it, while delegating to the config module
    so ``authglow.core.config.get_settings`` patches always apply
    regardless of import order.
    """
    return config_module.get_settings()


async def enforce_grant_allowed(
    oauth2_service: OAuth2Service,
    *,
    client_id: str,
    grant_type: str,
) -> None:
    """RFC 6749 §5.2 ``unauthorized_client`` guard (workstream A4).

    A registered client may only exercise the grant types listed in
    its ``grant_types`` registration. The check existed in
    :meth:`OAuth2Service.verify_grant_type` but was never invoked from
    production code, so any active client could mint tokens through
    any supported grant.     A registration that does not include the grant raises the §5.2
    ``unauthorized_client`` protocol error.
    """
    # ``inspect.isawaitable`` mirrors the MagicMock-tolerant pattern used
    # by ``require_dpop_proof_if_bound``: unit-test doubles often stub
    # ``verify_grant_type`` with a plain MagicMock (sync, truthy).
    # ``Any`` because the call may be a coroutine (production) or a plain
    # value (test doubles) — the variable is re-bound after the await.
    result: Any = oauth2_service.verify_grant_type(client_id, grant_type)
    if inspect.isawaitable(result):
        result = await result
    if result:
        return
    raise OAuth2Error(
        UNAUTHORIZED_CLIENT,
        f"Client is not authorized to use the {grant_type} grant",
        status_code=400,
    )


async def require_dpop_proof_if_bound(
    client: OAuth2Client,
    expected_htm: str,
    dpop_proof: Optional[str],
    expected_htu: Optional[str] = None,
) -> Optional[JsonDict]:
    """Return a ``cnf`` claim if the client is DPoP-bound, else ``None``.

    T.3 / RFC 9449: when ``client.dpop_bound`` is ``True`` the
    caller MUST have supplied a valid DPoP proof JWT in the
    ``DPoP`` header. The function verifies the proof and returns
    the resulting ``cnf`` claim (``{"jkt": "<thumbprint>"}``) so
    the caller can embed it in the access token.

    Raises ``HTTPException(400|401)`` when the client is
    DPoP-bound but the proof is missing or invalid. The
    ``WWW-Authenticate`` header advertises DPoP to the client.
    """
    # ``is True`` (not truthy) so MagicMock-based unit tests that
    # do not set ``dpop_bound`` explicitly default to "off".
    if getattr(client, "dpop_bound", None) is not True:
        return None
    from authglow.services.dpop import (
        build_cnf_claim,
        verify_dpop_proof,
    )

    if not dpop_proof:
        raise OAuth2Error(
            INVALID_REQUEST,
            "DPoP proof is required for this client (token_endpoint_auth_method is DPoP-bound).",
            status_code=400,
            error_code="missing_dpop_proof",
            headers={"WWW-Authenticate": 'DPoP algs="ES256"'},
        )

    # The token endpoint URL is the target the proof declares
    # — RFC 9449 §4.2 htu claim. Callers on another endpoint (the
    # first-party cookie flow, OA-103) pass their own URL explicitly;
    # the default preserves the token-endpoint contract.
    settings_ = get_settings()
    if expected_htu is None:
        expected_htu = f"{settings_.issuer.rstrip('/')}/oauth2/token"

    claims = await verify_dpop_proof(
        dpop_proof,
        expected_htm=expected_htm,
        expected_htu=expected_htu,
    )
    jwk = claims.get("jwk") or jwt.get_unverified_header(dpop_proof).get("jwk")
    if not jwk:
        # Should not happen — verify_dpop_proof already enforces
        # the jwk header — defensive fallback.
        raise OAuth2Error(
            INVALID_REQUEST,
            "DPoP proof is missing the jwk header.",
            status_code=401,
            error_code="missing_jwk",
        )
    return build_cnf_claim(jwk)


async def authenticate_client(
    oauth2_service: OAuth2Service,
    *,
    resolved_client_id: Optional[str],
    resolved_client_secret: Optional[str] = None,
    client_assertion_type: Optional[str] = None,
    client_assertion: Optional[str] = None,
    basic_client_secret: Optional[str] = None,
    form_client_secret: Optional[str] = None,
) -> Optional[OAuth2Client]:
    """Authenticate a client on the token endpoint, dispatching on method.

    Strict ``token_endpoint_auth_method`` enforcement: exactly one
    authentication method per request (RFC 6749 §2.3 — a client
    MUST NOT use more than one method), and the method must match
    the registered one.  T.2: when ``client_assertion_type`` is
    present we delegate to
    :func:`authglow.services.client_jwt_auth.verify_client_assertion`,
    which picks the verifier based on the client's registered
    ``token_endpoint_auth_method``. Otherwise the secret-based path
    (``oauth2_service.verify_client``) applies with the channel
    (Basic header vs form body) passed through for the
    basic/post distinction.

    For the secret path the helper preserves the pre-T.2 error
    contract, expressed as RFC 6749 §5.2 bodies: a confidential
    client with a missing secret is rejected with
    ``invalid_client`` (401) and a public client with a bad
    ``client_id`` is rejected with ``invalid_client`` (400).

    Returns the authenticated :class:`OAuth2Client` when one can be
    located, otherwise ``None``. The caller is responsible for the
    subsequent 401 if the result is ``None``.
    """
    # Derive the channel view when callers still pass the merged
    # secret (legacy call sites): the channel is unknown then and
    # only the JWT-vs-secret downgrade is enforced at this layer
    # (the service re-checks the channel when it knows it).
    if basic_client_secret is None and form_client_secret is None:
        secret_via_basic = False
        secret_via_form = resolved_client_secret is not None
        secret_method: Optional[str] = None
    else:
        secret_via_basic = basic_client_secret is not None
        secret_via_form = form_client_secret is not None
        if secret_via_basic and not secret_via_form:
            secret_method = "client_secret_basic"
            resolved_client_secret = basic_client_secret
        elif secret_via_form and not secret_via_basic:
            secret_method = "client_secret_post"
            resolved_client_secret = form_client_secret
        elif secret_via_basic and secret_via_form:
            raise OAuth2Error(
                INVALID_REQUEST,
                "Only one client authentication method per request",
                status_code=400,
            )
        else:
            secret_method = None

    has_secret = resolved_client_secret is not None
    has_assertion = bool(client_assertion_type or client_assertion)
    if has_secret and has_assertion:
        raise OAuth2Error(
            INVALID_REQUEST,
            "Only one client authentication method per request",
            status_code=400,
        )

    settings = get_settings()

    if has_assertion:
        if not resolved_client_id:
            # JWT-Bearer needs a registered client to find the key.
            raise OAuth2Error(INVALID_REQUEST, "Missing client_id", status_code=400)
        try:
            resolved = await resolve_protocol_client(
                settings,
                resolved_client_id,
                storage=oauth2_service.client_storage,
            )
        except CIMDResolutionError as exc:
            raise cimd_error_to_oauth(exc) from exc
        client = resolved.client if resolved is not None else None
        if not client or not client.is_active:
            raise OAuth2Error(
                INVALID_CLIENT,
                "Client authentication failed (unknown or inactive client).",
                status_code=401,
            )
        if client.token_endpoint_auth_method not in ("client_secret_jwt", "private_key_jwt"):
            raise OAuth2Error(
                INVALID_CLIENT,
                "Client authentication failed (client_assertion not allowed "
                f"for {client.token_endpoint_auth_method}).",
                status_code=401,
            )
        await verify_client_assertion(
            client,
            client_assertion_type=client_assertion_type,
            client_assertion=client_assertion,
        )
        # Update last_used asynchronously — same as legacy path (never for
        # ephemeral CIMD clients, which are not persisted).
        if resolved is None or resolved.source != "cimd":
            await oauth2_service.client_storage.update_last_used(client.client_id)
        return client

    # Secret-based path. We need to know whether the client is
    # confidential before deciding which error to raise — load it
    # first, then either return the client (verify_client path)
    # or raise the 401/400 errors. Public clients with
    # ``is_confidential=False`` do not need a secret.
    if not resolved_client_id:
        return None
    try:
        resolved = await resolve_protocol_client(
            settings,
            resolved_client_id,
            storage=oauth2_service.client_storage,
        )
    except CIMDResolutionError as exc:
        raise cimd_error_to_oauth(exc) from exc
    client = resolved.client if resolved is not None else None
    is_fallback = resolved is not None and resolved.source == "first_party"
    if client is None and resolved_client_id == settings.oauth2_client_id:
        client = first_party_oauth_client(settings)
        is_fallback = True
    is_confidential = (
        bool(getattr(client, "is_confidential", True))
        if client
        else resolved_client_id != settings.oauth2_client_id
    )

    if client is not None and not is_fallback:
        registered = client.token_endpoint_auth_method
        if registered in ("private_key_jwt", "client_secret_jwt") and has_secret:
            raise OAuth2Error(
                INVALID_CLIENT,
                f"Client authentication failed (client_assertion required for {registered}).",
                status_code=401,
            )
        if registered == "none" and has_secret:
            raise OAuth2Error(
                INVALID_CLIENT,
                "Client authentication failed (public client must not send a secret).",
                status_code=401,
            )
        if (
            secret_method is not None
            and registered in ("client_secret_basic", "client_secret_post")
            and secret_method != registered
        ):
            raise OAuth2Error(
                INVALID_CLIENT,
                f"Client authentication failed (registered method is {registered}).",
                status_code=401,
            )

    if is_confidential:
        if not has_secret:
            raise OAuth2Error(
                INVALID_CLIENT,
                "Client authentication required for confidential clients",
                status_code=401,
                headers={"WWW-Authenticate": 'Basic realm="OAuth2"'},
            )
        if not await oauth2_service.verify_client(
            resolved_client_id, resolved_client_secret, auth_method=secret_method
        ):
            raise OAuth2Error(INVALID_CLIENT, "Invalid client credentials", status_code=401)
    else:
        if has_secret:
            raise OAuth2Error(
                INVALID_CLIENT,
                "Client authentication failed (public client must not send a secret).",
                status_code=401,
            )
        if not await oauth2_service.verify_client(resolved_client_id):
            raise OAuth2Error(INVALID_CLIENT, "Invalid client_id", status_code=400)
    return client


def token_client_auth_method(
    *,
    client_secret: Optional[str],
    basic_client_secret: Optional[str],
    client_assertion: Optional[str],
    oauth_client: Optional[OAuth2Client],
) -> str:
    """OA-305: how the client authenticated at the token endpoint.

    Vocabulary: ``client_secret_basic`` (secret only in the Basic
    header), ``client_secret_post`` (secret in the form body),
    the registered ``token_endpoint_auth_method`` for JWT-bearer
    assertions (``client_secret_jwt`` fallback), or ``"none"`` when
    no client authentication was performed at all (public PKCE
    clients, first-party cookie flow). ``"none"`` means "no auth",
    never "unknown" — it is only returned when no credential was
    presented.
    """
    if client_assertion:
        return getattr(oauth_client, "token_endpoint_auth_method", None) or "client_secret_jwt"
    if basic_client_secret and not client_secret:
        return "client_secret_basic"
    if client_secret:
        return "client_secret_post"
    return "none"
