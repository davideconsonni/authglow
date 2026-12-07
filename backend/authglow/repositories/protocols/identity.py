"""User, identity indexing and federation contracts.

Part of :mod:`authglow.repositories.protocols`; the package
__init__ re-exports everything so callers keep one import site.
"""

from datetime import datetime
from typing import Dict, List, Optional, Protocol, runtime_checkable

from authglow.core.json_types import JsonDict
from authglow.models.federation import ExternalIdpConfig
from authglow.models.user import User
from authglow.models.user_profile import UserPreferences


@runtime_checkable
class UserRepository(Protocol):
    """Persistence operations for ``User`` entities.

    The repository is responsible for serialisation (including PII
    encryption at rest on the File backend) and for maintaining the
    ``email_index`` / ``federated_identities`` secondary indexes on
    implementations that need them. The EmailIndex and
    FederatedIdentity concerns are split out into dedicated
    Protocols so that alternative backends (e.g. SQL with a unique
    constraint) do not have to mimic the file-system "index file"
    pattern.
    """

    async def create(self, user: User) -> None:
        """Persist a new user. Raises ``EntityAlreadyExistsError`` on
        duplicate email/identity."""

    async def get_by_id(self, user_id: str) -> Optional[User]:
        """Return the user with the given ID, or ``None``."""

    async def get_by_email(self, email: str) -> Optional[User]:
        """Return the user with the given (lower-cased) email, or ``None``.

        Implementations are expected to be O(1) on SQL and KV
        backends; the File backend uses an HMAC-hashed index. Timing
        side-channel protection is the service layer's responsibility.
        """

    async def exists_by_email(self, email: str) -> bool:
        """Cheap existence check that does not return the full record."""

    async def update(self, user: User) -> None:
        """Persist changes to an existing user. Raises
        ``EntityNotFoundError`` if the user no longer exists."""

    async def delete(self, user_id: str) -> bool:
        """Hard-delete the user. Returns ``True`` on success, ``False``
        if the user did not exist."""

    async def list(
        self,
        *,
        limit: int = 100,
        offset: int = 0,
        search: Optional[str] = None,
        is_active: Optional[bool] = None,
        mfa_enabled: Optional[bool] = None,
        email_verified: Optional[bool] = None,
        scopes: Optional[List[str]] = None,
        created_after: Optional[datetime] = None,
        created_before: Optional[datetime] = None,
        last_login_after: Optional[datetime] = None,
        last_login_before: Optional[datetime] = None,
    ) -> tuple[List[User], int]:
        """Return a paginated, filtered slice of users.

        The second element of the tuple is the total count of users
        matching the filters (ignoring ``limit``/``offset``) so the
        service layer can build a paginator.
        """

    async def count(self) -> int:
        """Return the total number of users."""

    async def get_stats(self) -> Dict[str, int]:
        """Compute aggregate statistics in a single repository-level
        call: ``total``, ``active``, ``mfa``, ``new_today``,
        ``new_week``, ``new_month``. The service layer maps these to
        its public DTO. The default service-side implementation that
        calls ``list`` once and aggregates in Python is acceptable but
        less efficient than a backend-native aggregation."""

    async def update_last_login(self, user_id: str) -> None:
        """Update a user's ``last_login`` timestamp and increment
        the ``login_count``. No-op if the user is missing."""

    async def record_failed_login(
        self,
        user_id: str,
        max_attempts: int = 5,
        lockout_duration_minutes: int = 15,
    ) -> Optional[datetime]:
        """Record a failed login attempt. Returns the new
        ``locked_until`` timestamp if the account is now locked,
        else ``None``."""

    async def reset_failed_login_attempts(self, user_id: str) -> None:
        """Reset ``failed_login_attempts`` and clear ``locked_until``.
        No-op if the user is missing."""

    async def clear_failed_login_attempts(self, user_id: str) -> None:
        """Zero out ``failed_login_attempts`` without clearing
        ``locked_until`` (the lockout is preserved)."""

    async def is_account_locked(self, user_id: str) -> bool:
        """Return ``True`` if the account is currently locked.
        Side effect: if the lockout has expired, clears the
        lock state and resets ``failed_login_attempts``."""

    async def set_password(
        self,
        user_id: str,
        hashed_password: str,
        require_change: bool = False,
    ) -> Optional[User]:
        """Set a new password for a user. Returns the updated
        user, or ``None`` if the user does not exist."""


@runtime_checkable
class EmailIndexRepository(Protocol):
    """Secondary index mapping email -> user_id.

    On backends with native unique constraints (SQL), this Protocol
    can be implemented as a no-op that delegates to the parent
    UserRepository's unique index.
    """

    async def lookup(self, email: str) -> Optional[str]:
        """Return the user_id for *email*, or ``None``."""

    async def insert(self, email: str, user_id: str) -> None:
        """Insert a new email -> user_id mapping."""

    async def remove(self, email: str) -> None:
        """Remove the mapping for *email*. No-op if absent."""

    async def all(self) -> Dict[str, str]:
        """Return a snapshot of the entire index as a dict (debug +
        ``count``/``list`` fallback only)."""


@runtime_checkable
class FederatedIdentityRepository(Protocol):
    """Maps a (provider_id, external_id) pair to a local user_id.

    Used by OIDC federation flows to look up a local user account by
    their IdP subject claim. On SQL backends this is a table with a
    composite unique key.
    """

    async def lookup(self, provider_id: str, external_id: str) -> Optional[str]:
        """Return the user_id linked to the given (provider, external)
        pair, or ``None``."""

    async def link(self, user_id: str, provider_id: str, external_id: str) -> None:
        """Insert or update the (provider, external) -> user_id
        mapping. Raises ``EntityAlreadyExistsError`` if the pair is
        already linked to a different user."""

    async def unlink(self, provider_id: str, external_id: str) -> None:
        """Remove the mapping. No-op if absent."""


@runtime_checkable
class UserPreferencesRepository(Protocol):
    """Persistence for per-user UI / notification preferences."""

    async def get(self, user_id: str) -> Optional[UserPreferences]:
        """Return the preferences for a user, or ``None``."""

    async def save(self, preferences: UserPreferences) -> None:
        """Persist (upsert) the preferences for a user."""

    async def delete(self, user_id: str) -> None:
        """Remove the preferences. No-op if absent."""


@runtime_checkable
class FederationProviderRepository(Protocol):
    """Persistence for external OIDC IdP configurations."""

    async def create(self, provider: ExternalIdpConfig) -> None:
        """Persist a new IdP configuration."""

    async def get_by_id(self, provider_id: str) -> Optional[ExternalIdpConfig]:
        """Return the provider, or ``None``."""

    async def update(self, provider_id: str, updates: JsonDict) -> Optional[ExternalIdpConfig]:
        """Apply the given non-None field updates and persist. Returns
        the updated provider, or ``None`` if it was missing."""

    async def delete(self, provider_id: str) -> bool:
        """Remove the provider. Returns ``True`` if it existed."""

    async def list(self, enabled_only: bool = False) -> List[ExternalIdpConfig]:
        """Return every provider, optionally filtered by ``enabled``."""
