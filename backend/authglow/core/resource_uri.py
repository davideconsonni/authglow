"""Canonicalization of RFC 8707 / RFC 9728 Resource Server identifiers.

Single pure implementation used by Resource Server create/update and by
every request entry point that receives a ``resource`` parameter (spec
§2.6, §13.5).  The rules are deliberately conservative: an ambiguous URI
is rejected rather than normalised into a different identity.
"""

from __future__ import annotations

import ipaddress
import re
from typing import Any, Optional

RESOURCE_URI_MAX_LENGTH = 2048

LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})

_UNRESERVED = frozenset(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~"
)
_HEX_DIGITS = frozenset("0123456789abcdefABCDEF")
_SCHEME_RE = re.compile(r"^([A-Za-z][A-Za-z0-9+.-]*)://(.*)$", re.DOTALL)
_HOSTNAME_RE = re.compile(r"^[a-z0-9.-]+$")
_CONTROL_OR_DEL = {chr(c) for c in range(0x20)} | {"\x7f"}


class ResourceUriValidationError(ValueError):
    """Raised when a Resource URI violates the canonicalization rules."""


class ResourceUriReservedError(ValueError):
    """409 ``resource_uri_reserved``: URI or client ID collides with reserved namespace."""

    code = "resource_uri_reserved"

    def __init__(self, value: str, reason: str = "reserved resource URI or namespace") -> None:
        self.value = value
        self.reason = reason
        super().__init__(f"resource_uri_reserved: {reason} ({value})")


class ResourceUriImmutableError(ValueError):
    """409 ``resource_uri_immutable``: resource_uri cannot change after creation."""

    code = "resource_uri_immutable"

    def __init__(self, value: str = "") -> None:
        self.value = value
        super().__init__("resource_uri_immutable: resource_uri cannot be changed after creation")


def _fail(message: str) -> ResourceUriValidationError:
    return ResourceUriValidationError(message)


def _parse_authority(authority: str) -> tuple[str, str, Optional[int]]:
    """Return ``(canonical_host, comparison_host, port)``.

    ``canonical_host`` keeps IPv6 brackets (e.g. ``[::1]``); the
    comparison host used for loopback matching is unbracketed and
    lowercase.  Default ports are returned as ``None`` only after the
    scheme is known (handled by the caller) — here we return the parsed
    integer port.
    """
    if not authority:
        raise _fail("resource URI is missing a host")
    if "@" in authority:
        raise _fail("resource URI must not contain userinfo")
    if "%" in authority:
        raise _fail("resource URI host must use punycode, not percent-encoding")

    if authority.startswith("["):
        close = authority.find("]")
        if close == -1:
            raise _fail("resource URI has an invalid IPv6 host")
        host_literal = authority[1:close]
        remainder = authority[close + 1 :]
        port: Optional[int] = None
        if remainder:
            if not remainder.startswith(":"):
                raise _fail("resource URI has an invalid authority")
            port = _parse_port(remainder[1:])
        try:
            ip = ipaddress.IPv6Address(host_literal)
        except ValueError as exc:
            raise _fail("resource URI has an invalid IPv6 host") from exc
        canonical = f"[{ip.compressed.lower()}]"
        return canonical, ip.compressed.lower(), port

    if authority.count(":") > 1:
        raise _fail("resource URI has an unbracketed IPv6 host")

    port = None
    if ":" in authority:
        host_part, port_part = authority.rsplit(":", 1)
        port = _parse_port(port_part)
    else:
        host_part = authority

    if not host_part:
        raise _fail("resource URI is missing a host")
    if any(ord(ch) > 127 for ch in host_part):
        raise _fail("resource URI host must be ASCII/punycode")
    host_lower = host_part.lower()
    if not _HOSTNAME_RE.match(host_lower):
        raise _fail("resource URI has an invalid host")
    if ".." in host_lower or host_lower.startswith("."):
        raise _fail("resource URI has an invalid host")
    return host_lower, host_lower, port


def _parse_port(raw: str) -> int:
    if not raw or not raw.isdigit():
        raise _fail("resource URI has an invalid port")
    port = int(raw)
    if port < 1 or port > 65535:
        raise _fail("resource URI port is out of range")
    return port


def _canonicalize_path(path: str) -> str:
    if path == "":
        return ""
    if not path.startswith("/"):
        raise _fail("resource URI path must be absolute")

    out: list[str] = []
    i = 0
    length = len(path)
    while i < length:
        ch = path[i]
        if ch == "%":
            if i + 2 >= length or path[i + 1] not in _HEX_DIGITS or path[i + 2] not in _HEX_DIGITS:
                raise _fail("resource URI path has a malformed percent escape")
            hex_pair = path[i + 1 : i + 3]
            byte = int(hex_pair, 16)
            if byte < 0x20 or byte == 0x7F:
                raise _fail("resource URI path must not contain encoded control characters")
            if byte in (0x2F, 0x5C):
                raise _fail("resource URI path must not contain percent-encoded '/' or '\\'")
            decoded = chr(byte) if byte < 128 else None
            if decoded is not None and decoded in _UNRESERVED:
                out.append(decoded)
            else:
                out.append("%" + hex_pair.upper())
            i += 3
            continue
        if ch in _CONTROL_OR_DEL:
            raise _fail("resource URI must not contain control characters")
        out.append(ch)
        i += 1

    decoded_path = "".join(out)
    removed = _remove_dot_segments(decoded_path)
    if not removed.startswith("/"):
        raise _fail("resource URI path must be absolute")
    return removed


