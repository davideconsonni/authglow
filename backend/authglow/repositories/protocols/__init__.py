"""Repository Protocols - backend-agnostic contracts for storage.

Split by domain; every name is re-exported here, so the historical
``from authglow.repositories.protocols import X`` keeps working.
"""

from ._types import Record
from .access import (
    APIKeyClaimPolicyRepository,
    APIKeyRepository,
    ClientClaimPolicyRepository,
    PermissionRepository,
    RoleRepository,
    UserRoleRepository,
)
from .audit import (
    AdminActionRepository,
    LoginHistoryRepository,
    SecurityEventRepository,
)
from .credentials import (
    BackupCodeAttemptRepository,
    BackupCodeRepository,
    CSRFTokenRepository,
    EmailVerificationRepository,
    PasskeyRepository,
    PasswordResetRepository,
    PhoneVerificationRepository,
    SessionRepository,
    TokenBlacklistRepository,
    TrustedDeviceRepository,
    WebAuthnChallengeRepository,
)
from .identity import (
    EmailIndexRepository,
    FederatedIdentityRepository,
    FederationProviderRepository,
    UserPreferencesRepository,
    UserRepository,
)
from .oauth import (
    AuthorizationCodeRepository,
    DeviceAuthorizationRepository,
    KeyStoreRepository,
    OAuth2ClientRepository,
    OAuth2ConsentRepository,
    PushedAuthorizationRequestRepository,
    RefreshTokenRepository,
)
from .platform import (
    RateLimitConfigRepository,
    SettingsOverrideRepository,
    WebhookDeliveryRepository,
    WebhookRepository,
)
from .resource_server import (
    ResourceServerClientGrantRepository,
    ResourceServerRepository,
    ResourceUriRepository,
)

_ALL_PROTOCOLS: tuple[type, ...] = (
    APIKeyRepository,
    AdminActionRepository,
    APIKeyClaimPolicyRepository,
    AuthorizationCodeRepository,
    BackupCodeAttemptRepository,
    BackupCodeRepository,
    ClientClaimPolicyRepository,
    CSRFTokenRepository,
    EmailIndexRepository,
    EmailVerificationRepository,
    FederatedIdentityRepository,
    FederationProviderRepository,
    KeyStoreRepository,
    LoginHistoryRepository,
    OAuth2ClientRepository,
    OAuth2ConsentRepository,
    PasswordResetRepository,
    PasskeyRepository,
    PermissionRepository,
    RefreshTokenRepository,
    ResourceServerClientGrantRepository,
    ResourceServerRepository,
    ResourceUriRepository,
    RoleRepository,
    SecurityEventRepository,
    SessionRepository,
    TrustedDeviceRepository,
    UserPreferencesRepository,
    UserRepository,
    WebAuthnChallengeRepository,
)

__all__ = [
    "_ALL_PROTOCOLS",
    "APIKeyClaimPolicyRepository",
    "APIKeyRepository",
    "AdminActionRepository",
    "AuthorizationCodeRepository",
    "BackupCodeAttemptRepository",
    "BackupCodeRepository",
    "CSRFTokenRepository",
    "ClientClaimPolicyRepository",
    "DeviceAuthorizationRepository",
    "EmailIndexRepository",
    "EmailVerificationRepository",
    "FederatedIdentityRepository",
    "FederationProviderRepository",
    "KeyStoreRepository",
    "LoginHistoryRepository",
    "OAuth2ClientRepository",
    "OAuth2ConsentRepository",
    "PasskeyRepository",
    "PasswordResetRepository",
    "PermissionRepository",
    "PhoneVerificationRepository",
    "PushedAuthorizationRequestRepository",
    "RateLimitConfigRepository",
    "Record",
    "RefreshTokenRepository",
    "ResourceServerClientGrantRepository",
    "ResourceServerRepository",
    "ResourceUriRepository",
    "RoleRepository",
    "SecurityEventRepository",
    "SessionRepository",
    "SettingsOverrideRepository",
    "TokenBlacklistRepository",
    "TrustedDeviceRepository",
    "UserPreferencesRepository",
    "UserRepository",
    "UserRoleRepository",
    "WebAuthnChallengeRepository",
    "WebhookDeliveryRepository",
    "WebhookRepository",
]
