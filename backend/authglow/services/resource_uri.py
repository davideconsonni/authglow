"""Compatibility re-exports for the shared resource URI helpers."""

from authglow.core.resource_uri import (
    MAX_RESOURCE_URI_LENGTH,
    ResourceUriError,
    canonicalize_resource_uri,
)
from authglow.services.resource_uri_namespace import (
    ResourceServerConflictError,
    ResourceServerInUseError,
    ResourceServerNotFoundError,
    ResourceUriImmutableError,
    ResourceUriNamespace,
    ResourceUriReservedError,
)

__all__ = [
    "MAX_RESOURCE_URI_LENGTH",
    "ResourceServerConflictError",
    "ResourceServerInUseError",
    "ResourceServerNotFoundError",
    "ResourceUriError",
    "ResourceUriImmutableError",
    "ResourceUriNamespace",
    "ResourceUriReservedError",
    "canonicalize_resource_uri",
]
