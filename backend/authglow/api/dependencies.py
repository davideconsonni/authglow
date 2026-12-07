"""Shared FastAPI dependencies for the API layer.

Defined outside the router modules so tests can swap them with
``app.dependency_overrides`` regardless of which module owns the
endpoint (CLEAN-23).
"""

from typing import Awaitable, Callable

from authglow.core import config
from authglow.core.config import Settings
from authglow.services.api_key import APIKeyService
from authglow.services.audit import AuditService
from authglow.services.claim_policy import ClaimPolicyService
from authglow.services.email_verification import EmailVerificationService
from authglow.services.mfa import MFAService
from authglow.services.oauth2 import OAuth2Service
from authglow.services.oauth_client import OAuth2ClientStorage
from authglow.services.oauth_consent import OAuth2ConsentService
from authglow.services.oidc import OIDCService
from authglow.services.par import PushedAuthorizationService
from authglow.services.password import hash_password_async
from authglow.services.password_reset import PasswordResetService
from authglow.services.refresh_token import RefreshTokenService
from authglow.services.security_notifications import SecurityNotificationService
from authglow.services.session import SessionService
from authglow.services.user import UserService

PasswordHasher = Callable[[str], Awaitable[str]]

# Back-compat alias for Fase 21 transition window
UserStorage = UserService


def get_settings_dep() -> Settings:
    """Per-request settings, resolved through the config module attribute.

    The indirection matters in tests: the autouse fixture patches
    ``authglow.core.config.get_settings``, and a direct
    ``from ... import get_settings`` binding would keep the original
    function. It also gives tests one stable override key:
    ``app.dependency_overrides[get_settings_dep]``.
    """
    return config.get_settings()


def get_user_storage() -> UserStorage:
    """Per-request user storage (CLEAN-02).

    A single factory shared by every router: the per-module copies were
    identical, and one definition gives tests one override key instead
    of a different-but-equivalent function object per module.
    """
    return UserStorage()


def get_audit_service() -> AuditService:
    """Per-request audit service, shared by every router (CLEAN-02)."""
    return AuditService()


def get_mfa_service() -> MFAService:
    """Per-request MFA service, shared by every router (CLEAN-02)."""
    return MFAService()


def get_oauth2_service() -> OAuth2Service:
    """Per-request OAuth2 service, shared by every router (CLEAN-02)."""
    return OAuth2Service()


def get_refresh_token_service() -> RefreshTokenService:
    """Per-request refresh-token service, shared by every router (CLEAN-02)."""
    return RefreshTokenService()


def get_api_key_service() -> APIKeyService:
    """Per-request API-key service, shared by every router (CLEAN-02)."""
    return APIKeyService()


def get_par_service() -> PushedAuthorizationService:
    """Per-request PAR service (RFC 9126), shared by the PAR endpoints."""
    return PushedAuthorizationService()


def get_session_service() -> SessionService:
    """Per-request session service (cookie sessions and consent flows)."""
    return SessionService()


def get_oauth2_consent_service() -> OAuth2ConsentService:
    """Per-request consent service (authorize/consent handlers)."""
    return OAuth2ConsentService()


def get_claim_policy_service() -> ClaimPolicyService:
    """Per-request claim-policy service.

    A dependency instead of a direct ``ClaimPolicyService()`` in the
    endpoint: the token handlers only see the instance carried by
    ``TokenContext``, so tests can swap it through
    ``app.dependency_overrides[get_claim_policy_service]`` without
    knowing which module owns the endpoint (CLEAN-23).
    """
    return ClaimPolicyService()


def get_email_verification_service() -> EmailVerificationService:
    """Per-request email-verification service (CLEAN-23).

    The account endpoints previously called ``EmailVerificationService()``
    inline, which the tests could only replace by patching the router
    module.
    """
    return EmailVerificationService()


def get_password_reset_service() -> PasswordResetService:
    """Per-request password-reset service (CLEAN-23), see above."""
    return PasswordResetService()


def get_oauth2_client_storage() -> OAuth2ClientStorage:
    """Per-request OAuth-client storage used by the DCR endpoints."""
    return OAuth2ClientStorage()


def get_client_storage() -> OAuth2ClientStorage:
    """Per-request OAuth-client storage for the admin client endpoints.

    Kept separate from ``get_oauth2_client_storage`` on purpose: the DCR
    suites override that key app-wide, and merging the two identities
    would make their stub leak into the admin client routes.
    """
    return OAuth2ClientStorage()


def get_oidc_service() -> OIDCService:
    """Per-request OIDC service (UserInfo claim assembly)."""
    return OIDCService()


def get_security_notification_service() -> SecurityNotificationService:
    """Per-request security-notification service."""
    return SecurityNotificationService()


def get_password_hasher() -> PasswordHasher:
    """Return the password-hashing callable as an injectable dependency.

    ``hash_password_async`` is a plain function, so it cannot be a FastAPI
    dependency itself (its ``password`` argument would be read as a request
    parameter). Tests swap the callable without patching the router module.
    """
    return hash_password_async
