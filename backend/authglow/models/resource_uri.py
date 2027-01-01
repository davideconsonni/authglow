"""Permanent Resource URI registry / tombstone model."""

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field

from authglow.core.datetime import utcnow


class ResourceUriRecord(BaseModel):
    """A row in the permanent ``resource_uris`` registry.

    Rows are inserted when a Resource Server is created and are never
    deleted: deletion transitions the row to ``tombstoned`` so the
    canonical URI remains reserved forever (spec §2.6/§13.6).
    """

    canonical_uri: str
    state: Literal["active", "tombstoned"] = "active"
    resource_server_id: Optional[str] = None
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)
    tombstoned_at: Optional[datetime] = None
    tombstoned_by: Optional[str] = None

    @property
    def status(self) -> str:
        """Alias for ``state`` (active | tombstoned)."""
        return self.state
