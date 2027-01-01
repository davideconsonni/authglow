"""MFA API endpoints."""

from typing import List

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response, status

from authglow.api.dependencies import (
    UserStorage,
    get_audit_service,
    get_client_storage,
    get_mfa_service,
    get_oauth2_consent_service,
    get_oauth2_service,
    get_security_notification_service,
    get_session_service,
    get_user_storage,
)
from authglow.api.oauth_errors import OAuth2Error
from authglow.api.oauth_helpers import _build_oauth_redirect, _set_auth_cookies
from authglow.api.oauth_shared import get_current_user
from authglow.core.concurrency import named_lock
from authglow.core.config import get_settings
from authglow.core.crypto import decrypt_totp_secret, encrypt_totp_secret
from authglow.core.datetime import utcnow
from authglow.core.jwt_singleton import get_jwt_service
from authglow.core.rate_limit import limiter
from authglow.models.audit_events import AuditEventType
from authglow.models.audit_metadata import (
    BackupCodeMetadata,
    MFAEnabledMetadata,
    MFAFailedMetadata,
    MFAMetadata,
    MFAVerifiedMetadata,
    TrustedDeviceMetadata,
)
from authglow.models.mfa import (
    MFAEnrollResponse,
    MFALoginRequest,
    MFAStatus,
    MFAVerifyRequest,
    TrustedDevice,
)
from authglow.models.token import Token
from authglow.models.user import User, UserResponse
from authglow.services.audit import AuditService
from authglow.services.dpop import extract_dpop_proof
from authglow.services.jwt import JWTService
from authglow.services.mfa import BackupCodeLockedException, MFAService
from authglow.services.oauth.authorize_flow import build_consent_payload
from authglow.services.oauth.resource_binding import (
    ResourceBindingError,
    evaluate_persisted_bound_transaction,
    extract_bound_binding,
    reject_bound_dpop,
)
from authglow.services.oauth2 import OAuth2Service
from authglow.services.oauth_client import OAuth2ClientStorage
from authglow.services.oauth_consent import OAuth2ConsentService
from authglow.services.security_notifications import SecurityNotificationService
from authglow.services.session import SessionService

router = APIRouter(prefix="/api/mfa", tags=["MFA"])


def _runtime_settings():
    """Resolve settings through the patched config module unless overridden locally.

    A lazy import of this module during a test that patches
    ``authglow.core.config.get_settings`` can capture the patch mock as
    the module-level binding; prefer the live config module whenever
    the local getter resolves to a real ``Settings`` object.
    """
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


async def _self_heal_mfa_secret(user: User, storage: UserStorage, plain_secret: str) -> None:
    """Re-save the TOTP secret with single-layer encryption.

    During commit window a3ee4aa..7c19404, ``mfa_secret`` was briefly
    listed in ``_PII_FIELDS``, so users who enrolled MFA in that window
    have a doubly-encrypted secret on disk. ``decrypt_totp_secret`` has
    a fallback that peels the outer PII layer, but paying the cost on
    every login is wasteful: this helper re-wraps the now-plaintext
    secret with the current single-layer ``encrypt_totp_secret`` so
    the record self-repairs on the first successful login.

    Detection: we attempt a normal (no-fallback) ``decrypt_totp_secret``
    of the user's current ``mfa_secret``. If it raises ``InvalidTag``
    the on-disk value is still doubly-encrypted (or otherwise
    unreadable with the current single-layer key) and we re-wrap.
    We never compare ciphertexts directly because ``encrypt_totp_secret``
    uses a random IV on every call, so the same plaintext yields a
    different ciphertext each time.
    """
    from cryptography.exceptions import InvalidTag

    if not plain_secret or not user.mfa_secret:
        return

    try:
        decrypt_totp_secret(user.mfa_secret, _allow_legacy_double=False)
    except InvalidTag:
        # Still doubly-encrypted: re-wrap with single-layer and persist.
        user.mfa_secret = encrypt_totp_secret(plain_secret)
        await storage.update_user(user)