def _remove_dot_segments(path: str) -> str:
    """RFC 3986 §5.2.4 remove_dot_segments (exact, preserves empty segments)."""
    input_buffer = path
    output = ""
    while input_buffer:
        if input_buffer.startswith("../"):
            input_buffer = input_buffer[3:]
        elif input_buffer.startswith("./"):
            input_buffer = input_buffer[2:]
        elif input_buffer.startswith("/./"):
            input_buffer = "/" + input_buffer[3:]
        elif input_buffer == "/.":
            input_buffer = "/"
        elif input_buffer.startswith("/../"):
            input_buffer = "/" + input_buffer[4:]
            output = _drop_last_segment(output)
        elif input_buffer == "/..":
            input_buffer = "/"
            output = _drop_last_segment(output)
        elif input_buffer in (".", ".."):
            input_buffer = ""
        else:
            if input_buffer.startswith("/"):
                next_slash = input_buffer.find("/", 1)
            else:
                next_slash = input_buffer.find("/")
            if next_slash == -1:
                output += input_buffer
                input_buffer = ""
            else:
                output += input_buffer[:next_slash]
                input_buffer = input_buffer[next_slash:]
    return output


def _drop_last_segment(output: str) -> str:
    idx = output.rfind("/")
    if idx == -1:
        return ""
    return output[:idx]


def canonicalize_resource_uri(
    value: Any,
    *,
    allow_loopback_http: bool = False,
    allow_http_loopback: Optional[bool] = None,
    allow_http: Optional[bool] = None,
    settings: Any = None,
) -> str:
    """Validate and canonicalize a Resource Server identifier.

    ``allow_loopback_http`` enables ``http://`` only for loopback hosts
    and must only be combined with a non-production deployment.  When
    ``settings`` is given, the explicit dev-mode setting
    ``resource_server_allow_loopback_http`` is honoured and disabled in
    production.  ``allow_http_loopback`` is an alias for convenience.
    """
    if settings is not None:
        is_prod = bool(getattr(settings, "is_production", False))
        allow_loopback_http = bool(
            getattr(settings, "resource_server_allow_loopback_http", False) and not is_prod
        )
    if allow_http_loopback is not None:
        allow_loopback_http = bool(allow_http_loopback)
    if allow_http is not None:
        allow_loopback_http = bool(allow_http)

    if not isinstance(value, str):
        raise _fail("resource URI must be a string")
    if not value:
        raise _fail("resource URI must not be empty")
    if len(value) > RESOURCE_URI_MAX_LENGTH:
        raise _fail(f"resource URI must be at most {RESOURCE_URI_MAX_LENGTH} characters")
    if value != value.strip():
        raise _fail("resource URI must not have leading or trailing whitespace")
    if any(ch in _CONTROL_OR_DEL or ch.isspace() for ch in value):
        raise _fail("resource URI must not contain whitespace or control characters")
    if "\\" in value:
        raise _fail("resource URI must not contain backslashes")
    if "?" in value or "#" in value:
        raise _fail("resource URI must not contain a query or fragment")
    match = _SCHEME_RE.match(value)
    if not match:
        raise _fail("resource URI must be an absolute URI with scheme and authority")
    scheme = match.group(1).lower()
    rest = match.group(2)

    if scheme not in ("https", "http"):
        raise _fail(f"resource URI scheme must be https, got {scheme!r}")

    slash_idx = rest.find("/")
    if slash_idx == -1:
        authority, raw_path = rest, ""
    else:
        authority, raw_path = rest[:slash_idx], rest[slash_idx:]

    canonical_host, comparison_host, port = _parse_authority(authority)
    canonical_path = _canonicalize_path(raw_path)

    if scheme == "http":
        if not allow_loopback_http:
            raise _fail("resource URI must use https (http is only allowed for loopback in dev mode)")
        if comparison_host not in LOOPBACK_HOSTS:
            raise _fail("http resource URI is only allowed for loopback hosts")

    default_port = 443 if scheme == "https" else 80
    if port == default_port:
        port = None

    if canonical_path == "/":
        canonical_path = ""

    host_part = f"{canonical_host}:{port}" if port is not None else canonical_host
    return f"{scheme}://{host_part}{canonical_path}"


def is_valid_resource_uri(
    value: Any,
    *,
    allow_loopback_http: bool = False,
    allow_http_loopback: Optional[bool] = None,
    allow_http: Optional[bool] = None,
    settings: Any = None,
) -> bool:
    """Return ``True`` when *value* canonicalizes successfully."""
    try:
        canonicalize_resource_uri(
            value,
            allow_loopback_http=allow_loopback_http,
            allow_http_loopback=allow_http_loopback,
            allow_http=allow_http,
            settings=settings,
        )
        return True
    except ResourceUriValidationError:
        return False


# Intuitive aliases used by callers/tests.
normalize_resource_uri = canonicalize_resource_uri
validate_resource_uri = canonicalize_resource_uri
canonicalize_resource_uri_or_raise = canonicalize_resource_uri
is_resource_uri_valid = is_valid_resource_uri


def __getattr__(name: str):
    """Lazy re-exports for convenience imports (avoid import cycle)."""
    if name in {"ResourceUriNamespace", "get_resource_uri_namespace"}:
        from authglow.services import resource_uri_namespace as _ns

        return getattr(_ns, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
