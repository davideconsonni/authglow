"""Domain errors shared by factory modules."""

from __future__ import annotations


class LoopError(RuntimeError):
    """Fatal factory error that must stop the run without a repair attempt."""


class BatchError(RuntimeError):
    """Fatal batch error; branch state is preserved for the next resume."""


class PublishError(RuntimeError):
    """Trust-boundary or git violation that must block publishing."""