@router.post("/enroll", response_model=MFAEnrollResponse)
async def enroll_mfa(
    current_user: User = Depends(get_current_user),
    mfa_service: MFAService = Depends(get_mfa_service),
    storage: UserStorage = Depends(get_user_storage),
) -> MFAEnrollResponse:
    """
    Start MFA enrollment process.

    Generates a fresh TOTP secret, QR code and backup codes, then stores
    the encrypted secret on the user record. ``mfa_enabled`` and
    ``mfa_verified`` are **not** flipped to ``True`` here — that only
    happens after a successful TOTP code submission in
    ``/api/mfa/verify``. Persisting the flag too early leaves users
    in an unrecoverable state where the login flow asks for a code
    the user never had a chance to enroll against.
    """
    lock = named_lock()
    async with lock(f"mfa_enroll:{current_user.id}"):
        fresh_user = await storage.get_user(current_user.id)
        if not fresh_user:
            raise HTTPException(status_code=404, detail="User not found")

        if fresh_user.mfa_enabled and fresh_user.mfa_verified:
            raise HTTPException(
                status_code=400,
                detail="MFA is already enabled. Disable it first to re-enroll.",
            )

        # Generate TOTP secret
        secret = mfa_service.generate_totp_secret()

        # Generate QR code
        uri = mfa_service.get_totp_uri(secret, fresh_user.email)
        qr_code = mfa_service.generate_qr_code(uri)

        # Generate backup codes
        backup_codes = mfa_service.generate_backup_codes(10)

        # Auto-heal orphaned state: if a previous enroll left a secret
        # behind but the user never verified, treat this as a fresh
        # enroll. We never reuse a stale secret because the user may
        # have lost the QR/backup codes from that attempt.
        fresh_user.mfa_secret = encrypt_totp_secret(secret)
        fresh_user.mfa_enabled = False
        fresh_user.mfa_verified = False
        await storage.update_user(fresh_user)

        # Save backup codes (overwrites any prior set for this user)
        await mfa_service.save_backup_codes(fresh_user.id, backup_codes)

        return MFAEnrollResponse(secret=secret, qr_code=qr_code, backup_codes=backup_codes)


@router.post("/verify", response_model=UserResponse)
async def verify_mfa_enrollment(
    verify_request: MFAVerifyRequest,
    current_user: User = Depends(get_current_user),
    mfa_service: MFAService = Depends(get_mfa_service),
    storage: UserStorage = Depends(get_user_storage),
    audit_service: AuditService = Depends(get_audit_service),
) -> UserResponse:
    """
    Verify MFA enrollment with first TOTP code.

    Completes the MFA setup: flips ``mfa_enabled`` and ``mfa_verified``
    to ``True`` only after the user proves they can produce a valid
    TOTP code from the secret returned by ``/api/mfa/enroll``.
    """
    if not current_user.mfa_secret:
        raise HTTPException(status_code=400, detail="No MFA secret found")

    if current_user.mfa_enabled and current_user.mfa_verified:
        raise HTTPException(status_code=400, detail="MFA is already verified")

    # Verify TOTP code (decrypt stored secret first)
    plain_secret = decrypt_totp_secret(current_user.mfa_secret)
    if not mfa_service.verify_totp(plain_secret, verify_request.code):
        raise HTTPException(status_code=400, detail="Invalid MFA code")

    # Self-heal: re-save the secret with single-layer encryption if the
    # current on-disk value was doubly-encrypted by the legacy bug.
    await _self_heal_mfa_secret(current_user, storage, plain_secret)

    # Mark as enabled AND verified atomically — both flags are required
    # for the login flow to demand a TOTP code, so flipping only one
    # would leave the account in a half-protected state.
    current_user.mfa_enabled = True
    current_user.mfa_verified = True
    await storage.update_user(current_user)

    # Get backup codes count for audit log
    backup_codes_obj = await mfa_service.get_backup_codes(current_user.id)
    backup_codes_count = len(backup_codes_obj.codes) if backup_codes_obj else 0

    from authglow.models.webhook_events import MFA_ENROLLED
    from authglow.services.webhook_dispatcher import emit_webhook_event

    emit_webhook_event(MFA_ENROLLED, {"user_id": current_user.id})

    # Log MFA enabled
    await audit_service.log_event(
        event_type=AuditEventType.MFA_ENABLED,
        user_id=current_user.id,
        email=current_user.email,
        metadata=MFAEnabledMetadata(
            method="totp",
            backup_codes_generated=backup_codes_count,
        ),
    )

    return UserResponse(**current_user.model_dump())


