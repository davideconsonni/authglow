"""PostgreSQL identity atomicity tests (PG-12).

Verifies that the Unit of Work seam (PG-02) gives real cross-repository
atomicity on Postgres for ``UserService.create_user`` / ``update_email`` /
``delete_user``: a failure in the second repository rolls back the first one
(this is impossible on the pass-through File backend).

Skipped unless ``AUTHGLOW_TEST_DATABASE_URL`` points at a disposable Postgres
server/database (each test gets its own temporary database).
"""

from __future__ import annotations

import os
from typing import Any, Optional

import pytest

from authglow.models.user import User
from authglow.repositories.exceptions import EntityAlreadyExistsError
from authglow.repositories.postgres import db
from authglow.repositories.postgres.email_index import PostgresEmailIndexRepository
from authglow.repositories.postgres.federated_identity import (
    PostgresFederatedIdentityRepository,
)
from authglow.repositories.postgres.user import PostgresUserRepository
from authglow.services.user import UserService

TEST_DATABASE_URL = os.environ.get("AUTHGLOW_TEST_DATABASE_URL", "")

pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL,
    reason="AUTHGLOW_TEST_DATABASE_URL not set (needs a disposable PostgreSQL server)",
)

FAKE_HASH = "$2b$04$placeholder.not.a.real.hash"


def _make_user(user_id: str, email: str) -> User:
    return User(
        id=user_id,
        email=email,
        hashed_password=FAKE_HASH,
        is_active=True,
        scopes=["read"],
        first_name="Atomic",
        last_name="Test",
    )


class _FailingEmailIndex:
    """Email index whose ``insert`` fails after the user row was written."""

    def __init__(self, inner: PostgresEmailIndexRepository) -> None:
        self.inner = inner
        self.fail_insert = True

    async def lookup(self, email: str) -> Optional[str]:
        return await self.inner.lookup(email)

    async def insert(self, email: str, user_id: str) -> None:
        if self.fail_insert:
            raise RuntimeError("email index insert failed")
        await self.inner.insert(email, user_id)

    async def remove(self, email: str) -> None:
        await self.inner.remove(email)

    async def all(self) -> dict[str, str]:
        return await self.inner.all()


class _FailingUserRepo:
    """User repo whose ``delete`` fails after the email index row was removed."""

    def __init__(self, inner: PostgresUserRepository) -> None:
        self.inner = inner

    async def get_by_id(self, user_id: str) -> Optional[User]:
        return await self.inner.get_by_id(user_id)

    async def delete(self, user_id: str) -> bool:
        raise RuntimeError("user delete failed")

    def __getattr__(self, name: str) -> Any:
        return getattr(self.inner, name)


@pytest.fixture
async def pg_context(postgres_migrated_database_url: str, test_settings):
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


def _service(
    settings: Any,
    *,
    user_repo: Any,
    email_repo: Any,
    fed_repo: Any,
) -> UserService:
    service = UserService(
        user_repository=user_repo,
        email_index_repository=email_repo,
        federated_identity_repository=fed_repo,
    )
    # @transactional reads self.settings; point it at the Postgres settings.
    service.settings = settings
    return service


class TestCreateUserAtomicity:
    async def test_create_user_rolls_back_when_email_index_fails(self, pg_context) -> None:
        settings = pg_context
        user_repo = PostgresUserRepository(settings=settings)
        real_email = PostgresEmailIndexRepository(settings=settings)
        failing_email = _FailingEmailIndex(real_email)
        fed_repo = PostgresFederatedIdentityRepository(settings=settings)
        service = _service(
            settings, user_repo=user_repo, email_repo=failing_email, fed_repo=fed_repo
        )

        user = _make_user("u-atomic-create", "atomic-create@example.com")
        with pytest.raises(RuntimeError, match="email index insert failed"):
            await service.create_user(user)

        assert await user_repo.get_by_id(user.id) is None
        assert await user_repo.exists_by_email(user.email) is False
        assert await real_email.lookup(user.email) is None


