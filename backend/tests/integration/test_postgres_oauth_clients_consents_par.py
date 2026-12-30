"""PostgreSQL integration tests for OAuth2 clients/consents/device auth (PG-16)."""

from __future__ import annotations

import os
from datetime import timedelta

import pytest

from authglow.core.datetime import utcnow
from authglow.models.oauth_client import ClientBranding, OAuth2Client
from authglow.models.oauth_consent import OAuth2Consent
from authglow.models.token import DeviceAuthorization
from authglow.repositories.postgres import db
from authglow.repositories.postgres.oauth import (
    PostgresDeviceAuthorizationRepository,
    PostgresOAuth2ClientRepository,
    PostgresOAuth2ConsentRepository,
)

TEST_DATABASE_URL = os.environ.get("AUTHGLOW_TEST_DATABASE_URL", "")

pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL,
    reason="AUTHGLOW_TEST_DATABASE_URL not set (needs a disposable PostgreSQL server)",
)

FAKE_HASH = "$2b$04$placeholder.not.a.real.hash"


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


def _client(client_id: str, *, active: bool = True) -> OAuth2Client:
    return OAuth2Client(
        client_id=client_id,
        client_secret=FAKE_HASH,
        client_name=f"Client {client_id}",
        redirect_uris=["https://rp.example.com/cb"],
        allowed_scopes=["openid", "profile"],
        grant_types=["authorization_code", "refresh_token"],
        is_active=active,
        branding=ClientBranding(
            primary_color="#112233", logo_url="https://rp.example.com/logo.png"
        ),
        public_jwk={"kty": "RSA", "n": "abc", "e": "AQAB"},
        backchannel_logout_uri="https://rp.example.com/logout",
        dpop_bound=True,
        require_par=True,
    )


class TestPostgresOAuth2ClientsConsentsPAR:
    async def test_oauth2_client_jsonb_fields_and_active_filter(self, pg_settings) -> None:
        repo = PostgresOAuth2ClientRepository(settings=pg_settings)
        await repo.create(_client("client-a", active=True))
        await repo.create(_client("client-b", active=False))

        loaded = await repo.get_by_id("client-a")
        assert loaded is not None
        assert loaded.branding is not None
        assert loaded.branding.primary_color == "#112233"
        assert loaded.public_jwk == {"kty": "RSA", "n": "abc", "e": "AQAB"}
        assert loaded.backchannel_logout_uri == "https://rp.example.com/logout"
        assert loaded.dpop_bound is True and loaded.require_par is True

        all_ids = [c.client_id for c in await repo.list(limit=10, offset=0)]
        assert all_ids == ["client-a", "client-b"]
        active_ids = [c.client_id for c in await repo.list(active_only=True)]
        assert active_ids == ["client-a"]

        loaded.client_name = "Renamed"
        await repo.update(loaded)
        assert (await repo.get_by_id("client-a")).client_name == "Renamed"

    async def test_touch_last_used_is_debounced(self, pg_settings) -> None:
        repo = PostgresOAuth2ClientRepository(settings=pg_settings)
        await repo.create(_client("client-touch"))
        await repo.touch_last_used("client-touch")
        first = await repo.get_by_id("client-touch")
        assert first is not None and first.last_used_at is not None

        await repo.touch_last_used("client-touch")
        second = await repo.get_by_id("client-touch")
        assert second is not None and second.last_used_at == first.last_used_at
        # Unknown clients are a no-op.
        await repo.touch_last_used("missing-client")

    async def test_consent_upsert_revocation_expiry_and_cleanup(self, pg_settings) -> None:
        repo = PostgresOAuth2ConsentRepository(settings=pg_settings)
        consent = OAuth2Consent(
            consent_id="consent-1",
            user_id="user-1",
            client_id="client-1",
            scopes=["openid"],
            expires_at=utcnow() + timedelta(days=1),
        )
        await repo.create(consent)
        # Upsert on same (user_id, client_id) replaces the prior row.
        await repo.create(
            OAuth2Consent(
                consent_id="consent-2",
                user_id="user-1",
                client_id="client-1",
                scopes=["openid", "profile"],
                expires_at=utcnow() + timedelta(days=2),
            )
        )
        loaded = await repo.get_for_user_client("user-1", "client-1")
        assert loaded is not None
        assert loaded.consent_id == "consent-2"
        assert loaded.scopes == ["openid", "profile"]
        assert await repo.get_by_id("consent-1") is None

        loaded.revoked = True
        loaded.revoked_at = utcnow() - timedelta(days=10)
        await repo.update(loaded)
        assert await repo.get_for_user_client("user-1", "client-1") is None

        cutoff = (utcnow() - timedelta(days=1)).isoformat()
        assert await repo.cleanup_expired(cutoff=cutoff) == 1
        assert await repo.list_for_user("user-1") == []

        # Expired consent auto-deletes on read.
        await repo.create(
            OAuth2Consent(
                consent_id="consent-exp",
                user_id="user-2",
                client_id="client-2",
                expires_at=utcnow() - timedelta(days=1),
            )
        )
        assert await repo.get_for_user_client("user-2", "client-2") is None
        assert await repo.list_all() == []

        await repo.create(OAuth2Consent(consent_id="c-a", user_id="user-3", client_id="client-a"))
        await repo.create(OAuth2Consent(consent_id="c-b", user_id="user-3", client_id="client-b"))
        assert await repo.delete_for_user("user-3") == 2
        assert await repo.list_for_user("user-3") == []

    async def test_device_authorization_and_expiry(self, pg_settings) -> None:
        repo = PostgresDeviceAuthorizationRepository(settings=pg_settings)
        active = DeviceAuthorization(
            device_code="dev-1",
            user_code="ABCD-1234",
            client_id="client-1",
            scope="openid",
            verification_uri="https://auth.example.com/device",
            expires_at=utcnow() + timedelta(minutes=10),
        )
        expired = DeviceAuthorization(
            device_code="dev-exp",
            user_code="EXP-0000",
            client_id="client-1",
            scope="openid",
            verification_uri="https://auth.example.com/device",
            expires_at=utcnow() - timedelta(minutes=1),
        )
        await repo.create(active)
        await repo.create(expired)

        assert (await repo.get_by_device_code("dev-1")).user_code == "ABCD-1234"
        assert (await repo.get_by_user_code("ABCD-1234")).device_code == "dev-1"
        assert (await repo.get_by_device_code("dev-exp")).status == "expired"
        assert [a.device_code for a in await repo.list_all(status_filter="expired")] == ["dev-exp"]

        active.status = "authorized"
        active.user_id = "user-1"
        active.authorized_at = utcnow()
        await repo.update(active)
        reloaded = await repo.get_by_device_code("dev-1")
        assert reloaded is not None and reloaded.status == "authorized"
        assert reloaded.user_id == "user-1"

        assert await repo.delete_expired() == 1
        assert await repo.get_by_device_code("dev-exp") is None
        await repo.delete("dev-1")
        assert await repo.get_by_device_code("dev-1") is None
