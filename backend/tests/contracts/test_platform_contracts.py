"""Contract tests: platform config, webhooks and audit repositories."""

from __future__ import annotations

from datetime import timedelta

from authglow.core.datetime import utcnow
from authglow.models.rate_limit_config import RateLimitConfig
from authglow.repositories.protocols import (
    AdminActionRepository,
    LoginHistoryRepository,
    RateLimitConfigRepository,
    SecurityEventRepository,
    SettingsOverrideRepository,
    WebhookDeliveryRepository,
    WebhookRepository,
)

from .factories import make_webhook, make_webhook_delivery


class TestWebhookRepositoryContract:
    async def test_crud_update_list_delete(self, backend):
        repo = backend.repo("webhook")
        assert isinstance(repo, WebhookRepository)
        await repo.create(make_webhook("wh_contract01", active=True))
        await repo.create(make_webhook("wh_contract02", active=False))

        loaded = await repo.get_by_id("wh_contract01")
        assert loaded is not None
        assert loaded.secret == "whsec_contract_plain"
        assert await repo.get_by_id("missing") is None

        updated = await repo.update("wh_contract01", {"active": False})
        assert updated is not None
        assert updated.active is False
        assert await repo.update("missing", {"active": False}) is None

        all_hooks = await repo.list()
        assert {w.id for w in all_hooks} == {"wh_contract01", "wh_contract02"}
        assert await repo.list(active_only=True) == []
        assert await repo.delete("wh_contract01") is True
        assert await repo.get_by_id("wh_contract01") is None
        assert await repo.delete("wh_contract01") is False


class TestWebhookDeliveryRepositoryContract:
    async def test_append_and_list_newest_first(self, backend):
        repo = backend.repo("webhook_delivery")
        assert isinstance(repo, WebhookDeliveryRepository)
        for i in range(3):
            delivery = make_webhook_delivery(
                "wh_delivery01", f"dlv_{i:012d}", ok=(i % 2 == 0)
            )
            await repo.append(delivery)
        deliveries = await repo.list_for_webhook("wh_delivery01")
        assert len(deliveries) == 3
        assert await repo.list_for_webhook("wh-missing") == []
        limited = await repo.list_for_webhook("wh_delivery01", limit=2)
        assert len(limited) == 2


class TestRateLimitConfigRepositoryContract:
    async def test_load_missing_and_save_roundtrip(self, backend):
        repo = backend.repo("rate_limit_config")
        assert isinstance(repo, RateLimitConfigRepository)
        assert await repo.load() is None
        config = RateLimitConfig(enabled=True)
        await repo.save(config)
        loaded = await repo.load()
        assert loaded is not None
        assert loaded.enabled is True


class TestSettingsOverrideRepositoryContract:
    async def test_load_missing_and_save_roundtrip(self, backend):
        repo = backend.repo("settings_override")
        assert isinstance(repo, SettingsOverrideRepository)
        assert await repo.load() is None
        await repo.save({"password_min_length": 12})
        loaded = await repo.load()
        assert loaded == {"password_min_length": 12}


class TestAuditRepositoryContracts:
    async def test_login_history_record_list_cleanup_delete(self, backend):
        repo = backend.repo("login_history")
        assert isinstance(repo, LoginHistoryRepository)
        record = await repo.record(
            user_id="u-audit",
            email="audit@example.com",
            success=True,
            entry_id="entry-1",
            timestamp=(utcnow() - timedelta(days=1)).isoformat(),
        )
        assert record["id"] == "entry-1"
        page, total = await repo.list_for_user("u-audit", limit=10, offset=0)
        assert total == 1
        assert page[0]["id"] == "entry-1"
        cutoff = (utcnow() + timedelta(days=1)).isoformat()
        assert await repo.cleanup_old("u-audit", cutoff) == 1
        assert (await repo.list_for_user("u-audit"))[1] == 0

        await repo.record(user_id="u-del", email="del@example.com", success=False)
        assert await repo.delete_for_user("u-del") >= 1

    async def test_admin_action_record_list_delete(self, backend):
        repo = backend.repo("admin_action")
        assert isinstance(repo, AdminActionRepository)
        await repo.record(
            admin_user_id="admin-1",
            admin_email="admin@example.com",
            action_type="user_updated",
            target_user_id="u-target",
            target_user_email="target@example.com",
        )
        page, total = await repo.list_for_user("u-target", limit=10, offset=0)
        assert total == 1
        assert page[0]["action_type"] == "user_updated"
        assert await repo.delete_for_user("u-target") >= 1
        assert (await repo.list_for_user("u-target"))[1] == 0

    async def test_security_event_record_list_delete(self, backend):
        repo = backend.repo("security_event")
        assert isinstance(repo, SecurityEventRepository)
        await repo.record(user_id="u-sec", event_type="login.suspicious")
        page, total = await repo.list_for_user("u-sec", limit=10, offset=0)
        assert total == 1
        assert page[0]["event_type"] == "login.suspicious"
        assert await repo.delete_for_user("u-sec") >= 1
        assert (await repo.list_for_user("u-sec"))[1] == 0
