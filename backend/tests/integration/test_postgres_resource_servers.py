"""PostgreSQL integration tests for Resource Server storage (migration 0014)."""

from __future__ import annotations

import os

import pytest
from sqlalchemy import inspect, text

from authglow.core.resource_uri import ResourceUriReservedError
from authglow.models.oauth_client import OAuth2Client
from authglow.models.oauth_consent import OAuth2Consent
from authglow.models.resource_server import (
    ResourceServerClientGrant,
    ResourceServerCreate,
)
from authglow.repositories.exceptions import EntityAlreadyExistsError
from authglow.repositories.postgres import db
from authglow.repositories.postgres.oauth import (
    PostgresOAuth2ClientRepository,
    PostgresOAuth2ConsentRepository,
)
from authglow.repositories.postgres.resource_server import (
    PostgresResourceServerClientGrantRepository,
    PostgresResourceServerRepository,
    PostgresResourceUriRepository,
)
from authglow.services.resource_server import (
    ResourceServerDeleteConflictError,
    ResourceServerService,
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


class TestPostgresResourceServerMigrationAndStorage:
    async def test_schema_has_registry_no_fk_and_grant_revocation_columns(
        self, postgres_migrated_database_url: str
    ) -> None:
        engine = db.create_postgres_engine(postgres_migrated_database_url)
        try:
            async with engine.connect() as conn:
                def _inspect(sync_conn):
                    insp = inspect(sync_conn)
                    tables = set(insp.get_table_names())
                    uri_fks = insp.get_foreign_keys("resource_uris")
                    grant_cols = {
                        col["name"]
                        for col in insp.get_columns("resource_server_client_grants")
                    }
                    consent_cols = {
                        col["name"] for col in insp.get_columns("oauth2_consents")
                    }
                    return tables, uri_fks, grant_cols, consent_cols

                tables, uri_fks, grant_cols, consent_cols = await conn.run_sync(_inspect)
        finally:
            await engine.dispose()
        assert {
            "resource_servers",
            "resource_server_scopes",
            "resource_server_client_grants",
            "resource_uris",
        } <= tables
        assert uri_fks == []  # historical reference has no restrictive FK
        assert {"status", "revoked_at", "revoked_by", "revoked_reason"} <= grant_cols
        assert {"resource_server_id", "resource_uri"} <= consent_cols

    async def test_postgres_service_lifecycle_tombstone_and_client_guard(self, pg_settings) -> None:
        service = ResourceServerService(settings=pg_settings)
        created = await service.create_server(
            ResourceServerCreate(
                name="MCP Server",
                resource_uri="HTTPS://MCP.Example.COM/MCP",
                kind="mcp_server",
                allowed_scopes=[
                    {"name": "mcp:tools", "description": "Call tools"}
                ],
            ),
            actor_id="admin-1",
        )
        assert created.resource_uri == "https://mcp.example.com/MCP"

        # Active grant blocks delete; revoking soft-tombstones and unblocks delete.
        grant, action = await service.create_or_update_grant(
            created.resource_server_id,
            {
                "client_id": "client-1",
                "scopes": ["mcp:tools"],
                "allow_user_delegation": True,
                "allow_client_credentials": True,
            },
        )
        assert action == "granted"
        with pytest.raises(ResourceServerDeleteConflictError):
            await service.delete_server(created.resource_server_id)

        revoked = await service.revoke_grant(
            created.resource_server_id, "client-1", actor_id="admin-1", reason="abuse"
        )
        assert revoked.status == "revoked"
        assert revoked.revoked_reason == "abuse"

        # Explicit admin re-grant reuses the tombstone row and clears
        # revocation metadata (file/Postgres parity).
        regranted, action = await service.create_or_update_grant(
            created.resource_server_id,
            {
                "client_id": "client-1",
                "scopes": ["mcp:tools"],
                "allow_user_delegation": True,
                "allow_client_credentials": False,
            },
            actor_id="admin-1",
        )
        assert action == "regranted"
        assert regranted.status == "active"
        assert regranted.revoked_at is None
        assert regranted.revoked_by is None
        assert regranted.revoked_reason is None
        assert regranted.allow_client_credentials is False

        # Revoking again soft-tombstones the same row and unblocks delete.
        revoked_again = await service.revoke_grant(
            created.resource_server_id, "client-1", actor_id="admin-1"
        )
        assert revoked_again.status == "revoked"

        # Active consent also blocks delete.
        consent_repo = PostgresOAuth2ConsentRepository(settings=pg_settings)
        consent = OAuth2Consent(
            user_id="user-1",
            client_id="client-1",
            scopes=["mcp:tools"],
            resource_server_id=created.resource_server_id,
            resource_uri=created.resource_uri,
        )
        await consent_repo.create(consent)
        with pytest.raises(ResourceServerDeleteConflictError):
            await service.delete_server(created.resource_server_id)

        consent.revoked = True
        await consent_repo.update(consent)
        await service.delete_server(created.resource_server_id, actor_id="admin-1")

        uris = PostgresResourceUriRepository(settings=pg_settings)
        record = await uris.get("https://mcp.example.com/MCP")
        assert record is not None and record.state == "tombstoned"
        with pytest.raises(EntityAlreadyExistsError):
            await PostgresResourceServerRepository(settings=pg_settings).create(
                created.model_copy(update={"resource_server_id": "rs-new"})
            )

        # Tombstoned URI remains reserved against OAuth client creation.
        clients = PostgresOAuth2ClientRepository(settings=pg_settings)
        with pytest.raises(ResourceUriReservedError):
            await clients.create(
                OAuth2Client(
                    client_id="https://mcp.example.com/MCP",
                    client_secret=FAKE_HASH,
                    client_name="Collision",
                )
            )

        # Grant tombstones were removed with the deleted Resource Server.
        grants = PostgresResourceServerClientGrantRepository(settings=pg_settings)
        assert await grants.list_for_resource(created.resource_server_id) == []
