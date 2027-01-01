# MCP authorization with AuthGlow (FastMCP product guide)

This guide configures AuthGlow as the OAuth 2.1 / OIDC authorization server for
an external **MCP server** built with FastMCP, and configures the MCP server to
validate AuthGlow-issued **resource-bound** access tokens. The runnable example
is [`examples/mcp-fastmcp-authglow/`](../../../../examples/mcp-fastmcp-authglow/README.md).
Acceptance commands, Scenario A/B traces, OpenCode results and residual notes
are recorded in
[`acceptance-evidence.md`](acceptance-evidence.md).

The flow follows the MCP Authorization specification 2026-07-28 profile for
resource-bound tokens: OAuth 2.1, mandatory PKCE S256, RFC 8707 `resource`,
OIDC Discovery + RFC 8414 metadata, RFC 9728 Protected Resource Metadata,
public DCR as a transitional fallback, opt-in CIMD, consent per resource,
refresh rotation, JWKS/RS256 validation and optional RFC 7662 introspection.
Resource binding is **opt-in**: requests without `resource` (and transactions
without a stored binding) keep the legacy OIDC/M2M behavior unchanged.

---

## 1. Architecture, roles and endpoints

```mermaid
sequenceDiagram
    autonumber
    actor U as User
    participant C as MCP client (Inspector / OpenCode / script)
    participant R as FastMCP resource server (/mcp)
    participant A as AuthGlow authorization server

    C->>R: POST /mcp (no token)
    R-->>C: 401 + WWW-Authenticate resource_metadata, scope="mcp:tools"
    C->>R: GET /.well-known/oauth-protected-resource/mcp
    R-->>C: RFC 9728 PRM {resource, authorization_servers, scopes_supported}
    C->>A: GET OIDC / RFC 8414 metadata + JWKS
    C->>A: client identification: CIMD (if enabled) or DCR fallback (POST /oauth2/register)
    C->>A: authorize with resource=<canonical URI>, PKCE S256
    U->>A: login + consent for this resource
    A-->>C: authorization code (+ iss, state)
    C->>A: POST /oauth2/token (code, code_verifier, resource)
    A-->>C: Bearer access_token (typ=at+jwt, aud=resource URI)
    C->>R: POST /mcp Authorization: Bearer access_token
    R->>R: TypEnforcingJWTVerifier: typ in {at+jwt, application/at+jwt}, no cnf
    R->>R: verify RS256 JWT via JWKS, iss, exact aud, exp, scope=mcp:tools
    R-->>C: MCP initialize / tool call succeeds
```

Roles:

- **MCP server (Resource Server)** — the FastMCP example. It publishes RFC 9728
  Protected Resource Metadata, challenges unauthenticated requests, validates
  tokens offline via JWKS (or introspects when configured for immediate
  liveness), and exposes one protected tool.
- **AuthGlow (Authorization Server)** — authenticates the user, obtains
  per-resource consent, issues resource-bound RS256 access tokens, supports
  DCR/CIMD clients, refresh rotation, revocation, introspection and audit.
- **MCP client** — discovers the AS from PRM/AS metadata, registers or resolves
  its client identity, runs Authorization Code + PKCE S256 with `resource`, and
  sends Bearer tokens to `/mcp`.

### Protected Resource Metadata (RFC 9728)

FastMCP serves the PRM for resource `MCP_PUBLIC_BASE_URL + "/mcp"` at:

```text
GET <MCP_PUBLIC_BASE_URL>/.well-known/oauth-protected-resource/mcp
```

Example response for `MCP_PUBLIC_BASE_URL=http://localhost:9000` and
`AUTHGLOW_ISSUER=http://localhost:8000`:

```json
{
  "resource": "http://localhost:9000/mcp",
  "authorization_servers": ["http://localhost:8000/"],
  "scopes_supported": ["mcp:tools"],
  "bearer_methods_supported": ["header"],
  "resource_name": "Example MCP server"
}
```

> FastMCP's Pydantic `AnyHttpUrl` serializes a host-only issuer with a trailing
> slash (for example `http://localhost:8000/`); AuthGlow's own discovery
> `issuer` remains the exact configured `ISSUER` without trailing slash. Both
> refer to the same authorization server origin. With a path-prefixed issuer
> (`https://id.example.com/tenant`) the path is preserved.

`resource` MUST be the canonical Resource Server URI (the token `aud`).
`scopes_supported` MUST NOT contain `offline_access` (or OIDC control scopes);
resource scopes are defined per Resource Server, not in AuthGlow AS discovery.
`authorization_servers` points to AuthGlow's exact configured `ISSUER`.

### WWW-Authenticate challenges

- Missing Bearer credentials: `401`, no `error` attribute (RFC 6750 §3.1):
  `Bearer resource_metadata="<PRM URL>", scope="mcp:tools"`.
- Invalid/expired/wrong-`typ`/wrong-`aud`/`cnf` token: `401`,
  `error="invalid_token"`.
- Valid token missing `mcp:tools`: `403`, `error="insufficient_scope"`,
  `scope="mcp:tools"`.
- `resource_metadata` is the PRM URL above.

### AuthGlow endpoints and discovery

Let `ISSUER` be the exact configured issuer (no trailing slash; path prefixes
preserved).

| Purpose | URL |
|---|---|
| OIDC Discovery | `<ISSUER>/.well-known/openid-configuration` |
| RFC 8414 AS metadata | `https://<host>/.well-known/oauth-authorization-server` when `ISSUER` has no path; otherwise `https://<host>/.well-known/oauth-authorization-server<issuer-path>` (e.g. issuer `https://host/tenant` → `https://host/.well-known/oauth-authorization-server/tenant`) |
| JWKS | `<ISSUER>/.well-known/jwks.json` |
| Authorization endpoint (browser SPA entry) | `<ISSUER>/oauth2/authorize` |
| Token | `<ISSUER>/oauth2/token` |
| PAR | `<ISSUER>/oauth2/par` |
| Device authorization | `<ISSUER>/oauth2/device/authorize` |
| Revocation | `<ISSUER>/oauth2/revoke` |
| Introspection | `<ISSUER>/oauth2/introspect` |
| Dynamic client registration | `<ISSUER>/oauth2/register` |
| UserInfo (legacy OIDC only) | `<ISSUER>/oauth2/userinfo` |
| Logout | `<ISSUER>/oauth2/logout` |

Discovery rules:

- `issuer` is the single source of truth for the external issuer and every
  advertised URL. Endpoint URLs are derived from it by prefixing its configured
  path; `Host` and `X-Forwarded-*` headers never alter the issuer or endpoints.
- Metadata is served only at the spec-defined URLs; wrong well-known variants
  return 404.
- Both OIDC and RFC 8414 documents advertise the same issuer, JWKS, endpoints,
  `code_challenge_methods_supported: ["S256"]` and
  `authorization_response_iss_parameter_supported: true`.
- `client_id_metadata_document_supported: true` appears only when
  `CIMD_ENABLED=true`; otherwise it is absent/false.
- Behind a reverse proxy that exposes a path prefix, set `ISSUER` to the exact
  external URL including the prefix and route/forward both
  `/.well-known/openid-configuration` and
  `/.well-known/oauth-authorization-server<prefix>` plus API routes under that
  prefix (or configure ASGI `root_path` consistently). Do not rely on forwarded
  headers to rewrite the issuer.
- Unset optional metadata fields are omitted rather than serialized as JSON
  `null` (for example `service_documentation`, `op_policy_uri`,
  `op_tos_uri`, and `registration_endpoint` when DCR is disabled); DCR
  registration and token responses also omit unset optional fields so strict
  MCP OAuth clients can parse them.

---

## 2. Prerequisites and configuration

