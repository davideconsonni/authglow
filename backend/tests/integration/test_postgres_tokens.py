"""PostgreSQL integration tests for authorization codes and refresh tokens (PG-17)."""

from __future__ import annotations

import os
from datetime import timedelta

import pytest

from authglow.core.datetime import utcnow
from authglow.models.refresh_token import RefreshToken
from authglow.models.token import AuthorizationCode
from authglow.repositories.postgres import db
from authglow.repositories.postgres.oauth_tokens import (
    PostgresAuthorizationCodeRepository,
    PostgresRefreshTokenRepository,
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


class TestPostgresOAuthTokens:
    async def test_authorization_code_jti_and_include_used(self, pg_settings) -> None:
        repo = PostgresAuthorizationCodeRepository(settings=pg_settings)
        code = AuthorizationCode(
            code="code-jti",
            client_id="client-1",
            user_id="user-1",
            redirect_uri="https://rp.example.com/cb",
            scope="openid",
            expires_at=utcnow() + timedelta(minutes=5),
            amr=["pwd"],
            requested_claims={"userinfo": {"email": None}},
        )
        await repo.create(code)
        await repo.set_access_token_jti("code-jti", "jti-1")
        assert await repo.mark_used("code-jti") is True
        used = await repo.get_by_code("code-jti", include_used=True)
        assert used is not None and used.used is True
        assert used.issued_access_token_jti == "jti-1"
        assert used.amr == ["pwd"]
        assert used.requested_claims == {"userinfo": {"email": None}}
        assert await repo.get_by_code("code-jti") is None

    async def test_refresh_token_active_filter_and_revoke_by_client(self, pg_settings) -> None:
        repo = PostgresRefreshTokenRepository(settings=pg_settings)

        def _token(tid: str, user: str, client: str) -> RefreshToken:
            return RefreshToken(
                token_id=tid,
                token_lookup=f"lookup-{tid}",
                token_hash=FAKE_HASH,
                user_id=user,
                client_id=client,
                scopes=["offline_access"],
                expires_at=utcnow() + timedelta(days=1),
            )

        await repo.create(_token("t1", "u1", "c1"))
        await repo.create(_token("t2", "u1", "c2"))
        await repo.create(_token("t3", "u2", "c1"))

        assert {t.token_id for t in await repo.list_active(user_id="u1")} == {"t1", "t2"}
        assert await repo.revoke_user_tokens("u1", client_id="c1") == 1
        active_u1 = await repo.list_active(user_id="u1")
        assert [t.token_id for t in active_u1] == ["t2"]
        assert await repo.revoke_user_tokens("u1", client_id="c1") == 0
        page, total = await repo.list_all(user_id="u1", active_only=True, limit=10)
        assert total == 1 and [t.token_id for t in page] == ["t2"]
