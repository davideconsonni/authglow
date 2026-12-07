"""OAuth2/OIDC artifacts: codes, tokens, clients, consents, keys.

Part of :mod:`authglow.repositories.protocols`; the package
__init__ re-exports everything so callers keep one import site.
"""

from typing import Dict, List, Optional, Protocol, runtime_checkable

from authglow.core.json_types import JsonDict
from authglow.models.oauth_client import OAuth2Client
from authglow.models.oauth_consent import OAuth2Consent
from authglow.models.par import PushedAuthorizationRequest
from authglow.models.refresh_token import RefreshToken
from authglow.models.token import AuthorizationCode, DeviceAuthorization


@runtime_checkable
class RefreshTokenRepository(Protocol):
    """Persistence for OAuth2 refresh tokens with rotation support.

    The plaintext token is **never** persisted: implementations
    receive a ``RefreshToken`` whose ``token_hash`` (bcrypt) and
    ``token_lookup`` (HMAC-SHA256 of the plaintext) are already set.
    The File backend maintains two secondary indexes for O(1)
    lookups: ``id_index`` (token_id -> token_lookup) and
    ``active_index`` (list of active token_ids). SQL backends
    replace the JSON index files with native indexes.
    """

    async def create(self, token: RefreshToken) -> None:
        """Persist a freshly-generated refresh token."""

    async def get_by_id(self, token_id: str) -> Optional[RefreshToken]:
        """Return the token with the given ``token_id`` via the
        internal id index, or ``None``."""

    async def get_by_lookup(self, token_lookup: str) -> Optional[RefreshToken]:
        """Return the token with the given HMAC lookup key, or
        ``None`` (O(1) file access on the File backend)."""

    async def update(self, token: RefreshToken) -> None:
        """Persist changes to an existing token (e.g. marking it
        used, updating last-used IP). May raise
        ``ConcurrentWriteError`` on cross-process race."""

    async def delete(self, token_id: str) -> bool:
        """Hard-delete the token. Returns ``True`` if it existed."""

    async def list_active(self, *, user_id: Optional[str] = None) -> List[RefreshToken]:
        """Return all non-revoked, non-expired tokens, optionally
        filtered by user_id."""

    async def list_all(
        self,
        *,
        limit: int = 100,
        offset: int = 0,
        user_id: Optional[str] = None,
        active_only: bool = False,
    ) -> tuple[List[RefreshToken], int]:
        """Return a paginated slice of tokens plus the total count."""

    async def cleanup_expired(self) -> int:
        """Delete every expired token. Returns the deletion count."""

    async def revoke_user_tokens(self, user_id: str, client_id: Optional[str] = None) -> int:
        """Revoke every non-revoked token for a user, optionally
        filtered by ``client_id``. Returns the count of newly-revoked
        tokens (already-revoked tokens are skipped, not double-counted)."""

    async def load_id_index(self) -> Dict[str, str]:
        """Return a snapshot of the ``token_id -> token_lookup`` index."""

    async def add_to_id_index(self, token_id: str, token_lookup: str) -> None:
        """Register a ``token_id -> token_lookup`` entry."""

    async def remove_from_id_index(self, token_id: str) -> None:
        """Unregister a ``token_id`` from the id_index. No-op if absent."""

    async def load_active_index(self) -> List[str]:
        """Return a snapshot of the active token_ids list."""

    async def add_to_active_index(self, token_id: str) -> None:
        """Add a ``token_id`` to the active_index. Idempotent."""

    async def remove_from_active_index(self, token_id: str) -> None:
        """Remove a ``token_id`` from the active_index. No-op if absent."""


