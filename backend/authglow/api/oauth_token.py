"""OAuth2 token endpoints extracted from ``api/auth.py`` (CLEAN-07).

The three handlers are registered by ``api/auth.py`` with
``router.add_api_route(...)`` so ``auth.router`` stays the flat public
aggregator used by the tests and by ``main.py``.
"""

from typing import Annotated, Awaitable, Callable, Dict, List, Optional, Union

from fastapi import Depends, Form, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse

from authglow.api.admin_services import get_refresh_token_service
from authglow.api.dependencies import get_claim_policy_service
from authglow.api.oauth_errors import UNSUPPORTED_GRANT_TYPE, OAuth2Error
from authglow.api.oauth_helpers import _extract_basic_auth, _set_auth_cookies
from authglow.api.oauth_shared import (
    UserStorage,
    get_api_key_service,
    get_audit_service,
    get_mfa_service,
    get_oauth2_service,
    get_session_service,
    get_user_storage,
)
from authglow.core.config import get_settings
from authglow.core.crypto import decrypt_totp_secret
from authglow.core.jwt_singleton import get_jwt_service
from authglow.core.rate_limit import limiter
from authglow.models.audit_events import AuditEventType
from authglow.models.audit_metadata import APIKeyUsedMetadata
from authglow.models.claim_policy import ClaimTarget
from authglow.models.token import Token
from authglow.services.api_key import APIKeyLockedException, APIKeyService
from authglow.services.audit import AuditService
from authglow.services.claim_policy import ClaimPolicyService
from authglow.services.dpop import extract_dpop_proof
from authglow.services.jwt import JWTService
from authglow.services.mfa import BackupCodeLockedException, MFAService
from authglow.services.oauth.grants.authorization_code import handle_authorization_code
from authglow.services.oauth.grants.client_credentials import handle_client_credentials
from authglow.services.oauth.grants.device_code import handle_device_code
from authglow.services.oauth.grants.refresh_token import handle_refresh_token
from authglow.services.oauth.resource_binding import (
    ResourceBindingError,
    evaluate_persisted_bound_transaction,
    extract_bound_binding,
    reject_bound_dpop,
)
from authglow.services.oauth.types import (
    ClaimsRequestError,
    TokenContext,
    TokenRequest,
    TokenResult,
)
from authglow.services.oauth2 import OAuth2Service
from authglow.services.refresh_token import RefreshTokenService
from authglow.services.session import SessionService

TokenHandler = Callable[[TokenContext, TokenRequest], Awaitable[TokenResult]]

_GRANT_HANDLERS: Dict[str, TokenHandler] = {
    "authorization_code": handle_authorization_code,
    "client_credentials": handle_client_credentials,
    "refresh_token": handle_refresh_token,
    "urn:ietf:params:oauth:grant-type:device_code": handle_device_code,
}


def _runtime_settings():
    """Resolve settings through the patched config module unless overridden locally."""
    from authglow.core import config as config_module

    getter = get_settings
    if getattr(getter, "__module__", "") == "authglow.core.config":
        return config_module.get_settings()
    try:
        resolved = getter()
    except Exception:
        return config_module.get_settings()
    if hasattr(resolved, "storage_path"):
        return config_module.get_settings()
    return resolved


