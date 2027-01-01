# FastMCP example protected by AuthGlow

A runnable MCP server that validates AuthGlow-issued, resource-bound RS256
access tokens offline against AuthGlow's JWKS, advertises RFC 9728 Protected
Resource Metadata, and requires the `mcp:tools` resource scope.

The server uses:

- `RemoteAuthProvider` + `JWTVerifier` from FastMCP 4.2.12
- `TypEnforcingJWTVerifier` (`verifier.py`) wrapping `JWTVerifier` — FastMCP
  4.2.12 does not enforce the JOSE header `typ`, and bound tokens are
  Bearer-only so `cnf` must be rejected
- `required_scopes` / `challenge_scopes` on `RemoteAuthProvider` so a token
  missing the scope receives HTTP 403 `insufficient_scope`
- environment configuration (`.env.example`)

Full product guidance, failure matrix, OpenCode/Inspector walkthroughs,
security notes and the migration/migration playbook live in the product
guide: [`docs/product/guides/mcp/README.md`](../../docs/product/guides/mcp/README.md).
Recorded acceptance commands and Scenario A/B results are in
[`acceptance-evidence.md`](../../docs/product/guides/mcp/acceptance-evidence.md).

## Prerequisites

- AuthGlow running and reachable at an exact issuer URL (for local work:
  `http://localhost:8000`; outside localhost use HTTPS).
- A Resource Server registered in AuthGlow with the **canonical** URI
  `MCP_AUDIENCE` (`MCP_PUBLIC_BASE_URL` + `/mcp`).
  For local `http://localhost:9000/mcp` development only, set
  `RESOURCE_SERVER_ALLOW_LOOPBACK_HTTP=true` in AuthGlow's `.env`
  (non-production; production requires HTTPS).
- Python 3.11+ (verified with 3.13), the dependencies in `requirements.txt`
  (FastMCP pinned to `4.2.12`; `fastapi`/`uvicorn` only for the optional
  FastAPI variant).

## Configure AuthGlow

1. Start AuthGlow locally (default issuer `http://localhost:8000`). For local
   HTTP resource URIs set `RESOURCE_SERVER_ALLOW_LOOPBACK_HTTP=true` in the
   AuthGlow `.env`.
2. Sign in to the AuthGlow admin UI and open **Resource Servers**.
3. Create a Resource Server:
   - **Name**: `Example MCP server`
   - **Resource URI**: `http://localhost:9000/mcp` (canonical preview shows
     the exact stored value; `http://localhost:9000/` would normalize to
     `http://localhost:9000`, so keep `/mcp`)
   - **Kind**: `MCP Server`
   - **Client access policy**: `any_client` (default for MCP; user-delegated
     flows still require consent; never grants M2M)
   - **Allowed scopes**: add `mcp:tools` with a description such as
     `Call example MCP tools`
   - Optionally set an access-token lifetime (300–86400 seconds). When unset,
     resource-bound tokens default to **15 minutes**.
4. Save. The Resource URI is immutable and permanently registered; deleting
   the Resource Server tombstones it forever, and the URI can never be
   reused as another Resource URI or as a client ID.

The same setup via the admin API (requires an admin session/CSRF token):

```bash
curl -s -X POST http://localhost:8000/api/resource-servers \
  -H 'Content-Type: application/json' \
  -b cookies.txt -H "X-CSRF-Token: $CSRF" \
  -d '{
    "name": "Example MCP server",
    "resource_uri": "http://localhost:9000/mcp",
    "kind": "mcp_server",
    "client_access_policy": "any_client",
    "allowed_scopes": [
      {"name": "mcp:tools", "display_name": "Example tools", "description": "Call example MCP tools"}
    ]
  }'
```

For M2M (`client_credentials`) against this Resource Server, create an
explicit active client grant with `allow_client_credentials=true` for the
client; `any_client` never grants M2M, and `client_access_policy=disabled`
still allows a valid M2M grant while blocking user-delegated flows. The
`Resource Server is_active=false` toggle blocks all flows, including M2M.

## Run the example

```bash
cd examples/mcp-fastmcp-authglow
cp .env.example .env
# edit .env if your issuer/public URL differ
pip install -r requirements.txt
python server.py
```

The MCP Streamable HTTP endpoint is `http://localhost:9000/mcp` and its
Protected Resource Metadata is at
`http://localhost:9000/.well-known/oauth-protected-resource/mcp`.

Environment variables (see `.env.example`):

| Variable | Meaning |
|---|---|
| `AUTHGLOW_ISSUER` | AuthGlow issuer URL, exact including any path prefix, no trailing slash |
| `MCP_PUBLIC_BASE_URL` | Public base URL of this MCP server |
| `MCP_AUDIENCE` | Canonical resource URI; must equal `MCP_PUBLIC_BASE_URL` + `/mcp` |
| `MCP_SCOPES` | Space/comma-separated required resource scopes (`mcp:tools`); `offline_access` is rejected |