| Setting | Value / notes |
|---|---|
| `AUTHGLOW_ISSUER` | Exact AuthGlow `ISSUER`, including any path prefix, no trailing slash. Must be reachable by clients and the MCP server. |
| `MCP_PUBLIC_BASE_URL` | Public origin/base URL of the MCP server. The endpoint is `/mcp`. Use HTTPS (or an HTTPS tunnel) for real clients. |
| `MCP_AUDIENCE` | Canonical resource URI; MUST equal `MCP_PUBLIC_BASE_URL + "/mcp"`. |
| `MCP_SCOPES` | Resource scopes required by the server and advertised in PRM and challenges, e.g. `mcp:tools`. Never include `offline_access`. |
| AuthGlow scope | Define `mcp:tools` (name, display name, description) on the Resource Server. |
| FastMCP | `fastmcp==4.2.12` (pinned in the example). |
| Wrapper verifier | Mandatory `TypEnforcingJWTVerifier` in `verifier.py`. FastMCP 4.2.12's `JWTVerifier` validates signature/issuer/audience/expiry/scopes but does **not** enforce JOSE `typ`; the wrapper also rejects `cnf`. |
| Local loopback dev | For `http://localhost:9000/mcp`, set `RESOURCE_SERVER_ALLOW_LOOPBACK_HTTP=true` in AuthGlow (never in production). Production Resource URIs and AS issuer must be HTTPS. |
| Transport | FastMCP Streamable HTTP at `/mcp`; TLS terminates at a reverse proxy/tunnel in front of the example. |

The example refuses a mismatched `MCP_AUDIENCE` (must be
`MCP_PUBLIC_BASE_URL + "/mcp"`) and refuses `offline_access` in `MCP_SCOPES`.
`JWTVerifier` uses `jwks_uri = <ISSUER>/.well-known/jwks.json`, `issuer =
ISSUER`, `audience = MCP_AUDIENCE`, `algorithm = RS256`.

---

## 3. AuthGlow setup

### 3.1 Create the Resource Server

Admin UI: **Administration → Resource Servers → Create Resource Server** (API:
`POST /api/resource-servers`).

Fields:

- **Name**: display name, e.g. `Example MCP server`.
- **Resource URI**: canonical RFC 8707/9728 resource identifier and sole
  access-token `aud`, e.g. `http://localhost:9000/mcp` (local dev) or
  `https://mcp.example.com/mcp`. The form shows a canonical preview; invalid
  URIs are rejected.
- **Kind**: `MCP Server` (`mcp_server`) or `API` (`api`). MCP defaults
  `client_access_policy` to `any_client`; API defaults to `restricted`.
- **Description** and optional consent metadata (`logo_uri`,
  `documentation_uri`, `policy_uri`, `tos_uri`).
- **Client access policy** (`restricted` / `any_client` / `disabled`): governs
  **user-delegated flows only** (`authorization_code`, `device_code`,
  user-delegated refresh). It does not block `client_credentials` with a valid
  active M2M grant. Default MCP: `any_client` (user consent is still always
  required; `any_client` never bypasses consent and never grants M2M).
- **Allowed scopes**: ordered list of scope definitions (`name`,
  `display_name`, `description`), e.g. `mcp:tools`. OIDC standard scopes,
  `offline_access` and reserved `admin` are rejected. Removing a scope affects
  future issuance and live policy; it does not rewrite existing tokens.
- **Advanced**: consent appearance, `access_token_lifetime` (300–86400 s;
  when unset bound tokens default to **15 minutes** and the client lifetime is
  ignored for bound tokens), and the optional **introspection client**.
- **Introspection client**: select an active confidential OAuth client, or
  **Create dedicated client** inline (creates a 1:1 confidential client linked
  to this Resource Server and shows the secret once). No linked client means
  introspection is disabled for this resource (JWKS-only mode). API:
  `POST /api/resource-servers/{id}/introspection-client`,
  `DELETE /api/resource-servers/{id}/introspection-client`.

Lifecycle and URI namespace rules (normative):

- `resource_uri` is **immutable** after creation; attempting to change it
  returns `409 resource_uri_immutable`.
- Creation registers the canonical URI permanently in the `resource_uris`
  registry. Collisions with reserved namespaces (`authglow-internal`, the
  configured first-party `oauth2_client_id`, existing OAuth client IDs, CIMD
  protected identifiers, or any active/tombstoned registered resource URI)
  return `409 resource_uri_reserved`.
- Deleting a Resource Server is allowed only when no **active** consents or
  **active** grants reference it (revoked grant tombstones do not block and are
  removed with the resource; audit records remain). On success its URI row
  becomes permanently `tombstoned`: it cannot be recreated, cannot be used by
  another Resource Server, and cannot be registered as an OAuth client ID
  (admin API, DCR, RFC 7592 or a CIMD URL `client_id`).
- Disabling (`is_active=false`) blocks **all** flows including M2M, new
  authorizations and refresh, and makes bound introspection return
  `active:false`; already-issued offline JWTs remain valid until `exp`.
- `client_access_policy=disabled` denies **user-delegated** authorization,
  refresh and live introspection, but a valid active `allow_client_credentials`
  grant can still mint and introspect M2M tokens. Only `is_active=false`,
  deletion/tombstone, grant revocation or scope/resource changes invalidate M2M
  access.
- Revoking a grant (`DELETE /api/resource-servers/{id}/client-grants`) is a soft
  revoke (`status=revoked` tombstone) and never physically deletes the row
  while the Resource Server exists. A revoked tombstone denies all bound flows
  for that client/resource with no fallback to `any_client`. Re-granting is
  explicit (`POST`/`PUT` client-grants), transitions the row to `active` with
  fresh scopes/flags and audits the regrant. `GET .../client-grants` returns
  revoked tombstones (`include_revoked=true` default).
- Skip scopes: `ResourceServerScope` names are unique valid OAuth scope tokens
  (OIDC control scopes, `offline_access` and `admin` are rejected). PKCE S256 is
  mandatory for all authorization-code clients; bound user-delegated flows
  always require consent for this resource.
- RBAC: `resource_servers.read` / `resource_servers.manage` (read also accepts
  `admin.read`); `clients.manage` does **not** grant resource-server
  management. All Resource Server and grant changes are audited.

### 3.2 Discovery and public client registration

1. **CIMD disabled (default) → DCR fallback.** `CIMD_ENABLED=false`. Discovery
   does not advertise `client_id_metadata_document_supported`. Clients register
   at `POST /oauth2/register` (DCR, RFC 7591) and receive a public client.
2. **CIMD enabled → CIMD URL client.** Set `CIMD_ENABLED=true` (and configure
   an allowlist or open mode, below). Discovery advertises
   `client_id_metadata_document_supported: true`; compatible clients publish a
   metadata document URL and use it directly as `client_id`, with no
   registration call. DCR remains available as fallback while CIMD is enabled.

DCR behavior (breaking hardening, separate from additive bound mode):

- Anonymous DCR registers **public clients only**. An omitted
  `token_endpoint_auth_method` defaults to `none`; explicit shared-secret or
  confidential methods are rejected (`400`). Public clients receive no
  `client_secret`.
- DCR clients get `require_pkce=true`, `require_consent=true`; PKCE S256 is
  mandatory for **every** authorization-code client, including confidential
  clients, and is enforced at authorize/PAR time. Clients using `plain` or
  missing PKCE must migrate.
- Redirect URIs must be HTTPS or RFC 8252 loopback HTTP (`localhost`,
  `127.0.0.1`, `::1`), exact matching; request size limits apply
  (`DCR_MAX_REQUEST_BYTES`, default 16 KiB); registration is rate-limited
  (10/minute per IP) and every attempt is audited without secrets.
  `client_credentials` is not allowed for public DCR clients.
- RFC 7592 management (`GET`/`PUT`/`DELETE /oauth2/register/{client_id}`) works
  only for repository-backed clients; CIMD clients are ephemeral and are not
  listed or mutable through DCR management. `client_id` is immutable on update
  and every generated/accepted ID is checked by the symmetric URI namespace
  guard.
- `client_id` equality with any active/tombstoned resource URI or protected
  identifier is rejected as `409 resource_uri_reserved`.

### 3.3 Opt-in CIMD (Client ID Metadata Documents)

