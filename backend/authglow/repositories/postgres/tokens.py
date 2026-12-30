"""PostgreSQL repositories for verification/reset tokens and CSRF tokens (PG-20)."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any, Dict, List, Optional

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from authglow.core.crypto import reset_code_lookup_key
from authglow.core.datetime import utcnow
from authglow.core.json_types import JsonDict
from authglow.models.email_verification import EmailVerificationToken
from authglow.models.password_reset import PasswordResetToken
from authglow.models.phone_verification import PhoneVerificationToken
from authglow.repositories.postgres.base import PostgresRepository, session_scope
from authglow.repositories.postgres.models import (
    csrf_tokens_table,
    email_verifications_table,
    password_resets_table,
    phone_verifications_table,
)
from authglow.repositories.protocols import (
    CSRFTokenRepository,
    EmailVerificationRepository,
    PasswordResetRepository,
    PhoneVerificationRepository,
)

if TYPE_CHECKING:
    from authglow.core.config import Settings


def _rowcount(result: Any) -> int:
    return int(getattr(result, "rowcount", 0) or 0)


class PostgresEmailVerificationRepository(PostgresRepository, EmailVerificationRepository):
    """SQL implementation of :class:`EmailVerificationRepository`."""

    def __init__(self, settings: Optional["Settings"] = None) -> None:
        super().__init__(settings=settings)

    async def create(self, token: EmailVerificationToken) -> None:
        values = token.model_dump(mode="python")
        stmt = pg_insert(email_verifications_table).values(**values)
        update_cols = {col: stmt.excluded[col] for col in values if col != "code_lookup"}
        stmt = stmt.on_conflict_do_update(
            index_elements=[email_verifications_table.c.code_lookup],
            set_=update_cols,
        )
        async with session_scope() as session:
            await session.execute(stmt)

    async def get_by_lookup(self, code_lookup: str) -> Optional[EmailVerificationToken]:
        async with session_scope() as session:
            row = (
                (
                    await session.execute(
                        select(email_verifications_table).where(
                            email_verifications_table.c.code_lookup == code_lookup
                        )
                    )
                )
                .mappings()
                .first()
            )
        return EmailVerificationToken(**dict(row)) if row is not None else None

    async def update(self, token: EmailVerificationToken) -> None:
        values = token.model_dump(mode="python")
        values.pop("code_lookup", None)
        async with session_scope() as session:
            await session.execute(
                update(email_verifications_table)
                .where(email_verifications_table.c.code_lookup == token.code_lookup)
                .values(**values)
            )

    async def delete(self, code_lookup: str) -> None:
        async with session_scope() as session:
            await session.execute(
                delete(email_verifications_table).where(
                    email_verifications_table.c.code_lookup == code_lookup
                )
            )

    async def cleanup_expired(self) -> int:
        async with session_scope() as session:
            result = await session.execute(
                delete(email_verifications_table).where(
                    email_verifications_table.c.expires_at < utcnow()
                )
            )
            return _rowcount(result)


class PostgresPhoneVerificationRepository(PostgresRepository, PhoneVerificationRepository):
    """SQL implementation of :class:`PhoneVerificationRepository`."""

    def __init__(self, settings: Optional["Settings"] = None) -> None:
        super().__init__(settings=settings)

    async def create(self, token: PhoneVerificationToken) -> None:
        values = token.model_dump(mode="python")
        stmt = pg_insert(phone_verifications_table).values(**values)
        update_cols = {col: stmt.excluded[col] for col in values if col != "code_lookup"}
        stmt = stmt.on_conflict_do_update(
            index_elements=[phone_verifications_table.c.code_lookup],
            set_=update_cols,
        )
        async with session_scope() as session:
            await session.execute(stmt)

    async def get_by_lookup(self, code_lookup: str) -> Optional[PhoneVerificationToken]:
        async with session_scope() as session:
            row = (
                (
                    await session.execute(
                        select(phone_verifications_table).where(
                            phone_verifications_table.c.code_lookup == code_lookup
                        )
                    )
                )
                .mappings()
                .first()
            )
        return PhoneVerificationToken(**dict(row)) if row is not None else None

    async def update(self, token: PhoneVerificationToken) -> None:
        values = token.model_dump(mode="python")
        values.pop("code_lookup", None)
        async with session_scope() as session:
            await session.execute(
                update(phone_verifications_table)
                .where(phone_verifications_table.c.code_lookup == token.code_lookup)
                .values(**values)
            )

    async def delete(self, code_lookup: str) -> None:
        async with session_scope() as session:
            await session.execute(
                delete(phone_verifications_table).where(
                    phone_verifications_table.c.code_lookup == code_lookup
                )
            )

    async def list_for_phone(self, phone: str) -> List[PhoneVerificationToken]:
        async with session_scope() as session:
            rows = (
                (
                    await session.execute(
                        select(phone_verifications_table).where(
                            phone_verifications_table.c.phone == phone
                        )
                    )
                )
                .mappings()
                .all()
            )
        return [PhoneVerificationToken(**dict(row)) for row in rows]

    async def cleanup_expired(self) -> int:
        async with session_scope() as session:
            result = await session.execute(
                delete(phone_verifications_table).where(
                    phone_verifications_table.c.expires_at < utcnow()
                )
            )
            return _rowcount(result)


class PostgresPasswordResetRepository(PostgresRepository, PasswordResetRepository):
    """SQL implementation of :class:`PasswordResetRepository`."""

    _GRACE_HOURS = 24

    def __init__(self, settings: Optional["Settings"] = None) -> None:
        super().__init__(settings=settings)

    def _values(self, token: PasswordResetToken) -> Dict[str, Any]:
        data = token.model_dump(mode="python")
        code_lookup = (
            reset_code_lookup_key(self.settings.secret_key, token.reset_code)
            if token.reset_code
            else None
        )
        data["code_lookup"] = code_lookup
        return data

    async def create(self, token: PasswordResetToken) -> None:
        values = self._values(token)
        stmt = pg_insert(password_resets_table).values(**values)
        update_cols = {col: stmt.excluded[col] for col in values if col != "token_lookup"}
        stmt = stmt.on_conflict_do_update(
            index_elements=[password_resets_table.c.token_lookup],
            set_=update_cols,
        )
        async with session_scope() as session:
            await session.execute(stmt)

    async def get_by_token_lookup(self, token_lookup: str) -> Optional[PasswordResetToken]:
        async with session_scope() as session:
            row = (
                (
                    await session.execute(
                        select(password_resets_table).where(
                            password_resets_table.c.token_lookup == token_lookup
                        )
                    )
                )
                .mappings()
                .first()
            )
        return self._token_from_row(row) if row is not None else None

    async def get_by_code_lookup(self, code_lookup: str) -> Optional[PasswordResetToken]:
        async with session_scope() as session:
            row = (
                (
                    await session.execute(
                        select(password_resets_table).where(
                            password_resets_table.c.code_lookup == code_lookup
                        )
                    )
                )
                .mappings()
                .first()
            )
        return self._token_from_row(row) if row is not None else None

    @staticmethod
    def _token_from_row(row: Any) -> PasswordResetToken:
        data = {k: v for k, v in dict(row).items() if k != "code_lookup"}
        return PasswordResetToken(**data)

    async def update(self, token: PasswordResetToken) -> None:
        values = self._values(token)
        values.pop("token_lookup", None)
        async with session_scope() as session:
            await session.execute(
                update(password_resets_table)
                .where(password_resets_table.c.token_lookup == token.token_lookup)
                .values(**values)
            )

    async def delete_by_token_lookup(self, token_lookup: str) -> bool:
        async with session_scope() as session:
            result = await session.execute(
                delete(password_resets_table).where(
                    password_resets_table.c.token_lookup == token_lookup
                )
            )
            return _rowcount(result) > 0

    async def list_for_user(
        self, user_id: str, active_only: bool = True
    ) -> List[PasswordResetToken]:
        conditions: List[Any] = [password_resets_table.c.user_id == user_id]
        if active_only:
            conditions.append(password_resets_table.c.is_used.is_(False))
            conditions.append(password_resets_table.c.expires_at > utcnow())
        async with session_scope() as session:
            rows = (
                (
                    await session.execute(
                        select(password_resets_table)
                        .where(*conditions)
                        .order_by(password_resets_table.c.created_at.desc())
                    )
                )
                .mappings()
                .all()
            )
        return [self._token_from_row(row) for row in rows]

    async def list_all(
        self, active_only: bool = False, limit: int = 100, offset: int = 0
    ) -> List[PasswordResetToken]:
        conditions: List[Any] = []
        if active_only:
            conditions.append(password_resets_table.c.is_used.is_(False))
            conditions.append(password_resets_table.c.expires_at > utcnow())
        async with session_scope() as session:
            rows = (
                (
                    await session.execute(
                        select(password_resets_table)
                        .where(*conditions)
                        .order_by(password_resets_table.c.created_at.desc())
                        .limit(limit)
                        .offset(offset)
                    )
                )
                .mappings()
                .all()
            )
        return [self._token_from_row(row) for row in rows]

    async def cleanup_expired(self) -> int:
        from datetime import timedelta

        cutoff = utcnow() - timedelta(hours=self._GRACE_HOURS)
        async with session_scope() as session:
            result = await session.execute(
                delete(password_resets_table).where(
                    or_(
                        password_resets_table.c.is_used.is_(True),
                        password_resets_table.c.expires_at < cutoff,
                    )
                )
            )
            return _rowcount(result)

    async def stats(self) -> Dict[str, int]:
        now = utcnow()
        async with session_scope() as session:
            row = (
                (
                    await session.execute(
                        select(
                            func.count(password_resets_table.c.token_lookup).label("total"),
                            func.count(password_resets_table.c.token_lookup)
                            .filter(password_resets_table.c.is_used.is_(False))
                            .filter(password_resets_table.c.expires_at > now)
                            .label("active"),
                            func.count(password_resets_table.c.token_lookup)
                            .filter(password_resets_table.c.is_used.is_(False))
                            .filter(password_resets_table.c.expires_at <= now)
                            .label("expired"),
                            func.count(password_resets_table.c.token_lookup)
                            .filter(password_resets_table.c.is_used.is_(True))
                            .label("used"),
                        ).select_from(password_resets_table)
                    )
                )
                .mappings()
                .one()
            )
        return {
            "total": int(row["total"] or 0),
            "active": int(row["active"] or 0),
            "expired": int(row["expired"] or 0),
            "used": int(row["used"] or 0),
        }


class PostgresCSRFTokenRepository(PostgresRepository, CSRFTokenRepository):
    """SQL implementation of :class:`CSRFTokenRepository`."""

    def __init__(self, settings: Optional["Settings"] = None) -> None:
        super().__init__(settings=settings)

    async def save(
        self,
        session_lookup: str,
        token_hash: str,
        expires_at: float,
        created_at: float,
    ) -> None:
        stmt = pg_insert(csrf_tokens_table).values(
            session_lookup=session_lookup,
            token_hash=token_hash,
            expires_at=expires_at,
            created_at=created_at,
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=[csrf_tokens_table.c.session_lookup],
            set_={
                "token_hash": stmt.excluded.token_hash,
                "expires_at": stmt.excluded.expires_at,
                "created_at": stmt.excluded.created_at,
            },
        )
        async with session_scope() as session:
            await session.execute(stmt)

    async def get(self, session_lookup: str) -> Optional[JsonDict]:
        async with session_scope() as session:
            row = (
                (
                    await session.execute(
                        select(csrf_tokens_table).where(
                            csrf_tokens_table.c.session_lookup == session_lookup
                        )
                    )
                )
                .mappings()
                .first()
            )
        if row is None:
            return None
        return {
            "token_hash": row["token_hash"],
            "expires_at": row["expires_at"],
            "created_at": row["created_at"],
        }

    async def delete(self, session_lookup: str) -> None:
        async with session_scope() as session:
            await session.execute(
                delete(csrf_tokens_table).where(
                    csrf_tokens_table.c.session_lookup == session_lookup
                )
            )

    async def cleanup_expired(self) -> None:
        async with session_scope() as session:
            await session.execute(
                delete(csrf_tokens_table).where(csrf_tokens_table.c.expires_at < time.time())
            )
