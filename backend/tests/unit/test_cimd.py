"""Deterministic CIMD opt-in test matrix (spec §3.10 / MCP-AUTH-02).

Every network/DNS dependency is mocked (injected transport, fetch seam,
fake DNS resolver and fake clock). No real outbound requests are made.
"""

import asyncio
import json
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm

from authglow.core.resource_uri import ResourceUriReservedError
from authglow.models.oauth_client import OAuth2Client
from authglow.services.cimd import (
    CIMDResolver,
    CIMDResolutionError,
    get_cimd_resolver,
    parse_cimd_client_id_url,
    redirect_uri_matches,
    reset_cimd_resolvers,
    validate_cimd_document,
)

CLIENT_URL = "https://client.example.com/app.json"
GLOBAL_IP = "93.184.216.34"


def _document(client_id: str = CLIENT_URL, **overrides):
    doc = {
        "client_id": client_id,
        "client_name": "Example MCP Client",
        "redirect_uris": ["https://client.example.com/callback"],
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "scope": "openid profile email read",
    }
    doc.update(overrides)
    return doc


class _Clock:
    def __init__(self, start: float = 1000.0):
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class _Transport:
    """Mock httpx transport recording every request."""

    def __init__(self, handler):
        self.handler = handler
        self.requests = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        result = self.handler(request)
        return result


def _json_response(doc, *, headers=None, status_code=200):
    hdrs = {"content-type": "application/json"}
    if headers:
        hdrs.update(headers)
    return httpx.Response(status_code, headers=hdrs, content=json.dumps(doc).encode())


def _resolver(
    settings,
    *,
    transport=None,
    fetch_document=None,
    dns_resolver=None,
    clock=None,
    pin_connections=None,
    namespace=None,
):
    return CIMDResolver(
        settings=settings,
        transport=transport,
        fetch_document=fetch_document,
        dns_resolver=dns_resolver,
        clock=clock,
        pin_connections=pin_connections,
        namespace=namespace,
    )


def _enable(settings, **overrides):
    settings.cimd_enabled = True
    settings.cimd_mode = overrides.pop("mode", "open")
    settings.cimd_allowed_hosts = overrides.pop("allowed_hosts", [])
    for key, value in overrides.items():
        setattr(settings, key, value)
    return settings


# ---------------------------------------------------------------------------
# Settings and admin metadata
# ---------------------------------------------------------------------------


class TestCIMDSettings:
    def test_defaults(self, test_settings):
        assert test_settings.cimd_enabled is False
        assert test_settings.cimd_mode == "allowlist"
        assert test_settings.cimd_allowed_hosts == []
        assert test_settings.cimd_allow_loopback is False
        assert test_settings.cimd_connect_timeout_seconds == 3
        assert test_settings.cimd_total_timeout_seconds == 5
        assert test_settings.cimd_max_response_bytes == 5120
        assert test_settings.cimd_cache_default_ttl == 300
        assert test_settings.cimd_cache_min_ttl == 60
        assert test_settings.cimd_cache_max_ttl == 3600
        assert test_settings.cimd_cache_stale_if_error_seconds == 86400
        assert test_settings.cimd_default_allowed_scopes == "openid profile email read"
        assert test_settings.cimd_protected_identifiers == []

    def test_loopback_rejected_in_production(self, test_settings):
        SettingsCls = type(test_settings)
        with pytest.raises(ValueError, match="CIMD_ALLOW_LOOPBACK"):
            SettingsCls(
                secret_key="x" * 40,
                app_env="production",
                cimd_allow_loopback=True,
            )

    def test_admin_settings_metadata_exposes_cimd_fields(self, test_settings):
        from authglow.api.admin_settings import _get_settings_fields

        fields = {f["key"]: f for f in _get_settings_fields(test_settings)}
        for key in (
            "cimd_enabled",
            "cimd_mode",
            "cimd_allowed_hosts",
            "cimd_allow_loopback",
            "cimd_connect_timeout_seconds",
            "cimd_total_timeout_seconds",
            "cimd_max_response_bytes",
            "cimd_cache_default_ttl",
            "cimd_cache_min_ttl",
            "cimd_cache_max_ttl",
            "cimd_cache_stale_if_error_seconds",
            "cimd_default_allowed_scopes",
            "cimd_protected_identifiers",
        ):
            assert key in fields, key
            assert fields[key]["category"] == "oauth2"
        assert fields["cimd_enabled"]["value"] is False
        assert fields["cimd_enabled"]["type"] == "boolean"
        assert fields["cimd_enabled"]["editable"] is True
        assert fields["cimd_allowed_hosts"]["value"] == []
        assert fields["cimd_allowed_hosts"]["editable"] is False
        assert fields["cimd_protected_identifiers"]["editable"] is False


# ---------------------------------------------------------------------------
# URL syntax / special IP / loopback policy
# ---------------------------------------------------------------------------


