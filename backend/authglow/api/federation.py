"""External Identity Provider federation API.

Provides admin CRUD for external IdP configurations, and the public-facing
login/callback endpoints for federated authentication flows.
"""

from typing import Annotated, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import RedirectResponse

from authglow.api.admin import require_user_with_permission
from authglow.api.dependencies import UserStorage, get_audit_service, get_user_storage
from authglow.api.oauth_helpers import _suspension_detail
from authglow.api.oauth_shared import get_session_service
from authglow.core.config import Settings, get_settings
from authglow.core.json_types import JsonDict
from authglow.core.jwt_singleton import get_jwt_service
from authglow.core.rate_limit import limiter
from authglow.models.audit_events import AuditEventType
from authglow.models.audit_metadata import FederatedLoginMetadata
from authglow.models.federation import (
    ExternalIdpConfig,
    ExternalIdpConfigCreate,
    ExternalIdpConfigResponse,
    ExternalIdpConfigUpdate,
)
from authglow.models.user import User
from authglow.services.audit import AuditService
from authglow.services.dpop import extract_dpop_proof
from authglow.services.federation import FederationService
from authglow.services.federation_callback import (
    FederatedAccountSuspended,
    FederationCallbackError,
    complete_federation_callback,
)
from authglow.services.federation_provider import (
    FederationProviderService as _FederationProviderService,
)
from authglow.services.federation_state import FederationStateError, FederationStateToken
from authglow.services.login_history import LoginHistoryService
from authglow.services.session import SessionService

# Back-compat aliases for Fase 21 transition window
FederationProviderService = _FederationProviderService
FederationStorage = _FederationProviderService

router = APIRouter(tags=["Federation"])


def get_federation_storage() -> FederationStorage:
    return FederationStorage()


def get_federation_service() -> FederationService:
    return FederationService()


def get_login_history_service() -> LoginHistoryService:
    return LoginHistoryService()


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


# ---------------------------------------------------------------------------
# Public endpoints — used by the OAuth authorize / login page
# ---------------------------------------------------------------------------


@router.get("/api/federation/providers", response_model=None)
@limiter.limit("120/minute")
async def list_public_providers(
    request: Request,
    context: Optional[str] = Query(default=None),
    storage: FederationStorage = Depends(get_federation_storage),
    service: FederationService = Depends(get_federation_service),
) -> List[JsonDict]:
    """Return the list of enabled external IdPs for the login UI.

    When ``context`` is provided (``dashboard`` or ``oauth2``), only
    providers whose ``visible_contexts`` includes that value are
    returned.  Without ``context``, all enabled providers are returned.
    """
    return await service.get_providers_for_ui(context=context)