class TestUpdateEmailAtomicity:
    async def test_update_email_rolls_back_user_and_index_on_failure(self, pg_context) -> None:
        settings = pg_context
        user_repo = PostgresUserRepository(settings=settings)
        real_email = PostgresEmailIndexRepository(settings=settings)
        fed_repo = PostgresFederatedIdentityRepository(settings=settings)
        setup_service = _service(
            settings, user_repo=user_repo, email_repo=real_email, fed_repo=fed_repo
        )
        user = _make_user("u-atomic-email", "old-atomic@example.com")
        await setup_service.create_user(user)

        failing_email = _FailingEmailIndex(real_email)
        failing_email.fail_insert = True
        service = _service(
            settings, user_repo=user_repo, email_repo=failing_email, fed_repo=fed_repo
        )
        with pytest.raises(RuntimeError, match="email index insert failed"):
            await service.update_email(user.id, "new-atomic@example.com")

        # Both the user row and the email index row were rolled back.
        fetched = await user_repo.get_by_id(user.id)
        assert fetched is not None
        assert fetched.email == "old-atomic@example.com"
        assert await user_repo.get_by_email("old-atomic@example.com") is not None
        assert await user_repo.get_by_email("new-atomic@example.com") is None
        assert await real_email.lookup("old-atomic@example.com") == user.id
        assert await real_email.lookup("new-atomic@example.com") is None


class TestDeleteUserAtomicity:
    async def test_delete_user_rolls_back_when_user_delete_fails(self, pg_context) -> None:
        settings = pg_context
        user_repo = PostgresUserRepository(settings=settings)
        real_email = PostgresEmailIndexRepository(settings=settings)
        fed_repo = PostgresFederatedIdentityRepository(settings=settings)
        setup_service = _service(
            settings, user_repo=user_repo, email_repo=real_email, fed_repo=fed_repo
        )
        user = _make_user("u-atomic-delete", "atomic-delete@example.com")
        await setup_service.create_user(user)

        failing_user_repo = _FailingUserRepo(user_repo)
        service = _service(
            settings,
            user_repo=failing_user_repo,
            email_repo=real_email,
            fed_repo=fed_repo,
        )
        with pytest.raises(RuntimeError, match="user delete failed"):
            await service.delete_user(user.id)

        # The email index removal was rolled back together with the user delete.
        assert await user_repo.get_by_id(user.id) is not None
        assert await user_repo.get_by_email("atomic-delete@example.com") is not None
        assert await real_email.lookup("atomic-delete@example.com") == user.id


class TestPostgresIdentityStorage:
    async def test_pii_encrypted_and_email_lookup_is_hmac(self, pg_context) -> None:
        from sqlalchemy import select

        from authglow.core.crypto import email_lookup_key
        from authglow.repositories.postgres.models import users

        repo = PostgresUserRepository(settings=pg_context)
        user = _make_user("u-encrypted", "encrypted@example.com")
        await repo.create(user)

        async with db.get_engine().connect() as connection:
            row = (
                await connection.execute(select(users).where(users.c.id == user.id))
            ).mappings().one()
        assert row["email"].startswith("ag1:")
        assert "encrypted@example.com" not in row["email"]
        assert row["first_name"].startswith("ag1:")
        assert row["email_lookup"] == email_lookup_key(
            pg_context.secret_key, "encrypted@example.com"
        )
        # Lookup is case-insensitive through the HMAC email_lookup column.
        assert await repo.get_by_email("ENCRYPTED@EXAMPLE.COM") is not None

    async def test_duplicate_email_or_id_raises_entity_already_exists(self, pg_context) -> None:
        repo = PostgresUserRepository(settings=pg_context)
        await repo.create(_make_user("u-dup-1", "dup@example.com"))

        with pytest.raises(EntityAlreadyExistsError):
            await repo.create(_make_user("u-dup-2", "dup@example.com"))
        with pytest.raises(EntityAlreadyExistsError):
            await repo.create(_make_user("u-dup-1", "other@example.com"))
