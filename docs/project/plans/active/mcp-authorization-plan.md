---
type: plan
status: ready
ids: MCP-AUTH-NNN
---

# AuthGlow as MCP Authorization Server — Implementation Specification

> **Status**: implementation-ready specification, no production code written.
> **Destination**: AuthGlow acts as the OAuth 2.1 / OIDC authorization server for external MCP servers following the **MCP Authorization specification 2026-07-28**.
> **Decision record**: wayfinder map [#127](https://github.com/davideconsonni/authglow/issues/127) and resolved tickets [#128](https://github.com/davideconsonni/authglow/issues/128) · [#129](https://github.com/davideconsonni/authglow/issues/129) · [#130](https://github.com/davideconsonni/authglow/issues/130) · [#131](https://github.com/davideconsonni/authglow/issues/131) · [#132](https://github.com/davideconsonni/authglow/issues/132) · [#133](https://github.com/davideconsonni/authglow/issues/133) · [#134](https://github.com/davideconsonni/authglow/issues/134) · [#135](https://github.com/davideconsonni/authglow/issues/135) · [#137](https://github.com/davideconsonni/authglow/issues/137).
> **Repository map**: see [ARCHITECTURE.md](../../../../ARCHITECTURE.md) for where backend/frontend modules live.

Normative keywords **MUST**, **MUST NOT**, **SHOULD**, **MAY** follow RFC 2119.

---

## 1. Goals and non-goals

### 1.1 Goals

- AuthGlow issues **resource-bound** access tokens for external MCP servers: `aud` is the MCP server's canonical resource URI, not the OAuth `client_id`.
- Support the MCP 2026-07-28 authorization profile: OAuth 2.1, mandatory PKCE S256, RFC 8707 `resource` in authorization/PAR/token/refresh, OIDC Discovery and RFC 8414 metadata, public DCR and opt-in CIMD, consent, refresh rotation, audience validation, introspection for resource servers.
- Add **Resource Server** as a first-class admin entity (UI + REST + RBAC + audit).
- Deliver a runnable FastMCP example and product guide, validated with MCP Inspector and **OpenCode** as the real MCP client.

### 1.2 Non-goals / out of scope

- AuthGlow as an MCP server or exposing admin tools over MCP.
- An MCP server SDK, template product, or bundled server.
- Binding AuthGlow API keys to a Resource Server for MCP machine-to-machine access.
- Enterprise features (SCIM, multi-region scale, managed SLA).
- Making PAR or DPoP mandatory in the MCP flow (both remain supported optional AuthGlow capabilities; DPoP `cnf` continues to be honoured when used).
- Changing AuthGlow's first-party internal clients (dashboard) away from their internal audience profile.

---

## 2. Domain model and invariants

### 2.1 `ResourceServer` (new first-class entity)

| Field | Type / constraints | Notes |
|---|---|---|
| `resource_server_id` | UUID string, immutable | Internal id for admin, consent, grants, audit. Never the token audience. |
| `name` | string, 1–200 chars | Admin and consent display name. |
| `description` | optional string, ≤ 500 chars | Admin and consent description. |
| `resource_uri` | string, required, immutable, unique, ≤ 2048 chars | Canonical RFC 8707/9728 resource identifier and **sole access-token `aud`**. Never reusable after creation. |
| `kind` | `mcp_server` \| `api`, default `api` (UI default `mcp_server` when creating from the MCP entry point) | Drives default client policy and consent copy; token semantics identical. |
| `client_access_policy` | `restricted` \| `any_client` \| `disabled` | Governs user-delegated flows only. Defaults: **MCP → `any_client`**, **API → `restricted`**. `client_credentials` is always explicit-grant only. |
| `allowed_scopes` | ordered list of `ResourceServerScope` (may be empty) | Scope definitions displayed in consent. |
| `introspection_client_id` | optional FK to an active confidential `OAuth2Client`, one-to-one | Enables RFC 7662 introspection for this resource's tokens. `None` = JWKS-only, introspection disabled for the resource. |
| `logo_uri`, `documentation_uri`, `policy_uri`, `tos_uri` | optional absolute URI, ≤ 2048 chars | Admin-configured consent display metadata; `logo_uri` is admin-trusted only. |
| `access_token_lifetime` | optional integer seconds, `300 <= value <= 86400` | When set, overrides client/default lifetime for resource-bound tokens. |
| `is_active` | bool, default `true` | Disabling blocks new authorizations, token/refresh and introspection; existing offline JWTs expire naturally. |
| `created_at`, `updated_at` | UTC datetimes | Use `utcnow()`. |
| `created_by`, `updated_by` | optional admin user id | Audit attribution. |

### 2.2 `ResourceServerScope`

- `name` (required, unique within the Resource Server, valid OAuth scope token per `core/scopes.py`; examples `mcp:tools`, `tools:read`, `files:read`).
- `display_name` (optional, ≤ 100 chars) and `description` (required, ≤ 500 chars) used in consent.
- **MUST NOT** allow OIDC standard scopes (`openid`, `profile`, `email`, `phone`, `address`, `offline_access`) or reserved `admin`.
- Removing a scope affects future issuance and live policy checks; it does not rewrite existing tokens.

### 2.3 `ResourceServerClientGrant`

- `grant_id` (UUID), `resource_server_id`, `client_id`, `scopes` (non-empty subset of the Resource Server scopes), `allow_user_delegation` (default `true`), `allow_client_credentials` (default `false`), timestamps and `created_by`.
- Unique `(resource_server_id, client_id)`. At least one flow flag must be true; deleting the grant revokes access.
- Grant scopes cannot widen the Resource Server scope list (intersection validated on write and use).
- An explicit grant **narrows** `any_client` policy: when a grant exists for a client, its scopes/flags govern that client.
- Removing a grant blocks refresh/new authorization and makes introspection return `active: false`; already-issued offline JWTs remain valid until `exp` (documented).

### 2.4 Consent storage

- `OAuth2Consent` gains `resource_server_id` (nullable for first-party/internal) and `resource_uri` (canonical snapshot for display/audit).
- Resource-bound consent is keyed by **(user, client, resource_server_id)** with granted scopes. Consent for one resource never covers another.
- Requesting new scopes re-prompts for the delta; requesting fewer scopes does not re-prompt; denying stores nothing.
- `prompt=none` returns `consent_required` when resource-scoped consent is missing.

### 2.5 Persisted flow entities and storage

Add resource binding (`resource_server_id`, canonical `resource_uri`; lists only if multi-resource is ever added — v1 rejects multiple distinct resources) to:

- `PushedAuthorizationRequest`
- `AuthorizationCode`
- `OAuth2AuthorizationRequest` / SPA authorize context
- consent session and `MFASession`
- `DeviceAuthorization`
- `RefreshToken` / `RefreshTokenFamily` (rotation preserves the binding)

Repository contracts gain the fields for both file and Postgres implementations. Postgres migration **`0014`** adds:

- `resource_servers`, `resource_server_scopes`, `resource_server_client_grants` tables.
- Nullable resource columns + indexes/FKs on consents, authorization codes, pushed authorization requests, device authorizations, refresh tokens, MFA/consent sessions; update consent uniqueness to include resource.
- Widen `client_id` columns for CIMD URL client IDs (see §2.8) and hash file-repository path keys that currently use raw `client_id` as filename.

### 2.6 Canonical resource URI (normative)

Registered and requested `resource` values MUST pass:

1. Absolute URI with authority (`scheme://host[:port][/path]`); reject relative/opaque/missing-host forms.
2. Scheme **`https` only**; `http` allowed only for loopback hosts (`localhost`, `127.0.0.1`, `::1`) under an explicit non-production dev setting and never in production. Reject other schemes (`api:`, `urn:`, etc.).
3. No userinfo, no fragment, no query in v1; length ≤ 2048; reject raw Unicode hosts (punycode only), backslashes, control characters, leading/trailing whitespace (do not trim).
4. Lowercase scheme and host; remove default port (`:443` for https, `:80` for http); keep non-default ports.
5. Path: uppercase percent-encoding hex, decode unreserved percent-encoded characters, reject malformed `%` and encoded `/`/NUL, remove dot-segments, preserve empty segments and trailing slash on non-root paths.
6. Root path: normalize `https://host/` → `https://host` (host-only form without trailing slash). Do not Unicode-normalize or case-fold path.
7. Canonicalize at registration/update and at every incoming `resource` parameter before lookup/compare; store only the canonical form; token `aud` and consent/audit snapshots use the canonical form.
8. Exact canonical match for Resource Server lookup. Canonicalize and dedupe multiple `resource` values; **more than one distinct canonical value → `invalid_target`** in v1. Per RFC 8707 §3, do not issue multi-audience bearer tokens.

Canonicalization test vectors (normative):

| Input | Canonical |
|---|---|
| `HTTPS://MCP.Example.COM/MCP` | `https://mcp.example.com/MCP` |
| `https://mcp.example.com:443/mcp` | `https://mcp.example.com/mcp` |
| `https://mcp.example.com/` | `https://mcp.example.com` |
| `https://mcp.example.com:8443` | `https://mcp.example.com:8443` |
| `https://mcp.example.com/a/../b` | `https://mcp.example.com/b` |
| `https://mcp.example.com/%7Euser` | `https://mcp.example.com/~user` |
| `https://mcp.example.com/a%2fb` | `https://mcp.example.com/a%2Fb` |
| `https://mcp.example.com/a//b` | `https://mcp.example.com/a//b` |
| `mcp.example.com`, fragments, queries, userinfo, non-loopback `http://` | invalid |

### 2.7 Effective authorization algorithm (normative)

For a request from `client` to `resource_server` with requested scopes:

1. Resolve `resource_server` from canonical `resource`. Missing/invalid/unknown/inactive → `invalid_target`.
2. Flow policy:
   - user-delegated (`authorization_code`, `device_code`, `refresh`): `client_access_policy != "disabled"`.
   - machine (`client_credentials`): explicit grant with `allow_client_credentials=true`; `any_client` never grants M2M.
3. Resolve allowed scopes:
   - explicit grant exists → require the relevant flow flag; allowed = `grant.scopes ∩ resource.allowed_scopes`.
   - no grant + user-delegated + `any_client` → allowed = `resource.allowed_scopes` (no `OAuth2Client.allowed_scopes` ceiling for resource scopes; DCR default `read` must not block MCP scopes).
   - otherwise deny with `invalid_target` (client not allowed on resource).
4. Requested resource scopes outside `allowed` → `invalid_scope` (never silently drop).
5. OIDC control scopes (`openid`, `profile`, `email`, `phone`, `address`, `offline_access`) are processed separately; they are not emitted in resource-bound access-token `scope`.
6. User-delegated flows always require user consent unless the client is explicitly exempt (first-party/internal); `any_client` never bypasses consent.

### 2.8 Dynamic clients and storage

- CIMD clients are **ephemeral**: resolved, cached in memory, never persisted in the OAuth2 client repository. Admin/RFC 7592 CRUD never lists or mutates CIMD clients.
- File repositories MUST hash/encode `client_id` in filenames; Postgres `client_id` columns must hold URL client IDs (migration).
- DCR/admin clients remain repository-backed and admin-visible.

---

## 3. Protocol requirements

### 3.1 Discovery

- Keep OIDC Discovery at `/.well-known/openid-configuration`.
- Add **RFC 8414** `/.well-known/oauth-authorization-server` (with correct path-prefixed issuer handling) serving the same consistent `issuer`, `jwks_uri`, endpoints and capability fields.
- Both documents MUST advertise `code_challenge_methods_supported: ["S256"]` and `authorization_response_iss_parameter_supported: true`.
- Advertise `client_id_metadata_document_supported: true` **only when CIMD is enabled**; otherwise omit/false.
- Discovery `issuer` MUST exactly match the issuer used in tokens, authorization responses (`iss`, RFC 9207) and clients' configured issuer.
- `scopes_supported` MUST reflect the effective accepted OIDC scopes; resource scopes are defined per Resource Server and surfaced through Protected Resource Metadata on the MCP server (not AS discovery).

### 3.2 Authorization endpoint (SPA page + `POST /api/oauth2/authorize`)

- Accept repeated `resource` form/query values; canonicalize and enforce single distinct resource.
- For **all third-party OAuth clients** (DCR, CIMD, admin-created), `resource` is **mandatory**; missing/malformed/unknown/inactive/unauthorized → `invalid_target`. First-party internal clients are exempt.
- Validate client and `redirect_uri` before redirecting; after that, authorization errors (`invalid_target`, `invalid_scope`, etc.) use the normal OAuth redirect with `error`, `error_description`, `state` (if valid) and `iss`.
- Before redirect validation (invalid client/redirect), return the existing non-redirect JSON 400 error.
- Propagate `resource_server_id` / canonical `resource_uri` through consent, MFA, federation OAuth context and authorization-code creation.
- Frontend authorize page forwards `resource` from the request URL into the authorize form, consent payload and MFA/federation continuations.

### 3.3 PAR (optional capability, must carry resource)

- `POST /oauth2/par` accepts repeated `resource`, validates/canonicalizes at push time and persists it on the pushed request.
- Pushed-request resolution restores the resource binding into the authorize context.
- Invalid/unknown/unauthorized resource at PAR → `invalid_target` JSON error.

### 3.4 Device authorization

- Accept/validate/persist `resource` in device authorization; enforce at token polling; display the resource on the user verification page.

### 3.5 Token endpoint and grants

- `POST /oauth2/token` accepts repeated `resource` form values for all grants.
- `authorization_code`: requested resource MUST match the code binding; token `aud` = canonical resource URI; `azp` = OAuth `client_id`.
- `refresh_token`: refresh stays bound to the same resource; cannot switch resource or exceed granted scopes; rotation preserves binding; resource mismatch/missing → `invalid_target`.
- `client_credentials`: requires `resource` + explicit M2M grant; `sub=client_id`; no refresh token; `aud=resource_uri`.
- `device_code`: must match device authorization resource binding.
- Validate resource/client metadata **before** consuming authorization codes or rotating refresh tokens; invalid target/metadata failure leaves code/refresh token intact.
- Errors use RFC 6749 §5.2 flat JSON (`invalid_target`, `invalid_scope`, `invalid_client`) with `Cache-Control: no-store`.

### 3.6 Access token and ID token contracts

**Access token (resource-bound, RFC 9068):**

```json
{
  "header": {"alg": "RS256", "typ": "at+jwt", "kid": "<active-kid>"},
  "aud": "<canonical resource_uri>",
  "client_id": "<oauth client_id>",
  "azp": "<oauth client_id>",
  "scope": "<space-delimited resource scopes>",
  "sub": "<user id or client_id>",
  "iss": "<issuer>",
  "iat": 0,
  "exp": 0,
  "jti": "<unique id>"
}
```

- Header `typ` MUST be `at+jwt` (accept `application/at+jwt` on validation); signed with active RS256 key; optional `cnf` for DPoP.
- `aud` MUST be the canonical resource URI string (never `client_id` or `authglow-internal` for resource-bound tokens).
- `client_id` is authoritative client identity for ownership/revocation; `azp` retained for compatibility; both equal the OAuth client.
- `scope` contains only resource scopes actually granted (no `openid`/`offline_access` leakage); do not add unconditional `email`; PII only via explicit claim policy.
- **Lifetime**: Resource Server `access_token_lifetime` → client `access_token_lifetime` → **15-minute default** for resource-bound tokens. `expires_in` and audit reflect the resolved lifetime.
- ID tokens remain unchanged OIDC semantics (`aud=client_id`, `azp=client_id`, `typ=JWT`); resource servers reject ID tokens.
- `TokenData` adds typed `client_id` (and `grant_id` when available); reserved claims protect `client_id`/`grant_id` from override.

### 3.7 Refresh tokens

- Issued only when `offline_access` is granted; rotated on every refresh with reuse detection (existing behaviour).
- Bound to the original resource and client; refresh may narrow scopes but never resource or exceed granted scopes.
- Live checks on refresh: Resource Server active, client grant/policy still permits the flow, consent still valid when required; failures → `invalid_grant` and audit with resource context.

### 3.8 Revocation and introspection

**Revocation RFC 7009:**

- Refresh ownership by refresh token `client_id`; access-token ownership by token `client_id` (not `aud`).
- Revoking a refresh token or consent cascades to derived access tokens via stable `grant_id` blacklist where available; unknown/foreign tokens still return HTTP 200.
- Disabled Resource Server/revoked grant/consent blocks refresh and introspection (`active:false`).

**Introspection RFC 7662:**

- Caller authenticates as the Resource Server's linked confidential client (`introspection_client_id`). No linked client → introspection disabled for that resource (JWKS only).
- Active only when token is a valid access token, not expired/blacklisted, `aud` equals the resource URI, Resource Server active, and live client grant/consent policy permits.
- Response MUST include: `active`, `scope`, `client_id` (token's OAuth client, never `aud`), `token_type` (`Bearer` or `DPoP`), `exp`, `iat`, `sub`, `aud`, `iss`, `jti`, and retains `email`/`username` (explicit decision).
- Unauthorized/inactive/refresh token for RS caller → `{"active": false}` with HTTP 200. Missing/invalid caller credentials → 401.
- Audit every introspection with resource and caller context (no token value logging).

### 3.9 Dynamic Client Registration (DCR)

- Keep `POST /oauth2/register` + RFC 7592 management endpoints as transitional fallback (MCP 2026-07-28 deprecates DCR but retains it ≥12 months).
- DCR **enabled by default**, disableable by settings.
- Anonymous DCR registers **public clients only**: `token_endpoint_auth_method=none`, `require_pkce=true`, `require_consent=true`.
- Confidential clients are admin-created only (not anonymous DCR).
- Redirect URI validation: HTTPS or RFC 8252 loopback HTTP, exact matching; request size limits; conservative default allowed scopes (resource scopes are never gated by `OAuth2Client.allowed_scopes`).
- Per-IP rate limit on registration; audit every registration (client id, outcome, reason; no secrets). `client_secret` is not returned for public `none` clients.
- RFC 7592 management only for repository clients; CIMD clients are not mutable/deletable through DCR endpoints.

### 3.10 Client ID Metadata Documents (CIMD) — opt-in

**Feature gate and defaults:**

| Setting | Default | Meaning |
|---|---|---|
| `cimd_enabled` | `false` | Master switch; gates discovery advertisement |
| `cimd_mode` | `"allowlist"` | `allowlist` or explicit `open` |
| `cimd_allowed_hosts` | `[]` | Exact host or `*.suffix` (does not match apex) |
| `cimd_allow_loopback` | `false` | Non-production dev only; reject in production |
| `cimd_connect_timeout_seconds` | `3` | Connect/TLS budget |
| `cimd_total_timeout_seconds` | `5` | Whole fetch including body |
| `cimd_max_response_bytes` | `5120` | 5 KiB cap, streamed/aborted |
| `cimd_cache_default_ttl` | `300` | No explicit cache lifetime |
| `cimd_cache_min_ttl` / `max_ttl` | `60` / `3600` | TTL clamp |
| `cimd_cache_stale_if_error_seconds` | `86400` | Stale-if-error grace on transient failure |
| `cimd_default_allowed_scopes` | `"openid profile email read"` | Cap when document omits `scope` |
| `cimd_protected_identifiers` | `[]` | Additional identifiers `client_id` must not equal |

**Resolution precedence** (single resolver used by protocol paths only): persisted client by exact ID → first-party configured client → CIMD (if enabled and URL-shaped) → unknown.

**Client ID URL rules:** lowercase `https://` only, non-empty DNS host/global-IP literal (punycode only), optional port, non-root path required, no `.`/`..` segments (including percent-encoded), no query, no fragment, no userinfo, ≤2048 chars; reject IDs equal to issuer/protected identifiers. **Exact raw-string comparison** everywhere; no normalization of `client_id`.

**Fetch/SSRF (always enforced, never relaxed for self-hosted):** GET exact URL, `Accept: application/json`, `Accept-Encoding: identity`, no cookies/auth/user headers, `trust_env=False`; no redirects (3xx terminal); TLS verify (TLS ≥1.2); resolve DNS once, reject any non-global-unicast RFC 6890 address, pin connection to validated IP with SNI/hostname verification; timeout/size caps above.

**Document validation:** strict JSON; `client_id` exact match; `client_name` required non-empty ≤128 chars no control chars; `redirect_uris` required array (HTTPS or loopback HTTP, exact, no wildcard/fragment/userinfo, max 10, ≤2048 each); `grant_types` ∩ `{authorization_code, refresh_token}` non-empty; `response_types` ∩ `{code}` non-empty; reject `client_secret*` keys or shared-secret auth methods; auth method defaults to `none` when unspecified (never RFC 7591 `client_secret_basic`); v1 supports `none` and optional `private_key_jwt` with inline single RSA `jwks` only (never fetch `jwks_uri`); `scope` is upper bound only; reject invalid `jwks`/private key material; ignore `software_statement` as trust; informative URIs HTTPS/loopback only; never forward CIMD `logo_uri` to frontend (`client_logo_uri=None`), render links as escaped `rel=noopener noreferrer`.

**Redirect matching:** exact string match plus RFC 8252 §7.3 loopback port exception only for loopback IP literals (`127.0.0.1`, `[::1]`, `localhost`) keeping scheme/host/path/query exact; never equate different loopback hosts.

**Caching:** cache only validated 200 docs keyed by exact `client_id`; respect `Cache-Control` (`no-store`, `no-cache` conditional revalidation with ETag/Last-Modified), `max-age` TTL clamped to [60, 3600] (default 300); single-flight per `client_id`; per-host backoff; no negative caching. Security-relevant changes (`redirect_uris`, auth method, keys) require fresh consent and audit; `client_id` mismatch revokes outstanding refresh tokens for that client. Transient revalidation failure serves stale within grace and never revokes tokens; terminal failure deletes cache.

**Wire failures:**

- Authorization: terminal → non-redirect JSON 400 `invalid_client` (never redirect, no SSRF detail leak); transient → HTTP 503 `temporarily_unavailable` JSON.
- Token/PAR/refresh: terminal → `invalid_client`; transient → HTTP 503 with `Cache-Control: no-store`; do not consume code/refresh token on metadata failure.
- Unknown/non-URL client when CIMD disabled → existing invalid-client behaviour with no outbound fetch.

**Consent/display:** show `client_id` hostname and redirect URI hostname prominently; warn on unknown domains / localhost-only redirects; display metadata is untrusted; allowlist policy rejection is terminal and audited.

### 3.11 Scopes, PKCE, errors

- **PKCE S256 mandatory for all clients** on `authorization_code`, including confidential clients; reject non-S256/missing at authorize/PAR time (not only at token exchange).
- Resource scopes validated/unique per Resource Server; OIDC control scopes processed separately; unknown/unauthorized scopes → `invalid_scope` (no silent filtering) on resource-bound flows.
- `insufficient_scope` is a resource-server 403 `WWW-Authenticate` error; AuthGlow's AS endpoints do not emit it.
- Error envelope flat RFC 6749 §5.2 JSON; authorization redirects include `iss` per RFC 9207; never leak resource existence in generic `invalid_target` descriptions.

---

## 4. Admin, RBAC and audit

### 4.1 Admin UI — Resource Servers

- New **Resource Servers** section in Administration alongside OAuth Clients; list with name, canonical URI, kind (+ MCP badge), scopes, access policy, active state.
- Single create/edit form:
  - Name
  - Resource URI with live canonical preview; immutable after creation and never reusable
  - Kind (MCP Server / API)
  - Description
  - Client access policy (`restricted` / `any_client` / `disabled`), defaults MCP `any_client` / API `restricted`, helper text noting user consent is still required
  - Scope rows (name + display name + description)
  - Collapsible **Advanced**: consent appearance (description, admin-configured logo, policy/terms/privacy links), access token lifetime, introspection client selector
- Introspection client: select existing confidential client, or **Create dedicated client** inline (creates a 1:1 confidential client linked to this resource and shows the secret once). No linked client → documented JWKS-only mode.
- Explicit client grants managed from the Resource Server page (client, scopes, allow user delegation, allow client credentials); client detail shows read-only grants with link.
- Primary lifecycle action **Disable/Enable**; Delete allowed only with no referencing consents/grants (otherwise `409` instructing to disable). URI immutable/never reused.
- All controls meet existing accessibility/token conventions (WCAG AA, 44px targets, focus rings).

### 4.2 Admin REST API

Prefix `/api/resource-servers` (admin-gated, RBAC):

- `GET /api/resource-servers` (list/filter active/kind)
- `POST /api/resource-servers` (create)
- `GET /api/resource-servers/{id}`
- `PUT /api/resource-servers/{id}` (mutable fields; URI change → 400/409)
- `DELETE /api/resource-servers/{id}` (409 when referenced)
- `POST /api/resource-servers/{id}/disable` and `/enable` (or PATCH active)
- `GET/POST/PUT/DELETE /api/resource-servers/{id}/client-grants`
- `POST/DELETE /api/resource-servers/{id}/introspection-client` (link/unlink/create dedicated)
- Scopes can be included in create/update payload or dedicated subresource; validate names/descriptions.

### 4.3 RBAC

- New permissions **`resource_servers.read`** and **`resource_servers.manage`**, seeded into the `Authglow Administrator` role and visible in the role editor.
- Read operations accept `resource_servers.read` or `admin.read`; mutations require `resource_servers.manage` (no role bypass).
- Existing `clients.manage` does not implicitly grant resource server management.

### 4.4 Audit events

Add/update typed events and metadata (no tokens/secrets):

- Resource Server admin: created/updated/enabled/disabled/deleted, with `resource_server_id`, `resource_uri`, `name`, `kind`, `changed_fields`.
- Client grant: granted/updated/revoked with resource + client + scopes + flow flags.
- Introspection client linked/unlinked.
- Assist existing OAuth token/refresh/revoke/consent/device/client-credentials events with `resource_server_id` / `resource_uri`; introspected token `client_id`, caller, active, token type (not the token).
- Audit authorization/token/refresh/introspection denials caused by resource policy (`invalid_target`, `invalid_scope`, inactive resource, revoked grant/consent) without leaking secrets.
- CIMD resolution/fetch/policy failures and metadata changes (structured fields only, never document bodies/headers).

---

## 5. End-user consent experience

- Consent screen adds a **resource card** above the scope list:
  - Resource name
  - Host plus expandable full canonical URI
  - Description
  - Policy / terms / privacy links when configured
  - Admin-configured logo or monogram fallback (never hotlink untrusted CIMD logos)
- Scope list uses the Resource Server's scope `display_name`/`description` with generic fallback.
- Show the client identity (`client_id` hostname for CIMD / client name) and redirect URI hostname prominently; for loopback redirects show the hostname clearly.
- "Remember" copy refers to **this application and this resource**.
- Consent storage/revocation per (user, client, resource) as in §2.4; user-facing and admin Consents pages show resource name/URI and allow revocation.
- Revoking consent affects refresh/renewal immediately; offline JWT access tokens remain valid only until expiry.

---

## 6. OAuth Playground and verification surfaces

- Targeted resource-bound support in existing Playground (no full MCP client/simulator).
- Shared **Resource Server picker** (name + canonical URI, suggested scopes, plus **Custom URI** option for negative testing) used in:
  - Authorization Code (resource in authorize URL and token request)
  - PKCE (same)
  - Client Credentials (resource required for third-party clients)
  - Refresh Token (retain/display bound resource)
  - Introspection (resource context + linked confidential client)
- OIDC Discovery flow also displays RFC 8414 metadata and CIMD support flag.
- Token/response panel highlights `typ`, `aud`, `client_id`, `azp`, `scope` and adds **Verify with JWKS**: fetch `/.well-known/jwks.json`, verify RS256 signature, `iss`, `exp`, and `aud` equality with selected Resource Server; show pass/fail reasons.
- Other flows unchanged; Generic Request keeps free-form parameters. First-party dashboard client stays internal.

---

## 7. Self-hosted deployment constraints

- No non-standard relaxations: `resource_uri` HTTPS only (loopback HTTP only explicit dev mode); CIMD SSRF protections always enforced even if host is allowlisted; homelab MCP servers must be exposed over HTTPS/tunnel.
- AS endpoints/issuer HTTPS outside localhost; TLS terminates at AuthGlow/proxy as configured. Document short token lifetimes as offline-revocation bound; introspection for immediate liveness where configured.

---

## 8. Breaking change and migration

- **Single strict behaviour**: no dual-mode flag, no legacy `aud=client_id` fallback for third-party OAuth clients.
- Third-party clients MUST send `resource` on authorization, PAR, token and refresh requests. Existing tokens simply expire naturally.
- First-party internal clients (dashboard) are explicitly exempt and keep internal audience profile.
- Spec/implementation includes:
  - Migration note for existing OAuth integrations (register Resource Server, send `resource`, validate `aud`/`typ` on resource server).
  - Breaking-change entry in `CHANGELOG.md`.
  - Updates to flow docs (`authorization-code-pkce`, `par`, `refresh-token-rotation`, etc.) and product guide.

---

## 9. Deliverables

### 9.1 Runnable FastMCP example — `examples/mcp-fastmcp-authglow/`

```
examples/mcp-fastmcp-authglow/
  README.md                 # setup, AuthGlow Resource Server, DCR/CIMD, Inspector + OpenCode
  .env.example              # AUTHGLOW_ISSUER, MCP_PUBLIC_BASE_URL, MCP_AUDIENCE, MCP_SCOPES
  requirements.txt          # fastmcp==4.2.12 (pinned)
  server.py                 # FastMCP + RemoteAuthProvider + JWTVerifier
  fastapi_app.py            # optional FastAPI app.mcp(auth=...) variant
  test_token_validation.py  # token validation failure matrix
```

Verified configuration baseline:

```python
from fastmcp import FastMCP
from fastmcp.server.auth import RemoteAuthProvider
from fastmcp.server.auth.providers.jwt import JWTVerifier
from pydantic import AnyHttpUrl

verifier = JWTVerifier(
    jwks_uri=f"{ISSUER}/.well-known/jwks.json",
    issuer=ISSUER,
    audience=AUDIENCE,       # canonical resource URI = MCP_PUBLIC_BASE_URL + /mcp
    algorithm="RS256",
)
auth = RemoteAuthProvider(
    token_verifier=verifier,
    authorization_servers=[AnyHttpUrl(ISSUER)],
    base_url=AnyHttpUrl(PUBLIC_BASE),
    scopes_supported=SCOPES,
    challenge_scopes=SCOPES,
    required_scopes=SCOPES,  # scope floor here → 403 insufficient_scope
    resource_name="Example MCP server",
)
mcp = FastMCP("Example MCP server", auth=auth)
```

### 9.2 Product guide — `docs/product/guides/mcp/`

Must cover:

1. Architecture/roles (MCP client ↔ FastMCP resource server ↔ AuthGlow AS) and endpoints.
2. Prerequisites/config (`ISSUER`, reachability, scope `mcp:tools`, FastMCP version).
3. AuthGlow setup: Resource Server creation, discovery URLs, DCR public client and opt-in CIMD, exact redirect URIs.
4. Server setup: `server.py`, `JWTVerifier` + `RemoteAuthProvider`, scope enforcement placement, optional `app.mcp(auth=...)`.
5. Verification without a client (`curl` checks for discovery, PRM, 401/403 challenges, valid/invalid tokens).
6. MCP Inspector walkthrough and expected trace.
7. **OpenCode** client walkthrough (real-client acceptance gate) and expected flow.
8. Failure-case table (wrong/absent `aud`, wrong `iss`, expired, bad signature, wrong `typ`, missing scope, revoked-but-unexpired, JWKS unreachable).
9. Security notes (exact redirects, no token passthrough, HTTPS, no `offline_access` in PRM scopes, short TTL, audience mandatory).
10. Migration note (from old `aud=client_id` expectations to resource-bound audience).

---

## 10. Implementation phases and gates

- [ ] **MCP-AUTH-01 — Phase 1: Protocol and storage core**
  - ResourceServer/Scope/ClientGrant models, repositories (file + Postgres), migration `0014`, canonicalization helper, `invalid_target` error.
  - RFC 8707 `resource` through authorize/SPA/PAR/device/consent/MFA/federation/codes/refresh/token/client_credentials; strict PKCE S256; strict scopes.
  - RFC 9068 access-token claims (`typ=at+jwt`, `aud=resource_uri`, `client_id`, `azp`, resource-only scope, 15-min default + RS override); ID token unchanged; introspection/revocation ownership and response fixes; RFC 8414 + OIDC discovery metadata; DCR public-only hardening + rate limits + audit; resource audit fields.
  - **Gate**: automated protocol/security/unit/integration tests pass; resource-bound access token accepted by FastMCP `JWTVerifier`; existing first-party/internal tests unaffected.

- [ ] **MCP-AUTH-02 — Phase 2: CIMD opt-in**
  - CIMD resolver with feature flag/allowlist/open modes, URL validation, SSRF/DNS-rebinding-safe fetch, document/redirect/scope/auth-method validation, cache/stale/error semantics, discovery flag, audit; storage hardening for URL client IDs; 40+ deterministic tests with mocked transport/DNS.
  - **Gate**: CIMD test matrix passes (syntax, allowlist, SSRF, redirect, document, auth methods, cache, terminal vs transient, DCR coexistence); CIMD disabled path has zero outbound fetch.

- [ ] **MCP-AUTH-03 — Phase 3: Admin UI and consent UI**
  - Resource Servers admin section/form/grants/lifecycle/introspection client; RBAC permissions + role editor; audit log visibility.
  - Consent resource card, scope descriptions, client/redirect/loopback display, per-(user, client, resource) consent memory, Consents user/admin surfaces, revocation.
  - Playground resource picker/custom URI in target flows, Introspection context, OIDC Discovery RFC 8414/CIMD flag, token claim highlights + Verify with JWKS.
  - **Gate**: frontend unit tests + admin/consent/Playground manual verification; accessibility checks pass.

- [ ] **MCP-AUTH-04 — Phase 4: Example, guide, acceptance**
  - `examples/mcp-fastmcp-authglow/`, `docs/product/guides/mcp/`, flow docs updates, migration/changelog notes.
  - **Gate**: full acceptance evidence using FastMCP sample + MCP Inspector + **OpenCode**; automated CI green; spec invariants §11 verified; map/destination closed.

---

## 11. Acceptance criteria and test matrix

### 11.1 Normative invariants (acceptance)

1. `ResourceServer.resource_uri` is absolute HTTPS (loopback HTTP only explicit dev mode), canonical per §2.6, unique, immutable, never reused; every resource-bound access token has `aud` exactly equal to it.
2. No resource-bound access token has `aud=client_id` or `aud=authglow-internal`; `client_id` claim present and equals requesting client; `azp` equals client id.
3. Access-token header has `typ=at+jwt` (RS256, active `kid`); ID token remains `typ=JWT`, `aud=client_id`, `azp=client_id`; resource server rejects ID tokens.
4. `resource` mandatory for all third-party clients across authorize, PAR, device, consent, MFA, federation, code, refresh, token; missing/multiple/invalid/inactive/unauthorized → `invalid_target`; first-party internal exempt.
5. Scopes are unique per Resource Server, valid tokens, exclude OIDC standard scopes/`offline_access`/`admin`; effective scopes = RS allowed ∩ grant/policy ∩ consent; `OAuth2Client.allowed_scopes` does not gate resource scopes; unknown/unauthorized → `invalid_scope`.
6. PKCE S256 mandatory for all clients; non-S256 rejected at authorize/PAR; `client_credentials` requires resource + explicit grant, no refresh token, `sub=client_id`.
7. `any_client` still requires user consent; `restricted` requires explicit grant; `disabled` denies all new auth; explicit grant narrows `any_client`.
8. Consent stored/checked per (user, client, resource) with granted scopes; consent screen shows resource name/URI/description/policy links/scope descriptions + client/redirect host display; consent for one resource never covers another; `prompt=none` returns `consent_required` when missing.
9. Introspection requires linked confidential client; active only for matching `aud` and live policy; response includes `active`, `scope`, `client_id` (token client), `token_type` (`Bearer`/`DPoP`), `exp`, `iat`, `sub`, `aud`, `iss`, `jti`, `email`/`username` retained; inactive/unauthorized → `{"active":false}` 200.
10. Revocation ownership uses token `client_id` (not `aud`); unknown/foreign returns 200; refresh revoke cascades via `grant_id`; disabled resource/revoked consent/grant blocks refresh; offline JWTs bounded by 15-min default/RS TTL.
11. Audit captures Resource Server/grant/CIMD/token/refresh/revocation/introspection/consent events with resource context and denial reasons; no tokens/secrets.
12. JWKS public and serves active+verifying keys; discovery issuer matches `iss`; RFC 8414 and OIDC discovery consistent; `client_id_metadata_document_supported` only when CIMD enabled.
13. DCR anonymous registrations are public-only `none` + PKCE + consent, rate-limited/audited; CIMD opt-in protections and error semantics per §3.10; no outbound fetch when CIMD disabled.
14. Existing first-party/internal flows and ID-token OIDC behaviour pass existing tests; first-party dashboard remains internal audience.

### 11.2 Automated CI tests (release gate)

- Backend unit/integration: resource canonicalization vectors (§2.6), RFC 8707 pipeline across all endpoints/grants, strict scopes/PKCE, token claims/audience/typ/lifetime, introspection/revocation/live policy, consent per resource, DCR hardening, RBAC/admin/audit, migration/repository contracts for file + Postgres.
- CIMD suite with mocked DNS/HTTP: URL syntax, allowlist/open/loopback policy, SSRF/DNS-rebinding/redirect/size/timeout/content-type, document/auth validation, redirect loopback matching, cache/TTL/stale/terminal/transient, metadata-change consent, DCR coexistence.
- Discovery contract tests: OIDC + RFC 8414 equality and CIMD flag; JWKS contract against FastMCP `JWTVerifier` (valid token accepted; wrong/absent `aud`, wrong `iss`, expired, wrong `typ`, bad signature, missing scope failure cases).
- Frontend tests: authorize param forwarding, consent resource card/scope descriptions, admin Resource Servers form/grants/introspection link, RBAC, Playground resource picker/custom URI/Verify with JWKS/OIDC RFC 8414 display.
- Sample FastMCP validation tests (RSA test key + local JWKS) for token validation matrix.

### 11.3 Manual/scripted end-to-end acceptance (evidence required)

Using `examples/mcp-fastmcp-authglow/` + MCP Inspector + **OpenCode**:

1. Start AuthGlow, create Resource Server (`kind=mcp_server`, canonical URI `http://localhost:<port>/mcp` in dev or HTTPS), scopes `mcp:tools`.
2. Discovery checks: OIDC + RFC 8414, `jwks_uri`, PKCE S256, issuer.
3. DCR public client registration (and opt-in CIMD if enabled) → authorize → consent resource card → code + PKCE → token with `aud=resource URI`, `typ=at+jwt`.
4. MCP Inspector and OpenCode connect to FastMCP server; tools/list succeeds; missing scope yields 403 `insufficient_scope`; wrong audience/expired/bad signature rejected (401).
5. Refresh rotation keeps resource binding; revocation/disable behavior verified; introspection via linked confidential client returns expected claims; Playground Verify with JWKS passes/fails as expected.
6. Record commands, screenshots/trace excerpts, and results in PR/issue evidence.

### 11.4 Compatibility matrix

| Client | Role in acceptance |
|---|---|
| FastMCP 4.2.12 sample server | Required sample/contract verification |
| MCP Inspector | Required interactive verification |
| OpenCode | Required real MCP client gate |
| Other MCP clients (Claude Code, Claude Desktop, VS Code, Cursor, …) | Documented as not verified in this acceptance matrix |

---

## 12. Decision completeness

All wayfinder map decisions are resolved; no open product/technical decisions remain for implementation planning. Any change to scope or normative rules requires reopening the map ticket.