@limiter.limit("60/minute")
async def token_endpoint(
    request: Request,
    response: Response,
    grant_type: str = Form(...),
    # T.2: ``Annotated[Optional[str], Form()] = None`` is used
    # instead of ``Optional[str] = Form(None)`` because the latter
    # evaluates the default to a truthy ``Form(None)`` object when
    # the function is called directly (e.g. from unit tests). The
    # ``Annotated`` form keeps the default at ``None`` for Python
    # while still being recognised as a form parameter by FastAPI.
    code: Annotated[Optional[str], Form()] = None,
    # OA-101 (RFC 8628 §3.4): ``device_code`` is the canonical polling
    # parameter. The legacy ``code`` alias is still accepted below (with a
    # deprecation warning) and will be removed in a future release.
    device_code: Annotated[Optional[str], Form()] = None,
    redirect_uri: Annotated[Optional[str], Form()] = None,
    client_id: Annotated[Optional[str], Form()] = None,
    client_secret: Annotated[Optional[str], Form()] = None,
    refresh_token: Annotated[Optional[str], Form()] = None,
    scope: Annotated[Optional[str], Form()] = None,
    # RFC 8707 repeated resource parameter (presence selects bound mode for
    # client_credentials; matching the stored binding for other grants).
    resource: Annotated[Optional[List[str]], Form()] = None,
    code_verifier: Annotated[Optional[str], Form()] = None,
    # T.2: client_assertion (RFC 7521) — the JWT-Bearer alternative
    # to ``client_secret_basic``/``client_secret_post``. Accepted on
    # every grant_type that requires client authentication.
    client_assertion_type: Annotated[Optional[str], Form()] = None,
    client_assertion: Annotated[Optional[str], Form()] = None,
    storage: UserStorage = Depends(get_user_storage),
    jwt_service: JWTService = Depends(get_jwt_service),
    oauth2_service: OAuth2Service = Depends(get_oauth2_service),
    refresh_token_service: RefreshTokenService = Depends(get_refresh_token_service),
    claim_policy_service: ClaimPolicyService = Depends(get_claim_policy_service),
    audit_service: AuditService = Depends(get_audit_service),
) -> Union[Token, JSONResponse]:
    """OAuth2 token endpoint - exchanges code for tokens."""
    from authglow.core import config as config_module

    settings = config_module.get_settings()
    # RFC 6749 §5.1: token responses (success and error) MUST NOT be cached.
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"

    basic_client_id, basic_client_secret = _extract_basic_auth(request)
    token_request = TokenRequest(
        grant_type=grant_type,
        client_id=client_id,
        client_secret=client_secret,
        basic_client_id=basic_client_id,
        basic_client_secret=basic_client_secret,
        client_assertion_type=client_assertion_type,
        client_assertion=client_assertion,
        code=code,
        device_code=device_code,
        redirect_uri=redirect_uri,
        refresh_token=refresh_token or request.cookies.get(settings.auth_cookie_refresh_name),
        scope=scope,
        resource=resource,
        code_verifier=code_verifier,
        dpop_proof=extract_dpop_proof(request),
        client_ip=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
    )
    token_context = TokenContext(
        oauth2_service=oauth2_service,
        jwt_service=jwt_service,
        refresh_token_service=refresh_token_service,
        audit_service=audit_service,
        storage=storage,
        settings=settings,
        claim_policy_service=claim_policy_service,
    )

    handler = _GRANT_HANDLERS.get(grant_type)
    if handler is None:
        # CONFORMANCE T.1: AuthGlow explicitly rejects `grant_type=password`
        # (Resource Owner Password Credentials, RFC 6749 §4.3). Only the
        # following grants are accepted on the standard OAuth2 token endpoint:
        #   - authorization_code (with PKCE mandatory)
        #   - client_credentials
        #   - refresh_token
        #   - urn:ietf:params:oauth:grant-type:device_code
        # Password grant is not supported. Browser login uses the same
        # Authorization Code + PKCE flow as every public client.
        raise OAuth2Error(
            UNSUPPORTED_GRANT_TYPE,
            "Unsupported grant_type",
            status_code=400,
        )

    try:
        result = await handler(token_context, token_request)
    except ClaimsRequestError as exc:
        return JSONResponse(
            status_code=400,
            headers={"Cache-Control": "no-store", "Pragma": "no-cache"},
            content={
                "error": "claims_request_invalid",
                "error_description": str(exc),
            },
        )

    if result.set_auth_cookies:
        _set_auth_cookies(
            response,
            result.response.access_token,
            result.response.refresh_token,
            settings,
        )
    return result.response


