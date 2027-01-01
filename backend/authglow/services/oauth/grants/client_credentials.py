"""``grant_type=client_credentials`` (RFC 6749 §4.4).

Extracted verbatim from ``api/auth.py`` (CLEAN-08): the check order -
credentials presence, client authentication, grant registration,
scopes, DPoP - is the one the conformance suite pins.
"""

from typing import Optional

from authglow.api.oauth_errors import (
    INVALID_CLIENT,
    INVALID_REQUEST,
    INVALID_SCOPE,
    OAuth2Error,
)
from authglow.core.json_types import JsonDict
from authglow.models.audit_events import AuditEventType
from authglow.models.audit_metadata import ClientCredentialsMetadata
from authglow.models.claim_policy import ClaimTarget
from authglow.services.oauth.client_auth import (
    authenticate_client,
    enforce_grant_allowed,
    require_dpop_proof_if_bound,
    token_client_auth_method,
)
from authglow.services.oauth.resource_binding import (
    BoundResourceDecision,
    ResourceBindingError,
    reject_bound_dpop,
    resolve_bound_authorization,
)
from authglow.services.oauth.types import TokenContext, TokenRequest, TokenResult
from authglow.services.resource_server import resolve_bound_access_token_lifetime


async def handle_client_credentials(
    ctx: TokenContext,
    req: TokenRequest,
) -> TokenResult:
    """Issue an access token to a client acting on its own behalf."""
    oauth2_service = ctx.oauth2_service
    settings = ctx.settings

    resolved_client_id = req.client_id or req.basic_client_id
    resolved_client_secret = req.client_secret or req.basic_client_secret

    if not resolved_client_id:
        raise OAuth2Error(INVALID_CLIENT, "Missing client credentials", status_code=400)

    # T.2: JWT-Bearer auth is acceptable for client_credentials
    # (FAPI 2.0 §5.2.2) when ``client_assertion`` is supplied.
    # The legacy secret path still applies when the assertion is
    # absent.
    if req.client_assertion:
        if resolved_client_secret:
            raise OAuth2Error(
                INVALID_REQUEST,
                "Only one client authentication method per request",
                status_code=400,
            )
        oauth_client = await authenticate_client(
            oauth2_service,
            resolved_client_id=resolved_client_id,
            resolved_client_secret=None,
            client_assertion_type=req.client_assertion_type,
            client_assertion=req.client_assertion,
        )
        if not oauth_client:
            raise OAuth2Error(INVALID_CLIENT, "Invalid client credentials", status_code=401)
    else:
        if not resolved_client_secret:
            raise OAuth2Error(INVALID_CLIENT, "Missing client credentials", status_code=400)
        secret_method = (
            "client_secret_basic"
            if req.basic_client_secret and not req.client_secret
            else "client_secret_post"
            if req.client_secret and not req.basic_client_secret
            else None
        )
        if req.basic_client_secret and req.client_secret:
            raise OAuth2Error(
                INVALID_REQUEST,
                "Only one client authentication method per request",
                status_code=400,
            )
        if not await oauth2_service.verify_client(
            resolved_client_id, resolved_client_secret, auth_method=secret_method
        ):
            raise OAuth2Error(INVALID_CLIENT, "Invalid client credentials", status_code=401)

    # A4: the client must be registered for the client_credentials grant.
    await enforce_grant_allowed(
        oauth2_service,
        client_id=resolved_client_id,
        grant_type="client_credentials",
    )

    # Resource binding is opt-in via the presence of ``resource``.
    requested_scopes = req.scope.split() if req.scope else []
    bound_decision: Optional[BoundResourceDecision] = None
    try:
        bound_decision = await resolve_bound_authorization(
            ctx.settings,
            req.resource,
            client_id=resolved_client_id,
            requested_scopes=requested_scopes,
            flow="client_credentials",
            allow_oidc_control=False,
        )
    except ResourceBindingError as exc:
        raise OAuth2Error(exc.error, exc.description, status_code=400) from exc

    if bound_decision is not None:
        validated_scopes = list(bound_decision.allowed_scopes)
    else:
        # Process and validate scopes (legacy)
        try:
            validated_scopes = await oauth2_service.process_scopes(
                resolved_client_id, requested_scopes
            )
        except ValueError as exc:
            raise OAuth2Error(INVALID_SCOPE, "Invalid scope", status_code=400) from exc

    # T.3: DPoP-bound clients must supply a fresh DPoP proof.
    # We re-load the client from storage to check the flag —
    # ``verify_client`` only returns a boolean.
    dpop_bound_client = await oauth2_service.client_storage.get_client(resolved_client_id)
    cc_dpop_cnf: Optional[JsonDict] = None
    if bound_decision is not None:
        try:
            reject_bound_dpop(dpop_bound_client, req.dpop_proof)
        except ResourceBindingError as exc:
            raise OAuth2Error(exc.error, exc.description, status_code=400) from exc
        cc_dpop_cnf = None
    elif dpop_bound_client is not None and getattr(
        dpop_bound_client, "dpop_bound", None
    ) is True:
        cc_dpop_cnf = await require_dpop_proof_if_bound(dpop_bound_client, "POST", req.dpop_proof)

    # Create token for client (no specific user). The claim
    # policy is consulted with ``user=None`` so RBAC and
    # USER_FIELD rules produce no value (no subject to look
    # up) — only STATIC and JWT_META rules can contribute.
    claim_policy_service = ctx.claim_policy_service
    extra_claims = await claim_policy_service.build_claims(
        user=None,
        client_id=resolved_client_id,
        scopes=validated_scopes,
        target=ClaimTarget.ACCESS_TOKEN,
    )

    if bound_decision is not None:
        bound_lifetime = resolve_bound_access_token_lifetime(bound_decision.resource_server)
        cc_token_response = ctx.jwt_service.create_token_response(
            user_id=resolved_client_id,
            email=f"{resolved_client_id}@client.internal",
            scopes=validated_scopes,
            include_refresh=False,
            audience=bound_decision.resource_uri,
            azp=resolved_client_id,
            cnf=None,
            token_type="Bearer",
            extra_claims=extra_claims,
            expires_in=bound_lifetime,
            typ="at+jwt",
            client_id=resolved_client_id,
            include_email=False,
        )
    else:
        cc_token_response = ctx.jwt_service.create_token_response(
            user_id=resolved_client_id,
            email=f"{resolved_client_id}@client.internal",
            scopes=validated_scopes,
            include_refresh=False,
            cnf=cc_dpop_cnf,
            token_type="DPoP" if cc_dpop_cnf else "Bearer",
            extra_claims=extra_claims,
            client_id=resolved_client_id,
        )

    # Audit: client credentials token issued
    cc_token_data = await ctx.jwt_service.decode_token(cc_token_response.access_token)
    cc_token_id = cc_token_data.jti if cc_token_data and cc_token_data.jti else "unknown"
    # OA-305: same helper as every other token-endpoint branch.
    # Identical outputs when a secret/assertion is present; a
    # secret-less public client now logs "none" instead of the
    # misleading "client_secret_post". NOTE: this branch never
    # binds ``oauth_client`` (boolean ``verify_client`` only), so
    # reuse the client already loaded for the DPoP check.
    cc_auth_method = token_client_auth_method(
        client_secret=req.client_secret,
        basic_client_secret=req.basic_client_secret,
        client_assertion=req.client_assertion,
        oauth_client=dpop_bound_client,
    )
    audit_extra: dict = {}
    if bound_decision is not None:
        audit_extra = {
            "resource_server_id": bound_decision.resource_server_id,
            "resource_uri": bound_decision.resource_uri,
        }
    await ctx.audit_service.log_event(
        event_type=AuditEventType.CLIENT_CREDENTIALS_TOKEN_ISSUED,
        user_id=resolved_client_id,
        email=f"{resolved_client_id}@client.internal",
        client_id=resolved_client_id,
        ip_address=req.client_ip,
        user_agent=req.user_agent,
        metadata=ClientCredentialsMetadata(
            client_id=resolved_client_id,
            grant_type="client_credentials",
            scopes=validated_scopes,
            token_id=cc_token_id,
            token_type="access",
            expires_in=(
                resolve_bound_access_token_lifetime(bound_decision.resource_server)
                if bound_decision is not None
                else settings.access_token_expire_minutes * 60
            ),
            dpop_bound=bool(cc_dpop_cnf),
            dpop_jkt=cc_dpop_cnf.get("jkt") if cc_dpop_cnf else None,
            client_auth_method=cc_auth_method,
            **audit_extra,
        ),
    )

    return TokenResult(response=cc_token_response)