| Setting | Default | Meaning |
|---|---|---|
| `CIMD_ENABLED` | `false` | Master switch; also gates the discovery flag |
| `CIMD_MODE` | `allowlist` | `allowlist` or explicit `open` |
| `CIMD_ALLOWED_HOSTS` | `[]` | Exact host or `*.suffix` (does not match apex) |
| `CIMD_ALLOW_LOOPBACK` | `false` | Non-production dev only; rejected in production |
| `CIMD_CONNECT_TIMEOUT_SECONDS` | `3` | Connect/TLS budget |
| `CIMD_TOTAL_TIMEOUT_SECONDS` | `5` | Whole fetch including body |
| `CIMD_MAX_RESPONSE_BYTES` | `5120` | 5 KiB streamed cap |
| `CIMD_CACHE_DEFAULT_TTL` | `300` | Default cache lifetime |
| `CIMD_CACHE_MIN_TTL` / `CIMD_CACHE_MAX_TTL` | `60` / `3600` | TTL clamp |
| `CIMD_CACHE_STALE_IF_ERROR_SECONDS` | `86400` | Stale-if-error grace on transient failure |
| `CIMD_DEFAULT_ALLOWED_SCOPES` | `openid profile email read` | Cap when document omits `scope` |
| `CIMD_PROTECTED_IDENTIFIERS` | `[]` | Extra identifiers a `client_id` must not equal |

Resolution precedence for protocol paths: persisted client by exact ID →
first-party configured client → CIMD (when enabled and URL-shaped) → unknown.
Before any branch, a `client_id` exactly equal to any active/tombstoned
resource URI or protected identifier is rejected as unknown **before**
allowlist evaluation or any outbound fetch. CIMD clients are ephemeral (cached in
memory only) and follow the same opt-in `resource` selection: with `resource`
they are bound; without it they are legacy.

Client ID URL rules: lowercase `https://` only, non-empty DNS host/global-IP
literal (punycode only), optional port, non-root path required, no `.`/`..`
segments (including percent-encoded), no query/fragment/userinfo, ≤2048 chars;
exact raw-string comparison everywhere (no normalization), and rejection if
equal to the issuer/protected identifier/reserved URI.

Fetch/SSRF protections are always enforced, never relaxed for self-hosted
deployments: GET exact URL with `Accept: application/json`,
`Accept-Encoding: identity`, no cookies/auth/user headers, `trust_env=False`,
no redirects (3xx terminal), TLS verification (TLS ≥1.2), one DNS resolution
with rejection of non-global-unicast RFC 6890 addresses, connection pinned to
the validated IP with SNI/hostname verification, and the timeout/size caps
above. No outbound fetch happens when CIMD is disabled or on a namespace
collision.

Document validation: strict JSON; `client_id` exact match; `client_name`
required (≤128 chars, no control chars); `redirect_uris` required
(HTTPS/loopback HTTP, exact, no wildcard/fragment/userinfo, max 10, ≤2048
chars each); `grant_types` must include `authorization_code` or
`refresh_token`; `response_types` must include `code`; reject
`client_secret*` keys or shared-secret auth methods; auth method defaults to
`none` when unspecified; v1 supports `none` and optional `private_key_jwt` with
inline single RSA `jwks` only (never fetches `jwks_uri`); `scope` is an upper
bound only; reject invalid `jwks`/private key material; ignore
`software_statement` as trust; informative URIs must be HTTPS/loopback only;
never forward a CIMD `logo_uri` to the frontend. Redirect matching is exact
plus the RFC 8252 §7.3 loopback port exception only for loopback hosts
(`127.0.0.1`, `[::1]`, `localhost`), keeping scheme/host/path/query exact.
Caching stores only validated 200 documents keyed by exact `client_id`, honors
`Cache-Control` (`no-store`, `no-cache` conditional revalidation with
ETag/Last-Modified), clamps TTL to `[60, 3600]`, single-flights per `client_id`,
backs off per host and never negative-caches. Security-relevant metadata changes
(`redirect_uris`, auth method, keys) require fresh consent and audit; an
existing bound consent no longer covers the changed identity → live
introspection `active:false` and refresh revoked. `client_id` mismatch revokes
outstanding refresh tokens for that client. Transient revalidation failure
serves stale within the grace window and never revokes tokens; terminal failure
deletes the cache entry.

CIMD wire failures: authorization terminal → non-redirect JSON `400
invalid_client` (no SSRF detail leak); transient → HTTP `503
temporarily_unavailable` JSON. Token/PAR/refresh terminal → `invalid_client`;
transient → HTTP `503` with `Cache-Control: no-store`; never consume a code or
refresh token on metadata failure.

For the OpenCode CIMD run, allowlist `opencode.ai` (for example
`CIMD_MODE=allowlist`, `CIMD_ALLOWED_HOSTS=opencode.ai`,
`CIMD_ALLOW_LOOPBACK=false` in production-like setups). OpenCode's document
uses loopback redirects such as `http://127.0.0.1/callback` without a port; the
RFC 8252 loopback port exception accepts the ephemeral callback port.

---

## 4. FastMCP server setup

The example has three pieces:

1. **`TypEnforcingJWTVerifier` (`verifier.py`)** — mandatory wrapper around
   FastMCP 4.2.12's `JWTVerifier`. It parses the unverified header with PyJWT
   and rejects if `typ` is missing or not in `{at+jwt, application/at+jwt}`
   (case-insensitive), then delegates to `JWTVerifier` for RS256 signature,
   `kid`/JWKS, issuer, audience, `exp`/`nbf` and scopes, and finally rejects any
   token whose claims contain `cnf`. This covers ID tokens
   (`typ=JWT`), legacy tokens (`aud=client_id`) and DPoP-bound tokens
   (`cnf`) that FastMCP's `JWTVerifier` alone would accept.
2. **`RemoteAuthProvider` + `JWTVerifier` (`server.py`)** — `JWTVerifier` is
   configured with `jwks_uri = <ISSUER>/.well-known/jwks.json`, `issuer =
   ISSUER`, `audience = MCP_AUDIENCE` (canonical resource URI) and
   `algorithm=RS256`. `RemoteAuthProvider` gets `authorization_servers =
   [AnyHttpUrl(ISSUER)]`, `base_url = AnyHttpUrl(MCP_PUBLIC_BASE_URL)`,
   `scopes_supported = MCP_SCOPES`, `challenge_scopes = MCP_SCOPES` and
   `required_scopes = MCP_SCOPES`. Putting `required_scopes` on
   `RemoteAuthProvider` is what produces `403 insufficient_scope` (the scope
   check runs in the HTTP auth middleware); do not rely on JWTVerifier's
   `required_scopes`, which would surface as a generic `401`.
3. **Minimal tool** — `ping()` returns `"pong"`. The MCP server is
   `FastMCP("Example MCP server", auth=auth)` and runs over HTTP at `/mcp`.
   Optional `fastapi_app.py` mounts the same `mcp.http_app(path="/mcp",
   auth=auth)` into a FastAPI app with `combine_lifespans(...)`, so both paths
   share the same verifier and audience.

Scope enforcement placement summary: authentication, `typ`/`cnf`, signature,
`iss`, exact `aud`, expiry and tool access are checked per request;
`RemoteAuthProvider.required_scopes` checks that every request presents all
required resource scopes and returns `403 insufficient_scope` with the scope
challenge.

Run:

```bash
cd examples/mcp-fastmcp-authglow
pip install -r requirements.txt
cp .env.example .env
# edit .env (at minimum AUTHGLOW_ISSUER, MCP_PUBLIC_BASE_URL, MCP_AUDIENCE)
python server.py
# or: uvicorn fastapi_app:app --host 127.0.0.1 --port 9000
```

---

## 5. Verification without a client (curl checks)

Replace `$ISSUER`, `$MCP` and tokens with your values. The exact JSON fields
and status codes are what the example returns with FastMCP 4.2.12.

### Discovery and JWKS