@runtime_checkable
class AuthorizationCodeRepository(Protocol):
    """Persistence for OAuth2 single-use authorization codes.

    The cross-process CAS for ``mark_used`` is handled internally by
    the implementation: callers simply observe the boolean return
    value. The service layer does not need to retry.
    """

    async def create(self, code: AuthorizationCode) -> None:
        """Persist a new authorization code."""

    async def get_by_code(self, code: str) -> Optional[AuthorizationCode]:
        """Return the code by its plaintext, or ``None`` if absent /
        expired / already used."""

    async def mark_used(self, code: str) -> bool:
        """Atomically mark the code as used. Returns ``True`` on the
        first successful use, ``False`` on subsequent uses / missing
        code. Uses internal CAS to prevent double-redemption."""

    async def delete(self, code: str) -> None:
        """Delete the code regardless of state. No-op if absent."""


@runtime_checkable
class DeviceAuthorizationRepository(Protocol):
    """Persistence for OAuth 2.0 Device Authorization Grants (RFC 8628).

    Lookups by ``device_code`` (high-entropy, for polling) and
    ``user_code`` (8-char human-friendly, for browser approval).
    """

    async def create(self, auth: "DeviceAuthorization") -> None:
        """Persist a new device authorization."""

    async def get_by_device_code(self, device_code: str) -> Optional["DeviceAuthorization"]:
        """Return the authorization by its device code, or ``None``."""

    async def get_by_user_code(self, user_code: str) -> Optional["DeviceAuthorization"]:
        """Return the authorization by its user code, or ``None``."""

    async def update(self, auth: "DeviceAuthorization") -> None:
        """Update an existing device authorization (status change)."""

    async def delete_expired(self) -> int:
        """Delete all expired entries. Returns count of deleted entries."""

    async def list_all(self, status_filter: Optional[str] = None) -> List["DeviceAuthorization"]:
        """Return all device authorizations, optionally filtered by status."""

    async def delete(self, device_code: str) -> None:
        """Delete a single device authorization. No-op if absent."""


@runtime_checkable
class PushedAuthorizationRequestRepository(Protocol):
    """Persistence for Pushed Authorization Requests (RFC 9126, OA-501).

    Requests are short-lived (TTL) and single-use; lookups are by the
    opaque ``request_id`` (the tail of the ``request_uri`` URN).
    """

    async def create(self, request: PushedAuthorizationRequest) -> None:
        """Persist a new pushed request."""

    async def get_by_request_id(self, request_id: str) -> Optional[PushedAuthorizationRequest]:
        """Return the request, or ``None`` if absent / expired / already used."""

    async def mark_used(self, request_id: str) -> bool:
        """Atomically mark the request as used. ``True`` on first use."""

    async def delete(self, request_id: str) -> None:
        """Delete the request regardless of state. No-op if absent."""


@runtime_checkable
class OAuth2ClientRepository(Protocol):
    """Persistence for dynamically-registered OAuth2 clients."""

    async def create(self, client: OAuth2Client) -> None:
        """Persist a new client (with hashed secret)."""

    async def get_by_id(self, client_id: str) -> Optional[OAuth2Client]:
        """Return the client, or ``None``."""

    async def update(self, client: OAuth2Client) -> None:
        """Persist changes. May raise ``ConcurrentWriteError`` for
        concurrent rotations of the secret."""

    async def delete(self, client_id: str) -> bool:
        """Hard-delete. Returns ``True`` if it existed."""

    async def list(
        self,
        *,
        limit: int = 100,
        offset: int = 0,
        active_only: bool = False,
    ) -> List[OAuth2Client]:
        """Return a paginated slice of clients."""


