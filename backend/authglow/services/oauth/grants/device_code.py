"""``grant_type=urn:ietf:params:oauth:grant-type:device_code`` (RFC 8628).

Extracted verbatim from ``api/auth.py`` (CLEAN-08). The branch keeps
its original check order: alias handling, device-code presence, client
authentication, grant registration, DPoP, poll, ownership, pending /
denied / authorized states.

``DeviceAuthorizationService`` is imported lazily inside the handler on
purpose: the integration tests patch it in
``authglow.services.device_auth``, and a module-level binding would
capture the class before the patch is applied.
"""

from authglow.api.oauth_errors import (
    INVALID_CLIENT,
    INVALID_GRANT,
    INVALID_REQUEST,
    INVALID_SCOPE,
    INVALID_TARGET,
    OAuth2Error,
)
from authglow.core.datetime import utcnow
from authglow.models.claim_policy import ClaimTarget
from authglow.services.oauth.client_auth import (
    authenticate_client,
    enforce_grant_allowed,
    require_dpop_proof_if_bound,
)
from authglow.services.oauth.resource_binding import (
    BoundResourceDecision,
    ResourceBindingError,
    bound_consent_valid,
    canonicalize_resource_values,
    evaluate_bound_transaction,
    is_bound_value,
    reject_bound_dpop,
    split_bound_scopes,
)
from authglow.services.oauth.types import TokenContext, TokenRequest, TokenResult
from authglow.services.resource_server import resolve_bound_access_token_lifetime