```bash
# OIDC Discovery (issuer without path)
curl -fsS "$ISSUER/.well-known/openid-configuration" | jq .
# RFC 8414 (issuer without path)
curl -fsS "https://<host>/.well-known/oauth-authorization-server" | jq .
# Path-prefixed issuer example (ISSUER=https://host/tenant):
curl -fsS "https://host/.well-known/oauth-authorization-server/tenant" | jq .
curl -fsS "https://host/tenant/.well-known/openid-configuration" | jq .
# Wrong well-known variants must 404:
curl -s -o /dev/null -w '%{http_code}\n' "https://host/.well-known/oauth-authorization-server"
curl -fsS "$ISSUER/.well-known/jwks.json" | jq .
```

Check: `issuer` equals `$ISSUER`; `jwks_uri` is `$ISSUER/.well-known/jwks.json`;
`token_endpoint`, `authorization_endpoint`, `pushed_authorization_request_endpoint`,
`introspection_endpoint`, `revocation_endpoint` and `registration_endpoint`
all use the issuer's configured path; `code_challenge_methods_supported` is
`["S256"]`; `authorization_response_iss_parameter_supported` is `true`;
`client_id_metadata_document_supported` is absent/false unless CIMD is
enabled.

### Protected Resource Metadata and challenges

```bash
curl -fsS "http://localhost:9000/.well-known/oauth-protected-resource/mcp" | jq .
# Missing token: 401 with resource_metadata and scope, no error attribute
curl -i -X POST "http://localhost:9000/mcp" \
  -H 'Accept: application/json, text/event-stream' \
  -H 'Content-Type: application/json' \
  -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"curl","version":"1"}}}'
```

Expected PRM: `resource` equals `MCP_AUDIENCE`, `authorization_servers`
contains `$ISSUER`, `scopes_supported` is `["mcp:tools"]` (no
`offline_access`). Expected 401 header includes
`resource_metadata="http://localhost:9000/.well-known/oauth-protected-resource/mcp"`
and `scope="mcp:tools"`.

### Valid and invalid tokens

Use the token returned by the AuthGlow flow (or a token minted by a scripted
client against AuthGlow) as `$TOKEN`. A valid bound token returns MCP
`initialize` 200 and can call the `ping` tool. Then check failures:

```bash
# Valid token: initialize succeeds
curl -i -X POST "http://localhost:9000/mcp" \
  -H "Authorization: Bearer $TOKEN" \
  -H 'Accept: application/json, text/event-stream' \
  -H 'Content-Type: application/json' \
  -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"curl","version":"1"}}}'

# Missing scope: 403 insufficient_scope (use a token issued without mcp:tools)
# Wrong audience / wrong issuer / expired / bad signature / cnf:
#   401 invalid_token (offline verifier rejects)
# Legacy token without resource (typ=JWT, aud=<client_id>): 401 invalid_token
```

To exercise the negative cases deterministically, the example test helper
`test_token_validation.py` creates local RSA-signed tokens with:
`typ=JWT` (valid signature/iss/aud/exp — must be rejected), missing `typ`, other
`typ`, `cnf` present, and legacy `aud=client_id`. In curl, any JWT with
`typ=JWT` (including an ID token) or no `typ`, or a token with `cnf`, receives
`401 invalid_token` even if the signature and claims are otherwise valid.

### Introspection checks (when a linked introspection client is configured)

```bash
curl -fsS -u "$INTROSPECTION_CLIENT_ID:$INTROSPECTION_CLIENT_SECRET" \
  -d "token=$TOKEN" "$ISSUER/oauth2/introspect" | jq .
```

Active bound response includes `active`, `scope`, `client_id` (the token's OAuth
client), `token_type: "Bearer"`, `exp`, `iat`, `sub`, `aud`, `iss`, `jti` and
omits `email`/`username`. Any policy failure returns `{"active": false}` 200
with no partial `scope`. Missing/invalid caller credentials return `401`; an
authenticated non-linked caller gets `{"active": false}`.

---

## 6. MCP Inspector walkthrough

1. Start AuthGlow with a Resource Server for `http://localhost:9000/mcp` and
   the example (`python server.py`), with `CIMD_ENABLED=false` first for the
   DCR path (or `true` for CIMD).
2. Run `npx @modelcontextprotocol/inspector` and connect to **Streamable HTTP**
   `http://localhost:9000/mcp`.
3. Expected trace:
   1. Inspector sends an unauthenticated MCP request; server returns `401` with
      `WWW-Authenticate: Bearer resource_metadata=".../oauth-protected-resource/mcp",
      scope="mcp:tools"`.
   2. Inspector fetches PRM → learns `authorization_servers` and scope.
   3. Inspector fetches AuthGlow OIDC/RFC 8414 metadata → authorization/token/
      registration endpoints; for CIMD-enabled runs it sees
      `client_id_metadata_document_supported: true`.
   4. With CIMD disabled, Inspector registers a public client at
      `POST /oauth2/register` (`token_endpoint_auth_method=none`, no secret).
      With CIMD enabled and Inspector CIMD support, it may use its metadata URL
      as `client_id` (if not, it falls back to DCR — record which path ran).
   5. Browser opens `<ISSUER>/oauth2/authorize?...&resource=http://localhost:9000/mcp&code_challenge_method=S256`.
      Log in, review the resource card (`Example MCP server`, canonical URI,
      scope `mcp:tools`), approve.
   6. Callback receives `code` and `iss`; Inspector exchanges at
      `POST /oauth2/token` with `code_verifier` and `resource`; gets
      `token_type: Bearer`, bound `access_token` (`typ=at+jwt`, `aud` exact
      resource URI, 15-minute default or Resource Server override).
   7. MCP `initialize` succeeds; list tools shows `ping`; call `ping` and
      observe `"pong"`.
4. Evidence to capture: authorize URL parameters (`resource`, PKCE S256,
   client identity), consent resource card, token claims/header (`typ`, `aud`,
   `client_id`, `azp`, scope, no `cnf`), and a 403 `insufficient_scope` attempt
   with a token lacking the scope. For refusal checks, use a legacy
   `typ=JWT`/`aud=client_id` token and a `cnf` token (or the example tests) and
   verify 401.

---

## 7. OpenCode walkthrough (two separate runs)

OpenCode V2 configures remote MCP servers under `mcp.servers` with
`"type": "remote"` and uses OAuth by default. The CLI can write the entry:

```bash
opencode mcp add authglow-mcp --url http://localhost:9000/mcp
opencode mcp list
```

Or in `opencode.json`:

```json
{
  "$schema": "https://opencode.ai/config.json",
  "mcp": {
    "servers": {
      "authglow-mcp": {
        "type": "remote",
        "url": "http://localhost:9000/mcp",
        "oauth": { "scope": "mcp:tools" }
      }
    }
  }
}
```

`opencode mcp auth authglow-mcp` (or `/mcps` → select server → sign in) starts
the browser authorization flow. Credentials are stored outside project config;
`opencode mcp logout authglow-mcp` clears them before a fresh run. For an SSH/
container remote browser, copy the callback URL (`http://127.0.0.1:<port>/callback?code=...&state=...`)
from the browser into the waiting prompt.

### Run A — CIMD disabled → DCR fallback

AuthGlow configuration: `CIMD_ENABLED=false` (default), `DCR_ENABLED=true`,
`RESOURCE_SERVER_ALLOW_LOOPBACK_HTTP=true` for local HTTP. Restart AuthGlow.

1. Clear any prior OpenCode OAuth state: `opencode mcp logout authglow-mcp`.
2. Run `opencode mcp auth authglow-mcp` (or `/mcps` sign-in) and complete
   login + consent for the `http://localhost:9000/mcp` resource.
3. Expected evidence:
   - Discovery has no/false `client_id_metadata_document_supported`.
   - AuthGlow audit/log shows `POST /oauth2/register` success (DCR) and an
     `oauth_client_dynamic_registration` event; no CIMD fetch event.
   - Registered client is public (`token_endpoint_auth_method=none`), no
     `client_secret` returned; PKCE S256 code exchange; consent names the
     resource and `mcp:tools`.
   - `opencode mcp list` shows the server connected; `opencode run "Call the
     ping tool from authglow-mcp"` (or the TUI) receives `pong`.
4. Keep this trace/evidence separate from Run B and label it DCR fallback.

### Run B — CIMD enabled → actual CIMD

AuthGlow configuration:

