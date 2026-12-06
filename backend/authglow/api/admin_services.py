"""Dependency factories and service aliases for the admin routers."""

from authglow.core.config import get_settings
from authglow.services.audit import AuditService
from authglow.services.mfa import MFAService
from authglow.services.passkey import PasskeyService
from authglow.services.refresh_token import RefreshTokenService
from authglow.services.user import UserService

# Back-compat alias for Fase 21 transition window
UserStorage = UserService


def get_user_storage():
    """Get user storage instance."""
    return UserStorage()


def get_audit_service():
    """Get audit service instance."""
    return AuditService()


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
