"""Resource Server domain models (MCP authorization specification §2)."""

from __future__ import annotations

from datetime import datetime
from typing import List, Literal, Optional
from urllib.parse import urlparse
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from authglow.core.datetime import utcnow
from authglow.core.resource_uri import (
    MAX_RESOURCE_URI_LENGTH,
    ResourceUriError,
    canonicalize_resource_uri,
)
from authglow.core.scopes import validate_scope_tokens

ResourceServerKind = Literal["mcp_server", "api"]
ClientAccessPolicy = Literal["restricted", "any_client", "disabled"]
GrantStatus = Literal["active", "revoked"]
ResourceUriState = Literal["active", "tombstoned"]

OIDC_STANDARD_SCOPES = frozenset(
    {"openid", "profile", "email", "phone", "address", "offline_access"}
)
FORBIDDEN_RESOURCE_SCOPES = OIDC_STANDARD_SCOPES | frozenset({"admin"})


def _validate_metadata_uri(value: Optional[str]) -> Optional[str]:
    if value is None:
        return value
    if len(value) > 2048:
        raise ValueError("URI must be at most 2048 characters")
    parsed = urlparse(value)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("URI must be an absolute http(s) URI")
    return value


def _validate_scope_name(value: str) -> str:
    validate_scope_tokens([value])
    if value in FORBIDDEN_RESOURCE_SCOPES:
        raise ValueError(
            f"scope {value!r} is not allowed for a Resource Server "
            "(OIDC standard scopes, offline_access and admin are reserved)"
        )
    return value


class ResourceServerScope(BaseModel):
    """User-facing scope definition attached to a Resource Server."""

    name: str = Field(..., min_length=1, max_length=255)
    display_name: Optional[str] = Field(None, max_length=100)
    description: str = Field(..., max_length=500)

    @field_validator("name")
    @classmethod
    def _validate_name(cls, v: str) -> str:
        return _validate_scope_name(v)


class ResourceServerScopeInput(BaseModel):
    """Create/update payload shape for a Resource Server scope."""

    name: str = Field(..., min_length=1, max_length=255)
    display_name: Optional[str] = Field(None, max_length=100)
    description: str = Field(..., max_length=500)

    @field_validator("name")
    @classmethod
    def _validate_name(cls, v: str) -> str:
        return _validate_scope_name(v)


class ResourceServer(BaseModel):
    """First-class Resource Server entity."""

    model_config = ConfigDict(extra="ignore")

    resource_server_id: str = Field(default_factory=lambda: str(uuid4()))
    name: str = Field(..., min_length=1, max_length=200)
    description: Optional[str] = Field(None, max_length=500)
    resource_uri: str = Field(..., min_length=1, max_length=MAX_RESOURCE_URI_LENGTH)
    kind: ResourceServerKind = "api"
    client_access_policy: ClientAccessPolicy = "restricted"
    allowed_scopes: List[ResourceServerScope] = Field(default_factory=list)
    introspection_client_id: Optional[str] = Field(None, max_length=2048)
    logo_uri: Optional[str] = None
    documentation_uri: Optional[str] = None
    policy_uri: Optional[str] = None
    tos_uri: Optional[str] = None
    access_token_lifetime: Optional[int] = Field(None, ge=300, le=86400)
    is_active: bool = True
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)
    created_by: Optional[str] = None
    updated_by: Optional[str] = None

    @model_validator(mode="before")
    @classmethod
    def _apply_kind_policy_default(cls, data: object) -> object:
        if isinstance(data, dict):
            policy = data.get("client_access_policy")
            if policy is None:
                kind = data.get("kind") or "api"
                data = {
                    **data,
                    "client_access_policy": (
                        "any_client" if kind == "mcp_server" else "restricted"
                    ),
                }
        return data

    @field_validator("resource_uri")
    @classmethod
    def _canonicalize_stored_uri(cls, v: str) -> str:
        try:
            # Persisted rows must always be canonical. Loopback HTTP is
            # validated against the deployment policy by the service/API;
            # this validator only enforces canonical syntax.
            return canonicalize_resource_uri(v, allow_loopback_http=True)
        except ResourceUriError as exc:
            raise ValueError(str(exc)) from exc

    @field_validator("logo_uri", "documentation_uri", "policy_uri", "tos_uri")
    @classmethod
    def _validate_links(cls, v: Optional[str]) -> Optional[str]:
        return _validate_metadata_uri(v)

    @field_validator("allowed_scopes")
    @classmethod
    def _unique_scopes(cls, v: List[ResourceServerScope]) -> List[ResourceServerScope]:
        names = [s.name for s in v]
        if len(names) != len(set(names)):
            raise ValueError("duplicate Resource Server scope names are not allowed")
        return v


class ResourceServerCreate(BaseModel):
    """API payload for creating a Resource Server."""

    name: str = Field(..., min_length=1, max_length=200)
    resource_uri: str = Field(..., min_length=1, max_length=MAX_RESOURCE_URI_LENGTH)
    kind: ResourceServerKind = "api"
    description: Optional[str] = Field(None, max_length=500)
    client_access_policy: Optional[ClientAccessPolicy] = None
    allowed_scopes: List[ResourceServerScopeInput] = Field(default_factory=list)
    introspection_client_id: Optional[str] = Field(None, max_length=2048)
    logo_uri: Optional[str] = None
    documentation_uri: Optional[str] = None
    policy_uri: Optional[str] = None
    tos_uri: Optional[str] = None
    access_token_lifetime: Optional[int] = Field(None, ge=300, le=86400)
    is_active: bool = True

    @model_validator(mode="after")
    def _default_policy(self) -> "ResourceServerCreate":
        if self.client_access_policy is None:
            object.__setattr__(
                self,
                "client_access_policy",
                "any_client" if self.kind == "mcp_server" else "restricted",
            )
        return self

    @field_validator("logo_uri", "documentation_uri", "policy_uri", "tos_uri")
    @classmethod
    def _validate_links_create(cls, v: Optional[str]) -> Optional[str]:
        return _validate_metadata_uri(v)

    @field_validator("allowed_scopes")
    @classmethod
    def _unique_scopes_create(
        cls, v: List[ResourceServerScopeInput]
    ) -> List[ResourceServerScopeInput]:
        names = [s.name for s in v]
        if len(names) != len(set(names)):
            raise ValueError("duplicate Resource Server scope names are not allowed")
        return v


