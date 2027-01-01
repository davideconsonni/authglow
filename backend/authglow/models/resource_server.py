"""Resource Server, scope and client-grant models."""

from datetime import datetime
from typing import List, Literal, Optional
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from urllib.parse import urlparse

from authglow.core.datetime import utcnow
from authglow.core.resource_uri import RESOURCE_URI_MAX_LENGTH
from authglow.core.scopes import validate_resource_scope_name
from authglow.models.resource_uri import ResourceUriRecord

ResourceServerKind = Literal["mcp_server", "api"]
ClientAccessPolicy = Literal["restricted", "any_client", "disabled"]
GrantStatus = Literal["active", "revoked"]

MAX_METADATA_URI_LENGTH = 2048


def default_client_access_policy(kind: str) -> str:
    """Defaults: MCP Resource Servers → any_client, API → restricted."""
    return "any_client" if kind == "mcp_server" else "restricted"


def _validate_absolute_uri(value: Optional[str], field_name: str) -> Optional[str]:
    if value is None:
        return value
    if not isinstance(value, str) or not value:
        raise ValueError(f"{field_name} must be a non-empty absolute URI")
    if len(value) > MAX_METADATA_URI_LENGTH:
        raise ValueError(f"{field_name} must be at most {MAX_METADATA_URI_LENGTH} characters")
    parsed = urlparse(value)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"{field_name} must be an absolute http(s) URI")
    return value


def validate_scope_definitions(
    scopes: List["ResourceServerScope"],
) -> List["ResourceServerScope"]:
    """Validate Resource Server scope definitions (spec §2.2)."""
    seen: set[str] = set()
    duplicates: list[str] = []
    for scope in scopes:
        validate_resource_scope_name(scope.name)
        if scope.name in seen:
            duplicates.append(scope.name)
        seen.add(scope.name)
    if duplicates:
        raise ValueError("Duplicate Resource Server scope name(s): " + ", ".join(sorted(duplicates)))
    return scopes


class ResourceServerScope(BaseModel):
    """A scope defined by a Resource Server for consent display."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=128)
    display_name: Optional[str] = Field(None, max_length=100)
    description: str = Field(..., max_length=500)

    @field_validator("name")
    @classmethod
    def _validate_name(cls, v: str) -> str:
        return validate_resource_scope_name(v)


class ResourceServer(BaseModel):
    """First-class Resource Server entity (spec §2.1)."""

    resource_server_id: str = Field(default_factory=lambda: str(uuid4()))
    name: str = Field(..., min_length=1, max_length=200)
    description: Optional[str] = Field(None, max_length=500)
    resource_uri: str = Field(..., min_length=1, max_length=RESOURCE_URI_MAX_LENGTH)
    kind: ResourceServerKind = "api"
    client_access_policy: ClientAccessPolicy = "restricted"
    allowed_scopes: List[ResourceServerScope] = Field(default_factory=list)
    introspection_client_id: Optional[str] = None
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

    @field_validator("logo_uri")
    @classmethod
    def _validate_logo(cls, v: Optional[str]) -> Optional[str]:
        return _validate_absolute_uri(v, "logo_uri")

    @field_validator("documentation_uri")
    @classmethod
    def _validate_documentation(cls, v: Optional[str]) -> Optional[str]:
        return _validate_absolute_uri(v, "documentation_uri")

    @field_validator("policy_uri")
    @classmethod
    def _validate_policy(cls, v: Optional[str]) -> Optional[str]:
        return _validate_absolute_uri(v, "policy_uri")

    @field_validator("tos_uri")
    @classmethod
    def _validate_tos(cls, v: Optional[str]) -> Optional[str]:
        return _validate_absolute_uri(v, "tos_uri")

    @field_validator("allowed_scopes")
    @classmethod
    def _validate_scopes(cls, v: List[ResourceServerScope]) -> List[ResourceServerScope]:
        return validate_scope_definitions(v)

    @model_validator(mode="after")
    def _apply_kind_default_policy(self) -> "ResourceServer":
        if "client_access_policy" not in self.model_fields_set:
            object.__setattr__(
                self, "client_access_policy", default_client_access_policy(self.kind)
            )
        return self


class ResourceServerCreate(BaseModel):
    """Create payload for a Resource Server."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=200)
    description: Optional[str] = Field(None, max_length=500)
    resource_uri: str = Field(..., min_length=1, max_length=RESOURCE_URI_MAX_LENGTH)
    kind: ResourceServerKind = "api"
    client_access_policy: Optional[ClientAccessPolicy] = None
    allowed_scopes: List[ResourceServerScope] = Field(default_factory=list)
    introspection_client_id: Optional[str] = None
    logo_uri: Optional[str] = Field(None, max_length=MAX_METADATA_URI_LENGTH)
    documentation_uri: Optional[str] = Field(None, max_length=MAX_METADATA_URI_LENGTH)
    policy_uri: Optional[str] = Field(None, max_length=MAX_METADATA_URI_LENGTH)
    tos_uri: Optional[str] = Field(None, max_length=MAX_METADATA_URI_LENGTH)
    access_token_lifetime: Optional[int] = Field(None, ge=300, le=86400)

    @field_validator("logo_uri", "documentation_uri", "policy_uri", "tos_uri")
    @classmethod
    def _validate_metadata_uri(cls, v: Optional[str], info) -> Optional[str]:
        return _validate_absolute_uri(v, str(info.field_name))

    @field_validator("allowed_scopes")
    @classmethod
    def _validate_scopes(cls, v: List[ResourceServerScope]) -> List[ResourceServerScope]:
        return validate_scope_definitions(v)

    @model_validator(mode="after")
    def _apply_kind_default_policy(self) -> "ResourceServerCreate":
        if self.client_access_policy is None:
            self.client_access_policy = default_client_access_policy(self.kind)  # type: ignore[assignment]
        return self


