"""Protocol-shaped model factories shared by contract tests."""

from __future__ import annotations

from datetime import timedelta

from authglow.core.datetime import utcnow
from authglow.models.api_key import APIKey
from authglow.models.api_key_claim_policy import APIKeyClaimPolicy
from authglow.models.claim_policy import ClientClaimPolicy
from authglow.models.email_verification import EmailVerificationToken
from authglow.models.federation import ExternalIdpConfig
from authglow.models.mfa import BackupCodeAttempt, BackupCodes, TrustedDevice
from authglow.models.oauth_client import OAuth2Client
from authglow.models.par import PushedAuthorizationRequest
from authglow.models.password_reset import PasswordResetToken
from authglow.models.phone_verification import PhoneVerificationToken
from authglow.models.rbac import Permission, Role, UserRole
from authglow.models.refresh_token import RefreshToken
from authglow.models.resource_server import (
    ResourceServer,
    ResourceServerClientGrant,
    ResourceServerScope,
    ResourceUriRecord,
)
from authglow.models.session import MFASession
from authglow.models.token import AuthorizationCode
from authglow.models.user import User
from authglow.models.user_profile import UserPreferences
from authglow.models.webhook import WebhookEndpoint
from authglow.models.webhook_delivery import WebhookDelivery
from authglow.models.webhook_events import USER_CREATED

FAKE_HASH = "$2b$04$placeholder.not.a.real.hash"


def make_user(user_id: str, email: str, *, active: bool = True) -> User:
    return User(
        id=user_id,
        email=email,
        hashed_password=FAKE_HASH,
        is_active=active,
        scopes=["read"],
        first_name="Contract",
        last_name="User",
    )


def make_preferences(user_id: str, theme: str = "dark") -> UserPreferences:
    return UserPreferences(user_id=user_id, theme=theme, language="en")


def make_idp(label: str = "Contract IdP") -> ExternalIdpConfig:
    return ExternalIdpConfig(
        label=label,
        issuer="https://idp.example.com",
        client_id="idp-client",
        client_secret="idp-secret",
    )


def make_refresh_token(
    token_id: str,
    lookup: str,
    *,
    user_id: str = "user-1",
    client_id: str = "client-1",
    days: int = 1,
    revoked: bool = False,
    used: bool = False,
) -> RefreshToken:
    return RefreshToken(
        token_id=token_id,
        token_lookup=lookup,
        token_hash=FAKE_HASH,
        user_id=user_id,
        client_id=client_id,
        scopes=["read"],
        expires_at=utcnow() + timedelta(days=days),
        revoked=revoked,
        used=used,
    )


def make_auth_code(code: str, *, minutes: int = 5) -> AuthorizationCode:
    return AuthorizationCode(
        code=code,
        client_id="client-1",
        user_id="user-1",
        redirect_uri="https://rp.example.com/cb",
        scope="openid read",
        expires_at=utcnow() + timedelta(minutes=minutes),
    )


def make_par(request_id: str = "par-1", *, minutes: int = 5) -> PushedAuthorizationRequest:
    return PushedAuthorizationRequest(
        request_id=request_id,
        client_id="client-1",
        redirect_uri="https://rp.example.com/cb",
        scope="openid read",
        expires_at=utcnow() + timedelta(minutes=minutes),
    )


def make_oauth_client(client_id: str = "client-1") -> OAuth2Client:
    return OAuth2Client(
        client_id=client_id,
        client_secret=FAKE_HASH,
        client_name="Contract Client",
        redirect_uris=["https://rp.example.com/cb"],
        allowed_scopes=["read"],
        grant_types=["authorization_code"],
        is_active=True,
    )


def make_permission(name: str = "res.read") -> Permission:
    resource, action = name.split(".", 1)
    return Permission(name=name, resource=resource, action=action)


def make_role(role_id: str, name: str) -> Role:
    return Role(role_id=role_id, name=name, permissions=[], is_system=False)


def make_user_role(user_id: str, role_id: str, *, days: int = 7) -> UserRole:
    return UserRole(
        user_id=user_id,
        role_id=role_id,
        assigned_by="admin-1",
        expires_at=utcnow() + timedelta(days=days),
    )


def make_api_key(
    key_id: str,
    prefix: str,
    *,
    user_id: str = "user-1",
    active: bool = True,
    expired: bool = False,
) -> APIKey:
    expires_at = utcnow() - timedelta(days=1) if expired else utcnow() + timedelta(days=30)
    return APIKey(
        key_id=key_id,
        user_id=user_id,
        name=f"Key {key_id}",
        key_prefix=prefix,
        key_hash=FAKE_HASH,
        created_by="admin-1",
        scopes=["read"],
        is_active=active,
        expires_at=expires_at,
    )


def make_claim_policy(client_id: str = "client-1") -> ClientClaimPolicy:
    return ClientClaimPolicy(client_id=client_id)


def make_api_key_claim_policy(api_key_id: str = "key-1") -> APIKeyClaimPolicy:
    return APIKeyClaimPolicy(api_key_id=api_key_id)


