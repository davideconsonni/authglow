"""Live introspection for resource-bound access tokens (spec §3.8/§13.9).

The legacy introspection path stays untouched for tokens with
``aud=<client_id>`` / first-party flows. This module implements the
all-or-nothing live-authorized predicate for RFC 9068 resource-bound
tokens: every failed check produces ``{"active": false}`` with no
partial scope.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Optional

from authglow.core.config import Settings
from authglow.models.resource_server import ResourceServer
from authglow.models.token import TokenData
from authglow.services.oauth.resource_binding import (
    ResourceBindingError,
    bound_consent_valid,
    evaluate_bound_grant,
)

BOUND_TOKEN_TYPS = frozenset({"at+jwt", "application/at+jwt"})


@dataclass
class BoundIntrospectionOutcome:
    """Result of evaluating a resource-bound token at introspection."""

    active: bool
    response: Dict[str, Any] = field(default_factory=dict)
    reason: Optional[str] = None
    resource_server_id: Optional[str] = None
    resource_uri: Optional[str] = None
    token_client_id: Optional[str] = None


def _deny(
    reason: str,
    *,
    server: Optional[ResourceServer] = None,
    resource_uri: Optional[str] = None,
    token_client_id: Optional[str] = None,
) -> BoundIntrospectionOutcome:
    return BoundIntrospectionOutcome(
        active=False,
        response={"active": False},
        reason=reason,
        resource_server_id=server.resource_server_id if server is not None else None,
        resource_uri=(
            server.resource_uri
            if server is not None
            else resource_uri
        ),
        token_client_id=token_client_id,
    )


async def _resolve_active_client(settings: Settings, client_id: str) -> bool:
    from authglow.services.cimd import CIMDResolutionError
    from authglow.services.oauth.client_resolver import resolve_protocol_client

    try:
        resolved = await resolve_protocol_client(settings, client_id)
    except CIMDResolutionError:
        return False
    if resolved is None:
        return False
    return bool(getattr(resolved.client, "is_active", False))


async def _resolve_linked_introspection_client(settings: Settings, client_id: str) -> bool:
    """Linked introspection client must exist, be active and confidential."""
    from authglow.services.oauth_client import OAuth2ClientStorage

    storage = OAuth2ClientStorage(settings=settings)
    client = await storage.get_client(client_id)
    if client is None:
        return False
    return bool(
        getattr(client, "is_active", False)
        and getattr(client, "is_confidential", False)
    )


async def _refresh_token_revoked(
    settings: Settings,
    token_data: TokenData,
    server: ResourceServer,
) -> bool:
    """Return True when the bound refresh token chain was revoked.

    Spec §3.8: revoking a refresh token (or its family via reuse
    detection) makes bound access-token introspection ``active:false``
    while leaving offline JWTs valid until ``exp`` (no ``grant_id``
    cascade). The association is the natural grant tuple
    ``(user, client, resource)`` plus revocation time vs token
    issuance, because v1 does not put a grant id in the token.
    """
    from datetime import timezone

    from authglow.repositories.dependencies import get_refresh_token_repository

    iat = token_data.iat
    if iat is None:
        return False
    if iat.tzinfo is None:
        iat = iat.replace(tzinfo=timezone.utc)

    repo = get_refresh_token_repository(settings=settings)
    offset = 0
    page_size = 200
    while True:
        tokens, total = await repo.list_all(
            user_id=token_data.sub, limit=page_size, offset=offset
        )
        for rt in tokens:
            if getattr(rt, "client_id", None) != token_data.client_id:
                continue
            if getattr(rt, "resource_server_id", None) != server.resource_server_id:
                continue
            if getattr(rt, "resource_uri", None) != server.resource_uri:
                continue
            if not getattr(rt, "revoked", False):
                continue
            revoked_at = getattr(rt, "revoked_at", None)
            if revoked_at is None:
                return True
            if revoked_at.tzinfo is None:
                revoked_at = revoked_at.replace(tzinfo=timezone.utc)
            if revoked_at >= iat:
                return True
        offset += len(tokens)
        if not tokens or offset >= total:
            break
    return False


async def evaluate_bound_token_introspection(
    settings: Settings,
    token_data: TokenData,
    *,
    caller_client_id: str,
    user_storage: Any,
) -> Optional[BoundIntrospectionOutcome]:
    """Evaluate a possibly resource-bound access token.

    Returns ``None`` when the token is not resource-bound (legacy flow);
    callers then fall through to the legacy introspection path.
    """
    from authglow.repositories.dependencies import (
        get_resource_server_repository,
        get_resource_uri_repository,
    )

    typ = (getattr(token_data, "typ", None) or "").lower()
    server: Optional[ResourceServer] = None
    uri_record = None
    if token_data.aud:
        server_repo = get_resource_server_repository(settings=settings)
        server = await server_repo.get_by_resource_uri(token_data.aud)
        if server is None:
            uri_repo = get_resource_uri_repository(settings=settings)
            uri_record = await uri_repo.get(token_data.aud)

    bound_shaped = typ in BOUND_TOKEN_TYPS or server is not None or uri_record is not None
    if not bound_shaped:
        return None

    token_client_id = (
        token_data.client_id if isinstance(token_data.client_id, str) else None
    )

    # 1. Bound token shape and cryptographic/claim validation. JWT decode
    # already checked signature, issuer, exp and jti blacklist.
    if token_data.token_type != "access":
        return _deny(
            "invalid_token_type",
            server=server,
            resource_uri=token_data.aud,
            token_client_id=token_client_id,
        )
    if typ not in BOUND_TOKEN_TYPS:
        return _deny(
            "invalid_typ",
            server=server,
            resource_uri=token_data.aud,
            token_client_id=token_client_id,
        )
    if getattr(token_data, "cnf", None) is not None:
        return _deny(
            "cnf_present",
            server=server,
            resource_uri=token_data.aud,
            token_client_id=token_client_id,
        )
    if not token_data.jti:
        return _deny(
            "missing_jti",
            server=server,
            resource_uri=token_data.aud,
            token_client_id=token_client_id,
        )
    if (
        not token_data.client_id
        or not token_data.azp
        or token_data.client_id != token_data.azp
    ):
        return _deny(
            "client_id_mismatch",
            server=server,
            resource_uri=token_data.aud,
            token_client_id=token_client_id,
        )

    # 2. Resource Server exists, is active and not tombstoned; exact aud.
    if server is None or not getattr(server, "is_active", False):
        return _deny(
            "resource_inactive",
            server=server,
            resource_uri=token_data.aud,
            token_client_id=token_client_id,
        )
    if token_data.aud != server.resource_uri:
        return _deny(
            "audience_mismatch",
            server=server,
            token_client_id=token_client_id,
        )

    # 3. Caller must be the Resource Server's linked introspection client
    # (active confidential client).
    linked = getattr(server, "introspection_client_id", None)
    if not linked or linked != caller_client_id:
        return _deny(
            "caller_not_linked",
            server=server,
            token_client_id=token_client_id,
        )
    if not await _resolve_linked_introspection_client(settings, linked):
        return _deny(
            "caller_not_confidential",
            server=server,
            token_client_id=token_client_id,
        )

    # 4. OAuth client exists and is active.
    if not await _resolve_active_client(settings, token_data.client_id):
        return _deny(
            "client_inactive",
            server=server,
            token_client_id=token_client_id,
        )

    token_scopes = list(token_data.scopes)
    is_m2m = token_data.sub == token_data.client_id

    if is_m2m:
        # 6. client_credentials: active grant with allow_client_credentials;
        # client_access_policy is intentionally not evaluated here.
        try:
            await evaluate_bound_grant(
                settings,
                server,
                token_data.client_id,
                token_scopes,
                flow="client_credentials",
                allow_oidc_control=False,
            )
        except ResourceBindingError as exc:
            return _deny(
                f"grant_denied:{exc.error}",
                server=server,
                token_client_id=token_client_id,
            )
    else:
        # 5. User-delegated: user active, policy + grant state, consent,
        # effective scopes.
        user = await user_storage.get_user(token_data.sub)
        if not user or not getattr(user, "is_active", False):
            return _deny(
                "user_inactive",
                server=server,
                token_client_id=token_client_id,
            )
        try:
            await evaluate_bound_grant(
                settings,
                server,
                token_data.client_id,
                token_scopes,
                flow="user",
                allow_oidc_control=False,
            )
        except ResourceBindingError as exc:
            return _deny(
                f"grant_denied:{exc.error}",
                server=server,
                token_client_id=token_client_id,
            )
        if not await bound_consent_valid(
            settings,
            user_id=token_data.sub,
            client_id=token_data.client_id,
            resource_server_id=server.resource_server_id,
            required_scopes=token_scopes,
        ):
            return _deny(
                "consent_invalid",
                server=server,
                token_client_id=token_client_id,
            )
        if await _refresh_token_revoked(settings, token_data, server):
            return _deny(
                "refresh_revoked",
                server=server,
                token_client_id=token_client_id,
            )

    response = {
        "active": True,
        "scope": " ".join(token_scopes),
        "client_id": token_data.client_id,
        "token_type": "Bearer",
        "exp": int(token_data.exp.timestamp()),
        "iat": int(token_data.iat.timestamp()),
        "sub": token_data.sub,
        "aud": token_data.aud,
        "iss": settings.issuer,
        "jti": token_data.jti,
    }
    return BoundIntrospectionOutcome(
        active=True,
        response=response,
        resource_server_id=server.resource_server_id,
        resource_uri=server.resource_uri,
        token_client_id=token_client_id,
    )


__all__ = [
    "BOUND_TOKEN_TYPS",
    "BoundIntrospectionOutcome",
    "evaluate_bound_token_introspection",
]
