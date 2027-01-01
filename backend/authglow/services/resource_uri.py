"""Convenience re-exports for Resource URI canonicalization and namespace guard."""

from authglow.core.resource_uri import (
    ResourceUriImmutableError,
    ResourceUriReservedError,
    ResourceUriValidationError,
    canonicalize_resource_uri,
    is_valid_resource_uri,
    normalize_resource_uri,
)
from authglow.services.resource_uri_namespace import (
    INTERNAL_AUDIENCE_URI,
    ResourceUriNamespace,
    get_resource_uri_namespace,
)

__all__ = [
    "INTERNAL_AUDIENCE_URI",
    "ResourceUriImmutableError",
    "ResourceUriNamespace",
    "ResourceUriReservedError",
    "ResourceUriValidationError",
    "canonicalize_resource_uri",
    "get_resource_uri_namespace",
    "is_valid_resource_uri",
    "normalize_resource_uri",
]
