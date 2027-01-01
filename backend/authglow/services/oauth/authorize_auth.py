"""Authentication stage of the OAuth2 authorization endpoint.

Extracted from ``api/oauth_authorize.py`` (CLEAN-09, step 2). The router
keeps form/cookie reading and the HTTP responses; this module owns the
credential checks, the lockout → bcrypt → expired-password → MFA →
session ordering and their audits. Refusals are domain errors that the
router maps to the historical status codes and messages.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, FrozenSet, List, Optional, Union

from authglow.core.config import Settings
from authglow.core.datetime import utcnow
from authglow.core.json_types import JsonDict
from authglow.models.audit_events import AuditEventType
from authglow.models.audit_metadata import (
    LoginFailedMetadata,
    LoginSuccessMetadata,
)
from authglow.models.oauth_client import OAuth2Client
from authglow.models.user import User
from authglow.services.audit import AuditService
from authglow.services.mfa import MFAService
from authglow.services.password import verify_dummy_password_async
from authglow.services.session import SessionService
from authglow.services.user import UserService


class AuthorizeAuthError(Exception):
    """Authentication refused; the router renders ``status_code`` + ``detail``."""

    status_code = 400
    detail = ""


class InactiveUserError(AuthorizeAuthError):
    status_code = 400
    detail = "Inactive user"


class InvalidCredentialsError(AuthorizeAuthError):
    status_code = 401
    detail = "Invalid credentials"


class CredentialsRequiredError(AuthorizeAuthError):
    status_code = 400
    detail = "Credentials required. Sign in with email and password, or use an active session."


class AccountSuspendedError(AuthorizeAuthError):
    """A still-suspended account; the router renders the 423 payload."""

    status_code = 423

    def __init__(self, suspended_until: datetime) -> None:
        super().__init__()
        self.suspended_until = suspended_until


@dataclass(frozen=True)
class AuthenticatedUser:
    """A resolved user ready for consent or code issuance."""

    user: User
    acr: Optional[str] = None
    amr: Optional[List[str]] = None


@dataclass(frozen=True)
class PasswordExpired:
    """Credentials were valid but the forced rotation screen comes first."""

    email: str


@dataclass(frozen=True)
class MfaRequired:
    """A challenge was created; no session or code may be issued yet."""

    session_token: Optional[str]


AuthenticationResult = Union[AuthenticatedUser, PasswordExpired, MfaRequired]


@dataclass(frozen=True)
class AuthorizeContext:
    """The authorize request once every front-channel gate has passed.

    Built by ``api.oauth_authorize_request.prepare_authorize_request``
    and shared by the authentication and issuance stages, so those
    stages never need the Starlette request or the raw form.
    """

    client: OAuth2Client
    client_id: str
    redirect_uri: str
    scope: str
    state: Optional[str]
    code_challenge: Optional[str]
    code_challenge_method: Optional[str]
    nonce: Optional[str]
    max_age: Optional[int]
    prompts: FrozenSet[str]
    claims: Optional[JsonDict]
    email: Optional[str]
    client_ip: Optional[str]
    user_agent: Optional[str]
    resource_server_id: Optional[str] = None
    resource_uri: Optional[str] = None
    resource_server: Optional[Any] = None


def ensure_can_authenticate(user: User) -> None:
    """Reject inactive or still-suspended accounts.

    Shared by the session-cookie path and by ``prompt=none``; the
    password path keeps its own order because it also resets the
    failed-login counter between the two checks.
    """
    if not user.is_active:
        raise InactiveUserError()
    if user.suspended_until and utcnow() < user.suspended_until:
        raise AccountSuspendedError(user.suspended_until)


def expire_stale_session(user: Optional[User], max_age: Optional[int]) -> Optional[User]:
    """Apply ``max_age`` (OIDC Core §3.1.2.1) to a cookie-authenticated user.

    A ``max_age`` of 0, or a last login older than the requested window,
    drops the session so the endpoint falls back to interactive login.
    """
    if (
        user
        and max_age is not None
        and (
            max_age == 0
            or (
                user.last_login is not None
                and utcnow() > user.last_login + timedelta(seconds=max_age)
            )
        )
    ):
        return None
    return user


async def authenticate_with_password(
    *,
    storage: UserService,
    audit_service: AuditService,
    mfa_service: MFAService,
    session_service: SessionService,
    settings: Settings,
    email: Optional[str],
    password: Optional[str],
    client_id: str,
    redirect_uri: str,
    scope: str,
    state: Optional[str],
    code_challenge: Optional[str],
    code_challenge_method: Optional[str],
    nonce: Optional[str],
    client_ip: Optional[str],
    user_agent: Optional[str],
    resource_server_id: Optional[str] = None,
    resource_uri: Optional[str] = None,
) -> AuthenticationResult:
    """Run the email+password branch of the authorize endpoint.

    Check order is part of the security contract: the account lockout is
    read before the bcrypt compare (VAPT-048) and the expired-password
    gate sits after the verify, before any session or MFA challenge.
    """
    if not email or not password:
        raise CredentialsRequiredError()

    user = await storage.get_user_by_email(email)
    if not user:
        # VAPT-050: pay a real bcrypt compare before rejecting an unknown
        # email so its latency matches the wrong-password path below.
        if settings.timing_leak_protection:
            await verify_dummy_password_async(password)
        raise InvalidCredentialsError()

    # VAPT-048: check the lockout BEFORE the bcrypt compare to prevent
    # CPU DoS amplification. The reason stays server-side in the audit
    # log; the client sees the same generic 401 as every other failure.
    if await storage.is_account_locked(user.id):
        await audit_service.log_event(
            event_type=AuditEventType.LOGIN_FAILED,
            user_id=user.id,
            email=user.email,
            ip_address=client_ip,
            user_agent=user_agent,
            metadata=LoginFailedMetadata(failure_reason="account_locked"),
        )
        raise InvalidCredentialsError()

    # VAPT-038: verify_and_maybe_rehash_password transparently re-hashes
    # the stored hash to the configured bcrypt cost on success.
    is_valid, _ = await storage.verify_and_maybe_rehash_password(user, password)
    if not is_valid:
        await storage.record_failed_login(user.id)

        # B3: main-path failed logins bypass LoginHistoryService, so the
        # webhook emission hooks here.
        from authglow.models.webhook_events import LOGIN_FAILED
        from authglow.services.webhook_dispatcher import emit_webhook_event

        emit_webhook_event(
            LOGIN_FAILED,
            {
                "user_id": user.id,
                "email": user.email,
                "ip_address": client_ip,
            },
        )
        raise InvalidCredentialsError()

    if not user.is_active:
        raise InactiveUserError()

    await storage.reset_failed_login_attempts(user.id)

    if user.suspended_until and utcnow() < user.suspended_until:
        raise AccountSuspendedError(user.suspended_until)

    # Forced credential rotation: an admin-flagged expired password must
    # complete a password change before any session or code is issued.
    # The credentials were verified above, so this is NOT a failed login:
    # no ``record_login``, ``update_last_login``, MFA challenge or code.
    if user.password_expired:
        return PasswordExpired(email=user.email)

    from authglow.services.login_history import LoginHistoryService

    login_svc = LoginHistoryService()
    await login_svc.record_login(
        user_id=user.id,
        email=user.email,
        success=True,
        ip_address=client_ip,
        user_agent=user_agent,
    )

    await audit_service.log_event(
        event_type=AuditEventType.LOGIN_SUCCESS,
        user_id=user.id,
        email=user.email,
        ip_address=client_ip,
        user_agent=user_agent,
        metadata=LoginSuccessMetadata(
            auth_method="password",
            mfa_used=user.mfa_enabled and user.mfa_verified,
            session_id=None,  # set after session creation
            scopes=scope.split() if scope else ["read"],
        ),
    )

    if user.mfa_enabled and user.mfa_verified:
        device_fingerprint = mfa_service.generate_device_fingerprint(
            user_agent or "", client_ip or ""
        )
        is_trusted = await mfa_service.is_device_trusted(user.id, device_fingerprint)

        if not is_trusted:
            mfa_session = await session_service.create_mfa_session(
                user_id=user.id,
                client_id=client_id,
                redirect_uri=redirect_uri,
                scope=scope,
                state=state,
                code_challenge=code_challenge,
                code_challenge_method=code_challenge_method,
                nonce=nonce,
                resource_server_id=resource_server_id,
                resource_uri=resource_uri,
            )
            return MfaRequired(session_token=mfa_session.session_token)

    await storage.update_last_login(user.id)

    # Enforce the concurrent session limit.
    await storage.check_and_enforce_concurrent_sessions(
        user_id=user.id,
        client_id=client_id,
        request_ip=client_ip,
        request_ua=user_agent,
    )
    return AuthenticatedUser(user=user, acr="1", amr=["pwd"])


async def authenticate_authorize_request(
    ctx: AuthorizeContext,
    *,
    user: Optional[User],
    email: Optional[str],
    password: Optional[str],
    storage: UserService,
    audit_service: AuditService,
    mfa_service: MFAService,
    session_service: SessionService,
    settings: Settings,
    session_acr: Optional[str] = None,
    session_amr: Optional[List[str]] = None,
) -> AuthenticationResult:
    """Run the interactive stage: cookie session first, then credentials."""
    user = expire_stale_session(user, ctx.max_age)
    if user is not None:
        ensure_can_authenticate(user)
        return AuthenticatedUser(user=user, acr=session_acr, amr=session_amr)

    return await authenticate_with_password(
        storage=storage,
        audit_service=audit_service,
        mfa_service=mfa_service,
        session_service=session_service,
        settings=settings,
        email=email,
        password=password,
        client_id=ctx.client_id,
        redirect_uri=ctx.redirect_uri,
        scope=ctx.scope,
        state=ctx.state,
        code_challenge=ctx.code_challenge,
        code_challenge_method=ctx.code_challenge_method,
        nonce=ctx.nonce,
        client_ip=ctx.client_ip,
        user_agent=ctx.user_agent,
        resource_server_id=ctx.resource_server_id,
        resource_uri=ctx.resource_uri,
    )
