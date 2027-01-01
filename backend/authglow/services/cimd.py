"""Client ID Metadata Documents (CIMD) resolver (spec §3.10 / §13.5–§13.12).

The resolver is opt-in (``settings.cimd_enabled``) and implements the full
validation/fetch/cache pipeline:

* exact raw-string URL ``client_id`` validation (lowercase ``https://``,
  non-root path, no dot segments including percent-encoded, no query /
  fragment / userinfo, length cap);
* namespace collision rejection **before** allowlist evaluation or any
  outbound fetch (exact match against active/tombstoned Resource URIs and
  protected identifiers);
* SSRF-safe fetch: DNS resolution once, reject non-global-unicast RFC 6890
  addresses, pin the connection to the validated IP while preserving the
  original hostname for TLS SNI/verification, no redirects, no cookies/auth,
  ``Accept: application/json`` + ``Accept-Encoding: identity``, timeouts,
  streamed 5 KiB cap and strict JSON content-type/decode;
* strict document validation (client_id exact match, client_name,
  redirect_uris, grant/response intersections, no shared-secret methods,
  default auth method ``none``, optional inline single-RSA ``private_key_jwt``);
* validated-only caching with Cache-Control/TTL clamp, single-flight per
  client, per-host backoff, stale-if-error, ETag/Last-Modified conditional
  revalidation, no negative caching;
* terminal vs transient failures for wire-level error mapping.

The resolver itself is transport-agnostic through injectable seams
(``fetch_document`` / ``transport`` / ``dns_resolver`` / ``clock``) so tests
can exercise every branch deterministically without network I/O.
"""

from __future__ import annotations

import asyncio
import hashlib
import inspect
import ipaddress
import json
import re
import socket
import ssl
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, List, Optional, Sequence, Tuple
from urllib.parse import urlparse

import httpx
from jwt.algorithms import RSAAlgorithm

from authglow.core.resource_uri import ResourceUriReservedError
from authglow.core.scopes import validate_scope_tokens
from authglow.models.oauth_client import OAuth2Client
from authglow.services.resource_uri_namespace import ResourceUriNamespace

CIMD_MAX_CLIENT_ID_LENGTH = 2048
CIMD_MAX_REDIRECT_URIS = 10
CIMD_MAX_REDIRECT_URI_LENGTH = 2048
CIMD_MAX_CLIENT_NAME_LENGTH = 128
CIMD_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
CIMD_ALLOWED_AUTH_METHODS = frozenset({"none", "private_key_jwt"})
CIMD_SHARED_SECRET_AUTH_METHODS = frozenset(
    {"client_secret_basic", "client_secret_post", "client_secret_jwt"}
)
CIMD_SUPPORTED_GRANTS = frozenset({"authorization_code", "refresh_token"})
CIMD_SUPPORTED_RESPONSE_TYPES = frozenset({"code"})
CIMD_LOOPBACK_REDIRECT_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})

_HOSTNAME_LABEL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_HEX_DIGITS = frozenset("0123456789abcdefABCDEF")
_PRIVATE_JWK_FIELDS = frozenset({"d", "p", "q", "dp", "dq", "qi", "oth", "k"})


class CIMDResolutionError(Exception):
    """A CIMD resolution/validation failure.

    ``terminal=True`` failures map to ``invalid_client`` (400); transient
    failures map to ``temporarily_unavailable`` (503).
    """

    def __init__(
        self,
        reason: str,
        description: str = "",
        *,
        terminal: bool = True,
        client_id: str = "",
        host: Optional[str] = None,
        client_id_mismatch: bool = False,
    ) -> None:
        self.reason = reason
        self.description = description or reason
        self.terminal = terminal
        self.client_id = client_id
        self.host = host
        self.client_id_mismatch = client_id_mismatch
        super().__init__(self.description)

    @property
    def status_code(self) -> int:
        return 400 if self.terminal else 503

    @property
    def error(self) -> str:
        return "invalid_client" if self.terminal else "temporarily_unavailable"


@dataclass(frozen=True)
class ParsedCIMDURL:
    raw: str
    host: str
    port: int
    explicit_port: Optional[int]
    authority: str
    path: str
    is_loopback: bool
    is_ip_literal: bool


@dataclass(frozen=True)
class ValidatedCIMDDocument:
    client_id: str
    client_name: str
    redirect_uris: List[str]
    grant_types: List[str]
    response_types: List[str]
    token_endpoint_auth_method: str
    public_jwk: Optional[Dict[str, Any]]
    allowed_scopes: List[str]
    client_uri: Optional[str]
    logo_uri: Optional[str]
    tos_uri: Optional[str]
    policy_uri: Optional[str]
    metadata_hash: str
    security_fields: Dict[str, Any]
    document: Dict[str, Any]


@dataclass(frozen=True)
class CIMDResolution:
    client: OAuth2Client
    document: Dict[str, Any]
    metadata_hash: str
    security_fields: Dict[str, Any]
    parsed_url: ParsedCIMDURL
    from_cache: bool = False
    stale: bool = False
    metadata_changed: bool = False
    changed_fields: List[str] = field(default_factory=list)


@dataclass
class _CacheEntry:
    parsed_url: ParsedCIMDURL
    validated: ValidatedCIMDDocument
    client: OAuth2Client
    etag: Optional[str]
    last_modified: Optional[str]
    fetched_at: float
    expires_at: float
    ttl: int
    requires_revalidation: bool


@dataclass(frozen=True)
class _FetchResult:
    status: int
    headers: Dict[str, str]
    body: bytes
    url: str = ""


def _cimd_protected_identifiers(settings: Any) -> set[str]:
    raw = getattr(settings, "cimd_protected_identifiers", []) or []
    if isinstance(raw, str):
        items = [part.strip() for part in raw.split(",") if part.strip()]
    else:
        items = [str(item) for item in raw if str(item)]
    return set(items) | {"authglow-internal"}


def _settings_has_storage(settings: Any) -> bool:
    return isinstance(getattr(settings, "storage_path", None), str)


def _loopback_allowed(settings: Any) -> bool:
    enabled = bool(getattr(settings, "cimd_allow_loopback", False))
    if not enabled:
        return False
    return not bool(getattr(settings, "is_production", False))


def _is_global_unicast(ip: Any) -> bool:
    """True only for a global-unicast RFC 6890 address."""
    if hasattr(ip, "ipv4_mapped") and getattr(ip, "ipv4_mapped", None) is not None:
        ip = ip.ipv4_mapped
    if getattr(ip, "is_multicast", False):
        return False
    if getattr(ip, "is_loopback", False):
        return False
    if getattr(ip, "is_private", False) or getattr(ip, "is_link_local", False):
        return False
    if getattr(ip, "is_unspecified", False) or getattr(ip, "is_reserved", False):
        return False
    return bool(getattr(ip, "is_global", False))


def _parse_port(raw: str, client_id: str) -> int:
    if not raw or not raw.isdigit():
        raise CIMDResolutionError(
            "invalid_client_id_url",
            "client_id has an invalid port",
            client_id=client_id,
        )
    port = int(raw)
    if port < 1 or port > 65535:
        raise CIMDResolutionError(
            "invalid_client_id_url",
            "client_id port is out of range",
            client_id=client_id,
        )
    return port


