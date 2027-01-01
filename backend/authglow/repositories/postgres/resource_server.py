"""PostgreSQL repositories for Resource Servers, URI registry and grants."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Dict, List, Optional

from sqlalchemy import and_, delete, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError

from authglow.core.datetime import utcnow
from authglow.models.resource_server import (
    ResourceServer,
    ResourceServerClientGrant,
    ResourceServerScope,
    ResourceUriRecord,
)
from authglow.repositories.exceptions import EntityAlreadyExistsError
from authglow.repositories.postgres.base import PostgresRepository, session_scope
from authglow.repositories.postgres.models import (
    resource_server_client_grants_table,
    resource_server_scopes_table,
    resource_servers_table,
    resource_uris_table,
)
from authglow.repositories.protocols import (
    ResourceServerClientGrantRepository,
    ResourceServerRepository,
    ResourceUriRepository,
)

if TYPE_CHECKING:
    from authglow.core.config import Settings


def _as_utc(value: Any) -> Any:
    from datetime import timezone

    if hasattr(value, "tzinfo") and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


class PostgresResourceServerRepository(PostgresRepository, ResourceServerRepository):
    """SQL implementation of :class:`ResourceServerRepository`."""

    def __init__(self, settings: Optional["Settings"] = None) -> None:
        super().__init__(settings=settings)

    @staticmethod
    def _scope_row(resource_server_id: str, position: int, scope: ResourceServerScope) -> Dict[str, Any]:
        return {
            "resource_server_id": resource_server_id,
            "name": scope.name,
            "display_name": scope.display_name,
            "description": scope.description,
            "position": position,
        }

    @staticmethod
    def _server_values(resource_server: ResourceServer) -> Dict[str, Any]:
        data = resource_server.model_dump(mode="python")
        data.pop("allowed_scopes", None)
        return data

    @staticmethod
    def _to_model(
        row: Any, scopes: List[ResourceServerScope]
    ) -> ResourceServer:
        data = dict(row)
        data["allowed_scopes"] = scopes
        for key in ("created_at", "updated_at"):
            if data.get(key) is not None:
                data[key] = _as_utc(data[key])
        return ResourceServer(**data)

    async def _load_scopes(self, session: Any, resource_server_id: str) -> List[ResourceServerScope]:
        rows = (
            (
                await session.execute(
                    select(resource_server_scopes_table)
                    .where(resource_server_scopes_table.c.resource_server_id == resource_server_id)
                    .order_by(resource_server_scopes_table.c.position.asc())
                )
            )
            .mappings()
            .all()
        )
        return [
            ResourceServerScope(
                name=row["name"],
                display_name=row["display_name"],
                description=row["description"],
            )
            for row in rows
        ]

    async def create(self, resource_server: ResourceServer) -> None:
        values = self._server_values(resource_server)
        async with session_scope() as session:
            try:
                await session.execute(pg_insert(resource_servers_table).values(**values))
            except IntegrityError as exc:
                raise EntityAlreadyExistsError(
                    "resource_server", resource_server.resource_uri
                ) from exc
            for position, scope in enumerate(resource_server.allowed_scopes):
                await session.execute(
                    pg_insert(resource_server_scopes_table).values(
                        **self._scope_row(resource_server.resource_server_id, position, scope)
                    )
                )

    async def get_by_id(self, resource_server_id: str) -> Optional[ResourceServer]:
        async with session_scope() as session:
            row = (
                (
                    await session.execute(
                        select(resource_servers_table).where(
                            resource_servers_table.c.resource_server_id == resource_server_id
                        )
                    )
                )
                .mappings()
                .first()
            )
            if row is None:
                return None
            scopes = await self._load_scopes(session, resource_server_id)
        return self._to_model(row, scopes)

    async def get_by_uri(self, canonical_uri: str) -> Optional[ResourceServer]:
        async with session_scope() as session:
            row = (
                (
                    await session.execute(
                        select(resource_servers_table).where(
                            resource_servers_table.c.resource_uri == canonical_uri
                        )
                    )
                )
                .mappings()
                .first()
            )
            if row is None:
                return None
            scopes = await self._load_scopes(session, row["resource_server_id"])
        return self._to_model(row, scopes)

    async def update(self, resource_server: ResourceServer) -> None:
        values = self._server_values(resource_server)
        for key in ("resource_server_id", "created_at", "created_by"):
            values.pop(key, None)
        values["updated_at"] = resource_server.updated_at or utcnow()
        async with session_scope() as session:
            await session.execute(
                update(resource_servers_table)
                .where(
                    resource_servers_table.c.resource_server_id
                    == resource_server.resource_server_id
                )
                .values(**values)
            )
            await session.execute(
                delete(resource_server_scopes_table).where(
                    resource_server_scopes_table.c.resource_server_id
                    == resource_server.resource_server_id
                )
            )
            for position, scope in enumerate(resource_server.allowed_scopes):
                await session.execute(
                    pg_insert(resource_server_scopes_table).values(
                        **self._scope_row(resource_server.resource_server_id, position, scope)
                    )
                )

    async def delete(self, resource_server_id: str) -> bool:
        async with session_scope() as session:
            await session.execute(
                delete(resource_server_scopes_table).where(
                    resource_server_scopes_table.c.resource_server_id == resource_server_id
                )
            )
            result = await session.execute(
                delete(resource_servers_table).where(
                    resource_servers_table.c.resource_server_id == resource_server_id
                )
            )
            return int(getattr(result, "rowcount", 0) or 0) > 0

    async def list(
        self,
        *,
        limit: int = 100,
        offset: int = 0,
        active_only: bool = False,
        kind: Optional[str] = None,
    ) -> List[ResourceServer]:
        stmt = select(resource_servers_table)
        if active_only:
            stmt = stmt.where(resource_servers_table.c.is_active.is_(True))
        if kind is not None:
            stmt = stmt.where(resource_servers_table.c.kind == kind)
        stmt = (
            stmt.order_by(
                resource_servers_table.c.created_at.asc(),
                resource_servers_table.c.resource_server_id.asc(),
            )
            .limit(limit)
            .offset(offset)
        )
        async with session_scope() as session:
            rows = (await session.execute(stmt)).mappings().all()
            if not rows:
                return []
            ids = [row["resource_server_id"] for row in rows]
            scope_rows = (
                (
                    await session.execute(
                        select(resource_server_scopes_table)
                        .where(resource_server_scopes_table.c.resource_server_id.in_(ids))
                        .order_by(resource_server_scopes_table.c.position.asc())
                    )
                )
                .mappings()
                .all()
            )
        scopes_by_id: Dict[str, List[ResourceServerScope]] = {rid: [] for rid in ids}
        for scope_row in scope_rows:
            scopes_by_id[scope_row["resource_server_id"]].append(
                ResourceServerScope(
                    name=scope_row["name"],
                    display_name=scope_row["display_name"],
                    description=scope_row["description"],
                )
            )
        return [
            self._to_model(row, scopes_by_id.get(row["resource_server_id"], []))
            for row in rows
        ]


class PostgresResourceUriRepository(PostgresRepository, ResourceUriRepository):
    """SQL implementation of the permanent URI registry."""

    def __init__(self, settings: Optional["Settings"] = None) -> None:
        super().__init__(settings=settings)

    @staticmethod
    def _to_model(row: Any) -> ResourceUriRecord:
        data = dict(row)
        for key in ("created_at", "updated_at", "tombstoned_at"):
            if data.get(key) is not None:
                data[key] = _as_utc(data[key])
        return ResourceUriRecord(**data)

    async def create(self, record: ResourceUriRecord) -> None:
        values = record.model_dump(mode="python")
        async with session_scope() as session:
            try:
                await session.execute(pg_insert(resource_uris_table).values(**values))
            except IntegrityError as exc:
                raise EntityAlreadyExistsError("resource_uri", record.canonical_uri) from exc

    async def get(self, canonical_uri: str) -> Optional[ResourceUriRecord]:
        async with session_scope() as session:
            row = (
                (
                    await session.execute(
                        select(resource_uris_table).where(
                            resource_uris_table.c.canonical_uri == canonical_uri
                        )
                    )
                )
                .mappings()
                .first()
            )
        return self._to_model(row) if row is not None else None

    async def exists(self, canonical_uri: str) -> bool:
        return await self.get(canonical_uri) is not None

    async def tombstone(
        self,
        canonical_uri: str,
        *,
        tombstoned_by: Optional[str] = None,
    ) -> Optional[ResourceUriRecord]:
        now = utcnow()
        async with session_scope() as session:
            existing = (
                (
                    await session.execute(
                        select(resource_uris_table).where(
                            resource_uris_table.c.canonical_uri == canonical_uri
                        )
                    )
                )
                .mappings()
                .first()
            )
            if existing is None:
                return None
            if existing["state"] != "tombstoned":
                await session.execute(
                    update(resource_uris_table)
                    .where(resource_uris_table.c.canonical_uri == canonical_uri)
                    .values(
                        state="tombstoned",
                        tombstoned_at=now,
                        tombstoned_by=tombstoned_by,
                        updated_at=now,
                    )
                )
                existing = (
                    (
                        await session.execute(
                            select(resource_uris_table).where(
                                resource_uris_table.c.canonical_uri == canonical_uri
                            )
                        )
                    )
                    .mappings()
                    .first()
                )
        return self._to_model(existing) if existing is not None else None

    async def list_all(self) -> List[ResourceUriRecord]:
        async with session_scope() as session:
            rows = (
                (
                    await session.execute(
                        select(resource_uris_table).order_by(
                            resource_uris_table.c.canonical_uri.asc()
                        )
                    )
                )
                .mappings()
                .all()
            )
        return [self._to_model(row) for row in rows]


class PostgresResourceServerClientGrantRepository(
    PostgresRepository, ResourceServerClientGrantRepository
):
    """SQL implementation of :class:`ResourceServerClientGrantRepository`."""

    def __init__(self, settings: Optional["Settings"] = None) -> None:
        super().__init__(settings=settings)

    @staticmethod
    def _to_model(row: Any) -> ResourceServerClientGrant:
        data = dict(row)
        for key in ("created_at", "updated_at", "revoked_at"):
            if data.get(key) is not None:
                data[key] = _as_utc(data[key])
        return ResourceServerClientGrant(**data)

    async def create(self, grant: ResourceServerClientGrant) -> None:
        values = grant.model_dump(mode="python")
        async with session_scope() as session:
            try:
                await session.execute(
                    pg_insert(resource_server_client_grants_table).values(**values)
                )
            except IntegrityError as exc:
                raise EntityAlreadyExistsError(
                    "resource_server_client_grant",
                    f"{grant.resource_server_id}:{grant.client_id}",
                ) from exc

    async def get_by_id(self, grant_id: str) -> Optional[ResourceServerClientGrant]:
        async with session_scope() as session:
            row = (
                (
                    await session.execute(
                        select(resource_server_client_grants_table).where(
                            resource_server_client_grants_table.c.grant_id == grant_id
                        )
                    )
                )
                .mappings()
                .first()
            )
        return self._to_model(row) if row is not None else None

    async def get_for_resource_client(
        self, resource_server_id: str, client_id: str
    ) -> Optional[ResourceServerClientGrant]:
        async with session_scope() as session:
            row = (
                (
                    await session.execute(
                        select(resource_server_client_grants_table).where(
                            and_(
                                resource_server_client_grants_table.c.resource_server_id
                                == resource_server_id,
                                resource_server_client_grants_table.c.client_id == client_id,
                            )
                        )
                    )
                )
                .mappings()
                .first()
            )
        return self._to_model(row) if row is not None else None

    async def update(self, grant: ResourceServerClientGrant) -> None:
        values = grant.model_dump(mode="python")
        for key in ("grant_id", "resource_server_id", "created_at", "created_by"):
            values.pop(key, None)
        values["updated_at"] = grant.updated_at or utcnow()
        async with session_scope() as session:
            await session.execute(
                update(resource_server_client_grants_table)
                .where(resource_server_client_grants_table.c.grant_id == grant.grant_id)
                .values(**values)
            )

    async def _list_where(
        self, resource_server_id: str, status: Optional[str]
    ) -> List[ResourceServerClientGrant]:
        stmt = select(resource_server_client_grants_table).where(
            resource_server_client_grants_table.c.resource_server_id == resource_server_id
        )
        if status is not None:
            stmt = stmt.where(resource_server_client_grants_table.c.status == status)
        stmt = stmt.order_by(
            resource_server_client_grants_table.c.created_at.asc(),
            resource_server_client_grants_table.c.grant_id.asc(),
        )
        async with session_scope() as session:
            rows = (await session.execute(stmt)).mappings().all()
        return [self._to_model(row) for row in rows]

    async def list_for_resource(
        self,
        resource_server_id: str,
        *,
        status: Optional[str] = None,
    ) -> List[ResourceServerClientGrant]:
        return await self._list_where(resource_server_id, status)

    async def delete(self, grant_id: str) -> bool:
        async with session_scope() as session:
            result = await session.execute(
                delete(resource_server_client_grants_table).where(
                    resource_server_client_grants_table.c.grant_id == grant_id
                )
            )
            return int(getattr(result, "rowcount", 0) or 0) > 0

    async def delete_for_resource(self, resource_server_id: str) -> int:
        async with session_scope() as session:
            result = await session.execute(
                delete(resource_server_client_grants_table).where(
                    resource_server_client_grants_table.c.resource_server_id
                    == resource_server_id
                )
            )
            return int(getattr(result, "rowcount", 0) or 0)
