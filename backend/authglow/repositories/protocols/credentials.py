"""Credential, MFA, session and verification contracts.

Part of :mod:`authglow.repositories.protocols`; the package
__init__ re-exports everything so callers keep one import site.
"""

from typing import Dict, List, Optional, Protocol, runtime_checkable

from authglow.core.json_types import JsonDict
from authglow.models.email_verification import EmailVerificationToken
from authglow.models.mfa import BackupCodeAttempt, BackupCodes, TrustedDevice
from authglow.models.passkey import Passkey, PasskeyChallenge
from authglow.models.password_reset import PasswordResetToken
from authglow.models.phone_verification import PhoneVerificationToken
from authglow.models.session import MFASession

from ._types import Record


@runtime_checkable
class CSRFTokenRepository(Protocol):
    """Persistence for CSRF tokens keyed by HMAC(session_id).

    Storage is intentionally non-enumerable: the lookup key is the
    HMAC of the session id, not the session id itself. Implementations
    are not required to support glob-based enumeration; cleanup is
    done by a periodic sweep based on the per-file ``expires_at``.
    """

    async def save(
        self,
        session_lookup: str,
        token_hash: str,
        expires_at: float,
        created_at: float,
    ) -> None:
        """Persist the CSRF state for a session. Replaces any prior
        entry for the same session."""

    async def get(self, session_lookup: str) -> Optional[JsonDict]:
        """Return ``{token_hash, expires_at, created_at}`` or
        ``None``. Implementations may auto-delete expired entries on
        read."""

    async def delete(self, session_lookup: str) -> None:
        """Remove the entry. No-op if absent."""

    async def cleanup_expired(self) -> None:
        """Delete all entries whose ``expires_at`` is in the past."""


@runtime_checkable
class TokenBlacklistRepository(Protocol):
    """Persistence for revoked JWT JTI -> expiry_epoch mappings.

    One file per revoked JTI so multi-instance deployments sharing a
    single filesystem see each other's revocations without restart.
    The service layer handles the in-memory cache; the repository
    is responsible for async hydration, writes, periodic cleanup
    and the *sync* hot-path primitives (``exists`` / ``delete``)
    that ``is_revoked`` calls on a cache miss without yielding the
    event loop.
    """

    async def save(self, jti: str, expires_at: float) -> None:
        """Persist a single revoked JTI as ``{jti}.json``."""

    async def load_all(self) -> Dict[str, float]:
        """Return every persisted jti -> expires_at mapping. Expired
        entries may be included; the service layer filters on read."""

    async def exists(self, jti: str) -> bool:
        """Hot-path check: is the JTI file present in the store?

        Async so every backend (file stat now, SQL ``SELECT 1``
        later) can answer without blocking the event loop. The
        service calls this on cache miss; a positive hit is cached
        locally so subsequent checks avoid the I/O.

        The File impl uses one ``stat()`` per unknown JTI (typically
        rare after the in-memory cache warms up).

        VAPT-040: looks up the HMAC pseudonym — pre-VAPT-040
        files (plaintext JTI filenames) are not detected.
        """

    async def delete(self, jti: str) -> bool:
        """Delete a single JTI entry. Returns ``True`` if it existed.

        Async counterpart of :meth:`exists` for the lazy cleanup of
        expired entries on the hot path and for tests.

        VAPT-040: deletes the HMAC-named file, not the legacy
        plaintext-named file (the legacy file is not addressed
        by the in-memory cache either, so it would only be
        reaped by :meth:`cleanup_expired`).
        """

    async def cleanup_expired(self) -> int:
        """Delete expired entries. Returns the count of removed files."""


@runtime_checkable
class EmailVerificationRepository(Protocol):
    """Persistence for email-verification tokens.

    VAPT-022 alignment: tokens are stored with HMAC filenames keyed
    on the human-friendly ``verification_code``; the plaintext code
    is stored in the JSON body for O(1) lookups.
    """

    async def create(self, token: EmailVerificationToken) -> None:
        """Persist a new verification token."""

    async def get_by_lookup(self, code_lookup: str) -> Optional[EmailVerificationToken]:
        """Return the token with the given HMAC lookup, or ``None``."""

    async def update(self, token: EmailVerificationToken) -> None:
        """Persist changes. May raise ``ConcurrentWriteError``."""

    async def delete(self, code_lookup: str) -> None:
        """Remove the token. No-op if absent."""

    async def cleanup_expired(self) -> int:
        """Delete every expired token."""