```dotenv
CIMD_ENABLED=true
CIMD_MODE=allowlist
CIMD_ALLOWED_HOSTS=opencode.ai
CIMD_ALLOW_LOOPBACK=false
```

Restart AuthGlow. Do **not** set `oauth.client_id` or `oauth.redirect_uri` in
the OpenCode server config for this run (OpenCode falls back to DCR when a
pre-registered `client_id` is set or a custom `redirect_uri` is configured;
`callback_port` is compatible with CIMD).

1. `opencode mcp logout authglow-mcp` (clear stored credentials).
2. Run `opencode mcp auth authglow-mcp` / `/mcps` sign-in.
3. Expected evidence:
   - Discovery returns `client_id_metadata_document_supported: true`.
   - OpenCode sends `client_id=https://opencode.ai/oauth/opencode/client.json`
     (its metadata document URL) with redirect URI
     `http://127.0.0.1:<port>/callback` (the document lists
     `http://127.0.0.1/callback`; RFC 8252 loopback port matching accepts the
     ephemeral port).
   - AuthGlow fetches the metadata document from `opencode.ai` and resolves the
     ephemeral CIMD client; there is **no** `POST /oauth2/register` call for
     this run and no repository client row. AuthGlow audit records CIMD
     resolution/fetch outcome and metadata version/cache decisions.
   - Authorization Code + PKCE S256 completes, consent shows the client identity
     (hostname) and resource card, token is bound (`aud` resource URI,
     `typ=at+jwt`, `client_id` is the URL client_id, `azp` same, no `cnf`).
   - Tool call `ping` returns `pong`.
4. If the pinned OpenCode version does **not** implement CIMD (no CIMD URL
   `client_id`, DCR still called when discovery advertises CIMD), record the
   pinned version and the gap explicitly in the evidence file. Do not claim
   CIMD compatibility from a DCR-only trace: separately prove AuthGlow CIMD
   using MCP Inspector or a scripted CIMD client (send the exact metadata
   document URL as `client_id`, verify metadata fetch, PKCE S256, consent and
   bound token) and document the limitation. The recorded acceptance run with
   OpenCode v2.6.7 selected `registration=cimd` and completed this flow with
   `client_id=https://opencode.ai/oauth/opencode/client.json`, no
   `/oauth2/register` call and a `ping` → `pong` tool call; see
   [`acceptance-evidence.md`](acceptance-evidence.md).
5. With CIMD enabled, DCR fallback must still work for clients that send a
   registration request (Run A remains valid behavior).

Record Run A and Run B separately (logs/audit excerpts, discovery JSON,
authorize URL parameters, token header/claims, and tool-call result).

---

## 8. Failure-case table

| Case | Enforcement point / expected result |
|---|---|
| Missing `aud` | FastMCP `JWTVerifier` audience check → `401 invalid_token` |
| Wrong `aud` (other resource or client_id) | `JWTVerifier` exact audience match → `401 invalid_token` |
| Token for another Resource Server | Same `aud` mismatch → `401 invalid_token` |
| Wrong `iss` | `JWTVerifier._validate_issuer` → `401 invalid_token` |
| Expired (`exp < now`) / `nbf` in future | `JWTVerifier` → `401 invalid_token` |
| Bad signature / unknown `kid` / JWKS fetch failure | `JWTVerifier` returns `None` → `401 invalid_token` (fail closed) |
| `typ=JWT` with valid signature/`iss`/`aud`/`exp` (e.g. ID token) | `TypEnforcingJWTVerifier` → `401 invalid_token` |
| Missing `typ` or other `typ` | `TypEnforcingJWTVerifier` → `401 invalid_token` |
| `typ=application/at+jwt` | Accepted (case-insensitive media type) |
| Token carrying `cnf` (DPoP-bound) | `TypEnforcingJWTVerifier` rejects → `401 invalid_token` |
| Missing required scope `mcp:tools` | `RemoteAuthProvider` middleware → `403 insufficient_scope` with scope challenge |
| Legacy token without `resource` (`typ=JWT`, `aud=client_id`) | Rejected by `typ` and/or `aud` → `401 invalid_token` |
| `401` missing token | `WWW-Authenticate` with `resource_metadata` + scope, no `error` attribute |
| Revoked-but-unexpired access token | Offline JWKS verifier **accepts until `exp`** (documented residual, no `grant_id` cascade v1); immediate liveness requires introspection → `active:false` → reject `401 invalid_token` |
| Introspection returns `active:false` | Resource Server MUST treat as `401 invalid_token` (no partial `scope`/claims) |
| Introspection unreachable / transport or server error | Resource Server MUST fail closed (reject `401`) |
| JWKS unreachable | `JWTVerifier` returns `None` → fail closed `401 invalid_token` |
| DPoP proof or `dpop_bound=true` client in bound mode | AuthGlow rejects with `invalid_request` before code/refresh consumption; bound tokens are Bearer-only and never carry `cnf` |
| Multiple distinct `resource` values | AuthGlow returns `invalid_target` (v1 accepts one distinct canonical resource) |
| Legacy↔bound mode mismatch / missing or extra `resource` on bound/legacy transaction | `invalid_target`; code/refresh left intact |
| Removed/narrowed grant or scope | Live introspection `active:false` (no partial scope); refresh `invalid_grant` without rotation; new auth `invalid_target`/`invalid_scope`; offline token until `exp` |
| Revoked grant tombstone (even under `any_client`) | All bound flows denied (`invalid_target`/`invalid_grant`/`active:false`), no `any_client` fallback; explicit admin re-grant required |
| `client_access_policy=disabled` | User-delegated flows denied (`invalid_target`, refresh `invalid_grant`, introspection inactive); `client_credentials` with valid active M2M grant remains allowed/live |
| Resource Server `is_active=false` | Blocks all flows including M2M; introspection `active:false`; offline token until `exp` |
| CIMD metadata changed (redirect/auth/keys) | Fresh consent required; existing bound consent no longer live-valid; refresh revoked; audit |
| CIMD terminal failure / transient failure | Terminal: JSON `invalid_client` (or non-redirect 400 at authorize); transient: HTTP `503` with no code/refresh consumption |
| Namespace/URI conflicts | `409 resource_uri_reserved` / `409 resource_uri_immutable` |

---

## 9. Security notes

- **Exact redirect URIs**: DCR and CIMD require exact redirect matching, with
  only the RFC 8252 §7.3 loopback port exception for loopback hosts. Never use
  wildcard redirect URIs. Never forward untrusted CIMD `logo_uri` values to the
  frontend; render links escaped with `rel="noopener noreferrer"`.
- **No token passthrough**: the MCP server must not accept tokens from other
  issuers/audiences or forward user tokens to upstream APIs. Validate
  signature/JWKS `kid`, exact `iss`, exact `aud` equal to the canonical
  resource URI, `exp`/`nbf`, scope, and `typ` in `{at+jwt,
  application/at+jwt}`. Reject ID tokens, missing/wrong `typ`, wrong/absent
  `aud`, and any token carrying `cnf`.
- **HTTPS everywhere** outside explicit non-production loopback dev;
  AuthGlow Resource URIs, issuer and MCP endpoint URLs are HTTPS (loopback HTTP
  requires `RESOURCE_SERVER_ALLOW_LOOPBACK_HTTP=true` and is rejected in
  production). CIMD SSRF protections are never relaxed for self-hosted
  deployments.
- **No `offline_access` in PRM scopes**: resource-bound MCP flows are
  access-token oriented; `offline_access` and OIDC control scopes are never
  emitted in the bound access-token `scope` and must not be advertised in
  Resource Server metadata. Consent shows the Resource Server scopes only.
- **Short lifetime and audience**: bound tokens default to **15 minutes**
  (Resource Server `access_token_lifetime` when set, 300–86400 s; the OAuth
  client `access_token_lifetime` is ignored for bound tokens). `aud` is always
  the canonical Resource Server URI, never `client_id` or
  `authglow-internal`. Legacy tokens keep their existing contract.
