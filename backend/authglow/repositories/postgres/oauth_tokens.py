"""PostgreSQL repositories for authorization codes and refresh tokens (PG-17).

Authorization codes: single-use via atomic
``UPDATE ... WHERE used = false AND expires_at > now()`` (`mark_used`), expired
codes auto-deleted on read. Refresh tokens: unique `token_lookup`, native
queries for `list_active`/`list_all`/`cleanup_expired`, and
`revoke_user_tokens` as a single UPDATE returning the count of newly-revoked
tokens; no file indexes are exposed or needed.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Dict, List, Optional, Tuple

from sqlalchemy import and_, delete, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError

from authglow.core.datetime import utcnow
from authglow.models.refresh_token import RefreshToken
from authglow.models.token import AuthorizationCode
from authglow.repositories.exceptions import EntityAlreadyExistsError
from authglow.repositories.postgres.base import PostgresRepository, session_scope
from authglow.repositories.postgres.models import (
    authorization_codes_table,
    refresh_tokens_table,
)
from authglow.repositories.protocols import (
    AuthorizationCodeRepository,
    RefreshTokenRepository,
)

if TYPE_CHECKING:
    from authglow.core.config import Settings


def _rowcount(result: Any) -> int:
    return int(getattr(result, "rowcount", 0) or 0)


class PostgresAuthorizationCodeRepository(PostgresRepository, AuthorizationCodeRepository):
    """SQL implementation of :class:`AuthorizationCodeRepository`."""

    def __init__(self, settings: Optional["Settings"] = None) -> None:
        super().__init__(settings=settings)

    async def create(self, code: AuthorizationCode) -> None:
        values = code.model_dump(mode="python")
        stmt = pg_insert(authorization_codes_table).values(**values)
        update_cols = {col: stmt.excluded[col] for col in values if col != "code"}
        stmt = stmt.on_conflict_do_update(
            index_elements=[authorization_codes_table.c.code],
            set_=update_cols,
        )
        async with session_scope() as session:
            await session.execute(stmt)

    async def get_by_code(
        self, code: str, *, include_used: bool = False
    ) -> Optional[AuthorizationCode]:
        async with session_scope() as session:
            row = (
                (
                    await session.execute(
                        select(authorization_codes_table).where(
                            authorization_codes_table.c.code == code
                        )
                    )
                )
                .mappings()
                .first()
            )
            if row is None:
                return None
            auth_code = AuthorizationCode(**dict(row))
            if auth_code.used and not include_used:
                return None
            if utcnow() > auth_code.expires_at:
                await session.execute(
                    delete(authorization_codes_table).where(
                        authorization_codes_table.c.code == code
                    )
                )
                return None
            return auth_code

    async def mark_used(self, code: str) -> bool:
        now = utcnow()
        async with session_scope() as session:
            result = await session.execute(
                update(authorization_codes_table)
                .where(
                    and_(
                        authorization_codes_table.c.code == code,
                        authorization_codes_table.c.used.is_(False),
                        authorization_codes_table.c.expires_at > now,
                    )
                )
                .values(used=True)
            )
            return _rowcount(result) > 0

    async def set_access_token_jti(self, code: str, jti: str) -> None:
        async with session_scope() as session:
            await session.execute(
                update(authorization_codes_table)
                .where(authorization_codes_table.c.code == code)
                .values(issued_access_token_jti=jti)
            )

    async def delete(self, code: str) -> None:
        async with session_scope() as session:
            await session.execute(
                delete(authorization_codes_table).where(authorization_codes_table.c.code == code)
            )


class PostgresRefreshTokenRepository(PostgresRepository, RefreshTokenRepository):
    """SQL implementation of :class:`RefreshTokenRepository`."""

    def __init__(self, settings: Optional["Settings"] = None) -> None:
        super().__init__(settings=settings)

    @staticmethod
    def _values(token: RefreshToken) -> Dict[str, Any]:
        data = token.model_dump(mode="python")
        data.pop("token", None)
        return data

    @staticmethod
    def _is_active_conditions(now: Any) -> List[Any]:
        return [
            refresh_tokens_table.c.revoked.is_(False),
            refresh_tokens_table.c.used.is_(False),
            refresh_tokens_table.c.expires_at > now,
        ]

    async def create(self, token: RefreshToken) -> None:
        values = self._values(token)
        async with session_scope() as session:
            try:
                await session.execute(pg_insert(refresh_tokens_table).values(**values))
            except IntegrityError as exc:
                raise EntityAlreadyExistsError("refresh_token", token.token_id) from exc

    async def get_by_id(self, token_id: str) -> Optional[RefreshToken]:
        async with session_scope() as session:
            row = (
                (
                    await session.execute(
                        select(refresh_tokens_table).where(
                            refresh_tokens_table.c.token_id == token_id
                        )
                    )
                )
                .mappings()
                .first()
            )
        return RefreshToken(**dict(row)) if row is not None else None

    async def get_by_lookup(self, token_lookup: str) -> Optional[RefreshToken]:
        async with session_scope() as session:
            row = (
                (
                    await session.execute(
                        select(refresh_tokens_table).where(
                            refresh_tokens_table.c.token_lookup == token_lookup
                        )
                    )
                )
                .mappings()
                .first()
            )
        return RefreshToken(**dict(row)) if row is not None else None

    async def update(self, token: RefreshToken) -> None:
        values = self._values(token)
        values.pop("token_id", None)
        async with session_scope() as session:
            await session.execute(
                update(refresh_tokens_table)
                .where(refresh_tokens_table.c.token_id == token.token_id)
                .values(**values)
            )

    async def delete(self, token_id: str) -> bool:
        async with session_scope() as session:
            result = await session.execute(
                delete(refresh_tokens_table).where(refresh_tokens_table.c.token_id == token_id)
            )
            return _rowcount(result) > 0

    async def list_active(self, *, user_id: Optional[str] = None) -> List[RefreshToken]:
        now = utcnow()
        stmt = select(refresh_tokens_table).where(*self._is_active_conditions(now))
        if user_id is not None:
            stmt = stmt.where(refresh_tokens_table.c.user_id == user_id)
        stmt = stmt.order_by(refresh_tokens_table.c.created_at.desc())
        async with session_scope() as session:
            rows = (await session.execute(stmt)).mappings().all()
        return [RefreshToken(**dict(row)) for row in rows]

    async def list_all(
        self,
        *,
        limit: int = 100,
        offset: int = 0,
        user_id: Optional[str] = None,
        active_only: bool = False,
    ) -> Tuple[List[RefreshToken], int]:
        conditions: List[Any] = []
        if user_id is not None:
            conditions.append(refresh_tokens_table.c.user_id == user_id)
        if active_only:
            conditions.extend(self._is_active_conditions(utcnow()))
        async with session_scope() as session:
            total = int(
                await session.scalar(
                    select(func.count(refresh_tokens_table.c.token_id))
                    .select_from(refresh_tokens_table)
                    .where(*conditions)
                )
                or 0
            )
            rows = (
                (
                    await session.execute(
                        select(refresh_tokens_table)
                        .where(*conditions)
                        .order_by(
                            refresh_tokens_table.c.created_at.desc(),
                            refresh_tokens_table.c.token_id.asc(),
                        )
                        .limit(limit)
                        .offset(offset)
                    )
                )
                .mappings()
                .all()
            )
        return [RefreshToken(**dict(row)) for row in rows], total

    async def cleanup_expired(self) -> int:
        now = utcnow()
        async with session_scope() as session:
            result = await session.execute(
                delete(refresh_tokens_table).where(refresh_tokens_table.c.expires_at < now)
            )
            return _rowcount(result)

    async def revoke_user_tokens(self, user_id: str, client_id: Optional[str] = None) -> int:
        now = utcnow()
        conditions = [
            refresh_tokens_table.c.user_id == user_id,
            refresh_tokens_table.c.revoked.is_(False),
        ]
        if client_id is not None:
            conditions.append(refresh_tokens_table.c.client_id == client_id)
        async with session_scope() as session:
            result = await session.execute(
                update(refresh_tokens_table)
                .where(*conditions)
                .values(
                    revoked=True,
                    revoked_at=now,
                    revoked_reason="Revoked by user or admin",
                )
            )
            return _rowcount(result)
