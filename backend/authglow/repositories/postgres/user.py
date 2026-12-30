"""PostgreSQL repository for ``User`` entities (PG-12).

PII columns (``email``, ``first_name``, ``last_name``, ``phone``,
``avatar_url``) are encrypted with the shared AES-GCM helpers from
``authglow.core.pii``; ``email_lookup`` stores the deterministic HMAC-SHA256
digest (``authglow.core.crypto.email_lookup_key``) and is UNIQUE NOT NULL.

Because PII columns are encrypted with random nonces, the free-text ``search``
filter (substring on email / first_name / last_name) is applied after
decrypting the rows that match the SQL filters; every other filter,
pagination, total count and aggregate statistics are executed in SQL. The
repository also keeps the ``email_index`` table in sync on create/update/
delete, mirroring the self-contained File repository contract (PG-07).
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Tuple

from sqlalchemy import and_, cast, delete, func, literal, or_, select, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError

from authglow.core.crypto import email_lookup_key
from authglow.core.datetime import utcnow
from authglow.core.pii import decrypt_user_pii, encrypt_user_pii
from authglow.models.user import User
from authglow.repositories.exceptions import EntityAlreadyExistsError, EntityNotFoundError
from authglow.repositories.postgres.base import PostgresRepository, session_scope
from authglow.repositories.postgres.models import email_index_table, users
from authglow.repositories.protocols import UserRepository

if TYPE_CHECKING:
    from authglow.core.config import Settings


def _user_to_row(user: User, secret_key: str) -> Dict[str, Any]:
    """Encrypt PII and return column values for insert/update."""
    data: Dict[str, Any] = dict(encrypt_user_pii(user.model_dump()))
    data["email_lookup"] = email_lookup_key(secret_key, str(user.email))
    return data


def _row_to_user(row: Any) -> User:
    """Decrypt PII and rebuild the Pydantic User from a mapped row."""
    data = {field: row[field] for field in User.model_fields}
    return User(**decrypt_user_pii(data))


def _search_matches(user: User, search: str) -> bool:
    """Apply the File-compatible substring search on decrypted PII fields."""
    needle = search.lower()
    return (
        needle in str(user.email).lower()
        or bool(user.first_name and needle in user.first_name.lower())
        or bool(user.last_name and needle in user.last_name.lower())
    )


class PostgresUserRepository(PostgresRepository, UserRepository):
    """SQL-backed implementation of :class:`UserRepository`."""

    def __init__(self, settings: Optional["Settings"] = None) -> None:
        super().__init__(settings=settings)
        self._secret_key = self.secret_key

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _build_filters(
        *,
        is_active: Optional[bool],
        mfa_enabled: Optional[bool],
        email_verified: Optional[bool],
        scopes: Optional[List[str]],
        created_after: Optional[datetime],
        created_before: Optional[datetime],
        last_login_after: Optional[datetime],
        last_login_before: Optional[datetime],
    ) -> List[Any]:
        conditions: List[Any] = []
        if is_active is not None:
            conditions.append(users.c.is_active.is_(is_active))
        if mfa_enabled is not None:
            conditions.append(users.c.mfa_enabled.is_(mfa_enabled))
        if email_verified is not None:
            conditions.append(users.c.email_verified.is_(email_verified))
        if scopes is not None:
            conditions.append(
                users.c.scopes.op("@>")(cast(literal(json.dumps(list(scopes))), JSONB))
            )
        if created_after is not None:
            conditions.append(users.c.created_at >= created_after)
        if created_before is not None:
            conditions.append(users.c.created_at <= created_before)
        if last_login_after is not None:
            conditions.append(
                and_(users.c.last_login.is_not(None), users.c.last_login >= last_login_after)
            )
        if last_login_before is not None:
            conditions.append(
                and_(users.c.last_login.is_not(None), users.c.last_login <= last_login_before)
            )
        return conditions

    async def _sync_email_index(
        self,
        session: Any,
        *,
        email_lookup: str,
        user_id: str,
    ) -> None:
        stmt = pg_insert(email_index_table).values(
            email_lookup=email_lookup,
            user_id=user_id,
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=[email_index_table.c.email_lookup],
            set_={"user_id": stmt.excluded.user_id},
        )
        await session.execute(stmt)

    # ------------------------------------------------------------------
    # Protocol: create / get / exists
    # ------------------------------------------------------------------

    async def create(self, user: User) -> None:
        user.updated_at = utcnow()
        row = _user_to_row(user, self._secret_key)
        async with session_scope() as session:
            try:
                await session.execute(pg_insert(users).values(**row))
            except IntegrityError as exc:
                constraint = getattr(getattr(exc, "orig", None), "constraint_name", "") or ""
                identifier = str(user.email) if "email_lookup" in constraint else user.id
                raise EntityAlreadyExistsError("user", identifier) from exc
            await self._sync_email_index(
                session,
                email_lookup=row["email_lookup"],
                user_id=user.id,
            )

    async def get_by_id(self, user_id: str) -> Optional[User]:
        async with session_scope() as session:
            row = (
                (await session.execute(select(users).where(users.c.id == user_id)))
                .mappings()
                .first()
            )
        if row is None:
            return None
        return _row_to_user(row)

    async def get_by_email(self, email: str) -> Optional[User]:
        lookup = email_lookup_key(self._secret_key, email)
        async with session_scope() as session:
            row = (
                (await session.execute(select(users).where(users.c.email_lookup == lookup)))
                .mappings()
                .first()
            )
        if row is None:
            return None
        return _row_to_user(row)

    async def exists_by_email(self, email: str) -> bool:
        lookup = email_lookup_key(self._secret_key, email)
        async with session_scope() as session:
            found = (
                await session.execute(
                    select(users.c.id).where(users.c.email_lookup == lookup).limit(1)
                )
            ).first()
        return found is not None

    # ------------------------------------------------------------------
    # Protocol: update / delete
    # ------------------------------------------------------------------

    async def update(self, user: User) -> None:
        user.updated_at = utcnow()
        row = _user_to_row(user, self._secret_key)
        new_lookup = row["email_lookup"]
        async with session_scope() as session:
            existing = (
                await session.execute(select(users.c.email_lookup).where(users.c.id == user.id))
            ).first()
            if existing is None:
                raise EntityNotFoundError("user", user.id)
            old_lookup = str(existing[0])
            try:
                await session.execute(update(users).where(users.c.id == user.id).values(**row))
            except IntegrityError as exc:
                raise EntityAlreadyExistsError("user", str(user.email)) from exc
            if old_lookup != new_lookup:
                await session.execute(
                    delete(email_index_table).where(email_index_table.c.email_lookup == old_lookup)
                )
                await self._sync_email_index(
                    session,
                    email_lookup=new_lookup,
                    user_id=user.id,
                )

    async def delete(self, user_id: str) -> bool:
        async with session_scope() as session:
            existing = (
                await session.execute(select(users.c.email_lookup).where(users.c.id == user_id))
            ).first()
            if existing is None:
                return False
            old_lookup = str(existing[0])
            result = await session.execute(delete(users).where(users.c.id == user_id))
            await session.execute(
                delete(email_index_table).where(
                    (email_index_table.c.email_lookup == old_lookup)
                    | (email_index_table.c.user_id == user_id)
                )
            )
            rowcount = getattr(result, "rowcount", 0) or 0
            return bool(rowcount > 0)

    # ------------------------------------------------------------------
    # Protocol: list / count / get_stats
    # ------------------------------------------------------------------

    async def list(
        self,
        *,
        limit: int = 100,
        offset: int = 0,
        search: Optional[str] = None,
        is_active: Optional[bool] = None,
        mfa_enabled: Optional[bool] = None,
        email_verified: Optional[bool] = None,
        scopes: Optional[List[str]] = None,
        created_after: Optional[datetime] = None,
        created_before: Optional[datetime] = None,
        last_login_after: Optional[datetime] = None,
        last_login_before: Optional[datetime] = None,
    ) -> Tuple[List[User], int]:
        conditions = self._build_filters(
            is_active=is_active,
            mfa_enabled=mfa_enabled,
            email_verified=email_verified,
            scopes=scopes,
            created_after=created_after,
            created_before=created_before,
            last_login_after=last_login_after,
            last_login_before=last_login_before,
        )
        ordered = (
            select(users).where(*conditions).order_by(users.c.created_at.asc(), users.c.id.asc())
        )

        if search:
            async with session_scope() as session:
                rows = (await session.execute(ordered)).mappings().all()
            matched = [u for u in (_row_to_user(row) for row in rows) if _search_matches(u, search)]
            return matched[offset : offset + limit], len(matched)

        async with session_scope() as session:
            total = int(
                await session.scalar(
                    select(func.count(users.c.id)).select_from(users).where(*conditions)
                )
                or 0
            )
            rows = (await session.execute(ordered.limit(limit).offset(offset))).mappings().all()
        return [_row_to_user(row) for row in rows], total

    async def count(self) -> int:
        async with session_scope() as session:
            total = await session.scalar(select(func.count(users.c.id)).select_from(users))
        return int(total or 0)

    async def get_stats(self) -> Dict[str, int]:
        now = utcnow()
        today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        week_start = today_start - timedelta(days=7)
        month_start = today_start - timedelta(days=30)

        mfa_condition = and_(
            users.c.mfa_enabled.is_(True),
            users.c.mfa_verified.is_(True),
        )
        async with session_scope() as session:
            row = (
                (
                    await session.execute(
                        select(
                            func.count(users.c.id).label("total"),
                            func.count(users.c.id)
                            .filter(users.c.is_active.is_(True))
                            .label("active"),
                            func.count(users.c.id).filter(mfa_condition).label("mfa"),
                            func.count(users.c.id)
                            .filter(users.c.created_at >= today_start)
                            .label("new_today"),
                            func.count(users.c.id)
                            .filter(users.c.created_at >= week_start)
                            .label("new_week"),
                            func.count(users.c.id)
                            .filter(users.c.created_at >= month_start)
                            .label("new_month"),
                        ).select_from(users)
                    )
                )
                .mappings()
                .one()
            )

        total = int(row["total"] or 0)
        active = int(row["active"] or 0)
        return {
            "total": total,
            "active": active,
            "inactive": total - active,
            "mfa": int(row["mfa"] or 0),
            "new_today": int(row["new_today"] or 0),
            "new_week": int(row["new_week"] or 0),
            "new_month": int(row["new_month"] or 0),
        }

    # ------------------------------------------------------------------
    # Convenience: lockout / last-login / password setters
    # ------------------------------------------------------------------

    async def update_last_login(self, user_id: str) -> None:
        now = utcnow()
        async with session_scope() as session:
            await session.execute(
                update(users)
                .where(users.c.id == user_id)
                .values(
                    last_login=now,
                    login_count=users.c.login_count + 1,
                    updated_at=now,
                )
            )

    async def record_failed_login(
        self,
        user_id: str,
        max_attempts: int = 5,
        lockout_duration_minutes: int = 15,
    ) -> Optional[datetime]:
        async with session_scope() as session:
            row = (
                await session.execute(
                    select(
                        users.c.failed_login_attempts,
                        users.c.failed_login_count,
                        users.c.locked_until,
                    )
                    .where(users.c.id == user_id)
                    .with_for_update()
                )
            ).first()
            if row is None:
                return None
            attempts = int(row[0]) + 1
            count = int(row[1]) + 1
            locked_until: Optional[datetime] = row[2]
            now = utcnow()
            if attempts >= max_attempts:
                locked_until = now + timedelta(minutes=lockout_duration_minutes)
            await session.execute(
                update(users)
                .where(users.c.id == user_id)
                .values(
                    failed_login_attempts=attempts,
                    failed_login_count=count,
                    locked_until=locked_until,
                    updated_at=now,
                )
            )
            return locked_until

    async def reset_failed_login_attempts(self, user_id: str) -> None:
        now = utcnow()
        async with session_scope() as session:
            # Skip the no-op UPDATE (and its WAL/row lock) on the common
            # successful-login path where the counters are already clean.
            await session.execute(
                update(users)
                .where(
                    and_(
                        users.c.id == user_id,
                        or_(
                            users.c.failed_login_attempts != 0,
                            users.c.locked_until.is_not(None),
                        ),
                    )
                )
                .values(failed_login_attempts=0, locked_until=None, updated_at=now)
            )

    async def clear_failed_login_attempts(self, user_id: str) -> None:
        now = utcnow()
        async with session_scope() as session:
            await session.execute(
                update(users)
                .where(users.c.id == user_id)
                .values(failed_login_attempts=0, updated_at=now)
            )

    async def is_account_locked(self, user_id: str) -> bool:
        async with session_scope() as session:
            row = (
                await session.execute(select(users.c.locked_until).where(users.c.id == user_id))
            ).first()
            if row is None or row[0] is None:
                return False
            locked_until = row[0]
            now = utcnow()
            if now >= locked_until:
                await session.execute(
                    update(users)
                    .where(users.c.id == user_id)
                    .values(failed_login_attempts=0, locked_until=None, updated_at=now)
                )
                return False
            return True

    async def set_password(
        self,
        user_id: str,
        hashed_password: str,
        require_change: bool = False,
    ) -> Optional[User]:
        now = utcnow()
        async with session_scope() as session:
            row = (
                (await session.execute(select(users).where(users.c.id == user_id)))
                .mappings()
                .first()
            )
            if row is None:
                return None
            user = _row_to_user(row)
            user.hashed_password = hashed_password
            user.password_expired = require_change
            user.password_changed_at = now
            user.updated_at = now
            await session.execute(
                update(users)
                .where(users.c.id == user_id)
                .values(
                    hashed_password=hashed_password,
                    password_expired=require_change,
                    password_changed_at=now,
                    updated_at=now,
                )
            )
            return user
