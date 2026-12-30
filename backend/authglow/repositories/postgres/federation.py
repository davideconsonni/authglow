"""PostgreSQL repository for external OIDC IdP configurations (PG-14)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Dict, List, Optional

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError

from authglow.core.datetime import utcnow
from authglow.core.json_types import JsonDict
from authglow.models.federation import ExternalIdpConfig
from authglow.repositories.exceptions import EntityAlreadyExistsError
from authglow.repositories.postgres.base import PostgresRepository, session_scope
from authglow.repositories.postgres.models import federation_providers_table
from authglow.repositories.protocols import FederationProviderRepository

if TYPE_CHECKING:
    from authglow.core.config import Settings


def _provider_from_row(row: Any) -> ExternalIdpConfig:
    return ExternalIdpConfig(
        id=row["id"],
        label=row["label"],
        description=row["description"],
        issuer=row["issuer"],
        client_id=row["client_id"],
        client_secret=row["client_secret"],
        scopes=list(row["scopes"] or []),
        icon_uri=row["icon_uri"],
        logo_uri=row["logo_uri"],
        enabled=bool(row["enabled"]),
        auth_levels=row["auth_levels"],
        visible_contexts=list(row["visible_contexts"] or []),
        claims_mapping=dict(row["claims_mapping"] or {}),
        rate_limit_per_minute=row["rate_limit_per_minute"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        created_by=row["created_by"],
    )


class PostgresFederationProviderRepository(PostgresRepository, FederationProviderRepository):
    """SQL implementation of :class:`FederationProviderRepository`."""

    def __init__(self, settings: Optional["Settings"] = None) -> None:
        super().__init__(settings=settings)

    @staticmethod
    def _values(provider: ExternalIdpConfig) -> Dict[str, Any]:
        return provider.model_dump()

    async def create(self, provider: ExternalIdpConfig) -> None:
        provider.created_at = utcnow()
        provider.updated_at = utcnow()
        values = self._values(provider)
        async with session_scope() as session:
            try:
                await session.execute(pg_insert(federation_providers_table).values(**values))
            except IntegrityError as exc:
                raise EntityAlreadyExistsError("federation_provider", provider.id) from exc

    async def get_by_id(self, provider_id: str) -> Optional[ExternalIdpConfig]:
        async with session_scope() as session:
            row = (
                (
                    await session.execute(
                        select(federation_providers_table).where(
                            federation_providers_table.c.id == provider_id
                        )
                    )
                )
                .mappings()
                .first()
            )
        return _provider_from_row(row) if row is not None else None

    async def update(self, provider_id: str, updates: JsonDict) -> Optional[ExternalIdpConfig]:
        async with session_scope() as session:
            row = (
                (
                    await session.execute(
                        select(federation_providers_table).where(
                            federation_providers_table.c.id == provider_id
                        )
                    )
                )
                .mappings()
                .first()
            )
            if row is None:
                return None
            provider = _provider_from_row(row)
            for key, value in updates.items():
                if value is not None:
                    setattr(provider, key, value)
            provider.updated_at = utcnow()
            values = self._values(provider)
            values.pop("id", None)
            await session.execute(
                update(federation_providers_table)
                .where(federation_providers_table.c.id == provider_id)
                .values(**values)
            )
            return provider

    async def delete(self, provider_id: str) -> bool:
        async with session_scope() as session:
            result = await session.execute(
                delete(federation_providers_table).where(
                    federation_providers_table.c.id == provider_id
                )
            )
            return bool((getattr(result, "rowcount", 0) or 0) > 0)

    async def list(self, enabled_only: bool = False) -> List[ExternalIdpConfig]:
        stmt = select(federation_providers_table).order_by(
            federation_providers_table.c.created_at.asc(),
            federation_providers_table.c.id.asc(),
        )
        if enabled_only:
            stmt = stmt.where(federation_providers_table.c.enabled.is_(True))
        async with session_scope() as session:
            rows = (await session.execute(stmt)).mappings().all()
        return [_provider_from_row(row) for row in rows]