class ResourceServerUpdate(BaseModel):
    """Mutable update payload. ``resource_uri`` is validated for immutability."""

    model_config = ConfigDict(extra="forbid")

    name: Optional[str] = Field(None, min_length=1, max_length=200)
    description: Optional[str] = Field(None, max_length=500)
    resource_uri: Optional[str] = Field(None, min_length=1, max_length=RESOURCE_URI_MAX_LENGTH)
    kind: Optional[ResourceServerKind] = None
    client_access_policy: Optional[ClientAccessPolicy] = None
    allowed_scopes: Optional[List[ResourceServerScope]] = None
    introspection_client_id: Optional[str] = None
    logo_uri: Optional[str] = Field(None, max_length=MAX_METADATA_URI_LENGTH)
    documentation_uri: Optional[str] = Field(None, max_length=MAX_METADATA_URI_LENGTH)
    policy_uri: Optional[str] = Field(None, max_length=MAX_METADATA_URI_LENGTH)
    tos_uri: Optional[str] = Field(None, max_length=MAX_METADATA_URI_LENGTH)
    access_token_lifetime: Optional[int] = Field(None, ge=300, le=86400)
    is_active: Optional[bool] = None

    @field_validator("logo_uri", "documentation_uri", "policy_uri", "tos_uri")
    @classmethod
    def _validate_metadata_uri(cls, v: Optional[str], info) -> Optional[str]:
        return _validate_absolute_uri(v, str(info.field_name))

    @field_validator("allowed_scopes")
    @classmethod
    def _validate_scopes(
        cls, v: Optional[List[ResourceServerScope]]
    ) -> Optional[List[ResourceServerScope]]:
        if v is None:
            return v
        return validate_scope_definitions(v)


class ResourceServerResponse(BaseModel):
    """Admin API response for a Resource Server."""

    resource_server_id: str
    name: str
    description: Optional[str] = None
    resource_uri: str
    kind: ResourceServerKind
    client_access_policy: ClientAccessPolicy
    allowed_scopes: List[ResourceServerScope] = Field(default_factory=list)
    introspection_client_id: Optional[str] = None
    logo_uri: Optional[str] = None
    documentation_uri: Optional[str] = None
    policy_uri: Optional[str] = None
    tos_uri: Optional[str] = None
    access_token_lifetime: Optional[int] = None
    is_active: bool = True
    created_at: datetime
    updated_at: datetime
    created_by: Optional[str] = None
    updated_by: Optional[str] = None


