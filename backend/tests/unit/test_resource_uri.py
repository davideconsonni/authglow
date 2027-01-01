"""Canonical Resource URI vectors (spec §2.6 / §13.5)."""

import pytest

from authglow.core.resource_uri import (
    ResourceUriValidationError,
    canonicalize_resource_uri,
)


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("HTTPS://MCP.Example.COM/MCP", "https://mcp.example.com/MCP"),
        ("https://mcp.example.com:443/mcp", "https://mcp.example.com/mcp"),
        ("https://mcp.example.com/", "https://mcp.example.com"),
        ("https://mcp.example.com:8443", "https://mcp.example.com:8443"),
        ("https://mcp.example.com/a/../b", "https://mcp.example.com/b"),
        ("https://mcp.example.com/%7Euser", "https://mcp.example.com/~user"),
        ("https://mcp.example.com/a/%2e%2e/b", "https://mcp.example.com/b"),
        ("https://mcp.example.com/%41%7e", "https://mcp.example.com/A~"),
        ("https://mcp.example.com/a%3ab", "https://mcp.example.com/a%3Ab"),
        ("https://mcp.example.com/a//b", "https://mcp.example.com/a//b"),
        ("https://mcp.example.com/a/./b/", "https://mcp.example.com/a/b/"),
        ("https://mcp.example.com/..", "https://mcp.example.com"),
    ],
)
def test_canonical_vectors(raw, expected):
    assert canonicalize_resource_uri(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "https://mcp.example.com/a%2fb",
        "https://mcp.example.com/a%2Fb",
        "https://mcp.example.com/a%5Cb",
        "https://mcp.example.com/a%5cb",
        "https://mcp.example.com/a%00b",
        "https://mcp.example.com/a%2",
        "https://mcp.example.com/a%zz",
        "mcp.example.com",
        "https://mcp.example.com/x?y=1",
        "https://mcp.example.com/x#frag",
        "https://user:pass@mcp.example.com/x",
        "http://mcp.example.com/x",
        "api://mcp.example.com/x",
        "urn:example:x",
        "https://mcp.example.com\\x",
        " https://mcp.example.com/x",
        "https://mcp.example.com/x ",
        "https://mcp.example.com:99999/x",
        "https://mcp.example.com:abc/x",
        "https:///x",
        "https://mcp.example.com/a\nb",
        "https://" + "a" * 2040 + ".example.com",
    ],
)
def test_invalid_vectors(raw):
    with pytest.raises(ResourceUriValidationError):
        canonicalize_resource_uri(raw)


def test_loopback_http_requires_explicit_dev_setting():
    with pytest.raises(ResourceUriValidationError):
        canonicalize_resource_uri("http://localhost:8000/mcp")
    assert (
        canonicalize_resource_uri("http://localhost:8000/mcp", allow_loopback_http=True)
        == "http://localhost:8000/mcp"
    )
    assert (
        canonicalize_resource_uri("http://[::1]:8000/mcp", allow_loopback_http=True)
        == "http://[::1]:8000/mcp"
    )
    with pytest.raises(ResourceUriValidationError):
        canonicalize_resource_uri("http://remote.example.com/mcp", allow_loopback_http=True)


def test_settings_dev_flag_disabled_in_production():
    class Settings:
        resource_server_allow_loopback_http = True
        is_production = False

    assert canonicalize_resource_uri("http://localhost/mcp", settings=Settings()) == (
        "http://localhost/mcp"
    )

    class ProdSettings(Settings):
        is_production = True

    with pytest.raises(ResourceUriValidationError):
        canonicalize_resource_uri("http://localhost/mcp", settings=ProdSettings())