@limiter.limit("60/minute")
async def exchange_api_key_for_token(
    request: Request,
    api_key_service: APIKeyService = Depends(get_api_key_service),
    storage: UserStorage = Depends(get_user_storage),
    jwt_service: JWTService = Depends(get_jwt_service),
    audit_service: AuditService = Depends(get_audit_service),
) -> Token:
    """Exchange an API key for an access token.

    Send the API key in the Authorization header as: Authorization: Bearer <api_key>
    """
    # Get API key from Authorization header
    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authorization header. Use: Authorization: Bearer <api_key>",
        )

    api_key = auth_header.replace("Bearer ", "")

    # Validate and get API key data
    client_ip = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")
    try:
        key_data = await api_key_service.validate_and_track(
            api_key, ip_address=client_ip, user_agent=user_agent
        )
    except APIKeyLockedException as e:
        await audit_service.log_event(
            event_type="api_key_locked",
            ip_address=client_ip,
            severity="warning",
            metadata={"key_id": e.key_id},
        )
        raise HTTPException(
            status_code=status.HTTP_423_LOCKED,
            detail="API key temporarily locked due to too many failed attempts. Try again later.",
        ) from e
    if not key_data:
        await audit_service.log_event(
            event_type="api_key_invalid",
            ip_address=client_ip,
            severity="warning",
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired API key",
        )

    # Get user
    user = await storage.get_user(key_data.user_id)
    if not user or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found or inactive",
        )

    # Log successful authentication
    await audit_service.log_event(
        event_type=AuditEventType.API_KEY_USED,
        user_id=user.id,
        email=user.email,
        client_id=key_data.key_id,
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
        metadata=APIKeyUsedMetadata(
            key_id=key_data.key_id,
            key_name=key_data.name,
            scopes=list(key_data.scopes),
        ),
    )

    # Return access token with API key scopes
    # VAPT-046: tag the access token with the internal-flow
    # audience so a future resource server that wants to
    # accept only federated OAuth2 traffic can reject tokens
    # minted by the first-party API-key exchange. Claim policy
    # is consulted with ``api_key_id=key_data.key_id`` so a
    # saved API key claim policy is applied. The service
    # REPLACES the default rule set with the saved policy —
    # a brand-new key with no policy emits no extra claims
    # beyond the standard JWT fields, and the admin opts in
    # to RBAC roles / permissions via the Claims tab.
    from authglow.services.jwt import INTERNAL_AUDIENCE

    claim_policy_service = ClaimPolicyService()
    extra_claims = await claim_policy_service.build_claims(
        user,
        api_key_id=key_data.key_id,
        api_key=key_data,
        scopes=list(key_data.scopes),
        target=ClaimTarget.ACCESS_TOKEN,
    )

    return jwt_service.create_token_response(
        user.id,
        user.email,
        key_data.scopes,
        audience=INTERNAL_AUDIENCE,
        extra_claims=extra_claims,
    )


