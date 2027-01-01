"""``grant_type=refresh_token`` (RFC 6749 §6) with rotation.

Extracted verbatim from ``api/auth.py`` (CLEAN-08). The branch keeps
its original check order: cookie fallback, Basic/form resolution, the
``client_id`` mismatch guard, presence checks, client authentication,
grant registration, DPoP, rotation, user lookup, claims, audit.

``audit_refresh_rotation`` also serves the first-party cookie flow
(``/api/auth/refresh``), which logs the same rotation pair.
"""

import inspect
from typing import Optional

from authglow.api.oauth_errors import (
    INVALID_CLIENT,
    INVALID_GRANT,
    INVALID_REQUEST,
    INVALID_SCOPE,
    INVALID_TARGET,
    OAuth2Error,
)
from authglow.core.datetime import utcnow
from authglow.models.audit_events import AuditEventType
from authglow.models.audit_metadata import TokenRefreshedMetadata
from authglow.models.claim_policy import ClaimTarget
from authglow.models.user import User
from authglow.services.audit import AuditService
from authglow.services.oauth.client_auth import (
    authenticate_client,
    enforce_grant_allowed,
    require_dpop_proof_if_bound,
    token_client_auth_method,
)
from authglow.services.oauth.resource_binding import (
    BoundResourceDecision,
    ResourceBindingError,
    canonicalize_resource_values,
    evaluate_bound_transaction,
    is_bound_value,
    reject_bound_dpop,
)
from authglow.services.oauth.types import TokenContext, TokenRequest, TokenResult
from authglow.services.resource_server import resolve_bound_access_token_lifetime


