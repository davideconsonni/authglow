"""OAuth2 consent management service.

Consents are persisted via the ``OAuth2ConsentRepository``
Protocol. The service owns:

* the in-process ``named_lock`` that serialises cross-coroutine
  revocation races;
* the user / client lookups (peer services) needed to build the
  admin DTOs in ``list_all_for_admin``;
* the email filter and the public ``list_all_for_admin`` API
  consumed by ``api/admin.py``;
* the public ``create_consent`` / ``get_consent`` /
  ``get_user_consent`` / ``check_consent`` / ``revoke_consent`` /
  ``revoke_user_client_consent`` / ``list_user_consents`` /
  ``cleanup_expired_consents`` API.

The repository is responsible for the file layout, JSON
serialisation, O(1) direct lookup, and bulk cleanup / list
operations. A default ``FileOAuth2ConsentRepository`` is
constructed when no repository is injected. FastAPI's
``Depends(get_oauth2_consent_service)`` factory uses the default.
"""

from datetime import datetime
from typing import List, Optional, Tuple

from authglow.core.concurrency import named_lock
from authglow.core.config import Settings, get_settings
from authglow.core.datetime import utcnow
from authglow.core.json_types import JsonDict
from authglow.models.oauth_consent import OAuth2Consent
from authglow.repositories.protocols import OAuth2ConsentRepository
from authglow.services.oauth_client import OAuth2ClientStorage
from authglow.services.user import UserService as UserStorage


def nonempty_str(value: object) -> Optional[str]:
    """Return *value* when it is a non-empty string, else ``None``."""
    return value if isinstance(value, str) and value else None


async def resolve_resource_server_display(
    settings: Settings,
    resource_server_id: object,
    resource_uri: object = None,
) -> Tuple[Optional[str], Optional[str]]:
    """Resolve display metadata for a bound consent's Resource Server.

    Returns ``(resource_server_name, resource_uri)``. The stored
    ``resource_uri`` snapshot is the fallback when the Resource Server
    has been deleted (its URI is permanently tombstoned).
    """
    bound_id = nonempty_str(resource_server_id)
    snapshot_uri = nonempty_str(resource_uri)
    if bound_id is None:
        return None, None
    try:
        from authglow.repositories.dependencies import get_resource_server_repository

        server = await get_resource_server_repository(settings=settings).get_by_id(bound_id)
    except Exception:
        server = None
    if server is not None:
        return (
            nonempty_str(getattr(server, "name", None)),
            nonempty_str(getattr(server, "resource_uri", None)) or snapshot_uri,
        )
    return None, snapshot_uri


async def build_consent_view(
    settings: Settings,
    consent: OAuth2Consent,
    *,
    client_name: Optional[str] = None,
    user_email: Optional[str] = None,
) -> JsonDict:
    """Build the API/UI representation of a consent record.

    Legacy consents keep the original shape (no resource keys). Bound
    consents add ``resource_server_id``, ``resource_server_name`` and
    ``resource_uri`` (spec §5).
    """
    dto: JsonDict = {
        "consent_id": consent.consent_id,
        "client_id": consent.client_id,
        "client_name": client_name if client_name is not None else consent.client_id,
        "scopes": list(getattr(consent, "scopes", None) or []),
        "granted_at": consent.granted_at.isoformat(),
        "expires_at": consent.expires_at.isoformat() if consent.expires_at else None,
        "revoked": bool(getattr(consent, "revoked", False)),
        "revoked_at": (
            consent.revoked_at.isoformat() if getattr(consent, "revoked_at", None) else None
        ),
    }
    if user_email is not None:
        dto["user_email"] = user_email
    bound_id = nonempty_str(getattr(consent, "resource_server_id", None))
    if bound_id is not None:
        snapshot_uri = nonempty_str(getattr(consent, "resource_uri", None))
        server_name, resolved_uri = await resolve_resource_server_display(
            settings, bound_id, snapshot_uri
        )
        dto["resource_server_id"] = bound_id
        dto["resource_server_name"] = server_name
        dto["resource_name"] = server_name
        dto["resource_uri"] = resolved_uri or snapshot_uri
    return dto


