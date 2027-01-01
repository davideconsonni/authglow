"""OAuth2 Consent Handler - integrates consent into authorization flow."""

from typing import Annotated, List, Optional

from fastapi import APIRouter, Depends, Form, HTTPException, Request

from authglow.api.dependencies import (
    UserStorage,
    get_audit_service,
    get_client_storage,
    get_oauth2_consent_service,
    get_oauth2_service,
    get_session_service,
    get_user_storage,
)
from authglow.api.oauth_errors import OAuth2Error
from authglow.api.oauth_helpers import _build_oauth_redirect, _first_party_oauth_client
from authglow.core.config import get_settings
from authglow.core.rate_limit import limiter
from authglow.models.audit_events import AuditEventType
from authglow.models.audit_metadata import ConsentMetadata
from authglow.services.audit import AuditService
from authglow.services.dpop import extract_dpop_proof
from authglow.services.oauth.authorize_flow import build_consent_payload
from authglow.services.oauth.resource_binding import (
    INVALID_TARGET,
    BoundResourceDecision,
    ResourceBindingError,
    canonicalize_resource_values,
    evaluate_persisted_bound_transaction,
    extract_bound_binding,
    reject_bound_dpop,
)
from authglow.services.oauth2 import OAuth2Service
from authglow.services.oauth_client import OAuth2ClientStorage
from authglow.services.oauth_consent import OAuth2ConsentService
from authglow.services.session import SessionService

router = APIRouter(tags=["OAuth2 Consent"])

