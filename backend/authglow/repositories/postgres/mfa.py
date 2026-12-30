"""PostgreSQL repositories for backup codes, attempts and trusted devices (PG-18)."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any, List, Optional

from sqlalchemy import Text, and_, cast, delete, literal, select, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import insert as pg_insert

from authglow.core.datetime import utcnow
from authglow.models.mfa import BackupCodeAttempt, BackupCodes, TrustedDevice
from authglow.repositories.postgres.base import PostgresRepository, session_scope
from authglow.repositories.postgres.models import (
    backup_code_attempts_table,
    backup_codes_table,
    trusted_devices_table,
)
from authglow.repositories.protocols import (
    BackupCodeAttemptRepository,
    BackupCodeRepository,
    TrustedDeviceRepository,
)

if TYPE_CHECKING:
    from authglow.core.config import Settings


class PostgresBackupCodeRepository(PostgresRepository, BackupCodeRepository):
    """SQL implementation of :class:`BackupCodeRepository`."""

    def __init__(self, settings: Optional["Settings"] = None) -> None:
        super().__init__(settings=settings)

    async def save(self, codes: BackupCodes) -> None:
        values = {
            "user_id": codes.user_id,
            "codes": list(codes.codes),
            "created_at": codes.created_at,
            "used_count": codes.used_count,
        }
        stmt = pg_insert(backup_codes_table).values(**values)
        stmt = stmt.on_conflict_do_update(
            index_elements=[backup_codes_table.c.user_id],
            set_={
                "codes": stmt.excluded.codes,
                "created_at": stmt.excluded.created_at,
                "used_count": stmt.excluded.used_count,
            },
        )
        async with session_scope() as session:
            await session.execute(stmt)

    async def get(self, user_id: str) -> Optional[BackupCodes]:
        async with session_scope() as session:
            row = (
                (
                    await session.execute(
                        select(backup_codes_table).where(backup_codes_table.c.user_id == user_id)
                    )
                )
                .mappings()
                .first()
            )
        if row is None:
            return None
        return BackupCodes(
            user_id=row["user_id"],
            codes=list(row["codes"] or []),
            created_at=row["created_at"],
            used_count=row["used_count"],
        )

    async def delete(self, user_id: str) -> None:
        async with session_scope() as session:
            await session.execute(
                delete(backup_codes_table).where(backup_codes_table.c.user_id == user_id)
            )

    async def use_code(self, user_id: str, code_hash: str) -> bool:
        contains = backup_codes_table.c.codes.op("@>")(
            cast(literal(json.dumps([code_hash])), JSONB)
        )
        remove = backup_codes_table.c.codes.op("-")(cast(literal(code_hash), Text))
        async with session_scope() as session:
            result = await session.execute(
                update(backup_codes_table)
                .where(and_(backup_codes_table.c.user_id == user_id, contains))
                .values(
                    codes=remove,
                    used_count=backup_codes_table.c.used_count + 1,
                )
            )
            rowcount = getattr(result, "rowcount", 0) or 0
            return int(rowcount) > 0


class PostgresBackupCodeAttemptRepository(PostgresRepository, BackupCodeAttemptRepository):
    """SQL implementation of :class:`BackupCodeAttemptRepository`."""

    def __init__(self, settings: Optional["Settings"] = None) -> None:
        super().__init__(settings=settings)

    async def get(self, user_id: str) -> Optional[BackupCodeAttempt]:
        async with session_scope() as session:
            row = (
                (
                    await session.execute(
                        select(backup_code_attempts_table).where(
                            backup_code_attempts_table.c.user_id == user_id
                        )
                    )
                )
                .mappings()
                .first()
            )
        if row is None:
            return None
        return BackupCodeAttempt(**dict(row))

    async def save(self, attempts: BackupCodeAttempt) -> None:
        values = attempts.model_dump(mode="python")
        stmt = pg_insert(backup_code_attempts_table).values(**values)
        stmt = stmt.on_conflict_do_update(
            index_elements=[backup_code_attempts_table.c.user_id],
            set_={
                "failed_attempts": stmt.excluded.failed_attempts,
                "locked_until": stmt.excluded.locked_until,
                "last_attempt_at": stmt.excluded.last_attempt_at,
            },
        )
        async with session_scope() as session:
            await session.execute(stmt)

    async def delete(self, user_id: str) -> None:
        async with session_scope() as session:
            await session.execute(
                delete(backup_code_attempts_table).where(
                    backup_code_attempts_table.c.user_id == user_id
                )
            )


def _device_from_row(row: Any) -> TrustedDevice:
    return TrustedDevice(**dict(row))


class PostgresTrustedDeviceRepository(PostgresRepository, TrustedDeviceRepository):
    """SQL implementation of :class:`TrustedDeviceRepository`."""

    def __init__(self, settings: Optional["Settings"] = None) -> None:
        super().__init__(settings=settings)

    async def add(self, device: TrustedDevice) -> None:
        values = device.model_dump(mode="python")
        async with session_scope() as session:
            await session.execute(pg_insert(trusted_devices_table).values(**values))

    async def get(self, device_id: str) -> Optional[TrustedDevice]:
        async with session_scope() as session:
            row = (
                (
                    await session.execute(
                        select(trusted_devices_table).where(trusted_devices_table.c.id == device_id)
                    )
                )
                .mappings()
                .first()
            )
        return _device_from_row(row) if row is not None else None

    async def update(self, device: TrustedDevice) -> None:
        values = device.model_dump(mode="python")
        values.pop("id", None)
        async with session_scope() as session:
            await session.execute(
                update(trusted_devices_table)
                .where(trusted_devices_table.c.id == device.id)
                .values(**values)
            )

    async def delete(self, device_id: str) -> bool:
        async with session_scope() as session:
            result = await session.execute(
                delete(trusted_devices_table).where(trusted_devices_table.c.id == device_id)
            )
            return int(getattr(result, "rowcount", 0) or 0) > 0

    async def list_for_user(self, user_id: str) -> List[TrustedDevice]:
        now = utcnow()
        async with session_scope() as session:
            rows = (
                (
                    await session.execute(
                        select(trusted_devices_table)
                        .where(
                            and_(
                                trusted_devices_table.c.user_id == user_id,
                                trusted_devices_table.c.expires_at > now,
                            )
                        )
                        .order_by(trusted_devices_table.c.created_at.desc())
                    )
                )
                .mappings()
                .all()
            )
        return [_device_from_row(row) for row in rows]

    async def find_trusted(self, user_id: str, fingerprint: str) -> Optional[TrustedDevice]:
        now = utcnow()
        async with session_scope() as session:
            row = (
                (
                    await session.execute(
                        select(trusted_devices_table)
                        .where(
                            and_(
                                trusted_devices_table.c.user_id == user_id,
                                trusted_devices_table.c.device_fingerprint == fingerprint,
                                trusted_devices_table.c.expires_at > now,
                            )
                        )
                        .limit(1)
                    )
                )
                .mappings()
                .first()
            )
        return _device_from_row(row) if row is not None else None

    async def cleanup_expired(self) -> int:
        now = utcnow()
        async with session_scope() as session:
            result = await session.execute(
                delete(trusted_devices_table).where(trusted_devices_table.c.expires_at <= now)
            )
            return int(getattr(result, "rowcount", 0) or 0)
