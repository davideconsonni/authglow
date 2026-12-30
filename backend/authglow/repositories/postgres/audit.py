"""PostgreSQL repositories for the audit trail (PG-22).

Covers per-user login history, admin actions and security events. Records keep
the same flat dictionary shape as the File backend so services and admin routes
stay backend-agnostic; timestamps are stored as UTC ``TIMESTAMPTZ`` and rendered
back as ISO-8601 strings.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, List, Optional, Tuple
from uuid import uuid4

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from authglow.core.datetime import utcnow
from authglow.core.json_types import JsonDict
from authglow.repositories.postgres.base import PostgresRepository, session_scope
from authglow.repositories.postgres.models import (
    admin_actions_table,
    login_history_table,
    security_events_table,
)
from authglow.repositories.protocols import (
    AdminActionRepository,
    LoginHistoryRepository,
    Record,
    SecurityEventRepository,
)

if TYPE_CHECKING:
    from authglow.core.config import Settings


def _rowcount(result: Any) -> int:
    return int(getattr(result, "rowcount", 0) or 0)


def _parse_timestamp(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _iso(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat()


class PostgresLoginHistoryRepository(PostgresRepository, LoginHistoryRepository):
    """SQL implementation of :class:`LoginHistoryRepository`."""

    def __init__(self, settings: Optional["Settings"] = None) -> None:
        super().__init__(settings=settings)

    @staticmethod
    def _to_record(row: Any) -> Record:
        return {
            "id": row["id"],
            "user_id": row["user_id"],
            "email": row["email"],
            "success": bool(row["success"]),
            "ip_address": row["ip_address"],
            "user_agent": row["user_agent"],
            "failure_reason": row["failure_reason"],
            "timestamp": _iso(row["timestamp"]),
        }

    async def record(
        self,
        *,
        user_id: str,
        email: str,
        success: bool,
        ip_address: Optional[str] = None,
        user_agent: Optional[str] = None,
        failure_reason: Optional[str] = None,
        entry_id: Optional[str] = None,
        timestamp: Optional[str] = None,
    ) -> Record:
        record_id = entry_id or str(uuid4())
        raw_timestamp = timestamp or utcnow().isoformat()
        ts = _parse_timestamp(raw_timestamp)
        values = {
            "id": record_id,
            "user_id": user_id,
            "email": email,
            "success": success,
            "ip_address": ip_address,
            "user_agent": user_agent,
            "failure_reason": failure_reason,
            "timestamp": ts,
        }
        stmt = pg_insert(login_history_table).values(**values)
        stmt = stmt.on_conflict_do_update(
            index_elements=[login_history_table.c.id],
            set_={k: stmt.excluded[k] for k in values if k != "id"},
        )
        async with session_scope() as session:
            await session.execute(stmt)
        return {
            "id": record_id,
            "user_id": user_id,
            "email": email,
            "success": success,
            "ip_address": ip_address,
            "user_agent": user_agent,
            "failure_reason": failure_reason,
            "timestamp": raw_timestamp,
        }

    async def list_for_user(
        self,
        user_id: str,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> Tuple[List[Record], int]:
        async with session_scope() as session:
            total = int(
                (
                    await session.execute(
                        select(func.count())
                        .select_from(login_history_table)
                        .where(login_history_table.c.user_id == user_id)
                    )
                ).scalar_one()
            )
            rows = (
                (
                    await session.execute(
                        select(login_history_table)
                        .where(login_history_table.c.user_id == user_id)
                        .order_by(
                            login_history_table.c.timestamp.desc(),
                            login_history_table.c.id.desc(),
                        )
                        .limit(limit)
                        .offset(offset)
                    )
                )
                .mappings()
                .all()
            )
        return [self._to_record(row) for row in rows], total

    async def cleanup_old(self, user_id: str, cutoff: str) -> int:
        cutoff_dt = _parse_timestamp(cutoff)
        async with session_scope() as session:
            result = await session.execute(
                delete(login_history_table).where(
                    login_history_table.c.user_id == user_id,
                    login_history_table.c.timestamp < cutoff_dt,
                )
            )
            return _rowcount(result)

    async def delete_for_user(self, user_id: str) -> int:
        async with session_scope() as session:
            result = await session.execute(
                delete(login_history_table).where(login_history_table.c.user_id == user_id)
            )
            return _rowcount(result)


class PostgresAdminActionRepository(PostgresRepository, AdminActionRepository):
    """SQL implementation of :class:`AdminActionRepository`."""

    def __init__(self, settings: Optional["Settings"] = None) -> None:
        super().__init__(settings=settings)

    @staticmethod
    def _to_record(row: Any) -> Record:
        return {
            "id": row["id"],
            "admin_user_id": row["admin_user_id"],
            "admin_email": row["admin_email"],
            "action_type": row["action_type"],
            "target_user_id": row["target_user_id"],
            "target_user_email": row["target_user_email"],
            "details": dict(row["details"] or {}),
            "ip_address": row["ip_address"],
            "timestamp": _iso(row["timestamp"]),
        }

    async def record(
        self,
        *,
        admin_user_id: str,
        admin_email: str,
        action_type: str,
        target_user_id: str,
        target_user_email: Optional[str] = None,
        details: Optional[JsonDict] = None,
        ip_address: Optional[str] = None,
    ) -> None:
        values = {
            "id": str(uuid4()),
            "admin_user_id": admin_user_id,
            "admin_email": admin_email,
            "action_type": action_type,
            "target_user_id": target_user_id,
            "target_user_email": target_user_email,
            "details": details or {},
            "ip_address": ip_address,
            "timestamp": utcnow(),
        }
        async with session_scope() as session:
            await session.execute(pg_insert(admin_actions_table).values(**values))

    async def list_for_user(
        self,
        target_user_id: str,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> Tuple[List[Record], int]:
        async with session_scope() as session:
            total = int(
                (
                    await session.execute(
                        select(func.count())
                        .select_from(admin_actions_table)
                        .where(admin_actions_table.c.target_user_id == target_user_id)
                    )
                ).scalar_one()
            )
            rows = (
                (
                    await session.execute(
                        select(admin_actions_table)
                        .where(admin_actions_table.c.target_user_id == target_user_id)
                        .order_by(
                            admin_actions_table.c.timestamp.desc(),
                            admin_actions_table.c.id.desc(),
                        )
                        .limit(limit)
                        .offset(offset)
                    )
                )
                .mappings()
                .all()
            )
        return [self._to_record(row) for row in rows], total

    async def delete_for_user(self, target_user_id: str) -> int:
        async with session_scope() as session:
            result = await session.execute(
                delete(admin_actions_table).where(
                    admin_actions_table.c.target_user_id == target_user_id
                )
            )
            return _rowcount(result)


class PostgresSecurityEventRepository(PostgresRepository, SecurityEventRepository):
    """SQL implementation of :class:`SecurityEventRepository`."""

    def __init__(self, settings: Optional["Settings"] = None) -> None:
        super().__init__(settings=settings)

    @staticmethod
    def _to_record(row: Any) -> Record:
        return {
            "id": row["id"],
            "user_id": row["user_id"],
            "event_type": row["event_type"],
            "email": row["email"],
            "description": row["description"],
            "ip_address": row["ip_address"],
            "metadata": dict(row["metadata"] or {}),
            "timestamp": _iso(row["timestamp"]),
        }

    async def record(
        self,
        *,
        user_id: str,
        event_type: str,
        email: Optional[str] = None,
        description: Optional[str] = None,
        ip_address: Optional[str] = None,
        metadata: Optional[JsonDict] = None,
    ) -> None:
        values = {
            "id": str(uuid4()),
            "user_id": user_id,
            "event_type": event_type,
            "email": email,
            "description": description,
            "ip_address": ip_address,
            "metadata": metadata or {},
            "timestamp": utcnow(),
        }
        async with session_scope() as session:
            await session.execute(pg_insert(security_events_table).values(**values))

    async def list_for_user(
        self,
        user_id: str,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> Tuple[List[Record], int]:
        async with session_scope() as session:
            total = int(
                (
                    await session.execute(
                        select(func.count())
                        .select_from(security_events_table)
                        .where(security_events_table.c.user_id == user_id)
                    )
                ).scalar_one()
            )
            rows = (
                (
                    await session.execute(
                        select(security_events_table)
                        .where(security_events_table.c.user_id == user_id)
                        .order_by(
                            security_events_table.c.timestamp.desc(),
                            security_events_table.c.id.desc(),
                        )
                        .limit(limit)
                        .offset(offset)
                    )
                )
                .mappings()
                .all()
            )
        return [self._to_record(row) for row in rows], total

    async def delete_for_user(self, user_id: str) -> int:
        async with session_scope() as session:
            result = await session.execute(
                delete(security_events_table).where(security_events_table.c.user_id == user_id)
            )
            return _rowcount(result)
