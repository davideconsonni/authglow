"""PostgreSQL RBAC integration tests (PG-13).

Skipped unless ``AUTHGLOW_TEST_DATABASE_URL`` points at a disposable Postgres
server/database (each test gets its own temporary database).
"""

from __future__ import annotations

import os
from datetime import timedelta

import pytest

from authglow.core.datetime import utcnow
from authglow.models.rbac import ADMIN_ROLE_NAME, Role, UserRole
from authglow.repositories.exceptions import EntityAlreadyExistsError
from authglow.repositories.postgres import db
from authglow.repositories.postgres.rbac import (
    PostgresPermissionRepository,
    PostgresRoleRepository,
    PostgresUserRoleRepository,
)
from authglow.services.rbac import RBACService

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


class TestPostgresRBAC:
    async def test_service_initializes_defaults_and_assigns_role(self, pg_settings) -> None:
        service = RBACService(
            permission_repository=PostgresPermissionRepository(settings=pg_settings),
            role_repository=PostgresRoleRepository(settings=pg_settings),
            user_role_repository=PostgresUserRoleRepository(settings=pg_settings),
        )
        await service.initialize_defaults()

        admin_role = await service.get_role_by_name(ADMIN_ROLE_NAME)
        assert admin_role is not None
        assert admin_role.is_system is True
        permissions = await service.list_permissions()
        assert len(permissions) > 0
        assert [p.name for p in permissions] == sorted(p.name for p in permissions)

        assert await service.assign_role_to_user_idempotent(
            "rbac-user-1", admin_role.role_id, "admin-1"
        )
        assert await service.assign_role_to_user_idempotent(
            "rbac-user-1", admin_role.role_id, "admin-1"
        ) is False
        roles = await service.get_user_roles("rbac-user-1")
        assert [ur.role_id for ur in roles] == [admin_role.role_id]
        holders = await service.list_role_holders(admin_role.role_id)
        assert holders == ["rbac-user-1"]

    async def test_expired_assignment_auto_deleted_on_read(self, pg_settings) -> None:
        user_roles = PostgresUserRoleRepository(settings=pg_settings)
        active = UserRole(
            user_id="rbac-user-2",
            role_id="role-active",
            assigned_by="admin-1",
            expires_at=utcnow() + timedelta(days=1),
        )
        expired = UserRole(
            user_id="rbac-user-2",
            role_id="role-expired",
            assigned_by="admin-1",
            expires_at=utcnow() - timedelta(days=1),
        )
        await user_roles.assign(active)
        await user_roles.assign(expired)

        listed = await user_roles.list_for_user("rbac-user-2")
        assert [a.role_id for a in listed] == ["role-active"]
        assert await user_roles.get_by_id(expired.assignment_id) is None
        assert await user_roles.find_assignment("rbac-user-2", "role-expired") is None
        assert await user_roles.find_assignment("rbac-user-2", "role-active") is not None

    async def test_duplicate_role_name_and_pair_raise(self, pg_settings) -> None:
        roles = PostgresRoleRepository(settings=pg_settings)
        user_roles = PostgresUserRoleRepository(settings=pg_settings)
        await roles.create(Role(role_id="role-dup-a", name="duplicate-role"))
        with pytest.raises(EntityAlreadyExistsError):
            await roles.create(Role(role_id="role-dup-b", name="duplicate-role"))

        await user_roles.assign(
            UserRole(
                assignment_id="assign-a",
                user_id="rbac-user-3",
                role_id="duplicate-role",
                assigned_by="admin-1",
            )
        )
        with pytest.raises(EntityAlreadyExistsError):
            await user_roles.assign(
                UserRole(
                    assignment_id="assign-b",
                    user_id="rbac-user-3",
                    role_id="duplicate-role",
                    assigned_by="admin-1",
                )
            )