class TestClientIdURLValidation:
    def test_valid_url_parsed_without_rewriting(self, test_settings):
        parsed = parse_cimd_client_id_url(CLIENT_URL, test_settings)
        assert parsed.raw == CLIENT_URL
        assert parsed.host == "client.example.com"
        assert parsed.port == 443
        assert parsed.path == "/app.json"
        assert parsed.authority == "client.example.com"

    def test_valid_explicit_port_and_global_ip_literal(self, test_settings):
        parsed = parse_cimd_client_id_url(
            "https://client.example.com:8443/app.json", test_settings
        )
        assert parsed.port == 8443
        assert parsed.explicit_port == 8443
        parsed_ip = parse_cimd_client_id_url("https://8.8.8.8/client.json", test_settings)
        assert parsed_ip.host == "8.8.8.8"

    @pytest.mark.parametrize(
        "bad",
        [
            "http://client.example.com/app.json",
            "HTTPS://client.example.com/app.json",
            "https://",
            "https://client.example.com",
            "https://client.example.com/",
            "https://client.example.com/app.json?x=1",
            "https://client.example.com/app.json#frag",
            "https://user:pass@client.example.com/app.json",
            "https://client.example.com/../app.json",
            "https://client.example.com/a/%2e%2e/b",
            "https://client.example.com/a%2Fb",
            "https://client.example.com/a%5cb",
            "https://client.example.com/a%00b",
            "https://client.example.com/a%2",
            "https://client.example.com/a b",
            "https://client.example.com/a\\b",
            "https://client..example.com/app.json",
            "https://-bad.example.com/app.json",
            "https://éxample.com/app.json",
            "https://10.0.0.1/app.json",
            "https://192.168.1.5/app.json",
            "https://169.254.169.254/latest/meta-data",
            "https://[fd00::1]/app.json",
            "https://[fe80::1]/app.json",
            "https://[::1]/app.json",
            "https://127.0.0.1/app.json",
            "https://localhost/app.json",
            "https://" + "a" * 2040 + "/app",
        ],
    )
    def test_rejects_invalid_urls(self, test_settings, bad):
        with pytest.raises(CIMDResolutionError):
            parse_cimd_client_id_url(bad, test_settings)

    def test_loopback_allowed_only_in_dev_when_enabled(self, test_settings):
        test_settings.cimd_allow_loopback = True
        parsed = parse_cimd_client_id_url("https://localhost/app.json", test_settings)
        assert parsed.is_loopback is True
        parsed_v6 = parse_cimd_client_id_url("https://[::1]:9443/app.json", test_settings)
        assert parsed_v6.is_loopback is True
        test_settings.app_env = "production"
        with pytest.raises(CIMDResolutionError):
            parse_cimd_client_id_url("https://localhost/app.json", test_settings)

    def test_protected_identifier_and_issuer_rejected(self, test_settings):
        _enable(test_settings, mode="allowlist", allowed_hosts=["client.example.com"])
        test_settings.cimd_protected_identifiers = [CLIENT_URL]
        resolver = _resolver(test_settings)
        with pytest.raises(CIMDResolutionError):
            resolver.validate_url(CLIENT_URL)
        assert test_settings.issuer != CLIENT_URL

    def test_host_allowlist_exact_and_wildcard(self, test_settings):
        _enable(test_settings, mode="allowlist", allowed_hosts=["client.example.com"])
        assert _resolver(test_settings)._host_allowed("client.example.com") is True
        assert _resolver(test_settings)._host_allowed("evil.example.com") is False
        test_settings.cimd_allowed_hosts = ["*.example.com"]
        assert _resolver(test_settings)._host_allowed("a.example.com") is True
        assert _resolver(test_settings)._host_allowed("a.b.example.com") is True
        assert _resolver(test_settings)._host_allowed("example.com") is False


# ---------------------------------------------------------------------------
# Namespace collision before fetch
# ---------------------------------------------------------------------------


class TestNamespaceCollisionBeforeFetch:
    async def test_reserved_active_resource_uri_rejected_with_no_fetch(
        self, test_settings
    ):
        from authglow.repositories.file.resource_server import FileResourceUriRepository

        _enable(test_settings)
        repo = FileResourceUriRepository(settings=test_settings)
        await repo.register_active(CLIENT_URL, "rs-1")
        calls = []
        resolver = _resolver(
            test_settings,
            fetch_document=AsyncMock(
                side_effect=lambda url: calls.append(url) or _document(url)
            ),
        )
        result = await resolver.resolve_metadata(CLIENT_URL)
        assert result is None
        assert calls == []

    async def test_reserved_tombstoned_resource_uri_rejected_with_no_fetch(
        self, test_settings
    ):
        from authglow.repositories.file.resource_server import FileResourceUriRepository

        _enable(test_settings)
        repo = FileResourceUriRepository(settings=test_settings)
        await repo.register_active(CLIENT_URL, "rs-1")
        await repo.tombstone(CLIENT_URL)
        calls = []
        resolver = _resolver(
            test_settings,
            fetch_document=AsyncMock(side_effect=lambda url: calls.append(url) or _document()),
        )
        assert await resolver.resolve_metadata(CLIENT_URL) is None
        assert calls == []

    async def test_protected_identifier_rejected_before_fetch(self, test_settings):
        _enable(test_settings)
        test_settings.cimd_protected_identifiers = [CLIENT_URL]
        fetch = AsyncMock()
        resolver = _resolver(test_settings, fetch_document=fetch)
        assert await resolver.resolve_metadata(CLIENT_URL) is None
        fetch.assert_not_awaited()

    async def test_legacy_repository_row_collision_fails_closed(self, test_settings):
        from authglow.repositories.file.oauth_client import FileOAuth2ClientRepository
        from authglow.repositories.file.resource_server import FileResourceUriRepository

        _enable(test_settings)
        uri_repo = FileResourceUriRepository(settings=test_settings)
        await uri_repo.register_active(CLIENT_URL, "rs-1")
        client_repo = FileOAuth2ClientRepository(settings=test_settings)
        client = OAuth2Client(
            client_id=CLIENT_URL,
            client_secret="hashed",
            client_name="Legacy row",
            redirect_uris=["https://client.example.com/callback"],
        )
        await client_repo._write_json(
            client_repo._path_for(CLIENT_URL), client.model_dump(mode="json")
        )
        fetch = AsyncMock()
        resolver = _resolver(test_settings, fetch_document=fetch)
        assert await resolver.resolve_metadata(CLIENT_URL) is None
        fetch.assert_not_awaited()

    def test_direct_validate_client_id_returns_false_for_reserved(self, test_settings):
        _enable(test_settings)
        namespace = type(
            "NS",
            (),
            {
                "validate_cimd_client_id": AsyncMock(
                    side_effect=ResourceUriReservedError(CLIENT_URL)
                )
            },
        )()
        resolver = _resolver(test_settings, namespace=namespace)
        result = asyncio.run(resolver.validate_client_id(CLIENT_URL))
        assert result is False


