"""Contract tests: RBAC / API-key / claim-policy repositories."""

from __future__ import annotations

from authglow.repositories.protocols import (
    APIKeyClaimPolicyRepository,
    APIKeyRepository,
    ClientClaimPolicyRepository,
    PermissionRepository,
    RoleRepository,
    UserRoleRepository,
)

from .factories import (
    make_api_key,
    make_api_key_claim_policy,
    make_claim_policy,
    make_permission,
    make_role,
    make_user_role,
)


class TestRBACRepositoryContracts:
    async def test_permission_crud_and_listing(self, backend):
        repo = backend.repo("permission")
        assert isinstance(repo, PermissionRepository)
        p = make_permission("users.read")
        await repo.create(p)
        permission_id = p.permission_id
        assert (await repo.get_by_id(permission_id)).name == "users.read"
        assert (await repo.get_by_name("users.read")).permission_id == permission_id
        await repo.create(make_permission("roles.read"))
        names = [item.name for item in await repo.list()]
        assert names == ["roles.read", "users.read"]
        assert await repo.delete(permission_id) is True
        assert await repo.get_by_id(permission_id) is None
        assert await repo.delete(permission_id) is False

    async def test_role_crud_update_and_listing(self, backend):
        repo = backend.repo("role")
        assert isinstance(repo, RoleRepository)
        role = make_role("role-1", "admin")
        await repo.create(role)
        await repo.create(make_role("role-2", "viewer"))
        assert (await repo.get_by_id("role-1")).name == "admin"
        assert (await repo.get_by_name("admin")).role_id == "role-1"
        role.permissions = ["users.read"]
        await repo.update(role)
        assert (await repo.get_by_id("role-1")).permissions == ["users.read"]
        assert [r.name for r in await repo.list()] == ["admin", "viewer"]
        assert await repo.delete("role-1") is True
        assert await repo.get_by_id("role-1") is None

    async def test_user_role_assign_list_expiry_remove(self, backend):
        repo = backend.repo("user_role")
        assert isinstance(repo, UserRoleRepository)
        active = make_user_role("user-1", "role-1", days=7)
        expired = make_user_role("user-1", "role-2", days=-1)
        await repo.assign(active)
        await repo.assign(expired)

        fetched = await repo.get_by_id(active.assignment_id)
        assert fetched is not None
        assert fetched.role_id == "role-1"
        found = await repo.find_assignment("user-1", "role-1")
        assert found is not None
        assert found.assignment_id == active.assignment_id
        assert await repo.find_assignment("user-1", "role-2") is None

        listed = await repo.list_for_user("user-1")
        assert [a.role_id for a in listed] == ["role-1"]
        assert await repo.remove(active.assignment_id) is True
        assert await repo.remove(active.assignment_id) is False
        assert await repo.list_for_user("user-1") == []


class TestAPIKeyRepositoryContract:
    async def test_crud_prefix_and_lists(self, backend):
        repo = backend.repo("api_key")
        assert isinstance(repo, APIKeyRepository)
        key_a = make_api_key("k-a", "ak_pair12345", user_id="u-a")
        key_b = make_api_key("k-b", "ak_pair12345", user_id="u-b")
        key_c = make_api_key("k-c", "ak_other1234", user_id="u-a")
        for key in (key_a, key_b, key_c):
            await repo.create(key)

        assert (await repo.get_by_id("k-a")).name == "Key k-a"
        assert {k.key_id for k in await repo.get_by_prefix("ak_pair12345")} == {
            "k-a",
            "k-b",
        }
        assert await repo.get_by_prefix("ak_nope12345") == []
        assert {k.key_id for k in await repo.list_for_user("u-a")} == {"k-a", "k-c"}
        page = await repo.list_all(limit=2, offset=0)
        assert len(page) == 2
        active_only = await repo.list_all(limit=10, offset=0, active_only=True)
        assert len(active_only) == 3

    async def test_update_moves_prefix_on_rotation(self, backend):
        repo = backend.repo("api_key")
        key = make_api_key("k-rot", "ak_old123456")
        await repo.create(key)
        key.key_prefix = "ak_new123456"
        await repo.update(key)
        assert await repo.get_by_prefix("ak_old123456") == []
        assert [k.key_id for k in await repo.get_by_prefix("ak_new123456")] == ["k-rot"]

    async def test_delete_removes_prefix_entry(self, backend):
        repo = backend.repo("api_key")
        key = make_api_key("k-del", "ak_del123456")
        await repo.create(key)
        assert await repo.delete("k-del") is True
        assert await repo.get_by_prefix("ak_del123456") == []
        assert await repo.delete("k-del") is False

    async def test_cleanup_expired_deletes_expired_inactive_only(self, backend):
        repo = backend.repo("api_key")
        exp_inactive = make_api_key("k-ei", "ak_ei1234567", active=False, expired=True)
        exp_active = make_api_key("k-ea", "ak_ea1234567", active=True, expired=True)
        healthy = make_api_key("k-ok", "ak_ok1234567", active=True)
        for key in (exp_inactive, exp_active, healthy):
            await repo.create(key)
        deleted = await repo.cleanup_expired()
        assert deleted == 1
        assert await repo.get_by_id("k-ei") is None
        assert await repo.get_by_id("k-ea") is not None
        assert await repo.get_by_id("k-ok") is not None


class TestClaimPolicyRepositoryContracts:
    async def test_client_claim_policy_save_get_delete(self, backend):
        repo = backend.repo("claim_policy")
        assert isinstance(repo, ClientClaimPolicyRepository)
        assert await repo.get_by_client("client-1") is None
        await repo.save(make_claim_policy("client-1"))
        loaded = await repo.get_by_client("client-1")
        assert loaded is not None
        assert loaded.client_id == "client-1"
        assert await repo.delete("client-1") is True
        assert await repo.get_by_client("client-1") is None
        assert await repo.delete("client-1") is False

    async def test_api_key_claim_policy_save_get_delete(self, backend):
        repo = backend.repo("api_key_claim_policy")
        assert isinstance(repo, APIKeyClaimPolicyRepository)
        assert await repo.get_by_api_key("key-1") is None
        await repo.save(make_api_key_claim_policy("key-1"))
        loaded = await repo.get_by_api_key("key-1")
        assert loaded is not None
        assert loaded.api_key_id == "key-1"
        assert await repo.delete("key-1") is True
        assert await repo.get_by_api_key("key-1") is None
        assert await repo.delete("key-1") is False
