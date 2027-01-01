"""Federated login callback: IdP exchange and local identity resolution.

Extracted from ``api/federation.py`` (CLEAN-10). The router keeps the
signed ``state`` verification, the provider lookup and the HTTP responses;
this module performs the token exchange, the identity resolution and the
session/token bookkeeping, reporting refusals with domain errors that the
router maps to the historical status codes and messages.

The services the tests patch on ``authglow.api.federation`` (the RP
service, ``LoginHistoryService``, ``get_jwt_service``, ``get_settings``)
are instantiated by the router and injected here; the modules that the
tests patch at their source (refresh tokens, claim policy, password
hashing) are imported lazily inside the function so those patches keep
applying.
"""

import secrets
from dataclasses import dataclass
from datetime import datetime
from typing import Dict, Optional

import jwt as pyjwt

from authglow.core.config import Settings
from authglow.core.datetime import utcnow
from authglow.core.json_types import JsonDict
from authglow.models.audit_events import AuditEventType
from authglow.models.audit_metadata import FederatedLoginMetadata
from authglow.models.federation import ExternalIdpConfig
from authglow.models.user import User
from authglow.services.audit import AuditService
from authglow.services.federation import FederationService
from authglow.services.jwt import JWTService
from authglow.services.login_history import LoginHistoryService
from authglow.services.session import SessionService
from authglow.services.user import UserService


class FederationCallbackError(Exception):
    """A refused federated login; the router renders ``status_code`` + ``detail``."""

    def __init__(self, detail: str, status_code: int = 400) -> None:
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code


class FederatedAccountSuspended(FederationCallbackError):
    """A still-suspended local account; the router renders the 423 payload."""

    def __init__(self, suspended_until: datetime) -> None:
        super().__init__("Account is suspended", status_code=423)
        self.suspended_until = suspended_until


@dataclass(frozen=True)
class FederatedLogin:
    """The local identity plus the redirect the router must render.

    ``refresh_token`` is the cookie value for this branch: the persisted
    refresh token on the dashboard flow, the JWT one on the OAuth2 code
    flow, ``None`` when the consent screen follows. They are distinct
    artefacts by design.
    """

    user: User
    external_id: str
    redirect_url: str
    access_token: str
    refresh_token: Optional[str] = None
    consent_session_token: Optional[str] = None


@dataclass(frozen=True)
class _MintedLogin:
    """Intermediate result: identity plus the two refresh artefacts."""

    user: User
    external_id: str
    access_token: str
    stored_refresh_token: str
    issued_refresh_token: str


@dataclass(frozen=True)
class _BoundFederationPreflight:
    """Validated bound federation OAuth2 context, before any token mint."""

    client: object
    decision: object


async def _mint_login(
    *,
    federation_service: FederationService,
    user_storage: UserService,
    audit_service: AuditService,
    login_history_service: LoginHistoryService,
    jwt_service: JWTService,
    settings: Settings,
    provider: ExternalIdpConfig,
    code: str,
    redirect_uri: str,
    nonce: Optional[str],
    client_ip: Optional[str],
    user_agent: Optional[str],
) -> _MintedLogin:
    """Exchange the authorization code, resolve the user and mint tokens."""
    token_response = await federation_service.exchange_code(provider, code, redirect_uri)
    access_token = token_response.get("access_token")
    if not access_token:
        raise FederationCallbackError("No access token in response")

    id_token = token_response.get("id_token")
    if id_token:
        try:
            await federation_service.verify_id_token(provider, id_token, nonce=nonce)
        except Exception as e:
            # VAPT-073: JWT validation internals must not reach the client
            # — generic detail, full error server-side.
            await audit_service.log_event(
                event_type=AuditEventType.FEDERATED_LOGIN_FAILED,
                severity="warning",
                metadata=FederatedLoginMetadata(
                    provider=provider.id,
                    provider_subject="",
                    failure_reason=f"id_token_invalid: {type(e).__name__}",
                ),
            )
            raise FederationCallbackError("ID token validation failed") from e

    claims = await federation_service.fetch_userinfo(provider, access_token)
    mapped = await federation_service.map_claims_to_user(provider, claims)

    external_id = mapped.get("external_id", "")
    email = mapped.get("email", "")

    user = await _resolve_user(
        user_storage=user_storage,
        provider=provider,
        mapped=mapped,
        claims=claims,
        token_response=token_response,
        external_id=external_id,
        email=email,
    )

    if user.suspended_until and utcnow() < user.suspended_until:
        raise FederatedAccountSuspended(user.suspended_until)

    await user_storage.update_last_login(user.id)

    await login_history_service.record_login(
        user_id=user.id,
        email=user.email,
        success=True,
        ip_address=client_ip,
        user_agent=user_agent,
    )

    from authglow.services.refresh_token import RefreshTokenService

    stored_rt = await RefreshTokenService().create_refresh_token(
        user_id=user.id,
        client_id="federation_grant",
        scopes=user.scopes,
        issued_ip=client_ip,
        # VAPT-058: lifetime is policy, not a hardcoded constant.
        expires_in_days=settings.refresh_token_expire_days,
    )
    assert stored_rt.token is not None  # narrowed: always set on creation

    # Federation callbacks always hit the default first-party policy (the
    # federation IdP is the caller, the AuthGlow session is the user).
    # ``client_id=None`` falls back to the default rule set.
    from authglow.models.claim_policy import ClaimTarget
    from authglow.services.claim_policy import ClaimPolicyService

    extra_claims = await ClaimPolicyService().build_claims(
        user,
        client_id=None,
        scopes=list(user.scopes),
        target=ClaimTarget.ACCESS_TOKEN,
    )

    tokens = jwt_service.create_token_response(
        user_id=user.id,
        email=user.email,
        scopes=user.scopes,
        include_refresh=True,
        extra_claims=extra_claims,
    )
    assert tokens.refresh_token is not None  # narrowed: include_refresh=True

    return _MintedLogin(
        user=user,
        external_id=external_id,
        access_token=tokens.access_token,
        stored_refresh_token=stored_rt.token,
        issued_refresh_token=tokens.refresh_token,
    )


