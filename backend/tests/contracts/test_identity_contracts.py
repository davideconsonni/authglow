"""Contract tests: identity / user repositories."""

from __future__ import annotations

import pytest

from authglow.core.crypto import hash_index_key
from authglow.repositories.exceptions import EntityAlreadyExistsError, EntityNotFoundError
from authglow.repositories.protocols import (
    EmailIndexRepository,
    FederatedIdentityRepository,
    FederationProviderRepository,
    UserPreferencesRepository,
    UserRepository,
)

from .factories import (
    make_idp,
    make_preferences,
    make_user,
)


class TestUserRepositoryContract:
    async def test_roundtrip_and_lookup(self, backend):
        repo = backend.repo("user")
        assert isinstance(repo, UserRepository)
        user = make_user("u-1", "u1@example.com")
        await repo.create(user)

        fetched = await repo.get_by_id("u-1")
        assert fetched is not None
        assert fetched.email == "u1@example.com"
        assert (await repo.get_by_email("u1@example.com")) is not None
        assert await repo.exists_by_email("u1@example.com") is True
        assert await repo.get_by_email("missing@example.com") is None
        assert await repo.exists_by_email("missing@example.com") is False

    async def test_update_and_delete(self, backend):
        repo = backend.repo("user")
        user = make_user("u-2", "old@example.com")
        await repo.create(user)
        user.email = "new@example.com"
        user.first_name = "Updated"
        await repo.update(user)

        fetched = await repo.get_by_id("u-2")
        assert fetched is not None
        assert fetched.email == "new@example.com"
        assert fetched.first_name == "Updated"
        assert await repo.get_by_email("old@example.com") is None
        assert (await repo.get_by_email("new@example.com")) is not None

        assert await repo.delete("u-2") is True
        assert await repo.get_by_id("u-2") is None
        assert await repo.get_by_email("new@example.com") is None
        assert await repo.delete("u-2") is False

    async def test_update_missing_raises(self, backend):
        repo = backend.repo("user")
        with pytest.raises(EntityNotFoundError):
            await repo.update(make_user("ghost", "ghost@example.com"))

    async def test_count_list_and_stats(self, backend):
        repo = backend.repo("user")
        await repo.create(make_user("a-1", "alpha@example.com", active=True))
        await repo.create(make_user("a-2", "beta@example.com", active=False))
        await repo.create(make_user("a-3", "gamma@example.com", active=True))

        assert await repo.count() == 3
        page, total = await repo.list(limit=2, offset=0)
        assert total == 3
        assert len(page) == 2

        active, active_total = await repo.list(is_active=True)
        assert active_total == 2
        assert all(u.is_active for u in active)

        searched, search_total = await repo.list(search="beta")
        assert search_total == 1
        assert searched[0].email == "beta@example.com"

        stats = await repo.get_stats()
        assert stats["total"] == 3
        assert stats["active"] == 2

    async def test_login_tracking_contract(self, backend):
        repo = backend.repo("user")
        user = make_user("u-login", "login@example.com")
        await repo.create(user)
        await repo.update_last_login("u-login")
        fetched = await repo.get_by_id("u-login")
        assert fetched is not None
        assert fetched.last_login is not None

        locked_after = await repo.record_failed_login(
            "u-login", max_attempts=3, lockout_duration_minutes=15
        )
        assert locked_after is None  # first attempt doesn't lock
        await repo.record_failed_login("u-login", max_attempts=3)
        locked_until = await repo.record_failed_login("u-login", max_attempts=3)
        assert locked_until is not None
        assert await repo.is_account_locked("u-login") is True
        await repo.reset_failed_login_attempts("u-login")
        assert await repo.is_account_locked("u-login") is False

    async def test_set_password(self, backend):
        repo = backend.repo("user")
        await repo.create(make_user("u-pw", "pw@example.com"))
        updated = await repo.set_password("u-pw", "new-hash", require_change=True)
        assert updated is not None
        assert updated.hashed_password == "new-hash"
        assert updated.password_expired is True
        assert await repo.set_password("ghost", "x") is None


class TestEmailIndexRepositoryContract:
    async def test_insert_lookup_remove_all(self, backend):
        repo = backend.repo("email_index")
        assert isinstance(repo, EmailIndexRepository)
        await repo.insert("alice@example.com", "user-1")
        await repo.insert("bob@example.com", "user-2")
        assert await repo.lookup("alice@example.com") == "user-1"
        assert (await repo.all()) == {
            hash_index_key("alice@example.com"): "user-1",
            hash_index_key("bob@example.com"): "user-2",
        }
        await repo.remove("alice@example.com")
        assert await repo.lookup("alice@example.com") is None
        await repo.remove("missing@example.com")


class TestFederatedIdentityRepositoryContract:
    async def test_link_lookup_unlink(self, backend):
        repo = backend.repo("federated_identity")
        assert isinstance(repo, FederatedIdentityRepository)
        await repo.link("user-1", "google", "ext-1")
        assert await repo.lookup("google", "ext-1") == "user-1"
        await repo.link("user-2", "google", "ext-2")
        with pytest.raises(EntityAlreadyExistsError):
            await repo.link("user-3", "google", "ext-1")
        await repo.unlink("google", "ext-1")
        assert await repo.lookup("google", "ext-1") is None


class TestUserPreferencesRepositoryContract:
    async def test_save_get_delete(self, backend):
        repo = backend.repo("user_preferences")
        assert isinstance(repo, UserPreferencesRepository)
        prefs = make_preferences("u-prefs", theme="light")
        await repo.save(prefs)
        loaded = await repo.get("u-prefs")
        assert loaded is not None
        assert loaded.theme == "light"
        assert await repo.get("missing") is None
        await repo.delete("u-prefs")
        assert await repo.get("u-prefs") is None


class TestFederationProviderRepositoryContract:
    async def test_crud_and_list(self, backend):
        repo = backend.repo("federation_provider")
        assert isinstance(repo, FederationProviderRepository)
        provider = make_idp()
        await repo.create(provider)
        provider_id = provider.id
        loaded = await repo.get_by_id(provider_id)
        assert loaded is not None
        assert loaded.label == "Contract IdP"

        updated = await repo.update(provider_id, {"label": "Renamed"})
        assert updated is not None
        assert updated.label == "Renamed"

        all_providers = await repo.list()
        assert any(p.id == provider_id for p in all_providers)
        assert await repo.delete(provider_id) is True
        assert await repo.get_by_id(provider_id) is None
        assert await repo.delete(provider_id) is False