class OAuth2ConsentService:
    """Service for managing OAuth2 user consents."""

    # VAPT-086: explicit retention constant. The cleanup path
    # uses ``utcnow() - RETENTION_DAYS`` to drop consents that
    # have been revoked or expired for longer than this. Match
    # the other persistent services (security_event,
    # admin_action) at 365 days.
    RETENTION_DAYS = 365

    def __init__(
        self,
        repository: Optional[OAuth2ConsentRepository] = None,
        *,
        settings: Optional[Settings] = None,
    ) -> None:
        """Initialize consent service."""
        self.settings: Settings = settings or get_settings()
        self._repository: OAuth2ConsentRepository = (
            repository if repository is not None else _default_repository(self.settings)
        )
        self._lock = named_lock()

        # Peer services — used by list_all_for_admin. Kept as
        # attributes so they can be replaced in tests.
        self.user_storage = UserStorage()
        self.client_storage = OAuth2ClientStorage()

    @property
    def repository(self) -> OAuth2ConsentRepository:
        """The underlying repository (exposed for tests / admin tools)."""
        return self._repository

    # ------------------------------------------------------------------
    # CRUD
    # ------------------------------------------------------------------

    async def create_consent(
        self,
        user_id: str,
        client_id: str,
        scopes: List[str],
        expires_at: Optional[datetime] = None,
        resource_server_id: Optional[str] = None,
        resource_uri: Optional[str] = None,
    ) -> OAuth2Consent:
        """Create or overwrite a consent record for a user+client pair."""
        consent = OAuth2Consent(
            user_id=user_id,
            client_id=client_id,
            scopes=scopes,
            expires_at=expires_at,
            resource_server_id=resource_server_id,
            resource_uri=resource_uri,
        )
        await self._repository.create(consent)
        return consent

    async def get_consent(self, consent_id: str) -> Optional[OAuth2Consent]:
        """Get a consent by ID (admin operation, scans all consents)."""
        return await self._repository.get_by_id(consent_id)

    async def get_user_consent(
        self,
        user_id: str,
        client_id: str,
        resource_server_id: Optional[str] = None,
    ) -> Optional[OAuth2Consent]:
        """Get existing consent for user and client — O(1) direct path lookup."""
        if resource_server_id is not None:
            return await self._repository.get_for_user_client_resource(
                user_id, client_id, resource_server_id
            )
        return await self._repository.get_for_user_client(user_id, client_id)

    async def check_consent(
        self,
        user_id: str,
        client_id: str,
        required_scopes: List[str],
        resource_server_id: Optional[str] = None,
    ) -> Tuple[bool, Optional[OAuth2Consent]]:
        """Check if user has granted consent for the requested scopes."""
        consent = await self.get_user_consent(user_id, client_id, resource_server_id)
        if not consent:
            return False, None
        has_all_scopes = all(scope in consent.scopes for scope in required_scopes)
        return has_all_scopes, consent

    # ------------------------------------------------------------------
    # Revocation (CAS-equivalent: in-process lock per user+client)
    # ------------------------------------------------------------------

    async def revoke_consent(self, consent_id: str) -> bool:
        """Revoke a consent by ID (admin operation).

        Protected by a named lock to prevent concurrent revocation
        races for the same ``(user_id, client_id)`` pair.
        """
        consent = await self._repository.get_by_id(consent_id)
        if consent is None:
            return False

        async with self._lock(f"consent:{consent.user_id}:{consent.client_id}"):
            consent.revoked = True
            consent.revoked_at = utcnow()
            try:
                await self._repository.update(consent)
                return True
            except Exception:
                return False

    async def revoke_user_client_consent(
        self,
        user_id: str,
        client_id: str,
        resource_server_id: Optional[str] = None,
    ) -> bool:
        """Revoke consent for a user+client (or bound user+client+resource)."""
        consent = await self.get_user_consent(user_id, client_id, resource_server_id)
        if not consent:
            return False

        lock_key = f"consent:{user_id}:{client_id}"
        if resource_server_id is not None:
            lock_key = f"{lock_key}:{resource_server_id}"
        async with self._lock(lock_key):
            consent.revoked = True
            consent.revoked_at = utcnow()
            try:
                await self._repository.update(consent)
                return True
            except Exception:
                return False

    async def revoke_user_consent(
        self, user_id: str, consent_id: str
    ) -> Optional[OAuth2Consent]:
        """Revoke one consent owned by *user_id* (self-service surface).

        Returns the revoked consent, or ``None`` when it does not exist
        or belongs to another user.
        """
        consent = await self._repository.get_by_id(consent_id)
        if consent is None or nonempty_str(getattr(consent, "user_id", None)) != user_id:
            return None

        lock_key = f"consent:{consent.user_id}:{consent.client_id}"
        resource_id = nonempty_str(getattr(consent, "resource_server_id", None))
        if resource_id is not None:
            lock_key = f"{lock_key}:{resource_id}"
        async with self._lock(lock_key):
            consent.revoked = True
            consent.revoked_at = utcnow()
            try:
                await self._repository.update(consent)
                return consent
            except Exception:
                return None

    async def revoke_user_client_resource_consent(
        self, user_id: str, client_id: str, resource_server_id: str
    ) -> bool:
        """Alias for bound per-(user, client, resource) revocation."""
        return await self.revoke_user_client_consent(
            user_id, client_id, resource_server_id=resource_server_id
        )

    # ------------------------------------------------------------------
    # Listing / cleanup
    # ------------------------------------------------------------------

    async def list_user_consents(self, user_id: str) -> List[OAuth2Consent]:
        """List all consents for a user (sorted by ``granted_at`` desc)."""
        return await self._repository.list_for_user(user_id)

    async def list_user_consents_detailed(self, user_id: str) -> List[JsonDict]:
        """List a user's consents with client + Resource Server display data."""
        items: List[JsonDict] = []
        for consent in await self.list_user_consents(user_id):
            client = await self.client_storage.get_client(consent.client_id)
            client_name = client.client_name if client else consent.client_id
            items.append(
                await build_consent_view(
                    self.settings, consent, client_name=client_name
                )
            )
        return items

    async def cleanup_expired_consents(self) -> int:
        """Delete consents that have been expired *or revoked*
        for more than :attr:`RETENTION_DAYS` days. Returns the
        deletion count.

        VAPT-086: without a retention window the on-disk
        consent set grows without bound. A scheduled job
        (not in scope of this plan) should call this method
        periodically; ``delete_account`` also calls it
        inline for the deleted user.
        """
        from datetime import timedelta

        cutoff = (utcnow() - timedelta(days=self.RETENTION_DAYS)).isoformat()
        return await self._repository.cleanup_expired(cutoff=cutoff)

    async def delete_for_user(self, user_id: str) -> int:
        """Drop **every** OAuth2 consent belonging to ``user_id``.

        VAPT-082 / GDPR right-to-erasure. Service-layer wrapper
        so callers stay out of ``self._repository``. Returns
        the deletion count.
        """
        return await self._repository.delete_for_user(user_id)

    async def list_all_for_admin(
        self,
        *,
        limit: int = 50,
        offset: int = 0,
        email: Optional[str] = None,
        resource_server_id: Optional[str] = None,
        resource_uri: Optional[str] = None,
        resource: Optional[str] = None,
    ) -> Tuple[List[JsonDict], int]:
        """List all consents with user + client + resource details.

        Filters: *email* substring (case-insensitive), exact
        *resource_server_id* / *resource_uri*, or *resource* substring
        across the resource id, name and URI. Returns
        ``(paginated_items, total_count)``.
        """
        # Read everything (no on-disk pagination) so the email
        # filter applies to the full set, matching the original
        # behaviour. ``limit`` for the disk read is generous; the
        # File backend has no on-disk index to leverage for
        # pre-filter pagination.
        all_consents = await self._repository.list_all(limit=10_000, offset=0)

        resource_filter = nonempty_str(resource)
        resource_id_filter = nonempty_str(resource_server_id)
        resource_uri_filter = nonempty_str(resource_uri)

        items: List[JsonDict] = []
        for consent in all_consents:
            user = await self.user_storage.get_user(consent.user_id)
            if not user:
                continue
            if email and email.lower() not in user.email.lower():
                continue
            client = await self.client_storage.get_client(consent.client_id)
            client_name = client.client_name if client else consent.client_id
            item = await build_consent_view(
                self.settings,
                consent,
                client_name=client_name,
                user_email=user.email,
            )
            if resource_id_filter is not None and item.get("resource_server_id") != resource_id_filter:
                continue
            if resource_uri_filter is not None and item.get("resource_uri") != resource_uri_filter:
                continue
            if resource_filter is not None:
                haystack = " ".join(
                    str(item.get(key) or "")
                    for key in ("resource_server_id", "resource_server_name", "resource_uri")
                ).lower()
                if resource_filter.lower() not in haystack:
                    continue
            items.append(item)

        items.sort(key=lambda x: str(x.get("granted_at", "")), reverse=True)
        total = len(items)
        return items[offset : offset + limit], total


def _default_repository(settings: Settings) -> OAuth2ConsentRepository:
    from authglow.repositories.dependencies import get_oauth2_consent_repository

    return get_oauth2_consent_repository(settings=settings)
