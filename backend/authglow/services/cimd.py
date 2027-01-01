"""Minimal CIMD (Client ID Metadata Document) namespace gate.

The full CIMD fetch/cache implementation is specified separately. This module
provides the shared resolver entry point with the mandatory fail-closed
namespace check: a URL-shaped ``client_id`` that equals an active or
tombstoned resource URI (or a protected identifier) is rejected as unknown
**before** allowlist evaluation or any outbound fetch.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Awaitable, Callable, Optional
from urllib.parse import urlsplit

from authglow.core.config import Settings, get_settings
from authglow.services.resource_uri_namespace import ResourceUriNamespace

if TYPE_CHECKING:
    from authglow.models.oauth_client import OAuth2Client


FetchDocument = Callable[[str], Awaitable[Optional[dict[str, Any]]]]


class CIMDResolver:
    """CIMD resolver boundary with namespace + allowlist gates before fetch."""

    def __init__(
        self,
        settings: Optional[Settings] = None,
        *,
        namespace_guard: Optional[ResourceUriNamespace] = None,
        fetch_document: Optional[FetchDocument] = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.namespace_guard = namespace_guard or ResourceUriNamespace(settings=self.settings)
        self._fetch_document = fetch_document

    def _host_allowed(self, host: str) -> bool:
        allowed = getattr(self.settings, "cimd_allowed_hosts", None) or []
        if isinstance(allowed, str):
            allowed = [part.strip() for part in allowed.split(",") if part.strip()]
        host_lower = host.lower()
        for entry in allowed:
            candidate = str(entry).strip().lower()
            if not candidate:
                continue
            if candidate.startswith("*."):
                suffix = candidate[1:]  # ".example.com"
                if host_lower.endswith(suffix) and host_lower != suffix.lstrip("."):
                    return True
            elif host_lower == candidate:
                return True
        return False

    async def _is_namespace_collision(self, client_id: str) -> bool:
        if client_id in self.namespace_guard.protected_identifiers():
            return True
        return await self.namespace_guard.is_reserved_client_id(client_id)

    async def resolve(self, client_id: str) -> Optional["OAuth2Client"]:
        """Resolve a CIMD client, or return ``None`` as unknown client.

        The namespace check runs first and never triggers allowlist evaluation
        or an outbound document fetch when it rejects the identifier.
        """
        if not isinstance(client_id, str) or not client_id:
            return None
        if await self._is_namespace_collision(client_id):
            return None
        if getattr(self.settings, "cimd_enabled", False) is not True:
            return None
        if not (100 < len(client_id) <= 2048):
            return None
        try:
            parsed = urlsplit(client_id)
        except ValueError:
            return None
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
            return None
        if parsed.query or parsed.fragment or parsed.path in ("", "/"):
            return None
        host = parsed.hostname.lower()
        try:
            host.encode("ascii")
        except UnicodeEncodeError:
            return None
        loopback = host in ("localhost", "127.0.0.1", "::1")
        allow_loopback = getattr(self.settings, "cimd_allow_loopback", False) is True
        if loopback and (not allow_loopback or getattr(self.settings, "is_production", False) is True):
            return None
        mode = getattr(self.settings, "cimd_mode", "allowlist")
        if mode != "open" and not self._host_allowed(host):
            return None
        if self._fetch_document is None:
            return None
        document = await self._fetch_document(client_id)
        if not isinstance(document, dict):
            return None
        if document.get("client_id") != client_id:
            return None
        # Full document validation/construction lives in the CIMD feature
        # implementation; until then the fetch boundary returns None.
        return None