# ---------------------------------------------------------------------------
# Fetch / SSRF / headers / limits
# ---------------------------------------------------------------------------


class TestFetchAndSSRF:
    async def test_fetch_exact_url_headers_and_json(self, test_settings):
        _enable(test_settings)
        transport = _Transport(lambda req: _json_response(_document()))
        dns = AsyncMock(return_value=[GLOBAL_IP])
        resolver = _resolver(
            test_settings,
            transport=transport,
            dns_resolver=dns,
            pin_connections=False,
        )
        resolution = await resolver.resolve_metadata(CLIENT_URL)
        assert resolution is not None
        assert len(transport.requests) == 1
        request = transport.requests[0]
        assert request.method == "GET"
        assert str(request.url) == CLIENT_URL
        assert request.headers.get("accept") == "application/json"
        assert request.headers.get("accept-encoding") == "identity"
        assert "cookie" not in request.headers
        assert "authorization" not in request.headers
        dns.assert_awaited_once_with("client.example.com")

    async def test_ip_pinning_uses_resolved_ip_with_host_and_sni(self, test_settings):
        _enable(test_settings)
        transport = _Transport(lambda req: _json_response(_document()))
        resolver = _resolver(
            test_settings,
            transport=transport,
            dns_resolver=AsyncMock(return_value=[GLOBAL_IP]),
            pin_connections=True,
        )
        await resolver.resolve_metadata(CLIENT_URL)
        request = transport.requests[0]
        assert request.url.host == GLOBAL_IP
        assert request.url.port in (None, 443)
        assert request.url.path == "/app.json"
        assert request.headers.get("host") == "client.example.com"
        assert request.extensions.get("sni_hostname") == "client.example.com"

    @pytest.mark.parametrize(
        "resolved",
        [
            "127.0.0.1",
            "10.0.0.1",
            "172.16.0.1",
            "192.168.1.10",
            "169.254.169.254",
            "0.0.0.0",
            "224.0.0.1",
            "::1",
            "fc00::1",
            "fe80::1",
        ],
    )
    async def test_non_global_dns_resolution_rejected_without_http(
        self, test_settings, resolved
    ):
        _enable(test_settings)
        transport = _Transport(lambda req: _json_response(_document()))
        resolver = _resolver(
            test_settings,
            transport=transport,
            dns_resolver=AsyncMock(return_value=[resolved]),
        )
        with pytest.raises(CIMDResolutionError) as exc:
            await resolver.resolve_metadata(CLIENT_URL)
        assert exc.value.terminal is True
        assert transport.requests == []

    async def test_mixed_global_and_private_dns_answers_rejected(self, test_settings):
        _enable(test_settings)
        transport = _Transport(lambda req: _json_response(_document()))
        resolver = _resolver(
            test_settings,
            transport=transport,
            dns_resolver=AsyncMock(return_value=[GLOBAL_IP, "10.0.0.1"]),
        )
        with pytest.raises(CIMDResolutionError):
            await resolver.resolve_metadata(CLIENT_URL)
        assert transport.requests == []

    async def test_redirect_not_followed(self, test_settings):
        _enable(test_settings)
        transport = _Transport(
            lambda req: httpx.Response(302, headers={"location": "https://evil.example/x"})
        )
        resolver = _resolver(
            test_settings,
            transport=transport,
            dns_resolver=AsyncMock(return_value=[GLOBAL_IP]),
        )
        with pytest.raises(CIMDResolutionError) as exc:
            await resolver.resolve_metadata(CLIENT_URL)
        assert exc.value.terminal is True
        assert len(transport.requests) == 1

    async def test_4xx_terminal_and_5xx_transient(self, test_settings):
        _enable(test_settings)
        for status, terminal in ((404, True), (503, False)):
            transport = _Transport(lambda req, s=status: httpx.Response(s, content=b"{}"))
            resolver = _resolver(
                test_settings,
                transport=transport,
                dns_resolver=AsyncMock(return_value=[GLOBAL_IP]),
            )
            with pytest.raises(CIMDResolutionError) as exc:
                await resolver.resolve_metadata(CLIENT_URL)
            assert exc.value.terminal is terminal

    async def test_content_type_must_be_json(self, test_settings):
        _enable(test_settings)
        for content_type in ("text/html", "application/octet-stream", ""):
            headers = {"content-type": content_type} if content_type else {}
            transport = _Transport(
                lambda req, h=headers: httpx.Response(
                    200,
                    headers=h,
                    content=json.dumps(_document()).encode(),
                )
            )
            resolver = _resolver(
                test_settings,
                transport=transport,
                dns_resolver=AsyncMock(return_value=[GLOBAL_IP]),
            )
            with pytest.raises(CIMDResolutionError) as exc:
                await resolver.resolve_metadata(CLIENT_URL)
            assert exc.value.terminal is True

    async def test_invalid_json_rejected(self, test_settings):
        _enable(test_settings)
        transport = _Transport(
            lambda req: httpx.Response(
                200,
                headers={"content-type": "application/json"},
                content=b"{not-json",
            )
        )
        resolver = _resolver(
            test_settings,
            transport=transport,
            dns_resolver=AsyncMock(return_value=[GLOBAL_IP]),
        )
        with pytest.raises(CIMDResolutionError) as exc:
            await resolver.resolve_metadata(CLIENT_URL)
        assert exc.value.terminal is True

    async def test_streamed_5kib_cap_rejects_large_response(self, test_settings):
        _enable(test_settings, cimd_max_response_bytes=5120)
        big = json.dumps({**_document(), "client_name": "x" * 6000}).encode()
        transport = _Transport(
            lambda req: httpx.Response(
                200,
                headers={"content-type": "application/json"},
                content=big,
            )
        )
        resolver = _resolver(
            test_settings,
            transport=transport,
            dns_resolver=AsyncMock(return_value=[GLOBAL_IP]),
        )
        with pytest.raises(CIMDResolutionError) as exc:
            await resolver.resolve_metadata(CLIENT_URL)
        assert exc.value.reason == "response_too_large"

    async def test_content_length_over_cap_rejected_before_body(self, test_settings):
        _enable(test_settings, cimd_max_response_bytes=5120)
        transport = _Transport(
            lambda req: httpx.Response(
                200,
                headers={
                    "content-type": "application/json",
                    "content-length": "9999",
                },
                content=json.dumps(_document()).encode(),
            )
        )
        resolver = _resolver(
            test_settings,
            transport=transport,
            dns_resolver=AsyncMock(return_value=[GLOBAL_IP]),
        )
        with pytest.raises(CIMDResolutionError) as exc:
            await resolver.resolve_metadata(CLIENT_URL)
        assert exc.value.reason == "response_too_large"

    async def test_network_error_and_timeout_are_transient(self, test_settings):
        _enable(test_settings)

        def raise_connect(req):
            raise httpx.ConnectError("boom")

        def raise_timeout(req):
            raise httpx.ReadTimeout("slow")

        for handler in (raise_connect, raise_timeout):
            resolver = _resolver(
                test_settings,
                transport=_Transport(handler),
                dns_resolver=AsyncMock(return_value=[GLOBAL_IP]),
            )
            with pytest.raises(CIMDResolutionError) as exc:
                await resolver.resolve_metadata(CLIENT_URL)
            assert exc.value.terminal is False

    def test_tls_context_requires_tls12(self, test_settings):
        resolver = _resolver(test_settings)
        context = resolver._tls_context()
        assert context.minimum_version >= __import__("ssl").TLSVersion.TLSv1_2

    async def test_dns_failure_rejected_no_http(self, test_settings):
        _enable(test_settings)
        transport = _Transport(lambda req: _json_response(_document()))
        resolver = _resolver(
            test_settings,
            transport=transport,
            dns_resolver=AsyncMock(side_effect=OSError("dns down")),
        )
        with pytest.raises(CIMDResolutionError):
            await resolver.resolve_metadata(CLIENT_URL)
        assert transport.requests == []

    async def test_allowlist_rejection_no_fetch(self, test_settings):
        _enable(test_settings, mode="allowlist", allowed_hosts=["other.example.com"])
        fetch = AsyncMock()
        resolver = _resolver(test_settings, fetch_document=fetch)
        with pytest.raises(CIMDResolutionError) as exc:
            await resolver.resolve_metadata(CLIENT_URL)
        assert exc.value.terminal is True
        fetch.assert_not_awaited()

    async def test_cimd_disabled_makes_zero_outbound_fetches(self, test_settings):
        test_settings.cimd_enabled = False
        fetch = AsyncMock()
        resolver = _resolver(test_settings, fetch_document=fetch)
        assert await resolver.resolve_metadata(CLIENT_URL) is None
        assert await resolver.resolve_client(CLIENT_URL) is None
        fetch.assert_not_awaited()


