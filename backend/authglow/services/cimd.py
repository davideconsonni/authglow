"""CIMD resolution namespace hook (spec §2.6/§3.10).

The full CIMD fetch/validation pipeline is an opt-in capability; this
module centralises the mandatory namespace guard that MUST run before
allowlist evaluation or any outbound fetch: a URL client_id equal to an
active or tombstoned resource URI (or protected identifier) is rejected
as unknown without network I/O.
"""

from __future__ import annotations

from typing import Any, Awaitable, Callable, Dict, Optional
from urllib.parse import urlparse

from authglow.core.resource_uri import ResourceUriReservedError
from authglow.services.resource_uri_namespace import ResourceUriNamespace


class CIMDResolver:
    """Minimal CIMD resolver seam with the mandatory namespace pre-check."""

    def __init__(
        self,
        settings: Any = None,
        *,
        namespace: Optional[ResourceUriNamespace] = None,
        fetch_document: Optional[Callable[[str], Awaitable[Dict[str, Any]]]] = None,
        fetch: Optional[Callable[[str], Awaitable[Dict[str, Any]]]] = None,
    ) -> None:
        from authglow.core.config import get_settings

        self.settings = settings or get_settings()
        self.namespace = namespace or ResourceUriNamespace(settings=self.settings)
        self._fetch_document = fetch_document or fetch

    def _host_allowed(self, host: str) -> bool:
        mode = getattr(self.settings, "cimd_mode", "allowlist")
        if mode == "open":
            return True
        allowed = getattr(self.settings, "cimd_allowed_hosts", []) or []
        if isinstance(allowed, str):
            allowed = [part.strip() for part in allowed.split(",") if part.strip()]
        host_lower = host.lower()
        for entry in allowed:
            entry = str(entry).lower()
            if entry.startswith("*."):
                suffix = entry[1:]  # ".suffix"
                if host_lower.endswith(suffix) and host_lower != entry[2:]:
                    return True
            elif host_lower == entry:
                return True
        return False

    async def validate_client_id(self, client_id: str) -> bool:
        """Return ``False`` when *client_id* collides with reserved namespace."""
        try:
            await self.namespace.validate_cimd_client_id(client_id)
            return True
        except ResourceUriReservedError:
            return False

    async def assert_client_id_allowed(self, client_id: str) -> None:
        """Raise ``ResourceUriReservedError`` when *client_id* is reserved."""
        await self.namespace.validate_cimd_client_id(client_id)

    async def resolve(self, client_id: str) -> Optional[Dict[str, Any]]:
        return await self.resolve_client(client_id)

    async def resolve_client_id(self, client_id: str) -> Optional[Dict[str, Any]]:
        return await self.resolve_client(client_id)

    async def resolve_client(self, client_id: str) -> Optional[Dict[str, Any]]:
        """Resolve a CIMD document, rejecting reserved IDs before any fetch.

        This seam returns the validated/raw document mapping when a fetch
        callable is supplied; otherwise it returns ``None`` (no outbound
        fetch when CIMD is disabled or the ID is reserved).
        """
        # Mandatory first step: namespace collision rejected before allowlist/fetch.
        if not await self.validate_client_id(client_id):
            return None
        if not getattr(self.settings, "cimd_enabled", False):
            return None
        if not isinstance(client_id, str) or not client_id.startswith("https://"):
            return None
        host = urlparse(client_id).hostname or ""
        if not host or not self._host_allowed(host):
            return None
        if self._fetch_document is None:
            return None
        return await self._fetch_document(client_id)


def get_cimd_resolver(settings: Any = None) -> CIMDResolver:
    return CIMDResolver(settings=settings)


__all__ = ["CIMDResolver", "get_cimd_resolver"]