- **DPoP excluded from resource-bound v1**: bound tokens are Bearer-only, have
  no `cnf`, token response `token_type=Bearer`, bound introspection
  `token_type=Bearer`. Bound flows reject `dpop_bound=true` clients and `DPoP`
  proof headers with `invalid_request` before consuming codes or rotating
  refresh tokens; no silent downgrade. Legacy non-bound DPoP behavior is
  unchanged. FastMCP's `JWTVerifier` does not validate DPoP proofs or
  `cnf.jkt`/`ath`/`htm`/`htu`, and offline bound verifiers reject `cnf`.
- **No `grant_id` cascade in v1**: revoking a refresh token or consent stops
  future refresh and live introspection (`active:false`), but already-issued
  access tokens remain valid until `exp` for signature-only/offline JWKS
  verifiers. This is a documented residual bounded by the short default
  lifetime. Resource Servers needing immediate liveness must introspect, treat
  `active:false` as `401 invalid_token`, and fail closed on introspection
  transport/server errors. Affected tokens on grant/consent/scope/client/user/
  resource disable follow the §3.8 event→outcome matrix.
- **All-or-nothing introspection**: bound introspection returns `active:true`
  only when the full live-authorized predicate passes (valid bound token
  shape/signature/`typ`/`iss`/`aud`/`exp`/`jti`/`client_id==azp`/resource-only
  scope/no `cnf`; caller is the linked confidential introspection client;
  Resource Server active/non-tombstoned; client active; for user-delegated
  tokens user active + policy not `disabled` + valid bound consent + valid
  grant state; for `client_credentials` an active explicit grant with
  `allow_client_credentials=true`; scopes still allowed). Any failure returns
  exactly `{"active": false}` 200 with **no partial `scope`**, and bound
  responses omit `email`/`username` (the MCP server identifies the user by
  `sub`). Missing/invalid caller credentials are `401`; an authenticated caller
  that is not the linked client gets `{"active": false}`.
- **No RBAC effect on MCP scopes**: reducing a user's RBAC roles/permissions
  affects AuthGlow admin APIs, not bound MCP token scopes. User-level reduction
  means disabling/deleting the user or reducing/revoking consent. Disabling a
  Resource Server (`is_active=false`), or deleting it, blocks all flows
  including M2M.
- **PKCE S256 everywhere**: mandatory for all authorization-code clients
  (including confidential ones), rejected at authorize/PAR, not just at token
  exchange. No `plain`/missing PKCE.
- **DCR public-only**: omitted `token_endpoint_auth_method` → `none`; explicit
  shared-secret/confidential methods rejected for anonymous DCR; public clients
  receive no `client_secret`; rate-limited, request-size-limited and audited.
  Confidential clients are created only by administrators. Existing repository
  clients remain manageable.
- **`client_credentials` internal API boundary**: all legacy and bound
  `client_credentials` tokens carry the reserved `client_id` claim and MUST NOT
  authenticate AuthGlow's own `/api/*` gate, even when legacy tokens keep
  `aud=authglow-internal`. Internal session tokens have no `client_id` claim
  and remain accepted; the gate checks token type, audience and the
  `aud=INTERNAL_AUDIENCE + client_id` combination. Pre-existing in-flight
  legacy `client_credentials` tokens minted before the claim existed remain
  accepted only until `exp` (migration window). External use of legacy M2M
  tokens is otherwise unchanged. For `client_credentials` with `resource`, an
  active (non-revoked) explicit grant with `allow_client_credentials=true` is
  required; `sub=client_id`, `aud=resource_uri`, `client_id`/`azp` = requesting
  client, no refresh token; `client_access_policy` is not evaluated for M2M, but
  revoked tombstones and `is_active=false` deny it.
- **Audit**: Resource Server/grant/CIMD/token/refresh/revocation/introspection/
  consent events include resource context (`resource_server_id`,
  `resource_uri`) and denial reasons; tokens and secrets are never logged.
- **Secrets**: keep `.env` out of git; no real secrets in the example (tests
  generate RSA keys and serve a local JWKS only).

---

## 10. Legacy vs bound modes, CIMD, DCR, client_credentials and resolved decisions

### Legacy vs resource-bound

| Aspect | Legacy (no `resource`) | Bound (resource present / stored binding) |
|---|---|---|
| Selection | No `resource` on authorize/PAR/device/token/refresh and no stored binding | `resource` canonicalized, single distinct value, active Resource Server; or stored binding on code/device/refresh |
| Access token `aud` | `client_id` (or `authglow-internal` for legacy M2M) | Exact canonical `resource_uri` |
| JOSE `typ` | Existing (`typ=JWT` for access/ID tokens; legacy DPoP unchanged) | Access token `typ=at+jwt`; ID token remains `typ=JWT`, `aud=client_id`, `azp=client_id` |
| Claims | Existing OIDC/M2M contract | `aud=resource_uri`, `client_id` and `azp` = requesting client, `sub` user/client, `scope` resource-only (no `openid`/`offline_access`), `typ=at+jwt`, no `cnf`, `Bearer`; lifetime RS override else 15 min |
| PKCE | S256 mandatory (hardening applies to all) | S256 mandatory |
| Consent | Existing rules/keys | Always required for user-delegated bound flows, keyed `(user, client, resource_server_id)`, never covers another resource/legacy; `prompt=none` → `consent_required` when missing |
| `/oauth2/userinfo` | Accepts legacy OIDC access token (`openid` scope) whose `aud` resolves to active repository client → first-party → CIMD resolver (when enabled); rejects `typ=at+jwt` and `typ=application/at+jwt`, rejects Resource Server audiences | Bound tokens are rejected (both `typ` variants; also `aud` is a Resource Server URI); not usable for OIDC login |
| DPoP | Existing legacy DPoP (`cnf`, `DPoP` token type) unchanged | Bearer-only, no `cnf`, bound DPoP clients/proofs rejected `invalid_request` |
| Mode switching | `resource` on legacy transaction → `invalid_target` | Missing/mismatched `resource` on bound transaction → `invalid_target`; no in-place upgrade/downgrade; code/refresh intact |
| Policy | Existing client/grant/scope/consent behavior | Effective scopes = RS allowed ∩ active grant (or `any_client` never-granted user-delegated) ∩ consent; unknown/unauthorized `invalid_scope`; `OAuth2Client.allowed_scopes` does not gate resource scopes; revoked grant tombstone never falls back to `any_client` |
| Discovery | Unchanged | Same OIDC + RFC 8414 metadata; CIMD flag only when enabled; resource scopes surfaced via PRM on the MCP server |

### `/oauth2/userinfo` boundary details

- Rejects any token whose JOSE header `typ` is `at+jwt` or
  `application/at+jwt` (resource-bound tokens), and any token whose `aud` is a
  registered Resource Server URI (active or tombstoned).
- Requires `token_type=access`, `openid` scope, and an `aud` resolving to a
  valid OIDC client under protocol-path precedence: persisted active repository
  client → configured first-party client → CIMD client through the resolver when
  CIMD is enabled. CIMD disabled/unresolved/unknown audience is rejected.
  The active-client rule is not repository-only (CIMD clients are ephemeral).
- Legacy OIDC login without `resource` continues to work unchanged.

### CIMD behavior summary

- Opt-in (`CIMD_ENABLED=false` default); `CIMD_MODE` `allowlist`/`open`;
  allowlist exact host or `*.suffix` (no apex match), loopback only in
  non-production dev.
- Ephemeral cached clients never persisted in the OAuth client repository,
  never listed/mutated by admin/RFC 7592 CRUD.
- Namespace collision (`client_id` equals active/tombstoned resource URI or
  protected identifier) is rejected as unknown before allowlist/fetch.
- Same opt-in bound/legacy selection: `resource` present → bound; absent →
  legacy; `/userinfo` resolution uses the CIMD resolver.
- SSRF-safe fetch, strict document validation, redirect loopback port matching,
  caching/TTL/stale/error semantics and terminal vs transient wire failures as
  listed in §3.3 above.

### DCR + PKCE migration (breaking hardening)