@router.get("/api/federation/login/{provider_id}")
@limiter.limit("20/minute")
async def federation_login(
    request: Request,
    provider_id: str,
    redirect_uri: str = Query(default="/auth/callback"),
    acr_values: Optional[str] = Query(default=None),
    client_id: Optional[str] = Query(default=None),
    oauth_redirect_uri: Optional[str] = Query(default=None),
    scope: Optional[str] = Query(default=None),
    app_state: Optional[str] = Query(default=None),
    code_challenge: Optional[str] = Query(default=None),
    code_challenge_method: Optional[str] = Query(default=None),
    response_type: Optional[str] = Query(default=None),
    oidc_nonce: Optional[str] = Query(default=None),
    storage: FederationStorage = Depends(get_federation_storage),
    audit_service: AuditService = Depends(get_audit_service),
    service: FederationService = Depends(get_federation_service),
    resource: Annotated[Optional[List[str]], Query()] = None,
) -> RedirectResponse:
    """Initiate federated login — redirect user to the external IdP.

    The CSRF protection for the OAuth2/OIDC authorization code flow
    (RFC 6749 §10.12) is provided by a signed JWT state token: all
    callback context (provider_id, redirect_uri, nonce, expiry) is
    embedded in the token claims and protected by a signature. This
    keeps the flow stateless — no shared store, no session cookie —
    which is required for serverless deployments.

    When optional OAuth2 authorization context parameters are provided
    (``client_id``, ``oauth_redirect_uri``, ``scope``, …), they are
    embedded in the state token so the callback can bridge back into
    the OAuth2 authorization-code flow instead of returning plain JSON
    tokens.
    """
    provider = await storage.get_provider(provider_id)
    if not provider or not provider.enabled:
        raise HTTPException(status_code=404, detail="Provider not found or disabled")
    if not provider.issuer.startswith(("http://", "https://")):
        raise HTTPException(
            status_code=400, detail="Provider issuer must start with http:// or https://"
        )

    settings = _runtime_settings()
    callback_uri = f"{settings.base_url.rstrip('/')}/api/federation/callback"
    state_token = FederationStateToken()

    oauth2_context: Optional[dict] = None
    if client_id and oauth_redirect_uri:
        oauth2_context = {
            "client_id": client_id,
            "oauth_redirect_uri": oauth_redirect_uri,
            "scope": scope or "read",
            "app_state": app_state or "",
            "code_challenge": code_challenge or "",
            "code_challenge_method": code_challenge_method or "",
            "response_type": response_type or "code",
            "oidc_nonce": oidc_nonce or "",
        }
        if resource:
            from authglow.services.oauth.resource_binding import (
                ResourceBindingError,
                reject_bound_dpop,
                resolve_bound_authorization,
            )

            requested_scopes = (scope or "read").split()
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
                raise HTTPException(status_code=400, detail=exc.error) from exc
            if decision is not None:
                from authglow.services.oauth_client import OAuth2ClientStorage

                client = await OAuth2ClientStorage().get_client(client_id)
                try:
                    reject_bound_dpop(client, extract_dpop_proof(request))
                except ResourceBindingError as exc:
                    raise HTTPException(status_code=400, detail=exc.error) from exc
                oauth2_context["resource_server_id"] = decision.resource_server_id
                oauth2_context["resource_uri"] = decision.resource_uri
    elif resource:
        raise HTTPException(status_code=400, detail="invalid_request")

    signed = state_token.sign(
        provider_id=provider.id,
        redirect_uri=callback_uri,
        oauth2_context=oauth2_context,
    )

    # Audit: federation login initiated
    await audit_service.log_event(
        event_type=AuditEventType.FEDERATED_LOGIN_INITIATED,
        user_id=None,
        email=None,
        client_id=client_id,
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
        metadata=FederatedLoginMetadata(
            provider=provider.id,
            provider_subject="",  # Not known yet
            client_id=client_id or "",
        ),
    )

    try:
        auth_url, _state, _nonce = await service.get_authorization_url(
            provider,
            redirect_uri=callback_uri,
            state=signed["state"],
            nonce=signed["nonce"],
            acr_values=acr_values,
        )
        return RedirectResponse(url=auth_url, status_code=302)
    except Exception as e:
        # VAPT-073: upstream IdP response fragments must not reach the
        # client — generic detail, full error server-side.
        await audit_service.log_event(
            event_type=AuditEventType.FEDERATED_LOGIN_FAILED,
            severity="warning",
            metadata=FederatedLoginMetadata(
                provider=provider.id,
                provider_subject="",
                failure_reason=f"provider_unreachable: {type(e).__name__}",
            ),
        )
        raise HTTPException(
            status_code=502,
            detail="Failed to reach the external provider",
        ) from e