def _validate_cimd_path(path: str, client_id: str) -> None:
    if not path.startswith("/"):
        raise CIMDResolutionError(
            "non_root_path_required",
            "CIMD client_id must have a non-root path",
            client_id=client_id,
        )
    if path == "/" or path.strip("/") == "":
        raise CIMDResolutionError(
            "non_root_path_required",
            "CIMD client_id must have a non-root path",
            client_id=client_id,
        )

    for segment in path[1:].split("/"):
        if segment in (".", ".."):
            raise CIMDResolutionError(
                "dot_segment_rejected",
                "CIMD client_id path must not contain dot segments",
                client_id=client_id,
            )
        decoded_segment: List[str] = []
        index = 0
        while index < len(segment):
            ch = segment[index]
            if ch == "%":
                if (
                    index + 2 >= len(segment)
                    or segment[index + 1] not in _HEX_DIGITS
                    or segment[index + 2] not in _HEX_DIGITS
                ):
                    raise CIMDResolutionError(
                        "malformed_percent_escape",
                        "CIMD client_id path has a malformed percent escape",
                        client_id=client_id,
                    )
                byte = int(segment[index + 1 : index + 3], 16)
                if byte in (0x2F, 0x5C):
                    raise CIMDResolutionError(
                        "encoded_path_separator_rejected",
                        "CIMD client_id path must not contain percent-encoded '/' or '\\'",
                        client_id=client_id,
                    )
                if byte < 0x20 or byte == 0x7F:
                    raise CIMDResolutionError(
                        "encoded_control_rejected",
                        "CIMD client_id path must not contain encoded control characters",
                        client_id=client_id,
                    )
                decoded_segment.append(chr(byte) if byte < 128 else "?")
                index += 3
                continue
            if ord(ch) < 0x21 or ord(ch) == 0x7F or ch == "\\":
                raise CIMDResolutionError(
                    "invalid_client_id_url",
                    "CIMD client_id path contains whitespace, control characters or backslashes",
                    client_id=client_id,
                )
            decoded_segment.append(ch)
            index += 1
        if "".join(decoded_segment) in (".", ".."):
            raise CIMDResolutionError(
                "dot_segment_rejected",
                "CIMD client_id path must not contain dot segments",
                client_id=client_id,
            )


def parse_cimd_client_id_url(client_id: Any, settings: Any = None) -> ParsedCIMDURL:
    """Validate and parse a CIMD URL ``client_id`` without rewriting it."""
    if not isinstance(client_id, str) or not client_id:
        raise CIMDResolutionError(
            "invalid_client_id_url", "client_id must be a non-empty string"
        )
    if len(client_id) > CIMD_MAX_CLIENT_ID_LENGTH:
        raise CIMDResolutionError(
            "client_id_too_long",
            f"client_id must be at most {CIMD_MAX_CLIENT_ID_LENGTH} characters",
            client_id=client_id,
        )
    if client_id != client_id.strip():
        raise CIMDResolutionError(
            "invalid_client_id_url",
            "client_id must not have surrounding whitespace",
            client_id=client_id,
        )
    if any(
        ord(ch) < 0x21 or ord(ch) == 0x7F or ch.isspace() or ch == "\\" or ord(ch) > 127
        for ch in client_id
    ):
        raise CIMDResolutionError(
            "invalid_client_id_url",
            "client_id must be ASCII without whitespace, control characters or backslashes",
            client_id=client_id,
        )
    if "?" in client_id or "#" in client_id:
        raise CIMDResolutionError(
            "query_or_fragment_rejected",
            "client_id must not contain a query or fragment",
            client_id=client_id,
        )
    if not client_id.startswith("https://"):
        raise CIMDResolutionError(
            "invalid_client_id_url",
            "CIMD client_id must use lowercase https://",
            client_id=client_id,
        )

    rest = client_id[len("https://") :]
    slash = rest.find("/")
    if slash == -1:
        raise CIMDResolutionError(
            "non_root_path_required",
            "CIMD client_id must include a non-root path",
            client_id=client_id,
        )
    authority = rest[:slash]
    path = rest[slash:]
    if not authority:
        raise CIMDResolutionError(
            "invalid_client_id_url", "client_id is missing a host", client_id=client_id
        )
    if "@" in authority or "%" in authority:
        raise CIMDResolutionError(
            "invalid_client_id_url",
            "client_id host must not contain userinfo or percent-encoding",
            client_id=client_id,
        )

    explicit_port: Optional[int] = None
    is_ip_literal = False
    is_loopback = False

    if authority.startswith("["):
        close = authority.find("]")
        if close == -1:
            raise CIMDResolutionError(
                "invalid_client_id_url",
                "client_id has an invalid IPv6 literal",
                client_id=client_id,
            )
        host_part = authority[1:close]
        remainder = authority[close + 1 :]
        if remainder:
            if not remainder.startswith(":"):
                raise CIMDResolutionError(
                    "invalid_client_id_url",
                    "client_id has an invalid authority",
                    client_id=client_id,
                )
            explicit_port = _parse_port(remainder[1:], client_id)
        try:
            ip = ipaddress.IPv6Address(host_part)
        except ValueError as exc:
            raise CIMDResolutionError(
                "invalid_client_id_url",
                "client_id has an invalid IPv6 literal",
                client_id=client_id,
            ) from exc
        host = ip.compressed.lower()
        is_ip_literal = True
        is_loopback = bool(ip.is_loopback)
    else:
        if authority.count(":") > 1:
            raise CIMDResolutionError(
                "invalid_client_id_url",
                "client_id has an unbracketed IPv6 literal",
                client_id=client_id,
            )
        if ":" in authority:
            host_part, port_part = authority.rsplit(":", 1)
            explicit_port = _parse_port(port_part, client_id)
        else:
            host_part = authority
        if not host_part:
            raise CIMDResolutionError(
                "invalid_client_id_url", "client_id is missing a host", client_id=client_id
            )
        try:
            ipv4 = ipaddress.IPv4Address(host_part)
        except ValueError:
            ipv4 = None
        if ipv4 is not None:
            host = str(ipv4)
            is_ip_literal = True
            is_loopback = bool(ipv4.is_loopback)
        else:
            host_lower = host_part.lower()
            labels = host_lower.split(".")
            if (
                len(host_lower) > 253
                or host_lower.startswith(".")
                or host_lower.endswith(".")
                or ".." in host_lower
                or any(not _HOSTNAME_LABEL_RE.match(label) for label in labels)
            ):
                raise CIMDResolutionError(
                    "invalid_client_id_url",
                    "client_id has an invalid DNS host",
                    client_id=client_id,
                )
            if all(label.isdigit() for label in labels):
                raise CIMDResolutionError(
                    "invalid_client_id_url",
                    "client_id has an invalid IP literal",
                    client_id=client_id,
                )
            host = host_lower
            is_loopback = host_lower == "localhost" or host_lower.endswith(".localhost")

    loopback_allowed = _loopback_allowed(settings)
    if is_loopback:
        if not loopback_allowed:
            raise CIMDResolutionError(
                "loopback_not_allowed",
                "loopback CIMD client IDs are disabled (dev-only policy)",
                client_id=client_id,
                host=host,
            )
    elif is_ip_literal:
        ip_obj = ipaddress.ip_address(host)
        if not _is_global_unicast(ip_obj):
            raise CIMDResolutionError(
                "special_ip_rejected",
                "CIMD client_id host resolves to a non-global/special-use address",
                client_id=client_id,
                host=host,
            )

    _validate_cimd_path(path, client_id)

    port = explicit_port if explicit_port is not None else 443
    authority_out = authority
    return ParsedCIMDURL(
        raw=client_id,
        host=host,
        port=port,
        explicit_port=explicit_port,
        authority=authority_out,
        path=path,
        is_loopback=is_loopback,
        is_ip_literal=is_ip_literal,
    )


