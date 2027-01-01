"""Integration tests for Resource Server client grants and bound introspection.

Covers issue #144: the §2.7 three-state grant model, §3.8 live-policy
introspection matrix, client_credentials policy applicability and RFC 7009
ownership for resource-bound tokens.
"""

from __future__ import annotations

import asyncio
import secrets
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from authglow.api import oauth2_advanced as advanced_mod
from authglow.api.oauth_errors import register_oauth2_error_handler
from authglow.core.datetime import utcnow
from authglow.models.oauth_client import OAuth2Client
from authglow.models.resource_server import ResourceServerClientGrantCreate, ResourceServerCreate
from authglow.models.user import User
from authglow.repositories.file.oauth_client import FileOAuth2ClientRepository
from authglow.services.auth.token_blacklist import (
    _reset_token_blacklist,
    token_blacklist,
)
from authglow.services.oauth_client import OAuth2ClientStorage
from authglow.services.oauth_consent import OAuth2ConsentService
from authglow.services.resource_server import ResourceServerService

PASSWORD = secrets.token_urlsafe(32)
RESOURCE_URI = "https://mcp.example.com/mcp"
OTHER_RESOURCE_URI = "https://other.example.com/mcp"
LINKED_CLIENT = "rs-introspect-client"
TOKEN_CLIENT = "mcp-client"
OTHER_CLIENT = "other-caller"


def _create_client(test_settings, client_id: str, **overrides) -> OAuth2Client:
    from authglow.core.cache import _reset_cache_registry

    _reset_cache_registry()
    repo = FileOAuth2ClientRepository(settings=test_settings)
    defaults = dict(
        client_id=client_id,
        client_secret="placeholder",
        client_name=f"Client {client_id}",
        redirect_uris=["https://client.example.com/cb"],
        allowed_scopes=["read"],
        grant_types=["authorization_code", "refresh_token", "client_credentials"],
        is_confidential=True,
        require_pkce=True,
        require_consent=True,
        token_endpoint_auth_method="client_secret_post",
        dpop_bound=False,
    )
    defaults.update(overrides)
    client = OAuth2Client(**defaults)
    asyncio.run(repo.create(client))
    return client


def _make_user(storage, user_id: str = "user-1") -> User:
    user = User(
        id=user_id,
        email=f"{user_id}-{secrets.token_hex(4)}@example.com",
        hashed_password=PASSWORD,
        is_active=True,
        email_verified=True,
        scopes=["read"],
    )
    asyncio.run(storage.create_user(user))
    return user


def _mint_bound_token(
    jwt_service,
    *,
    sub: str,
    client_id: str,
    resource_uri: str = RESOURCE_URI,
    scopes: list[str] | None = None,
    typ: str | None = "at+jwt",
    cnf: dict | None = None,
    email: str = "user@example.com",
    include_email: bool = False,
) -> str:
    return jwt_service.create_access_token(
        user_id=sub,
        email=email,
        scopes=scopes or ["mcp:tools"],
        audience=resource_uri,
        azp=client_id,
        cnf=cnf,
        typ=typ,
        client_id=client_id,
        include_email=include_email,
        expires_delta=timedelta(minutes=15),
    )


