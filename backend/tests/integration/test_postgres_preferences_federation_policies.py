"""PostgreSQL integration tests for preferences/federation/claim policies (PG-14)."""

from __future__ import annotations

import os

import pytest

from authglow.models.api_key_claim_policy import APIKeyClaimPolicy
from authglow.models.claim_policy import (
    ClaimRule,
    ClaimSource,
    ClaimSourceConfig,
    ClaimTarget,
    ClientClaimPolicy,
)
from authglow.models.federation import ExternalIdpConfig
from authglow.models.user_profile import UserPreferences
from authglow.repositories.postgres import db
from authglow.repositories.postgres.api_key_claim_policy import (
    PostgresAPIKeyClaimPolicyRepository,
)
from authglow.repositories.postgres.claim_policy import PostgresClientClaimPolicyRepository
from authglow.repositories.postgres.federation import PostgresFederationProviderRepository
from authglow.repositories.postgres.user_preferences import PostgresUserPreferencesRepository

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


def _rule(name: str = "https://example.com/roles") -> ClaimRule:
    return ClaimRule(
        claim_name=name,
        source=ClaimSource.RBAC_ROLES,
        include_in=[ClaimTarget.ACCESS_TOKEN],
    )


class TestPostgresPreferencesFederationPolicies:
    async def test_preferences_upsert_by_user_id(self, pg_settings) -> None:
        repo = PostgresUserPreferencesRepository(settings=pg_settings)
        assert await repo.get("user-1") is None
        await repo.save(
            UserPreferences(preferences_id="pref-1", user_id="user-1", theme="dark")
        )
        loaded = await repo.get("user-1")
        assert loaded is not None and loaded.theme == "dark" and loaded.preferences_id == "pref-1"

        # Saving again for same user upserts (one row per user_id).
        await repo.save(
            UserPreferences(preferences_id="pref-2", user_id="user-1", theme="light")
        )
        updated = await repo.get("user-1")
        assert updated is not None and updated.theme == "light" and updated.preferences_id == "pref-2"
        await repo.delete("user-1")
        assert await repo.get("user-1") is None

    async def test_federation_provider_partial_update_and_enabled_filter(
        self, pg_settings
    ) -> None:
        repo = PostgresFederationProviderRepository(settings=pg_settings)
        enabled = ExternalIdpConfig(
            id="idp-en",
            label="Enabled IdP",
            issuer="https://idp-en.example.com",
            client_id="c1",
            client_secret="s1",
            enabled=True,
        )
        disabled = ExternalIdpConfig(
            id="idp-dis",
            label="Disabled IdP",
            issuer="https://idp-dis.example.com",
            client_id="c2",
            client_secret="s2",
            enabled=False,
        )
        await repo.create(enabled)
        await repo.create(disabled)

        updated = await repo.update("idp-en", {"label": "Renamed", "description": None})
        assert updated is not None and updated.label == "Renamed"
        assert updated.issuer == "https://idp-en.example.com"

        all_ids = {p.id for p in await repo.list()}
        assert all_ids == {"idp-en", "idp-dis"}
        enabled_ids = {p.id for p in await repo.list(enabled_only=True)}
        assert enabled_ids == {"idp-en"}

    async def test_claim_policies_jsonb_rules_roundtrip(self, pg_settings) -> None:
        client_repo = PostgresClientClaimPolicyRepository(settings=pg_settings)
        api_repo = PostgresAPIKeyClaimPolicyRepository(settings=pg_settings)

        policy = ClientClaimPolicy(client_id="client-1", rules=[_rule()])
        await client_repo.save(policy)
        loaded = await client_repo.get_by_client("client-1")
        assert loaded is not None
        assert loaded.policy_id == policy.policy_id
        assert len(loaded.rules) == 1
        assert loaded.rules[0].claim_name == "https://example.com/roles"
        assert loaded.rules[0].source == ClaimSource.RBAC_ROLES
        assert loaded.rules[0].include_in == [ClaimTarget.ACCESS_TOKEN]
        # Save again overwrites the single row per client.
        replacement = ClientClaimPolicy(
            client_id="client-1",
            rules=[
                ClaimRule(
                    claim_name="email",
                    source=ClaimSource.USER_FIELD,
                    source_config=ClaimSourceConfig(user_field="email"),
                    include_in=[ClaimTarget.ID_TOKEN],
                )
            ],
        )
        await client_repo.save(replacement)
        reloaded = await client_repo.get_by_client("client-1")
        assert reloaded is not None and reloaded.policy_id == replacement.policy_id
        assert reloaded.rules[0].claim_name == "email"

        api_policy = APIKeyClaimPolicy(api_key_id="key-1", rules=[_rule()])
        await api_repo.save(api_policy)
        api_loaded = await api_repo.get_by_api_key("key-1")
        assert api_loaded is not None and api_loaded.api_key_id == "key-1"
        assert len(api_loaded.rules) == 1
        assert await api_repo.delete("key-1") is True
        assert await api_repo.get_by_api_key("key-1") is None