class ResourceServerUpdate(BaseModel):
    """API payload for updating a Resource Server (resource_uri immutable)."""

    name: Optional[str] = Field(None, min_length=1, max_length=200)
    description: Optional[str] = Field(None, max_length=500)
    resource_uri: Optional[str] = Field(None, min_length=1, max_length=MAX_RESOURCE_URI_LENGTH)
    kind: Optional[ResourceServerKind] = None
    client_access_policy: Optional[ClientAccessPolicy] = None
    allowed_scopes: Optional[List[ResourceServerScopeInput]] = None
    introspection_client_id: Optional[str] = Field(None, max_length=2048)
    logo_uri: Optional[str] = None
    documentation_uri: Optional[str] = None
    policy_uri: Optional[str] = None
    tos_uri: Optional[str] = None
    access_token_lifetime: Optional[int] = Field(None, ge=300, le=86400)
    is_active: Optional[bool] = None

    @field_validator("logo_uri", "documentation_uri", "policy_uri", "tos_uri")
    @classmethod
    def _validate_links_update(cls, v: Optional[str]) -> Optional[str]:
        return _validate_metadata_uri(v)

    @field_validator("allowed_scopes")
    @classmethod
    def _unique_scopes_update(
        cls, v: Optional[List[ResourceServerScopeInput]]
    ) -> Optional[List[ResourceServerScopeInput]]:
        if v is None:
            return v
        names = [s.name for s in v]
        if len(names) != len(set(names)):
            raise ValueError("duplicate Resource Server scope names are not allowed")
        return v


class ResourceUriRecord(BaseModel):
    """Permanent canonical resource URI registry row / tombstone."""

    canonical_uri: str = Field(..., min_length=1, max_length=MAX_RESOURCE_URI_LENGTH)
    state: ResourceUriState = "active"
    resource_server_id: Optional[str] = None
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)
    tombstoned_at: Optional[datetime] = None
    tombstoned_by: Optional[str] = None


class ResourceServerClientGrant(BaseModel):
    """Explicit client grant for a Resource Server.

    Revocation is a soft tombstone: ``status`` transitions to ``revoked``
    while the row and its unique ``(resource_server_id, client_id)`` slot
    are preserved until an explicit admin re-grant.
    """

    grant_id: str = Field(default_factory=lambda: str(uuid4()))
    resource_server_id: str
    client_id: str
    scopes: List[str] = Field(default_factory=list)
    allow_user_delegation: bool = True
    allow_client_credentials: bool = False
    status: GrantStatus = "active"
    revoked_at: Optional[datetime] = None
    revoked_by: Optional[str] = None
    revoked_reason: Optional[str] = None
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)
    created_by: Optional[str] = None

    @field_validator("scopes")
    @classmethod
    def _validate_grant_scopes(cls, v: List[str]) -> List[str]:
        validate_scope_tokens(v)
        if not v:
            raise ValueError("a client grant must contain at least one scope")
        if len(v) != len(set(v)):
            raise ValueError("duplicate scopes are not allowed on a client grant")
        return v

    @model_validator(mode="after")
    def _require_active_flow(self) -> "ResourceServerClientGrant":
        if self.status == "active" and not (
            self.allow_user_delegation or self.allow_client_credentials
        ):
            raise ValueError(
                "an active client grant must allow user delegation or client credentials"
            )
        return self


class ResourceServerClientGrantCreate(BaseModel):
    """Create (or explicitly re-grant) a client grant for a Resource Server."""

    client_id: str = Field(..., min_length=1)
    scopes: List[str] = Field(..., min_length=1)
    allow_user_delegation: bool = True
    allow_client_credentials: bool = False

    @field_validator("scopes")
    @classmethod
    def _validate_scopes_create(cls, v: List[str]) -> List[str]:
        validate_scope_tokens(v)
        if len(v) != len(set(v)):
            raise ValueError("duplicate scopes are not allowed on a client grant")
        return v


class ResourceServerClientGrantUpdate(BaseModel):
    """Update an existing grant (or re-grant a revoked tombstone)."""

    client_id: Optional[str] = Field(None, min_length=1)
    scopes: Optional[List[str]] = None
    allow_user_delegation: Optional[bool] = None
    allow_client_credentials: Optional[bool] = None
    revoke: Optional[bool] = None
    revoked_reason: Optional[str] = Field(None, max_length=500)

    @field_validator("scopes")
    @classmethod
    def _validate_scopes_update(cls, v: Optional[List[str]]) -> Optional[List[str]]:
        if v is None:
            return v
        validate_scope_tokens(v)
        if not v:
            raise ValueError("a client grant must contain at least one scope")
        if len(v) != len(set(v)):
            raise ValueError("duplicate scopes are not allowed on a client grant")
        return v


class ResourceServerIntrospectionClientLink(BaseModel):
    """Link an existing client or create a dedicated confidential client."""

    client_id: Optional[str] = None
    create_dedicated: bool = False
    name: Optional[str] = Field(None, max_length=200)
