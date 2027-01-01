"""Runnable FastMCP server protected by an AuthGlow Resource Server.

The MCP server validates AuthGlow-issued, resource-bound RS256 access tokens
offline against AuthGlow's JWKS. Audience is the canonical resource URI (the
``/mcp`` endpoint URL), issuer is AuthGlow's exact configured issuer, and the
scope floor is placed on ``RemoteAuthProvider`` so a missing scope yields an
RFC 6750 403 ``insufficient_scope`` challenge.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import List, Optional
from urllib.parse import urlparse

from dotenv import load_dotenv
from fastmcp import FastMCP
from fastmcp.server.auth import RemoteAuthProvider
from fastmcp.server.auth.providers.jwt import JWTVerifier
from pydantic import AnyHttpUrl

from verifier import TypEnforcingJWTVerifier

load_dotenv(Path(__file__).with_name(".env"), override=False)

MCP_PATH = "/mcp"


def _parse_scopes(raw: str) -> List[str]:
    scopes = [part for part in raw.replace(",", " ").split() if part]
    if not scopes:
        raise ValueError("MCP_SCOPES must contain at least one resource scope")
    if "offline_access" in scopes:
        raise ValueError(
            "MCP_SCOPES must not include offline_access; MCP resource flows are "
            "access-token only and offline_access is an OIDC control scope"
        )
    return list(dict.fromkeys(scopes))


AUTHGLOW_ISSUER = os.getenv("AUTHGLOW_ISSUER", "http://localhost:8000").rstrip("/")
MCP_PUBLIC_BASE_URL = os.getenv("MCP_PUBLIC_BASE_URL", "http://localhost:9000").rstrip("/")
MCP_AUDIENCE = os.getenv("MCP_AUDIENCE", f"{MCP_PUBLIC_BASE_URL}{MCP_PATH}")
MCP_SCOPES = _parse_scopes(os.getenv("MCP_SCOPES", "mcp:tools"))

_EXPECTED_AUDIENCE = f"{MCP_PUBLIC_BASE_URL}{MCP_PATH}"
if MCP_AUDIENCE != _EXPECTED_AUDIENCE:
    raise ValueError(
        "MCP_AUDIENCE must equal the canonical resource URI "
        f"{_EXPECTED_AUDIENCE!r} (got {MCP_AUDIENCE!r})"
    )


def build_auth(
    *,
    issuer: str = AUTHGLOW_ISSUER,
    public_base: str = MCP_PUBLIC_BASE_URL,
    audience: str = MCP_AUDIENCE,
    scopes: Optional[List[str]] = None,
    jwks_uri: Optional[str] = None,
) -> RemoteAuthProvider:
    """Build the RemoteAuthProvider with the mandatory typ/cnf wrapper."""
    effective_scopes = list(scopes) if scopes is not None else list(MCP_SCOPES)
    verifier = TypEnforcingJWTVerifier(
        JWTVerifier(
            jwks_uri=jwks_uri or f"{issuer.rstrip('/')}/.well-known/jwks.json",
            issuer=issuer.rstrip("/"),
            audience=audience,
            algorithm="RS256",
        )
    )
    return RemoteAuthProvider(
        token_verifier=verifier,
        authorization_servers=[AnyHttpUrl(issuer)],
        base_url=AnyHttpUrl(public_base),
        scopes_supported=effective_scopes,
        challenge_scopes=effective_scopes,
        required_scopes=effective_scopes,
        resource_name="Example MCP server",
    )


def build_mcp(auth_provider: Optional[RemoteAuthProvider] = None) -> FastMCP:
    server = FastMCP("Example MCP server", auth=auth_provider or build_auth())

    @server.tool
    def ping() -> str:
        """Return pong when the caller presents a valid AuthGlow token."""
        return "pong"

    return server


auth = build_auth()
mcp = build_mcp(auth)


if __name__ == "__main__":
    parsed = urlparse(MCP_PUBLIC_BASE_URL)
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    mcp.run(transport="http", host="0.0.0.0", port=port, path=MCP_PATH)
