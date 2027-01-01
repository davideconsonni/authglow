"""Shared canonicalization for RFC 8707 / RFC 9728 resource identifiers.

This module is the single pure implementation used by Resource Server
registration/update, the admin API, and every protocol entry point that
accepts a ``resource`` parameter. It implements the canonicalization rules
from the MCP authorization specification (spec §2.6 / §13.5):

* absolute ``https://host[:port][/path]`` (loopback ``http://`` only when
  the caller explicitly enables the non-production dev mode);
* no userinfo, query, fragment, backslash, control characters, raw Unicode
  hosts or leading/trailing whitespace;
* lowercase scheme and host, default-port removal;
* percent-encoded ``/`` (``%2F``) and ``\\`` (``%5C``) are rejected, as are
  malformed escapes and encoded NUL/control bytes;
* only percent-encoded unreserved characters are decoded (single pass),
  then RFC 3986 §5.2.4 dot-segment removal runs;
* remaining escape hex digits are uppercased;
* root path ``/`` is normalized to the host-only form; other trailing
  slashes and empty segments are preserved.
"""

from __future__ import annotations

import ipaddress
import re
from typing import Optional

MAX_RESOURCE_URI_LENGTH = 2048

_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
_UNRESERVED = frozenset(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~"
)
_HEX_RE = re.compile(r"^[0-9a-fA-F]{2}$")
_HOST_RE = re.compile(r"^[a-z0-9.-]+$")
_PORT_RE = re.compile(r"^[0-9]+$")


class ResourceUriError(ValueError):
    """Raised when a resource URI is invalid or cannot be canonicalized."""


def _is_control_or_space(ch: str) -> bool:
    code = ord(ch)
    return code <= 0x20 or code == 0x7F


def _decode_unreserved_and_validate_path(path: str) -> str:
    """Validate percent escapes and decode only unreserved characters (one pass)."""
    out: list[str] = []
    i = 0
    length = len(path)
    while i < length:
        ch = path[i]
        if _is_control_or_space(ch):
            raise ResourceUriError("resource URI contains control characters or whitespace")
        if ch == "%":
            if i + 2 >= length:
                raise ResourceUriError("resource URI contains a malformed percent escape")
            hex_digits = path[i + 1 : i + 3]
            if not _HEX_RE.match(hex_digits):
                raise ResourceUriError("resource URI contains a malformed percent escape")
            value = int(hex_digits, 16)
            if value <= 0x1F or value == 0x7F:
                raise ResourceUriError(
                    "resource URI path contains a percent-encoded control character"
                )
            if value in (0x2F, 0x5C):  # '/' and '\'
                raise ResourceUriError(
                    "resource URI path must not contain percent-encoded '/' or '\\'"
                )
            decoded = chr(value)
            if decoded in _UNRESERVED:
                out.append(decoded)
            else:
                out.append(f"%{hex_digits.upper()}")
            i += 3
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _remove_dot_segments(path: str) -> str:
    """RFC 3986 §5.2.4 remove_dot_segments, preserving empty segments."""
    input_buffer = path
    output: list[str] = []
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
            if output:
                output.pop()
        elif input_buffer == "/..":
            input_buffer = "/"
            if output:
                output.pop()
        elif input_buffer in (".", ".."):
            input_buffer = ""
        else:
            if input_buffer.startswith("/"):
                next_slash = input_buffer.find("/", 1)
            else:
                next_slash = input_buffer.find("/")
            if next_slash == -1:
                output.append(input_buffer)
                input_buffer = ""
            else:
                output.append(input_buffer[:next_slash])
                input_buffer = input_buffer[next_slash:]
    return "".join(output)


def _parse_authority(authority: str) -> tuple[str, Optional[int], bool]:
    """Return (host, port, is_ipv6_bracketed) or raise ResourceUriError."""
    if not authority:
        raise ResourceUriError("resource URI is missing a host")
    if "@" in authority:
        raise ResourceUriError("resource URI must not contain userinfo")
    if "%" in authority:
        raise ResourceUriError("resource URI host must not contain percent escapes")

    if authority.startswith("["):
        closing = authority.find("]")
        if closing == -1:
            raise ResourceUriError("resource URI has an invalid IPv6 host")
        host = authority[1:closing].lower()
        rest = authority[closing + 1 :]
        try:
            ipaddress.IPv6Address(host)
        except ValueError as exc:
            raise ResourceUriError("resource URI has an invalid IPv6 host") from exc
        host_out = f"[{host}]"
        is_ipv6 = True
        if not rest:
            return host_out, None, is_ipv6
        if not rest.startswith(":"):
            raise ResourceUriError("resource URI has an invalid authority")
        port_part = rest[1:]
        return host_out, _parse_port(port_part), is_ipv6

    if authority.count(":") > 1:
        raise ResourceUriError("resource URI has an invalid authority")
    if ":" in authority:
        host_raw, port_part = authority.rsplit(":", 1)
        port = _parse_port(port_part)
    else:
        host_raw, port = authority, None
    host = host_raw.lower()
    if not host:
        raise ResourceUriError("resource URI is missing a host")
    try:
        host.encode("ascii")
    except UnicodeEncodeError as exc:
        raise ResourceUriError("resource URI host must be ASCII/punycode") from exc
    if not _HOST_RE.match(host):
        raise ResourceUriError("resource URI has an invalid host")
    return host, port, False