async def complete_federation_callback(
    *,
    federation_service: FederationService,
    user_storage: UserService,
    audit_service: AuditService,
    login_history_service: LoginHistoryService,
    session_service: SessionService,
    jwt_service: JWTService,
    settings: Settings,
    provider: ExternalIdpConfig,
    code: str,
    redirect_uri: str,
    nonce: Optional[str],
    oauth2_ctx: Optional[Dict[str, str]],
    client_ip: Optional[str],
    user_agent: Optional[str],
    dpop_proof: Optional[str] = None,
) -> FederatedLogin:
    """Run the login stages and decide the redirect the router renders."""
    bound_preflight: Optional[_BoundFederationPreflight] = None
    if oauth2_ctx is not None:
        # Bound federation validates the resource/live policy before any
        # local session token or refresh token is minted; refusals issue
        # nothing (spec §3.2, §3.8).
        bound_preflight = await _prepare_bound_federation(
            oauth2_ctx=oauth2_ctx,
            settings=settings,
            dpop_proof=dpop_proof,
        )

    login = await _mint_login(
        federation_service=federation_service,
        user_storage=user_storage,
        audit_service=audit_service,
        login_history_service=login_history_service,
        jwt_service=jwt_service,
        settings=settings,
        provider=provider,
        code=code,
        redirect_uri=redirect_uri,
        nonce=nonce,
        client_ip=client_ip,
        user_agent=user_agent,
    )

    if oauth2_ctx is None:
        return FederatedLogin(
            user=login.user,
            external_id=login.external_id,
            redirect_url=f"{settings.frontend_base_url}/dashboard?fed=1",
            access_token=login.access_token,
            refresh_token=login.stored_refresh_token,
        )
    return await _bind_oauth2_session(
        login=login,
        oauth2_ctx=oauth2_ctx,
        settings=settings,
        session_service=session_service,
        bound_preflight=bound_preflight,
    )