`MCP_HOST` (default `127.0.0.1`) and `MCP_PORT` (default `9000`) are optional
runtime knobs for `python server.py`.

Optional FastAPI host using the same verifier/auth stack:

```bash
pip install fastapi uvicorn
uvicorn fastapi_app:app --host 127.0.0.1 --port 9000
```

### Why the custom verifier

FastMCP 4.2.12's `JWTVerifier` verifies signature, `iss`, `aud`, `exp`/`nbf`
and scopes, but it does **not** check the JOSE header `typ`.
`TypEnforcingJWTVerifier` rejects tokens whose `typ` is missing or not
`at+jwt` / `application/at+jwt` (case-insensitive) — including a correctly
signed token with `typ=JWT` — and rejects any token carrying a `cnf` claim.
It is used by both `server.py` and `fastapi_app.py`.

## Verify locally

Run the token-validation tests (local RSA key + local JWKS server, no network):

```bash
cd examples/mcp-fastmcp-authglow
pip install pytest
pytest test_token_validation.py -q
```

The tests cover valid bound tokens, `application/at+jwt`, `typ=JWT`,
missing/other `typ`, `cnf`, wrong/absent `aud`, wrong `iss`, expiry, bad
signature, missing scope (403 `insufficient_scope`), legacy token rejection
(`aud=client_id`, `typ=JWT`), JWKS unreachable / HTTP errors, and the
documented offline residual for revoked-but-unexpired tokens.

Manual checks:

```bash
# AuthGlow OIDC discovery and RFC 8414 metadata (path-aware)
curl -s http://localhost:8000/.well-known/openid-configuration | jq '.issuer, .jwks_uri, .client_id_metadata_document_supported'
curl -s http://localhost:8000/.well-known/oauth-authorization-server | jq '.issuer, .jwks_uri'

# FastMCP protected-resource metadata
curl -s http://localhost:9000/.well-known/oauth-protected-resource/mcp | jq

# Missing bearer token -> 401 with resource_metadata + scope challenge
curl -i -X POST http://localhost:9000/mcp \
  -H 'Content-Type: application/json' \
  -H 'Accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}'

# Valid AuthGlow bound token (from MCP Inspector / OpenCode / your client)
curl -i -X POST http://localhost:9000/mcp \
  -H "Authorization: Bearer $ACCESS_TOKEN" \
  -H 'Content-Type: application/json' \
  -H 'Accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"curl","version":"1"}}}'

# Call the minimal tool after initialize/session handshake via an MCP client
# (or use MCP Inspector / OpenCode below): tool name "ping" -> "pong".
```

The 401 challenge from FastMCP includes
`resource_metadata="http://localhost:9000/.well-known/oauth-protected-resource/mcp"`
and the required scope `mcp:tools`. A valid token missing `mcp:tools`
receives HTTP 403 with `error="insufficient_scope"`.

## MCP Inspector walkthrough

```bash
npx @modelcontextprotocol/inspector
```

1. Transport: **Streamable HTTP**; URL `http://localhost:9000/mcp`.
2. Connect. Expected trace: the MCP endpoint returns 401 with the PRM
   challenge; Inspector reads
   `/.well-known/oauth-protected-resource/mcp`, sees
   `authorization_servers: ["http://localhost:8000/"]` (FastMCP normalizes the
   host-only URL with a trailing slash), then reads AuthGlow
   discovery (OIDC + RFC 8414) and either uses CIMD (if enabled and
   advertised) or dynamically registers a public client via
   `POST /oauth2/register`.
3. Complete AuthGlow login + resource consent for `mcp:tools` (PKCE S256
   mandatory; the redirect URI must be loopback HTTPS/HTTP as accepted by
   AuthGlow).
4. Inspector retries MCP initialize with the bound Bearer token; list tools
   and call `ping` → `pong`.

## OpenCode walkthrough (two separate runs)

OpenCode is the real MCP client acceptance gate; run both scenarios
separately and record evidence for each.

```bash
opencode --version
opencode mcp add authglow-example --url http://localhost:9000/mcp
opencode mcp list
# interactive sign-in (use /mcps in the TUI if preferred)
opencode mcp auth authglow-example
opencode mcp logout authglow-example   # reset credentials between runs
```

### Run A — CIMD disabled, DCR fallback

Keep AuthGlow defaults `CIMD_ENABLED=false` and `DCR_ENABLED=true`, then
sign in with OpenCode.

Evidence to record:

- AuthGlow receives `POST /oauth2/register`; audit event
  `oauth_client_dynamic_registration` with outcome `success`;