# ---------------------------------------------------------------------------
# Document validation
# ---------------------------------------------------------------------------


class TestDocumentValidation:
    async def test_valid_document_builds_ephemeral_client(self, test_settings):
        from authglow.services.oauth_client import OAuth2ClientStorage

        _enable(test_settings)
        resolver = _resolver(test_settings, fetch_document=AsyncMock(return_value=_document()))
        resolution = await resolver.resolve_metadata(CLIENT_URL)
        assert resolution is not None
        client = resolution.client
        assert client.client_id == CLIENT_URL
        assert client.client_name == "Example MCP Client"
        assert client.is_confidential is False
        assert client.token_endpoint_auth_method == "none"
        assert client.require_pkce is True
        assert client.require_consent is True
        assert client.logo_uri is None
        assert await OAuth2ClientStorage(settings=test_settings).get_client(CLIENT_URL) is None

    async def test_client_id_mismatch_is_terminal_and_flagged(self, test_settings):
        _enable(test_settings)
        doc = _document(client_id="https://other.example.com/app.json")
        resolver = _resolver(test_settings, fetch_document=AsyncMock(return_value=doc))
        with pytest.raises(CIMDResolutionError) as exc:
            await resolver.resolve_metadata(CLIENT_URL)
        assert exc.value.terminal is True
        assert exc.value.client_id_mismatch is True

    @pytest.mark.parametrize(
        "overrides",
        [
            {"client_name": ""},
            {"client_name": "x" * 200},
            {"client_name": "bad\nname"},
            {"redirect_uris": []},
            {"redirect_uris": ["http://example.com/cb"]},
            {"redirect_uris": ["https://example.com/cb#frag"]},
            {"redirect_uris": ["https://*.example.com/cb"]},
            {"redirect_uris": ["https://user@example.com/cb"]},
            {"redirect_uris": ["https://example.com/cb"] * 11},
            {"grant_types": ["implicit"]},
            {"grant_types": ["client_credentials"]},
            {"response_types": ["token"]},
            {"token_endpoint_auth_method": "client_secret_basic"},
            {"token_endpoint_auth_method": "client_secret_post"},
            {"token_endpoint_auth_method": "client_secret_jwt"},
            {"token_endpoint_auth_method": "private_key_jwt"},
            {"client_secret": "s3cret"},
            {"client_secret_expires_at": 0},
            {"scope": "read,write"},
            {"client_uri": "http://example.com"},
            {"logo_uri": "javascript:alert(1)"},
            {"tos_uri": "https://example.com/tos#frag"},
        ],
    )
    async def test_invalid_document_fields_rejected(self, test_settings, overrides):
        _enable(test_settings)
        doc = _document(**overrides)
        resolver = _resolver(test_settings, fetch_document=AsyncMock(return_value=doc))
        with pytest.raises(CIMDResolutionError):
            await resolver.resolve_metadata(CLIENT_URL)

    async def test_auth_method_defaults_to_none(self, test_settings):
        _enable(test_settings)
        resolution = await _resolver(
            test_settings, fetch_document=AsyncMock(return_value=_document())
        ).resolve_metadata(CLIENT_URL)
        assert resolution.client.token_endpoint_auth_method == "none"
        assert resolution.client.public_jwk is None

    async def test_default_scope_used_when_document_omits_scope(self, test_settings):
        _enable(test_settings, cimd_default_allowed_scopes="openid read")
        doc = _document()
        doc.pop("scope")
        resolution = await _resolver(
            test_settings, fetch_document=AsyncMock(return_value=doc)
        ).resolve_metadata(CLIENT_URL)
        assert resolution.client.allowed_scopes == ["openid", "read"]

    async def test_logo_uri_not_forwarded_and_software_statement_ignored(
        self, test_settings
    ):
        _enable(test_settings)
        doc = _document(
            logo_uri="https://client.example.com/logo.png",
            software_statement="anything-untrusted",
        )
        resolution = await _resolver(
            test_settings, fetch_document=AsyncMock(return_value=doc)
        ).resolve_metadata(CLIENT_URL)
        assert resolution.client.logo_uri is None
        # validated document retains the raw metadata for audit-only uses
        assert resolution.document["client_name"] == "Example MCP Client"

    def test_private_key_jwt_accepts_inline_single_rsa_jwk(self, test_settings):
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        jwk = json.loads(RSAAlgorithm.to_jwk(key.public_key()))
        doc = _document(
            token_endpoint_auth_method="private_key_jwt",
            jwks={"keys": [jwk]},
            scope="read",
        )
        test_settings.cimd_enabled = True
        validated = validate_cimd_document(CLIENT_URL, doc, test_settings)
        assert validated.token_endpoint_auth_method == "private_key_jwt"
        assert validated.public_jwk is not None
        assert validated.public_jwk["kty"] == "RSA"
        assert "d" not in validated.public_jwk

    def test_private_key_jwt_rejects_jwks_uri_and_private_material(self, test_settings):
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        jwk = json.loads(RSAAlgorithm.to_jwk(key.public_key()))
        private_jwk = json.loads(RSAAlgorithm.to_jwk(key))
        for bad in (
            {"token_endpoint_auth_method": "private_key_jwt"},
            {
                "token_endpoint_auth_method": "private_key_jwt",
                "jwks_uri": "https://client.example.com/jwks.json",
            },
            {
                "token_endpoint_auth_method": "private_key_jwt",
                "jwks": {"keys": [private_jwk]},
            },
            {
                "token_endpoint_auth_method": "private_key_jwt",
                "jwks": {"keys": [jwk, jwk]},
            },
            {
                "token_endpoint_auth_method": "private_key_jwt",
                "jwks": {"keys": [{"kty": "EC", "x": "a", "y": "b", "crv": "P-256"}]},
            },
        ):
            with pytest.raises(CIMDResolutionError):
                validate_cimd_document(CLIENT_URL, _document(**bad), test_settings)


