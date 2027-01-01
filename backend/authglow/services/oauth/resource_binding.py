"""Resource-bound OAuth2 flow helpers (RFC 8707 / RFC 9068).

Single place implementing resource canonicalization at request entry
points, the three-state client grant model (never granted / active
grant / revoked tombstone), policy applicability (user-delegated vs
client_credentials) and bound scope validation.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional
from urllib.parse import urlparse

from authglow.core.config import Settings
from authglow.core.resource_uri import (
    ResourceUriValidationError,
    canonicalize_resource_uri,
)
from authglow.models.resource_server import ResourceServer, ResourceServerClientGrant

SCOPE_LABELS = {
    "openid": "Verify your identity",
    "profile": "Access your profile information (name, picture)",
    "email": "Access your email address",
    "offline_access": "Allow offline access (refresh tokens)",
    "read": "Read access to your data",
    "write": "Write access to your data",
}

# OIDC control scopes are processed separately from resource scopes and
# never emitted in a resource-bound access-token ``scope`` claim.
OIDC_CONTROL_SCOPES = frozenset(
    {"openid", "profile", "email", "phone", "address", "offline_access"}
)

INVALID_TARGET = "invalid_target"
INVALID_SCOPE = "invalid_scope"
INVALID_REQUEST = "invalid_request"


class ResourceBindingError(Exception):
    """A resource-binding/policy refusal with an OAuth2 error code."""

    def __init__(self, error: str, description: str) -> None:
        super().__init__(description)
        self.error = error
        self.description = description


@dataclass(frozen=True)
class BoundResourceDecision:
    """Resolved bound-mode decision for a request."""

    resource_server: ResourceServer
    allowed_scopes: List[str]
    grant: Optional[ResourceServerClientGrant]

    @property
    def resource_server_id(self) -> str:
        return self.resource_server.resource_server_id

    @property
    def resource_uri(self) -> str:
        return self.resource_server.resource_uri


def canonicalize_resource_values(
    values: Optional[Iterable[str]],
    settings: Settings,
) -> Optional[str]:
    """Canonicalize the repeated ``resource`` request parameter.

    Returns ``None`` when the parameter is absent. Dedupes canonical
    values; more than one distinct canonical value is rejected with
    ``invalid_target`` (explicit RFC 8707 §2 v1 local policy). Any
    malformed value is rejected with ``invalid_target``.
    """
    if values is None:
        return None
    if isinstance(values, str):
        items = [values]
    else:
        items = list(values)
    if not items:
        return None

    canonical_values: List[str] = []
    for raw in items:
        if not isinstance(raw, str):
            raise ResourceBindingError(INVALID_TARGET, "Invalid resource parameter")
        try:
            canonical = canonicalize_resource_uri(raw, settings=settings)
        except ResourceUriValidationError as exc:
            raise ResourceBindingError(
                INVALID_TARGET, "Invalid or unknown resource parameter"
            ) from exc
        if canonical not in canonical_values:
            canonical_values.append(canonical)

    if len(canonical_values) > 1:
        raise ResourceBindingError(
            INVALID_TARGET,
            "Multiple distinct resource values are not supported",
        )
    return canonical_values[0]


def split_bound_scopes(scopes: Iterable[str]) -> tuple[List[str], List[str]]:
    """Split scopes into ``(resource_scopes, oidc_control_scopes)``."""
    resource_scopes: List[str] = []
    control_scopes: List[str] = []
    for scope in scopes:
        if scope in OIDC_CONTROL_SCOPES:
            control_scopes.append(scope)
        else:
            resource_scopes.append(scope)
    return resource_scopes, control_scopes


def validate_bound_scopes(
    requested_scopes: Iterable[str],
    allowed_scopes: Iterable[str],
    *,
    allow_oidc_control: bool,
) -> List[str]:
    """Validate bound scopes; never silently filters an unauthorized scope."""
    allowed = set(allowed_scopes)
    validated: List[str] = []
    for scope in requested_scopes:
        if scope in validated:
            continue
        if scope in OIDC_CONTROL_SCOPES:
            if not allow_oidc_control:
                raise ResourceBindingError(
                    INVALID_SCOPE, "OIDC scopes are not valid for resource-bound tokens"
                )
            validated.append(scope)
            continue
        if scope not in allowed:
            raise ResourceBindingError(
                INVALID_SCOPE,
                "One or more requested scopes are not authorized for this resource",
            )
        validated.append(scope)
    return validated


async def get_active_resource_server(
    settings: Settings, canonical_uri: str
) -> Optional[ResourceServer]:
    """Return the active Resource Server for *canonical_uri*, or ``None``."""
    from authglow.repositories.dependencies import (
        get_resource_server_repository,
    )

    repo = get_resource_server_repository(settings=settings)
    server = await repo.get_by_resource_uri(canonical_uri)
    if server is None or not getattr(server, "is_active", False):
        return None
    return server


async def get_resource_server_by_id(
    settings: Settings, resource_server_id: str
) -> Optional[ResourceServer]:
    from authglow.repositories.dependencies import (
        get_resource_server_repository,
    )

    repo = get_resource_server_repository(settings=settings)
    return await repo.get_by_id(resource_server_id)


async def bound_consent_valid(
    settings: Settings,
    *,
    user_id: str,
    client_id: str,
    resource_server_id: str,
    required_scopes: Iterable[str],
) -> bool:
    """Whether a bound consent record still permits *required_scopes*.

    A missing bound consent record is allowed: the original approval may
    have been issued without "remember" (or via the device flow), and
    the refresh handler has always treated absent consent that way. A
    record that exists must be active, unrevoked, unexpired and cover
    every required scope — revoking or reducing it invalidates live
    policy immediately.
    """
    from authglow.core.datetime import utcnow
    from authglow.services.oauth_consent import OAuth2ConsentService

    consent_service = OAuth2ConsentService(settings=settings)
    records = await consent_service.list_user_consents(user_id)
    bound_records = [
        record
        for record in records
        if getattr(record, "client_id", None) == client_id
        and getattr(record, "resource_server_id", None) == resource_server_id
    ]
    if not bound_records:
        return True
    required = set(required_scopes)
    now = utcnow()
    for record in bound_records:
        if getattr(record, "revoked", False):
            continue
        expires_at = getattr(record, "expires_at", None)
        if expires_at is not None and now > expires_at:
            continue
        if required.issubset(set(getattr(record, "scopes", []) or [])):
            return True
    return False


async def _get_grant(
    settings: Settings, resource_server_id: str, client_id: str
) -> Optional[ResourceServerClientGrant]:
    from authglow.repositories.dependencies import (
        get_resource_server_client_grant_repository,
    )

    repo = get_resource_server_client_grant_repository(settings=settings)
    return await repo.get_for_resource_client(resource_server_id, client_id)


async def evaluate_bound_grant(
    settings: Settings,
    server: ResourceServer,
    client_id: str,
    requested_scopes: Iterable[str],
    *,
    flow: str,
    allow_oidc_control: bool,
    grants: Optional[List[ResourceServerClientGrant]] = None,
) -> BoundResourceDecision:
    """Apply the three-state grant model and validate requested scopes.

    ``flow`` is ``"user"`` (authorization_code / device_code /
    user-delegated refresh) or ``"client_credentials"``.

    Raises :class:`ResourceBindingError` with ``invalid_target`` when the
    client/resource/flow is not permitted, or ``invalid_scope`` when a
    requested scope is outside the effective allowed set.
    """
    if not getattr(server, "is_active", False):
        raise ResourceBindingError(INVALID_TARGET, "Invalid or unknown resource")

    grant = grants[0] if grants else await _get_grant(
        settings, server.resource_server_id, client_id
    )
    resource_scope_names = [scope.name for scope in server.allowed_scopes]

    if grant is not None and grant.status == "revoked":
        # Revoked tombstone denies every bound flow; never fall back to
        # ``any_client``.
        raise ResourceBindingError(INVALID_TARGET, "Invalid or unknown resource")

    if flow == "client_credentials":
        if grant is None or grant.status != "active" or not grant.allow_client_credentials:
            raise ResourceBindingError(INVALID_TARGET, "Invalid or unknown resource")
        resource_scope_set = set(resource_scope_names)
        allowed = [name for name in grant.scopes if name in resource_scope_set]
    else:
        if server.client_access_policy == "disabled":
            raise ResourceBindingError(INVALID_TARGET, "Invalid or unknown resource")
        if grant is not None and grant.status == "active":
            if not grant.allow_user_delegation:
                raise ResourceBindingError(INVALID_TARGET, "Invalid or unknown resource")
            resource_scope_set = set(resource_scope_names)
            allowed = [name for name in grant.scopes if name in resource_scope_set]
        else:
            # Never granted (no row): user-delegated allowed only when the
            # Resource Server policy is any_client.
            if server.client_access_policy != "any_client":
                raise ResourceBindingError(INVALID_TARGET, "Invalid or unknown resource")
            allowed = list(resource_scope_names)

    validated_scopes = validate_bound_scopes(
        requested_scopes, allowed, allow_oidc_control=allow_oidc_control
    )
    return BoundResourceDecision(
        resource_server=server,
        allowed_scopes=validated_scopes,
        grant=grant,
    )


async def resolve_bound_authorization(
    settings: Settings,
    resource_values: Optional[Iterable[str]],
    *,
    client_id: str,
    requested_scopes: Iterable[str],
    flow: str = "user",
    allow_oidc_control: bool = True,
) -> Optional[BoundResourceDecision]:
    """Resolve + authorize a bound request from its ``resource`` parameter.

    Returns ``None`` for a legacy request (no ``resource``). Raises
    :class:`ResourceBindingError` for every invalid/unknown/inactive/
    tombstoned/unauthorized target.
    """
    canonical = canonicalize_resource_values(resource_values, settings)
    if canonical is None:
        return None
    if client_id == getattr(settings, "oauth2_client_id", None):
        # First-party internal clients stay on the internal profile.
        raise ResourceBindingError(INVALID_TARGET, "Invalid or unknown resource")
    server = await get_active_resource_server(settings, canonical)
    if server is None:
        raise ResourceBindingError(INVALID_TARGET, "Invalid or unknown resource")
    return await evaluate_bound_grant(
        settings,
        server,
        client_id,
        requested_scopes,
        flow=flow,
        allow_oidc_control=allow_oidc_control,
    )


async def evaluate_bound_transaction(
    settings: Settings,
    *,
    stored_resource_server_id: str,
    stored_resource_uri: str,
    resource_values: Optional[Iterable[str]],
    client_id: str,
    requested_scopes: Iterable[str],
    flow: str,
    allow_oidc_control: bool = False,
) -> BoundResourceDecision:
    """Validate a persisted bound transaction and re-run live policy.

    Requires the presented ``resource`` to match the stored canonical
    binding exactly and the Resource Server to still be active.
    """
    canonical = canonicalize_resource_values(resource_values, settings)
    if canonical is None or canonical != stored_resource_uri:
        raise ResourceBindingError(INVALID_TARGET, "Invalid or unknown resource")
    server = await get_active_resource_server(settings, stored_resource_uri)
    if server is None or server.resource_server_id != stored_resource_server_id:
        raise ResourceBindingError(INVALID_TARGET, "Invalid or unknown resource")
    return await evaluate_bound_grant(
        settings,
        server,
        client_id,
        requested_scopes,
        flow=flow,
        allow_oidc_control=allow_oidc_control,
    )


async def evaluate_persisted_bound_transaction(
    settings: Settings,
    *,
    stored_resource_server_id: str,
    stored_resource_uri: str,
    supplied_resource_values: Optional[Iterable[str]],
    client_id: str,
    requested_scopes: Iterable[str],
    flow: str = "user",
    allow_oidc_control: bool = True,
) -> BoundResourceDecision:
    """Validate a persisted bound transaction with an optional client echo.

    Intermediate steps (MFA completion, consent continuation, consent
    approval) keep the binding server-side; a client MAY echo the
    ``resource`` parameter, in which case it must canonicalize to the
    stored canonical URI. An absent echo keeps the stored binding.
    """
    supplied = canonicalize_resource_values(supplied_resource_values, settings)
    if supplied is not None and supplied != stored_resource_uri:
        raise ResourceBindingError(INVALID_TARGET, "Invalid or unknown resource")
    return await evaluate_bound_transaction(
        settings,
        stored_resource_server_id=stored_resource_server_id,
        stored_resource_uri=stored_resource_uri,
        resource_values=[supplied if supplied is not None else stored_resource_uri],
        client_id=client_id,
        requested_scopes=requested_scopes,
        flow=flow,
        allow_oidc_control=allow_oidc_control,
    )


def extract_bound_binding(source: object) -> tuple[bool, Optional[str], Optional[str]]:
    """Extract ``(is_bound, resource_server_id, resource_uri)``.

    Accepts a dict (consent session) or an object (MFA session). A half
    populated binding is refused with ``invalid_target``; both absent
    means legacy mode.
    """
    if isinstance(source, dict):
        rsid = source.get("resource_server_id")
        ruri = source.get("resource_uri")
    else:
        rsid = getattr(source, "resource_server_id", None)
        ruri = getattr(source, "resource_uri", None)
    rs_bound = is_bound_value(rsid)
    ru_bound = is_bound_value(ruri)
    if rs_bound != ru_bound:
        raise ResourceBindingError(INVALID_TARGET, "Invalid or unknown resource")
    if not rs_bound:
        return False, None, None
    return True, str(rsid), str(ruri)


def reject_bound_dpop(client: object, dpop_proof: Optional[str]) -> None:
    """Resource-bound flows are Bearer-only (spec §13.7): reject DPoP."""
    if getattr(client, "dpop_bound", None) is True or bool(dpop_proof):
        raise ResourceBindingError(
            INVALID_REQUEST,
            "DPoP is not supported for resource-bound flows",
        )


def is_bound_value(value: object) -> bool:
    """True when a persisted resource field carries a real string value."""
    return isinstance(value, str) and bool(value)


def resource_card_payload(server: Optional[ResourceServer]) -> Optional[Dict[str, Any]]:
    """Consent-screen resource card metadata (spec §5)."""
    if server is None:
        return None
    host = ""
    try:
        host = urlparse(server.resource_uri).hostname or ""
    except ValueError:
        host = ""
    return {
        "resource_server_id": server.resource_server_id,
        "name": server.name,
        "resource_uri": server.resource_uri,
        "host": host,
        "description": server.description,
        "logo_uri": server.logo_uri,
        "documentation_uri": server.documentation_uri,
        "policy_uri": server.policy_uri,
        "tos_uri": server.tos_uri,
        "kind": server.kind,
    }


def consent_scope_items(
    scopes: Iterable[str], server: Optional[ResourceServer]
) -> List[Dict[str, Any]]:
    """Scope items for the consent screen; bound scopes use the RS metadata."""
    definitions = {}
    if server is not None:
        definitions = {scope.name: scope for scope in server.allowed_scopes}
    items: List[Dict[str, Any]] = []
    for name in scopes:
        definition = definitions.get(name)
        if definition is not None:
            items.append(
                {
                    "name": name,
                    "display_name": definition.display_name,
                    "description": definition.description,
                }
            )
        else:
            items.append(
                {
                    "name": name,
                    "description": SCOPE_LABELS.get(name, f"Access to {name}"),
                }
            )
    return items


__all__ = [
    "BoundResourceDecision",
    "INVALID_REQUEST",
    "INVALID_SCOPE",
    "INVALID_TARGET",
    "OIDC_CONTROL_SCOPES",
    "ResourceBindingError",
    "SCOPE_LABELS",
    "bound_consent_valid",
    "canonicalize_resource_values",
    "consent_scope_items",
    "evaluate_bound_grant",
    "evaluate_bound_transaction",
    "evaluate_persisted_bound_transaction",
    "extract_bound_binding",
    "get_active_resource_server",
    "get_resource_server_by_id",
    "is_bound_value",
    "reject_bound_dpop",
    "resolve_bound_authorization",
    "resource_card_payload",
    "split_bound_scopes",
    "validate_bound_scopes",
]
