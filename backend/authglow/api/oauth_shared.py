"""Shared dependencies and helpers for the OAuth endpoints.

Extracted from the old ``api/auth.py`` monolith so the authorize, token,
session and account routers can share them without importing each other.
This module is now their canonical home: consumers import the factories and
``get_current_user`` from here, not from ``api/auth.py``.
"""

from typing import Optional

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer

from authglow.api.oauth_helpers import (
    _MAX_STATE_LEN as _MAX_STATE_LEN,
)
from authglow.api.oauth_helpers import (
    _MIN_STATE_LEN as _MIN_STATE_LEN,
)
from authglow.api.oauth_helpers import (
    _STATE_OK as _STATE_OK,
)
from authglow.api.oauth_helpers import (
    _build_oauth_redirect as _build_oauth_redirect,
)
from authglow.api.oauth_helpers import (
    _clear_auth_cookies as _clear_auth_cookies,
)
from authglow.api.oauth_helpers import (
    _cookie_kwargs as _cookie_kwargs,
)
from authglow.api.oauth_helpers import (
    _extract_basic_auth as _extract_basic_auth,
)
from authglow.api.oauth_helpers import (
    _extract_bearer_auth as _extract_bearer_auth,
)
from authglow.api.oauth_helpers import (
    _first_party_oauth_client as _first_party_oauth_client,
)
from authglow.api.oauth_helpers import (
    _oauth_error_redirect as _oauth_error_redirect,
)
from authglow.api.oauth_helpers import (
    _set_auth_cookies as _set_auth_cookies,
)
from authglow.api.oauth_helpers import (
    _suspension_detail as _suspension_detail,
)
from authglow.api.oauth_helpers import (
    _validate_state as _validate_state,
)
from authglow.core.config import get_settings
from authglow.core.jwt_singleton import get_jwt_service
from authglow.models.audit_events import AuditEventType
from authglow.models.audit_metadata import (
    APIKeyUsedMetadata,
)
from authglow.models.user import (
    User,
)
from authglow.services.api_key import APIKeyService
from authglow.services.audit import AuditService
from authglow.services.jwt import JWTService
from authglow.services.mfa import MFAService
from authglow.services.oauth2 import OAuth2Service
from authglow.services.par import PushedAuthorizationService
from authglow.services.password import (
    PasswordValidator,
)
from authglow.services.session import SessionService
from authglow.services.user import UserService

# Back-compat alias for Fase 21 transition window
UserStorage = UserService

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/oauth2/token", auto_error=False)
FIRST_PARTY_BROWSER_CLIENT_ID = "password_grant"


def get_user_storage():
    """Get user storage instance."""
    return UserStorage()


def get_oauth2_service():
    """Get OAuth2 service instance."""
    return OAuth2Service()


def get_password_validator():
    """Get password validator instance."""
    return PasswordValidator()


def get_mfa_service():
    """Get MFA service instance."""
    return MFAService()


def get_session_service():
    """Get session service instance."""
    return SessionService()


def get_par_service():
    """Get PAR service instance (RFC 9126, OA-501)."""
    return PushedAuthorizationService()


def get_audit_service():
    """Get audit service instance."""
    return AuditService()


def get_api_key_service():
    """Get API key service instance."""
    return APIKeyService()


async def get_current_user(
    request: Request,
    token: Optional[str] = Depends(oauth2_scheme),
    storage: UserStorage = Depends(get_user_storage),
    jwt_service: JWTService = Depends(get_jwt_service),
    api_key_service: APIKeyService = Depends(get_api_key_service),
    audit_service: AuditService = Depends(get_audit_service),
    oauth2_service: OAuth2Service = Depends(get_oauth2_service),
) -> User:
    """Get current authenticated user (supports both JWT and API Key)."""
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )

    # Try API Key authentication first (from X-API-Key header or Bearer token)
    api_key = request.headers.get("X-API-Key")
    auth_header = request.headers.get("Authorization")
    bearer_token = None

    if auth_header and auth_header.startswith("Bearer "):
        bearer_token = auth_header[7:]

    # If the bearer token is an API key (e.g., starts with "ak_"), use it.
    if bearer_token and bearer_token.startswith("ak_"):
        api_key = bearer_token
    elif not api_key:
        # If no API key in header or as bearer token, try JWT from header or cookie
        if not bearer_token:
            settings = get_settings()
            bearer_token = request.cookies.get(settings.auth_cookie_access_name)
        if not bearer_token:
            raise credentials_exception
        token = bearer_token

    if api_key:
        client_ip = request.client.host if request.client else None
        user_agent = request.headers.get("user-agent")
        api_key_obj = await api_key_service.validate_and_track(
            api_key, ip_address=client_ip, user_agent=user_agent
        )
        if api_key_obj:
            await audit_service.log_event(
                event_type=AuditEventType.API_KEY_USED,
                user_id=api_key_obj.user_id,
                email=api_key_obj.user_id,  # will be masked by audit service
                client_id=api_key_obj.key_id,
                ip_address=client_ip,
                user_agent=user_agent,
                metadata=APIKeyUsedMetadata(
                    key_id=api_key_obj.key_id,
                    key_name=api_key_obj.name,
                    scopes=list(api_key_obj.scopes),
                ),
            )

            user = await storage.get_user(api_key_obj.user_id)
            if user and user.is_active:
                user.api_key_scopes = api_key_obj.scopes
                return user

        raise credentials_exception

    # Fall back to JWT authentication if no valid API key was processed
    if not token:
        raise credentials_exception

    token_data = jwt_service.decode_token(token)
    if token_data is None or token_data.token_type != "access":
        raise credentials_exception
    # OA-504: aud presence required (same rule as userinfo + core/permissions).
    if not token_data.aud:
        raise credentials_exception

    user = await storage.get_user(token_data.sub)
    if user is None:
        raise credentials_exception

    if not user.is_active:
        raise HTTPException(status_code=400, detail="Inactive user")

    # Override user scopes with those from the JWT token
    # This ensures the user only has the permissions authorized in this specific token
    user.scopes = token_data.scopes

    return user


async def get_optional_user(
    request: Request,
    token: Optional[str] = Depends(oauth2_scheme),
    storage: UserStorage = Depends(get_user_storage),
    jwt_service: JWTService = Depends(get_jwt_service),
    api_key_service: APIKeyService = Depends(get_api_key_service),
    audit_service: AuditService = Depends(get_audit_service),
    oauth2_service: OAuth2Service = Depends(get_oauth2_service),
) -> Optional[User]:
    """Get current user if authenticated, otherwise return None.

    Used by endpoints that behave differently for authenticated vs
    anonymous users (e.g. resend verification email).
    """
    try:
        return await get_current_user(
            request, token, storage, jwt_service, api_key_service, audit_service, oauth2_service
        )
    except HTTPException:
        return None