@limiter.limit("10/minute")
async def oauth2_mfa_verify(
    request: Request,
    session_token: str = Form(...),
    code: str = Form(...),
    trust_device: bool = Form(False),
    storage: UserStorage = Depends(get_user_storage),
    oauth2_service: OAuth2Service = Depends(get_oauth2_service),
    mfa_service: MFAService = Depends(get_mfa_service),
    session_service: SessionService = Depends(get_session_service),
    resource: Annotated[Optional[List[str]], Form()] = None,
) -> dict:
    """Verify MFA code and complete OAuth2 authorization."""
    mfa_session = await session_service.get_mfa_session(session_token)
    if not mfa_session:
        raise HTTPException(status_code=401, detail="Invalid or expired session")

    user = await storage.get_user(mfa_session.user_id)
    if (
        not user
        or not getattr(user, "is_active", True)
        or not user.mfa_enabled
        or not user.mfa_verified
    ):
        raise HTTPException(status_code=400, detail="MFA not properly configured")

    is_valid = False

    if user.mfa_secret and len(code) == 6:
        plain_secret = decrypt_totp_secret(user.mfa_secret)
        is_valid = mfa_service.verify_totp(plain_secret, code)
        if is_valid:
            # Self-heal legacy double-encrypted secrets on successful login.
            from authglow.api.mfa import _self_heal_mfa_secret

            await _self_heal_mfa_secret(user, storage, plain_secret)

    if not is_valid and len(code) >= 8:
        try:
            is_valid = await mfa_service.verify_user_backup_code(user.id, code)
        except BackupCodeLockedException as e:
            raise HTTPException(
                status_code=429,
                detail=f"Too many backup code attempts. Retry after {e.retry_after_seconds} seconds.",
                headers={"Retry-After": str(e.retry_after_seconds)},
            ) from e

    if not is_valid:
        raise HTTPException(status_code=401, detail="Invalid MFA code")

    settings = _runtime_settings()
    try:
        mfa_bound, mfa_rsid, mfa_ruri = extract_bound_binding(mfa_session)
    except ResourceBindingError as exc:
        raise OAuth2Error(exc.error, exc.description, status_code=400) from exc

    requested_scopes = mfa_session.scope.split() if mfa_session.scope else []
    bound_decision = None
    if mfa_bound:
        from authglow.services.cimd import CIMDResolutionError
        from authglow.services.oauth.client_resolver import (
            cimd_error_to_oauth,
            resolve_protocol_client,
        )

        try:
            resolved_client = await resolve_protocol_client(
                settings,
                mfa_session.client_id,
                storage=oauth2_service.client_storage,
            )
        except CIMDResolutionError as exc:
            raise cimd_error_to_oauth(exc) from exc
        client = resolved_client.client if resolved_client is not None else None
        if not client or not getattr(client, "is_active", False):
            raise HTTPException(status_code=400, detail="Invalid or inactive OAuth client")
        try:
            reject_bound_dpop(client, extract_dpop_proof(request))
            bound_decision = await evaluate_persisted_bound_transaction(
                settings,
                stored_resource_server_id=mfa_rsid,  # type: ignore[arg-type]
                stored_resource_uri=mfa_ruri,  # type: ignore[arg-type]
                supplied_resource_values=resource,
                client_id=mfa_session.client_id,
                requested_scopes=requested_scopes,
                flow="user",
                allow_oidc_control=True,
            )
        except ResourceBindingError as exc:
            raise OAuth2Error(exc.error, exc.description, status_code=400) from exc
        validated_scope = " ".join(bound_decision.allowed_scopes)
    else:
        try:
            processed_scopes = await oauth2_service.process_scopes(
                mfa_session.client_id, requested_scopes
            )
            validated_scope = " ".join(processed_scopes)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="Invalid scope") from exc

    await storage.update_last_login(user.id)

    if trust_device:
        user_agent = request.headers.get("user-agent", "")
        client_host = request.client.host if request.client else ""
        device_fingerprint = mfa_service.generate_device_fingerprint(user_agent, client_host)
        await mfa_service.add_trusted_device(user.id, device_fingerprint, "Browser")

    await session_service.delete_mfa_session(session_token)

    bound_kwargs: dict = {}
    if mfa_bound:
        bound_kwargs = {"resource_server_id": mfa_rsid, "resource_uri": mfa_ruri}
    auth_code = await oauth2_service.create_authorization_code(
        client_id=mfa_session.client_id,
        user_id=user.id,
        redirect_uri=mfa_session.redirect_uri,
        scope=validated_scope,
        code_challenge=mfa_session.code_challenge,
        code_challenge_method=mfa_session.code_challenge_method,
        nonce=mfa_session.nonce,
        acr="2",
        amr=["pwd", "mfa"],
        state=mfa_session.state,
        requested_claims=getattr(mfa_session, "requested_claims", None),
        **bound_kwargs,
    )

    redirect_url = f"{mfa_session.redirect_uri}?code={auth_code.code}"
    if mfa_session.state:
        redirect_url += f"&state={mfa_session.state}"

    return {
        "authorization_code": auth_code.code,
        "redirect_url": redirect_url,
    }