def validate_cimd_client_id_url(client_id: Any, settings: Any = None) -> ParsedCIMDURL:
    """Public URL validator; also rejects issuer/protected identifiers."""
    parsed = parse_cimd_client_id_url(client_id, settings=settings)
    if settings is not None:
        if client_id == getattr(settings, "issuer", None):
            raise CIMDResolutionError(
                "protected_identifier_rejected",
                "client_id equals the configured issuer",
                client_id=str(client_id),
            )
        if client_id in _cimd_protected_identifiers(settings):
            raise CIMDResolutionError(
                "protected_identifier_rejected",
                "client_id equals a protected identifier",
                client_id=str(client_id),
            )
    return parsed


def validate_cimd_redirect_uri(uri: Any, *, field_name: str = "redirect_uri") -> str:
    """Validate a CIMD redirect_uri (HTTPS or RFC 8252 loopback HTTP)."""
    if not isinstance(uri, str) or not uri:
        raise CIMDResolutionError(
            "invalid_redirect_uri", f"{field_name} must be a non-empty string"
        )
    if len(uri) > CIMD_MAX_REDIRECT_URI_LENGTH:
        raise CIMDResolutionError(
            "invalid_redirect_uri",
            f"{field_name} must be at most {CIMD_MAX_REDIRECT_URI_LENGTH} characters",
        )
    if uri != uri.strip():
        raise CIMDResolutionError(
            "invalid_redirect_uri", f"{field_name} must not have surrounding whitespace"
        )
    if any(ord(ch) < 0x21 or ord(ch) == 0x7F for ch in uri):
        raise CIMDResolutionError(
            "invalid_redirect_uri",
            f"{field_name} must not contain whitespace or control characters",
        )
    if "\\" in uri or "#" in uri or "*" in uri:
        raise CIMDResolutionError(
            "invalid_redirect_uri",
            f"{field_name} must not contain fragments, wildcards or backslashes",
        )
    parsed = urlparse(uri)
    scheme = parsed.scheme.lower()
    if scheme not in ("http", "https"):
        raise CIMDResolutionError(
            "invalid_redirect_uri", f"{field_name} has an invalid scheme"
        )
    if not uri.lower().startswith(f"{scheme}://"):
        raise CIMDResolutionError(
            "invalid_redirect_uri", f"{field_name} must be an absolute URL"
        )
    if not parsed.netloc or not parsed.hostname:
        raise CIMDResolutionError(
            "invalid_redirect_uri", f"{field_name} must include a host"
        )
    if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        raise CIMDResolutionError(
            "invalid_redirect_uri", f"{field_name} must not contain userinfo"
        )
    try:
        parsed.port
    except ValueError as exc:
        raise CIMDResolutionError(
            "invalid_redirect_uri", f"{field_name} has an invalid port"
        ) from exc
    host = parsed.hostname.lower()
    if scheme == "http" and host not in CIMD_LOOPBACK_HOSTS:
        raise CIMDResolutionError(
            "invalid_redirect_uri",
            f"{field_name} must use https (http is only allowed for loopback)",
        )
    return uri


def validate_cimd_informative_uri(uri: Any, *, field_name: str) -> str:
    """Validate an informative metadata URI (HTTPS / loopback HTTP only)."""
    try:
        return validate_cimd_redirect_uri(uri, field_name=field_name)
    except CIMDResolutionError as exc:
        raise CIMDResolutionError(
            "invalid_informative_uri",
            f"{field_name} must be an https or loopback http URI",
        ) from exc


def _validate_public_jwks(jwks: Any, settings: Any = None) -> Dict[str, Any]:
    if not isinstance(jwks, dict):
        raise CIMDResolutionError("invalid_jwks", "jwks must be a JSON object")
    keys = jwks.get("keys")
    if not isinstance(keys, list) or len(keys) != 1:
        raise CIMDResolutionError(
            "invalid_jwks", "v1 private_key_jwt requires exactly one inline RSA JWK"
        )
    jwk = keys[0]
    if not isinstance(jwk, dict):
        raise CIMDResolutionError("invalid_jwks", "JWK entry must be an object")
    if any(field in jwk for field in _PRIVATE_JWK_FIELDS):
        raise CIMDResolutionError(
            "private_key_material_rejected",
            "inline jwks must not contain private key material",
        )
    if jwk.get("kty") != "RSA":
        raise CIMDResolutionError("invalid_jwks", "only RSA inline JWKs are supported")
    n = jwk.get("n")
    e = jwk.get("e")
    if not isinstance(n, str) or not n or not isinstance(e, str) or not e:
        raise CIMDResolutionError(
            "invalid_jwks", "RSA JWK must contain non-empty 'n' and 'e'"
        )
    if "use" in jwk and jwk.get("use") != "sig":
        raise CIMDResolutionError("invalid_jwks", "RSA JWK 'use' must be 'sig'")
    if "alg" in jwk and jwk.get("alg") != "RS256":
        raise CIMDResolutionError("invalid_jwks", "RSA JWK 'alg' must be 'RS256'")
    public_jwk = {
        "kty": "RSA",
        "n": n,
        "e": e,
    }
    for optional in ("kid", "use", "alg"):
        value = jwk.get(optional)
        if isinstance(value, str) and value:
            public_jwk[optional] = value
    try:
        RSAAlgorithm.from_jwk(public_jwk)
    except Exception as exc:
        raise CIMDResolutionError("invalid_jwks", "invalid RSA JWK") from exc
    return public_jwk


