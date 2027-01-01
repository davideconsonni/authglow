"""``grant_type=authorization_code`` (RFC 6749 §4.1.3) with PKCE.

Extracted from ``api/auth.py`` (CLEAN-08) and then split into private
steps so ``handle_authorization_code`` stays readable. The check order
is unchanged: code lookup, client authentication, grant registration,
DPoP, redirect URI, PKCE, code consumption, scopes, token issuance and
audits, first-party cookies, OIDC ID token.

The OIDC §5.5 ``claims_request_invalid`` refusal is raised as
``ClaimsRequestError``: the router renders the 400 body, so the
service does not build HTTP responses.
"""

import base64
import hashlib
from dataclasses import dataclass
from datetime import timedelta
from typing import List, Optional

from authglow.api.oauth_errors import (
    INVALID_CLIENT,
    INVALID_GRANT,
    INVALID_REQUEST,
    INVALID_SCOPE,
    INVALID_TARGET,
    OAuth2Error,
)
from authglow.core.json_types import JsonDict
from authglow.models.audit_events import AuditEventType
from authglow.models.audit_metadata import (
    AuthorizationCodeMetadata,
    TokenIssuedMetadata,
)
from authglow.models.claim_policy import ClaimTarget
from authglow.models.oauth_client import OAuth2Client
from authglow.models.token import AuthorizationCode, Token
from authglow.models.user import User
from authglow.repositories.uow import transactional
from authglow.services.claim_policy import ClaimPolicyService
from authglow.services.oauth.client_auth import (
    authenticate_client,
    enforce_grant_allowed,
    require_dpop_proof_if_bound,
    token_client_auth_method,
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
from authglow.services.oauth.types import (
    ClaimsRequestError,
    TokenContext,
    TokenRequest,
    TokenResult,
)
from authglow.services.oauth2 import OAuth2Service
from authglow.services.resource_server import resolve_bound_access_token_lifetime


@dataclass(frozen=True)
class _Redemption:
    """Outcome of code lookup plus client authentication."""

    code: str
    auth_code: AuthorizationCode
    oauth_client: OAuth2Client
    dpop_cnf: Optional[JsonDict]
    resolved_client_id: str


@dataclass(frozen=True)
class _Issued:
    """Outcome of token issuance, before the optional ID token."""

    response: Token
    token_auth_method: str
    set_auth_cookies: bool
    claim_policy_service: ClaimPolicyService


@transactional
async def handle_authorization_code(
    ctx: TokenContext,
    req: TokenRequest,
) -> TokenResult:
    """Redeem an authorization code for access, refresh and ID tokens."""
    redemption = await _redeem_code(ctx, req)
    auth_code = redemption.auth_code

    _validate_pkce(
        auth_code,
        req.code_verifier,
        enforce_pkce=ctx.settings.enforce_pkce,
        client_requires_pkce=redemption.oauth_client.require_pkce,
    )

    # Resource-bound live checks run BEFORE consuming the authorization code.
    bound_decision = await _validate_bound_code_request(ctx, req, redemption)

    if bound_decision is not None:
        pre_user = await ctx.storage.get_user(auth_code.user_id)
        if not pre_user or not getattr(pre_user, "is_active", True):
            raise OAuth2Error(INVALID_GRANT, "User not found", status_code=400)

    # Mark code as used
    await ctx.oauth2_service.mark_code_as_used(redemption.code)

    # Get user
    user = await ctx.storage.get_user(auth_code.user_id)
    if not user:
        raise OAuth2Error(INVALID_GRANT, "User not found", status_code=400)

    if bound_decision is not None:
        scopes = list(bound_decision.allowed_scopes)
    else:
        scopes = await _process_scopes(ctx.oauth2_service, auth_code, user)

    issued = await _issue_tokens(
        ctx, req, redemption, user, scopes, bound_decision=bound_decision
    )

    if "openid" in scopes:
        await _attach_id_token(ctx, req, redemption, user, scopes, issued)

    return TokenResult(response=issued.response, set_auth_cookies=issued.set_auth_cookies)


def _binding_error(exc: ResourceBindingError) -> OAuth2Error:
    return OAuth2Error(exc.error, exc.description, status_code=400)


async def _validate_bound_code_request(
    ctx: TokenContext,
    req: TokenRequest,
    redemption: _Redemption,
) -> Optional[BoundResourceDecision]:
    """Validate resource binding + live policy without consuming the code."""
    auth_code = redemption.auth_code
    rsid = getattr(auth_code, "resource_server_id", None)
    ruri = getattr(auth_code, "resource_uri", None)
    stored_bound = is_bound_value(rsid) and is_bound_value(ruri)

    if not stored_bound:
        if req.resource:
            raise OAuth2Error(
                INVALID_TARGET,
                "Resource does not match the authorization request",
                status_code=400,
            )
        return None

    try:
        reject_bound_dpop(redemption.oauth_client, req.dpop_proof)
        canonical = canonicalize_resource_values(req.resource, ctx.settings)
    except ResourceBindingError as exc:
        raise _binding_error(exc) from exc
    if canonical is None or canonical != ruri:
        raise OAuth2Error(
            INVALID_TARGET,
            "Resource does not match the authorization request",
            status_code=400,
        )

    requested_scopes = auth_code.scope.split() if auth_code.scope else []
    try:
        decision = await evaluate_bound_transaction(
            ctx.settings,
            stored_resource_server_id=rsid,
            stored_resource_uri=ruri,
            resource_values=req.resource,
            client_id=auth_code.client_id,
            requested_scopes=requested_scopes,
            flow="user",
            allow_oidc_control=True,
        )
    except ResourceBindingError as exc:
        raise _binding_error(exc) from exc
    resource_scopes, _control = split_bound_scopes(decision.allowed_scopes)
    if not await bound_consent_valid(
        ctx.settings,
        user_id=auth_code.user_id,
        client_id=auth_code.client_id,
        resource_server_id=decision.resource_server_id,
        required_scopes=resource_scopes,
    ):
        raise OAuth2Error(
            INVALID_TARGET,
            "Consent is no longer valid for this resource",
            status_code=400,
        )
    return decision


async def _redeem_code(ctx: TokenContext, req: TokenRequest) -> _Redemption:
    """Look the code up and authenticate the client, in the original order."""
    oauth2_service = ctx.oauth2_service
    settings = ctx.settings

    # Validate authorization code
    if not req.code or not req.redirect_uri:
        raise OAuth2Error(INVALID_REQUEST, "Missing required parameters", status_code=400)
    code = req.code

    auth_code = await oauth2_service.get_authorization_code(code)
    if not auth_code:
        # RFC 9700 §4.1.2: if an already-used code is replayed, revoke the
        # tokens issued from it. Only an authenticated owning client may
        # trigger revocation (a random replayer must not DoS other clients).
        from authglow.core.datetime import utcnow
        from authglow.services.auth.token_blacklist import token_blacklist

        used_code = await oauth2_service.get_authorization_code(code, include_used=True)
        if used_code is not None and used_code.used:
            candidate_id = req.client_id or req.basic_client_id
            if candidate_id == used_code.client_id:
                candidate_secret = req.client_secret or req.basic_client_secret
                client = await authenticate_client(
                    oauth2_service,
                    resolved_client_id=candidate_id,
                    resolved_client_secret=candidate_secret,
                    client_assertion_type=req.client_assertion_type,
                    client_assertion=req.client_assertion,
                    basic_client_secret=req.basic_client_secret,
                    form_client_secret=req.client_secret,
                )
                jti = used_code.issued_access_token_jti
                if client and jti:
                    expires_at = (
                        utcnow()
                        + timedelta(minutes=settings.access_token_expire_minutes)
                    ).timestamp()
                    await token_blacklist().revoke(jti, expires_at)
        raise OAuth2Error(
            INVALID_GRANT,
            "Invalid or expired authorization code",
            status_code=400,
        )

    # --- Client Authentication (RFC 6749 Section 4.1.3) ---
    # Resolve client_id/client_secret: form params take precedence over Basic auth
    resolved_client_id = req.client_id or req.basic_client_id
    resolved_client_secret = req.client_secret or req.basic_client_secret

    # client_id is required and must match the authorization code
    if not resolved_client_id:
        raise OAuth2Error(INVALID_REQUEST, "Missing client_id", status_code=400)

    # OA-302: a code redeemed by another client is ``invalid_grant``
    # with status 400 (RFC 6749 §5.2: "or was issued to another
    # client") — never 401, client authentication did not fail.
    if resolved_client_id != auth_code.client_id:
        raise OAuth2Error(INVALID_GRANT, "Client ID mismatch", status_code=400)

    # T.2: when client_assertion is present, the helper routes to
    # the JWT-Bearer verifier (HS256 or RS256 depending on the
    # registered method). Otherwise, fall back to the legacy
    # secret-based path.
    oauth_client = await authenticate_client(
        oauth2_service,
        resolved_client_id=resolved_client_id,
        resolved_client_secret=resolved_client_secret,
        client_assertion_type=req.client_assertion_type,
        client_assertion=req.client_assertion,
        basic_client_secret=req.basic_client_secret,
        form_client_secret=req.client_secret,
    )
    if not oauth_client:
        # Determine is_confidential for the public-client branch
        # of the legacy path.
        is_confidential = resolved_client_id != settings.oauth2_client_id
        stored = await oauth2_service.client_storage.get_client(resolved_client_id)
        if stored:
            is_confidential = stored.is_confidential
        if is_confidential:
            raise OAuth2Error(
                INVALID_CLIENT,
                "Client authentication required for confidential clients",
                status_code=401,
                headers={"WWW-Authenticate": 'Basic realm="OAuth2"'},
            )
        raise OAuth2Error(INVALID_CLIENT, "Invalid client_id", status_code=400)
    # --- End Client Authentication ---

    # A4: the client must be registered for the authorization_code grant.
    await enforce_grant_allowed(
        oauth2_service,
        client_id=resolved_client_id,
        grant_type="authorization_code",
    )

    # T.3: DPoP-bound clients must supply a fresh DPoP proof
    # JWT. The check sits between client authentication and
    # PKCE validation: it is a second client-auth factor
    # (proof-of-possession) so it logically belongs with the
    # auth checks, before the user-facing PKCE / scope work.
    dpop_cnf = await require_dpop_proof_if_bound(oauth_client, "POST", req.dpop_proof)

    if auth_code.redirect_uri != req.redirect_uri:
        raise OAuth2Error(INVALID_GRANT, "Redirect URI mismatch", status_code=400)

    return _Redemption(code, auth_code, oauth_client, dpop_cnf, resolved_client_id)


def _validate_pkce(
    auth_code: AuthorizationCode,
    code_verifier: Optional[str],
    *,
    enforce_pkce: bool = True,
    client_requires_pkce: bool = True,
) -> None:
    """RFC 7636 verification: S256 only, verifier required when challenged.

    When no challenge was bound to the authorization code, PKCE is only
    enforced if the server-wide ``enforce_pkce`` gate or the client's
    ``require_pkce`` flag is on (mirrors the authorize gates in
    ``api/oauth_authorize_request.py`` / ``api/par.py``). Both default to
    True, so the default posture is unchanged.
    """
    if auth_code.code_challenge:
        if not code_verifier:
            raise OAuth2Error(
                INVALID_REQUEST,
                "Missing code_verifier for PKCE flow",
                status_code=400,
            )

        # Validate S256 method
        if auth_code.code_challenge_method == "S256":
            hashed_verifier = hashlib.sha256(code_verifier.encode("utf-8")).digest()
            recreated_challenge = (
                base64.urlsafe_b64encode(hashed_verifier).decode("utf-8").rstrip("=")
            )
        else:
            # Per RFC 7636, plain is not recommended. We only support S256.
            raise OAuth2Error(
                INVALID_REQUEST,
                "Unsupported code_challenge_method",
                status_code=400,
            )

        if recreated_challenge != auth_code.code_challenge:
            # OA-302 (RFC 6749 §5.2): a wrong verifier is an
            # ``invalid_grant`` with status 400, not 401 — no
            # client authentication failed here.
            raise OAuth2Error(INVALID_GRANT, "Invalid code_verifier", status_code=400)
    else:
        raise OAuth2Error(
            INVALID_REQUEST,
            "PKCE is required for all clients (RFC 7636, Security BCP).",
            status_code=400,
        )


async def _process_scopes(
    oauth2_service: OAuth2Service,
    auth_code: AuthorizationCode,
    user: User,
) -> List[str]:
    """Validate the code's scopes and refuse anything the user does not hold."""
    # Parse and process scopes from the authorization code
    requested_scopes = auth_code.scope.split() if auth_code.scope else []
    try:
        # Validate requested scopes against what the client is allowed to request
        processed_scopes = await oauth2_service.process_scopes(
            auth_code.client_id, requested_scopes
        )
    except ValueError as exc:
        raise OAuth2Error(INVALID_SCOPE, "Invalid scope", status_code=400) from exc

    # Final check: the approved scopes must not exceed what the user
    # holds. OIDC standard scopes (openid, profile, email, phone,
    # address, offline_access) are always allowed — ``offline_access``
    # must survive this check so the §11 refresh-token gate downstream
    # can see it (it mirrors ``process_scopes``' OIDC standard set).
    # OA-203 (RFC 6749 §5.2): anything beyond that is an explicit
    # ``invalid_scope`` error — never a silently reduced token.
    oidc_standard_scopes = {"openid", "profile", "email", "phone", "address", "offline_access"}
    granted_scopes = set(user.scopes) | oidc_standard_scopes
    excess_scopes = [s for s in processed_scopes if s not in granted_scopes]
    if excess_scopes:
        raise OAuth2Error(
            INVALID_SCOPE,
            "Scope exceeds what was granted: " + ", ".join(sorted(set(excess_scopes))),
            status_code=400,
        )
    return list(processed_scopes)


async def _issue_tokens(
    ctx: TokenContext,
    req: TokenRequest,
    redemption: _Redemption,
    user: User,
    scopes: List[str],
    *,
    bound_decision: Optional[BoundResourceDecision] = None,
) -> _Issued:
    """Mint the access token, the optional refresh token and their audits."""
    settings = ctx.settings
    auth_code = redemption.auth_code
    bound = bound_decision is not None
    if bound_decision is not None:
        resource_scopes, _control = split_bound_scopes(scopes)
        access_scopes = resource_scopes
        server = bound_decision.resource_server
        bound_lifetime = resolve_bound_access_token_lifetime(server)
        token_expires_in = bound_lifetime
    else:
        access_scopes = scopes
        server = None
        bound_lifetime = None
        token_expires_in = settings.access_token_expire_minutes * 60

    # Generate JWT access token. The claim policy for this
    # client (or the default first-party policy if the
    # client has none) is consulted to build the extra
    # claims — see ``services/claim_policy.py`` for the
    # namespacing rules per OIDC §5.1.2.
    claim_policy_service = ctx.claim_policy_service
    extra_claims = await claim_policy_service.build_claims(
        user,
        client_id=auth_code.client_id,
        scopes=access_scopes,
        target=ClaimTarget.ACCESS_TOKEN,
    )
    from authglow.services.oidc_claims import ACCESS_TOKEN_CLAIMS_REQUEST_KEY

    access_token_extra_claims = dict(extra_claims)
    if auth_code.requested_claims:
        access_token_extra_claims[ACCESS_TOKEN_CLAIMS_REQUEST_KEY] = auth_code.requested_claims
    if bound and server is not None:
        access_token_response = ctx.jwt_service.create_token_response(
            user.id,
            user.email,
            access_scopes,
            include_refresh=False,
            audience=server.resource_uri,
            azp=auth_code.client_id,
            cnf=None,
            token_type="Bearer",
            extra_claims=access_token_extra_claims,
            expires_in=bound_lifetime,
            typ="at+jwt",
            client_id=auth_code.client_id,
            include_email=False,
        )
    else:
        access_token_response = ctx.jwt_service.create_token_response(
            user.id,
            user.email,
            scopes,
            include_refresh=False,
            audience=auth_code.client_id,
            azp=auth_code.client_id,
            cnf=redemption.dpop_cnf,
            token_type="DPoP" if redemption.dpop_cnf else "Bearer",
            extra_claims=access_token_extra_claims,
        )

    # Record the issued access-token jti on the (now used) code so a replay
    # of the code can revoke the token (RFC 9700 §4.1.2).
    at_data = await ctx.jwt_service.decode_token(access_token_response.access_token)
    if at_data and at_data.jti:
        await ctx.oauth2_service.record_issued_access_token(auth_code.code, at_data.jti)

    # OIDC Core §11: a refresh token is issued only when the client
    # was granted ``offline_access``. Clients that do not request
    # (or are not granted) it simply receive an access-token-only
    # response — no error, per the OIDC recommendation.
    rt = None
    if "offline_access" in scopes:
        rt_kwargs: dict = {}
        if bound and server is not None:
            rt_kwargs = {
                "resource_server_id": server.resource_server_id,
                "resource_uri": server.resource_uri,
            }
        rt = await ctx.refresh_token_service.create_refresh_token(
            user_id=user.id,
            client_id=auth_code.client_id,
            scopes=access_scopes if bound else scopes,
            issued_ip=req.client_ip,
            # VAPT-058: lifetime is policy, not a hardcoded constant
            expires_in_days=settings.refresh_token_expire_days,
            **rt_kwargs,
        )

    if rt is not None:
        access_token_response.refresh_token = rt.token

    # Audit: authorization code redeemed
    await ctx.audit_service.log_event(
        event_type=AuditEventType.AUTHORIZATION_CODE_REDEEMED,
        user_id=user.id,
        email=user.email,
        client_id=auth_code.client_id,
        ip_address=req.client_ip,
        user_agent=req.user_agent,
        correlation_id=auth_code.code,
        metadata=AuthorizationCodeMetadata(
            code_id=auth_code.code,
            client_id=auth_code.client_id,
            # ``_redeem_code`` already proved ``req.redirect_uri`` equals
            # the stored one; the stored value is the typed (non-optional)
            # source of truth for the audit record.
            redirect_uri=auth_code.redirect_uri,
            scopes=access_scopes if bound else scopes,
            pkce_method=auth_code.code_challenge_method,
            pkce_verified=True,
            nonce=auth_code.nonce,
            acr_values=[auth_code.acr] if auth_code.acr else [],
            amr=auth_code.amr or [],
            auth_time=user.last_login,
            **(
                {
                    "resource_server_id": server.resource_server_id,
                    "resource_uri": server.resource_uri,
                }
                if bound and server is not None
                else {}
            ),
        ),
    )

    # Decode access token to get token_id (jti)
    access_token_id = at_data.jti if at_data and at_data.jti else "unknown"

    # OA-305: record how the client authenticated (same vocabulary
    # as the client_credentials branch) on every issuance event below.
    token_auth_method = token_client_auth_method(
        client_secret=req.client_secret,
        basic_client_secret=req.basic_client_secret,
        client_assertion=req.client_assertion,
        oauth_client=redemption.oauth_client,
    )

    # Audit: access token issued
    await ctx.audit_service.log_event(
        event_type=AuditEventType.ACCESS_TOKEN_ISSUED,
        user_id=user.id,
        email=user.email,
        client_id=auth_code.client_id,
        ip_address=req.client_ip,
        user_agent=req.user_agent,
        correlation_id=auth_code.code,
        metadata=TokenIssuedMetadata(
            token_id=access_token_id,
            client_id=auth_code.client_id,
            grant_type="authorization_code",
            scopes=access_scopes if bound else scopes,
            expires_in=token_expires_in,
            dpop_bound=bool(redemption.dpop_cnf) and not bound,
            dpop_jkt=(
                redemption.dpop_cnf.get("jkt")
                if redemption.dpop_cnf and not bound
                else None
            ),
            token_type="access",
            auth_code_id=auth_code.code,
            auth_time=user.last_login,
            amr=auth_code.amr or [],
            client_auth_method=token_auth_method,
            **(
                {
                    "resource_server_id": server.resource_server_id,
                    "resource_uri": server.resource_uri,
                }
                if bound and server is not None
                else {}
            ),
        ),
    )

    # Audit: refresh token issued
    if rt is not None and rt.token:
        rt_data = await ctx.jwt_service.decode_token(rt.token)
        refresh_token_id = rt_data.jti if rt_data and rt_data.jti else rt.token_id
        await ctx.audit_service.log_event(
            event_type=AuditEventType.REFRESH_TOKEN_ISSUED,
            user_id=user.id,
            email=user.email,
            client_id=auth_code.client_id,
            ip_address=req.client_ip,
            user_agent=req.user_agent,
            correlation_id=auth_code.code,
            metadata=TokenIssuedMetadata(
                token_id=refresh_token_id,
                client_id=auth_code.client_id,
                grant_type="authorization_code",
                scopes=access_scopes if bound else scopes,
                expires_in=settings.refresh_token_expire_days * 86400,
                token_type="refresh",
                auth_code_id=auth_code.code,
                auth_time=user.last_login,
                amr=auth_code.amr or [],
                client_auth_method=token_auth_method,
                **(
                    {
                        "resource_server_id": server.resource_server_id,
                        "resource_uri": server.resource_uri,
                    }
                    if bound and server is not None
                    else {}
                ),
            ),
        )

    # The dashboard is a public OAuth client. Set the browser session
    # cookies as a same-origin convenience on top of the standard
    # ``Token`` response (OA-301) — one wire format for every client.
    # Its authorize request carries ``offline_access``, so the session
    # cookies are backed by the rotated refresh token.
    set_auth_cookies = (
        redemption.resolved_client_id == settings.oauth2_client_id
        and req.redirect_uri == settings.oauth2_first_party_redirect_uri
        and rt is not None
    )

    return _Issued(
        response=access_token_response,
        token_auth_method=token_auth_method,
        set_auth_cookies=set_auth_cookies,
        claim_policy_service=claim_policy_service,
    )


async def _attach_id_token(
    ctx: TokenContext,
    req: TokenRequest,
    redemption: _Redemption,
    user: User,
    scopes: List[str],
    issued: _Issued,
) -> None:
    """Build the OIDC ID token, apply the ``claims`` request and audit it."""
    settings = ctx.settings
    auth_code = redemption.auth_code
    from authglow.services.oidc import OIDCService
    from authglow.services.oidc_claims import (
        ClaimsEssentialMissingError,
        apply_claims_request,
    )

    oidc_service = OIDCService()

    # OIDC Core §5.4: claims requested via the profile/email/phone/address
    # scopes belong in the UserInfo response; the ID token only carries them
    # when the client explicitly requests them through the ``claims``
    # parameter's ``id_token`` section.
    user_claims: JsonDict = {}

    # Namespaced custom claims for the ID token (RBAC,
    # tenant, etc.) - only the rules with
    # ``include_in=[ID_TOKEN]`` apply.
    id_extra_claims = await issued.claim_policy_service.build_claims(
        user,
        client_id=auth_code.client_id,
        scopes=scopes,
        target=ClaimTarget.ID_TOKEN,
    )

    requested_claims = getattr(auth_code, "requested_claims", None)
    requested_id_claims = (requested_claims or {}).get("id_token") or {}
    if requested_id_claims:
        # OIDC §5.5 - apply the ``id_token`` portion of the ``claims``
        # request: standard claims come from all available user claims,
        # custom claims from the claim policy; keep only what was asked.
        try:
            available_id_token_claims = {
                **oidc_service.build_all_standard_claims(user),
                **id_extra_claims,
            }
            filtered, missing_essential = apply_claims_request(
                "id_token",
                requested_claims,
                available_id_token_claims,
            )
            user_claims = {
                k: v for k, v in filtered.items() if k in available_id_token_claims
            }
            id_extra_claims = {k: v for k, v in filtered.items() if k in id_extra_claims}
            if missing_essential:
                # OIDC §5.5: the server MUST refuse when an
                # essential claim cannot be provided.
                raise ClaimsRequestError(
                    "Essential claims requested by the client "
                    "are not available: " + ", ".join(sorted(missing_essential))
                )
        except ClaimsEssentialMissingError as exc:
            raise ClaimsRequestError(str(exc)) from exc

    # Create ID token
    # OA-303: bind it to the redeemed code via ``c_hash``
    # (OIDC Core §3.3.2.11, optional in the code flow — the
    # plaintext never persists, only its hash lands in claims).
    id_token = ctx.jwt_service.create_id_token(
        user_id=user.id,
        client_id=auth_code.client_id,
        scopes=scopes,
        user_claims=user_claims,
        nonce=getattr(auth_code, "nonce", None),
        auth_time=user.last_login,
        acr=auth_code.acr,
        amr=auth_code.amr,
        access_token=issued.response.access_token,
        authorization_code=redemption.code,
        extra_claims=id_extra_claims,
    )

    # Audit: ID token issued
    id_token_data = await ctx.jwt_service.decode_token(id_token)
    id_token_id = id_token_data.jti if id_token_data and id_token_data.jti else "unknown"
    await ctx.audit_service.log_event(
        event_type=AuditEventType.ID_TOKEN_ISSUED,
        user_id=user.id,
        email=user.email,
        client_id=auth_code.client_id,
        ip_address=req.client_ip,
        user_agent=req.user_agent,
        correlation_id=auth_code.code,
        metadata=TokenIssuedMetadata(
            token_id=id_token_id,
            client_id=auth_code.client_id,
            grant_type="authorization_code",
            scopes=scopes,
            expires_in=settings.access_token_expire_minutes * 60,
            token_type="id_token",
            auth_code_id=auth_code.code,
            auth_time=user.last_login,
            amr=auth_code.amr or [],
            client_auth_method=issued.token_auth_method,
        ),
    )

    # Add to response
    issued.response.id_token = id_token