# ---------------------------------------------------------------------------
# Redirect matching / loopback exception
# ---------------------------------------------------------------------------


class TestRedirectMatching:
    def test_exact_match(self):
        assert redirect_uri_matches(
            ["https://client.example.com/cb"], "https://client.example.com/cb"
        )
        assert not redirect_uri_matches(
            ["https://client.example.com/cb"], "https://client.example.com/cb2"
        )

    def test_loopback_port_exception_only_same_loopback_host(self):
        allowed = ["http://127.0.0.1:8080/callback?x=1"]
        assert redirect_uri_matches(
            allowed, "http://127.0.0.1:9090/callback?x=1", allow_loopback_port=True
        )
        assert not redirect_uri_matches(
            allowed, "http://127.0.0.1:9090/callback?x=2", allow_loopback_port=True
        )
        assert not redirect_uri_matches(
            allowed, "http://localhost:9090/callback?x=1", allow_loopback_port=True
        )
        assert not redirect_uri_matches(
            allowed, "https://127.0.0.1:9090/callback?x=1", allow_loopback_port=True
        )
        assert not redirect_uri_matches(
            allowed, "http://127.0.0.1:9090/callback?x=1", allow_loopback_port=False
        )
        assert redirect_uri_matches(
            ["http://[::1]:8000/cb"],
            "http://[::1]:9000/cb",
            allow_loopback_port=True,
        )
        assert not redirect_uri_matches(
            ["http://localhost:8000/cb"],
            "http://127.0.0.1:9000/cb",
            allow_loopback_port=True,
        )

    def test_non_loopback_port_difference_not_allowed(self):
        assert not redirect_uri_matches(
            ["https://client.example.com:8000/cb"],
            "https://client.example.com:9000/cb",
            allow_loopback_port=True,
        )


# ---------------------------------------------------------------------------
# Caching semantics
# ---------------------------------------------------------------------------


