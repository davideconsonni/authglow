# Dynamic Client Registration (DCR) and Client ID Metadata Documents (CIMD)

MCP and third-party clients need a way to obtain an OAuth `client_id` without
an administrator creating every client by hand. AuthGlow keeps **Dynamic Client
Registration** (RFC 7591 / RFC 7592) as a transitional fallback and supports
**Client ID Metadata Documents** (CIMD) as an opt-in first-class alternative.
For the full MCP setup, walkthroughs and failure matrix see the
[MCP authorization product guide](../guides/mcp/README.md).

---

## Standard

- **OAuth 2.0 Dynamic Client Registration Protocol** — RFC 7591
- **OAuth 2.0 Dynamic Client Registration Management Protocol** — RFC 7592
- **Client ID Metadata Documents** — CIMD draft / MCP Authorization 2026-07-28
- **OAuth 2.1 / PKCE** — RFC 7636 (S256 mandatory), RFC 8252 (loopback redirects)

---

## Actors

```mermaid
sequenceDiagram
    autonumber
    participant C as MCP / OAuth client
    participant D as AuthGlow /oauth2/register (DCR)
    participant A as AuthGlow authorize / token
    participant M as AuthGlow CIMD resolver/fetcher

    alt CIMD disabled (default) or client without CIMD
        C->>D: POST /oauth2/register (redirect_uris, client_name, ...)
        D-->>C: 201 {client_id, token_endpoint_auth_method: "none"} (no secret)
        C->>A: authorize with client_id + PKCE S256 + resource
    else CIMD enabled and client_id is a metadata document URL
        C->>A: authorize with client_id=https://client.example/client.json
        A->>M: allowlist/SSRF-safe GET exact client_id URL
        M-->>A: validated metadata (ephemeral client, never persisted)
        A->>A: namespace collision check BEFORE fetch
        A-->>C: login/consent with client metadata
    end
```

---

## How we support it

### Dynamic Client Registration (RFC 7591)

```
POST /oauth2/register   (JSON)
```

`DCR_ENABLED` defaults to `true`; when disabled the endpoint returns `404`.
DCR is **public-client only** for anonymous registration (**breaking
hardening**, not additive):

- `token_endpoint_auth_method` is optional; omitted or `none` registers a
  **public** client (`require_pkce=true`, `require_consent=true`). No
  `client_secret` is returned.
- Explicit shared-secret/confidential methods (`client_secret_basic`,
  `client_secret_post`, `client_secret_jwt`, `private_key_jwt`) are **rejected**
  with `400`. Confidential clients are created only by administrators; existing
  repository clients (including previously DCR-registered confidential clients)
  remain manageable by admins/RFC 7592.
- `client_credentials` grant is rejected for public DCR clients.
- Redirect URIs: HTTPS or RFC 8252 loopback HTTP (`localhost`, `127.0.0.1`,
  `::1`), exact matching, no wildcard/fragment/userinfo; metadata URIs
  (client/logo/tos/policy) validated similarly.
- Request body limited by `DCR_MAX_REQUEST_BYTES` (default 16384; 413 over
  limit); per-IP rate limit (10/minute); every attempt audited without secrets.
- `software_statement`/JAR-style trust is unsupported and rejected
  (`unapproved_software_statement`).
- Default allowed scopes are conservative (`read`); resource scopes are **never**
  gated by `OAuth2Client.allowed_scopes` in bound flows.

The returned registration includes the generated `client_id` and public-client
metadata. `client_id` is immutable; every generated/accepted `client_id` is
checked by the symmetric `ResourceUriNamespace` guard, so it cannot equal
`authglow-internal`, the configured first-party `oauth2_client_id`, an existing
client ID, a CIMD protected identifier, or any active/tombstoned Resource
Server URI (`409 resource_uri_reserved`).

**RFC 7592 management** (`GET`, `PUT`, `DELETE /oauth2/register/{client_id}`)
authenticates the client (HTTP Basic/confidential auth) and works only for
repository-backed clients. CIMD clients are ephemeral and never listed or
mutated by DCR management. `client_id` cannot be changed; namespace guard
applies to every generated/accepted ID.

**Resource binding is not a DCR field.** Clients remain generic OAuth clients;
sending `resource` on authorize/PAR/device/token/refresh opts into
resource-bound mode for that transaction (or none stays legacy).

