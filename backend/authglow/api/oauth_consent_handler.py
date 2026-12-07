"""OAuth2 Consent Handler - integrates consent into authorization flow."""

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
from authglow.api.oauth_helpers import _build_oauth_redirect, _first_party_oauth_client
from authglow.core.config import get_settings
from authglow.core.rate_limit import limiter
from authglow.models.audit_events import AuditEventType
from authglow.models.audit_metadata import ConsentMetadata
from authglow.services.audit import AuditService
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

    has_consent, _ = await consent_service.check_consent(
        user_id=user.id,
        client_id=session["client_id"],
        required_scopes=requested_scopes,
    )

    if has_consent:
        oauth2_service = OAuth2Service()
        auth_code = await oauth2_service.create_authorization_code(
            client_id=session["client_id"],
            user_id=user.id,
            redirect_uri=session["redirect_uri"],
            scope=session["scope"],
            code_challenge=session.get("code_challenge"),
            code_challenge_method=session.get("code_challenge_method"),
            nonce=session.get("nonce"),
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
) -> dict:
    """Process user's consent decision."""
    session = await session_service.get_consent_session(session_token)
    if not session:
        raise HTTPException(status_code=400, detail="Invalid or expired session")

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

    requested_scopes = session["scope"].split() if session["scope"] else ["read"]

    if remember_consent:
        await consent_service.create_consent(
            user_id=session["user_id"],
            client_id=session["client_id"],
            scopes=requested_scopes,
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
            scopes=requested_scopes,
        ),
        severity="info",
    )

    auth_code = await oauth2_service.create_authorization_code(
        client_id=session["client_id"],
        user_id=session["user_id"],
        redirect_uri=session["redirect_uri"],
        scope=session["scope"],
        code_challenge=session.get("code_challenge"),
        code_challenge_method=session.get("code_challenge_method"),
        nonce=session.get("nonce"),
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
