"""PostgreSQL repository for per-API-key claim policies (PG-14)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Dict, Optional

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from authglow.models.api_key_claim_policy import APIKeyClaimPolicy
from authglow.repositories.postgres.base import PostgresRepository, session_scope
from authglow.repositories.postgres.models import api_key_claim_policies_table
from authglow.repositories.protocols import APIKeyClaimPolicyRepository

if TYPE_CHECKING:
    from authglow.core.config import Settings


def _policy_from_row(row: Any) -> APIKeyClaimPolicy:
    return APIKeyClaimPolicy(
        policy_id=row["policy_id"],
        api_key_id=row["api_key_id"],
        rules=row["rules"] or [],
        schema_version=row["schema_version"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


class PostgresAPIKeyClaimPolicyRepository(PostgresRepository, APIKeyClaimPolicyRepository):
    """SQL implementation of :class:`APIKeyClaimPolicyRepository`."""

    def __init__(self, settings: Optional["Settings"] = None) -> None:
        super().__init__(settings=settings)

    @staticmethod
    def _values(policy: APIKeyClaimPolicy) -> Dict[str, Any]:
        return {
            "api_key_id": policy.api_key_id,
            "policy_id": policy.policy_id,
            "rules": policy.model_dump(mode="json")["rules"],
            "schema_version": policy.schema_version,
            "created_at": policy.created_at,
            "updated_at": policy.updated_at,
        }

    async def get_by_api_key(self, api_key_id: str) -> Optional[APIKeyClaimPolicy]:
        async with session_scope() as session:
            row = (
                (
                    await session.execute(
                        select(api_key_claim_policies_table).where(
                            api_key_claim_policies_table.c.api_key_id == api_key_id
                        )
                    )
                )
                .mappings()
                .first()
            )
        return _policy_from_row(row) if row is not None else None

    async def save(self, policy: APIKeyClaimPolicy) -> None:
        values = self._values(policy)
        stmt = pg_insert(api_key_claim_policies_table).values(**values)
        update_cols = {col: stmt.excluded[col] for col in values if col != "api_key_id"}
        stmt = stmt.on_conflict_do_update(
            index_elements=[api_key_claim_policies_table.c.api_key_id],
            set_=update_cols,
        )
        async with session_scope() as session:
            await session.execute(stmt)

    async def delete(self, api_key_id: str) -> bool:
        async with session_scope() as session:
            result = await session.execute(
                delete(api_key_claim_policies_table).where(
                    api_key_claim_policies_table.c.api_key_id == api_key_id
                )
            )
            return bool((getattr(result, "rowcount", 0) or 0) > 0)