### Client ID Metadata Documents (CIMD) — opt-in

CIMD is disabled by default (`CIMD_ENABLED=false`) and advertised in discovery
only when enabled. Settings:

| Setting | Default | Meaning |
|---|---|---|
| `CIMD_ENABLED` | `false` | Master switch; gates discovery advertisement |
| `CIMD_MODE` | `allowlist` | `allowlist` or explicit `open` |
| `CIMD_ALLOWED_HOSTS` | `[]` | Exact host or `*.suffix` (does not match apex) |
| `CIMD_ALLOW_LOOPBACK` | `false` | Non-production dev only; rejected in production |
| `CIMD_CONNECT_TIMEOUT_SECONDS` | `3` | Connect/TLS budget |
| `CIMD_TOTAL_TIMEOUT_SECONDS` | `5` | Whole fetch including body |
| `CIMD_MAX_RESPONSE_BYTES` | `5120` | Streamed 5 KiB cap |
| `CIMD_CACHE_DEFAULT_TTL` | `300` | Cache TTL when no explicit cache lifetime |
| `CIMD_CACHE_MIN_TTL` / `CIMD_CACHE_MAX_TTL` | `60` / `3600` | TTL clamp |
| `CIMD_CACHE_STALE_IF_ERROR_SECONDS` | `86400` | Stale-if-error grace on transient failure |
| `CIMD_DEFAULT_ALLOWED_SCOPES` | `openid profile email read` | Cap when document omits `scope` |
| `CIMD_PROTECTED_IDENTIFIERS` | `[]` | Extra identifiers `client_id` must not equal |

**Resolution precedence** (single resolver for protocol paths and OIDC
`/userinfo`): persisted client by exact ID → first-party configured client →
CIMD (when enabled and URL-shaped) → unknown. Before any branch, the resolver
rejects as unknown any exact `client_id` equal to an active or tombstoned
Resource Server URI or a protected identifier; **no outbound fetch** happens for
such an ID.

**Client ID URL rules:** lowercase `https://` only; non-empty DNS host or
global-IP literal (punycode only); optional port; non-root path required; no
`.`/`..` segments (including percent-encoded); no query, fragment or userinfo;
≤ 2048 chars; reject IDs equal to the issuer/protected identifiers/reserved
resource URIs. Exact raw-string comparison everywhere; no normalization of
`client_id`.

**Fetch/SSRF (always enforced, never relaxed for self-hosted):** GET the exact
URL with `Accept: application/json`, `Accept-Encoding: identity`, no cookies/
auth/user headers, `trust_env=False`; no redirects (3xx terminal); TLS verify
(TLS ≥ 1.2); resolve DNS once and reject non-global-unicast RFC 6890 addresses;
pin the connection to the validated IP with SNI/hostname verification; enforce
the timeout and response-size caps above. CIMD disabled performs zero outbound
fetch.

**Document validation:** strict JSON; `client_id` exact match; `client_name`
required non-empty ≤ 128 chars, no control chars; `redirect_uris` required
array (HTTPS or loopback HTTP, exact, no wildcard/fragment/userinfo, max 10,
≤ 2048 each); `grant_types` ∩ `{authorization_code, refresh_token}` non-empty;
`response_types` ∩ `{code}` non-empty; reject `client_secret*` keys or
shared-secret auth methods; auth method defaults to `none` when unspecified
(never RFC 7591 `client_secret_basic`); v1 supports `none` and optional
`private_key_jwt` with inline single RSA `jwks` only (never fetches `jwks_uri`);
`scope` is an upper bound only; reject invalid `jwks`/private key material;
ignore `software_statement` as trust; informative URIs HTTPS/loopback only; never
forward CIMD `logo_uri` to the frontend (`client_logo_uri=None`), render links
escaped with `rel="noopener noreferrer"`.

**Redirect matching:** exact string match plus the RFC 8252 §7.3 loopback port
exception only for loopback IP literals (`127.0.0.1`, `[::1]`, `localhost`),
keeping scheme/host/path/query exact; never equate different loopback hosts.