- response is a public client (`token_endpoint_auth_method=none`) with no
  `client_secret`;
- discovery `client_id_metadata_document_supported` is false/absent;
- authorize uses `resource=http://localhost:9000/mcp`, `code_challenge_method=S256`,
  and completes consent for `mcp:tools`;
- `ping` tool executes with the bound token (`aud=http://localhost:9000/mcp`).

### Run B — CIMD enabled, actual CIMD

In AuthGlow set:

```dotenv
CIMD_ENABLED=true
CIMD_MODE=allowlist
CIMD_ALLOWED_HOSTS=opencode.ai
```

Restart AuthGlow, run `opencode mcp logout authglow-example`, then sign in
again.

Evidence to record:

- discovery advertises `"client_id_metadata_document_supported": true`;
- OpenCode's `client_id` is `https://opencode.ai/oauth/opencode/client.json`;
- AuthGlow fetches the metadata document from `opencode.ai` (allowlist check
  passes) and **does not** call `/oauth2/register`; the dynamic-registration
  audit entry is absent;
- the redirect URI matches the CIMD document's loopback callback with the
  RFC 8252 loopback port exception;
- the flow completes and `ping` executes.

Pinned-version CIMD note: OpenCode 2.6.7 supports CIMD per its published MCP
docs (requires AS `client_id_metadata_document_supported: true`, public
client auth, and no preconfigured `oauth.redirect_uri`). If the pinned
OpenCode build used for evidence does not perform CIMD, record that gap
explicitly; DCR-only evidence must not be reported as CIMD compatibility.
In that case prove AuthGlow's CIMD path separately with MCP Inspector or a
scripted client using the URL `client_id` above, while keeping the DCR
fallback evidence from Run A.

## Scripted acceptance matrix

`acceptance_matrix.py` runs the scripted end-to-end acceptance matrix against
throwaway local AuthGlow + FastMCP servers (legacy OIDC/M2M/DPoP smoke,
discovery + path prefix, URI tombstone/namespace/canonicalization, Scenario A
DCR fallback, Scenario B real CIMD, FastMCP + MCP Inspector CLI, and the §3.8
live-policy/revocation matrix). It requires the example requirements and
network access to `opencode.ai` for the real CIMD document; run from the
repository root:

```bash
pip install -r examples/mcp-fastmcp-authglow/requirements.txt
python3 examples/mcp-fastmcp-authglow/acceptance_matrix.py
```

The recorded 105-check run and OpenCode v2.6.7 Scenario A/B evidence are in
[`docs/product/guides/mcp/acceptance-evidence.md`](../../docs/product/guides/mcp/acceptance-evidence.md).

## Failure cases and security notes

| Case | Expected at this MCP server |
|---|---|
| Valid bound token (`typ=at+jwt` or `application/at+jwt`, exact `aud`, `iss`, scope) | Accepted |
| `typ=JWT` with valid signature/`iss`/`aud`/`exp` | Rejected (wrapper) |
| Missing/other `typ` | Rejected (wrapper) |
| Token carrying `cnf` | Rejected (wrapper) |
| Wrong/absent `aud`, token for another Resource Server | Rejected (`JWTVerifier`) |
| Wrong `iss`, expired, bad signature | Rejected (`JWTVerifier`) |
| Missing `mcp:tools` scope | HTTP 403 `insufficient_scope` |
| Legacy token without `resource` (`typ=JWT`, `aud=client_id`) | Rejected by `typ`/`aud` |
| JWKS unreachable / error | Rejected (fails closed) |
| Revoked-but-unexpired bound token | Offline JWKS verifier still accepts until `exp` (AuthGlow has no `grant_id` cascade v1); immediate liveness requires RFC 7662 introspection and treating `active:false` as 401 `invalid_token` / introspection failure as fail-closed |

Security reminders:

- Always use HTTPS outside localhost; exact redirect URIs only; PKCE S256 is
  mandatory for all authorization-code clients.
- Never pass through the incoming AuthGlow token to another service; this
  server only validates it.
- Do not put `offline_access` in PRM scopes or request it for MCP flows.
- Bound tokens are Bearer-only in v1 (no `cnf`; DPoP-bound clients/proofs are
  rejected by AuthGlow for bound flows). Keep access-token lifetimes short
  (15-minute default) and introspect when immediate revocation matters.
- Resource URI tombstones are permanent; plan the namespace and reverse-proxy
  issuer path prefix before registering a Resource Server.
- Legacy OIDC login without `resource` continues to use `aud=client_id`
  tokens and `/oauth2/userinfo`; bound MCP tokens (`typ=at+jwt` /
  `application/at+jwt`) are rejected at `/oauth2/userinfo`.
