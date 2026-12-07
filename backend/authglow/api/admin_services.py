"""Dependency factories and service aliases for the admin routers."""

from authglow.api.dependencies import (
    UserStorage as UserStorage,
)
from authglow.api.dependencies import (
    get_audit_service as get_audit_service,
)
from authglow.api.dependencies import (
    get_user_storage as get_user_storage,
)
from authglow.core.config import get_settings
from authglow.core.jwt_singleton import get_jwt_service
from authglow.services.jwt import JWTService
from authglow.services.mfa import MFAService
from authglow.services.passkey import PasskeyService
from authglow.services.refresh_token import RefreshTokenService


def get_mfa_service():
    """Get MFA service instance."""
    return MFAService()


def get_passkey_service():
    """Get passkey service instance."""
    settings = get_settings()
    return PasskeyService(
        rp_id=settings.passkey_rp_id,
        rp_name=settings.passkey_rp_name,
        origin=settings.passkey_origin,
    )


def get_refresh_token_service() -> RefreshTokenService:
    """Get refresh-token service instance."""
    return RefreshTokenService()


async def get_admin_jwt_service() -> JWTService:
    """JWT service for the admin endpoints, behind its own dependency key.

    The keyring singleton is shared, but the admin tests need to swap it
    without touching ``get_current_user`` (which resolves the same
    singleton through ``get_jwt_service``); a dedicated key gives them
    that seam.
    """
    return await get_jwt_service()