@router.delete("/disable", response_model=None)
async def disable_mfa(
    request: Request,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    mfa_service: MFAService = Depends(get_mfa_service),
    storage: UserStorage = Depends(get_user_storage),
    audit_service: AuditService = Depends(get_audit_service),
    security_notifications: SecurityNotificationService = Depends(
        get_security_notification_service
    ),
) -> dict:
    """Disable MFA for current user.

    Accepts both fully-enrolled (``mfa_enabled=True``) and orphaned
    half-states (e.g. ``mfa_secret`` set but never verified) so users
    stuck after a failed enroll can self-recover without an admin
    call.

    Disabling MFA is one of the highest-signal compromise
    indicators — it always leaves a warning-severity audit trail and
    triggers the user-facing security email via ``BackgroundTasks``
    (runs before the response completes, so no fire-and-forget loss
    on shutdown; send failures are swallowed by the notification
    service).
    """
    has_any_mfa_state = current_user.mfa_enabled or bool(current_user.mfa_secret)
    if not has_any_mfa_state:
        raise HTTPException(status_code=400, detail="MFA is not enabled")

    # Remove MFA settings
    current_user.mfa_enabled = False
    current_user.mfa_secret = None
    current_user.mfa_verified = False
    await storage.update_user(current_user)

    # Delete backup codes
    await mfa_service.delete_backup_codes(current_user.id)

    client_ip = request.client.host if request.client else None

    await audit_service.log_event(
        event_type=AuditEventType.MFA_DISABLED,
        user_id=current_user.id,
        email=current_user.email,
        ip_address=client_ip,
        user_agent=request.headers.get("user-agent"),
        metadata=MFAMetadata(method="totp"),
        severity="warning",
    )

    background_tasks.add_task(
        security_notifications.send_mfa_disabled_alert,
        current_user,
        ip_address=client_ip,
    )

    return {"message": "MFA disabled successfully"}


@router.get("/status", response_model=MFAStatus)
async def get_mfa_status(
    current_user: User = Depends(get_current_user),
    mfa_service: MFAService = Depends(get_mfa_service),
) -> MFAStatus:
    """Get MFA status for current user."""
    backup_codes = await mfa_service.get_backup_codes(current_user.id)
    trusted_devices = await mfa_service.list_trusted_devices(current_user.id)

    return MFAStatus(
        enabled=current_user.mfa_enabled,
        verified=current_user.mfa_verified,
        backup_codes_remaining=len(backup_codes.codes) if backup_codes else 0,
        trusted_devices_count=len(trusted_devices),
    )


@router.get("/trusted-devices", response_model=List[TrustedDevice])
async def list_trusted_devices(
    current_user: User = Depends(get_current_user),
    mfa_service: MFAService = Depends(get_mfa_service),
) -> List[TrustedDevice]:
    """List all trusted devices for current user."""
    return await mfa_service.list_trusted_devices(current_user.id)


@router.delete("/trusted-devices/{device_id}", response_model=None)
async def remove_trusted_device(
    device_id: str,
    current_user: User = Depends(get_current_user),
    mfa_service: MFAService = Depends(get_mfa_service),
    audit_service: AuditService = Depends(get_audit_service),
) -> dict:
    """Remove a trusted device."""
    # Verify device belongs to current user
    devices = await mfa_service.list_trusted_devices(current_user.id)
    device_ids = [d.id for d in devices]

    if device_id not in device_ids:
        raise HTTPException(status_code=404, detail="Device not found")

    success = await mfa_service.remove_trusted_device(device_id)
    if not success:
        raise HTTPException(status_code=404, detail="Device not found")

    # Audit: trusted device removed
    await audit_service.log_event(
        event_type=AuditEventType.TRUSTED_DEVICE_REMOVED,
        user_id=current_user.id,
        email=current_user.email,
        metadata=TrustedDeviceMetadata(
            device_fingerprint=device_id,
        ),
    )

    return {"message": "Device removed successfully"}