@router.get("/api/federation/callback")
@limiter.limit("30/minute")
async def federation_callback(
    request: Request,
    code: str,
    state: str,
    provider_id: Optional[str] = Query(default=None),
    storage: FederationStorage = Depends(get_federation_storage),
    audit_service: AuditService = Depends(get_audit_service),
    user_storage: UserStorage = Depends(get_user_storage),
    federation_service: FederationService = Depends(get_federation_service),
    login_history_service: LoginHistoryService = Depends(get_login_history_service),
    session_service: SessionService = Depends(get_session_service),
) -> RedirectResponse:
    """Handle the redirect callback from the external IdP.

    Security (RFC 6749 §10.12, OIDC Core §3.1.2.1 / §15.5.2):
        * ``state`` is a signed JWT generated at ``/api/federation/login``.
          Any tampering, expiry, or signature failure aborts the flow.
        * The ``provider_id`` claim in the state must match the query
          parameter, so a state from one provider cannot be replayed
          against another.
        * When the IdP returns an ``id_token`` (OIDC), the ``nonce``
          claim is verified against the value bound to the state.
    """
    state_claims: dict = {}
    try:
        state_claims = FederationStateToken().verify(state)
    except FederationStateError as e:
        await audit_service.log_event(
            event_type=AuditEventType.FEDERATED_LOGIN_FAILED,
            email="unknown",
            metadata=FederatedLoginMetadata(
                provider=provider_id or "unknown",
                provider_subject="",
                failure_reason=f"state_invalid: {e}",
            ),
        )
        raise HTTPException(status_code=400, detail=f"Invalid state: {e}") from e

    resolved_provider_id = provider_id or state_claims.get("provider_id")
    if not resolved_provider_id:
        raise HTTPException(status_code=400, detail="Missing provider_id in request or state")

    if (
        provider_id
        and state_claims.get("provider_id")
        and state_claims.get("provider_id") != provider_id
    ):
        await audit_service.log_event(
            event_type=AuditEventType.FEDERATED_LOGIN_FAILED,
            email="unknown",
            metadata=FederatedLoginMetadata(
                provider=provider_id,
                provider_subject="",
                failure_reason="provider_mismatch",
            ),
        )
        raise HTTPException(status_code=400, detail="State provider does not match request")

    provider = await storage.get_provider(resolved_provider_id)
    if not provider or not provider.enabled:
        raise HTTPException(status_code=404, detail="Provider not found or disabled")

    service = federation_service
    redirect_uri = state_claims["redirect_uri"]
    settings = _runtime_settings()
    client_ip = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")
    oauth2_ctx = FederationStateToken.get_oauth2_context(state_claims)

    try:
        login = await complete_federation_callback(
            federation_service=service,
            user_storage=user_storage,
            audit_service=audit_service,
            login_history_service=login_history_service,
            session_service=session_service,
            jwt_service=await get_jwt_service(),
            settings=settings,
            provider=provider,
            code=code,
            redirect_uri=redirect_uri,
            nonce=state_claims.get("nonce"),
            oauth2_ctx=oauth2_ctx,
            client_ip=client_ip,
            user_agent=user_agent,
            dpop_proof=extract_dpop_proof(request),
        )

        await audit_service.log_event(
            event_type=AuditEventType.FEDERATED_LOGIN_SUCCESS,
            user_id=login.user.id,
            email=login.user.email,
            metadata=FederatedLoginMetadata(
                provider=resolved_provider_id,
                provider_subject=login.external_id,
                email_verified=True,
            ),
        )

        response = RedirectResponse(url=login.redirect_url, status_code=302)
        _set_federation_session_cookies(
            response,
            settings,
            access_token=login.access_token,
            refresh_token=login.refresh_token,
        )
        if login.consent_session_token:
            _set_consent_session_cookie(response, login.consent_session_token)
        return response

    except FederatedAccountSuspended as exc:
        raise HTTPException(
            status_code=status.HTTP_423_LOCKED,
            detail=_suspension_detail(exc.suspended_until),
        ) from exc
    except FederationCallbackError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    except Exception as e:
        await audit_service.log_event(
            event_type=AuditEventType.FEDERATED_LOGIN_FAILED,
            email="unknown",
            metadata=FederatedLoginMetadata(
                provider=provider_id or provider.id,
                provider_subject="",
                failure_reason=str(e),
            ),
        )
        # VAPT-073: generic detail — str(e) stays server-side (audit above).
        raise HTTPException(status_code=400, detail="Federation login failed") from e