@pytest.fixture
def introspection_env(test_settings, storage, jwt_service):
    from authglow.core.cache import _reset_cache_registry

    _reset_cache_registry()
    _reset_token_blacklist()
    clients_repo = FileOAuth2ClientRepository(settings=test_settings)
    linked = _create_client(
        test_settings,
        LINKED_CLIENT,
        token_endpoint_auth_method="client_secret_post",
    )
    token_client = _create_client(test_settings, TOKEN_CLIENT)
    other = _create_client(test_settings, OTHER_CLIENT)
    assert linked.client_id and token_client.client_id and other.client_id

    service = ResourceServerService(settings=test_settings)
    server = asyncio.run(
        service.create_server(
            ResourceServerCreate(
                name="MCP Example",
                resource_uri=RESOURCE_URI,
                kind="mcp_server",
                client_access_policy="any_client",
                allowed_scopes=[
                    {"name": "mcp:tools", "description": "Call tools"},
                    {"name": "files:read", "description": "Read files"},
                ],
                introspection_client_id=LINKED_CLIENT,
            ),
            actor_id="admin-1",
        )
    )
    grant, _action = asyncio.run(
        service.create_or_update_grant(
            server.resource_server_id,
            ResourceServerClientGrantCreate(
                client_id=TOKEN_CLIENT,
                scopes=["mcp:tools"],
                allow_user_delegation=True,
                allow_client_credentials=True,
            ),
            actor_id="admin-1",
        )
    )
    user = _make_user(storage)
    asyncio.run(
        OAuth2ConsentService(settings=test_settings).create_consent(
            user_id=user.id,
            client_id=TOKEN_CLIENT,
            scopes=["mcp:tools"],
            resource_server_id=server.resource_server_id,
            resource_uri=RESOURCE_URI,
        )
    )

    mock_audit = MagicMock()
    mock_audit.log_event = AsyncMock()

    fake_oauth2 = SimpleNamespace(
        verify_client=AsyncMock(return_value=True),
        client_storage=MagicMock(),
    )
    mock_rt = MagicMock()
    mock_rt.get_refresh_token = AsyncMock(return_value=None)

    app = FastAPI()
    register_oauth2_error_handler(app)
    app.include_router(advanced_mod.router)
    app.dependency_overrides[advanced_mod.get_jwt_service] = lambda: jwt_service
    app.dependency_overrides[advanced_mod.get_oauth2_service] = lambda: fake_oauth2
    app.dependency_overrides[advanced_mod.get_refresh_token_service] = lambda: mock_rt
    app.dependency_overrides[advanced_mod.get_audit_service] = lambda: mock_audit
    app.dependency_overrides[advanced_mod.get_settings_dep] = lambda: test_settings
    app.dependency_overrides[advanced_mod.get_user_storage] = lambda: storage
    test_client = TestClient(app)

    def _introspect(
        token: str,
        *,
        caller: str = LINKED_CLIENT,
        hint: str = "access_token",
    ) -> dict:
        response = test_client.post(
            "/oauth2/introspect",
            data={"token": token, "token_type_hint": hint},
            auth=(caller, "secret"),
        )
        assert response.status_code == 200, response.text
        return response.json()

    def _mint_user_token(**kwargs) -> str:
        defaults = dict(sub=user.id, client_id=TOKEN_CLIENT)
        defaults.update(kwargs)
        return _mint_bound_token(jwt_service, **defaults)

    def _mint_m2m_token(**kwargs) -> str:
        defaults = dict(sub=TOKEN_CLIENT, client_id=TOKEN_CLIENT)
        defaults.update(kwargs)
        return _mint_bound_token(jwt_service, **defaults)

    yield SimpleNamespace(
        service=service,
        server=server,
        grant=grant,
        user=user,
        client=token_client,
        storage=storage,
        jwt_service=jwt_service,
        settings=test_settings,
        audit=mock_audit,
        app=test_client,
        introspect=_introspect,
        mint_user=_mint_user_token,
        mint_m2m=_mint_m2m_token,
        refresh_get=mock_rt.get_refresh_token,
        clients_repo=clients_repo,
    )


