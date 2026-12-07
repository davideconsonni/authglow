"""Audit trail contracts (login history, admin actions, security events).

Part of :mod:`authglow.repositories.protocols`; the package
__init__ re-exports everything so callers keep one import site.
"""

from typing import List, Optional, Protocol, runtime_checkable

from authglow.core.json_types import JsonDict

from ._types import Record


@runtime_checkable
class LoginHistoryRepository(Protocol):
    """Persistence for per-user login attempt history (90-day retention)."""

    async def record(
        self,
        *,
        user_id: str,
        email: str,
        success: bool,
        ip_address: Optional[str] = None,
        user_agent: Optional[str] = None,
        failure_reason: Optional[str] = None,
        entry_id: Optional[str] = None,
        timestamp: Optional[str] = None,
    ) -> Record:
        """Append a new login-attempt record.

        ``entry_id`` and ``timestamp`` default to a server-generated
        UUID and ``utcnow().isoformat()`` respectively; the caller
        (typically the service layer) may pass them explicitly to
        keep its in-memory representation consistent with the
        persisted record. Returns the persisted record (with the
        effective ``id`` and ``timestamp``).
        """

    async def list_for_user(
        self, user_id: str, *, limit: int = 50, offset: int = 0
    ) -> tuple[List[Record], int]:
        """Return a paginated slice of history for a user, plus the
        total count."""

    async def cleanup_old(self, user_id: str, cutoff: str) -> int:
        """Delete every record with ``timestamp < cutoff`` for a
        user. ``cutoff`` is an ISO-8601 string (the same format
        used by ``LoginHistoryEntry.to_dict()`` and
        ``datetime.isoformat()``). Returns the deletion count."""

    async def delete_for_user(self, user_id: str) -> int:
        """VAPT-082: GDPR Art. 17 right-to-erasure hook.

        Drop **every** record belonging to ``user_id`` regardless
        of age. Returns the deletion count. Called from
        ``UserProfileService.delete_account`` after the user
        record itself has been removed.
        """


@runtime_checkable
class AdminActionRepository(Protocol):
    """Persistence for admin actions targeting users (365-day retention)."""

    async def record(
        self,
        *,
        admin_user_id: str,
        admin_email: str,
        action_type: str,
        target_user_id: str,
        target_user_email: Optional[str] = None,
        details: Optional[JsonDict] = None,
        ip_address: Optional[str] = None,
    ) -> None:
        """Append a new admin-action record."""

    async def list_for_user(
        self, target_user_id: str, *, limit: int = 50, offset: int = 0
    ) -> tuple[List[Record], int]:
        """Return a paginated slice of actions against a user, plus
        the total count."""

    async def delete_for_user(self, target_user_id: str) -> int:
        """VAPT-082: drop **every** admin-action record whose
        ``target_user_id`` matches. Used by the GDPR
        right-to-erasure path. Returns the deletion count."""


@runtime_checkable
class SecurityEventRepository(Protocol):
    """Persistence for per-user security events (365-day retention)."""

    async def record(
        self,
        *,
        user_id: str,
        event_type: str,
        email: Optional[str] = None,
        description: Optional[str] = None,
        ip_address: Optional[str] = None,
        metadata: Optional[JsonDict] = None,
    ) -> None:
        """Append a new security event."""

    async def list_for_user(
        self, user_id: str, *, limit: int = 50, offset: int = 0
    ) -> tuple[List[Record], int]:
        """Return a paginated slice of security events for a user,
        plus the total count."""

    async def delete_for_user(self, user_id: str) -> int:
        """VAPT-082: drop **every** security event for a user.
        Returns the deletion count."""