def _set_federation_session_cookies(
    response: RedirectResponse,
    settings: Settings,
    *,
    access_token: str,
    refresh_token: Optional[str],
) -> None:
    """Write the first-party session cookies for the federated login."""
    response.set_cookie(
        key=settings.auth_cookie_access_name,
        value=access_token,
        httponly=True,
        secure=settings.auth_cookie_secure,
        samesite="lax",
        max_age=int(settings.access_token_expire_minutes * 60),
        path=settings.auth_cookie_path,
    )
    if refresh_token is None:
        return
    response.set_cookie(
        key=settings.auth_cookie_refresh_name,
        value=refresh_token,
        httponly=True,
        secure=settings.auth_cookie_secure,
        samesite="lax",
        max_age=int(settings.refresh_token_expire_days * 86400),
        path=settings.auth_cookie_path,
    )


def _set_consent_session_cookie(response: RedirectResponse, session_token: str) -> None:
    """Bind the pending consent screen to the browser (600s, root path)."""
    response.set_cookie(
        key="__Host-authglow-consent-session",
        value=session_token,
        httponly=True,
        secure=True,
        samesite="lax",
        max_age=600,
        path="/",
    )


# ---------------------------------------------------------------------------
# Admin CRUD
# ---------------------------------------------------------------------------


@router.post("/api/oauth2/federated-consent", response_model=None)
async def federated_consent_check(
    request: Request,
    session_service: SessionService = Depends(get_session_service),
) -> dict:
    """Check for a pending federated-login consent session.

    Called by the OAuth authorize page after a federation callback
    redirect. Reads the ``__Host-authglow-consent-session`` httpOnly
    cookie, validates the session, and returns consent data the frontend
    can render. Deletes the cookie on success.
    """
    session_token = request.cookies.get("__Host-authglow-consent-session")
    if not session_token:
        return {"consent_required": False}

    session = await session_service.get_consent_session(session_token)
    if not session:
        return {"consent_required": False}

    from authglow.services.oauth.authorize_flow import build_consent_payload
    from authglow.services.oauth.resource_binding import (
        ResourceBindingError,
        evaluate_persisted_bound_transaction,
        extract_bound_binding,
        reject_bound_dpop,
    )
    from authglow.services.cimd import CIMDResolutionError
    from authglow.services.oauth.client_resolver import resolve_protocol_client
    from authglow.services.oauth_client import OAuth2ClientStorage

    client_storage = OAuth2ClientStorage()
    try:
        resolved_client = await resolve_protocol_client(
            _runtime_settings(), session["client_id"], storage=client_storage
        )
    except CIMDResolutionError:
        resolved_client = None
    client = resolved_client.client if resolved_client is not None else None
    if not client or not client.is_active:
        await session_service.delete_consent_session(session_token)
        return {"consent_required": False}

    requested_scopes = session["scope"].split() if session.get("scope") else ["read"]
    try:
        bound, resource_server_id, resource_uri = extract_bound_binding(session)
    except ResourceBindingError:
        await session_service.delete_consent_session(session_token)
        return {"consent_required": False}

    resource_server = None
    if bound:
        settings = _runtime_settings()
        try:
            reject_bound_dpop(client, None)
            decision = await evaluate_persisted_bound_transaction(
                settings,
                stored_resource_server_id=resource_server_id,  # type: ignore[arg-type]
                stored_resource_uri=resource_uri,  # type: ignore[arg-type]
                supplied_resource_values=None,
                client_id=session["client_id"],
                requested_scopes=requested_scopes,
                flow="user",
                allow_oidc_control=True,
            )
        except ResourceBindingError:
            await session_service.delete_consent_session(session_token)
            return {"consent_required": False}
        resource_server = decision.resource_server
        requested_scopes = list(decision.allowed_scopes)

    payload = {
        "consent_required": True,
        "session_token": session["session_token"],
        **build_consent_payload(
            client,
            " ".join(requested_scopes),
            resource_server=resource_server,
            client_id=session["client_id"] if bound else None,
        ),
    }
    return payload


