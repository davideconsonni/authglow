"""Optional FastAPI variant mounting the same FastMCP auth provider.

Both this app and ``server.py`` use the same ``TypEnforcingJWTVerifier``
through ``build_auth()``; the FastMCP Streamable HTTP app is mounted at the
root so its ``/mcp`` route and ``/.well-known/...`` metadata routes stay at
the advertised paths.
"""

from __future__ import annotations

from fastapi import FastAPI
from fastmcp.utilities.lifespan import combine_lifespans

from server import MCP_AUDIENCE, MCP_PUBLIC_BASE_URL, auth, mcp

mcp_app = mcp.http_app(path="/mcp", auth=auth)


def create_app() -> FastAPI:
    application = FastAPI(
        title="AuthGlow FastMCP example (FastAPI)",
        lifespan=combine_lifespans(mcp_app.lifespan),
    )

    @application.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "audience": MCP_AUDIENCE, "public_base": MCP_PUBLIC_BASE_URL}

    application.mount("/", mcp_app)
    return application


app = create_app()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=9000)
