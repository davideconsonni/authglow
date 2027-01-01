"""Alias module re-exporting Resource Server repository protocols."""

from .resource import (
    ResourceServerClientGrantRepository,
    ResourceServerRepository,
    ResourceUriRepository,
)

__all__ = [
    "ResourceServerClientGrantRepository",
    "ResourceServerRepository",
    "ResourceUriRepository",
]
