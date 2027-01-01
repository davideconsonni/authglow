"""Alias module re-exporting Resource Server grant models."""

from authglow.models.resource_server import (
    GrantStatus,
    ResourceServerClientGrant,
    ResourceServerClientGrantCreate,
    ResourceServerClientGrantResponse,
    ResourceServerClientGrantRevoke,
)

__all__ = [
    "GrantStatus",
    "ResourceServerClientGrant",
    "ResourceServerClientGrantCreate",
    "ResourceServerClientGrantResponse",
    "ResourceServerClientGrantRevoke",
]
