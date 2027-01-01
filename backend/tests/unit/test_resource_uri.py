"""Canonical resource URI tests (spec §2.6 / §13.5)."""

from __future__ import annotations

import pytest

from authglow.core.resource_uri import ResourceUriError, canonicalize_resource_uri


class TestCanonicalResourceUriVectors:
    @pytest.mark.parametrize(
        ("raw", "expected"),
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
            ("https://mcp.example.com/a/b/", "https://mcp.example.com/a/b/"),
        ],
    )
    def test_valid_vectors(self, raw: str, expected: str) -> None:
        assert canonicalize_resource_uri(raw) == expected

    @pytest.mark.parametrize(
        "raw",
        [
            "https://mcp.example.com/a%2fb",
            "https://mcp.example.com/a%2Fb",
            "https://mcp.example.com/a%5Cb",
            "https://mcp.example.com/a%5cb",
            "https://mcp.example.com/a%00b",
            "https://mcp.example.com/a%1Fb",
            "https://mcp.example.com/a%2",
            "https://mcp.example.com/a%XXb",
            "mcp.example.com",
            "https://mcp.example.com/mcp#fragment",
            "https://mcp.example.com/mcp?x=1",
            "https://user:pass@mcp.example.com/mcp",
            "http://mcp.example.com/mcp",
            "api://mcp.example.com/mcp",
            "urn:example:resource",
            "https:///mcp",
            "https://mcp.example.com:99999/mcp",
            " https://mcp.example.com/mcp",
            "https://mcp.example.com/mcp ",
            "https://mcp.example.com\\mcp",
            "https://mcp.example.com/\x00",
            "https://mcp.example.com/" + "a" * 2049,
            "https://mcp.exämple.com/mcp",
        ],
    )
    def test_invalid_vectors(self, raw: str) -> None:
        with pytest.raises(ResourceUriError):
            canonicalize_resource_uri(raw)

    def test_loopback_http_requires_explicit_dev_mode(self) -> None:
        assert (
            canonicalize_resource_uri(
                "HTTP://LOCALHOST:8000/mcp/", allow_loopback_http=True
            )
            == "http://localhost:8000/mcp/"
        )
        assert (
            canonicalize_resource_uri(
                "http://127.0.0.1:8080/mcp", allow_loopback_http=True
            )
            == "http://127.0.0.1:8080/mcp"
        )
        assert (
            canonicalize_resource_uri("http://[::1]:8000/mcp", allow_loopback_http=True)
            == "http://[::1]:8000/mcp"
        )
        with pytest.raises(ResourceUriError):
            canonicalize_resource_uri("http://localhost:8000/mcp")
        with pytest.raises(ResourceUriError):
            canonicalize_resource_uri("http://127.0.0.1/mcp")

    def test_root_dot_segments_normalize_host(self) -> None:
        assert canonicalize_resource_uri("https://mcp.example.com/a/..") == "https://mcp.example.com"
        assert canonicalize_resource_uri("https://mcp.example.com/a/../") == "https://mcp.example.com"
        assert canonicalize_resource_uri("https://mcp.example.com/./") == "https://mcp.example.com"