@runtime_checkable
class PhoneVerificationRepository(Protocol):
    """Persistence for phone-verification OTP tokens.

    Tokens are stored with HMAC filenames keyed on ``phone:code``;
    the plaintext numeric code is stored in the JSON body for O(1)
    lookup and constant-time comparison (mirrors the
    email-verification flow).
    """

    async def create(self, token: PhoneVerificationToken) -> None:
        """Persist a new verification token."""

    async def get_by_lookup(self, code_lookup: str) -> Optional[PhoneVerificationToken]:
        """Return the token with the given HMAC lookup, or ``None``."""

    async def update(self, token: PhoneVerificationToken) -> None:
        """Persist changes. May raise ``ConcurrentWriteError``."""

    async def delete(self, code_lookup: str) -> None:
        """Remove the token. No-op if absent."""

    async def list_for_phone(self, phone: str) -> List[PhoneVerificationToken]:
        """Return every token issued for a phone number (for rate limiting)."""

    async def cleanup_expired(self) -> int:
        """Delete every expired token."""


@runtime_checkable
class PasswordResetRepository(Protocol):
    """Persistence for password-reset tokens.

    The File backend writes two mirror files per token (one indexed
    by the bearer-token HMAC, one by the reset-code HMAC — VAPT-022).
    The Protocol hides this from the service layer.
    """

    async def create(self, token: PasswordResetToken) -> None:
        """Persist a new reset token (writes both mirror files)."""

    async def get_by_token_lookup(self, token_lookup: str) -> Optional[PasswordResetToken]:
        """Return the token by its bearer-token HMAC lookup."""

    async def get_by_code_lookup(self, code_lookup: str) -> Optional[PasswordResetToken]:
        """Return the token by its reset-code HMAC lookup
        (VAPT-022 email-based flow)."""

    async def update(self, token: PasswordResetToken) -> None:
        """Persist changes. Updates both mirror files. May raise
        ``ConcurrentWriteError``."""

    async def delete_by_token_lookup(self, token_lookup: str) -> bool:
        """Delete the token (and its mirror). Returns ``True`` if it
        existed."""

    async def list_for_user(
        self, user_id: str, active_only: bool = True
    ) -> List[PasswordResetToken]:
        """Return every token issued for a user, optionally filtered
        to active (unused + unexpired)."""

    async def list_all(
        self,
        *,
        active_only: bool = False,
        limit: int = 100,
        offset: int = 0,
    ) -> List[PasswordResetToken]:
        """Admin: return a paginated slice of all reset tokens."""

    async def cleanup_expired(self) -> int:
        """Delete every used or expired token. Returns the count.

        Implementations follow the documented retention policy (used
        tokens immediately, expired after a grace period) and remove
        any backend-internal lookup mirrors."""

    async def stats(self) -> Dict[str, int]:
        """Return ``{total, active, expired, used}`` counts in a
        single repository call."""


@runtime_checkable
class SessionRepository(Protocol):
    """Persistence for temporary MFA and consent sessions.

    Both flavours are stored under the same on-disk directory but
    distinguished by filename prefix (``<lookup>.json`` for MFA,
    ``consent_<lookup>.json`` for consent). The protocol exposes them
    as two separate method families to keep the service layer free of
    naming conventions.
    """

    async def save_mfa_session(self, session: MFASession) -> None:
        """Persist a new MFA session."""

    async def get_mfa_session(self, token_lookup: str) -> Optional[MFASession]:
        """Return the persisted MFA session by lookup, or ``None``.
        Expiry policy is enforced by the service layer."""

    async def delete_mfa_session(self, token_lookup: str) -> None:
        """Remove the MFA session. No-op if absent."""

    async def save_consent_session(self, data: Record) -> None:
        """Persist a new consent session. The dict shape mirrors the
        historical on-disk format: ``session_token``, ``user_id``,
        ``client_id``, ``redirect_uri``, ``scope``, ``state``,
        ``code_challenge``, ``code_challenge_method``, ``nonce``,
        ``expires_at`` (ISO 8601)."""

    async def get_consent_session(self, token_lookup: str) -> Optional[Record]:
        """Return the persisted consent session by lookup, or ``None``.
        Expiry policy is enforced by the service layer."""

    async def delete_consent_session(self, token_lookup: str) -> None:
        """Remove the consent session. No-op if absent."""


