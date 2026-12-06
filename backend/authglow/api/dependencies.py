"""Shared FastAPI dependencies for the API layer.

Defined outside the router modules so tests can swap them with
``app.dependency_overrides`` regardless of which module owns the
endpoint (CLEAN-23).
"""

from authglow.core import config
from authglow.core.config import Settings


def get_settings_dep() -> Settings:
    """Per-request settings, resolved through the config module attribute.

    The indirection matters in tests: the autouse fixture patches
    ``authglow.core.config.get_settings``, and a direct
    ``from ... import get_settings`` binding would keep the original
    function. It also gives tests one stable override key:
    ``app.dependency_overrides[get_settings_dep]``.
    """
    return config.get_settings()