class TestCaching:
    async def test_valid_only_caching_retries_after_invalid_document(self, test_settings):
        _enable(test_settings)
        responses = [
            _document(client_name=""),
            _document(),
        ]
        calls = []

        def handler(req):
            calls.append(req)
            return _json_response(responses[min(len(calls) - 1, 1)])

        resolver = _resolver(
            test_settings,
            transport=_Transport(handler),
            dns_resolver=AsyncMock(return_value=[GLOBAL_IP]),
            clock=_Clock(),
        )
        with pytest.raises(CIMDResolutionError):
            await resolver.resolve_metadata(CLIENT_URL)
        resolution = await resolver.resolve_metadata(CLIENT_URL)
        assert resolution is not None
        assert len(calls) == 2

    async def test_default_ttl_cache_hit_then_refetch(self, test_settings):
        _enable(test_settings)
        clock = _Clock()
        calls = []

        def handler(req):
            calls.append(req)
            return _json_response(_document())

        resolver = _resolver(
            test_settings,
            transport=_Transport(handler),
            dns_resolver=AsyncMock(return_value=[GLOBAL_IP]),
            clock=clock,
        )
        first = await resolver.resolve_metadata(CLIENT_URL)
        clock.advance(299)
        second = await resolver.resolve_metadata(CLIENT_URL)
        assert first.from_cache is False
        assert second.from_cache is True
        assert len(calls) == 1
        clock.advance(2)
        third = await resolver.resolve_metadata(CLIENT_URL)
        assert third.from_cache is False
        assert len(calls) == 2

    async def test_max_age_clamped_to_60_3600(self, test_settings):
        _enable(test_settings)
        for max_age, check_at, should_hit in (
            (1, 59, True),
            (1, 61, False),
            (99999, 3599, True),
            (99999, 3601, False),
        ):
            clock = _Clock()
            calls = []

            def handler(req, h={"cache-control": f"max-age={max_age}"}):
                calls.append(req)
                return _json_response(_document(), headers=h)

            resolver = _resolver(
                test_settings,
                transport=_Transport(handler),
                dns_resolver=AsyncMock(return_value=[GLOBAL_IP]),
                clock=clock,
            )
            await resolver.resolve_metadata(CLIENT_URL)
            clock.advance(check_at)
            await resolver.resolve_metadata(CLIENT_URL)
            assert len(calls) == (1 if should_hit else 2), (max_age, check_at)

    async def test_no_store_not_cached(self, test_settings):
        _enable(test_settings)
        calls = []

        def handler(req):
            calls.append(req)
            return _json_response(_document(), headers={"cache-control": "no-store"})

        resolver = _resolver(
            test_settings,
            transport=_Transport(handler),
            dns_resolver=AsyncMock(return_value=[GLOBAL_IP]),
            clock=_Clock(),
        )
        await resolver.resolve_metadata(CLIENT_URL)
        await resolver.resolve_metadata(CLIENT_URL)
        assert len(calls) == 2

    async def test_no_cache_revalidates_with_etag_and_304(self, test_settings):
        _enable(test_settings)
        calls = []

        def handler(req):
            calls.append(req)
            if len(calls) == 1:
                return _json_response(
                    _document(),
                    headers={"etag": '"v1"', "cache-control": "no-cache"},
                )
            assert req.headers.get("if-none-match") == '"v1"'
            return httpx.Response(
                304,
                headers={"etag": '"v1"', "cache-control": "no-cache"},
            )

        resolver = _resolver(
            test_settings,
            transport=_Transport(handler),
            dns_resolver=AsyncMock(return_value=[GLOBAL_IP]),
            clock=_Clock(),
        )
        first = await resolver.resolve_metadata(CLIENT_URL)
        second = await resolver.resolve_metadata(CLIENT_URL)
        assert first.from_cache is False
        assert second.from_cache is True
        assert len(calls) == 2

    async def test_expired_etag_conditional_revalidation_304(self, test_settings):
        _enable(test_settings)
        clock = _Clock()
        calls = []

        def handler(req):
            calls.append(req)
            if len(calls) == 1:
                return _json_response(
                    _document(),
                    headers={"etag": '"v2"', "last-modified": "Wed, 01 Jan 2025 00:00:00 GMT"},
                )
            assert req.headers.get("if-none-match") == '"v2"'
            assert req.headers.get("if-modified-since") == "Wed, 01 Jan 2025 00:00:00 GMT"
            return httpx.Response(304, headers={"cache-control": "max-age=300"})

        resolver = _resolver(
            test_settings,
            transport=_Transport(handler),
            dns_resolver=AsyncMock(return_value=[GLOBAL_IP]),
            clock=clock,
        )
        await resolver.resolve_metadata(CLIENT_URL)
        clock.advance(301)
        result = await resolver.resolve_metadata(CLIENT_URL)
        assert result.from_cache is True
        assert len(calls) == 2

    async def test_single_flight_per_client_id(self, test_settings):
        _enable(test_settings)
        calls = []
        gate = asyncio.Event()

        async def handler(req):
            calls.append(req)
            await gate.wait()
            return _json_response(_document())

        resolver = _resolver(
            test_settings,
            transport=httpx.MockTransport(handler),
            dns_resolver=AsyncMock(return_value=[GLOBAL_IP]),
            clock=_Clock(),
        )
        task1 = asyncio.create_task(resolver.resolve_metadata(CLIENT_URL))
        task2 = asyncio.create_task(resolver.resolve_metadata(CLIENT_URL))
        await asyncio.sleep(0)
        gate.set()
        results = await asyncio.gather(task1, task2)
        assert all(r is not None for r in results)
        assert len(calls) == 1

    async def test_per_host_backoff_and_no_negative_cache_for_terminal(
        self, test_settings
    ):
        _enable(test_settings)
        clock = _Clock()
        calls = []

        def handler(req):
            calls.append(req)
            if len(calls) == 1:
                return httpx.Response(503, content=b"{}")
            return _json_response(_document())

        resolver = _resolver(
            test_settings,
            transport=_Transport(handler),
            dns_resolver=AsyncMock(return_value=[GLOBAL_IP]),
            clock=clock,
        )
        with pytest.raises(CIMDResolutionError) as exc:
            await resolver.resolve_metadata(CLIENT_URL)
        assert exc.value.terminal is False
        # Within per-host backoff no new fetch happens.
        with pytest.raises(CIMDResolutionError) as exc2:
            await resolver.resolve_metadata(CLIENT_URL)
        assert exc2.value.reason == "host_backoff"
        assert len(calls) == 1
        clock.advance(2)
        assert await resolver.resolve_metadata(CLIENT_URL) is not None
        assert len(calls) == 2

    async def test_terminal_failure_not_negatively_cached(self, test_settings):
        _enable(test_settings)
        calls = []

        def handler(req):
            calls.append(req)
            if len(calls) == 1:
                return httpx.Response(400, content=b"{}")
            return _json_response(_document())

        resolver = _resolver(
            test_settings,
            transport=_Transport(handler),
            dns_resolver=AsyncMock(return_value=[GLOBAL_IP]),
            clock=_Clock(),
        )
        with pytest.raises(CIMDResolutionError):
            await resolver.resolve_metadata(CLIENT_URL)
        assert await resolver.resolve_metadata(CLIENT_URL) is not None
        assert len(calls) == 2

    async def test_stale_if_error_serves_stale_then_exceeds_grace(self, test_settings):
        _enable(test_settings, cimd_cache_stale_if_error_seconds=100)
        clock = _Clock()
        mode = {"status": 200}
        calls = []

        def handler(req):
            calls.append(req)
            if mode["status"] == 200:
                return _json_response(_document(), headers={"cache-control": "max-age=60"})
            return httpx.Response(503, content=b"{}")

        resolver = _resolver(
            test_settings,
            transport=_Transport(handler),
            dns_resolver=AsyncMock(return_value=[GLOBAL_IP]),
            clock=clock,
        )
        first = await resolver.resolve_metadata(CLIENT_URL)
        clock.advance(61)
        mode["status"] = 503
        stale = await resolver.resolve_metadata(CLIENT_URL)
        assert stale.metadata_hash == first.metadata_hash
        assert stale.stale is True
        # Advance beyond the stale grace window -> transient error.
        clock.advance(200)
        with pytest.raises(CIMDResolutionError) as exc:
            await resolver.resolve_metadata(CLIENT_URL)
        assert exc.value.terminal is False

    async def test_terminal_failure_during_revalidation_deletes_cache(
        self, test_settings
    ):
        _enable(test_settings)
        clock = _Clock()
        mode = {"status": 200}
        calls = []

        def handler(req):
            calls.append(req)
            if mode["status"] == 200:
                return _json_response(_document(), headers={"cache-control": "max-age=60"})
            return httpx.Response(400, content=b"{}")

        resolver = _resolver(
            test_settings,
            transport=_Transport(handler),
            dns_resolver=AsyncMock(return_value=[GLOBAL_IP]),
            clock=clock,
        )
        await resolver.resolve_metadata(CLIENT_URL)
        clock.advance(61)
        mode["status"] = 400
        with pytest.raises(CIMDResolutionError) as exc:
            await resolver.resolve_metadata(CLIENT_URL)
        assert exc.value.terminal is True
        mode["status"] = 200
        assert await resolver.resolve_metadata(CLIENT_URL) is not None
        assert len(calls) == 3

    async def test_transient_revalidation_failure_serves_stale_and_keeps_cache(
        self, test_settings
    ):
        _enable(test_settings)
        clock = _Clock()
        calls = []
        fail = {"on": False}

        def handler(req):
            calls.append(req)
            if fail["on"]:
                return httpx.Response(503, content=b"{}")
            return _json_response(_document(), headers={"cache-control": "max-age=60"})

        resolver = _resolver(
            test_settings,
            transport=_Transport(handler),
            dns_resolver=AsyncMock(return_value=[GLOBAL_IP]),
            clock=clock,
        )
        await resolver.resolve_metadata(CLIENT_URL)
        clock.advance(61)
        fail["on"] = True
        stale = await resolver.resolve_metadata(CLIENT_URL)
        assert stale.stale is True
        assert len(calls) == 2


