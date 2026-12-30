"""PostgreSQL repository for federated identity links (PG-12).

Table ``federated_identities`` has a composite primary key
``(provider_id, external_id)`` mapping to ``user_id`` (per protocol: the
mapping is independent of the ``users`` table; the service links identities
after the local user exists). ``link`` is idempotent for the same user and
raises ``EntityAlreadyExistsError`` when the pair is linked to a different one.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Optional

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from authglow.repositories.exceptions import EntityAlreadyExistsError
from authglow.repositories.postgres.base import PostgresRepository, session_scope
from authglow.repositories.postgres.models import federated_identities_table
from authglow.repositories.protocols import FederatedIdentityRepository

if TYPE_CHECKING:
    from authglow.core.config import Settings


class PostgresFederatedIdentityRepository(PostgresRepository, FederatedIdentityRepository):
    """SQL implementation of :class:`FederatedIdentityRepository`."""

    def __init__(self, settings: Optional["Settings"] = None) -> None:
        super().__init__(settings=settings)

    async def lookup(self, provider_id: str, external_id: str) -> Optional[str]:
        async with session_scope() as session:
            value = await session.scalar(
                select(federated_identities_table.c.user_id).where(
                    (federated_identities_table.c.provider_id == provider_id)
                    & (federated_identities_table.c.external_id == external_id)
                )
            )
        return str(value) if value is not None else None

    async def link(self, user_id: str, provider_id: str, external_id: str) -> None:
        async with session_scope() as session:
            existing = await session.scalar(
                select(federated_identities_table.c.user_id).where(
                    (federated_identities_table.c.provider_id == provider_id)
                    & (federated_identities_table.c.external_id == external_id)
                )
            )
            if existing is not None:
                if str(existing) != user_id:
                    raise EntityAlreadyExistsError(
                        "federated_identity", f"{provider_id}|{external_id}"
                    )
                return
            try:
                await session.execute(
                    federated_identities_table.insert().values(
                        provider_id=provider_id,
                        external_id=external_id,
                        user_id=user_id,
                    )
                )
            except IntegrityError as exc:
                raise EntityAlreadyExistsError(
                    "federated_identity", f"{provider_id}|{external_id}"
                ) from exc

    async def unlink(self, provider_id: str, external_id: str) -> None:
        async with session_scope() as session:
            await session.execute(
                delete(federated_identities_table).where(
                    (federated_identities_table.c.provider_id == provider_id)
                    & (federated_identities_table.c.external_id == external_id)
                )
            )
