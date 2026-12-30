"""PostgreSQL integration tests for the audit trail (PG-22)."""

from __future__ import annotations

import os
from datetime import timedelta

import pytest

from authglow.core.datetime import utcnow
from authglow.repositories.postgres import db
from authglow.repositories.postgres.audit import (
    PostgresAdminActionRepository,
    PostgresLoginHistoryRepository,
    PostgresSecurityEventRepository,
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


class TestPostgresAudit:
    async def test_login_history_order_pagination_cleanup_and_erasure(self, pg_settings) -> None:
        repo = PostgresLoginHistoryRepository(settings=pg_settings)
        now = utcnow()
        for idx in range(5):
            await repo.record(
                user_id="u-audit",
                email=f"masked-{idx}",
                success=idx % 2 == 0,
                entry_id=f"entry-{idx}",
                timestamp=(now + timedelta(seconds=idx)).isoformat(),
            )
        await repo.record(
            user_id="u-other",
            email="other",
            success=True,
            entry_id="other-entry",
            timestamp=now.isoformat(),
        )

        page, total = await repo.list_for_user("u-audit", limit=2, offset=1)
        assert total == 5
        assert [row["id"] for row in page] == ["entry-3", "entry-2"]

        cutoff = (now + timedelta(seconds=2)).isoformat()
        deleted = await repo.cleanup_old("u-audit", cutoff)
        assert deleted == 2
        assert (await repo.list_for_user("u-audit"))[1] == 3
        assert (await repo.list_for_user("u-other"))[1] == 1

        assert await repo.delete_for_user("u-audit") == 3
        assert (await repo.list_for_user("u-audit"))[1] == 0

    async def test_admin_action_metadata_and_tie_break(self, pg_settings) -> None:
        repo = PostgresAdminActionRepository(settings=pg_settings)
        await repo.record(
            admin_user_id="admin-1",
            admin_email="masked-admin",
            action_type="user_updated",
            target_user_id="u-target",
            target_user_email="masked-target",
            details={"changed": ["email"]},
            ip_address="10.0.0.0/24",
        )
        await repo.record(
            admin_user_id="admin-2",
            admin_email="masked-admin-2",
            action_type="user_suspended",
            target_user_id="u-target",
        )
        page, total = await repo.list_for_user("u-target")
        assert total == 2
        assert {row["action_type"] for row in page} == {"user_updated", "user_suspended"}
        updated = next(row for row in page if row["action_type"] == "user_updated")
        assert updated["details"] == {"changed": ["email"]}
        assert updated["target_user_email"] == "masked-target"
        assert isinstance(updated["timestamp"], str)

        assert await repo.delete_for_user("u-target") == 2
        assert await repo.delete_for_user("u-target") == 0

    async def test_security_event_metadata_roundtrip_and_delete(self, pg_settings) -> None:
        repo = PostgresSecurityEventRepository(settings=pg_settings)
        await repo.record(
            user_id="u-sec",
            event_type="login.suspicious",
            email="masked",
            description="New location",
            metadata={"country": "IT", "risk": 3},
        )
        await repo.record(user_id="u-sec", event_type="logout")
        page, total = await repo.list_for_user("u-sec")
        assert total == 2
        suspicious = next(row for row in page if row["event_type"] == "login.suspicious")
        assert suspicious["metadata"] == {"country": "IT", "risk": 3}
        assert suspicious["description"] == "New location"
        assert suspicious["email"] == "masked"

        assert await repo.delete_for_user("u-sec") == 2
        assert (await repo.list_for_user("u-sec"))[1] == 0
