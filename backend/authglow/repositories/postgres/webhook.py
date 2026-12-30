"""PostgreSQL repositories for webhooks and delivery attempts (PG-23).

The Signing Secret is encrypted at rest with the shared AES-GCM field envelope
(``encrypt_field``/``decrypt_field``), matching the File backend; the domain
model keeps it in plaintext. Deliveries keep a monotonically increasing
``seq`` column so ``list_for_webhook`` is newest-first in append order and the
per-endpoint cap can be enforced in SQL.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Dict, List, Optional

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from authglow.core.crypto import decrypt_field, encrypt_field
from authglow.core.datetime import utcnow
from authglow.core.json_types import JsonDict
from authglow.models.webhook import WebhookEndpoint
from authglow.models.webhook_delivery import WebhookDelivery
from authglow.repositories.postgres.base import PostgresRepository, session_scope
from authglow.repositories.postgres.models import (
    webhook_deliveries_table,
    webhooks_table,
)
from authglow.repositories.protocols import (
    WebhookDeliveryRepository,
    WebhookRepository,
)

if TYPE_CHECKING:
    from authglow.core.config import Settings

MAX_DELIVERIES_PER_ENDPOINT = 50


def _rowcount(result: Any) -> int:
    return int(getattr(result, "rowcount", 0) or 0)


def _encrypt_webhook(webhook: WebhookEndpoint) -> Dict[str, Any]:
    data: Dict[str, Any] = webhook.model_dump()
    secret = data.get("secret")
    if secret:
        data["secret"] = encrypt_field(secret)
    return data


def _row_to_webhook(row: Any) -> WebhookEndpoint:
    data = {
        "id": row["id"],
        "url": row["url"],
        "events": list(row["events"] or []),
        "secret": decrypt_field(row["secret"]),
        "active": bool(row["active"]),
        "insecure": bool(row["insecure"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }
    return WebhookEndpoint(**data)


def _row_to_delivery(row: Any) -> WebhookDelivery:
    return WebhookDelivery(
        id=row["id"],
        webhook_id=row["webhook_id"],
        event_type=row["event_type"],
        attempt=row["attempt"],
        ok=bool(row["ok"]),
        status_code=row["status_code"],
        error=row["error"],
        duration_ms=row["duration_ms"],
        delivered_at=row["delivered_at"],
    )


class PostgresWebhookRepository(PostgresRepository, WebhookRepository):
    """SQL implementation of :class:`WebhookRepository`."""

    def __init__(self, settings: Optional["Settings"] = None) -> None:
        super().__init__(settings=settings)

    async def create(self, webhook: WebhookEndpoint) -> None:
        now = utcnow()
        webhook.created_at = now
        webhook.updated_at = now
        values = _encrypt_webhook(webhook)
        stmt = pg_insert(webhooks_table).values(**values)
        stmt = stmt.on_conflict_do_update(
            index_elements=[webhooks_table.c.id],
            set_={k: stmt.excluded[k] for k in values if k != "id"},
        )
        async with session_scope() as session:
            await session.execute(stmt)

    async def get_by_id(self, webhook_id: str) -> Optional[WebhookEndpoint]:
        async with session_scope() as session:
            row = (
                (
                    await session.execute(
                        select(webhooks_table).where(webhooks_table.c.id == webhook_id)
                    )
                )
                .mappings()
                .first()
            )
        return _row_to_webhook(row) if row is not None else None

    async def update(self, webhook_id: str, updates: JsonDict) -> Optional[WebhookEndpoint]:
        async with session_scope() as session:
            row = (
                (
                    await session.execute(
                        select(webhooks_table).where(webhooks_table.c.id == webhook_id)
                    )
                )
                .mappings()
                .first()
            )
            if row is None:
                return None
            webhook = _row_to_webhook(row)
            for key, value in updates.items():
                if value is not None:
                    setattr(webhook, key, value)
            webhook.updated_at = utcnow()
            values = _encrypt_webhook(webhook)
            values.pop("id", None)
            await session.execute(
                update(webhooks_table).where(webhooks_table.c.id == webhook_id).values(**values)
            )
            return webhook

    async def delete(self, webhook_id: str) -> bool:
        async with session_scope() as session:
            await session.execute(
                delete(webhook_deliveries_table).where(
                    webhook_deliveries_table.c.webhook_id == webhook_id
                )
            )
            result = await session.execute(
                delete(webhooks_table).where(webhooks_table.c.id == webhook_id)
            )
            return _rowcount(result) > 0

    async def list(self, active_only: bool = False) -> List[WebhookEndpoint]:
        stmt = select(webhooks_table).order_by(
            webhooks_table.c.created_at.asc(),
            webhooks_table.c.id.asc(),
        )
        if active_only:
            stmt = stmt.where(webhooks_table.c.active.is_(True))
        async with session_scope() as session:
            rows = (await session.execute(stmt)).mappings().all()
        return [_row_to_webhook(row) for row in rows]


class PostgresWebhookDeliveryRepository(PostgresRepository, WebhookDeliveryRepository):
    """SQL implementation of :class:`WebhookDeliveryRepository`."""

    def __init__(self, settings: Optional["Settings"] = None) -> None:
        super().__init__(settings=settings)

    async def append(self, delivery: WebhookDelivery) -> None:
        values = delivery.model_dump()
        values.pop("seq", None)
        async with session_scope() as session:
            await session.execute(pg_insert(webhook_deliveries_table).values(**values))
            cutoff = (
                await session.execute(
                    select(webhook_deliveries_table.c.seq)
                    .where(webhook_deliveries_table.c.webhook_id == delivery.webhook_id)
                    .order_by(webhook_deliveries_table.c.seq.desc())
                    .offset(MAX_DELIVERIES_PER_ENDPOINT - 1)
                    .limit(1)
                )
            ).scalar_one_or_none()
            if cutoff is not None:
                await session.execute(
                    delete(webhook_deliveries_table).where(
                        webhook_deliveries_table.c.webhook_id == delivery.webhook_id,
                        webhook_deliveries_table.c.seq < cutoff,
                    )
                )

    async def list_for_webhook(self, webhook_id: str, limit: int = 20) -> List[WebhookDelivery]:
        stmt = (
            select(webhook_deliveries_table)
            .where(webhook_deliveries_table.c.webhook_id == webhook_id)
            .order_by(webhook_deliveries_table.c.seq.desc())
            .limit(limit)
        )
        async with session_scope() as session:
            rows = (await session.execute(stmt)).mappings().all()
        return [_row_to_delivery(row) for row in rows]