# ---------------------------------------------------------------------------
# Metadata changes, client_id mismatch, invalidation
# ---------------------------------------------------------------------------


class TestMetadataChangeInvalidation:
    async def test_metadata_change_revokes_consents_and_refresh_tokens(self, test_settings):
        from authglow.models.oauth_consent import OAuth2Consent
        from authglow.models.refresh_token import RefreshToken
        from authglow.repositories.file.oauth_consent import FileOAuth2ConsentRepository
        from authglow.repositories.file.refresh_token import FileRefreshTokenRepository
        from authglow.services.oauth.client_resolver import resolve_protocol_client

        _enable(test_settings)
        clock = _Clock()
        doc_box = {"doc": _document()}
        resolver = _resolver(
            test_settings,
            transport=_Transport(lambda req: _json_response(doc_box["doc"])),
            dns_resolver=AsyncMock(return_value=[GLOBAL_IP]),
            clock=clock,
        )
        consent_repo = FileOAuth2ConsentRepository(settings=test_settings)
        consent = OAuth2Consent(
            user_id="user-1",
            client_id=CLIENT_URL,
            scopes=["read"],
        )
        await consent_repo.create(consent)
        rt_repo = FileRefreshTokenRepository(settings=test_settings)
        from authglow.core.datetime import utcnow
        from datetime import timedelta

        rt = RefreshToken(
            token="plain",
            token_hash="h",
            token_lookup="lookup",
            user_id="user-1",
            client_id=CLIENT_URL,
            scopes=["read"],
            expires_at=utcnow() + timedelta(days=1),
        )
        await rt_repo.create(rt)

        first = await resolve_protocol_client(
            test_settings, CLIENT_URL, cimd_resolver=resolver
        )
        assert first.source == "cimd"
        # No change yet
        still = await consent_repo.get_by_id(consent.consent_id)
        assert still is not None and still.revoked is False

        clock.advance(301)
        doc_box["doc"] = _document(
            redirect_uris=["https://client.example.com/new-callback"]
        )
        changed = await resolve_protocol_client(
            test_settings, CLIENT_URL, cimd_resolver=resolver
        )
        assert changed.cimd_resolution.metadata_changed is True
        assert "redirect_uris" in changed.cimd_resolution.changed_fields
        revoked_consent = await consent_repo.get_by_id(consent.consent_id)
        assert revoked_consent is not None and revoked_consent.revoked is True
        revoked_rt = await rt_repo.get_by_lookup("lookup")
        assert revoked_rt is not None and revoked_rt.revoked is True

    async def test_client_id_mismatch_revokes_refresh_tokens(self, test_settings):
        from authglow.models.refresh_token import RefreshToken
        from authglow.repositories.file.refresh_token import FileRefreshTokenRepository
        from authglow.services.oauth.client_resolver import resolve_protocol_client

        _enable(test_settings)
        resolver = _resolver(
            test_settings,
            fetch_document=AsyncMock(
                return_value=_document(client_id="https://other.example.com/app.json")
            ),
        )
        rt_repo = FileRefreshTokenRepository(settings=test_settings)
        from authglow.core.datetime import utcnow
        from datetime import timedelta

        rt = RefreshToken(
            token="plain",
            token_hash="h",
            token_lookup="lookup2",
            user_id="user-1",
            client_id=CLIENT_URL,
            scopes=["read"],
            expires_at=utcnow() + timedelta(days=1),
        )
        await rt_repo.create(rt)
        with pytest.raises(CIMDResolutionError) as exc:
            await resolve_protocol_client(
                test_settings, CLIENT_URL, cimd_resolver=resolver
            )
        assert exc.value.client_id_mismatch is True
        revoked_rt = await rt_repo.get_by_lookup("lookup2")
        assert revoked_rt is not None and revoked_rt.revoked is True

    async def test_audit_event_logged_for_allowlist_failure(self, test_settings):
        _enable(test_settings, mode="allowlist", allowed_hosts=["other.example.com"])
        resolver = _resolver(
            test_settings, fetch_document=AsyncMock(return_value=_document())
        )
        with patch(
            "authglow.services.audit.AuditService.log_event", new=AsyncMock()
        ) as audit_mock:
            with pytest.raises(CIMDResolutionError):
                await getattr(
                    __import__(
                        "authglow.services.oauth.client_resolver",
                        fromlist=["resolve_protocol_client"],
                    ),
                    "resolve_protocol_client",
                )(test_settings, CLIENT_URL, cimd_resolver=resolver)
        audit_mock.assert_awaited()
        metadata = audit_mock.await_args.kwargs.get("metadata", {})
        assert metadata.get("reason") == "allowlist_rejected"
        assert "document" not in metadata