@runtime_checkable
class BackupCodeRepository(Protocol):
    """Persistence for MFA backup codes (bcrypt-hashed at rest)."""

    async def save(self, codes: BackupCodes) -> None:
        """Persist (overwrite) the backup-codes set for a user."""

    async def get(self, user_id: str) -> Optional[BackupCodes]:
        """Return the backup-codes set for a user, or ``None``."""

    async def delete(self, user_id: str) -> None:
        """Remove the backup-codes set. No-op if absent."""

    async def use_code(self, user_id: str, code_hash: str) -> bool:
        """Atomically remove ``code_hash`` from the user's set and
        increment ``used_count``. Returns ``True`` if a matching code
        was found, ``False`` otherwise. Caller is responsible for the
        brute-force lockout policy."""


@runtime_checkable
class BackupCodeAttemptRepository(Protocol):
    """Persistence for the per-user failed-attempt counter that
    rate-limits backup-code verification."""

    async def get(self, user_id: str) -> Optional[BackupCodeAttempt]:
        """Return the attempt counter, or ``None``."""

    async def save(self, attempts: BackupCodeAttempt) -> None:
        """Persist the attempt counter (overwrite)."""

    async def delete(self, user_id: str) -> None:
        """Remove the attempt counter. No-op if absent."""


@runtime_checkable
class TrustedDeviceRepository(Protocol):
    """Persistence for per-user WebAuthn trusted devices."""

    async def add(self, device: TrustedDevice) -> None:
        """Persist a new trusted device."""

    async def get(self, device_id: str) -> Optional[TrustedDevice]:
        """Return the device, or ``None``."""

    async def update(self, device: TrustedDevice) -> None:
        """Persist changes (e.g. last_used)."""

    async def delete(self, device_id: str) -> bool:
        """Remove the device. Returns ``True`` if it existed."""

    async def list_for_user(self, user_id: str) -> List[TrustedDevice]:
        """Return every non-expired trusted device for a user."""

    async def find_trusted(self, user_id: str, fingerprint: str) -> Optional[TrustedDevice]:
        """Return the device matching ``(user_id, fingerprint)`` if
        it exists and is not expired, or ``None``."""

    async def cleanup_expired(self) -> int:
        """Delete every expired device. Returns the count."""


@runtime_checkable
class PasskeyRepository(Protocol):
    """Persistence for WebAuthn passkey credentials."""

    async def save(self, passkey: Passkey) -> None:
        """Persist a new passkey (no CAS; used for first-time
        registration)."""

    async def get(self, user_id: str, credential_id: str) -> Optional[Passkey]:
        """Return the passkey, or ``None``."""

    async def update(self, passkey: Passkey) -> None:
        """Persist changes to an existing passkey (last_used_at,
        sign_count). May raise ``ConcurrentWriteError`` on
        cross-process race; the service layer retries inside an
        in-process lock."""

    async def delete(self, user_id: str, credential_id: str) -> bool:
        """Remove the passkey. Returns ``True`` if it existed."""

    async def list_for_user(self, user_id: str) -> List[Passkey]:
        """Return every passkey for a user, sorted by
        ``created_at`` desc."""


@runtime_checkable
class WebAuthnChallengeRepository(Protocol):
    """Persistence for ephemeral WebAuthn ceremony challenges."""

    async def save(self, challenge: PasskeyChallenge) -> None:
        """Persist a new challenge (upsert by challenge string)."""

    async def get(self, challenge: str) -> Optional[PasskeyChallenge]:
        """Return the challenge, or ``None`` (auto-deletes expired)."""

    async def delete(self, challenge: str) -> None:
        """Remove the challenge. No-op if absent."""
