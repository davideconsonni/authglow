"""Shared settings resolution for AuthGlow's ASGI middleware."""

from typing import Optional

from authglow.core.config import Settings


class SettingsAwareMiddleware:
    """Base class that resolves the settings once per middleware instance.

    The constructor accepts an explicit ``Settings`` (used by ``main.py``
    and the tests) and falls back to ``core.config.get_settings`` lazily,
    so importing a middleware module does not force configuration to load.
    """

    def __init__(self, app, settings: Optional[Settings] = None):
        self.app = app
        self._settings = settings

    def _get_settings(self) -> Settings:
        if self._settings is not None:
            return self._settings
        from authglow.core.config import get_settings

        return get_settings()
