"""OAuth2 authorization service.

Authorization codes are persisted via the
``AuthorizationCodeRepository`` Protocol. The service owns:

* the in-process ``named_lock`` that serialises cross-coroutine
  ``mark_code_as_used`` calls;
* the ``AuthorizationCode`` model construction (``code`` default
  factory, ``expires_at`` calculation);
* the cross-process CAS retry loop (defensive — the repository's
  ``mark_used`` already retries internally, so this is a safety
  net for the future);
* the client / scope / redirect-uri / grant-type verification
  methods, which use ``client_storage`` (a peer service, not a
  repository) and ``settings`` — these are **not** part of the
  refactor and stay where they were.

The repository is responsible for the file layout, JSON
serialisation, the absent / corrupt / expired / already-used
``get_by_code`` policy, and the CAS-protected ``mark_used``. A
default ``FileAuthorizationCodeRepository`` is constructed when
no repository is injected — FastAPI's ``Depends(get_oauth2_service)``
factory uses the default.
"""

import contextvars
import secrets
from datetime import timedelta
from typing import Dict, List, Optional

from authglow.core.concurrency import ConcurrentWriteError, named_lock
from authglow.core.config import Settings, get_settings
from authglow.core.datetime import utcnow
from authglow.models.oauth_client import OAuth2Client
from authglow.models.token import AuthorizationCode
from authglow.repositories.protocols import AuthorizationCodeRepository
from authglow.services.cimd import CIMDResolutionError, redirect_uri_matches
from authglow.services.oauth.client_resolver import (
    ResolvedClient,
    cimd_error_to_oauth,
    resolve_protocol_client,
)
from authglow.services.oauth_client import OAuth2ClientStorage

# Per-request cache of OAuth2Client lookups, keyed by client_id.
# The :class:`contextvars.ContextVar` is automatically scoped to the
# current asyncio Task (one Task per request handler under FastAPI's
# ``async def`` routing), so concurrent requests see independent
# caches. Populated lazily by :meth:`OAuth2Service._get_client_cached`
# on the first lookup; cleared automatically when the request Task
# completes. Caches both positive (client found) and negative (None)
# results — a client create/delete is a separate code path that does
# not race with an in-flight request, so caching ``None`` is safe.
_client_cache: contextvars.ContextVar[Optional[Dict[str, Optional[OAuth2Client]]]] = (
    contextvars.ContextVar("authglow_oauth2_client_cache", default=None)
)