# ---------------------------------------------------------------------------
# Resolver precedence / userinfo / DCR coexistence
# ---------------------------------------------------------------------------


class TestResolverPrecedence:
    async def test_persisted_client_wins_over_cimd_without_fetch(self, test_settings):
        from authglow.services.oauth.client_resolver import resolve_protocol_client
        from authglow.services.oauth_client import OAuth2ClientStorage

        _enable(test_settings)
        storage = OAuth2ClientStorage(settings=test_settings)
        await storage.create_client(
            OAuth2Client(
                client_id=CLIENT_URL,
                client_secret="hashed",
                client_name="Persisted",
                redirect_uris=["https://client.example.com/cb"],
            ),
            "secret",
        )
        fetch = AsyncMock()
        resolver = _resolver(test_settings, fetch_document=fetch)
        resolved = await resolve_protocol_client(
            test_settings, CLIENT_URL, storage=storage, cimd_resolver=resolver
        )
        assert resolved.source == "repository"
        assert resolved.client.client_name == "Persisted"
        fetch.assert_not_awaited()

    async def test_first_party_wins_over_cimd(self, test_settings):
        from authglow.services.oauth.client_resolver import resolve_protocol_client

        _enable(test_settings)
        test_settings.oauth2_client_id = "https://client.example.com/app.json"
        fetch = AsyncMock()
        resolver = _resolver(test_settings, fetch_document=fetch)
        resolved = await resolve_protocol_client(
            test_settings, CLIENT_URL, cimd_resolver=resolver
        )
        assert resolved.source == "first_party"
        fetch.assert_not_awaited()

    async def test_unknown_and_non_url_when_disabled(self, test_settings):
        from authglow.services.oauth.client_resolver import resolve_protocol_client

        test_settings.cimd_enabled = False
        fetch = AsyncMock()
        resolver = _resolver(test_settings, fetch_document=fetch)
        assert (
            await resolve_protocol_client(
                test_settings, "unknown-client", cimd_resolver=resolver
            )
            is None
        )
        assert (
            await resolve_protocol_client(
                test_settings, CLIENT_URL, cimd_resolver=resolver
            )
            is None
        )
        fetch.assert_not_awaited()

    async def test_userinfo_audience_uses_resolver_when_enabled(self, test_settings):
        from authglow.api.oidc import _is_valid_oidc_audience

        fetch = AsyncMock(return_value=_document())
        resolver = _resolver(test_settings, fetch_document=fetch)
        with patch(
            "authglow.services.cimd.get_cimd_resolver",
            return_value=resolver,
        ):
            assert await _is_valid_oidc_audience(CLIENT_URL, test_settings) is False
            fetch.assert_not_awaited()
            _enable(test_settings)
            assert await _is_valid_oidc_audience(CLIENT_URL, test_settings) is True
            assert fetch.await_count == 1

    async def test_admin_storage_never_returns_cimd_ephemeral_client(self, test_settings):
        from authglow.services.oauth_client import OAuth2ClientStorage

        _enable(test_settings)
        await _resolver(
            test_settings, fetch_document=AsyncMock(return_value=_document())
        ).resolve_metadata(CLIENT_URL)
        storage = OAuth2ClientStorage(settings=test_settings)
        assert await storage.get_client(CLIENT_URL) is None
        assert await storage.list_clients() == []

    async def test_resolver_registry_shared_per_settings(self, test_settings):
        reset_cimd_resolvers()
        one = get_cimd_resolver(test_settings)
        two = get_cimd_resolver(test_settings)
        assert one is two
        reset_cimd_resolvers()
