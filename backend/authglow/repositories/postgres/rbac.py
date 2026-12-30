"""PostgreSQL repositories for RBAC entities (PG-13).

Tables: ``permissions`` (unique name), ``roles`` (unique name, JSONB
permissions list, ``is_system`` flag) and ``user_roles`` (unique
``(user_id, role_id)`` assignment with optional UTC ``expires_at``).
Expired assignments are auto-deleted on read (``list_for_user``,
``find_assignment`` and the service-facing ``list_all``), mirroring the File
repository behaviour so the service can treat returned assignments as active.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Dict, List, Optional

from sqlalchemy import and_, delete, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError

from authglow.core.datetime import utcnow
from authglow.models.rbac import Permission, Role, UserRole
from authglow.repositories.exceptions import EntityAlreadyExistsError
from authglow.repositories.postgres.base import PostgresRepository, session_scope
from authglow.repositories.postgres.models import (
    permissions_table,
    roles_table,
    user_roles_table,
)
from authglow.repositories.protocols import (
    PermissionRepository,
    RoleRepository,
    UserRoleRepository,
)

if TYPE_CHECKING:
    from authglow.core.config import Settings


def _permission_from_row(row: Any) -> Permission:
    return Permission(
        permission_id=row["permission_id"],
        name=row["name"],
        description=row["description"],
        resource=row["resource"],
        action=row["action"],
        created_at=row["created_at"],
    )


def _role_from_row(row: Any) -> Role:
    return Role(
        role_id=row["role_id"],
        name=row["name"],
        description=row["description"],
        permissions=list(row["permissions"] or []),
        is_system=bool(row["is_system"]),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _user_role_from_row(row: Any) -> UserRole:
    return UserRole(
        assignment_id=row["assignment_id"],
        user_id=row["user_id"],
        role_id=row["role_id"],
        assigned_by=row["assigned_by"],
        assigned_at=row["assigned_at"],
        expires_at=row["expires_at"],
    )


class PostgresPermissionRepository(PostgresRepository, PermissionRepository):
    """SQL implementation of :class:`PermissionRepository`."""

    def __init__(self, settings: Optional["Settings"] = None) -> None:
        super().__init__(settings=settings)

    async def create(self, permission: Permission) -> None:
        async with session_scope() as session:
            try:
                await session.execute(
                    pg_insert(permissions_table).values(
                        permission_id=permission.permission_id,
                        name=permission.name,
                        description=permission.description,
                        resource=permission.resource,
                        action=permission.action,
                        created_at=permission.created_at,
                    )
                )
            except IntegrityError as exc:
                raise EntityAlreadyExistsError("permission", permission.name) from exc

    async def get_by_id(self, permission_id: str) -> Optional[Permission]:
        async with session_scope() as session:
            row = (
                (
                    await session.execute(
                        select(permissions_table).where(
                            permissions_table.c.permission_id == permission_id
                        )
                    )
                )
                .mappings()
                .first()
            )
        return _permission_from_row(row) if row is not None else None

    async def get_by_name(self, name: str) -> Optional[Permission]:
        async with session_scope() as session:
            row = (
                (
                    await session.execute(
                        select(permissions_table).where(permissions_table.c.name == name)
                    )
                )
                .mappings()
                .first()
            )
        return _permission_from_row(row) if row is not None else None

    async def delete(self, permission_id: str) -> bool:
        async with session_scope() as session:
            result = await session.execute(
                delete(permissions_table).where(permissions_table.c.permission_id == permission_id)
            )
            return bool((getattr(result, "rowcount", 0) or 0) > 0)

    async def list(self) -> List[Permission]:
        async with session_scope() as session:
            rows = (
                (
                    await session.execute(
                        select(permissions_table).order_by(permissions_table.c.name.asc())
                    )
                )
                .mappings()
                .all()
            )
        return [_permission_from_row(row) for row in rows]


class PostgresRoleRepository(PostgresRepository, RoleRepository):
    """SQL implementation of :class:`RoleRepository`."""

    def __init__(self, settings: Optional["Settings"] = None) -> None:
        super().__init__(settings=settings)

    @staticmethod
    def _values(role: Role) -> Dict[str, Any]:
        return {
            "role_id": role.role_id,
            "name": role.name,
            "description": role.description,
            "permissions": list(role.permissions),
            "is_system": role.is_system,
            "created_at": role.created_at,
            "updated_at": role.updated_at,
        }

    async def create(self, role: Role) -> None:
        async with session_scope() as session:
            try:
                await session.execute(pg_insert(roles_table).values(**self._values(role)))
            except IntegrityError as exc:
                raise EntityAlreadyExistsError("role", role.name) from exc

    async def get_by_id(self, role_id: str) -> Optional[Role]:
        async with session_scope() as session:
            row = (
                (await session.execute(select(roles_table).where(roles_table.c.role_id == role_id)))
                .mappings()
                .first()
            )
        return _role_from_row(row) if row is not None else None

    async def get_by_name(self, name: str) -> Optional[Role]:
        async with session_scope() as session:
            row = (
                (await session.execute(select(roles_table).where(roles_table.c.name == name)))
                .mappings()
                .first()
            )
        return _role_from_row(row) if row is not None else None

    async def update(self, role: Role) -> None:
        values = self._values(role)
        values.pop("role_id")
        async with session_scope() as session:
            try:
                await session.execute(
                    update(roles_table)
                    .where(roles_table.c.role_id == role.role_id)
                    .values(**values)
                )
            except IntegrityError as exc:
                raise EntityAlreadyExistsError("role", role.name) from exc

    async def delete(self, role_id: str) -> bool:
        async with session_scope() as session:
            result = await session.execute(
                delete(roles_table).where(roles_table.c.role_id == role_id)
            )
            return bool((getattr(result, "rowcount", 0) or 0) > 0)

    async def list(self) -> List[Role]:
        async with session_scope() as session:
            rows = (
                (await session.execute(select(roles_table).order_by(roles_table.c.name.asc())))
                .mappings()
                .all()
            )
        return [_role_from_row(row) for row in rows]


class PostgresUserRoleRepository(PostgresRepository, UserRoleRepository):
    """SQL implementation of :class:`UserRoleRepository`."""

    def __init__(self, settings: Optional["Settings"] = None) -> None:
        super().__init__(settings=settings)

    @staticmethod
    def _values(user_role: UserRole) -> Dict[str, Any]:
        return {
            "assignment_id": user_role.assignment_id,
            "user_id": user_role.user_id,
            "role_id": user_role.role_id,
            "assigned_by": user_role.assigned_by,
            "assigned_at": user_role.assigned_at,
            "expires_at": user_role.expires_at,
        }

    async def assign(self, user_role: UserRole) -> None:
        values = self._values(user_role)
        stmt = pg_insert(user_roles_table).values(**values)
        stmt = stmt.on_conflict_do_update(
            index_elements=[user_roles_table.c.assignment_id],
            set_={
                "user_id": stmt.excluded.user_id,
                "role_id": stmt.excluded.role_id,
                "assigned_by": stmt.excluded.assigned_by,
                "assigned_at": stmt.excluded.assigned_at,
                "expires_at": stmt.excluded.expires_at,
            },
        )
        async with session_scope() as session:
            try:
                await session.execute(stmt)
            except IntegrityError as exc:
                raise EntityAlreadyExistsError(
                    "user_role", f"{user_role.user_id}|{user_role.role_id}"
                ) from exc

    async def get_by_id(self, assignment_id: str) -> Optional[UserRole]:
        async with session_scope() as session:
            row = (
                (
                    await session.execute(
                        select(user_roles_table).where(
                            user_roles_table.c.assignment_id == assignment_id
                        )
                    )
                )
                .mappings()
                .first()
            )
        return _user_role_from_row(row) if row is not None else None

    async def find_assignment(self, user_id: str, role_id: str) -> Optional[UserRole]:
        now = utcnow()
        async with session_scope() as session:
            await session.execute(
                delete(user_roles_table).where(
                    and_(
                        user_roles_table.c.user_id == user_id,
                        user_roles_table.c.role_id == role_id,
                        user_roles_table.c.expires_at.is_not(None),
                        user_roles_table.c.expires_at < now,
                    )
                )
            )
            row = (
                (
                    await session.execute(
                        select(user_roles_table)
                        .where(
                            and_(
                                user_roles_table.c.user_id == user_id,
                                user_roles_table.c.role_id == role_id,
                            )
                        )
                        .order_by(
                            user_roles_table.c.assigned_at.asc(),
                            user_roles_table.c.assignment_id.asc(),
                        )
                        .limit(1)
                    )
                )
                .mappings()
                .first()
            )
        return _user_role_from_row(row) if row is not None else None

    async def remove(self, assignment_id: str) -> bool:
        async with session_scope() as session:
            result = await session.execute(
                delete(user_roles_table).where(user_roles_table.c.assignment_id == assignment_id)
            )
            return bool((getattr(result, "rowcount", 0) or 0) > 0)

    async def list_for_user(self, user_id: str) -> List[UserRole]:
        now = utcnow()
        async with session_scope() as session:
            await session.execute(
                delete(user_roles_table).where(
                    and_(
                        user_roles_table.c.user_id == user_id,
                        user_roles_table.c.expires_at.is_not(None),
                        user_roles_table.c.expires_at < now,
                    )
                )
            )
            rows = (
                (
                    await session.execute(
                        select(user_roles_table)
                        .where(user_roles_table.c.user_id == user_id)
                        .order_by(
                            user_roles_table.c.assigned_at.asc(),
                            user_roles_table.c.assignment_id.asc(),
                        )
                    )
                )
                .mappings()
                .all()
            )
        return [_user_role_from_row(row) for row in rows]

    async def list_all(self) -> List[UserRole]:
        """Service-facing helper (anti-lockout holder scan), like File impl."""
        now = utcnow()
        async with session_scope() as session:
            await session.execute(
                delete(user_roles_table).where(
                    and_(
                        user_roles_table.c.expires_at.is_not(None),
                        user_roles_table.c.expires_at < now,
                    )
                )
            )
            rows = (
                (
                    await session.execute(
                        select(user_roles_table).order_by(
                            user_roles_table.c.assigned_at.asc(),
                            user_roles_table.c.assignment_id.asc(),
                        )
                    )
                )
                .mappings()
                .all()
            )
        return [_user_role_from_row(row) for row in rows]