class OAuth2Service:
    """Service for OAuth2 authorization codes (stateless).

    The ``mark_code_as_used`` operation is protected by a named lock
    (in-process) and optimistic-concurrency versioning (cross-process)
    to prevent authorization code reuse.
    """

    MAX_CAS_RETRIES = 3

    def __init__(
        self,
        repository: Optional[AuthorizationCodeRepository] = None,
        *,
        settings: Optional[Settings] = None,
    ) -> None:
        """Initialize OAuth2 service with settings."""
        self.settings: Settings = settings or get_settings()
        self._repository: AuthorizationCodeRepository = (
            repository if repository is not None else _default_repository(self.settings)
        )
        self._lock = named_lock()

        # Peer service — used by verify_client / verify_redirect_uri /
        # verify_scopes / process_scopes / verify_grant_type. Kept as
        # a public attribute for backward compatibility with the
        # existing test mocks (see tests/integration/test_auth_api.py).
        self.client_storage = OAuth2ClientStorage()

    @property
    def repository(self) -> AuthorizationCodeRepository:
        """The underlying repository (exposed for tests / admin tools)."""
        return self._repository

    # ------------------------------------------------------------------
    # Per-request client cache (performance workstream Tier 1.5)
    # ------------------------------------------------------------------

    async def _get_client_cached(self, client_id: str) -> Optional[OAuth2Client]:
        """Return the :class:`OAuth2Client` for *client_id*, caching
        the result in a per-request :class:`contextvars.ContextVar`.

        On the first call for a given ``client_id`` the underlying
        ``self.client_storage.get_client`` is awaited and the result
        (positive or negative) is stored in the per-request cache.
        Subsequent calls within the same request — for example the
        five ``verify_*`` / ``process_scopes`` methods on the
        ``/oauth2/authorize`` flow — reuse the cached value without
        re-reading the fsspec-backed client repository.

        The cache is keyed by ``client_id`` only. Both positive
        (``OAuth2Client``) and negative (``None``) results are cached
        so a single in-flight request to an unknown client triggers
        exactly one repository read regardless of how many methods
        call into this helper.
        """
        cache = _client_cache.get()
        if cache is None:
            cache = {}
            _client_cache.set(cache)
        if client_id in cache:
            return cache[client_id]
        client = await self.client_storage.get_client(client_id)
        cache[client_id] = client
        return client

    async def resolve_client(self, client_id: str) -> Optional[ResolvedClient]:
        """Resolve a client through persisted -> first-party -> CIMD."""
        return await resolve_protocol_client(
            self.settings,
            client_id,
            storage=self.client_storage,
            repository_loader=self._get_client_cached,
        )

    async def _resolve_for_verification(self, client_id: str) -> Optional[ResolvedClient]:
        try:
            return await self.resolve_client(client_id)
        except CIMDResolutionError as exc:
            raise cimd_error_to_oauth(exc) from exc

    # ------------------------------------------------------------------
    # Authorization code lifecycle
    # ------------------------------------------------------------------

    async def create_authorization_code(
        self,
        client_id: str,
        user_id: str,
        redirect_uri: str,
        scope: str,
        code_challenge: Optional[str] = None,
        code_challenge_method: Optional[str] = None,
        nonce: Optional[str] = None,
        acr: Optional[str] = None,
        amr: Optional[List[str]] = None,
        state: Optional[str] = None,
        requested_claims: Optional[dict] = None,
        resource_server_id: Optional[str] = None,
        resource_uri: Optional[str] = None,
    ) -> AuthorizationCode:
        """Create a new authorization code."""
        expires_at = utcnow() + timedelta(
            minutes=self.settings.oauth2_authorization_code_expire_minutes
        )

        auth_code = AuthorizationCode(
            client_id=client_id,
            user_id=user_id,
            redirect_uri=redirect_uri,
            scope=scope,
            expires_at=expires_at,
            code_challenge=code_challenge,
            code_challenge_method=code_challenge_method,
            nonce=nonce,
            acr=acr,
            amr=amr,
            state=state,
            requested_claims=requested_claims,
            resource_server_id=resource_server_id,
            resource_uri=resource_uri,
        )

        await self._repository.create(auth_code)
        return auth_code

    async def get_authorization_code(
        self, code: str, *, include_used: bool = False
    ) -> Optional[AuthorizationCode]:
        """Get and validate an authorization code.

        The repository handles the absent / corrupt / expired (and
        auto-deleted) / already-used policy. ``include_used=True`` is used
        only to detect code reuse and revoke tokens issued from it.
        """
        return await self._repository.get_by_code(code, include_used=include_used)

    async def record_issued_access_token(self, code: str, jti: str) -> None:
        """Bind the issued access-token ``jti`` to *code* for reuse revocation."""
        await self._repository.set_access_token_jti(code, jti)

    async def mark_code_as_used(self, code: str) -> bool:
        """Mark an authorization code as used.

        Protected by a named lock on the code (in-process) and the
        repository's CAS retry loop (cross-process).
        """
        async with self._lock(f"auth_code:{code}"):
            for _ in range(self.MAX_CAS_RETRIES):
                try:
                    return await self._repository.mark_used(code)
                except ConcurrentWriteError:
                    continue
            return False

    async def delete_authorization_code(self, code: str) -> None:
        """Delete an authorization code."""
        await self._repository.delete(code)

    # ------------------------------------------------------------------
    # Client / scope / redirect-uri / grant-type verification
    # (unchanged from pre-refactor — these delegate to client_storage
    # and settings, not to a repository)
    # ------------------------------------------------------------------

    async def verify_client(
        self,
        client_id: str,
        client_secret: Optional[str] = None,
        *,
        auth_method: Optional[str] = None,
    ) -> bool:
        """
        Verify client credentials using dynamic client storage.

        The settings-based fallback client is only available in non-production
        environments.  In production, operators must provision dynamic OAuth2
        clients through the admin API and the fallback is always rejected.

        Strict ``token_endpoint_auth_method`` enforcement: when a secret
        is presented, it is accepted only through the registered
        channel — ``client_secret_basic`` via the HTTP Basic header,
        ``client_secret_post`` via the form body.  Clients registered
        for JWT-bearer methods (``client_secret_jwt`` /
        ``private_key_jwt``) or ``none`` never authenticate with a raw
        secret.  ``auth_method`` tells which channel the secret came
        from (``"client_secret_basic"`` / ``"client_secret_post"``);
        ``None`` means the channel is unknown (legacy callers) and
        only the pre-existing secret check applies for the two
        secret-based methods.
        """
        # Try dynamic client storage first (persisted -> first-party -> CIMD)
        try:
            resolved = await self.resolve_client(client_id)
        except CIMDResolutionError as exc:
            raise cimd_error_to_oauth(exc) from exc
        client = resolved.client if resolved is not None else None

        if client:
            if not client.is_active:
                return False
            if resolved is not None and resolved.source == "first_party":
                return not (
                    client_secret
                    and not secrets.compare_digest(
                        client_secret, self.settings.oauth2_client_secret.get_secret_value()
                    )
                )
            if resolved is not None and resolved.source == "cimd":
                # CIMD clients support only none / private_key_jwt (no shared secret).
                return not client_secret
            await self.client_storage.update_last_used(client_id)
            if client_secret:
                registered = client.token_endpoint_auth_method
                if registered in ("private_key_jwt", "client_secret_jwt", "none"):
                    return False
                if auth_method is not None and registered != auth_method:
                    return False
                return await self.client_storage.verify_client_secret(client, client_secret)
            return True

        if client_id != self.settings.oauth2_client_id:
            return False

        return not (
            client_secret
            and not secrets.compare_digest(
                client_secret, self.settings.oauth2_client_secret.get_secret_value()
            )
        )

    async def verify_redirect_uri(self, client_id: str, redirect_uri: str) -> bool:
        """Verify if redirect_uri is allowed for the client."""
        resolved = await self._resolve_for_verification(client_id)
        if resolved is None:
            if client_id == self.settings.oauth2_client_id:
                return redirect_uri == self.settings.oauth2_first_party_redirect_uri
            return False
        client = resolved.client
        if not client or not client.is_active:
            return False
        if resolved.source == "repository":
            return await self.client_storage.verify_redirect_uri(client_id, redirect_uri)
        if resolved.source == "cimd":
            return redirect_uri_matches(
                client.redirect_uris, redirect_uri, allow_loopback_port=True
            )
        return redirect_uri in client.redirect_uris

    async def verify_scopes(self, client_id: str, requested_scopes: list[str]) -> bool:
        """Verify if client is allowed to request these scopes."""
        resolved = await self._resolve_for_verification(client_id)
        if resolved is None:
            return client_id == self.settings.oauth2_client_id
        if resolved.source == "first_party":
            return True
        client = resolved.client
        if not client or not client.is_active:
            return False
        if resolved.source == "repository":
            return await self.client_storage.is_scope_allowed(client_id, requested_scopes)
        return all(scope in client.allowed_scopes for scope in requested_scopes)

    async def process_scopes(self, client_id: str, requested_scopes: List[str]) -> List[str]:
        """
        Process and validate scopes based on client configuration and application settings.

        Security: Always validates that requested scopes are authorized for the client.
        OIDC standard scopes (openid, profile, email, phone, address, offline_access)
        are always allowed as per OIDC spec.
        """
        OIDC_STANDARD_SCOPES = {
            "openid",
            "profile",
            "email",
            "phone",
            "address",
            "offline_access",
        }

        try:
            resolved = await self.resolve_client(client_id)
        except CIMDResolutionError as exc:
            raise cimd_error_to_oauth(exc) from exc
        client = resolved.client if resolved is not None else None
        allowed_scopes = list(client.allowed_scopes) if client else []

        # Settings-based first-party fallback — only permissible in non-production
        if resolved is None and client_id == self.settings.oauth2_client_id:
            if not self.settings.oauth2_reject_unknown_scopes:
                return requested_scopes
            allowed_scopes = []
        elif resolved is not None and resolved.source == "first_party":
            if not self.settings.oauth2_reject_unknown_scopes:
                return requested_scopes
            allowed_scopes = []

        # Always include OIDC standard scopes in allowed list
        allowed_scopes_set = set(allowed_scopes) | OIDC_STANDARD_SCOPES

        # Check for unauthorized scopes
        unknown_scopes = set(requested_scopes) - allowed_scopes_set

        if unknown_scopes:
            if self.settings.oauth2_reject_unknown_scopes:
                raise ValueError(
                    f"Unauthorized scopes: {', '.join(sorted(unknown_scopes))}. "
                    f"Allowed: {', '.join(sorted(allowed_scopes_set))}"
                )
            else:
                filtered_scopes = [s for s in requested_scopes if s in allowed_scopes_set]
                return filtered_scopes

        return requested_scopes

    async def verify_grant_type(self, client_id: str, grant_type: str) -> bool:
        """Verify if client is allowed to use this grant type."""
        resolved = await self._resolve_for_verification(client_id)
        if resolved is None:
            return client_id == self.settings.oauth2_client_id
        if resolved.source == "first_party":
            return True
        client = resolved.client
        if not client or not client.is_active:
            return False
        if resolved.source == "repository":
            return await self.client_storage.is_grant_type_allowed(client_id, grant_type)
        return grant_type in client.grant_types


def _default_repository(settings: Settings) -> AuthorizationCodeRepository:
    from authglow.repositories.dependencies import get_authorization_code_repository

    return get_authorization_code_repository(settings=settings)