def _validate_document_fields(
    requested_client_id: str,
    document: Dict[str, Any],
    settings: Any,
) -> ValidatedCIMDDocument:
    if not isinstance(document, dict):
        raise CIMDResolutionError(
            "invalid_document", "CIMD document must be a JSON object"
        )

    doc_client_id = document.get("client_id")
    if not isinstance(doc_client_id, str) or not doc_client_id:
        raise CIMDResolutionError(
            "invalid_document", "CIMD document is missing client_id"
        )
    if doc_client_id != requested_client_id:
        raise CIMDResolutionError(
            "client_id_mismatch",
            "CIMD document client_id does not match the requested client_id",
            client_id=requested_client_id,
            client_id_mismatch=True,
        )

    if any(str(key).startswith("client_secret") for key in document.keys()):
        raise CIMDResolutionError(
            "shared_secret_not_allowed",
            "CIMD documents must not contain client_secret fields",
        )

    client_name = document.get("client_name")
    if not isinstance(client_name, str) or not client_name.strip():
        raise CIMDResolutionError(
            "invalid_document", "client_name is required and must be non-empty"
        )
    if len(client_name) > CIMD_MAX_CLIENT_NAME_LENGTH:
        raise CIMDResolutionError(
            "invalid_document",
            f"client_name must be at most {CIMD_MAX_CLIENT_NAME_LENGTH} characters",
        )
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in client_name):
        raise CIMDResolutionError(
            "invalid_document", "client_name must not contain control characters"
        )

    redirect_uris = document.get("redirect_uris")
    if not isinstance(redirect_uris, list) or not redirect_uris:
        raise CIMDResolutionError(
            "invalid_redirect_uris", "redirect_uris is required and must be a non-empty array"
        )
    if len(redirect_uris) > CIMD_MAX_REDIRECT_URIS:
        raise CIMDResolutionError(
            "invalid_redirect_uris",
            f"redirect_uris may contain at most {CIMD_MAX_REDIRECT_URIS} entries",
        )
    validated_redirect_uris: List[str] = []
    for uri in redirect_uris:
        validated_redirect_uris.append(validate_cimd_redirect_uri(uri))

    grant_types = document.get("grant_types")
    if not isinstance(grant_types, list) or not all(
        isinstance(item, str) for item in grant_types
    ):
        raise CIMDResolutionError(
            "invalid_grant_types", "grant_types must be an array of strings"
        )
    supported_grants = [g for g in grant_types if g in CIMD_SUPPORTED_GRANTS]
    if not supported_grants:
        raise CIMDResolutionError(
            "invalid_grant_types",
            "grant_types must include authorization_code and/or refresh_token",
        )

    response_types = document.get("response_types")
    if not isinstance(response_types, list) or not all(
        isinstance(item, str) for item in response_types
    ):
        raise CIMDResolutionError(
            "invalid_response_types", "response_types must be an array of strings"
        )
    if not any(r in CIMD_SUPPORTED_RESPONSE_TYPES for r in response_types):
        raise CIMDResolutionError(
            "invalid_response_types", "response_types must include 'code'"
        )

    raw_auth_method = document.get("token_endpoint_auth_method", None)
    if raw_auth_method is None:
        auth_method = "none"
    elif not isinstance(raw_auth_method, str):
        raise CIMDResolutionError(
            "invalid_auth_method", "token_endpoint_auth_method must be a string"
        )
    else:
        if raw_auth_method in CIMD_SHARED_SECRET_AUTH_METHODS:
            raise CIMDResolutionError(
                "shared_secret_not_allowed",
                "CIMD clients must not use shared-secret authentication methods",
            )
        if raw_auth_method not in CIMD_ALLOWED_AUTH_METHODS:
            raise CIMDResolutionError(
                "invalid_auth_method",
                "token_endpoint_auth_method must be 'none' or 'private_key_jwt'",
            )
        auth_method = raw_auth_method

    public_jwk: Optional[Dict[str, Any]] = None
    raw_jwks = document.get("jwks")
    if raw_jwks is not None:
        public_jwk = _validate_public_jwks(raw_jwks, settings)
    if auth_method == "private_key_jwt":
        if public_jwk is None:
            raise CIMDResolutionError(
                "private_key_jwt_requires_jwks",
                "private_key_jwt requires an inline single-RSA 'jwks'",
            )
    else:
        # v1 only supports private_key_jwt with an inline JWK; never fetch
        # jwks_uri, and never carry a JWK for a none client.
        public_jwk = None

    raw_scope = document.get("scope")
    if raw_scope is None:
        scope_value = str(
            getattr(settings, "cimd_default_allowed_scopes", "openid profile email read")
        )
    elif not isinstance(raw_scope, str):
        raise CIMDResolutionError("invalid_scope", "scope must be a string")
    else:
        scope_value = raw_scope
    if not scope_value.strip():
        scope_value = str(
            getattr(settings, "cimd_default_allowed_scopes", "openid profile email read")
        )
    scopes = scope_value.split()
    try:
        validate_scope_tokens(scopes)
    except ValueError as exc:
        raise CIMDResolutionError(
            "invalid_scope", "CIMD document scope contains invalid tokens"
        ) from exc
    allowed_scopes: List[str] = []
    for scope in scopes:
        if scope not in allowed_scopes:
            allowed_scopes.append(scope)

    client_uri = document.get("client_uri")
    if client_uri is not None:
        client_uri = validate_cimd_informative_uri(client_uri, field_name="client_uri")
    logo_uri = document.get("logo_uri")
    if logo_uri is not None:
        logo_uri = validate_cimd_informative_uri(logo_uri, field_name="logo_uri")
    tos_uri = document.get("tos_uri")
    if tos_uri is not None:
        tos_uri = validate_cimd_informative_uri(tos_uri, field_name="tos_uri")
    policy_uri = document.get("policy_uri")
    if policy_uri is not None:
        policy_uri = validate_cimd_informative_uri(policy_uri, field_name="policy_uri")

    security_fields: Dict[str, Any] = {
        "client_id": requested_client_id,
        "redirect_uris": list(validated_redirect_uris),
        "token_endpoint_auth_method": auth_method,
        "keys": public_jwk,
    }
    metadata_hash = hashlib.sha256(
        json.dumps(security_fields, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()

    return ValidatedCIMDDocument(
        client_id=requested_client_id,
        client_name=client_name,
        redirect_uris=validated_redirect_uris,
        grant_types=supported_grants,
        response_types=[r for r in response_types if r in CIMD_SUPPORTED_RESPONSE_TYPES],
        token_endpoint_auth_method=auth_method,
        public_jwk=public_jwk,
        allowed_scopes=allowed_scopes,
        client_uri=client_uri,
        logo_uri=logo_uri,
        tos_uri=tos_uri,
        policy_uri=policy_uri,
        metadata_hash=metadata_hash,
        security_fields=security_fields,
        document=dict(document),
    )


def validate_cimd_document(
    requested_client_id: str, document: Dict[str, Any], settings: Any
) -> ValidatedCIMDDocument:
    """Validate a CIMD document against the requested exact client_id."""
    return _validate_document_fields(requested_client_id, document, settings)


def build_cimd_oauth_client(validated: ValidatedCIMDDocument) -> OAuth2Client:
    """Build the ephemeral (never persisted) OAuth2Client for a CIMD document."""
    return OAuth2Client(
        client_id=validated.client_id,
        client_secret="",
        client_name=validated.client_name,
        redirect_uris=list(validated.redirect_uris),
        allowed_scopes=list(validated.allowed_scopes),
        grant_types=list(validated.grant_types),
        is_confidential=validated.token_endpoint_auth_method != "none",
        require_pkce=True,
        require_consent=True,
        logo_uri=None,  # never forward untrusted CIMD logos to the frontend
        homepage_uri=validated.client_uri,
        terms_uri=validated.tos_uri,
        privacy_uri=validated.policy_uri,
        token_endpoint_auth_method=validated.token_endpoint_auth_method,
        public_jwk=validated.public_jwk,
        is_active=True,
        description=None,
        require_par=False,
        dpop_bound=False,
    )


def redirect_uri_matches(
    allowed_uris: Sequence[str],
    candidate: str,
    *,
    allow_loopback_port: bool = False,
) -> bool:
    """Exact redirect matching plus the RFC 8252 §7.3 loopback port exception."""
    if not isinstance(candidate, str):
        return False
    if candidate in allowed_uris:
        return True
    if not allow_loopback_port:
        return False
    candidate_parsed = urlparse(candidate)
    if (
        candidate_parsed.scheme.lower() not in ("http", "https")
        or candidate_parsed.hostname is None
        or candidate_parsed.username is not None
        or candidate_parsed.password is not None
        or candidate_parsed.fragment
    ):
        return False
    if candidate_parsed.hostname.lower() not in CIMD_LOOPBACK_REDIRECT_HOSTS:
        return False
    for allowed in allowed_uris:
        if not isinstance(allowed, str):
            continue
        allowed_parsed = urlparse(allowed)
        if allowed_parsed.fragment:
            continue
        if allowed_parsed.username is not None or allowed_parsed.password is not None:
            continue
        if allowed_parsed.scheme != candidate_parsed.scheme:
            continue
        if allowed_parsed.hostname is None:
            continue
        if allowed_parsed.hostname != candidate_parsed.hostname:
            continue
        if allowed_parsed.hostname.lower() not in CIMD_LOOPBACK_REDIRECT_HOSTS:
            continue
        if allowed_parsed.path != candidate_parsed.path:
            continue
        if allowed_parsed.query != candidate_parsed.query:
            continue
        return True
    return False


def _parse_cache_control(header: Optional[str]) -> Tuple[Optional[int], bool, bool]:
    """Return ``(max_age, no_store, no_cache)`` from a Cache-Control header."""
    max_age: Optional[int] = None
    no_store = False
    no_cache = False
    if not header:
        return max_age, no_store, no_cache
    for raw_part in header.split(","):
        part = raw_part.strip()
        if not part:
            continue
        name, _, value = part.partition("=")
        name = name.strip().lower()
        value = value.strip().strip('"')
        if name == "no-store":
            no_store = True
        elif name == "no-cache":
            no_cache = True
        elif name == "max-age":
            try:
                parsed = int(value)
            except ValueError:
                continue
            if parsed >= 0:
                max_age = parsed
    return max_age, no_store, no_cache


class CIMDResolver:
    """Client ID Metadata Documents resolver."""

    def __init__(
        self,
        settings: Any = None,
        *,
        namespace: Optional[ResourceUriNamespace] = None,
        fetch_document: Optional[Callable[[str], Awaitable[Dict[str, Any]]]] = None,
        fetch: Optional[Callable[[str], Awaitable[Dict[str, Any]]]] = None,
        transport: Optional[Any] = None,
        http_client: Optional[httpx.AsyncClient] = None,
        dns_resolver: Optional[Callable[[str], Any]] = None,
        clock: Optional[Callable[[], float]] = None,
        pin_connections: Optional[bool] = None,
    ) -> None:
        from authglow.core.config import get_settings

        self.settings = settings or get_settings()
        self._namespace_explicit = namespace is not None
        self.namespace = namespace or ResourceUriNamespace(settings=self.settings)
        self._fetch_document = fetch_document or fetch
        if transport is not None and not isinstance(transport, httpx.AsyncBaseTransport):
            if callable(transport):
                transport = httpx.MockTransport(transport)
        self._transport = transport
        self._http_client = http_client
        self._dns_resolver = dns_resolver
        self._clock = clock
        self._pin_connections = pin_connections

        self._cache: Dict[str, _CacheEntry] = {}
        self._known_metadata: Dict[str, str] = {}
        self._known_security_fields: Dict[str, Dict[str, Any]] = {}
        self._locks: Dict[str, asyncio.Lock] = {}
        self._host_failures: Dict[str, Tuple[int, float]] = {}

    # ------------------------------------------------------------------
    # Settings helpers
    # ------------------------------------------------------------------

    def _setting(self, name: str, default: Any) -> Any:
        value = getattr(self.settings, name, default)
        return default if value is None else value

    def _now(self) -> float:
        if self._clock is not None:
            return float(self._clock())
        return time.time()

    def _is_enabled(self) -> bool:
        return bool(getattr(self.settings, "cimd_enabled", False))

    def _host_allowed(self, host: str) -> bool:
        mode = getattr(self.settings, "cimd_mode", "allowlist")
        if mode == "open":
            return True
        allowed = getattr(self.settings, "cimd_allowed_hosts", []) or []
        if isinstance(allowed, str):
            allowed = [part.strip() for part in allowed.split(",") if part.strip()]
        host_lower = host.lower()
        for entry in allowed:
            entry = str(entry).strip().lower()
            if not entry:
                continue
            if entry.startswith("*."):
                suffix = entry[1:]  # ".suffix"
                if host_lower.endswith(suffix) and host_lower != entry[2:]:
                    return True
            elif host_lower == entry:
                return True
        return False

    # ------------------------------------------------------------------
    # Namespace / URL validation
    # ------------------------------------------------------------------

    async def validate_client_id(self, client_id: str) -> bool:
        """Return ``False`` when *client_id* collides with reserved namespace."""
        if not isinstance(client_id, str) or not client_id:
            return False
        if client_id == getattr(self.settings, "issuer", None):
            return False
        if client_id in _cimd_protected_identifiers(self.settings):
            return False
        if not self._namespace_explicit and not _settings_has_storage(self.settings):
            return True
        try:
            await self.namespace.validate_cimd_client_id(client_id)
            return True
        except ResourceUriReservedError:
            return False

    async def assert_client_id_allowed(self, client_id: str) -> None:
        """Raise ``ResourceUriReservedError`` when *client_id* is reserved."""
        if not await self.validate_client_id(client_id):
            raise ResourceUriReservedError(
                client_id, "CIMD client_id collides with a protected/reserved identifier"
            )

    def validate_url(self, client_id: str) -> ParsedCIMDURL:
        return validate_cimd_client_id_url(client_id, settings=self.settings)

    # ------------------------------------------------------------------
    # Cache helpers
    # ------------------------------------------------------------------

    def _effective_ttl(self, max_age: Optional[int]) -> int:
        default = int(self._setting("cimd_cache_default_ttl", 300))
        min_ttl = int(self._setting("cimd_cache_min_ttl", 60))
        max_ttl = int(self._setting("cimd_cache_max_ttl", 3600))
        ttl = default if max_age is None else max_age
        if max_ttl < min_ttl:
            max_ttl = min_ttl
        return max(min_ttl, min(ttl, max_ttl))

    def _stale_grace(self) -> int:
        return int(self._setting("cimd_cache_stale_if_error_seconds", 86400))

    def _within_stale_grace(self, entry: _CacheEntry, now: float) -> bool:
        return now <= entry.expires_at + self._stale_grace()

    def _resolution_from_entry(
        self,
        entry: _CacheEntry,
        *,
        from_cache: bool,
        stale: bool = False,
        metadata_changed: bool = False,
        changed_fields: Optional[List[str]] = None,
    ) -> CIMDResolution:
        return CIMDResolution(
            client=entry.client,
            document=entry.validated.document,
            metadata_hash=entry.validated.metadata_hash,
            security_fields=entry.validated.security_fields,
            parsed_url=entry.parsed_url,
            from_cache=from_cache,
            stale=stale,
            metadata_changed=metadata_changed,
            changed_fields=list(changed_fields or []),
        )

    # ------------------------------------------------------------------
    # DNS / HTTP fetch
    # ------------------------------------------------------------------

    def _normalize_dns_result(self, result: Any) -> List[str]:
        addresses: List[str] = []
        if result is None:
            return addresses
        entries = result if isinstance(result, (list, tuple, set)) else [result]
        for entry in entries:
            raw: Any = entry
            if isinstance(entry, str):
                raw = entry
            elif isinstance(entry, (tuple, list)):
                if len(entry) >= 5 and isinstance(entry[4], (tuple, list)):
                    raw = entry[4][0] if entry[4] else None
                elif entry and isinstance(entry[0], str):
                    raw = entry[0]
                else:
                    raw = None
            if not isinstance(raw, str) or not raw:
                continue
            host_part = raw.split("%", 1)[0]
            addresses.append(host_part)
        return addresses

    async def _resolve_host_addresses(self, parsed: ParsedCIMDURL) -> List[str]:
        if parsed.is_ip_literal:
            candidates = [parsed.host]
        else:
            try:
                if self._dns_resolver is not None:
                    resolved = self._dns_resolver(parsed.host)
                    if inspect.isawaitable(resolved):
                        resolved = await resolved
                    candidates = self._normalize_dns_result(resolved)
                else:
                    infos = await asyncio.to_thread(
                        socket.getaddrinfo,
                        parsed.host,
                        parsed.port,
                        0,
                        socket.SOCK_STREAM,
                    )
                    candidates = self._normalize_dns_result(infos)
            except CIMDResolutionError:
                raise
            except (socket.gaierror, OSError) as exc:
                raise CIMDResolutionError(
                    "dns_resolution_failed",
                    "CIMD client_id host could not be resolved",
                    terminal=True,
                    client_id=parsed.raw,
                    host=parsed.host,
                ) from exc
            except Exception as exc:
                raise CIMDResolutionError(
                    "dns_resolution_failed",
                    "CIMD client_id host could not be resolved",
                    terminal=True,
                    client_id=parsed.raw,
                    host=parsed.host,
                ) from exc

        if not candidates:
            raise CIMDResolutionError(
                "dns_resolution_failed",
                "CIMD client_id host resolved to no addresses",
                terminal=True,
                client_id=parsed.raw,
                host=parsed.host,
            )

        validated: List[str] = []
        loopback_allowed = _loopback_allowed(self.settings)
        for raw_ip in candidates:
            try:
                ip = ipaddress.ip_address(raw_ip)
            except ValueError as exc:
                raise CIMDResolutionError(
                    "dns_resolution_failed",
                    "CIMD client_id host resolved to an invalid address",
                    terminal=True,
                    client_id=parsed.raw,
                    host=parsed.host,
                ) from exc
            if ip.is_loopback or (hasattr(ip, "ipv4_mapped") and ip.ipv4_mapped and ip.ipv4_mapped.is_loopback):
                if not (loopback_allowed and parsed.is_loopback):
                    raise CIMDResolutionError(
                        "non_global_address_rejected",
                        "CIMD client_id host resolves to a loopback address",
                        terminal=True,
                        client_id=parsed.raw,
                        host=parsed.host,
                    )
            elif not _is_global_unicast(ip):
                raise CIMDResolutionError(
                    "non_global_address_rejected",
                    "CIMD client_id host resolves to a non-global/special-use address",
                    terminal=True,
                    client_id=parsed.raw,
                    host=parsed.host,
                )
            normalized = str(ip)
            if normalized not in validated:
                validated.append(normalized)
        return validated

    def _should_pin(self) -> bool:
        if self._pin_connections is not None:
            return bool(self._pin_connections)
        return self._transport is None and self._http_client is None

    def _build_target_url(self, parsed: ParsedCIMDURL, resolved_ip: str) -> str:
        if not self._should_pin():
            return parsed.raw
        host = f"[{resolved_ip}]" if ":" in resolved_ip else resolved_ip
        port = parsed.port
        return f"https://{host}:{port}{parsed.path}"

    def _tls_context(self) -> ssl.SSLContext:
        context = ssl.create_default_context()
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        return context

    def _backoff_active(self, host: str, now: float) -> bool:
        state = self._host_failures.get(host)
        if state is None:
            return False
        _count, retry_at = state
        return now < retry_at

    def _record_host_failure(self, host: str, now: float) -> None:
        count, _ = self._host_failures.get(host, (0, 0.0))
        count += 1
        backoff = min(30.0, float(2 ** (count - 1)))
        self._host_failures[host] = (count, now + backoff)

    def _clear_host_failure(self, host: str) -> None:
        self._host_failures.pop(host, None)

    async def _perform_fetch(
        self,
        parsed: ParsedCIMDURL,
        *,
        etag: Optional[str] = None,
        last_modified: Optional[str] = None,
    ) -> _FetchResult:
        if self._fetch_document is not None:
            try:
                result = self._fetch_document(parsed.raw)
                if inspect.isawaitable(result):
                    result = await result
            except CIMDResolutionError:
                raise
            except (asyncio.TimeoutError, TimeoutError) as exc:
                raise CIMDResolutionError(
                    "timeout",
                    "CIMD metadata fetch timed out",
                    terminal=False,
                    client_id=parsed.raw,
                    host=parsed.host,
                ) from exc
            except Exception as exc:
                raise CIMDResolutionError(
                    "fetch_failed",
                    "CIMD metadata fetch failed",
                    terminal=False,
                    client_id=parsed.raw,
                    host=parsed.host,
                ) from exc
            if isinstance(result, _FetchResult):
                if (
                    result.status == 200
                    and len(result.body)
                    > int(self._setting("cimd_max_response_bytes", 5120))
                ):
                    raise CIMDResolutionError(
                        "response_too_large",
                        "CIMD metadata response exceeds the configured size cap",
                        terminal=True,
                        client_id=parsed.raw,
                        host=parsed.host,
                    )
                return result
            if isinstance(result, httpx.Response):
                headers = {k.lower(): v for k, v in result.headers.items()}
                body = result.content or b""
                if (
                    result.status_code == 200
                    and len(body) > int(self._setting("cimd_max_response_bytes", 5120))
                ):
                    raise CIMDResolutionError(
                        "response_too_large",
                        "CIMD metadata response exceeds the configured size cap",
                        terminal=True,
                        client_id=parsed.raw,
                        host=parsed.host,
                    )
                return _FetchResult(
                    status=result.status_code, headers=headers, body=body, url=str(result.url)
                )
            if isinstance(result, dict):
                body = json.dumps(result, separators=(",", ":")).encode("utf-8")
                max_bytes = int(self._setting("cimd_max_response_bytes", 5120))
                if len(body) > max_bytes:
                    raise CIMDResolutionError(
                        "response_too_large",
                        "CIMD metadata response exceeds the configured size cap",
                        terminal=True,
                        client_id=parsed.raw,
                        host=parsed.host,
                    )
                return _FetchResult(
                    status=200,
                    headers={"content-type": "application/json"},
                    body=body,
                    url=parsed.raw,
                )
            raise CIMDResolutionError(
                "invalid_json",
                "CIMD metadata fetch did not return a JSON object",
                terminal=True,
                client_id=parsed.raw,
                host=parsed.host,
            )

        resolved_ips = await self._resolve_host_addresses(parsed)
        resolved_ip = resolved_ips[0]
        target_url = self._build_target_url(parsed, resolved_ip)
        headers: Dict[str, str] = {
            "Accept": "application/json",
            "Accept-Encoding": "identity",
            "Host": parsed.authority,
        }
        if etag:
            headers["If-None-Match"] = etag
        if last_modified:
            headers["If-Modified-Since"] = last_modified

        connect_timeout = float(self._setting("cimd_connect_timeout_seconds", 3))
        total_timeout = float(self._setting("cimd_total_timeout_seconds", 5))
        timeout = httpx.Timeout(
            connect=connect_timeout,
            read=total_timeout,
            write=total_timeout,
            pool=connect_timeout,
        )
        extensions: Dict[str, Any] = {"sni_hostname": parsed.host}
        if self._should_pin():
            extensions["cimd_resolved_ip"] = resolved_ip

        request = httpx.Request(
            "GET",
            target_url,
            headers=headers,
            extensions=extensions,
        )

        client: Optional[httpx.AsyncClient] = None
        owns_client = False
        try:
            async with asyncio.timeout(total_timeout):
                if self._http_client is not None:
                    client = self._http_client
                else:
                    owns_client = True
                    if self._transport is not None:
                        transport = self._transport
                    else:
                        transport = httpx.AsyncHTTPTransport(
                            verify=self._tls_context(),
                            trust_env=False,
                            retries=0,
                            http1=True,
                            http2=False,
                        )
                    client = httpx.AsyncClient(
                        transport=transport,
                        timeout=timeout,
                        follow_redirects=False,
                        trust_env=False,
                    )
                response = await client.send(
                    request,
                    stream=True,
                    follow_redirects=False,
                )
                try:
                    response_headers = {
                        key.lower(): value for key, value in response.headers.items()
                    }
                    status_code = response.status_code
                    if status_code == 304:
                        return _FetchResult(
                            status=304,
                            headers=response_headers,
                            body=b"",
                            url=target_url,
                        )
                    if 300 <= status_code < 400:
                        raise CIMDResolutionError(
                            "redirect_not_allowed",
                            "CIMD metadata fetch redirects are not followed",
                            terminal=True,
                            client_id=parsed.raw,
                            host=parsed.host,
                        )
                    if 400 <= status_code < 500:
                        if status_code in (408, 429):
                            raise CIMDResolutionError(
                                "fetch_transient_status",
                                "CIMD metadata endpoint returned a transient status",
                                terminal=False,
                                client_id=parsed.raw,
                                host=parsed.host,
                            )
                        raise CIMDResolutionError(
                            "fetch_client_error",
                            "CIMD metadata endpoint returned an error status",
                            terminal=True,
                            client_id=parsed.raw,
                            host=parsed.host,
                        )
                    if status_code >= 500:
                        raise CIMDResolutionError(
                            "fetch_server_error",
                            "CIMD metadata endpoint returned a server error",
                            terminal=False,
                            client_id=parsed.raw,
                            host=parsed.host,
                        )
                    if status_code != 200:
                        raise CIMDResolutionError(
                            "unexpected_status",
                            "CIMD metadata endpoint returned an unexpected status",
                            terminal=True,
                            client_id=parsed.raw,
                            host=parsed.host,
                        )
                    media_type = (
                        response_headers.get("content-type", "").split(";", 1)[0].strip().lower()
                    )
                    if media_type != "application/json":
                        raise CIMDResolutionError(
                            "invalid_content_type",
                            "CIMD metadata response must have content-type application/json",
                            terminal=True,
                            client_id=parsed.raw,
                            host=parsed.host,
                        )
                    max_bytes = int(self._setting("cimd_max_response_bytes", 5120))
                    content_length = response_headers.get("content-length")
                    if content_length and content_length.isdigit() and int(content_length) > max_bytes:
                        raise CIMDResolutionError(
                            "response_too_large",
                            "CIMD metadata response exceeds the configured size cap",
                            terminal=True,
                            client_id=parsed.raw,
                            host=parsed.host,
                        )
                    chunks: List[bytes] = []
                    total = 0
                    async for chunk in response.aiter_bytes():
                        total += len(chunk)
                        if total > max_bytes:
                            raise CIMDResolutionError(
                                "response_too_large",
                                "CIMD metadata response exceeds the configured size cap",
                                terminal=True,
                                client_id=parsed.raw,
                                host=parsed.host,
                            )
                        chunks.append(chunk)
                    return _FetchResult(
                        status=200,
                        headers=response_headers,
                        body=b"".join(chunks),
                        url=target_url,
                    )
                finally:
                    await response.aclose()
        except CIMDResolutionError:
            raise
        except (asyncio.TimeoutError, TimeoutError, httpx.TimeoutException) as exc:
            raise CIMDResolutionError(
                "timeout",
                "CIMD metadata fetch timed out",
                terminal=False,
                client_id=parsed.raw,
                host=parsed.host,
            ) from exc
        except ssl.SSLError as exc:
            raise CIMDResolutionError(
                "tls_verification_failed",
                "CIMD metadata fetch failed TLS verification",
                terminal=True,
                client_id=parsed.raw,
                host=parsed.host,
            ) from exc
        except (httpx.ConnectError, httpx.NetworkError, httpx.RemoteProtocolError, httpx.HTTPError, OSError) as exc:
            raise CIMDResolutionError(
                "fetch_failed",
                "CIMD metadata fetch failed",
                terminal=False,
                client_id=parsed.raw,
                host=parsed.host,
            ) from exc
        finally:
            if owns_client and client is not None:
                await client.aclose()

    @staticmethod
    def _decode_json(body: bytes, client_id: str, host: str) -> Dict[str, Any]:
        try:
            text = body.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise CIMDResolutionError(
                "invalid_json",
                "CIMD metadata response is not valid UTF-8 JSON",
                client_id=client_id,
                host=host,
            ) from exc

        def _reject_constant(_value: str) -> Any:
            raise ValueError("invalid JSON constant")

        try:
            parsed = json.loads(text, parse_constant=_reject_constant)
        except Exception as exc:
            raise CIMDResolutionError(
                "invalid_json",
                "CIMD metadata response is not valid JSON",
                client_id=client_id,
                host=host,
            ) from exc
        if not isinstance(parsed, dict):
            raise CIMDResolutionError(
                "invalid_json",
                "CIMD metadata document must be a JSON object",
                client_id=client_id,
                host=host,
            )
        return parsed

    # ------------------------------------------------------------------
    # Resolution
    # ------------------------------------------------------------------

    def _changed_fields(
        self, previous: Optional[Dict[str, Any]], current: Dict[str, Any]
    ) -> List[str]:
        if not previous:
            return []
        return sorted(
            key for key in ("redirect_uris", "token_endpoint_auth_method", "keys")
            if previous.get(key) != current.get(key)
        )

    def _refresh_entry_from_304(
        self,
        entry: _CacheEntry,
        headers: Dict[str, str],
        now: float,
    ) -> _CacheEntry:
        max_age, no_store, no_cache = _parse_cache_control(headers.get("cache-control"))
        if no_store:
            self._cache.pop(entry.parsed_url.raw, None)
            return entry
        if max_age is not None or "cache-control" in headers:
            ttl = self._effective_ttl(max_age)
            entry.ttl = ttl
            entry.requires_revalidation = no_cache
        else:
            ttl = entry.ttl
        entry.fetched_at = now
        entry.expires_at = now + ttl
        if headers.get("etag"):
            entry.etag = headers.get("etag")
        if headers.get("last-modified"):
            entry.last_modified = headers.get("last-modified")
        return entry

    async def resolve_metadata(self, client_id: str) -> Optional[CIMDResolution]:
        """Resolve and validate a CIMD client id, raising on policy/fetch errors.

        Returns ``None`` for unknown/non-CIMD client IDs (non-URL, disabled,
        or reserved namespace collisions already rejected before any fetch).
        """
        if not await self.validate_client_id(client_id):
            return None
        if not self._is_enabled():
            return None
        if not isinstance(client_id, str) or not client_id.startswith("https://"):
            return None

        parsed = validate_cimd_client_id_url(client_id, settings=self.settings)
        if not self._host_allowed(parsed.host):
            raise CIMDResolutionError(
                "allowlist_rejected",
                "CIMD client_id host is not allowlisted",
                terminal=True,
                client_id=client_id,
                host=parsed.host,
            )

        now = self._now()
        entry = self._cache.get(client_id)
        if (
            entry is not None
            and not entry.requires_revalidation
            and now < entry.expires_at
        ):
            return self._resolution_from_entry(entry, from_cache=True)

        lock = self._locks.get(client_id)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[client_id] = lock
        async with lock:
            now = self._now()
            entry = self._cache.get(client_id)
            if (
                entry is not None
                and not entry.requires_revalidation
                and now < entry.expires_at
            ):
                return self._resolution_from_entry(entry, from_cache=True)

            if self._backoff_active(parsed.host, now):
                if entry is not None and self._within_stale_grace(entry, now):
                    return self._resolution_from_entry(entry, from_cache=True, stale=True)
                raise CIMDResolutionError(
                    "host_backoff",
                    "CIMD metadata host is in transient backoff",
                    terminal=False,
                    client_id=client_id,
                    host=parsed.host,
                )

            total_timeout = float(self._setting("cimd_total_timeout_seconds", 5))
            try:
                fetch_result = await asyncio.wait_for(
                    self._perform_fetch(
                        parsed,
                        etag=entry.etag if entry is not None else None,
                        last_modified=entry.last_modified if entry is not None else None,
                    ),
                    timeout=total_timeout,
                )
            except (asyncio.TimeoutError, TimeoutError) as timeout_exc:
                timeout_error = CIMDResolutionError(
                    "timeout",
                    "CIMD metadata fetch timed out",
                    terminal=False,
                    client_id=client_id,
                    host=parsed.host,
                )
                self._record_host_failure(parsed.host, now)
                if entry is not None and self._within_stale_grace(entry, now):
                    return self._resolution_from_entry(
                        entry, from_cache=True, stale=True
                    )
                raise timeout_error from timeout_exc
            except CIMDResolutionError as exc:
                if exc.terminal:
                    self._cache.pop(client_id, None)
                    raise
                self._record_host_failure(parsed.host, now)
                if entry is not None and self._within_stale_grace(entry, now):
                    return self._resolution_from_entry(
                        entry, from_cache=True, stale=True
                    )
                raise

            self._clear_host_failure(parsed.host)

            if fetch_result.status == 304:
                if entry is None:
                    raise CIMDResolutionError(
                        "unexpected_304",
                        "CIMD metadata endpoint returned 304 without a cached document",
                        terminal=True,
                        client_id=client_id,
                        host=parsed.host,
                    )
                refreshed = self._refresh_entry_from_304(
                    entry, fetch_result.headers, now
                )
                _max_age, no_store_304, _no_cache = _parse_cache_control(
                    fetch_result.headers.get("cache-control")
                )
                if no_store_304:
                    self._cache.pop(client_id, None)
                else:
                    self._cache[client_id] = refreshed
                return self._resolution_from_entry(refreshed, from_cache=True)

            if fetch_result.status != 200:
                raise CIMDResolutionError(
                    "unexpected_status",
                    "CIMD metadata endpoint returned an unexpected status",
                    terminal=True,
                    client_id=client_id,
                    host=parsed.host,
                )

            document = self._decode_json(
                fetch_result.body, client_id=client_id, host=parsed.host
            )
            try:
                validated = validate_cimd_document(
                    client_id, document, self.settings
                )
            except CIMDResolutionError:
                self._cache.pop(client_id, None)
                raise
            client = build_cimd_oauth_client(validated)

            previous_hash = (
                entry.validated.metadata_hash
                if entry is not None
                else self._known_metadata.get(client_id)
            )
            previous_fields = (
                entry.validated.security_fields
                if entry is not None
                else self._known_security_fields.get(client_id)
            )
            metadata_changed = bool(
                previous_hash is not None
                and previous_hash != validated.metadata_hash
            )
            changed_fields = (
                self._changed_fields(previous_fields, validated.security_fields)
                if metadata_changed
                else []
            )

            self._known_metadata[client_id] = validated.metadata_hash
            self._known_security_fields[client_id] = dict(validated.security_fields)

            max_age, no_store, no_cache = _parse_cache_control(
                fetch_result.headers.get("cache-control")
            )
            if no_store:
                self._cache.pop(client_id, None)
            else:
                ttl = self._effective_ttl(max_age)
                fresh_entry = _CacheEntry(
                    parsed_url=parsed,
                    validated=validated,
                    client=client,
                    etag=fetch_result.headers.get("etag"),
                    last_modified=fetch_result.headers.get("last-modified"),
                    fetched_at=now,
                    expires_at=now + ttl,
                    ttl=ttl,
                    requires_revalidation=no_cache,
                )
                self._cache[client_id] = fresh_entry

            return CIMDResolution(
                client=client,
                document=validated.document,
                metadata_hash=validated.metadata_hash,
                security_fields=validated.security_fields,
                parsed_url=parsed,
                from_cache=False,
                stale=False,
                metadata_changed=metadata_changed,
                changed_fields=changed_fields,
            )

    async def resolve_ephemeral_client(self, client_id: str) -> Optional[OAuth2Client]:
        resolution = await self.resolve_metadata(client_id)
        return resolution.client if resolution is not None else None

    # ------------------------------------------------------------------
    # Backwards-compatible document-level helpers
    # ------------------------------------------------------------------

    async def resolve(self, client_id: str) -> Optional[Dict[str, Any]]:
        return await self.resolve_client(client_id)

    async def resolve_client_id(self, client_id: str) -> Optional[Dict[str, Any]]:
        return await self.resolve_client(client_id)

    async def resolve_client(self, client_id: str) -> Optional[Dict[str, Any]]:
        """Resolve and return the validated raw document (or ``None``)."""
        try:
            resolution = await self.resolve_metadata(client_id)
        except CIMDResolutionError:
            return None
        return resolution.document if resolution is not None else None

    def clear_cache(self) -> None:
        """Clear in-memory caches/known metadata (tests / admin tooling)."""
        self._cache.clear()
        self._known_metadata.clear()
        self._known_security_fields.clear()
        self._host_failures.clear()


_RESOLVER_REGISTRY: Dict[int, Tuple[Any, CIMDResolver]] = {}


def get_cimd_resolver(settings: Any = None) -> CIMDResolver:
    """Return the process-shared resolver for *settings* (cache persistence)."""
    from authglow.core.config import get_settings

    resolved_settings = settings or get_settings()
    key = id(resolved_settings)
    existing = _RESOLVER_REGISTRY.get(key)
    if existing is not None:
        import weakref

        ref, resolver = existing
        try:
            target = ref()
        except Exception:
            target = None
        if target is resolved_settings:
            return resolver
    import weakref

    resolver = CIMDResolver(settings=resolved_settings)
    try:
        ref = weakref.ref(resolved_settings)
    except TypeError:
        ref = lambda: resolved_settings  # type: ignore[assignment]
    _RESOLVER_REGISTRY[key] = (ref, resolver)
    return resolver


def reset_cimd_resolvers() -> None:
    """Drop the process-wide resolver registry (test isolation)."""
    _RESOLVER_REGISTRY.clear()


__all__ = [
    "CIMDResolution",
    "CIMDResolutionError",
    "CIMDResolver",
    "CIMD_ALLOWED_AUTH_METHODS",
    "CIMD_LOOPBACK_HOSTS",
    "ParsedCIMDURL",
    "ValidatedCIMDDocument",
    "build_cimd_oauth_client",
    "get_cimd_resolver",
    "parse_cimd_client_id_url",
    "redirect_uri_matches",
    "reset_cimd_resolvers",
    "validate_cimd_client_id_url",
    "validate_cimd_document",
    "validate_cimd_informative_uri",
    "validate_cimd_redirect_uri",
]