class TestBoundIntrospectionLivePolicy:
    def test_active_user_and_m2m_tokens_and_response_contract(self, introspection_env):
        env = introspection_env
        user_token = env.mint_user()
        body = env.introspect(user_token)
        assert body["active"] is True
        assert body["scope"] == "mcp:tools"
        assert body["client_id"] == TOKEN_CLIENT
        assert body["token_type"] == "Bearer"
        assert body["aud"] == RESOURCE_URI
        assert body["sub"] == env.user.id
        assert body["iss"] == env.settings.issuer
        assert body["jti"]
        assert isinstance(body["exp"], int) and isinstance(body["iat"], int)
        # Bound introspection omits PII (decision §13.3).
        assert "email" not in body and "username" not in body

        m2m_token = env.mint_m2m()
        m2m = env.introspect(m2m_token)
        assert m2m["active"] is True
        assert m2m["sub"] == TOKEN_CLIENT
        assert m2m["client_id"] == TOKEN_CLIENT
        assert m2m["token_type"] == "Bearer"
        assert "email" not in m2m and "username" not in m2m

    def test_unlinked_caller_wrong_typ_cnf_and_audience_are_inactive(self, introspection_env):
        env = introspection_env
        token = env.mint_user()
        assert env.introspect(token, caller=OTHER_CLIENT) == {"active": False}

        no_typ = env.mint_user(typ=None)
        assert env.introspect(no_typ) == {"active": False}
        jwt_typ = env.mint_user(typ="JWT")
        assert env.introspect(jwt_typ) == {"active": False}

        with_cnf = env.mint_user(cnf={"jkt": "thumbprint"})
        assert env.introspect(with_cnf) == {"active": False}

        # Bound token for a different resource never matches this server.
        other_aud = env.mint_user(resource_uri=OTHER_RESOURCE_URI)
        assert env.introspect(other_aud) == {"active": False}

    def test_grant_revocation_tombstone_and_explicit_regrant(self, introspection_env):
        env = introspection_env
        token = env.mint_user()
        assert env.introspect(token)["active"] is True

        asyncio.run(
            env.service.revoke_grant(
                env.server.resource_server_id,
                TOKEN_CLIENT,
                actor_id="admin-1",
                reason="abuse",
            )
        )
        # Revoked tombstone denies with no any_client fallback.
        assert env.introspect(token) == {"active": False}
        m2m = env.mint_m2m()
        assert env.introspect(m2m) == {"active": False}

        # Explicit re-grant restores live policy.
        asyncio.run(
            env.service.create_or_update_grant(
                env.server.resource_server_id,
                ResourceServerClientGrantCreate(
                    client_id=TOKEN_CLIENT,
                    scopes=["mcp:tools"],
                    allow_user_delegation=True,
                    allow_client_credentials=True,
                ),
                actor_id="admin-1",
            )
        )
        assert env.introspect(token)["active"] is True

    def test_grant_narrowing_flags_and_scopes(self, introspection_env):
        env = introspection_env
        user_token = env.mint_user()
        m2m_token = env.mint_m2m()
        assert env.introspect(user_token)["active"] is True
        assert env.introspect(m2m_token)["active"] is True

        # Narrow scopes: token scope no longer covered -> inactive, all-or-nothing.
        asyncio.run(
            env.service.create_or_update_grant(
                env.server.resource_server_id,
                ResourceServerClientGrantCreate(
                    client_id=TOKEN_CLIENT,
                    scopes=["files:read"],
                    allow_user_delegation=True,
                    allow_client_credentials=True,
                ),
                actor_id="admin-1",
            )
        )
        assert env.introspect(user_token) == {"active": False}
        assert env.introspect(m2m_token) == {"active": False}

        # Restore scopes, flip user delegation off (user token inactive, M2M live).
        asyncio.run(
            env.service.create_or_update_grant(
                env.server.resource_server_id,
                ResourceServerClientGrantCreate(
                    client_id=TOKEN_CLIENT,
                    scopes=["mcp:tools"],
                    allow_user_delegation=False,
                    allow_client_credentials=True,
                ),
                actor_id="admin-1",
            )
        )
        assert env.introspect(user_token) == {"active": False}
        assert env.introspect(m2m_token)["active"] is True

        # Flip client_credentials off while user delegation on.
        asyncio.run(
            env.service.create_or_update_grant(
                env.server.resource_server_id,
                ResourceServerClientGrantCreate(
                    client_id=TOKEN_CLIENT,
                    scopes=["mcp:tools"],
                    allow_user_delegation=True,
                    allow_client_credentials=False,
                ),
                actor_id="admin-1",
            )
        )
        assert env.introspect(user_token)["active"] is True
        assert env.introspect(m2m_token) == {"active": False}

    def test_policy_disabled_blocks_user_delegated_but_not_m2m(self, introspection_env):
        env = introspection_env
        user_token = env.mint_user()
        m2m_token = env.mint_m2m()
        asyncio.run(
            env.service.update_server(
                env.server.resource_server_id,
                {"client_access_policy": "disabled"},
                actor_id="admin-1",
            )
        )
        assert env.introspect(user_token) == {"active": False}
        assert env.introspect(m2m_token)["active"] is True

        # Resource Server is_active=false blocks M2M too.
        asyncio.run(
            env.service.disable_server(env.server.resource_server_id, actor_id="admin-1")
        )
        assert env.introspect(m2m_token) == {"active": False}
        assert env.introspect(user_token) == {"active": False}

    def test_consent_reduction_and_revocation_invalidate_user_token(self, introspection_env):
        env = introspection_env
        token = env.mint_user()
        assert env.introspect(token)["active"] is True

        consent_service = OAuth2ConsentService(settings=env.settings)
        consents = asyncio.run(consent_service.list_user_consents(env.user.id))
        bound = next(
            consent
            for consent in consents
            if consent.resource_server_id == env.server.resource_server_id
        )
        bound.scopes = ["files:read"]
        asyncio.run(consent_service.repository.update(bound))
        assert env.introspect(token) == {"active": False}

        bound.scopes = ["mcp:tools"]
        bound.revoked = True
        bound.revoked_at = utcnow()
        asyncio.run(consent_service.repository.update(bound))
        assert env.introspect(token) == {"active": False}

    def test_user_and_client_disabled_and_scope_removed(self, introspection_env):
        env = introspection_env
        token = env.mint_user()
        m2m = env.mint_m2m()

        env.user.is_active = False
        asyncio.run(env.storage.update_user(env.user))
        assert env.introspect(token) == {"active": False}
        assert env.introspect(m2m)["active"] is True

        env.client.is_active = False
        asyncio.run(
            OAuth2ClientStorage(settings=env.settings).update_client(env.client)
        )
        assert env.introspect(m2m) == {"active": False}

    def test_scope_removed_from_resource_server_invalidates_token(self, introspection_env):
        env = introspection_env
        token = env.mint_user()
        asyncio.run(
            env.service.update_server(
                env.server.resource_server_id,
                {"allowed_scopes": [{"name": "files:read", "description": "Read files"}]},
                actor_id="admin-1",
            )
        )
        assert env.introspect(token) == {"active": False}

    def test_deleted_resource_server_tombstone_invalidates_token(self, introspection_env):
        env = introspection_env
        token = env.mint_user()
        # Revoke grant and consent so deletion is allowed.
        asyncio.run(
            env.service.revoke_grant(
                env.server.resource_server_id, TOKEN_CLIENT, actor_id="admin-1"
            )
        )
        consent_service = OAuth2ConsentService(settings=env.settings)
        for consent in asyncio.run(consent_service.list_user_consents(env.user.id)):
            if consent.resource_server_id == env.server.resource_server_id:
                asyncio.run(consent_service.revoke_consent(consent.consent_id))
        asyncio.run(
            env.service.delete_server(env.server.resource_server_id, actor_id="admin-1")
        )
        assert env.introspect(token) == {"active": False}

    def test_bound_refresh_token_introspection_is_inactive(self, introspection_env):
        env = introspection_env
        bound_rt = SimpleNamespace(
            token_id="rt-bound-1",
            user_id=env.user.id,
            client_id=TOKEN_CLIENT,
            scopes=["mcp:tools"],
            revoked=False,
            used=False,
            expires_at=utcnow() + timedelta(days=1),
            created_at=utcnow(),
            resource_server_id=env.server.resource_server_id,
            resource_uri=RESOURCE_URI,
        )
        env.refresh_get.return_value = bound_rt
        body = env.introspect("opaque-bound-refresh", hint="refresh_token")
        assert body == {"active": False}
        # Audit carries resource context and no token value.
        meta = env.audit.log_event.await_args.kwargs["metadata"]
        assert meta.resource_server_id == env.server.resource_server_id
        assert meta.resource_uri == RESOURCE_URI
        assert meta.active is False


class TestBoundTokenRevocationOwnership:
    def test_bound_access_token_revoked_by_owning_client_only(self, introspection_env):
        env = introspection_env
        token = env.mint_user()
        token_data = asyncio.run(env.jwt_service.decode_token(token))
        assert token_data is not None and token_data.jti

        # Foreign caller / resource server cannot revoke it.
        foreign = env.app.post(
            "/oauth2/revoke",
            data={"token": token, "token_type_hint": "access_token"},
            auth=(LINKED_CLIENT, "secret"),
        )
        assert foreign.status_code == 200
        assert not asyncio.run(token_blacklist().is_revoked(token_data.jti))
        assert env.introspect(token)["active"] is True

        # Owning OAuth client (client_id claim) can revoke it.
        owned = env.app.post(
            "/oauth2/revoke",
            data={"token": token, "token_type_hint": "access_token"},
            auth=(TOKEN_CLIENT, "secret"),
        )
        assert owned.status_code == 200
        assert asyncio.run(token_blacklist().is_revoked(token_data.jti))
        assert env.introspect(token) == {"active": False}
