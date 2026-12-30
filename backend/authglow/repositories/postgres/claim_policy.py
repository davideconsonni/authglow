"""PostgreSQL repository for per-client claim policies (PG-14).

The policy payload (``rules`` list, serialized to JSON with enum values as
strings) is stored in a JSONB column and round-tripped through the Pydantic
``ClientClaimPolicy`` model. One row per ``client_id`` (primary key); ``save``
overwrites the existing policy for that client.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Dict, Optional

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from authglow.models.claim_policy import ClientClaimPolicy
from authglow.repositories.postgres.base import PostgresRepository, session_scope
from authglow.repositories.postgres.models import client_claim_policies_table
from authglow.repositories.protocols import ClientClaimPolicyRepository

if TYPE_CHECKING:
    from authglow.core.config import Settings


def _policy_from_row(row: Any) -> ClientClaimPolicy:
    return ClientClaimPolicy(
        policy_id=row["policy_id"],
        client_id=row["client_id"],
        rules=row["rules"] or [],
        schema_version=row["schema_version"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


class PostgresClientClaimPolicyRepository(PostgresRepository, ClientClaimPolicyRepository):
    """SQL implementation of :class:`ClientClaimPolicyRepository`."""

    def __init__(self, settings: Optional["Settings"] = None) -> None:
        super().__init__(settings=settings)

    @staticmethod
    def _values(policy: ClientClaimPolicy) -> Dict[str, Any]:
        return {
            "client_id": policy.client_id,
            "policy_id": policy.policy_id,
            "rules": policy.model_dump(mode="json")["rules"],
            "schema_version": policy.schema_version,
            "created_at": policy.created_at,
            "updated_at": policy.updated_at,
        }

    async def get_by_client(self, client_id: str) -> Optional[ClientClaimPolicy]:
        async with session_scope() as session:
            row = (
                (
                    await session.execute(
                        select(client_claim_policies_table).where(
                            client_claim_policies_table.c.client_id == client_id
                        )
                    )
                )
                .mappings()
                .first()
            )
        return _policy_from_row(row) if row is not None else None

    async def save(self, policy: ClientClaimPolicy) -> None:
        values = self._values(policy)
        stmt = pg_insert(client_claim_policies_table).values(**values)
        update_cols = {col: stmt.excluded[col] for col in values if col != "client_id"}
        stmt = stmt.on_conflict_do_update(
            index_elements=[client_claim_policies_table.c.client_id],
            set_=update_cols,
        )
        async with session_scope() as session:
            await session.execute(stmt)

    async def delete(self, client_id: str) -> bool:
        async with session_scope() as session:
            result = await session.execute(
                delete(client_claim_policies_table).where(
                    client_claim_policies_table.c.client_id == client_id
                )
            )
            return bool((getattr(result, "rowcount", 0) or 0) > 0)