def make_email_verification(
    user_id: str = "user-1", lookup: str = "ev-lookup", *, minutes: int = 30
) -> EmailVerificationToken:
    return EmailVerificationToken(
        user_id=user_id,
        email="user@example.com",
        code_lookup=lookup,
        verification_code="CODE-1234",
        expires_at=utcnow() + timedelta(minutes=minutes),
    )


def make_phone_verification(
    user_id: str = "user-1", lookup: str = "pv-lookup", *, minutes: int = 30
) -> PhoneVerificationToken:
    return PhoneVerificationToken(
        user_id=user_id,
        phone="+39123456789",
        code_lookup=lookup,
        code="123456",
        expires_at=utcnow() + timedelta(minutes=minutes),
    )


def make_password_reset(
    user_id: str = "user-1",
    lookup: str = "pr-lookup",
    reset_code: str = "ABCD1234",
    *,
    minutes: int = 30,
) -> PasswordResetToken:
    return PasswordResetToken(
        user_id=user_id,
        email="user@example.com",
        token_lookup=lookup,
        token_hash=FAKE_HASH,
        reset_code=reset_code,
        expires_at=utcnow() + timedelta(minutes=minutes),
    )


def make_mfa_session(lookup: str = "mfa-lookup", *, minutes: int = 5) -> MFASession:
    return MFASession(
        session_token="plaintext-session",
        token_lookup=lookup,
        user_id="user-1",
        client_id="client-1",
        redirect_uri="https://rp.example.com/cb",
        scope="read",
        expires_at=utcnow() + timedelta(minutes=minutes),
    )


def make_consent_session(lookup: str = "consent-lookup") -> dict:
    return {
        "session_token": "plaintext-consent",
        "token_lookup": lookup,
        "user_id": "user-1",
        "client_id": "client-1",
        "redirect_uri": "https://rp.example.com/cb",
        "scope": "read",
        "state": None,
        "code_challenge": None,
        "code_challenge_method": None,
        "nonce": None,
        "expires_at": (utcnow() + timedelta(minutes=10)).isoformat(),
    }


def make_backup_codes(user_id: str = "user-1", count: int = 3) -> BackupCodes:
    return BackupCodes(
        user_id=user_id,
        codes=[f"hash-{i}" for i in range(count)],
        used_count=0,
    )


def make_backup_attempt(user_id: str = "user-1", failed: int = 1) -> BackupCodeAttempt:
    return BackupCodeAttempt(user_id=user_id, failed_attempts=failed, last_attempt_at=utcnow())


def make_trusted_device(
    user_id: str = "user-1", fingerprint: str = "fp-1", *, days: int = 30
) -> TrustedDevice:
    return TrustedDevice(
        user_id=user_id,
        device_fingerprint=fingerprint,
        name="Contract Device",
        expires_at=utcnow() + timedelta(days=days),
    )


def make_webhook(webhook_id: str = "wh_contract01", *, active: bool = True) -> WebhookEndpoint:
    return WebhookEndpoint(
        id=webhook_id,
        url="https://example.com/hook",
        events=[USER_CREATED],
        secret="whsec_contract_plain",
        active=active,
    )


def make_webhook_delivery(
    webhook_id: str = "wh_contract01", delivery_id: str = "dlv_contract01", *, ok: bool = True
) -> WebhookDelivery:
    return WebhookDelivery(
        id=delivery_id,
        webhook_id=webhook_id,
        event_type=USER_CREATED,
        attempt=1,
        ok=ok,
        status_code=200 if ok else None,
        error=None if ok else "boom",
    )


def make_resource_server(
    resource_server_id: str = "rs-1",
    *,
    resource_uri: str = "https://resource.example.com/mcp",
    kind: str = "mcp_server",
    active: bool = True,
) -> ResourceServer:
    return ResourceServer(
        resource_server_id=resource_server_id,
        name="Contract Resource",
        resource_uri=resource_uri,
        kind=kind,
        client_access_policy="any_client" if kind == "mcp_server" else "restricted",
        allowed_scopes=[
            ResourceServerScope(
                name="mcp:tools",
                display_name="Tools",
                description="Use MCP tools",
            )
        ],
        is_active=active,
    )


def make_resource_uri(
    canonical_uri: str = "https://resource.example.com/mcp",
    *,
    resource_server_id: str = "rs-1",
    state: str = "active",
) -> ResourceUriRecord:
    return ResourceUriRecord(
        canonical_uri=canonical_uri,
        state=state,
        resource_server_id=resource_server_id,
    )


def make_resource_grant(
    grant_id: str = "grant-1",
    *,
    resource_server_id: str = "rs-1",
    client_id: str = "client-1",
    status: str = "active",
) -> ResourceServerClientGrant:
    return ResourceServerClientGrant(
        grant_id=grant_id,
        resource_server_id=resource_server_id,
        client_id=client_id,
        scopes=["mcp:tools"],
        allow_user_delegation=True,
        allow_client_credentials=True,
        status=status,
    )