- Anonymous DCR = public clients only; omitted auth method → `none`, no secret;
  explicit confidential/shared-secret registration rejected; confidential
  clients are admin-created only (existing repository clients remain
  manageable).
- PKCE S256 mandatory for every authorization-code client; clients using
  `plain` or omitting PKCE are rejected at authorize/PAR and must be updated
  before upgrading.
- Existing repository DCR clients remain manageable through RFC 7592; DCR
  remains a transitional fallback for MCP clients while CIMD is enabled.
- `client_credentials` public DCR registrations are rejected; M2M clients are
  confidential/admin-managed with explicit Resource Server grants.

### Resolved §13.1–§13.14 decisions

| Decision | Resolution |
|---|---|
| §13.1 Access-token lifetime | Bound tokens use Resource Server `access_token_lifetime` when set, otherwise 15 minutes; `OAuth2Client.access_token_lifetime` ignored for bound tokens; legacy unchanged. |
| §13.2 Stable `grant_id` | No token `grant_id` in v1 (admin entity ID only). Revoking refresh/consent stops future refresh and live introspection; already-issued access tokens stay valid until `exp` for offline verifiers (documented residual). |
| §13.3 Introspection PII | Bound introspection omits `email` and `username`; MCP server identifies the user by `sub`; legacy introspection unchanged. |
| §13.4 DCR default auth method | Omitted `token_endpoint_auth_method` → `none` (public, no secret); explicit confidential/shared-secret methods rejected for anonymous DCR. |
| §13.5 Canonical URI percent-encoding | Reject encoded `/` (`%2F`/`%2f`) and `\` (`%5C`/`%5c`), malformed escapes and encoded controls/NUL in resource paths; decode only unreserved chars once, apply RFC 3986 dot-segment removal, uppercase remaining escapes; never normalize encoded slashes. |
| §13.6 Permanent URI registry/tombstones | `resource_uris` permanent registry/tombstones; symmetric `ResourceUriNamespace` guard at Resource Server create/update, client create/update, DCR/RFC 7592/admin paths and CIMD resolver; `409 resource_uri_reserved`/`resource_uri_immutable`; CIMD collision rejected before fetch. |
| §13.7 DPoP exclusion | Bound v1 Bearer-only, no `cnf`, token/introspection `token_type=Bearer`; bound flows reject `dpop_bound` clients and DPoP proofs `invalid_request` before code/refresh consumption; legacy DPoP unchanged; offline verifiers reject `cnf`. |
| §13.8 JOSE `typ` + FastMCP wrapper | Bound tokens issue `typ=at+jwt`; Resource Servers accept `at+jwt` or `application/at+jwt` case-insensitively and reject missing/wrong `typ` (e.g. `JWT`) and `cnf`; mandatory `TypEnforcingJWTVerifier` in the example (FastMCP 4.2.12 lacks `typ` enforcement); `/userinfo` rejects both bound `typ` variants. |
| §13.9 Live-policy semantics | Full live-authorized predicate before introspection success/refresh rotation; any failure → introspection `{"active":false}` 200 with no partial `scope`, refresh `invalid_grant` without rotation; offline JWTs until `exp`; RBAC changes do not alter bound MCP scopes; immediate liveness requires introspection with fail-closed errors. |
| §13.10 Path-aware discovery | Validate/configure canonical `ISSUER` once (HTTPS outside localhost, no query/fragment/userinfo/trailing slash, preserve path prefix); OIDC at `<issuer>/.well-known/openid-configuration`; RFC 8414 path-insertion rule; only spec well-known URLs served (others 404); endpoints derived from issuer, never Host/`X-Forwarded-*`; support reverse-proxy prefix. |
| §13.11 Dual CIMD/DCR acceptance | Two separate MCP acceptance runs: (A) CIMD disabled → DCR fallback; (B) CIMD enabled → actual CIMD. Record pinned-version CIMD gaps and prove AS CIMD via Inspector/scripted client; DCR-only evidence cannot claim CIMD compatibility; DCR fallback stays working with CIMD enabled. RFC 8707 single-resource v1 policy and PRM checks included. |
| §13.12 Spec review process | Six review axes + cross-component scenario check; security traceability matrix (control → source → enforcement point → positive/negative test), lifecycle matrix and interaction scenarios kept current; changes require updated tests/vectors/decisions. |
| §13.13 Grant revocation tombstone | Grant `status=active|revoked` with revocation metadata; revoke = soft tombstone keeping unique `(resource, client)`; never automatically reactivated; revoked tombstone denies all bound user-delegated and M2M flows with no `any_client` fallback until explicit admin `POST`/`PUT` regrant with fresh scopes/flags and audit; tombstone removed only with Resource Server deletion (URI permanently tombstoned). |
| §13.14 `client_access_policy=disabled` | Governs user-delegated flows only (`authorization_code`, `device_code`, user-delegated refresh); denied user-delegated authorization/refresh and introspection-inactive; `client_credentials` controlled solely by active explicit grant with `allow_client_credentials=true` and is not blocked by `disabled`; `ResourceServer.is_active=false` blocks all flows including M2M. |

---

## 11. Migration and troubleshooting

### Migration from legacy `aud=client_id` expectations

Additive (opt-in):

- Resource binding activates only when `resource` is present on
  authorization/PAR/device/client_credentials or already stored on
  code/device/refresh. Flows without `resource` keep current OIDC login,
  `/oauth2/userinfo`, legacy M2M, refresh rotation and DCR behavior (apart from
  the breaking hardening below).
- Existing access/refresh tokens and codes remain legacy; no backfill; existing
  refresh tokens rotate in legacy mode until normal expiry/revocation.
- First-party internal clients keep the internal audience profile.
- Legacy DPoP-bound clients/flows keep existing DPoP behavior.

For MCP/third-party resource clients:

- Register a Resource Server with the exact canonical HTTPS (or approved
  loopback dev) URI; create OAuth client(s) (public DCR or CIMD), request
  `resource=<canonical URI>` on authorize/PAR/device/token/refresh, consent per
  resource, and on the resource server validate RS256/JWKS `kid`, exact `iss`,
  exact `aud`, `exp`/`nbf`, scope, JOSE `typ` in `{at+jwt, application/at+jwt}`
  and reject `cnf`. Old clients expecting `aud=client_id` must switch to
  resource-bound requests and audience validation (or use a legacy flow without
  `resource` if they are not MCP).
- Legacy OIDC clients need no `resource`; keep using ID tokens and `/userinfo`
  (but note `/userinfo` now rejects `at+jwt`/`application/at+jwt` tokens and
  Resource Server audiences).

Breaking changes (separate changelog/migration notes):

1. DCR anonymous registration is public-only (`token_endpoint_auth_method`
   omitted → `none`; explicit confidential/shared-secret methods rejected; no
   `client_secret` returned). Existing repository clients remain manageable
   unless admins change them.
2. PKCE S256 is mandatory for all authorization-code clients; `plain`/missing
   PKCE rejected at authorize/PAR. Update clients before upgrading.
3. `client_credentials` tokens no longer authenticate AuthGlow `/api/*` even
   when legacy tokens keep `aud=authglow-internal`: they carry the reserved
   `client_id` claim and the gate rejects `aud=INTERNAL_AUDIENCE` with a
   `client_id` claim. Pre-existing in-flight legacy tokens remain accepted only
   until `exp` (migration window). External M2M consumption is otherwise
   unchanged.
4. Resource-bound tokens are a new format (`typ=at+jwt`, `aud=resource_uri`,
   resource-only scope, Bearer, no `cnf`); resource servers must validate
   `iss`/`aud`/`typ`, reject ID tokens and reject bound-audience tokens with
   `cnf`; FastMCP users must use the wrapper verifier (`TypEnforcingJWTVerifier`).
5. Resource-bound flows reject DPoP-bound clients and DPoP proofs with
   `invalid_request`; such clients must use a legacy flow or disable DPoP for
   bound/MCP use.
6. Deleted Resource Server URIs are permanently tombstoned; they cannot be
   reused by a Resource Server or as an OAuth client ID. Plan client/URI
   namespaces accordingly. Reverse-proxy deployments must set `ISSUER` to the
   exact external URL including prefix and route both well-known metadata paths.

### Troubleshooting

| Symptom / error | Likely cause / fix |
|---|---|
| `401 invalid_token` on a freshly minted token | Wrong `typ` (ID token or legacy `typ=JWT`), wrong/absent `aud`, wrong `iss`, expired/`nbf`, `cnf` present, bad signature/unknown `kid`, or JWKS unreachable. Compare token header/claims with the Resource Server URI and AuthGlow `ISSUER`; confirm JWKS reachability. |
| `401` missing token challenge without `resource_metadata`/scope | Check PRM route and `base_url` (`MCP_PUBLIC_BASE_URL`); endpoint must be `/mcp`. |
| `403 insufficient_scope` | Token lacks all `MCP_SCOPES`; check requested `scope`, Resource Server `allowed_scopes`, grant/consent scopes. |
| `400 invalid_target` at authorize/PAR/device/token | `resource` missing/unknown/inactive/tombstoned/inactive, multiple distinct resources, revoked grant tombstone, policy denial, mode mismatch (legacy↔bound), or not permitted by client policy/grant. Do not retry with `any_client` after revocation — explicit admin regrant is required. |
| `invalid_scope` | Requested resource scope not in Resource Server `allowed_scopes`/grant/consent; v1 never silently drops scopes. |
| `invalid_client` | Unknown/inactive CIMD/repository client, CIMD terminal failure, namespace collision, or wrong client authentication. CIMD transient failures return `503 temporarily_unavailable`; do not consume code/refresh on metadata failure. |
| `invalid_grant` on refresh | Rotated/reused/expired/revoked refresh token, live-policy failure (resource inactive/tombstoned, client/user inactive, revoked grant tombstone, narrowed grant/consent/removed scope, policy `disabled` on user-delegated), or consent/grant reduction. Refresh token remains unconsumed on live-policy failure. |
| `409 resource_uri_reserved` / `resource_uri_immutable` | URI already registered/tombstoned or collides with a reserved identifier/client ID; URI mutation is forbidden. |
| Client cannot register via DCR | DCR disabled (`DCR_ENABLED=false`), explicit confidential auth method/secret requested, invalid redirect URI, or rate limit. Use public `none` + PKCE S256; admins create confidential clients. |
| Client uses DCR instead of CIMD | `CIMD_ENABLED=false` (discovery flag absent), CIMD allowlist rejects host, `client_id` not URL-shaped, client config sets `oauth.client_id`/`oauth.redirect_uri`, or pinned client lacks CIMD support (record gap; prove AS CIMD via Inspector/scripted client). |
| Strict OAuth client rejects metadata/token JSON (`expected string, received null`) | AuthGlow omits unset optional fields from discovery, DCR and token responses; if a proxy or custom build re-serializes them as `null`, remove that normalization. |
| Reverse-proxy discovery 404/mismatch | Set `ISSUER` to external URL with prefix and route both OIDC and RFC 8414 path-insertion URLs; do not derive issuer from forwarded headers. |

---

## 12. Revocation and permission-change playbook

Use the `§3.8` event→outcome matrix below as the operational contract. Offline
JWKS verifiers cannot observe live revocation; use the short default 15-minute
lifetime and configure an introspection client for immediate liveness.

| Event | Offline JWKS verifier | Bound introspection | Bound refresh | New authorization |
|---|---|---|---|---|
| Refresh/family revoked or consent revoked | Token accepted until `exp` | `active:false` | `invalid_grant` (token unconsumed) | New consent required |
| Consent reduced to fewer scopes | Token accepted until `exp` | `active:false` if any token scope no longer covered (never partial `scope`) | `invalid_grant` (or explicit narrowing to currently allowed+consented scopes) | Only currently consented scopes |
| Scope removed from Resource Server | Token accepted until `exp` | `active:false` if token contains removed scope | `invalid_grant` | Removed scope rejected `invalid_scope` |
| Grant revoked (tombstone) | Token accepted until `exp` | `active:false` | `invalid_grant` | `invalid_target` for all bound authorization/`client_credentials`; no `any_client` fallback; only explicit admin regrant restores |
| Grant narrowed while active (scopes/flags) | Token accepted until `exp` | `active:false` if flow/scopes no longer permitted | `invalid_grant` | Per narrowed active grant |
| `client_access_policy=disabled` | Token accepted until `exp` | User-delegated: `active:false`; `client_credentials` with valid active M2M grant: remains `active:true` | User-delegated: `invalid_grant` (no client_credentials refresh) | User-delegated: `invalid_target`; M2M with valid active grant: allowed |
| Resource Server `is_active=false` or deleted/tombstoned | Token accepted until `exp` | `active:false` | `invalid_grant` | `invalid_target` (blocks all flows including M2M) |
| Resource deleted/tombstoned | Token accepted until `exp` | `active:false` (resource absent/inactive) | `invalid_grant` | `invalid_target` |
| OAuth client disabled/deleted | Token accepted until `exp` | `active:false` | `invalid_grant` | `invalid_client` |
| User disabled/deleted (user-delegated token) | Token accepted until `exp` | `active:false` | `invalid_grant` | Login/authorization denied |
| Token access revoked via RFC 7009 | Accepted until `exp` offline | `active:false` | Unchanged unless refresh/family revoked | Not applicable |

Operational steps:

1. **Revoke a grant** (`DELETE /api/resource-servers/{id}/client-grants` or UI
   revoke): transitions to a revoked tombstone, blocks new authorization,
   refresh and introspection for that client/resource immediately (new auth
   `invalid_target`, refresh `invalid_grant` no rotation, introspection
   `active:false` no partial scope), and never falls back to `any_client`.
   Restore access only with an explicit admin `POST`/`PUT` regrant (audits
   `granted`/`regranted`). Deleting the Resource Server is still allowed when
   only revoked tombstones exist; tombstones are removed with it while its URI
   remains permanently tombstoned.
2. **Revoke consent / reduce scopes** (user Consents or admin Consents page):
   stops new authorization for removed scopes, rejects refresh with
   `invalid_grant`, makes bound introspection `active:false` when token scopes
   are no longer covered; existing offline JWTs survive until `exp`.
3. **Disable a Resource Server** (`POST .../disable` or UI toggle,
   `is_active=false`): blocks all flows including `client_credentials`; bound
   introspection `active:false`; offline tokens until `exp`.
4. **Set `client_access_policy=disabled`**: deny user-delegated authorization,
   refresh and introspection; valid active M2M grant remains mintable and
   introspectable. Use `is_active=false` to stop M2M too.
5. **Revoke refresh family / consent / token** (`POST /oauth2/revoke` RFC 7009,
   admin/user revocations): refresh chain stops (`invalid_grant`, reuse
   detection revokes the whole family and audits
   `refresh_token_reuse_detected`); live introspection of affected bound tokens
   becomes `active:false`; offline JWTs until `exp` (no `grant_id` cascade v1).
   Revocation ownership uses token `client_id` when present (bound and
   `client_credentials` tokens) and falls back to token `aud` for legacy access
   tokens without `client_id`; unknown/foreign tokens return 200 no-op.
6. **Disable/delete a client or user**: bound refresh `invalid_grant`, live
   introspection `active:false`, new auth rejected (`invalid_client` for
   client, login denied for user). RBAC permission reductions affect admin
   APIs only and do not alter bound MCP scopes.
7. **Immediate liveness**: configure a linked confidential introspection
   client on the Resource Server and introspect (`POST /oauth2/introspect` with
   the linked client credentials; only that caller gets active data). Treat
   `active:false` as `401 invalid_token`; treat introspection transport/server
   errors as fail closed (`401`); never use `active:false` as a source of
   partial scopes/claims. Bound introspection omits `email`/`username`;
   identify the user by `sub`.
8. **Audit and monitoring**: review audit events for Resource Server
   lifecycle, grants (granted/updated/regranted/revoked), introspection
   client link/unlink, token/refresh/revocation/consent/introspection denials
   with resource context, and CIMD resolution/fetch/policy/metadata changes.
   Audit records never contain tokens or secrets.
