"""Reverse-proxy path-prefix support for a path-bearing issuer.

When ``settings.issuer`` has a path prefix (e.g. ``https://host/tenant``),
a reverse proxy may forward the prefix in the request path unchanged. This
middleware strips that prefix and records it as the ASGI ``root_path`` so
every route (including OIDC and RFC 8414 discovery) is reachable under the
external prefix without deriving URLs from Host / ``X-Forwarded-*`` headers.
"""

from urllib.parse import urlparse

from authglow.middleware.settings_base import SettingsAwareMiddleware


class IssuerPrefixMiddleware(SettingsAwareMiddleware):
    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return

        settings = self._get_settings()
        issuer = getattr(settings, "issuer", "") or ""
        issuer_path = (urlparse(issuer).path or "").rstrip("/")
        if not issuer_path:
            await self.app(scope, receive, send)
            return

        root_path = (scope.get("root_path", "") or "").rstrip("/")
        if root_path == issuer_path or root_path.endswith(issuer_path):
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "") or ""
        if path != issuer_path and not path.startswith(issuer_path + "/"):
            await self.app(scope, receive, send)
            return

        new_scope = dict(scope)
        new_scope["path"] = path[len(issuer_path) :] or "/"
        new_scope["root_path"] = (root_path + issuer_path) if root_path else issuer_path
        raw_path = scope.get("raw_path")
        if raw_path:
            try:
                raw_path_text = raw_path.decode("latin-1")
                new_scope["raw_path"] = raw_path_text[len(issuer_path) :].encode("latin-1")
            except Exception:
                pass
        await self.app(new_scope, receive, send)
