"""PostgreSQL integration tests for webhooks and deliveries (PG-23)."""

from __future__ import annotations

import os

import pytest
from sqlalchemy import select

from authglow.models.webhook import WebhookEndpoint
from authglow.models.webhook_delivery import WebhookDelivery
from authglow.models.webhook_events import USER_CREATED
from authglow.repositories.postgres import db
from authglow.repositories.postgres.models import webhooks_table
from authglow.repositories.postgres.webhook import (
    MAX_DELIVERIES_PER_ENDPOINT,
    PostgresWebhookDeliveryRepository,
    PostgresWebhookRepository,
)

TEST_DATABASE_URL = os.environ.get("AUTHGLOW_TEST_DATABASE_URL", "")

pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL,
    reason="AUTHGLOW_TEST_DATABASE_URL not set (needs a disposable PostgreSQL server)",
)


@pytest.fixture
async def pg_settings(postgres_migrated_database_url: str, test_settings):
    settings = test_settings.__class__(
        **{
            **test_settings.model_dump(),
            "repository_backend": "postgres",
            "database_url": postgres_migrated_database_url,
        }
    )
    await db.init_database(postgres_migrated_database_url)
    try:
        yield settings
    finally:
        await db.shutdown_database()


class TestPostgresWebhooks:
    async def test_secret_encrypted_at_rest_and_update_roundtrip(self, pg_settings) -> None:
        repo = PostgresWebhookRepository(settings=pg_settings)
        webhook = WebhookEndpoint(
            id="wh_pg23_test01",
            url="https://example.com/hook",
            events=[USER_CREATED],
            secret="whsec_plaintext_secret",
            active=True,
        )
        await repo.create(webhook)

        async with db.get_session_factory()() as session:
            raw = (
                await session.execute(
                    select(webhooks_table.c.secret).where(webhooks_table.c.id == "wh_pg23_test01")
                )
            ).scalar_one()
        assert raw != "whsec_plaintext_secret"
        assert raw.startswith("ag1:")

        loaded = await repo.get_by_id("wh_pg23_test01")
        assert loaded is not None
        assert loaded.secret == "whsec_plaintext_secret"

        updated = await repo.update(
            "wh_pg23_test01",
            {"active": False, "secret": "whsec_rotated", "url": "https://example.com/new"},
        )
        assert updated is not None
        assert updated.active is False
        assert updated.url == "https://example.com/new"
        reloaded = await repo.get_by_id("wh_pg23_test01")
        assert reloaded is not None
        assert reloaded.secret == "whsec_rotated"
        assert await repo.list(active_only=True) == []
        assert [w.id for w in await repo.list()] == ["wh_pg23_test01"]

    async def test_delivery_append_newest_first_and_cap(self, pg_settings) -> None:
        repo = PostgresWebhookDeliveryRepository(settings=pg_settings)
        for idx in range(MAX_DELIVERIES_PER_ENDPOINT + 10):
            await repo.append(
                WebhookDelivery(
                    id=f"dlv_{idx:012d}",
                    webhook_id="wh_pg23_delivery",
                    event_type=USER_CREATED,
                    attempt=1,
                    ok=idx % 2 == 0,
                )
            )
        deliveries = await repo.list_for_webhook(
            "wh_pg23_delivery", limit=MAX_DELIVERIES_PER_ENDPOINT + 10
        )
        assert len(deliveries) == MAX_DELIVERIES_PER_ENDPOINT
        assert deliveries[0].id == f"dlv_{MAX_DELIVERIES_PER_ENDPOINT + 9:012d}"
        assert deliveries[0].ok is ((MAX_DELIVERIES_PER_ENDPOINT + 9) % 2 == 0)
        newest = await repo.list_for_webhook("wh_pg23_delivery", limit=2)
        assert [d.id for d in newest] == [
            f"dlv_{MAX_DELIVERIES_PER_ENDPOINT + 9:012d}",
            f"dlv_{MAX_DELIVERIES_PER_ENDPOINT + 8:012d}",
        ]
        assert await repo.list_for_webhook("wh-missing") == []

    async def test_delete_webhook_cascades_deliveries(self, pg_settings) -> None:
        webhook_repo = PostgresWebhookRepository(settings=pg_settings)
        delivery_repo = PostgresWebhookDeliveryRepository(settings=pg_settings)
        await webhook_repo.create(
            WebhookEndpoint(
                id="wh_pg23_delete",
                url="https://example.com/hook",
                events=[USER_CREATED],
                secret="whsec_delete",
            )
        )
        await delivery_repo.append(
            WebhookDelivery(
                id="dlv_delete",
                webhook_id="wh_pg23_delete",
                event_type=USER_CREATED,
                attempt=1,
                ok=True,
            )
        )
        assert await webhook_repo.delete("wh_pg23_delete") is True
        assert await webhook_repo.delete("wh_pg23_delete") is False
        assert await delivery_repo.list_for_webhook("wh_pg23_delete") == []