async def handle_refresh_token(
    ctx: TokenContext,
    req: TokenRequest,
) -> TokenResult:
    """Rotate a refresh token and mint a new access token."""
    oauth2_service = ctx.oauth2_service
    refresh_token = req.refresh_token

    resolved_client_id = req.client_id or req.basic_client_id
    resolved_client_secret = req.client_secret or req.basic_client_secret
    if req.basic_client_id and req.client_id and req.basic_client_id != req.client_id:
        raise OAuth2Error(INVALID_REQUEST, "Client ID mismatch", status_code=400)
    if not refresh_token or not resolved_client_id:
        raise OAuth2Error(
            INVALID_REQUEST,
            "Missing refresh_token or client_id",
            status_code=400,
        )

    try:
        oauth_client = await authenticate_client(
            oauth2_service,
            resolved_client_id=resolved_client_id,
            resolved_client_secret=resolved_client_secret,
            client_assertion_type=req.client_assertion_type,
            client_assertion=req.client_assertion,
            basic_client_secret=req.basic_client_secret,
            form_client_secret=req.client_secret,
        )
    except OAuth2Error as exc:
        if exc.error == INVALID_CLIENT:
            # Bound refresh live-policy failures (disabled/deleted client)
            # map to invalid_grant without consuming the token (spec §3.8).
            probe = getattr(ctx.refresh_token_service, "get_refresh_token", None)
            if probe is not None:
                try:
                    candidate = probe(refresh_token)
                    if inspect.isawaitable(candidate):
                        candidate = await candidate
                except Exception:
                    candidate = None
                if (
                    candidate is not None
                    and getattr(candidate, "client_id", None) == resolved_client_id
                    and (
                        is_bound_value(getattr(candidate, "resource_server_id", None))
                        or is_bound_value(getattr(candidate, "resource_uri", None))
                    )
                ):
                    raise OAuth2Error(
                        INVALID_GRANT,
                        "Invalid or inactive client for this refresh token",
                        status_code=400,
                    ) from exc
        raise
    if not oauth_client:
        raise OAuth2Error(INVALID_CLIENT, "Invalid client credentials", status_code=401)

    # A4: the client must be registered for the refresh_token grant.
    await enforce_grant_allowed(
        oauth2_service,
        client_id=resolved_client_id,
        grant_type="refresh_token",
    )

    # A6 / RFC 9449 §5: DPoP-bound clients must prove key
    # possession on EVERY token-endpoint request, including refresh.
    dpop_cnf = await require_dpop_proof_if_bound(oauth_client, "POST", req.dpop_proof)

    # Inspect the stored refresh token binding BEFORE rotation. Reuse /
    # revocation / expiry / client mismatch stay with validate_and_rotate
    # so the existing checks (including family reuse revocation) run first.
    existing_rt = None
    getter = getattr(ctx.refresh_token_service, "get_refresh_token", None)
    if getter is not None:
        try:
            result = getter(refresh_token)
            if inspect.isawaitable(result):
                existing_rt = await result
        except Exception:
            existing_rt = None
    bound_decision: Optional[BoundResourceDecision] = None
    bound_rsid: Optional[str] = None
    bound_ruri: Optional[str] = None
    requested_narrowing: Optional[list[str]] = None

    if existing_rt is not None and not existing_rt.revoked and not existing_rt.used:
        if (
            existing_rt.client_id == resolved_client_id
            and utcnow() <= existing_rt.expires_at
        ):
            rsid = getattr(existing_rt, "resource_server_id", None)
            ruri = getattr(existing_rt, "resource_uri", None)
            stored_bound = is_bound_value(rsid) and is_bound_value(ruri)
            if not stored_bound:
                if req.resource:
                    raise OAuth2Error(
                        INVALID_TARGET,
                        "Resource does not match the refresh token binding",
                        status_code=400,
                    )
            else:
                bound_rsid, bound_ruri = rsid, ruri
                try:
                    reject_bound_dpop(oauth_client, req.dpop_proof)
                    canonical = canonicalize_resource_values(req.resource, ctx.settings)
                except ResourceBindingError as exc:
                    raise OAuth2Error(exc.error, exc.description, status_code=400) from exc
                if canonical is None or canonical != ruri:
                    raise OAuth2Error(
                        INVALID_TARGET,
                        "Resource does not match the refresh token binding",
                        status_code=400,
                    )

                # Live policy failures on refresh are invalid_grant and
                # never rotate/consume the refresh token.
                try:
                    bound_decision = await evaluate_bound_transaction(
                        ctx.settings,
                        stored_resource_server_id=rsid,
                        stored_resource_uri=ruri,
                        resource_values=req.resource,
                        client_id=resolved_client_id,
                        requested_scopes=existing_rt.scopes,
                        flow="user",
                        allow_oidc_control=False,
                    )
                except ResourceBindingError as exc:
                    raise OAuth2Error(INVALID_GRANT, exc.description, status_code=400) from exc

                user_pre = await ctx.storage.get_user(existing_rt.user_id)
                if not user_pre or not getattr(user_pre, "is_active", True):
                    raise OAuth2Error(INVALID_GRANT, "Invalid user", status_code=400)

                from authglow.services.oauth_consent import OAuth2ConsentService

                consent_service = OAuth2ConsentService(settings=ctx.settings)
                has_consent, _ = await consent_service.check_consent(
                    user_id=existing_rt.user_id,
                    client_id=resolved_client_id,
                    required_scopes=list(existing_rt.scopes),
                    resource_server_id=rsid,
                )
                if not has_consent:
                    # A stored bound consent record that is revoked/expired/
                    # narrowed blocks refresh. An absent record (approval
                    # without "remember") does not block the refresh token
                    # granted by that approval.
                    records = await consent_service.list_user_consents(existing_rt.user_id)
                    bound_records = [
                        record
                        for record in records
                        if getattr(record, "client_id", None) == resolved_client_id
                        and getattr(record, "resource_server_id", None) == rsid
                    ]
                    if bound_records:
                        raise OAuth2Error(
                            INVALID_GRANT,
                            "Consent is no longer valid for this resource",
                            status_code=400,
                        )

                if req.scope is not None:
                    requested_narrowing = req.scope.split() if req.scope else []
                    if not requested_narrowing or any(
                        scope not in existing_rt.scopes for scope in requested_narrowing
                    ):
                        raise OAuth2Error(
                            INVALID_SCOPE,
                            "Requested scope is not a subset of the granted scopes",
                            status_code=400,
                        )
                    try:
                        bound_decision = await evaluate_bound_transaction(
                            ctx.settings,
                            stored_resource_server_id=rsid,
                            stored_resource_uri=ruri,
                            resource_values=req.resource,
                            client_id=resolved_client_id,
                            requested_scopes=requested_narrowing,
                            flow="user",
                            allow_oidc_control=False,
                        )
                    except ResourceBindingError as exc:
                        raise OAuth2Error(
                            INVALID_SCOPE, exc.description, status_code=400
                        ) from exc
                    has_consent, _ = await consent_service.check_consent(
                        user_id=existing_rt.user_id,
                        client_id=resolved_client_id,
                        required_scopes=requested_narrowing,
                        resource_server_id=rsid,
                    )
                    if not has_consent:
                        records = await consent_service.list_user_consents(existing_rt.user_id)
                        bound_records = [
                            record
                            for record in records
                            if getattr(record, "client_id", None) == resolved_client_id
                            and getattr(record, "resource_server_id", None) == rsid
                        ]
                        if bound_records:
                            raise OAuth2Error(
                                INVALID_SCOPE,
                                "Requested scope is not covered by consent",
                                status_code=400,
                            )

    # Validate and rotate refresh token — RFC 6749 §6: the optional
    # form ``scope`` narrows the issued scopes (tolerant
    # intersection with the originally granted ones; a request
    # matching nothing is rejected by the service).
    rotate_kwargs: dict = {}
    if bound_rsid is not None and bound_ruri is not None:
        rotate_kwargs = {
            "resource_server_id": bound_rsid,
            "resource_uri": bound_ruri,
        }
    new_rt, error = await ctx.refresh_token_service.validate_and_rotate(
        token=refresh_token,
        client_id=resolved_client_id,
        ip_address=req.client_ip,
        requested_scopes=req.scope.split() if req.scope else None,
        **rotate_kwargs,
    )

    if error:
        # RFC 6749 §5.2: ``invalid_grant`` is a 400, not a 401.
        raise OAuth2Error(INVALID_GRANT, error, status_code=400)
    assert new_rt is not None  # help mypy narrow after error check

    # Get user
    user = await ctx.storage.get_user(new_rt.user_id)
    if not user or not user.is_active:
        raise OAuth2Error(INVALID_GRANT, "Invalid user", status_code=400)
    assert user is not None  # help mypy narrow after raise

    bound = bound_decision is not None and bound_ruri is not None
    bound_lifetime = (
        resolve_bound_access_token_lifetime(bound_decision.resource_server)
        if bound and bound_decision is not None
        else None
    )

    # Generate new JWT access token — the claim policy for
    # the originating OAuth client (or the default
    # first-party policy if the refresh token was issued on
    # a first-party flow) decides which custom claims are
    # embedded.
    claim_policy_service = ctx.claim_policy_service
    extra_claims = await claim_policy_service.build_claims(
        user,
        client_id=resolved_client_id,
        scopes=list(new_rt.scopes),
        target=ClaimTarget.ACCESS_TOKEN,
    )
    if bound:
        access_token_response = ctx.jwt_service.create_token_response(
            user.id,
            user.email,
            new_rt.scopes,
            include_refresh=False,
            audience=bound_ruri,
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
        access_token_response = ctx.jwt_service.create_token_response(
            user.id,
            user.email,
            new_rt.scopes,
            include_refresh=False,
            audience=resolved_client_id,
            azp=resolved_client_id,
            cnf=dpop_cnf,
            token_type="DPoP" if dpop_cnf else "Bearer",
            extra_claims=extra_claims,
        )

    # Add new refresh token to response
    access_token_response.refresh_token = new_rt.token

    # Audit: access token refreshed + refresh token rotated (OA-103:
    # same shape as the cookie flow).
    at_data = await ctx.jwt_service.decode_token(access_token_response.access_token)
    rotated_access_token_id = at_data.jti if at_data and at_data.jti else "unknown"
    rotated_refresh_token_id: Optional[str] = None
    if new_rt.token:
        rt_data = await ctx.jwt_service.decode_token(new_rt.token)
        rotated_refresh_token_id = rt_data.jti if rt_data and rt_data.jti else new_rt.token_id
    await audit_refresh_rotation(
        audit_service=ctx.audit_service,
        client_ip=req.client_ip,
        user_agent=req.user_agent,
        user=user,
        client_id=resolved_client_id,
        old_token_truncated=refresh_token[:32] + "...",
        access_token_id=rotated_access_token_id,
        refresh_token_id=rotated_refresh_token_id,
        refresh_token_family_id=new_rt.family_id if hasattr(new_rt, "family_id") else None,
        # OA-305: same vocabulary as every other token-endpoint branch.
        client_auth_method=token_client_auth_method(
            client_secret=req.client_secret,
            basic_client_secret=req.basic_client_secret,
            client_assertion=req.client_assertion,
            oauth_client=oauth_client,
        ),
    )

    # The router sets the httpOnly auth cookies.
    return TokenResult(response=access_token_response, set_auth_cookies=True)


async def audit_refresh_rotation(
    *,
    audit_service: AuditService,
    client_ip: Optional[str],
    user_agent: Optional[str],
    user: User,
    client_id: str,
    old_token_truncated: str,
    access_token_id: str,
    refresh_token_id: Optional[str],
    refresh_token_family_id: Optional[str],
    client_auth_method: Optional[str] = None,
) -> None:
    """OA-103: single audit shape for rotation on both refresh paths.

    The standard ``grant_type=refresh_token`` branch and the
    first-party cookie flow log the same ``ACCESS_TOKEN_REFRESHED`` +
    ``REFRESH_TOKEN_ROTATED`` pair (family included), so incident
    response sees one rotation semantic regardless of entry point.
    ``refresh_token_id=None`` skips the rotation event (defensive —
    mirrors the ``if new_rt.token`` guard at both call sites).
    OA-305: ``client_auth_method`` records how the client
    authenticated (``"none"`` for the credential-less cookie flow).
    """
    await audit_service.log_event(
        event_type=AuditEventType.ACCESS_TOKEN_REFRESHED,
        user_id=user.id,
        email=user.email,
        client_id=client_id,
        ip_address=client_ip,
        user_agent=user_agent,
        metadata=TokenRefreshedMetadata(
            client_id=client_id,
            old_token_id=old_token_truncated,
            new_token_id=access_token_id,
            refresh_token_family_id=refresh_token_family_id,
            rotation=True,
            reused=False,
            client_auth_method=client_auth_method,
        ),
    )
    if refresh_token_id is not None:
        await audit_service.log_event(
            event_type=AuditEventType.REFRESH_TOKEN_ROTATED,
            user_id=user.id,
            email=user.email,
            client_id=client_id,
            ip_address=client_ip,
            user_agent=user_agent,
            metadata=TokenRefreshedMetadata(
                client_id=client_id,
                old_token_id=old_token_truncated,
                new_token_id=refresh_token_id,
                refresh_token_family_id=refresh_token_family_id,
                rotation=True,
                reused=False,
                client_auth_method=client_auth_method,
            ),
        )
