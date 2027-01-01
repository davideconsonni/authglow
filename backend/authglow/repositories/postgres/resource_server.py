"""PostgreSQL repositories for Resource Servers, URI registry and grants (0014)."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any, Dict, List, Optional

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError

from authglow.core.datetime import utcnow
from authglow.core.resource_uri import ResourceUriImmutableError
from authglow.models.resource_server import (
    ResourceServer,
    ResourceServerClientGrant,
    ResourceServerScope,
)
from authglow.models.resource_uri import ResourceUriRecord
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


def _rowcount(result: Any) -> int:
    return int(getattr(result, "rowcount", 0) or 0)


_SERVER_COLUMNS = {c.name for c in resource_servers_table.columns}
_SERVER_MUTABLE_COLUMNS = _SERVER_COLUMNS - {
    "resource_server_id",
    "resource_uri",
    "created_at",
    "created_by",
}
_GRANT_COLUMNS = {c.name for c in resource_server_client_grants_table.columns}
_URI_COLUMNS = {c.name for c in resource_uris_table.columns}


class PostgresResourceUriRepository(PostgresRepository, ResourceUriRepository):
    """SQL implementation of the permanent ``resource_uris`` registry."""

    def __init__(self, settings: Optional["Settings"] = None) -> None:
        super().__init__(settings=settings)

    @staticmethod
    def _record(row: Any) -> ResourceUriRecord:
        data = {key: value for key, value in dict(row).items() if key in _URI_COLUMNS}
        return ResourceUriRecord(**data)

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
        return self._record(row) if row is not None else None

    async def exists(self, canonical_uri: str) -> bool:
        return await self.get(canonical_uri) is not None

    async def register_active(
        self,
        canonical_uri: str,
        resource_server_id: str,
        *,
        created_by: Optional[str] = None,
    ) -> ResourceUriRecord:
        now = utcnow()
        values = {
            "canonical_uri": canonical_uri,
            "state": "active",
            "resource_server_id": resource_server_id,
            "created_at": now,
            "updated_at": now,
            "tombstoned_at": None,
            "tombstoned_by": None,
        }
        try:
            async with session_scope() as session:
                await session.execute(pg_insert(resource_uris_table).values(**values))
        except IntegrityError as exc:
            raise EntityAlreadyExistsError("resource_uri", canonical_uri) from exc
        return ResourceUriRecord(**values)

    async def tombstone(
        self,
        canonical_uri: str,
        *,
        actor_id: Optional[str] = None,
        tombstoned_at: Optional[datetime] = None,
    ) -> bool:
        now = tombstoned_at or utcnow()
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
            if row is None:
                return False
            if row["state"] == "tombstoned":
                return True
            await session.execute(
                update(resource_uris_table)
                .where(resource_uris_table.c.canonical_uri == canonical_uri)
                .values(
                    state="tombstoned",
                    tombstoned_at=now,
                    tombstoned_by=actor_id,
                    updated_at=now,
                )
            )
            return True

    async def list_all(self) -> List[ResourceUriRecord]:
        async with session_scope() as session:
            rows = (
                (
                    await session.execute(
                        select(resource_uris_table).order_by(resource_uris_table.c.created_at)
                    )
                )
                .mappings()
                .all()
            )
        return [self._record(row) for row in rows]

    async def list_reserved(self) -> List[str]:
        return [record.canonical_uri for record in await self.list_all()]


class PostgresResourceServerRepository(PostgresRepository, ResourceServerRepository):
    """SQL implementation of :class:`ResourceServerRepository`."""

    def __init__(self, settings: Optional["Settings"] = None) -> None:
        super().__init__(settings=settings)

    @staticmethod
    def _server_values(server: ResourceServer) -> Dict[str, Any]:
        data = server.model_dump(mode="python")
        return {key: value for key, value in data.items() if key in _SERVER_COLUMNS}

    @staticmethod
    def _scope_rows(server: ResourceServer) -> List[Dict[str, Any]]:
        return [
            {
                "resource_server_id": server.resource_server_id,
                "name": scope.name,
                "display_name": scope.display_name,
                "description": scope.description,
                "position": index,
            }
            for index, scope in enumerate(server.allowed_scopes)
        ]

    async def _load_server(self, session: Any, row: Any) -> ResourceServer:
        data = {key: value for key, value in dict(row).items() if key in _SERVER_COLUMNS}
        scope_rows = (
            (
                await session.execute(
                    select(resource_server_scopes_table)
                    .where(
                        resource_server_scopes_table.c.resource_server_id
                        == data["resource_server_id"]
                    )
                    .order_by(resource_server_scopes_table.c.position)
                )
            )
            .mappings()
            .all()
        )
        data["allowed_scopes"] = [
            ResourceServerScope(
                name=scope_row["name"],
                display_name=scope_row["display_name"],
                description=scope_row["description"],
            )
            for scope_row in scope_rows
        ]
        return ResourceServer(**data)

    async def create(self, server: ResourceServer, *, actor_id: Optional[str] = None) -> None:
        now = utcnow()
        values = self._server_values(server)
        values["created_at"] = server.created_at or now
        values["updated_at"] = server.updated_at or now
        uri_values = {
            "canonical_uri": server.resource_uri,
            "state": "active",
            "resource_server_id": server.resource_server_id,
            "created_at": now,
            "updated_at": now,
            "tombstoned_at": None,
            "tombstoned_by": None,
        }
        try:
            async with session_scope() as session:
                await session.execute(pg_insert(resource_uris_table).values(**uri_values))
                await session.execute(pg_insert(resource_servers_table).values(**values))
                scope_rows = self._scope_rows(server)
                if scope_rows:
                    await session.execute(
                        pg_insert(resource_server_scopes_table).values(scope_rows)
                    )
        except IntegrityError as exc:
            raise EntityAlreadyExistsError("resource_server", server.resource_uri) from exc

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
            return await self._load_server(session, row)

    async def get_by_resource_uri(self, canonical_uri: str) -> Optional[ResourceServer]:
        async with session_scope() as session:
            record_row = (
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
            if (
                record_row is None
                or record_row["state"] != "active"
                or not record_row["resource_server_id"]
            ):
                return None
            row = (
                (
                    await session.execute(
                        select(resource_servers_table).where(
                            resource_servers_table.c.resource_server_id
                            == record_row["resource_server_id"]
                        )
                    )
                )
                .mappings()
                .first()
            )
            if row is None:
                return None
            return await self._load_server(session, row)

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
            return [await self._load_server(session, row) for row in rows]

    async def update(self, server: ResourceServer) -> None:
        async with session_scope() as session:
            current = (
                (
                    await session.execute(
                        select(resource_servers_table).where(
                            resource_servers_table.c.resource_server_id
                            == server.resource_server_id
                        )
                    )
                )
                .mappings()
                .first()
            )
            if current is None:
                return
            if current["resource_uri"] != server.resource_uri:
                raise ResourceUriImmutableError(server.resource_uri)
            values = self._server_values(server)
            values = {
                key: value for key, value in values.items() if key in _SERVER_MUTABLE_COLUMNS
            }
            values["created_at"] = current["created_at"]
            values["created_by"] = current["created_by"]
            await session.execute(
                update(resource_servers_table)
                .where(
                    resource_servers_table.c.resource_server_id == server.resource_server_id
                )
                .values(**values)
            )
            await session.execute(
                delete(resource_server_scopes_table).where(
                    resource_server_scopes_table.c.resource_server_id
                    == server.resource_server_id
                )
            )
            scope_rows = self._scope_rows(server)
            if scope_rows:
                await session.execute(
                    pg_insert(resource_server_scopes_table).values(scope_rows)
                )

    async def set_active(
        self,
        resource_server_id: str,
        is_active: bool,
        *,
        actor_id: Optional[str] = None,
    ) -> Optional[ResourceServer]:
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
            values: Dict[str, Any] = {"is_active": is_active, "updated_at": utcnow()}
            if actor_id is not None:
                values["updated_by"] = actor_id
            await session.execute(
                update(resource_servers_table)
                .where(resource_servers_table.c.resource_server_id == resource_server_id)
                .values(**values)
            )
            return await self._load_server(
                session,
                {
                    **dict(row),
                    **values,
                },
            )

    async def delete(self, resource_server_id: str, *, actor_id: Optional[str] = None) -> bool:
        now = utcnow()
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
                return False
            canonical_uri = row["resource_uri"]
            await session.execute(
                delete(resource_server_client_grants_table).where(
                    resource_server_client_grants_table.c.resource_server_id
                    == resource_server_id
                )
            )
            await session.execute(
                delete(resource_server_scopes_table).where(
                    resource_server_scopes_table.c.resource_server_id == resource_server_id
                )
            )
            await session.execute(
                delete(resource_servers_table).where(
                    resource_servers_table.c.resource_server_id == resource_server_id
                )
            )
            await session.execute(
                update(resource_uris_table)
                .where(resource_uris_table.c.canonical_uri == canonical_uri)
                .values(
                    state="tombstoned",
                    tombstoned_at=now,
                    tombstoned_by=actor_id,
                    updated_at=now,
                )
            )
            return True

    async def list_resource_uris(self) -> List[ResourceUriRecord]:
        repo = PostgresResourceUriRepository(settings=self._settings)
        return await repo.list_all()


class PostgresResourceServerClientGrantRepository(
    PostgresRepository, ResourceServerClientGrantRepository
):
    """SQL implementation of :class:`ResourceServerClientGrantRepository`."""

    def __init__(self, settings: Optional["Settings"] = None) -> None:
        super().__init__(settings=settings)

    @staticmethod
    def _grant_values(grant: ResourceServerClientGrant) -> Dict[str, Any]:
        data = grant.model_dump(mode="python")
        return {key: value for key, value in data.items() if key in _GRANT_COLUMNS}

    async def create(self, grant: ResourceServerClientGrant) -> None:
        values = self._grant_values(grant)
        try:
            async with session_scope() as session:
                await session.execute(
                    pg_insert(resource_server_client_grants_table).values(**values)
                )
        except IntegrityError as exc:
            raise EntityAlreadyExistsError(
                "resource_server_client_grant", f"{grant.resource_server_id}:{grant.client_id}"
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
        return ResourceServerClientGrant(**dict(row)) if row is not None else None

    async def get_for_resource_client(
        self, resource_server_id: str, client_id: str
    ) -> Optional[ResourceServerClientGrant]:
        async with session_scope() as session:
            row = (
                (
                    await session.execute(
                        select(resource_server_client_grants_table).where(
                            resource_server_client_grants_table.c.resource_server_id
                            == resource_server_id,
                            resource_server_client_grants_table.c.client_id == client_id,
                        )
                    )
                )
                .mappings()
                .first()
            )
        return ResourceServerClientGrant(**dict(row)) if row is not None else None

    async def list_for_resource(
        self,
        resource_server_id: str,
        *,
        include_revoked: bool = True,
    ) -> List[ResourceServerClientGrant]:
        stmt = select(resource_server_client_grants_table).where(
            resource_server_client_grants_table.c.resource_server_id == resource_server_id
        )
        if not include_revoked:
            stmt = stmt.where(resource_server_client_grants_table.c.status == "active")
        stmt = stmt.order_by(resource_server_client_grants_table.c.client_id.asc())
        async with session_scope() as session:
            rows = (await session.execute(stmt)).mappings().all()
        return [ResourceServerClientGrant(**dict(row)) for row in rows]

    async def update(self, grant: ResourceServerClientGrant) -> None:
        values = self._grant_values(grant)
        values.pop("grant_id", None)
        async with session_scope() as session:
            await session.execute(
                update(resource_server_client_grants_table)
                .where(resource_server_client_grants_table.c.grant_id == grant.grant_id)
                .values(**values)
            )

    async def revoke(
        self,
        grant_id: str,
        *,
        revoked_by: Optional[str] = None,
        reason: Optional[str] = None,
        revoked_at: Optional[datetime] = None,
    ) -> Optional[ResourceServerClientGrant]:
        grant = await self.get_by_id(grant_id)
        if grant is None:
            return None
        now = revoked_at or utcnow()
        grant.status = "revoked"
        grant.revoked_at = now
        grant.revoked_by = revoked_by
        grant.revoked_reason = reason
        grant.updated_at = now
        await self.update(grant)
        return grant

    async def delete_for_resource(self, resource_server_id: str) -> int:
        async with session_scope() as session:
            result = await session.execute(
                delete(resource_server_client_grants_table).where(
                    resource_server_client_grants_table.c.resource_server_id
                    == resource_server_id
                )
            )
            return _rowcount(result)