SCOPE_DESCRIPTIONS = {
    "openid": "Verify your identity",
    "profile": "Access your profile information (name, picture)",
    "email": "Access your email address",
    "offline_access": "Allow offline access (refresh tokens)",
    "read": "Read access to your data",
    "write": "Write access to your data",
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


async def _validate_bound_consent_transaction(
    *,
    session: dict,
    client: object | None,
    requested_scopes: list[str],
    supplied_resource: Optional[List[str]],
    request: Request,
) -> Optional[BoundResourceDecision]:
    """Re-run §3.8 live policy for a persisted consent session.

    Returns ``None`` for a legacy transaction. Bound failures raise an
    OAuth2 error before any code/consent side effect; legacy sessions
    cannot be upgraded by supplying ``resource``.
    """
    settings = _runtime_settings()
    try:
        bound, resource_server_id, resource_uri = extract_bound_binding(session)
        supplied_canonical = canonicalize_resource_values(supplied_resource, settings)
        if not bound:
            if supplied_canonical is not None:
                raise ResourceBindingError(INVALID_TARGET, "Invalid or unknown resource")
            return None
        if client is None or not getattr(client, "is_active", False):
            raise HTTPException(status_code=400, detail="Invalid or inactive OAuth client")
        reject_bound_dpop(client, extract_dpop_proof(request))
        return await evaluate_persisted_bound_transaction(
            settings,
            stored_resource_server_id=resource_server_id,  # type: ignore[arg-type]
            stored_resource_uri=resource_uri,  # type: ignore[arg-type]
            supplied_resource_values=supplied_resource,
            client_id=session["client_id"],
            requested_scopes=requested_scopes,
            flow="user",
            allow_oidc_control=True,
        )
    except ResourceBindingError as exc:
        raise OAuth2Error(exc.error, exc.description, status_code=400) from exc


@router.get("/api/oauth2/authorize-info", response_model=None)
async def get_authorize_info(
    client_id: str,
    client_storage: OAuth2ClientStorage = Depends(get_client_storage),
) -> dict:
    """Return public client info for the OAuth authorize page."""
    client = await client_storage.get_client(client_id)
    if client is None and client_id == get_settings().oauth2_client_id:
        client = _first_party_oauth_client(get_settings())
    if not client or not client.is_active:
        raise HTTPException(status_code=400, detail="Invalid client_id")

    return {
        "client_name": client.client_name,
        "client_description": client.description,
        "client_logo_uri": client.logo_uri,
        "client_homepage_uri": client.homepage_uri,
        "client_terms_uri": client.terms_uri,
        "client_privacy_uri": client.privacy_uri,
        "branding": client.branding.model_dump() if client.branding else None,
    }


@router.post("/api/oauth2/consent/check", response_model=None)
@limiter.limit("30/minute")
async def check_consent_auto(
    request: Request,
    session_token: str = Form(...),
    session_service: SessionService = Depends(get_session_service),
    consent_service: OAuth2ConsentService = Depends(get_oauth2_consent_service),
    user_storage: UserStorage = Depends(get_user_storage),
    client_storage: OAuth2ClientStorage = Depends(get_client_storage),
    resource: Annotated[Optional[List[str]], Form()] = None,
) -> dict:
    """Check if user has already consented and auto-create auth code if so.

    ZAP-006: the session token travels in the POST body, never in the
    URL — query strings leak into browser history, server access logs
    and Referer headers. Same transport as ``process_consent`` below.
    """
    session = await session_service.get_consent_session(session_token)
    if not session:
        raise HTTPException(status_code=400, detail="Invalid or expired session")

    user = await user_storage.get_user(session["user_id"])
    if not user:
        raise HTTPException(status_code=400, detail="User not found")

    requested_scopes = session["scope"].split() if session["scope"] else ["read"]
    try:
        bound, resource_server_id, resource_uri = extract_bound_binding(session)
    except ResourceBindingError as exc:
        raise OAuth2Error(exc.error, exc.description, status_code=400) from exc

    client = None
    if bound:
        if not getattr(user, "is_active", True):
            raise HTTPException(status_code=400, detail="Inactive user")
        client = await client_storage.get_client(session["client_id"])

    decision = await _validate_bound_consent_transaction(
        session=session,
        client=client,
        requested_scopes=requested_scopes,
        supplied_resource=resource,
        request=request,
    )
    if decision is not None:
        validated_scopes = list(decision.allowed_scopes)
        validated_scope = " ".join(validated_scopes)
        has_consent, _ = await consent_service.check_consent(
            user_id=user.id,
            client_id=session["client_id"],
            required_scopes=validated_scopes,
            resource_server_id=decision.resource_server_id,
        )
    else:
        validated_scopes = requested_scopes
        validated_scope = session["scope"]
        has_consent, _ = await consent_service.check_consent(
            user_id=user.id,
            client_id=session["client_id"],
            required_scopes=requested_scopes,
        )

    if has_consent:
        oauth2_service = OAuth2Service()
        bound_kwargs: dict = {}
        if decision is not None:
            bound_kwargs = {
                "resource_server_id": decision.resource_server_id,
                "resource_uri": decision.resource_uri,
            }
        auth_code = await oauth2_service.create_authorization_code(
            client_id=session["client_id"],
            user_id=user.id,
            redirect_uri=session["redirect_uri"],
            scope=validated_scope,
            code_challenge=session.get("code_challenge"),
            code_challenge_method=session.get("code_challenge_method"),
            nonce=session.get("nonce"),
            **bound_kwargs,
        )

        redirect_url = _build_oauth_redirect(
            session["redirect_uri"],
            code=auth_code.code,
            state=session.get("state"),
            # RFC 9207 §2: mix-up mitigation — every authorization
            # response carries the issuer identifier.
            iss=get_settings().issuer,
        )

        return {
            "consent_required": False,
            "authorization_code": auth_code.code,
            "redirect_url": redirect_url,
        }

    oauth2_service = OAuth2Service()
    if bound:
        assert decision is not None and client is not None
        payload = {
            "consent_required": True,
            "session_token": session_token,
            "redirect_uri": session["redirect_uri"],
            **build_consent_payload(
                client,
                validated_scope,
                resource_server=decision.resource_server,
                client_id=session["client_id"],
            ),
        }
        return payload

    client = await client_storage.get_client(session["client_id"])
    request_scopes = [
        {"name": s, "description": SCOPE_DESCRIPTIONS.get(s, f"Access to {s}")}
        for s in requested_scopes
    ]

    return {
        "consent_required": True,
        "session_token": session_token,
        "redirect_uri": session["redirect_uri"],
        "client_name": client.client_name if client else session["client_id"],
        "client_id": session["client_id"],
        "client_description": client.description if client else None,
        "client_logo_uri": client.logo_uri if client else None,
        "client_homepage_uri": client.homepage_uri if client else None,
        "client_terms_uri": client.terms_uri if client else None,
        "client_privacy_uri": client.privacy_uri if client else None,
        "branding": client.branding.model_dump() if (client and client.branding) else None,
        "scopes": request_scopes,
    }


@router.post("/oauth2/consent", response_model=None)
@limiter.limit("30/minute")
async def process_consent(
    request: Request,
    session_token: str = Form(...),
    approved: str = Form(...),
    remember: str = Form("false"),
    session_service: SessionService = Depends(get_session_service),
    consent_service: OAuth2ConsentService = Depends(get_oauth2_consent_service),
    oauth2_service: OAuth2Service = Depends(get_oauth2_service),
    audit_service: AuditService = Depends(get_audit_service),
    user_storage: UserStorage = Depends(get_user_storage),
    resource: Annotated[Optional[List[str]], Form()] = None,
) -> dict:
    """Process user's consent decision."""
    session = await session_service.get_consent_session(session_token)
    if not session:
        raise HTTPException(status_code=400, detail="Invalid or expired session")

    requested_scopes = session["scope"].split() if session["scope"] else ["read"]
    try:
        bound, resource_server_id, resource_uri = extract_bound_binding(session)
    except ResourceBindingError as exc:
        raise OAuth2Error(exc.error, exc.description, status_code=400) from exc

    client = None
    decision: Optional[BoundResourceDecision] = None
    if bound:
        user = await user_storage.get_user(session["user_id"])
        if not user or not getattr(user, "is_active", False):
            raise HTTPException(status_code=400, detail="Inactive user")
        client = await oauth2_service.client_storage.get_client(session["client_id"])

    decision = await _validate_bound_consent_transaction(
        session=session,
        client=client,
        requested_scopes=requested_scopes,
        supplied_resource=resource,
        request=request,
    )
    if decision is not None:
        validated_scopes = list(decision.allowed_scopes)
        validated_scope = " ".join(validated_scopes)
        resource_server_id = decision.resource_server_id
        resource_uri = decision.resource_uri
    else:
        validated_scopes = requested_scopes
        validated_scope = session["scope"]

    is_approved = approved.lower() == "true"
    remember_consent = remember.lower() == "true"

    if not is_approved:
        await audit_service.log_event(
            event_type="oauth2_consent_denied",
            user_id=session["user_id"],
            metadata={"client_id": session["client_id"], "scopes": session["scope"]},
            severity="info",
            ip_address=request.client.host if request.client else None,
        )

        redirect_url = _build_oauth_redirect(
            session["redirect_uri"],
            error="access_denied",
            state=session.get("state"),
            # RFC 9207 §2: mix-up mitigation — every authorization
            # response carries the issuer identifier.
            iss=get_settings().issuer,
        )

        return {"approved": False, "redirect_url": redirect_url}

    if remember_consent:
        if decision is not None:
            existing = await consent_service.get_user_consent(
                session["user_id"], session["client_id"], resource_server_id
            )
            existing_scopes = list(getattr(existing, "scopes", None) or []) if existing else []
            merged_scopes = existing_scopes + [
                scope for scope in validated_scopes if scope not in existing_scopes
            ]
            await consent_service.create_consent(
                user_id=session["user_id"],
                client_id=session["client_id"],
                scopes=merged_scopes,
                expires_at=None,
                resource_server_id=resource_server_id,
                resource_uri=resource_uri,
            )
        else:
            await consent_service.create_consent(
                user_id=session["user_id"],
                client_id=session["client_id"],
                scopes=validated_scopes,
                expires_at=None,
            )

    await audit_service.log_event(
        event_type=AuditEventType.CONSENT_GRANTED,
        user_id=session["user_id"],
        client_id=session["client_id"],
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
        metadata=ConsentMetadata(
            client_id=session["client_id"],
            consent_id="",  # Will be set after creation
            granted_by=session["user_id"],
            scopes=validated_scopes,
        ),
        severity="info",
    )

    bound_kwargs: dict = {}
    if decision is not None:
        bound_kwargs = {
            "resource_server_id": resource_server_id,
            "resource_uri": resource_uri,
        }
    auth_code = await oauth2_service.create_authorization_code(
        client_id=session["client_id"],
        user_id=session["user_id"],
        redirect_uri=session["redirect_uri"],
        scope=validated_scope,
        code_challenge=session.get("code_challenge"),
        code_challenge_method=session.get("code_challenge_method"),
        nonce=session.get("nonce"),
        **bound_kwargs,
    )

    await session_service.delete_consent_session(session_token)

    redirect_url = _build_oauth_redirect(
        session["redirect_uri"],
        code=auth_code.code,
        state=session.get("state"),
        # RFC 9207 §2: mix-up mitigation — every authorization
        # response carries the issuer identifier.
        iss=get_settings().issuer,
    )

    return {"approved": True, "authorization_code": auth_code.code, "redirect_url": redirect_url}
