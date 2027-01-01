"""PostgreSQL repositories for OAuth2 clients, consents, device auth and PAR (PG-16)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any, Dict, List, Optional

from sqlalchemy import and_, delete, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError

from authglow.core.datetime import utcnow
from authglow.models.oauth_client import OAuth2Client
from authglow.models.oauth_consent import OAuth2Consent
from authglow.models.par import PushedAuthorizationRequest
from authglow.models.token import DeviceAuthorization
from authglow.repositories.exceptions import EntityAlreadyExistsError
from authglow.repositories.postgres.base import PostgresRepository, session_scope
from authglow.repositories.postgres.models import (
    device_authorizations_table,
    oauth2_clients_table,
    oauth2_consents_table,
    pushed_authorization_requests_table,
)
from authglow.repositories.protocols import (
    DeviceAuthorizationRepository,
    OAuth2ClientRepository,
    OAuth2ConsentRepository,
    PushedAuthorizationRequestRepository,
)
from authglow.repositories.protocols.oauth import OAUTH_CLIENT_LAST_USED_INTERVAL_SECONDS

if TYPE_CHECKING:
    from authglow.core.config import Settings


def _rowcount(result: Any) -> int:
    return int(getattr(result, "rowcount", 0) or 0)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


class PostgresOAuth2ClientRepository(PostgresRepository, OAuth2ClientRepository):
    """SQL implementation of :class:`OAuth2ClientRepository`."""

    def __init__(self, settings: Optional["Settings"] = None) -> None:
        super().__init__(settings=settings)

    @staticmethod
    def _values(client: OAuth2Client) -> Dict[str, Any]:
        return client.model_dump(mode="python")

    async def create(self, client: OAuth2Client) -> None:
        from authglow.services.resource_uri_namespace import ResourceUriNamespace

        await ResourceUriNamespace(settings=self.settings).validate_client_id(client.client_id)
        values = self._values(client)
        values["version"] = 0
        async with session_scope() as session:
            try:
                await session.execute(pg_insert(oauth2_clients_table).values(**values))
            except IntegrityError as exc:
                raise EntityAlreadyExistsError("oauth2_client", client.client_id) from exc

    async def get_by_id(self, client_id: str) -> Optional[OAuth2Client]:
        async with session_scope() as session:
            row = (
                (
                    await session.execute(
                        select(oauth2_clients_table).where(
                            oauth2_clients_table.c.client_id == client_id
                        )
                    )
                )
                .mappings()
                .first()
            )
        if row is None:
            return None
        data = dict(row)
        data.pop("version", None)
        return OAuth2Client(**data)

    async def update(self, client: OAuth2Client) -> None:
        from authglow.services.resource_uri_namespace import ResourceUriNamespace

        await ResourceUriNamespace(settings=self.settings).validate_client_id(client.client_id)
        values = self._values(client)
        values.pop("client_id", None)
        async with session_scope() as session:
            await session.execute(
                update(oauth2_clients_table)
                .where(oauth2_clients_table.c.client_id == client.client_id)
                .values(**values, version=oauth2_clients_table.c.version + 1)
            )

    async def touch_last_used(self, client_id: str) -> None:
        """Update ``last_used_at`` at most once per debounce interval.

        The conditional UPDATE is a no-op row match within the window, so the
        hot login/refresh path does not take a row lock or rewrite the shared
        client row on every request.
        """
        now = utcnow()
        threshold = now - timedelta(seconds=OAUTH_CLIENT_LAST_USED_INTERVAL_SECONDS)
        async with session_scope() as session:
            await session.execute(
                update(oauth2_clients_table)
                .where(
                    and_(
                        oauth2_clients_table.c.client_id == client_id,
                        or_(
                            oauth2_clients_table.c.last_used_at.is_(None),
                            oauth2_clients_table.c.last_used_at < threshold,
                        ),
                    )
                )
                .values(
                    last_used_at=now,
                    version=oauth2_clients_table.c.version + 1,
                )
            )

    async def delete(self, client_id: str) -> bool:
        async with session_scope() as session:
            result = await session.execute(
                delete(oauth2_clients_table).where(oauth2_clients_table.c.client_id == client_id)
            )
            return _rowcount(result) > 0

    async def list(
        self, *, limit: int = 100, offset: int = 0, active_only: bool = False
    ) -> List[OAuth2Client]:
        stmt = select(oauth2_clients_table)
        if active_only:
            stmt = stmt.where(oauth2_clients_table.c.is_active.is_(True))
        stmt = stmt.order_by(oauth2_clients_table.c.client_id.asc()).limit(limit).offset(offset)
        async with session_scope() as session:
            rows = (await session.execute(stmt)).mappings().all()
        clients: List[OAuth2Client] = []
        for row in rows:
            data = dict(row)
            data.pop("version", None)
            clients.append(OAuth2Client(**data))
        return clients


class PostgresOAuth2ConsentRepository(PostgresRepository, OAuth2ConsentRepository):
    """SQL implementation of :class:`OAuth2ConsentRepository`."""

    def __init__(self, settings: Optional["Settings"] = None) -> None:
        super().__init__(settings=settings)

    @staticmethod
    def _consent_from_row(row: Any) -> OAuth2Consent:
        return OAuth2Consent(**dict(row))

    async def create(self, consent: OAuth2Consent) -> None:
        values = consent.model_dump(mode="python")
        stmt = pg_insert(oauth2_consents_table).values(**values)
        update_cols = {
            col: stmt.excluded[col]
            for col in values
            if col not in ("user_id", "client_id", "resource_server_id")
        }
        stmt = stmt.on_conflict_do_update(
            index_elements=[
                oauth2_consents_table.c.user_id,
                oauth2_consents_table.c.client_id,
                oauth2_consents_table.c.resource_server_id,
            ],
            set_=update_cols,
        )
        async with session_scope() as session:
            await session.execute(stmt)

    async def get_by_id(self, consent_id: str) -> Optional[OAuth2Consent]:
        async with session_scope() as session:
            row = (
                (
                    await session.execute(
                        select(oauth2_consents_table).where(
                            oauth2_consents_table.c.consent_id == consent_id
                        )
                    )
                )
                .mappings()
                .first()
            )
        return self._consent_from_row(row) if row is not None else None

    async def get_for_user_client(self, user_id: str, client_id: str) -> Optional[OAuth2Consent]:
        return await self._get_consent(user_id, client_id, None)

    async def get_for_user_client_resource(
        self, user_id: str, client_id: str, resource_server_id: str
    ) -> Optional[OAuth2Consent]:
        return await self._get_consent(user_id, client_id, resource_server_id)

    async def _get_consent(
        self, user_id: str, client_id: str, resource_server_id: Optional[str]
    ) -> Optional[OAuth2Consent]:
        now = utcnow()
        resource_condition = (
            oauth2_consents_table.c.resource_server_id.is_(None)
            if resource_server_id is None
            else oauth2_consents_table.c.resource_server_id == resource_server_id
        )
        async with session_scope() as session:
            row = (
                (
                    await session.execute(
                        select(oauth2_consents_table).where(
                            and_(
                                oauth2_consents_table.c.user_id == user_id,
                                oauth2_consents_table.c.client_id == client_id,
                                resource_condition,
                            )
                        )
                    )
                )
                .mappings()
                .first()
            )
            if row is None:
                return None
            consent = self._consent_from_row(row)
            if consent.revoked:
                return None
            if consent.expires_at is not None and now > _as_utc(consent.expires_at):
                await session.execute(
                    delete(oauth2_consents_table).where(
                        and_(
                            oauth2_consents_table.c.user_id == user_id,
                            oauth2_consents_table.c.client_id == client_id,
                            resource_condition,
                        )
                    )
                )
                return None
            return consent

    async def list_active_for_resource_server(
        self, resource_server_id: str
    ) -> List[OAuth2Consent]:
        now = utcnow()
        async with session_scope() as session:
            rows = (
                (
                    await session.execute(
                        select(oauth2_consents_table).where(
                            and_(
                                oauth2_consents_table.c.resource_server_id == resource_server_id,
                                oauth2_consents_table.c.revoked.is_(False),
                                or_(
                                    oauth2_consents_table.c.expires_at.is_(None),
                                    oauth2_consents_table.c.expires_at > now,
                                ),
                            )
                        )
                    )
                )
                .mappings()
                .all()
            )
        return [self._consent_from_row(row) for row in rows]

    async def update(self, consent: OAuth2Consent) -> None:
        values = consent.model_dump(mode="python")
        values.pop("user_id", None)
        values.pop("client_id", None)
        values.pop("resource_server_id", None)
        resource_condition = (
            oauth2_consents_table.c.resource_server_id.is_(None)
            if consent.resource_server_id is None
            else oauth2_consents_table.c.resource_server_id == consent.resource_server_id
        )
        async with session_scope() as session:
            await session.execute(
                update(oauth2_consents_table)
                .where(
                    and_(
                        oauth2_consents_table.c.user_id == consent.user_id,
                        oauth2_consents_table.c.client_id == consent.client_id,
                        resource_condition,
                    )
                )
                .values(**values)
            )

    async def list_for_user(self, user_id: str) -> List[OAuth2Consent]:
        async with session_scope() as session:
            rows = (
                (
                    await session.execute(
                        select(oauth2_consents_table)
                        .where(oauth2_consents_table.c.user_id == user_id)
                        .order_by(
                            oauth2_consents_table.c.granted_at.desc(),
                            oauth2_consents_table.c.client_id.asc(),
                        )
                    )
                )
                .mappings()
                .all()
            )
        return [self._consent_from_row(row) for row in rows]

    async def list_all(self, *, limit: int = 100, offset: int = 0) -> List[OAuth2Consent]:
        async with session_scope() as session:
            rows = (
                (
                    await session.execute(
                        select(oauth2_consents_table)
                        .order_by(
                            oauth2_consents_table.c.granted_at.desc(),
                            oauth2_consents_table.c.client_id.asc(),
                        )
                        .limit(limit)
                        .offset(offset)
                    )
                )
                .mappings()
                .all()
            )
        return [self._consent_from_row(row) for row in rows]

    async def delete_for_user_client(self, user_id: str, client_id: str) -> bool:
        async with session_scope() as session:
            result = await session.execute(
                delete(oauth2_consents_table).where(
                    and_(
                        oauth2_consents_table.c.user_id == user_id,
                        oauth2_consents_table.c.client_id == client_id,
                    )
                )
            )
            return _rowcount(result) > 0

    async def delete_for_user(self, user_id: str) -> int:
        async with session_scope() as session:
            result = await session.execute(
                delete(oauth2_consents_table).where(oauth2_consents_table.c.user_id == user_id)
            )
            return _rowcount(result)

    async def cleanup_expired(self, *, cutoff: Optional[str] = None) -> int:
        now = utcnow()
        conditions = [
            and_(
                oauth2_consents_table.c.expires_at.is_not(None),
                oauth2_consents_table.c.expires_at < now,
            )
        ]
        if cutoff:
            cutoff_dt = _as_utc(datetime.fromisoformat(cutoff))
            conditions.append(
                and_(
                    oauth2_consents_table.c.revoked.is_(True),
                    oauth2_consents_table.c.revoked_at.is_not(None),
                    oauth2_consents_table.c.revoked_at < cutoff_dt,
                )
            )
        from sqlalchemy import or_

        async with session_scope() as session:
            result = await session.execute(delete(oauth2_consents_table).where(or_(*conditions)))
            return _rowcount(result)


class PostgresDeviceAuthorizationRepository(PostgresRepository, DeviceAuthorizationRepository):
    """SQL implementation of :class:`DeviceAuthorizationRepository`."""

    def __init__(self, settings: Optional["Settings"] = None) -> None:
        super().__init__(settings=settings)

    @staticmethod
    def _auth_from_row(row: Any) -> DeviceAuthorization:
        auth = DeviceAuthorization(**dict(row))
        if utcnow() > _as_utc(auth.expires_at):
            auth.status = "expired"
        return auth

    async def create(self, auth: DeviceAuthorization) -> None:
        values = auth.model_dump(mode="python")
        async with session_scope() as session:
            try:
                await session.execute(pg_insert(device_authorizations_table).values(**values))
            except IntegrityError as exc:
                raise EntityAlreadyExistsError("device_authorization", auth.user_code) from exc

    async def get_by_device_code(self, device_code: str) -> Optional[DeviceAuthorization]:
        async with session_scope() as session:
            row = (
                (
                    await session.execute(
                        select(device_authorizations_table).where(
                            device_authorizations_table.c.device_code == device_code
                        )
                    )
                )
                .mappings()
                .first()
            )
        return self._auth_from_row(row) if row is not None else None

    async def get_by_user_code(self, user_code: str) -> Optional[DeviceAuthorization]:
        async with session_scope() as session:
            row = (
                (
                    await session.execute(
                        select(device_authorizations_table).where(
                            device_authorizations_table.c.user_code == user_code
                        )
                    )
                )
                .mappings()
                .first()
            )
        return self._auth_from_row(row) if row is not None else None

    async def update(self, auth: DeviceAuthorization) -> None:
        values = auth.model_dump(mode="python")
        values.pop("device_code", None)
        async with session_scope() as session:
            await session.execute(
                update(device_authorizations_table)
                .where(device_authorizations_table.c.device_code == auth.device_code)
                .values(**values)
            )

    async def delete_expired(self) -> int:
        now = utcnow()
        async with session_scope() as session:
            result = await session.execute(
                delete(device_authorizations_table).where(
                    device_authorizations_table.c.expires_at < now
                )
            )
            return _rowcount(result)

    async def list_all(self, status_filter: Optional[str] = None) -> List[DeviceAuthorization]:
        async with session_scope() as session:
            rows = (
                (
                    await session.execute(
                        select(device_authorizations_table).order_by(
                            device_authorizations_table.c.created_at.desc()
                        )
                    )
                )
                .mappings()
                .all()
            )
        result = [self._auth_from_row(row) for row in rows]
        if status_filter:
            result = [a for a in result if a.status == status_filter]
        return result

    async def delete(self, device_code: str) -> None:
        async with session_scope() as session:
            await session.execute(
                delete(device_authorizations_table).where(
                    device_authorizations_table.c.device_code == device_code
                )
            )


class PostgresPushedAuthorizationRequestRepository(
    PostgresRepository, PushedAuthorizationRequestRepository
):
    """SQL implementation of :class:`PushedAuthorizationRequestRepository`."""

    def __init__(self, settings: Optional["Settings"] = None) -> None:
        super().__init__(settings=settings)

    async def create(self, request: PushedAuthorizationRequest) -> None:
        values = request.model_dump(mode="python")
        stmt = pg_insert(pushed_authorization_requests_table).values(**values)
        update_cols = {col: stmt.excluded[col] for col in values if col != "request_id"}
        stmt = stmt.on_conflict_do_update(
            index_elements=[pushed_authorization_requests_table.c.request_id],
            set_=update_cols,
        )
        async with session_scope() as session:
            await session.execute(stmt)

    async def get_by_request_id(self, request_id: str) -> Optional[PushedAuthorizationRequest]:
        async with session_scope() as session:
            row = (
                (
                    await session.execute(
                        select(pushed_authorization_requests_table).where(
                            pushed_authorization_requests_table.c.request_id == request_id
                        )
                    )
                )
                .mappings()
                .first()
            )
            if row is None:
                return None
            par = PushedAuthorizationRequest(**dict(row))
            if par.used:
                return None
            if utcnow() > _as_utc(par.expires_at):
                await session.execute(
                    delete(pushed_authorization_requests_table).where(
                        pushed_authorization_requests_table.c.request_id == request_id
                    )
                )
                return None
            return par

    async def mark_used(self, request_id: str) -> bool:
        now = utcnow()
        async with session_scope() as session:
            result = await session.execute(
                update(pushed_authorization_requests_table)
                .where(
                    and_(
                        pushed_authorization_requests_table.c.request_id == request_id,
                        pushed_authorization_requests_table.c.used.is_(False),
                        pushed_authorization_requests_table.c.expires_at > now,
                    )
                )
                .values(used=True)
            )
            return _rowcount(result) > 0

    async def delete(self, request_id: str) -> None:
        async with session_scope() as session:
            await session.execute(
                delete(pushed_authorization_requests_table).where(
                    pushed_authorization_requests_table.c.request_id == request_id
                )
            )