@router.post("/api/federation/providers", response_model=ExternalIdpConfigResponse)
@limiter.limit("30/minute")
async def create_provider(
    request: Request,
    provider_data: ExternalIdpConfigCreate,
    current_user: User = require_user_with_permission("clients.manage"),
    storage: FederationStorage = Depends(get_federation_storage),
) -> ExternalIdpConfig:
    """Admin: create a new external IdP provider."""

    if not provider_data.issuer.startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="Issuer must start with http:// or https://")

    provider = ExternalIdpConfig(
        label=provider_data.label,
        description=provider_data.description,
        issuer=provider_data.issuer,
        client_id=provider_data.client_id,
        client_secret=provider_data.client_secret,
        scopes=provider_data.scopes,
        icon_uri=provider_data.icon_uri,
        logo_uri=provider_data.logo_uri,
        enabled=provider_data.enabled,
        auth_levels=provider_data.auth_levels,
        claims_mapping=provider_data.claims_mapping
        or ExternalIdpConfig.model_fields["claims_mapping"].default,
        rate_limit_per_minute=provider_data.rate_limit_per_minute,
    )
    created = await storage.create_provider(provider)
    return created


@router.get("/api/federation/admin/providers", response_model=List[ExternalIdpConfigResponse])
async def list_all_providers(
    current_user: User = require_user_with_permission(["clients.manage", "admin.read"]),
    storage: FederationStorage = Depends(get_federation_storage),
) -> List[ExternalIdpConfig]:
    """Admin: list all providers (including disabled)."""
    return await storage.list_providers(enabled_only=False)


@router.get(
    "/api/federation/admin/providers/{provider_id}", response_model=ExternalIdpConfigResponse
)
async def get_provider(
    provider_id: str,
    current_user: User = require_user_with_permission(["clients.manage", "admin.read"]),
    storage: FederationStorage = Depends(get_federation_storage),
) -> ExternalIdpConfig:
    """Admin: get a single provider."""
    provider = await storage.get_provider(provider_id)
    if not provider:
        raise HTTPException(status_code=404, detail="Provider not found")
    return provider


@router.put(
    "/api/federation/admin/providers/{provider_id}", response_model=ExternalIdpConfigResponse
)
@limiter.limit("60/minute")
async def update_provider(
    request: Request,
    provider_id: str,
    updates: ExternalIdpConfigUpdate,
    current_user: User = require_user_with_permission("clients.manage"),
    storage: FederationStorage = Depends(get_federation_storage),
) -> ExternalIdpConfig:
    """Admin: update a provider."""
    update_data = updates.model_dump(exclude_unset=True)
    updated = await storage.update_provider(provider_id, update_data)
    if not updated:
        raise HTTPException(status_code=404, detail="Provider not found")
    return updated


@router.delete("/api/federation/admin/providers/{provider_id}", response_model=None)
@limiter.limit("60/minute")
async def delete_provider(
    request: Request,
    provider_id: str,
    current_user: User = require_user_with_permission("clients.manage"),
    storage: FederationStorage = Depends(get_federation_storage),
) -> dict:
    """Admin: delete a provider."""
    deleted = await storage.delete_provider(provider_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Provider not found")
    return {"status": "deleted", "provider_id": provider_id}


@router.patch("/api/federation/admin/providers/{provider_id}/toggle", response_model=None)
async def toggle_provider(
    provider_id: str,
    current_user: User = require_user_with_permission("clients.manage"),
    storage: FederationStorage = Depends(get_federation_storage),
) -> ExternalIdpConfig:
    """Admin: toggle provider enabled/disabled."""
    provider = await storage.get_provider(provider_id)
    if not provider:
        raise HTTPException(status_code=404, detail="Provider not found")
    updated = await storage.update_provider(provider_id, {"enabled": not provider.enabled})
    assert updated is not None
    return updated
