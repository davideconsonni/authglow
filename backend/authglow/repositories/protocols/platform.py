"""Platform configuration contracts (webhooks, rate limits, overrides).

Part of :mod:`authglow.repositories.protocols`; the package
__init__ re-exports everything so callers keep one import site.
"""

from typing import List, Optional, Protocol, runtime_checkable

from authglow.core.json_types import JsonDict
from authglow.models.rate_limit_config import RateLimitConfig
from authglow.models.webhook import WebhookEndpoint
from authglow.models.webhook_delivery import WebhookDelivery


@runtime_checkable
class WebhookRepository(Protocol):
    """Persistence for admin-registered Webhook Endpoints (initiative B)."""

    async def create(self, webhook: WebhookEndpoint) -> None:
        """Persist a new webhook endpoint."""

    async def get_by_id(self, webhook_id: str) -> Optional[WebhookEndpoint]:
        """Return the webhook endpoint, or ``None``."""

    async def update(self, webhook_id: str, updates: JsonDict) -> Optional[WebhookEndpoint]:
        """Apply the given non-``None`` field updates and persist. Returns
        the updated webhook, or ``None`` if it was missing."""

    async def delete(self, webhook_id: str) -> bool:
        """Remove the endpoint. Returns ``True`` if it existed."""

    async def list(self, active_only: bool = False) -> List[WebhookEndpoint]:
        """Return every endpoint, optionally filtered by ``active``."""


@runtime_checkable
class WebhookDeliveryRepository(Protocol):
    """Persistence for webhook delivery attempt records (capped per endpoint)."""

    async def append(self, delivery: WebhookDelivery) -> None:
        """Record one delivery attempt (newest first, capped storage)."""

    async def list_for_webhook(self, webhook_id: str, limit: int = 20) -> List[WebhookDelivery]:
        """Return the most recent deliveries for the endpoint."""


@runtime_checkable
class RateLimitConfigRepository(Protocol):
    """Persistence for the admin-managed rate-limit configuration.

    Single-document storage: the whole configuration (global enabled
    flag + per-route overrides) lives in one JSON file so every node
    can reload the latest state with a single read (startup +
    periodic refresh tick).
    """

    async def load(self) -> Optional[RateLimitConfig]:
        """Return the persisted configuration, or ``None`` if never saved."""

    async def save(self, config: RateLimitConfig) -> None:
        """Persist the configuration (full replace)."""


@runtime_checkable
class SettingsOverrideRepository(Protocol):
    """Persistence for admin-managed ``Settings`` overrides.

    Single-document storage: a ``{setting_key: value}`` JSON map.
    Values are JSON scalars (``bool`` / ``int`` / ``float`` / ``str``)
    validated by the service layer against the live ``Settings``
    field types; secrets and paths are excluded upstream (API layer).
    """

    async def load(self) -> Optional[JsonDict]:
        """Return the persisted overrides mapping, or ``None``."""

    async def save(self, overrides: JsonDict) -> None:
        """Persist the overrides mapping (full replace)."""
