"""PostgreSQL integration tests for passkeys and WebAuthn challenges (PG-18)."""

from __future__ import annotations

import os
from datetime import timedelta

import pytest

from authglow.core.datetime import utcnow
from authglow.models.passkey import Passkey, PasskeyChallenge
from authglow.repositories.postgres import db
from authglow.repositories.postgres.session import (
    PostgresPasskeyRepository,
    PostgresWebAuthnChallengeRepository,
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


class TestPostgresPasskey:
    async def test_passkey_crud_and_challenge_expiry(self, pg_settings) -> None:
        passkeys = PostgresPasskeyRepository(settings=pg_settings)
        pk = Passkey(
            user_id="u-pk",
            credential_id="cred-1",
            public_key="pub-1",
            aaguid="aaguid-1",
            transports=["internal", "usb"],
        )
        await passkeys.save(pk)
        loaded = await passkeys.get("u-pk", "cred-1")
        assert loaded is not None and loaded.public_key == "pub-1"
        assert loaded.transports == ["internal", "usb"]

        loaded.sign_count = 3
        loaded.last_used_at = utcnow()
        await passkeys.update(loaded)
        assert (await passkeys.get("u-pk", "cred-1")).sign_count == 3
        assert [p.credential_id for p in await passkeys.list_for_user("u-pk")] == ["cred-1"]
        assert await passkeys.delete("u-pk", "cred-1") is True
        assert await passkeys.get("u-pk", "cred-1") is None

        challenges = PostgresWebAuthnChallengeRepository(settings=pg_settings)
        active = PasskeyChallenge(
            challenge="ch-1",
            user_id="u-pk",
            expires_at=utcnow() + timedelta(minutes=5),
            type="registration",
        )
        expired = PasskeyChallenge(
            challenge="ch-exp",
            user_id="u-pk",
            expires_at=utcnow() - timedelta(minutes=1),
            type="authentication",
        )
        await challenges.save(active)
        await challenges.save(expired)
        assert (await challenges.get("ch-1")).type == "registration"
        assert await challenges.get("ch-exp") is None
        await challenges.delete("ch-1")
        assert await challenges.get("ch-1") is None