**Caching:** cache only validated 200 documents keyed by exact `client_id`;
respect `Cache-Control` (`no-store`, `no-cache` conditional revalidation with
ETag/Last-Modified), clamp TTL to `[60, 3600]` (default 300); single-flight per
`client_id`; per-host backoff; no negative caching. Security-relevant changes
(`redirect_uris`, auth method, keys) require fresh consent and audit (existing
bound consent no longer covers the changed client identity → live introspection
`active:false`, refresh revoked); `client_id` mismatch revokes outstanding
refresh tokens for that client. Transient revalidation failure serves stale
within the grace window and never revokes tokens; terminal failure deletes the
cache entry.

**Wire failures:**

- Authorization: terminal → non-redirect JSON `400 invalid_client` (never
  redirect, no SSRF detail leak); transient → HTTP `503
  temporarily_unavailable` JSON.
- Token/PAR/refresh: terminal → `invalid_client`; transient → HTTP `503` with
  `Cache-Control: no-store`; do not consume a code or refresh token on metadata
  failure.
- Unknown/non-URL client when CIMD is disabled → existing invalid-client
  behavior with no outbound fetch.

**Consent/display:** show `client_id` hostname and redirect URI hostname
prominently; warn on unknown domains/localhost-only redirects; metadata display
is untrusted; allowlist policy rejection is terminal and audited. CIMD clients
are ephemeral: resolved/cached in memory, never persisted in the OAuth2 client
repository, and never listed/mutated by admin or RFC 7592 CRUD.

### DCR vs CIMD for MCP clients

- **Run A (CIMD disabled → DCR fallback):** discovery does not advertise CIMD;
  clients register a public `none` client at `/oauth2/register` and reuse it.
- **Run B (CIMD enabled → actual CIMD):** discovery advertises
  `client_id_metadata_document_supported: true`; clients that support CIMD send
  their metadata document URL as `client_id` and skip registration. DCR remains
  available as fallback while CIMD is enabled.
- Both modes use the same opt-in `resource` binding, PKCE S256, consent,
  token/refresh/introspection semantics and symmetric namespace guard.

---

## Conformance

| Aspect | Status |
|--------|--------|
| RFC 7591 registration | **Conformant**, with stricter public-only hardening (omitted auth method → `none`; explicit confidential/shared-secret rejected; no secret returned) |
| RFC 7592 management | Repository clients only; CIMD clients not mutable; `client_id` immutable; namespace guard on every ID |
| PKCE / consent | Public DCR clients require PKCE S256 and consent; PKCE S256 is mandatory for all authorization-code clients |
| Rate limit / size / audit | Per-IP 10/minute; `DCR_MAX_REQUEST_BYTES` request cap (413); all attempts audited without secrets |
| CIMD opt-in | `CIMD_ENABLED` gates discovery flag; allowlist/open mode; loopback dev-only; default disabled with zero outbound fetch |
| CIMD URL / SSRF | Strict HTTPS URL rules; DNS pinning/global-unicast check; no redirects/cookies/auth headers; TLS ≥ 1.2; timeouts and 5 KiB cap always enforced |
| CIMD document/redirect/cache | Strict validation, exact redirect matching plus loopback port exception, validated-only cache with ETag/TTL clamp/stale-if-error/terminal-vs-transient failures |
| Namespace safety | Exact `client_id` collision with active/tombstoned resource URI or protected identifier rejected before fetch; client ID never normalized |

---

## Endpoints

| Method | Path | Role |
|---|---|---|
| POST | `/oauth2/register` | RFC 7591 public client registration |
| GET | `/oauth2/register/{client_id}` | RFC 7592 read registration (repository clients) |
| PUT | `/oauth2/register/{client_id}` | RFC 7592 update (cannot change `client_id`) |
| DELETE | `/oauth2/register/{client_id}` | RFC 7592 delete registration |

CIMD has no registration endpoint: the client's metadata document URL is its
`client_id`, resolved through AuthGlow's opt-in CIMD resolver.

---

> **Custom vs standard**: DCR remains conformant RFC 7591/7592 but is hardened
> to public clients only for anonymous registration (a breaking change for
> clients requesting shared-secret auth methods via DCR). CIMD is opt-in,
> ephemeral, strictly SSRF-safe and never persisted; for self-hosted homelab
> MCP servers expose the metadata document over HTTPS (localhost-only
> `CIMD_ALLOW_LOOPBACK` in dev) and allowlist its exact host.