@runtime_checkable
class OAuth2ConsentRepository(Protocol):
    """Persistence for per-user OAuth2 consent records.

    The File backend uses deterministic path layout
    ``{user_id}/{client_id}.json`` for O(1) direct access. The
    ``get_by_id`` and ``list_for_user`` operations scan on the File
    backend — that is acceptable since they are admin / cold paths.
    """

    async def create(self, consent: OAuth2Consent) -> None:
        """Persist a new consent (upsert semantics: re-creating a
        consent for the same user+client replaces the prior one)."""

    async def get_by_id(self, consent_id: str) -> Optional[OAuth2Consent]:
        """Admin-only: find a consent by its UUID. Cold path."""

    async def get_for_user_client(self, user_id: str, client_id: str) -> Optional[OAuth2Consent]:
        """O(1) direct lookup on the File backend."""

    async def update(self, consent: OAuth2Consent) -> None:
        """Persist changes (e.g. revocation)."""

    async def list_for_user(self, user_id: str) -> List[OAuth2Consent]:
        """Return every consent granted by *user_id* (sorted by
        ``granted_at`` desc)."""

    async def list_all(self, *, limit: int = 100, offset: int = 0) -> List[OAuth2Consent]:
        """Admin-only: scan every consent record on disk. Cold path."""

    async def delete_for_user_client(self, user_id: str, client_id: str) -> bool:
        """Delete the consent for the (user, client) pair."""

    async def delete_for_user(self, user_id: str) -> int:
        """VAPT-082: drop **every** consent belonging to a user
        (across all client_ids). Returns the deletion count.
        Used by the GDPR right-to-erasure path."""

    async def cleanup_expired(self, *, cutoff: Optional[str] = None) -> int:
        """Delete every consent whose ``expires_at`` is in the
        past, or whose ``revoked_at`` is older than ``cutoff``.

        VAPT-086: ``cutoff`` is an ISO-8601 string; if supplied,
        revoked consents older than ``cutoff`` are also
        dropped (drives the retention sweep). ``expires_at``
        dropping is independent of the cutoff and runs on the
        natural expiry."""


@runtime_checkable
class KeyStoreRepository(Protocol):
    """Persistence for the RSA keyring used to sign JWTs.

    The keyring is a collection of RSA key pairs (one per
    ``kid`` = key ID) with rotation + revocation semantics.
    The active ``kid`` is the one used for new signatures;
    older kids remain in the ring during a ``verifying``
    window so existing tokens can still be verified.

    The repository is the single owner of the on-disk
    ``keyring.json`` index + the per-kid PEM files. Cross-entity
    safety (legacy-file migration, auto-rotation check on
    startup) is delegated to the service layer / ``Settings``.
    """

    async def get_active_keypair(self) -> object:
        """Return the active ``KeyPair`` (private + public PEM
        + metadata) for signing new JWTs, or ``None`` if the
        keyring is missing."""

    async def get_keypair_by_kid(self, kid: str) -> object:
        """Return the ``KeyPair`` for *kid*, or ``None`` if
        the kid is not in the ring (or the on-disk file is
        missing)."""

    async def get_public_keys(self) -> list:
        """Return every public key in the ring as ``PublicKey``
        entries for the JWKS endpoint. Revoked keys are
        excluded (they cannot be used to verify signatures)."""

    async def read_public_key(self, kid: str) -> "Optional[bytes]":
        """Return the raw PEM-encoded public key for *kid*,
        or ``None`` if the kid is unknown or the file is
        missing.

        Implemented as an async, fsspec-routed accessor so the
        ``/.well-known/jwks.json`` route handler does not block
        the event loop on per-kid file reads (performance
        workstream Tier 1.8)."""

    async def read_keyring_fresh(self) -> "Optional[JsonDict]":
        """Read the raw keyring index (``keyring.json``) directly
        from the backend, bypassing any in-memory cache.

        Cheap staleness probe used by the JWT singleton TTL probe
        to detect keyring mutations performed by another replica
        (rotation, revocation, bootstrap). Returns ``None`` if the
        keyring is missing."""

    async def rotate(self, secret_key: str, key_size: int = 2048) -> object:
        """Generate a new RSA key pair, mark the current
        active key as ``verifying``, and persist. Returns
        the new active ``KeyPair``."""

    async def revoke(self, kid: str) -> None:
        """Mark *kid* as ``revoked`` and persist. The kid
        remains in the ring (for audit) but is excluded from
        ``get_public_keys``. No-op if *kid* is not in the
        ring."""
