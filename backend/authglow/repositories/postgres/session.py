"""PostgreSQL repositories for MFA/consent sessions and WebAuthn artifacts (PG-18)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, List, Optional

from sqlalchemy import and_, delete, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from authglow.core.datetime import utcnow
from authglow.core.json_types import JsonDict
from authglow.models.passkey import Passkey, PasskeyChallenge
from authglow.models.session import MFASession
from authglow.repositories.postgres.base import PostgresRepository, session_scope
from authglow.repositories.postgres.models import (
    consent_sessions_table,
    mfa_sessions_table,
    passkeys_table,
    webauthn_challenges_table,
)
from authglow.repositories.protocols import (
    PasskeyRepository,
    SessionRepository,
    WebAuthnChallengeRepository,
)

if TYPE_CHECKING:
    from authglow.core.config import Settings


class PostgresSessionRepository(PostgresRepository, SessionRepository):
    """SQL implementation of :class:`SessionRepository`."""

    def __init__(self, settings: Optional["Settings"] = None) -> None:
        super().__init__(settings=settings)

    async def save_mfa_session(self, session: MFASession) -> None:
        values = session.model_dump(mode="python")
        stmt = pg_insert(mfa_sessions_table).values(**values)
        update_cols = {col: stmt.excluded[col] for col in values if col != "token_lookup"}
        stmt = stmt.on_conflict_do_update(
            index_elements=[mfa_sessions_table.c.token_lookup],
            set_=update_cols,
        )
        async with session_scope() as session_db:
            await session_db.execute(stmt)

    async def get_mfa_session(self, token_lookup: str) -> Optional[MFASession]:
        async with session_scope() as session_db:
            row = (
                (
                    await session_db.execute(
                        select(mfa_sessions_table).where(
                            mfa_sessions_table.c.token_lookup == token_lookup
                        )
                    )
                )
                .mappings()
                .first()
            )
        return MFASession(**dict(row)) if row is not None else None

    async def delete_mfa_session(self, token_lookup: str) -> None:
        async with session_scope() as session_db:
            await session_db.execute(
                delete(mfa_sessions_table).where(mfa_sessions_table.c.token_lookup == token_lookup)
            )

    async def save_consent_session(self, data: JsonDict) -> None:
        lookup = data.get("token_lookup")
        if not lookup:
            raise ValueError("consent session data must include 'token_lookup'")
        stmt = pg_insert(consent_sessions_table).values(token_lookup=str(lookup), data=dict(data))
        stmt = stmt.on_conflict_do_update(
            index_elements=[consent_sessions_table.c.token_lookup],
            set_={"data": stmt.excluded.data},
        )
        async with session_scope() as session_db:
            await session_db.execute(stmt)

    async def get_consent_session(self, token_lookup: str) -> Optional[JsonDict]:
        async with session_scope() as session_db:
            value = await session_db.scalar(
                select(consent_sessions_table.c.data).where(
                    consent_sessions_table.c.token_lookup == token_lookup
                )
            )
        return dict(value) if isinstance(value, dict) else None

    async def delete_consent_session(self, token_lookup: str) -> None:
        async with session_scope() as session_db:
            await session_db.execute(
                delete(consent_sessions_table).where(
                    consent_sessions_table.c.token_lookup == token_lookup
                )
            )


def _passkey_from_row(row: Any) -> Passkey:
    return Passkey(
        credential_id=row["credential_id"],
        public_key=row["public_key"],
        sign_count=row["sign_count"],
        transports=list(row["transports"] or []),
        aaguid=row["aaguid"],
        user_id=row["user_id"],
        name=row["name"],
        created_at=row["created_at"],
        last_used_at=row["last_used_at"],
        device_type=row["device_type"],
        backup_eligible=bool(row["backup_eligible"]),
        backup_state=bool(row["backup_state"]),
    )


class PostgresPasskeyRepository(PostgresRepository, PasskeyRepository):
    """SQL implementation of :class:`PasskeyRepository`."""

    def __init__(self, settings: Optional["Settings"] = None) -> None:
        super().__init__(settings=settings)

    @staticmethod
    def _values(passkey: Passkey) -> dict[str, Any]:
        return passkey.model_dump(mode="python")

    async def save(self, passkey: Passkey) -> None:
        values = self._values(passkey)
        stmt = pg_insert(passkeys_table).values(**values)
        update_cols = {
            col: stmt.excluded[col] for col in values if col not in ("user_id", "credential_id")
        }
        stmt = stmt.on_conflict_do_update(
            index_elements=[passkeys_table.c.user_id, passkeys_table.c.credential_id],
            set_=update_cols,
        )
        async with session_scope() as session_db:
            await session_db.execute(stmt)

    async def get(self, user_id: str, credential_id: str) -> Optional[Passkey]:
        async with session_scope() as session_db:
            row = (
                (
                    await session_db.execute(
                        select(passkeys_table).where(
                            and_(
                                passkeys_table.c.user_id == user_id,
                                passkeys_table.c.credential_id == credential_id,
                            )
                        )
                    )
                )
                .mappings()
                .first()
            )
        return _passkey_from_row(row) if row is not None else None

    async def update(self, passkey: Passkey) -> None:
        values = self._values(passkey)
        values.pop("user_id", None)
        values.pop("credential_id", None)
        async with session_scope() as session_db:
            result = await session_db.execute(
                update(passkeys_table)
                .where(
                    and_(
                        passkeys_table.c.user_id == passkey.user_id,
                        passkeys_table.c.credential_id == passkey.credential_id,
                    )
                )
                .values(**values)
            )
            if int(getattr(result, "rowcount", 0) or 0) == 0:
                raise FileNotFoundError(
                    f"Passkey {passkey.credential_id} for user {passkey.user_id} not found"
                )

    async def delete(self, user_id: str, credential_id: str) -> bool:
        async with session_scope() as session_db:
            result = await session_db.execute(
                delete(passkeys_table).where(
                    and_(
                        passkeys_table.c.user_id == user_id,
                        passkeys_table.c.credential_id == credential_id,
                    )
                )
            )
            return int(getattr(result, "rowcount", 0) or 0) > 0

    async def list_for_user(self, user_id: str) -> List[Passkey]:
        async with session_scope() as session_db:
            rows = (
                (
                    await session_db.execute(
                        select(passkeys_table)
                        .where(passkeys_table.c.user_id == user_id)
                        .order_by(passkeys_table.c.created_at.desc())
                    )
                )
                .mappings()
                .all()
            )
        return [_passkey_from_row(row) for row in rows]


class PostgresWebAuthnChallengeRepository(PostgresRepository, WebAuthnChallengeRepository):
    """SQL implementation of :class:`WebAuthnChallengeRepository`."""

    def __init__(self, settings: Optional["Settings"] = None) -> None:
        super().__init__(settings=settings)

    async def save(self, challenge: PasskeyChallenge) -> None:
        values = challenge.model_dump(mode="python")
        stmt = pg_insert(webauthn_challenges_table).values(**values)
        stmt = stmt.on_conflict_do_update(
            index_elements=[webauthn_challenges_table.c.challenge],
            set_={
                "user_id": stmt.excluded.user_id,
                "expires_at": stmt.excluded.expires_at,
                "type": stmt.excluded.type,
            },
        )
        async with session_scope() as session_db:
            await session_db.execute(stmt)

    async def get(self, challenge: str) -> Optional[PasskeyChallenge]:
        async with session_scope() as session_db:
            row = (
                (
                    await session_db.execute(
                        select(webauthn_challenges_table).where(
                            webauthn_challenges_table.c.challenge == challenge
                        )
                    )
                )
                .mappings()
                .first()
            )
            if row is None:
                return None
            parsed = PasskeyChallenge(**dict(row))
            if parsed.expires_at < utcnow():
                await session_db.execute(
                    delete(webauthn_challenges_table).where(
                        webauthn_challenges_table.c.challenge == challenge
                    )
                )
                return None
            return parsed

    async def delete(self, challenge: str) -> None:
        async with session_scope() as session_db:
            await session_db.execute(
                delete(webauthn_challenges_table).where(
                    webauthn_challenges_table.c.challenge == challenge
                )
            )
