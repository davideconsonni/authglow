"""Resource-aware consent surfaces: admin/user listing, revocation and audits."""

from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from authglow.api import admin_consents, oauth_consent_handler
from authglow.models.resource_server import ResourceServerCreate, ResourceServerScope
from authglow.models.user import User
from authglow.services.oauth_consent import OAuth2ConsentService
from authglow.services.resource_server import ResourceServerService


async def _make_user(storage, email: str, *, user_id: str | None = None) -> User:
    user = User(
        id=user_id or "user-consent-1",
        email=email,
        hashed_password="x",
        first_name="Consent",
        last_name="User",
        scopes=["read"],
        is_active=True,
        email_verified=True,
    )
    return await storage.create_user(user)


async def _make_server(test_settings) -> object:
    service = ResourceServerService(settings=test_settings)
    return await service.create_server(
        ResourceServerCreate(
            name="MCP Server",
            resource_uri="https://mcp.example.com/mcp",
            kind="mcp_server",
            allowed_scopes=[
                ResourceServerScope(name="mcp:tools", description="Call MCP tools")
            ],
        ),
        actor_id="admin-1",
    )


@pytest.mark.asyncio
async def test_admin_and_user_consent_views_include_resource_context(
    test_settings, storage
):
    server = await _make_server(test_settings)
    user = await _make_user(storage, "consent-resource@example.com")
    service = OAuth2ConsentService(settings=test_settings)
    bound = await service.create_consent(
        user_id=user.id,
        client_id="client-bound",
        scopes=["mcp:tools"],
        resource_server_id=server.resource_server_id,
        resource_uri=server.resource_uri,
    )
    await service.create_consent(
        user_id=user.id, client_id="client-legacy", scopes=["read"]
    )

    items, total = await service.list_all_for_admin()
    assert total == 2
    bound_item = next(item for item in items if item["client_id"] == "client-bound")
    assert bound_item["resource_server_id"] == server.resource_server_id
    assert bound_item["resource_server_name"] == "MCP Server"
    assert bound_item["resource_uri"] == server.resource_uri
    legacy_item = next(item for item in items if item["client_id"] == "client-legacy")
    assert "resource_server_id" not in legacy_item
    assert "resource_uri" not in legacy_item

    filtered, filtered_total = await service.list_all_for_admin(resource="mcp server")
    assert filtered_total == 1
    assert filtered[0]["consent_id"] == bound.consent_id

    user_items = await service.list_user_consents_detailed(user.id)
    user_bound = next(item for item in user_items if item["client_id"] == "client-bound")
    assert user_bound["resource_server_name"] == "MCP Server"
    assert user_bound["resource_uri"] == server.resource_uri
    user_legacy = next(item for item in user_items if item["client_id"] == "client-legacy")
    assert "resource_uri" not in user_legacy


@pytest.mark.asyncio
async def test_scope_delta_check_for_bound_consent(test_settings, storage):
    server = await _make_server(test_settings)
    user = await _make_user(storage, "consent-delta@example.com")
    service = OAuth2ConsentService(settings=test_settings)
    await service.create_consent(
        user_id=user.id,
        client_id="client-bound",
        scopes=["mcp:tools"],
        resource_server_id=server.resource_server_id,
        resource_uri=server.resource_uri,
    )

    has, _ = await service.check_consent(
        user.id,
        "client-bound",
        ["mcp:tools"],
        resource_server_id=server.resource_server_id,
    )
    assert has is True
    # Fewer requested scopes do not re-prompt.
    has_fewer, _ = await service.check_consent(
        user.id,
        "client-bound",
        [],
        resource_server_id=server.resource_server_id,
    )
    assert has_fewer is True
    # New requested scopes re-prompt.
    has_new, _ = await service.check_consent(
        user.id,
        "client-bound",
        ["mcp:tools", "files:read"],
        resource_server_id=server.resource_server_id,
    )
    assert has_new is False
    # Cross-resource / legacy consent never covers the bound resource.
    has_wrong_resource, _ = await service.check_consent(
        user.id,
        "client-bound",
        ["mcp:tools"],
        resource_server_id="other-resource-server",
    )
    assert has_wrong_resource is False


@pytest.mark.asyncio
async def test_admin_revoke_audits_resource_context(test_settings, storage):
    server = await _make_server(test_settings)
    user = await _make_user(storage, "consent-admin-revoke@example.com")
    service = OAuth2ConsentService(settings=test_settings)
    consent = await service.create_consent(
        user_id=user.id,
        client_id="client-bound",
        scopes=["mcp:tools"],
        resource_server_id=server.resource_server_id,
        resource_uri=server.resource_uri,
    )
    admin = User(
        id="admin-1",
        email="admin@example.com",
        hashed_password="x",
        is_active=True,
        scopes=["read"],
    )
    audit = AsyncMock()

    result = await admin_consents.revoke_consent_admin(
        consent_id=consent.consent_id, current_user=admin, audit_service=audit
    )

    assert result["message"] == "Consent revoked successfully"
    metadata = audit.log_event.await_args.kwargs["metadata"]
    assert metadata["consent_id"] == consent.consent_id
    assert metadata["client_id"] == "client-bound"
    assert metadata["resource_server_id"] == server.resource_server_id
    assert metadata["resource_server_name"] == "MCP Server"
    assert metadata["resource_uri"] == server.resource_uri
    stored = await service.get_consent(consent.consent_id)
    assert stored is not None and stored.revoked is True


@pytest.mark.asyncio
async def test_user_self_service_list_and_revoke_with_resource_context(
    test_settings, storage
):
    server = await _make_server(test_settings)
    owner = await _make_user(storage, "consent-owner@example.com", user_id="owner-1")
    other = await _make_user(storage, "consent-other@example.com", user_id="other-1")
    service = OAuth2ConsentService(settings=test_settings)
    consent = await service.create_consent(
        user_id=owner.id,
        client_id="client-bound",
        scopes=["mcp:tools"],
        resource_server_id=server.resource_server_id,
        resource_uri=server.resource_uri,
    )
    await service.create_consent(
        user_id=owner.id, client_id="client-legacy", scopes=["read"]
    )

    listed = await oauth_consent_handler.list_my_consents(
        current_user=owner, consent_service=service
    )
    assert len(listed) == 2
    listed_bound = next(item for item in listed if item["client_id"] == "client-bound")
    assert listed_bound["resource_server_name"] == "MCP Server"
    assert listed_bound["resource_uri"] == server.resource_uri

    # Another user cannot revoke the consent.
    with pytest.raises(HTTPException) as exc:
        await oauth_consent_handler.revoke_my_consent(
            consent_id=consent.consent_id,
            current_user=other,
            consent_service=service,
            audit_service=AsyncMock(),
        )
    assert exc.value.status_code == 404

    audit = AsyncMock()
    result = await oauth_consent_handler.revoke_my_consent(
        consent_id=consent.consent_id,
        current_user=owner,
        consent_service=service,
        audit_service=audit,
    )
    assert result["consent_id"] == consent.consent_id
    metadata = audit.log_event.await_args.kwargs["metadata"]
    assert metadata.resource_server_id == server.resource_server_id
    assert metadata.resource_uri == server.resource_uri
    stored = await service.get_consent(consent.consent_id)
    assert stored is not None and stored.revoked is True