async def handle_device_code(
    ctx: TokenContext,
    req: TokenRequest,
) -> TokenResult:
    """Poll a device authorization and mint tokens once it is granted."""
    oauth2_service = ctx.oauth2_service
    settings = ctx.settings

    # Device Authorization Grant (RFC 8628 §3.4) — A2 hardening:
    # client authentication, grant registration, ownership check,
    # scope processing and opaque rotated refresh tokens now match
    # every other grant branch.
    # OA-101: ``device_code`` is canonical (RFC 8628 §3.4). The legacy
    # ``code`` alias is deprecated: when both are present the canonical
    # parameter wins; any alias use is logged for migration tracking.
    if req.code is not None:
        import structlog

        structlog.get_logger("authglow.audit").warning(
            "device_code_alias_used",
            client_id=req.client_id,
            grant_type=req.grant_type,
        )
    resolved_device_code = req.device_code if req.device_code is not None else req.code
    if not resolved_device_code or not req.client_id:
        raise OAuth2Error(INVALID_REQUEST, "Missing device_code or client_id", status_code=400)
    device_code = resolved_device_code

    # --- Client Authentication (same contract as other grants) ---
    resolved_device_client_id = req.client_id or req.basic_client_id
    resolved_device_client_secret = req.client_secret or req.basic_client_secret
    if not resolved_device_client_id:
        # Unreachable while the ``client_id`` guard above stands, but
        # kept fail-closed so a future guard change cannot pass
        # ``None`` into grant registration enforcement.
        raise OAuth2Error(INVALID_REQUEST, "Missing client_id", status_code=400)

    oauth_client = await authenticate_client(
        oauth2_service,
        resolved_client_id=resolved_device_client_id,
        resolved_client_secret=resolved_device_client_secret,
        client_assertion_type=req.client_assertion_type,
        client_assertion=req.client_assertion,
        basic_client_secret=req.basic_client_secret,
        form_client_secret=req.client_secret,
    )
    if not oauth_client:
        raise OAuth2Error(INVALID_CLIENT, "Invalid client credentials", status_code=401)

    await enforce_grant_allowed(
        oauth2_service, client_id=resolved_device_client_id, grant_type=req.grant_type
    )

    # A6 / RFC 9449 §5: DPoP proof required for bound clients here too.
    device_dpop_cnf = await require_dpop_proof_if_bound(oauth_client, "POST", req.dpop_proof)

    from authglow.services.device_auth import DeviceAuthorizationService

    device_service = DeviceAuthorizationService()
    auth = await device_service.poll(device_code)

    if auth is None:
        raise OAuth2Error(
            "expired_token",
            "The device code has expired.",
            status_code=400,
        )

    # Ownership: a polled authorization may only be redeemed by
    # the client it was issued to.
    if auth.client_id != resolved_device_client_id:
        raise OAuth2Error(
            INVALID_GRANT,
            "device_code was issued to a different client",
            status_code=400,
        )

    auth_rsid = getattr(auth, "resource_server_id", None)
    auth_ruri = getattr(auth, "resource_uri", None)
    rsid_bound = is_bound_value(auth_rsid)
    ruri_bound = is_bound_value(auth_ruri)
    if rsid_bound != ruri_bound:
        raise OAuth2Error(
            INVALID_TARGET,
            "Resource does not match the device authorization",
            status_code=400,
        )
    stored_bound = rsid_bound and ruri_bound
    if stored_bound:
        # Resource-bound flows are Bearer-only and require the resource
        # to match the stored binding; reject before any code consumption.
        try:
            reject_bound_dpop(oauth_client, req.dpop_proof)
            canonical = canonicalize_resource_values(req.resource, ctx.settings)
        except ResourceBindingError as exc:
            raise OAuth2Error(exc.error, exc.description, status_code=400) from exc
        if canonical is None or canonical != auth_ruri:
            raise OAuth2Error(
                INVALID_TARGET,
                "Resource does not match the device authorization",
                status_code=400,
            )
    elif req.resource:
        # Legacy device authorization cannot be upgraded in place.
        raise OAuth2Error(
            INVALID_TARGET,
            "Resource does not match the device authorization",
            status_code=400,
        )

    if auth.status == "pending":
        now_time = utcnow()
        if auth.last_poll_at and (now_time - auth.last_poll_at).total_seconds() < auth.interval:
            # RFC 8628 §3.5: escalate the polling interval by 5s.
            new_interval = await device_service.escalate_interval(device_code)
            raise OAuth2Error(
                "slow_down",
                f"Polling too fast; retry in {new_interval} seconds.",
                status_code=400,
            )
        raise OAuth2Error(
            "authorization_pending",
            "User has not yet authorized.",
            status_code=400,
        )

    if auth.status == "denied":
        raise OAuth2Error(
            "access_denied",
            "The user denied the request.",
            status_code=400,
        )

    if auth.status == "authorized" and auth.user_id:
        user = await ctx.storage.get_user(auth.user_id)
        if not user or not user.is_active:
            raise OAuth2Error(INVALID_GRANT, "Invalid user", status_code=401)

        bound_decision: Optional[BoundResourceDecision] = None

        if not stored_bound:
            # Scope processing — previously raw scopes from the stored
            # request were minted verbatim.
            try:
                scopes_list = await oauth2_service.process_scopes(
                    resolved_device_client_id, auth.scope.split()
                )
            except ValueError as exc:
                raise OAuth2Error(INVALID_SCOPE, str(exc), status_code=400) from exc
        else:
            try:
                bound_decision = await evaluate_bound_transaction(
                    ctx.settings,
                    stored_resource_server_id=auth_rsid,
                    stored_resource_uri=auth_ruri,
                    resource_values=req.resource,
                    client_id=resolved_device_client_id,
                    requested_scopes=auth.scope.split() if auth.scope else [],
                    flow="user",
                    allow_oidc_control=True,
                )
            except ResourceBindingError as exc:
                raise OAuth2Error(exc.error, exc.description, status_code=400) from exc
            resource_scopes, _control = split_bound_scopes(bound_decision.allowed_scopes)
            if not await bound_consent_valid(
                ctx.settings,
                user_id=auth.user_id,
                client_id=resolved_device_client_id,
                resource_server_id=bound_decision.resource_server_id,
                required_scopes=resource_scopes,
            ):
                raise OAuth2Error(
                    INVALID_TARGET,
                    "Consent is no longer valid for this resource",
                    status_code=400,
                )
            scopes_list = list(bound_decision.allowed_scopes)

        bound = bound_decision is not None
        if bound and bound_decision is not None:
            access_scopes, _control = split_bound_scopes(scopes_list)
            bound_lifetime = resolve_bound_access_token_lifetime(
                bound_decision.resource_server
            )
        else:
            access_scopes = scopes_list
            bound_lifetime = None

        claim_policy_service = ctx.claim_policy_service
        extra_claims = await claim_policy_service.build_claims(
            user,
            client_id=resolved_device_client_id,
            scopes=access_scopes,
            target=ClaimTarget.ACCESS_TOKEN,
        )
        if bound_decision is not None:
            access_token_response = ctx.jwt_service.create_token_response(
                user.id,
                user.email,
                access_scopes,
                include_refresh=False,
                audience=bound_decision.resource_uri,
                azp=resolved_device_client_id,
                cnf=None,
                token_type="Bearer",
                extra_claims=extra_claims,
                expires_in=bound_lifetime,
                typ="at+jwt",
                client_id=resolved_device_client_id,
                include_email=False,
            )
        else:
            access_token_response = ctx.jwt_service.create_token_response(
                user.id,
                user.email,
                scopes_list,
                include_refresh=False,
                audience=resolved_device_client_id,
                azp=resolved_device_client_id,
                cnf=device_dpop_cnf,
                token_type="DPoP" if device_dpop_cnf else "Bearer",
                extra_claims=extra_claims,
            )

        # OIDC Core §11: refresh token only with granted
        # ``offline_access`` — same gate as the authorization_code
        # branch. Opaque persisted refresh token with rotation +
        # theft detection — previously a JWT the refresh endpoint
        # could never accept.
        if "offline_access" in scopes_list:
            rt_kwargs: dict = {}
            if bound_decision is not None:
                rt_kwargs = {
                    "resource_server_id": bound_decision.resource_server_id,
                    "resource_uri": bound_decision.resource_uri,
                }
            rt = await ctx.refresh_token_service.create_refresh_token(
                user_id=user.id,
                client_id=resolved_device_client_id,
                scopes=access_scopes if bound_decision is not None else scopes_list,
                issued_ip=req.client_ip,
                # VAPT-058: lifetime is policy, not a hardcoded constant
                expires_in_days=settings.refresh_token_expire_days,
                **rt_kwargs,
            )
            access_token_response.refresh_token = rt.token

        await device_service.cleanup_expired()
        return TokenResult(response=access_token_response)

    raise OAuth2Error(INVALID_REQUEST, "Unexpected device authorization state", status_code=400)