@router.post("/regenerate-backup-codes", response_model=dict)
async def regenerate_backup_codes(
    current_user: User = Depends(get_current_user),
    mfa_service: MFAService = Depends(get_mfa_service),
    audit_service: AuditService = Depends(get_audit_service),
) -> dict:
    """Regenerate backup codes (requires MFA to be enabled)."""
    if not current_user.mfa_enabled or not current_user.mfa_verified:
        raise HTTPException(
            status_code=400,
            detail="MFA must be enabled and verified to regenerate backup codes",
        )

    # Generate new backup codes
    backup_codes = mfa_service.generate_backup_codes(10)

    # Save new backup codes (replaces old ones)
    await mfa_service.save_backup_codes(current_user.id, backup_codes)

    # Audit: backup codes regenerated
    await audit_service.log_event(
        event_type=AuditEventType.BACKUP_CODES_GENERATED,
        user_id=current_user.id,
        email=current_user.email,
        metadata=BackupCodeMetadata(
            method="backup_code",
            codes_remaining=len(backup_codes),
        ),
    )

    return {
        "message": "Backup codes regenerated successfully",
        "backup_codes": backup_codes,
    }


@router.post("/verify-login", response_model=None)
@limiter.limit("10/minute")
async def verify_mfa_login(
    response: Response,
    login_request: MFALoginRequest,
    storage: UserStorage = Depends(get_user_storage),
    mfa_service: MFAService = Depends(get_mfa_service),
    jwt_service: JWTService = Depends(get_jwt_service),
    audit_service: AuditService = Depends(get_audit_service),
    request: Request = None,  # type: ignore[assignment]
) -> Token:
    """Verify MFA code during login and return access token. Sets httpOnly auth cookies."""
    settings = get_settings()

    session_token = login_request.session_token
    if not session_token:
        raise HTTPException(status_code=401, detail="Session token required")

    # Decode session token
    token_data = await jwt_service.decode_token(session_token)
    if not token_data or token_data.token_type != "mfa_session":
        raise HTTPException(status_code=401, detail="Invalid session token")

    # Get user
    user = await storage.get_user(token_data.sub)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    if not user.mfa_enabled or not user.mfa_verified:
        raise HTTPException(status_code=400, detail="MFA is not enabled")

    # Check if account is suspended
    if user.suspended_until and utcnow() < user.suspended_until:
        from authglow.api.oauth_helpers import _suspension_detail

        raise HTTPException(
            status_code=status.HTTP_423_LOCKED,
            detail=_suspension_detail(user.suspended_until),
        )

    # Verify TOTP code or backup code
    is_valid = False
    is_backup_code = False

    if len(login_request.code) == 6 and login_request.code.isdigit():
        # Try TOTP
        if not user.mfa_secret:
            raise HTTPException(status_code=500, detail="MFA secret not configured")

        plain_secret = decrypt_totp_secret(user.mfa_secret)
        is_valid = mfa_service.verify_totp(plain_secret, login_request.code)
        if is_valid:
            # Self-heal legacy double-encrypted secrets on successful login.
            await _self_heal_mfa_secret(user, storage, plain_secret)
    else:
        # Try backup code
        try:
            if await mfa_service.verify_user_backup_code(user.id, login_request.code):
                is_valid = True
                is_backup_code = True
        except BackupCodeLockedException as e:
            raise HTTPException(
                status_code=429,
                detail=f"Too many backup code attempts. Retry after {e.retry_after_seconds} seconds.",
                headers={"Retry-After": str(e.retry_after_seconds)},
            ) from e

    if not is_valid:
        await audit_service.log_event(
            event_type=AuditEventType.MFA_FAILED,
            user_id=user.id,
            email=user.email,
            ip_address=request.client.host if request and request.client else None,
            user_agent=request.headers.get("user-agent") if request else None,
            metadata=MFAFailedMetadata(
                method="backup_code" if is_backup_code else "totp",
                failure_reason="invalid_code",
            ),
            severity="warning",
        )
        from authglow.services.login_history import LoginHistoryService

        login_svc = LoginHistoryService()
        await login_svc.record_login(
            user_id=user.id,
            email=user.email,
            success=False,
            ip_address=request.client.host if request and request.client else None,
            user_agent=request.headers.get("user-agent") if request else None,
            failure_reason="invalid_mfa_code",
        )
        raise HTTPException(status_code=401, detail="Invalid MFA code")

    # Update last login
    await storage.update_last_login(user.id)

    # Log successful login with MFA
    await audit_service.log_event(
        event_type=AuditEventType.MFA_VERIFIED,
        user_id=user.id,
        email=user.email,
        ip_address=request.client.host if request and request.client else None,
        user_agent=request.headers.get("user-agent") if request else None,
        metadata=MFAVerifiedMetadata(
            method="backup_code" if is_backup_code else "totp",
        ),
    )

    from authglow.services.login_history import LoginHistoryService

    login_svc = LoginHistoryService()
    await login_svc.record_login(
        user_id=user.id,
        email=user.email,
        success=True,
        ip_address=request.client.host if request and request.client else None,
        user_agent=request.headers.get("user-agent") if request else None,
    )

    # Blacklist the MFA session token so it cannot be replayed (VAPT-013)
    if token_data.jti:
        from authglow.services.auth.token_blacklist import token_blacklist as get_blacklist

        await get_blacklist().revoke(token_data.jti, token_data.exp.timestamp())

    # Create refresh token and set httpOnly auth cookies
    from authglow.services.refresh_token import RefreshTokenService

    rt_service = RefreshTokenService()
    rt = await rt_service.create_refresh_token(
        user_id=user.id,
        client_id="password_grant",
        scopes=user.scopes,
        issued_ip=request.client.host if request and request.client else None,
        expires_in_days=settings.refresh_token_expire_days,
    )

    # Issue the access token with the claim policy applied —
    # first-party MFA completion uses the default rule set
    # (namespaced RBAC roles + permissions).
    from authglow.models.claim_policy import ClaimTarget
    from authglow.services.claim_policy import ClaimPolicyService

    claim_policy_service = ClaimPolicyService()
    extra_claims = await claim_policy_service.build_claims(
        user,
        client_id=None,
        scopes=list(user.scopes),
        target=ClaimTarget.ACCESS_TOKEN,
    )

    token_response = jwt_service.create_token_response(
        user.id,
        user.email,
        user.scopes,
        extra_claims=extra_claims,
    )
    token_response.refresh_token = rt.token
    _set_auth_cookies(response, token_response.access_token, rt.token, settings)

    return token_response