def _parse_port(port_part: str) -> int:
    if not port_part or not _PORT_RE.match(port_part):
        raise ResourceUriError("resource URI has an invalid port")
    port = int(port_part)
    if port < 1 or port > 65535:
        raise ResourceUriError("resource URI port is out of range")
    return port


def canonicalize_resource_uri(value: str, *, allow_loopback_http: bool = False) -> str:
    """Return the canonical form of *value* or raise :class:`ResourceUriError`."""
    if not isinstance(value, str):
        raise ResourceUriError("resource URI must be a string")
    if not value:
        raise ResourceUriError("resource URI is required")
    if len(value) > MAX_RESOURCE_URI_LENGTH:
        raise ResourceUriError(
            f"resource URI must be at most {MAX_RESOURCE_URI_LENGTH} characters"
        )
    if value != value.strip():
        raise ResourceUriError("resource URI must not have leading or trailing whitespace")
    for ch in value:
        if ord(ch) < 0x20 or ord(ch) == 0x7F:
            raise ResourceUriError("resource URI contains control characters")
        if ch == "\\":
            raise ResourceUriError("resource URI must not contain backslashes")
    if any(ch.isspace() for ch in value):
        raise ResourceUriError("resource URI must not contain whitespace")
    if "#" in value:
        raise ResourceUriError("resource URI must not contain a fragment")
    if "?" in value:
        raise ResourceUriError("resource URI must not contain a query")

    scheme_sep = value.find("://")
    if scheme_sep <= 0:
        raise ResourceUriError("resource URI must be an absolute URI with a scheme and host")
    scheme_raw = value[:scheme_sep]
    if not re.match(r"^[A-Za-z][A-Za-z0-9+.-]*$", scheme_raw):
        raise ResourceUriError("resource URI has an invalid scheme")
    scheme = scheme_raw.lower()
    if scheme not in ("https", "http"):
        raise ResourceUriError(f"resource URI scheme must be https, got {scheme_raw!r}")
    remainder = value[scheme_sep + 3 :]
    slash_index = remainder.find("/")
    if slash_index == -1:
        authority = remainder
        raw_path = ""
    else:
        authority = remainder[:slash_index]
        raw_path = remainder[slash_index:]

    host, port, _is_ipv6 = _parse_authority(authority)
    bare_host = host[1:-1] if host.startswith("[") and host.endswith("]") else host

    if scheme == "http":
        if bare_host not in _LOOPBACK_HOSTS:
            raise ResourceUriError("resource URI must use https for non-loopback hosts")
        if not allow_loopback_http:
            raise ResourceUriError(
                "http resource URIs are only allowed for loopback hosts in explicit dev mode"
            )

    default_port = 443 if scheme == "https" else 80
    if port is not None and port == default_port:
        port = None
    netloc = host if port is None else f"{host}:{port}"

    processed_path = _decode_unreserved_and_validate_path(raw_path)
    processed_path = _remove_dot_segments(processed_path)
    if processed_path == "/":
        processed_path = ""
    if processed_path and not processed_path.startswith("/"):
        processed_path = "/" + processed_path

    canonical = f"{scheme}://{netloc}{processed_path}"
    if len(canonical) > MAX_RESOURCE_URI_LENGTH:
        raise ResourceUriError(
            f"resource URI must be at most {MAX_RESOURCE_URI_LENGTH} characters"
        )
    return canonical


def __getattr__(name: str):
    """Lazily expose the namespace guard alongside the canonicalizer."""
    if name in {
        "ResourceUriNamespace",
        "ResourceUriReservedError",
        "ResourceUriImmutableError",
    }:
        from authglow.services import resource_uri_namespace

        return getattr(resource_uri_namespace, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
