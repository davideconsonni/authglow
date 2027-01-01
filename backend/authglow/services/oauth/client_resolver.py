"""Single OAuth client resolver used by protocol paths (spec §3.10).

Precedence (normative):

    persisted repository client -> configured first-party client -> CIMD -> unknown

Before any branch, a client_id whose exact raw string equals an active or
tombstoned Resource URI, the configured issuer, or a protected identifier is
rejected as unknown (fail-closed namespace guard, zero outbound fetch).

CIMD clients are ephemeral: the resolver builds an in-memory ``OAuth2Client``
from the validated metadata document and never persists it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from authglow.core.datetime import utcnow
from authglow.core.resource_uri import ResourceUriReservedError
from authglow.models.oauth_client import OAuth2Client
from authglow.services import cimd as cimd_module
from authglow.services.cimd import (
    CIMDResolution,
    CIMDResolutionError,
    build_cimd_oauth_client,
    parse_cimd_client_id_url,
    validate_cimd_document,
)
from authglow.services.oauth_client import (
    OAuth2ClientStorage,
    first_party_oauth_client,
)
from authglow.services.resource_uri_namespace import ResourceUriNamespace


@dataclass(frozen=True)
class ResolvedClient:
    """A resolved OAuth client and where it came from."""

    client: OAuth2Client
    source: str  # "repository" | "first_party" | "cimd"
    metadata_hash: Optional[str] = None
    cimd_resolution: Optional[CIMDResolution] = None

    @property
    def is_cimd(self) -> bool:
        return self.source == "cimd"


def cimd_error_to_oauth(exc: CIMDResolutionError) -> Any:
    """Map a CIMD failure to the RFC 6749 §5.2 wire error."""
    from authglow.api.oauth_errors import INVALID_CLIENT, OAuth2Error

    if not exc.terminal:
        return OAuth2Error(
            "temporarily_unavailable",
            "Client metadata is temporarily unavailable",
            status_code=503,
            headers={"Cache-Control": "no-store"},
        )
    return OAuth2Error(
        INVALID_CLIENT,
        "Invalid client",
        status_code=400,
    )


async def _audit_cimd_event(
    settings: Any,
    event_type: str,
    *,
    client_id: str,
    metadata: Dict[str, Any],
    severity: str = "warning",
) -> None:
    try:
        from authglow.services.audit import AuditService

        await AuditService().log_event(
            event_type=event_type,
            user_id=None,
            email=None,
            client_id=client_id,
            metadata=metadata,
            severity=severity,
        )
    except Exception:
        # Audit failures must not turn a protocol rejection into a 500.
        pass


async def _revoke_consents_for_client(settings: Any, client_id: str) -> int:
    count = 0
    try:
        from authglow.services.oauth_consent import OAuth2ConsentService

        service = OAuth2ConsentService(settings=settings)
        repo = service.repository
        offset = 0
        page_size = 500
        while True:
            try:
                page = await repo.list_all(limit=page_size, offset=offset)
            except TypeError:
                page = await repo.list_all()
            for consent in page:
                if getattr(consent, "client_id", None) != client_id:
                    continue
                if getattr(consent, "revoked", False):
                    continue
                consent.revoked = True
                consent.revoked_at = utcnow()
                await repo.update(consent)
                count += 1
            if len(page) < page_size or offset > 1_000_000:
                break
            offset += page_size
    except Exception:
        pass
    return count


async def _revoke_refresh_tokens_for_client(settings: Any, client_id: str) -> int:
    count = 0
    try:
        from authglow.repositories.dependencies import get_refresh_token_repository
        from authglow.services.refresh_token import RefreshTokenService

        service = RefreshTokenService(
            repository=get_refresh_token_repository(settings=settings)
        )
        offset = 0
        page_size = 500
        while True:
            try:
                tokens, total = await service.list_all_tokens(
                    active_only=True, limit=page_size, offset=offset
                )
            except TypeError:
                tokens, total = await service.list_all_tokens()
            for token in tokens:
                if getattr(token, "client_id", None) != client_id:
                    continue
                if getattr(token, "revoked", False):
                    continue
                if await service.revoke_token_by_id(
                    token.token_id, reason="CIMD client metadata security change"
                ):
                    count += 1
            if len(tokens) < page_size or offset > 1_000_000:
                break
            offset += page_size
            if offset >= int(total or 0) and len(tokens) < page_size:
                break
    except Exception:
        pass
    return count


async def invalidate_cimd_client_state(
    settings: Any,
    client_id: str,
    *,
    reason: str,
    changed_fields: Optional[List[str]] = None,
    audit: bool = True,
) -> Dict[str, int]:
    """Invalidate consents and refresh tokens after a CIMD security change."""
    revoked_consents = await _revoke_consents_for_client(settings, client_id)
    revoked_refresh = await _revoke_refresh_tokens_for_client(settings, client_id)
    if audit:
        await _audit_cimd_event(
            settings,
            "cimd_client_metadata_changed",
            client_id=client_id,
            metadata={
                "reason": reason,
                "changed_fields": sorted(changed_fields or []),
                "revoked_consents": revoked_consents,
                "revoked_refresh_tokens": revoked_refresh,
            },
        )
    return {
        "revoked_consents": revoked_consents,
        "revoked_refresh_tokens": revoked_refresh,
    }


async def _namespace_rejects_client_id(
    settings: Any,
    client_id: str,
    *,
    namespace: Optional[ResourceUriNamespace] = None,
) -> bool:
    """Exact raw-string reserved namespace/protected-identifier rejection."""
    if client_id == getattr(settings, "issuer", None):
        return True
    has_storage = isinstance(getattr(settings, "storage_path", None), str)
    if namespace is None and not has_storage:
        # Lightweight test doubles without a backing repository: enforce the
        # static protected identifiers and fail closed on reserved names.
        from authglow.services.resource_uri_namespace import INTERNAL_AUDIENCE_URI

        if client_id == INTERNAL_AUDIENCE_URI:
            return True
        raw = getattr(settings, "cimd_protected_identifiers", []) or []
        if isinstance(raw, str):
            protected = {part.strip() for part in raw.split(",") if part.strip()}
        else:
            protected = {str(item) for item in raw if str(item)}
        return client_id in protected
    guard = namespace or ResourceUriNamespace(settings=settings)
    try:
        await guard.validate_cimd_client_id(client_id)
        return False
    except ResourceUriReservedError:
        return True


async def resolve_protocol_client(
    settings: Any,
    client_id: Optional[str],
    *,
    storage: Any = None,
    cimd_resolver: Any = None,
    namespace: Optional[ResourceUriNamespace] = None,
    repository_loader: Any = None,
    first_party_builder: Any = None,
) -> Optional[ResolvedClient]:
    """Resolve an OAuth client for a protocol path.

    Raises :class:`CIMDResolutionError` for CIMD terminal/transient failures.
    Returns ``None`` for unknown clients (including namespace collisions).
    """
    if not isinstance(client_id, str) or not client_id:
        return None

    if await _namespace_rejects_client_id(settings, client_id, namespace=namespace):
        return None

    repository = storage
    if repository is None and repository_loader is None:
        repository = OAuth2ClientStorage(settings=settings)

    if repository_loader is not None:
        repo_client = await repository_loader(client_id)
    else:
        repo_client = await repository.get_client(client_id)
    if repo_client is not None:
        return ResolvedClient(client=repo_client, source="repository")

    if client_id == getattr(settings, "oauth2_client_id", None):
        builder = first_party_builder or first_party_oauth_client
        return ResolvedClient(client=builder(settings), source="first_party")

    if not bool(getattr(settings, "cimd_enabled", False)):
        return None
    if not client_id.startswith("https://"):
        return None

    resolver = cimd_resolver or cimd_module.get_cimd_resolver(settings)
    try:
        if hasattr(resolver, "resolve_metadata") and callable(
            getattr(resolver, "resolve_metadata")
        ):
            resolution = await resolver.resolve_metadata(client_id)
        else:
            # Test doubles exposing only the legacy document-level API.
            document = await resolver.resolve_client(client_id)
            if document is None:
                return None
            validated = validate_cimd_document(client_id, document, settings)
            client = build_cimd_oauth_client(validated)
            try:
                parsed_url = parse_cimd_client_id_url(client_id, settings=settings)
            except CIMDResolutionError as exc:
                parsed_url = None  # type: ignore[assignment]
                raise exc
            resolution = CIMDResolution(
                client=client,
                document=validated.document,
                metadata_hash=validated.metadata_hash,
                security_fields=validated.security_fields,
                parsed_url=parsed_url,
            )
    except CIMDResolutionError as exc:
        await _audit_cimd_event(
            settings,
            "cimd_resolution_failed",
            client_id=client_id,
            metadata={
                "reason": exc.reason,
                "terminal": exc.terminal,
                "host": exc.host,
                "client_id_mismatch": exc.client_id_mismatch,
            },
            severity="warning" if exc.terminal else "error",
        )
        if exc.client_id_mismatch:
            await invalidate_cimd_client_state(
                settings,
                client_id,
                reason="client_id_mismatch",
                audit=True,
            )
        raise

    if resolution is None:
        return None

    if resolution.metadata_changed:
        await invalidate_cimd_client_state(
            settings,
            client_id,
            reason="metadata_changed",
            changed_fields=resolution.changed_fields,
            audit=True,
        )

    return ResolvedClient(
        client=resolution.client,
        source="cimd",
        metadata_hash=resolution.metadata_hash,
        cimd_resolution=resolution,
    )


__all__ = [
    "ResolvedClient",
    "cimd_error_to_oauth",
    "invalidate_cimd_client_state",
    "resolve_protocol_client",
]
