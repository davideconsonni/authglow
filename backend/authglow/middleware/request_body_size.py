"""Request body size limiter middleware for AuthGlow.

Rejects HTTP requests whose body exceeds a configurable maximum size.
Uses Content-Length header for fast pre-flight rejection and pre-reads
the body to enforce the limit for chunked transfer-encoding.
"""

from typing import Optional

from authglow.middleware.settings_base import SettingsAwareMiddleware


class MaxBodySizeMiddleware(SettingsAwareMiddleware):
    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        settings = self._get_settings()
        max_bytes = settings.max_request_body_size_mb * 1024 * 1024
        if self._is_dcr_path(scope):
            dcr_limit = int(getattr(settings, "dcr_max_request_bytes", 0) or 0)
            if dcr_limit > 0:
                max_bytes = min(max_bytes, dcr_limit)

        content_length = self._get_content_length(scope)
        if content_length is not None and content_length > max_bytes:
            await self._send_413(send, max_bytes)
            return

        body_chunks: list[bytes] = []
        body_total = 0
        more_body = True

        while more_body:
            message = await receive()
            if message["type"] == "http.disconnect":
                break
            if message["type"] != "http.request":
                continue
            chunk = message.get("body", b"")
            body_total += len(chunk)
            more_body = message.get("more_body", False)

            if body_total > max_bytes:
                while more_body:
                    message = await receive()
                    more_body = message.get("more_body", False)
                await self._send_413(send, max_bytes)
                return

            body_chunks.append(chunk)

        chunk_index = 0

        async def _replay_receive():
            nonlocal chunk_index
            if chunk_index >= len(body_chunks):
                return {"type": "http.request", "body": b"", "more_body": False}
            chunk = body_chunks[chunk_index]
            chunk_index += 1
            more = chunk_index < len(body_chunks)
            return {"type": "http.request", "body": chunk, "more_body": more}

        await self.app(scope, _replay_receive, send)

    @staticmethod
    def _is_dcr_path(scope) -> bool:
        raw_path = scope.get("path", "") or ""
        root_path = (scope.get("root_path", "") or "").rstrip("/")
        route_path = raw_path
        if root_path and raw_path.startswith(root_path):
            route_path = raw_path[len(root_path) :] or "/"
        for candidate in (route_path, raw_path):
            if candidate == "/oauth2/register" or candidate.startswith("/oauth2/register/"):
                return True
            if candidate.endswith("/oauth2/register") or "/oauth2/register/" in candidate:
                return True
        return False

    @staticmethod
    def _get_content_length(scope) -> Optional[int]:
        for header_name, header_value in scope.get("headers", []):
            if header_name == b"content-length":
                try:
                    return int(header_value.decode())
                except (ValueError, UnicodeDecodeError):
                    return None
        return None

    @staticmethod
    async def _send_413(send, max_bytes: int):
        body = (
            b'{"detail":"Request body exceeds maximum allowed size of '
            + str(max_bytes).encode()
            + b' bytes"}'
        )
        await send(
            {
                "type": "http.response.start",
                "status": 413,
                "headers": [
                    (b"content-type", b"application/json"),
                ],
            }
        )
        await send(
            {
                "type": "http.response.body",
                "body": body,
            }
        )