@router.post("/verify-oauth-login", response_model=None)
@limiter.limit("10/minute")
async def verify_oauth_mfa_login(
    request: Request,
    login_request: MFALoginRequest,
    storage: UserStorage = Depends(get_user_storage),
    mfa_service: MFAService = Depends(get_mfa_service),
    session_service: SessionService = Depends(get_session_service),
    oauth2_service: OAuth2Service = Depends(get_oauth2_service),
    consent_service: OAuth2ConsentService = Depends(get_oauth2_consent_service),
    client_storage: OAuth2ClientStorage = Depends(get_client_storage),
) -> dict:
    """Complete MFA for an OAuth authorization transaction."""
    session = await session_service.get_mfa_session(login_request.session_token)
    if not session:
        raise HTTPException(status_code=401, detail="Invalid or expired OAuth MFA session")

    user = await storage.get_user(session.user_id)
    if not user or not user.is_active or not user.mfa_enabled or not user.mfa_verified:
        raise HTTPException(status_code=401, detail="Invalid OAuth MFA session")

    is_valid = False
    if len(login_request.code) == 6 and login_request.code.isdigit():
        if not user.mfa_secret:
            raise HTTPException(status_code=500, detail="MFA secret not configured")
        plain_secret = decrypt_totp_secret(user.mfa_secret)
        is_valid = mfa_service.verify_totp(plain_secret, login_request.code)
        if is_valid:
            # Self-heal legacy double-encrypted secrets on successful login.
            await _self_heal_mfa_secret(user, storage, plain_secret)
    else:
        try:
            is_valid = await mfa_service.verify_user_backup_code(user.id, login_request.code)
        except BackupCodeLockedException as exc:
            raise HTTPException(
                status_code=429,
                detail=f"Too many backup code attempts. Retry after {exc.retry_after_seconds} seconds.",
                headers={"Retry-After": str(exc.retry_after_seconds)},
            ) from exc

    if not is_valid:
        raise HTTPException(status_code=401, detail="Invalid MFA code")

    settings = _runtime_settings()

    # Bound MFA sessions carry the resource binding server-side. Re-run
    # the live policy checks before consuming the MFA session or issuing
    # any code (spec §3.8, §13.9); failures leave the session intact.
    try:
        bound, resource_server_id, resource_uri = extract_bound_binding(session)
    except ResourceBindingError as exc:
        raise OAuth2Error(exc.error, exc.description, status_code=400) from exc

    from authglow.services.cimd import CIMDResolutionError
    from authglow.services.oauth.client_resolver import (
        cimd_error_to_oauth,
        resolve_protocol_client,
    )

    try:
        resolved_client = await resolve_protocol_client(
            settings, session.client_id, storage=client_storage
        )
    except CIMDResolutionError as exc:
        raise cimd_error_to_oauth(exc) from exc
    client = resolved_client.client if resolved_client is not None else None
    if not client or not client.is_active:
        raise HTTPException(status_code=400, detail="Invalid or inactive OAuth client")

    bound_decision = None
    if bound:
        try:
            reject_bound_dpop(client, extract_dpop_proof(request))
            bound_decision = await evaluate_persisted_bound_transaction(
                settings,
                stored_resource_server_id=resource_server_id,  # type: ignore[arg-type]
                stored_resource_uri=resource_uri,  # type: ignore[arg-type]
                supplied_resource_values=login_request.resource,
                client_id=session.client_id,
                requested_scopes=session.scope.split() if session.scope else ["read"],
                flow="user",
                allow_oidc_control=True,
            )
        except ResourceBindingError as exc:
            raise OAuth2Error(exc.error, exc.description, status_code=400) from exc
        validated_scope = " ".join(bound_decision.allowed_scopes)
    else:
        validated_scope = session.scope

    requested_scopes = validated_scope.split() if validated_scope else ["read"]

    if bound:
        has_consent, _ = await consent_service.check_consent(
            user_id=user.id,
            client_id=session.client_id,
            required_scopes=requested_scopes,
            resource_server_id=resource_server_id,
        )
        needs_consent = not has_consent
    else:
        has_consent, _ = await consent_service.check_consent(
            user_id=user.id,
            client_id=session.client_id,
            required_scopes=requested_scopes,
        )
        needs_consent = bool(client.require_consent) and not has_consent

    if needs_consent:
        await storage.update_last_login(user.id)
        await session_service.delete_mfa_session(login_request.session_token)
        session_bound_kwargs: dict = {}
        if bound:
            session_bound_kwargs = {
                "resource_server_id": resource_server_id,
                "resource_uri": resource_uri,
            }
        consent_session = await session_service.create_consent_session(
            user_id=user.id,
            client_id=session.client_id,
            redirect_uri=session.redirect_uri,
            scope=validated_scope,
            state=session.state,
            code_challenge=session.code_challenge,
            code_challenge_method=session.code_challenge_method,
            nonce=session.nonce,
            **session_bound_kwargs,
        )
        if bound and bound_decision is not None:
            return {
                "consent_session_token": consent_session["session_token"],
                "redirect_uri": session.redirect_uri,
                **build_consent_payload(
                    client,
                    validated_scope,
                    resource_server=bound_decision.resource_server,
                    client_id=session.client_id,
                ),
            }
        return {"consent_session_token": consent_session["session_token"]}

    await storage.update_last_login(user.id)
    await session_service.delete_mfa_session(login_request.session_token)

    code_bound_kwargs: dict = {}
    if bound:
        code_bound_kwargs = {
            "resource_server_id": resource_server_id,
            "resource_uri": resource_uri,
        }
    auth_code = await oauth2_service.create_authorization_code(
        client_id=session.client_id,
        user_id=user.id,
        redirect_uri=session.redirect_uri,
        scope=validated_scope,
        code_challenge=session.code_challenge,
        code_challenge_method=session.code_challenge_method,
        nonce=session.nonce,
        acr="2",
        amr=["pwd", "otp"],
        state=session.state,
        **code_bound_kwargs,
    )
    return {
        "redirect_url": _build_oauth_redirect(
            session.redirect_uri,
            code=auth_code.code,
            state=session.state,
            # RFC 9207 §2: mix-up mitigation — every authorization
            # response carries the issuer identifier.
            iss=settings.issuer,
        )
    }