async def _prepare_bound_federation(
    *,
    oauth2_ctx: Dict[str, str],
    settings: Settings,
    dpop_proof: Optional[str],
) -> Optional[_BoundFederationPreflight]:
    """Resolve and live-validate a bound federation OAuth2 context.

    Returns ``None`` for a legacy (no resource binding) context.
    """
    from authglow.services.oauth.resource_binding import (
        INVALID_TARGET,
        ResourceBindingError,
        canonicalize_resource_values,
        evaluate_persisted_bound_transaction,
        get_active_resource_server,
        is_bound_value,
        reject_bound_dpop,
    )

    raw_rsid = oauth2_ctx.get("resource_server_id")
    raw_ruri = oauth2_ctx.get("resource_uri")
    if not raw_ruri and isinstance(oauth2_ctx.get("resource"), str):
        raw_ruri = oauth2_ctx.get("resource")
    rs_bound = is_bound_value(raw_rsid)
    ru_bound = is_bound_value(raw_ruri)
    if not rs_bound and not ru_bound:
        return None
    if rs_bound and not ru_bound:
        raise FederationCallbackError(INVALID_TARGET)

    from authglow.services.oauth2 import OAuth2Service
    from authglow.services.oauth_client import OAuth2ClientStorage

    oauth2_svc = OAuth2Service()
    try:
        canonical = canonicalize_resource_values([raw_ruri], settings)
        if canonical is None:
            raise ResourceBindingError(INVALID_TARGET, "Invalid or unknown resource")
        if rs_bound:
            resource_server_id = str(raw_rsid)
        else:
            server = await get_active_resource_server(settings, canonical)
            if server is None:
                raise ResourceBindingError(INVALID_TARGET, "Invalid or unknown resource")
            resource_server_id = server.resource_server_id
    except ResourceBindingError as exc:
        raise FederationCallbackError(exc.error) from exc

    client = await OAuth2ClientStorage().get_client(oauth2_ctx["client_id"])
    if not client or not getattr(client, "is_active", False):
        raise FederationCallbackError("Invalid OAuth2 client_id")

    if not await oauth2_svc.verify_redirect_uri(
        oauth2_ctx["client_id"], oauth2_ctx["oauth_redirect_uri"]
    ):
        raise FederationCallbackError("Invalid OAuth2 redirect_uri")

    requested_scopes = oauth2_ctx["scope"].split() if oauth2_ctx.get("scope") else ["read"]
    try:
        reject_bound_dpop(client, dpop_proof)
        decision = await evaluate_persisted_bound_transaction(
            settings,
            stored_resource_server_id=resource_server_id,
            stored_resource_uri=canonical,
            supplied_resource_values=None,
            client_id=oauth2_ctx["client_id"],
            requested_scopes=requested_scopes,
            flow="user",
            allow_oidc_control=True,
        )
    except ResourceBindingError as exc:
        raise FederationCallbackError(exc.error) from exc
    return _BoundFederationPreflight(client=client, decision=decision)


async def _bind_oauth2_session(
    *,
    login: _MintedLogin,
    oauth2_ctx: Dict[str, str],
    settings: Settings,
    session_service: SessionService,
    bound_preflight: Optional[_BoundFederationPreflight] = None,
) -> FederatedLogin:
    """Validate the OAuth2 context then mint a code or open consent."""
    from authglow.services.oauth2 import OAuth2Service
    from authglow.services.oauth_client import OAuth2ClientStorage
    from authglow.services.oauth_consent import OAuth2ConsentService

    oauth2_svc = OAuth2Service()

    if bound_preflight is not None:
        decision = bound_preflight.decision
        client = bound_preflight.client
        if not client or not getattr(client, "is_active", False):
            raise FederationCallbackError("Invalid OAuth2 client_id")
        validated_scope = " ".join(decision.allowed_scopes)  # type: ignore[attr-defined]
        resource_server_id = decision.resource_server_id  # type: ignore[attr-defined]
        resource_uri = decision.resource_uri  # type: ignore[attr-defined]
        has_consent, _ = await OAuth2ConsentService().check_consent(
            user_id=login.user.id,
            client_id=oauth2_ctx["client_id"],
            required_scopes=decision.allowed_scopes,  # type: ignore[attr-defined]
            resource_server_id=resource_server_id,
        )
    else:
        client = await OAuth2ClientStorage().get_client(oauth2_ctx["client_id"])
        if not client or not client.is_active:
            raise FederationCallbackError("Invalid OAuth2 client_id")

        if not await oauth2_svc.verify_redirect_uri(
            oauth2_ctx["client_id"], oauth2_ctx["oauth_redirect_uri"]
        ):
            raise FederationCallbackError("Invalid OAuth2 redirect_uri")

        requested_scopes = oauth2_ctx["scope"].split() if oauth2_ctx.get("scope") else ["read"]
        try:
            processed_scopes = await oauth2_svc.process_scopes(
                oauth2_ctx["client_id"], requested_scopes
            )
            validated_scope = " ".join(processed_scopes)
        except ValueError as exc:
            raise FederationCallbackError("Invalid scope") from exc

        has_consent, _ = await OAuth2ConsentService().check_consent(
            user_id=login.user.id,
            client_id=oauth2_ctx["client_id"],
            required_scopes=validated_scope.split() if validated_scope else ["read"],
        )
        resource_server_id = None
        resource_uri = None

    if has_consent:
        bound_kwargs: dict = {}
        if resource_server_id is not None and resource_uri is not None:
            bound_kwargs = {
                "resource_server_id": resource_server_id,
                "resource_uri": resource_uri,
            }
        auth_code = await oauth2_svc.create_authorization_code(
            client_id=oauth2_ctx["client_id"],
            user_id=login.user.id,
            redirect_uri=oauth2_ctx["oauth_redirect_uri"],
            scope=validated_scope,
            code_challenge=oauth2_ctx.get("code_challenge"),
            code_challenge_method=oauth2_ctx.get("code_challenge_method"),
            nonce=oauth2_ctx.get("oidc_nonce"),
            **bound_kwargs,
        )
        redirect_url = f"{oauth2_ctx['oauth_redirect_uri']}?code={auth_code.code}"
        if oauth2_ctx.get("app_state"):
            redirect_url += f"&state={oauth2_ctx['app_state']}"
        return FederatedLogin(
            user=login.user,
            external_id=login.external_id,
            redirect_url=redirect_url,
            access_token=login.access_token,
            refresh_token=login.issued_refresh_token,
        )

    consent_bound_kwargs: dict = {}
    if resource_server_id is not None and resource_uri is not None:
        consent_bound_kwargs = {
            "resource_server_id": resource_server_id,
            "resource_uri": resource_uri,
        }
    consent_session = await session_service.create_consent_session(
        user_id=login.user.id,
        client_id=oauth2_ctx["client_id"],
        redirect_uri=oauth2_ctx["oauth_redirect_uri"],
        scope=validated_scope,
        state=oauth2_ctx.get("app_state") or None,
        code_challenge=oauth2_ctx.get("code_challenge") or None,
        code_challenge_method=oauth2_ctx.get("code_challenge_method") or None,
        nonce=oauth2_ctx.get("oidc_nonce") or None,
        **consent_bound_kwargs,
    )
    return FederatedLogin(
        user=login.user,
        external_id=login.external_id,
        redirect_url=f"{settings.frontend_base_url}/oauth2/authorize?fed=1",
        access_token=login.access_token,
        refresh_token=None,
        consent_session_token=consent_session["session_token"],
    )


