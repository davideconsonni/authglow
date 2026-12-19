"""Contract tests: OAuth2 token / request / client repositories."""

from __future__ import annotations

from authglow.repositories.protocols import (
    AuthorizationCodeRepository,
    OAuth2ClientRepository,
    PushedAuthorizationRequestRepository,
    RefreshTokenRepository,
)

from .factories import (
    make_auth_code,
    make_oauth_client,
    make_par,
    make_refresh_token,
)


class TestRefreshTokenRepositoryContract:
    async def test_create_lookup_and_delete(self, backend):
        repo = backend.repo("refresh_token")
        assert isinstance(repo, RefreshTokenRepository)
        token = make_refresh_token("tok-1", "lookup-1")
        await repo.create(token)

        by_lookup = await repo.get_by_lookup("lookup-1")
        assert by_lookup is not None
        assert by_lookup.token_id == "tok-1"
        by_id = await repo.get_by_id("tok-1")
        assert by_id is not None
        assert by_id.token_lookup == "lookup-1"
        assert await repo.get_by_lookup("missing") is None
        assert await repo.get_by_id("missing") is None

        assert await repo.delete("tok-1") is True
        assert await repo.get_by_id("tok-1") is None
        assert await repo.get_by_lookup("lookup-1") is None
        assert await repo.delete("tok-1") is False

    async def test_update_used_removes_from_active(self, backend):
        repo = backend.repo("refresh_token")
        token = make_refresh_token("tok-2", "lookup-2")
        await repo.create(token)
        assert [t.token_id for t in await repo.list_active()] == ["tok-2"]

        token.used = True
        await repo.update(token)
        assert await repo.list_active() == []
        fetched = await repo.get_by_id("tok-2")
        assert fetched is not None
        assert fetched.used is True

    async def test_list_all_pagination_and_filters(self, backend):
        repo = backend.repo("refresh_token")
        await repo.create(make_refresh_token("t-1", "l-1", user_id="u-a"))
        await repo.create(make_refresh_token("t-2", "l-2", user_id="u-b"))
        await repo.create(make_refresh_token("t-3", "l-3", user_id="u-a"))

        page, total = await repo.list_all(limit=2, offset=0)
        assert total == 3
        assert len(page) == 2
        by_user, user_total = await repo.list_all(user_id="u-a")
        assert user_total == 2
        assert {t.token_id for t in by_user} == {"t-1", "t-3"}

    async def test_revoke_user_tokens_and_cleanup(self, backend):
        repo = backend.repo("refresh_token")
        await repo.create(make_refresh_token("t-rev", "l-rev", user_id="u-1"))
        await repo.create(make_refresh_token("t-keep", "l-keep", user_id="u-2"))
        await repo.create(make_refresh_token("t-exp", "l-exp", days=-1))

        revoked = await repo.revoke_user_tokens("u-1")
        assert revoked == 1
        fetched = await repo.get_by_id("t-rev")
        assert fetched is not None and fetched.revoked is True
        # already revoked is not double-counted
        assert await repo.revoke_user_tokens("u-1") == 0

        deleted = await repo.cleanup_expired()
        assert deleted >= 1
        assert await repo.get_by_id("t-exp") is None
        assert await repo.get_by_id("t-keep") is not None


class TestAuthorizationCodeRepositoryContract:
    async def test_create_get_mark_used_delete(self, backend):
        repo = backend.repo("authorization_code")
        assert isinstance(repo, AuthorizationCodeRepository)
        await repo.create(make_auth_code("code-1"))
        loaded = await repo.get_by_code("code-1")
        assert loaded is not None
        assert loaded.client_id == "client-1"

        assert await repo.mark_used("code-1") is True
        assert await repo.mark_used("code-1") is False
        assert await repo.get_by_code("code-1") is None
        assert await repo.mark_used("missing") is False

        await repo.create(make_auth_code("code-del"))
        await repo.delete("code-del")
        assert await repo.get_by_code("code-del") is None

    async def test_expired_code_is_none(self, backend):
        repo = backend.repo("authorization_code")
        await repo.create(make_auth_code("code-exp", minutes=-1))
        assert await repo.get_by_code("code-exp") is None
        assert await repo.mark_used("code-exp") is False


class TestPushedAuthorizationRequestRepositoryContract:
    async def test_mark_used_and_expiry(self, backend):
        repo = backend.repo("pushed_authorization_request")
        assert isinstance(repo, PushedAuthorizationRequestRepository)
        request = make_par("par-1")
        await repo.create(request)
        request_id = request.request_id
        loaded = await repo.get_by_request_id(request_id)
        assert loaded is not None
        assert loaded.client_id == "client-1"

        assert await repo.mark_used(request_id) is True
        assert await repo.mark_used(request_id) is False
        assert await repo.get_by_request_id(request_id) is None

        expired = make_par("par-exp", minutes=-1)
        await repo.create(expired)
        assert await repo.get_by_request_id(expired.request_id) is None

        to_delete = make_par("par-del")
        await repo.create(to_delete)
        await repo.delete(to_delete.request_id)
        assert await repo.get_by_request_id(to_delete.request_id) is None


class TestOAuth2ClientRepositoryContract:
    async def test_crud_list_and_pagination(self, backend):
        repo = backend.repo("oauth2_client")
        assert isinstance(repo, OAuth2ClientRepository)
        await repo.create(make_oauth_client("client-1"))
        await repo.create(make_oauth_client("client-2"))

        fetched = await repo.get_by_id("client-1")
        assert fetched is not None
        assert fetched.client_name == "Contract Client"

        fetched.client_name = "Renamed"
        await repo.update(fetched)
        assert (await repo.get_by_id("client-1")).client_name == "Renamed"

        page = await repo.list(limit=1, offset=0)
        assert len(page) == 1
        all_clients = await repo.list(limit=10, offset=0)
        assert {c.client_id for c in all_clients} == {"client-1", "client-2"}

        assert await repo.delete("client-1") is True
        assert await repo.get_by_id("client-1") is None
        assert await repo.delete("client-1") is False