def _resource_server_response(server: ResourceServer) -> ResourceServerResponse:
    return ResourceServerResponse.model_validate(server.model_dump())


class ResourceServerClientGrant(BaseModel):
    """Explicit client grant for a Resource Server (spec §2.3)."""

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

    @model_validator(mode="after")
    def _validate_active_grant(self) -> "ResourceServerClientGrant":
        if self.status == "active" and not (
            self.allow_user_delegation or self.allow_client_credentials
        ):
            raise ValueError(
                "An active Resource Server client grant must allow at least one flow "
                "(allow_user_delegation or allow_client_credentials)"
            )
        return self


class ResourceServerClientGrantCreate(BaseModel):
    """Payload for creating or updating a client grant."""

    model_config = ConfigDict(extra="forbid")

    client_id: str = Field(..., min_length=1)
    scopes: List[str] = Field(default_factory=list)
    allow_user_delegation: bool = True
    allow_client_credentials: bool = False

    @model_validator(mode="after")
    def _validate_flags(self) -> "ResourceServerClientGrantCreate":
        if not (self.allow_user_delegation or self.allow_client_credentials):
            raise ValueError(
                "A grant must allow at least one flow "
                "(allow_user_delegation or allow_client_credentials)"
            )
        if not self.scopes:
            raise ValueError("A grant must include at least one scope")
        return self


class ResourceServerClientGrantResponse(BaseModel):
    grant_id: str
    resource_server_id: str
    client_id: str
    scopes: List[str]
    allow_user_delegation: bool
    allow_client_credentials: bool
    status: GrantStatus
    revoked_at: Optional[datetime] = None
    revoked_by: Optional[str] = None
    revoked_reason: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    created_by: Optional[str] = None


class ResourceServerClientGrantRevoke(BaseModel):
    reason: Optional[str] = Field(None, max_length=500)


class ResourceServerIntrospectionClientLink(BaseModel):
    """Link an existing confidential client or create a dedicated one."""

    model_config = ConfigDict(extra="forbid")

    client_id: Optional[str] = Field(None, min_length=1, max_length=2048)
    create_dedicated: bool = False
    client_name: Optional[str] = Field(None, min_length=1, max_length=100)

    @model_validator(mode="after")
    def _validate_mode(self) -> "ResourceServerIntrospectionClientLink":
        if self.create_dedicated and self.client_id:
            raise ValueError("Provide either client_id or create_dedicated, not both")
        if not self.create_dedicated and not self.client_id:
            raise ValueError("client_id is required unless create_dedicated is true")
        return self


class ResourceServerIntrospectionClientResponse(BaseModel):
    """Response for linking/creating a Resource Server introspection client."""

    resource_server_id: str
    introspection_client_id: str
    client_id: str
    client_name: str
    #: Plaintext secret shown once when a dedicated client was created.
    client_secret: Optional[str] = None


class IntrospectionClientCandidate(BaseModel):
    """Minimal client descriptor for the admin introspection-client selector."""

    client_id: str
    client_name: str


__all__ = [
    "ClientAccessPolicy",
    "GrantStatus",
    "IntrospectionClientCandidate",
    "ResourceServer",
    "ResourceServerClientGrant",
    "ResourceServerClientGrantCreate",
    "ResourceServerClientGrantResponse",
    "ResourceServerClientGrantRevoke",
    "ResourceServerCreate",
    "ResourceServerIntrospectionClientLink",
    "ResourceServerIntrospectionClientResponse",
    "ResourceServerKind",
    "ResourceServerResponse",
    "ResourceServerScope",
    "ResourceServerUpdate",
    "ResourceUriRecord",
    "_resource_server_response",
    "default_client_access_policy",
    "validate_scope_definitions",
]
