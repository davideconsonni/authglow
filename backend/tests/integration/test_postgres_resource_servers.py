"""PostgreSQL integration tests for the Resource Server service lifecycle."""

from __future__ import annotations

import os

import pytest

from authglow.models.oauth_consent import OAuth2Consent
from authglow.models.resource_server import (
    ResourceServerClientGrantCreate,
    ResourceServerCreate,
    ResourceServerScopeInput,
    ResourceServerUpdate,
)
from authglow.repositories.postgres import db
from authglow.services.oauth_client import OAuth2ClientStorage
from authglow.services.resource_server import ResourceServerService
from authglow.services.resource_uri_namespace import (
    ResourceServerInUseError,
    ResourceUriImmutableError,
    ResourceUriReservedError,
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


class TestPostgresResourceServerLifecycle:
    async def test_create_update_grant_revoke_delete_tombstone(self, pg_settings):
        service = ResourceServerService(settings=pg_settings)
        created = await service.create_resource_server(
            ResourceServerCreate(
                name="MCP",
                resource_uri="https://mcp.example.com/mcp",
                kind="mcp_server",
                allowed_scopes=[
                    ResourceServerScopeInput(
                        name="mcp:tools", display_name="Tools", description="Use tools"
                    )
                ],
            ),
            created_by="admin-1",
        )
        assert created.client_access_policy == "any_client"

        with pytest.raises(ResourceUriReservedError):
            await service.create_resource_server(
                ResourceServerCreate(name="Dup", resource_uri="https://mcp.example.com/mcp")
            )
        with pytest.raises(ResourceUriImmutableError):
            await service.update_resource_server(
                created.resource_server_id,
                ResourceServerUpdate(resource_uri="https://other.example.com/mcp"),
            )

        grant, action = await service.create_client_grant(
            created.resource_server_id,
            ResourceServerClientGrantCreate(client_id="client-1", scopes=["mcp:tools"]),
            actor_id="admin-1",
        )
        assert action == "granted"
        with pytest.raises(ResourceServerInUseError):
            await service.delete_resource_server(created.resource_server_id)

        revoked, _ = await service.revoke_client_grant(
            created.resource_server_id, grant.grant_id, actor_id="admin-1"
        )
        assert revoked.status == "revoked"

        # Active consent blocks deletion too.
        from authglow.repositories.postgres.oauth import PostgresOAuth2ConsentRepository

        consent_repo = PostgresOAuth2ConsentRepository(settings=pg_settings)
        await consent_repo.create(
            OAuth2Consent(
                user_id="u-1",
                client_id="client-1",
                scopes=["mcp:tools"],
                resource_server_id=created.resource_server_id,
                resource_uri=created.resource_uri,
            )
        )
        with pytest.raises(ResourceServerInUseError):
            await service.delete_resource_server(created.resource_server_id)
        await consent_repo.delete_for_user_client("u-1", "client-1")

        await service.delete_resource_server(created.resource_server_id, deleted_by="admin-1")
        assert await service.get_resource_server(created.resource_server_id) is None
        with pytest.raises(ResourceUriReservedError):
            await service.create_resource_server(
                ResourceServerCreate(name="Again", resource_uri="https://mcp.example.com/mcp")
            )
        storage = OAuth2ClientStorage(settings=pg_settings)
        with pytest.raises(ResourceUriReservedError):
            from authglow.models.oauth_client import OAuth2Client

            await storage.create_client(
                OAuth2Client(
                    client_id="https://mcp.example.com/mcp",
                    client_secret="hash",
                    client_name="Reserved",
                ),
                "secret",
            )