async def _resolve_user(
    *,
    user_storage: UserService,
    provider: ExternalIdpConfig,
    mapped: Dict[str, str],
    claims: JsonDict,
    token_response: JsonDict,
    external_id: str,
    email: str,
) -> User:
    """Two-phase identity resolution on ``(provider_id, external_id)``.

    VAPT-035: the canonical pair is ``(provider_id, sub)``; email is only
    a discovery hint and auto-links only when the IdP asserts
    ``email_verified``.
    """
    user: Optional[User] = await user_storage.get_by_external_id(provider.id, external_id)

    if user is not None:
        if not user.is_active:
            raise FederationCallbackError(
                "Account is deactivated. Contact support for assistance.",
                status_code=403,
            )
        if _apply_profile_updates(user, mapped):
            await user_storage.update_user(user)
        return user

    if email:
        existing_user = await user_storage.get_user_by_email(email)
        if existing_user is not None:
            email_verified = claims.get("email_verified")
            if not email_verified:
                id_token_raw = token_response.get("id_token")
                if id_token_raw:
                    try:
                        decoded = pyjwt.decode(id_token_raw, options={"verify_signature": False})
                        email_verified = decoded.get("email_verified", False)
                    except Exception:
                        pass

            if not email_verified:
                raise FederationCallbackError(
                    (
                        "An account with this email already exists but the "
                        "identity provider did not verify the email address. "
                        "Please sign in with your existing credentials and "
                        "link this provider from your account settings."
                    ),
                    status_code=403,
                )

            user = existing_user
            if not user.is_active:
                raise FederationCallbackError(
                    "Account is deactivated. Contact support for assistance.",
                    status_code=403,
                )
            requires_update = False
            if not user.is_federated:
                user.is_federated = True
                user.email_verified = True
                requires_update = True
            if _apply_profile_updates(user, mapped):
                requires_update = True
            if requires_update:
                await user_storage.update_user(user)
            await user_storage.link_federated_identity(user.id, provider.id, external_id)
            return user

    from authglow.services.password import hash_password_async

    created = User(
        email=email or f"{external_id}@federated.local",
        hashed_password=await hash_password_async(secrets.token_urlsafe(32)),
        first_name=mapped.get("given_name") or mapped.get("name", ""),
        last_name=mapped.get("family_name", ""),
        scopes=["read"],
        is_federated=True,
        email_verified=True,
    )
    created = await user_storage.create_user(created)
    await user_storage.link_federated_identity(created.id, provider.id, external_id)
    return created


def _apply_profile_updates(user: User, mapped: Dict[str, str]) -> bool:
    """Copy the mapped names onto ``user``; return whether anything changed."""
    changed = False
    first_name = mapped.get("given_name") or mapped.get("name", "")
    last_name = mapped.get("family_name", "")
    if first_name:
        user.first_name = first_name
        changed = True
    if last_name:
        user.last_name = last_name
        changed = True
    return changed
