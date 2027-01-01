---
type: plan
status: done
ids: MCP-AUTH-NNN
---

# AuthGlow as MCP Authorization Server — Implementation Specification

> **Status**: implemented and acceptance-verified — all §13 decisions resolved, all four `MCP-AUTH-*` phases complete; evidence in [`docs/product/guides/mcp/acceptance-evidence.md`](../../../../docs/product/guides/mcp/acceptance-evidence.md).
> **Destination**: AuthGlow acts as the OAuth 2.1 / OIDC authorization server for external MCP servers following the **MCP Authorization specification 2026-07-28**.
> **Decision record**: wayfinder map [#127](https://github.com/davideconsonni/authglow/issues/127) and resolved tickets [#128](https://github.com/davideconsonni/authglow/issues/128) · [#129](https://github.com/davideconsonni/authglow/issues/129) · [#130](https://github.com/davideconsonni/authglow/issues/130) · [#131](https://github.com/davideconsonni/authglow/issues/131) · [#132](https://github.com/davideconsonni/authglow/issues/132) · [#133](https://github.com/davideconsonni/authglow/issues/133) · [#134](https://github.com/davideconsonni/authglow/issues/134) · [#135](https://github.com/davideconsonni/authglow/issues/135) · [#137](https://github.com/davideconsonni/authglow/issues/137).
> **Repository map**: see [ARCHITECTURE.md](../../../../ARCHITECTURE.md) for where backend/frontend modules live.

Normative keywords **MUST**, **MUST NOT**, **SHOULD**, **MAY** follow RFC 2119.

---

## 1. Goals and non-goals

### 1.1 Goals

- AuthGlow issues **resource-bound** access tokens for external MCP servers: `aud` is the MCP server's canonical resource URI, not the OAuth `client_id`. Resource binding is **opt-in**, activated by the presence of `resource` (or a persisted binding on code/device/refresh); flows without `resource` keep existing behavior.
- Support the MCP 2026-07-28 authorization profile **for resource-bound requests**: OAuth 2.1, mandatory PKCE S256, RFC 8707 `resource` in authorization/PAR/token/refresh, OIDC Discovery and RFC 8414 metadata, public DCR and opt-in CIMD, consent, refresh rotation, audience validation, introspection for resource servers.
- Add **Resource Server** as a first-class admin entity (UI + REST + RBAC + audit).
- Preserve existing non-MCP OIDC login and `/oauth2/userinfo`, existing M2M `client_credentials` (external use), existing refresh tokens and existing repository clients, except for the explicit breaking hardening listed in §8.
- Deliver a runnable FastMCP example and product guide, validated with MCP Inspector and **OpenCode** as the real MCP client.

### 1.2 Non-goals / out of scope

- AuthGlow as an MCP server or exposing admin tools over MCP.
- An MCP server SDK, template product, or bundled server.
- Binding AuthGlow API keys to a Resource Server for MCP machine-to-machine access.
- Enterprise features (SCIM, multi-region scale, managed SLA).
- Making PAR or DPoP mandatory in the MCP flow. PAR remains an optional AuthGlow capability. Legacy DPoP remains supported for non-resource-bound flows; resource-bound (MCP) tokens are **Bearer-only in v1 and never carry `cnf`** (resolved decision §13.7).
- Making `resource` mandatory for all third-party clients: resource binding is not a global mode switch.
- Changing AuthGlow's first-party internal clients (dashboard) away from their internal audience profile.
- Changing `/api/*` authentication beyond keeping `client_credentials` tokens out of the internal API gate (see §3.5/§3.6). The broader internal API audience/type boundary is already handled outside this plan.

---

## 2. Domain model and invariants

### 2.1 `ResourceServer` (new first-class entity)

| Field | Type / constraints | Notes |
|---|---|---|
| `resource_server_id` | UUID string, immutable | Internal id for admin, consent, grants, audit. Never the token audience. |
| `name` | string, 1–200 chars | Admin and consent display name. |
| `description` | optional string, ≤ 500 chars | Admin and consent description. |
| `resource_uri` | string, required, immutable, unique, ≤ 2048 chars | Canonical RFC 8707/9728 resource identifier and **sole access-token `aud`**. Never reusable after creation: creation inserts a permanent registry row and deletion leaves a tombstone (§2.6, §13.6). |
| `kind` | `mcp_server` \| `api`, default `api` (UI default `mcp_server` when creating from the MCP entry point) | Drives default client policy and consent copy; token semantics identical. |
| `client_access_policy` | `restricted` \| `any_client` \| `disabled` | Governs **user-delegated flows only** (`authorization_code`, `device_code`, user-delegated `refresh`). Defaults: **MCP → `any_client`**, **API → `restricted`**. `client_credentials` is governed solely by an active explicit grant with `allow_client_credentials=true`: `disabled` blocks user-delegated authorization/refresh/introspection but does not disable the Resource Server and does not block a valid M2M grant; `is_active=false` blocks all flows including `client_credentials`. `any_client` never grants M2M. |
| `allowed_scopes` | ordered list of `ResourceServerScope` (may be empty) | Scope definitions displayed in consent. |
| `introspection_client_id` | optional FK to an active confidential `OAuth2Client`, one-to-one | Enables RFC 7662 introspection for this resource's tokens. `None` = JWKS-only, introspection disabled for the resource. |
| `logo_uri`, `documentation_uri`, `policy_uri`, `tos_uri` | optional absolute URI, ≤ 2048 chars | Admin-configured consent display metadata; `logo_uri` is admin-trusted only. |
| `access_token_lifetime` | optional integer seconds, `300 <= value <= 86400` | When set, overrides client/default lifetime for resource-bound tokens. |
| `is_active` | bool, default `true` | Disabling blocks all flows (new authorizations, token/refresh including bound `client_credentials`) and makes bound introspection return `active:false`; existing offline JWTs expire naturally (bounded by the default 15-minute lifetime, §13.1). |
| `created_at`, `updated_at` | UTC datetimes | Use `utcnow()`. |
| `created_by`, `updated_by` | optional admin user id | Audit attribution. |

### 2.2 `ResourceServerScope`

- `name` (required, unique within the Resource Server, valid OAuth scope token per `core/scopes.py`; examples `mcp:tools`, `tools:read`, `files:read`).
- `display_name` (optional, ≤ 100 chars) and `description` (required, ≤ 500 chars) used in consent.
- **MUST NOT** allow OIDC standard scopes (`openid`, `profile`, `email`, `phone`, `address`, `offline_access`) or reserved `admin`.
- Removing a scope affects future issuance and live policy checks; it does not rewrite existing tokens. Existing bound tokens containing the removed scope become introspection-inactive (`active:false`) and refresh is rejected with `invalid_grant`; offline verifiers accept such JWTs only until `exp` (§3.8, §13.9).

### 2.3 `ResourceServerClientGrant`

- `grant_id` (UUID), `resource_server_id`, `client_id`, `scopes` (non-empty subset of the Resource Server scopes), `allow_user_delegation` (default `true`), `allow_client_credentials` (default `false`), `status` (`active` | `revoked`, default `active`), `revoked_at`, `revoked_by`, optional `revoked_reason`, timestamps and `created_by`.
- Unique `(resource_server_id, client_id)` across active **and revoked** rows (one row per pair). An active grant must have at least one flow flag true.
- **Revocation is a soft-delete tombstone:** revoking (the admin `DELETE` action) transitions an active grant to `status=revoked`, preserving its historical scopes/flags and recording `revoked_at`/`revoked_by`; the row is never physically deleted while the Resource Server exists and keeps the unique `(resource, client)` slot. A revoked row is **not a grant**: it blocks all bound flows for that client/resource (`authorization_code`, `device_code`, `refresh`, `client_credentials`) and MUST NOT fall back to `any_client` (§2.7, §3.8, §13.13).
- **Re-granting is an explicit administrative action:** `POST`/`PUT` of a grant by an admin re-grants an existing revoked row (`status=active`, fresh scopes/flags, clears revocation fields, audits grant/regrant); it never happens automatically during an authorization request. A grant row that was never created is distinct from a revoked tombstone.
- Grant scopes cannot widen the Resource Server scope list (intersection validated on write and use).
- An active explicit grant **narrows** `any_client` policy: when an active grant exists for a client, its scopes/flags govern that client. If no grant row exists at all (never granted) and the flow is user-delegated, `any_client` allows the Resource Server scopes; if a revoked tombstone exists, the client is denied regardless of `any_client`.
- Revoking or narrowing a grant blocks refresh/new authorization; narrowing an active grant's scopes or flow flags also makes existing bound tokens that are no longer permitted introspection-inactive (`active:false`) and blocks refresh; already-issued offline JWTs remain valid until `exp` (documented, §3.8, §13.9). Historical revoked grant tombstones do not block deletion of the Resource Server itself (whose URI is permanently tombstoned) and are removed with it while audit records remain.

### 2.4 Consent storage

- `OAuth2Consent` gains `resource_server_id` (nullable for first-party/internal/legacy) and `resource_uri` (canonical snapshot for display/audit).
- Resource-bound consent is keyed by **(user, client, resource_server_id)** with granted scopes. Consent for one resource never covers another or a legacy flow.
- Legacy consent (flows without `resource`) remains keyed as today and continues to work unchanged.
- Requesting new scopes for the same bound resource re-prompts for the delta; requesting fewer scopes does not re-prompt; denying stores nothing. Reducing or revoking stored consent has the live-policy effects defined in §3.8 (bound introspection `active:false` when any token scope is no longer covered; refresh rejected with `invalid_grant`; offline JWT valid only until `exp`).
- `prompt=none` returns `consent_required` when the required resource-scoped consent is missing.

### 2.5 Persisted flow entities and storage

Add nullable resource binding (`resource_server_id`, canonical `resource_uri`; lists only if multi-resource is ever added — v1 rejects multiple distinct resources) to:

- `PushedAuthorizationRequest`
- `AuthorizationCode`
- `OAuth2AuthorizationRequest` / SPA authorize context
- consent session and `MFASession`
- `DeviceAuthorization`
- `RefreshToken` / `RefreshTokenFamily` (rotation preserves the binding)

`NULL` binding means legacy mode. No backfill of existing rows. Legacy flows leave the binding `NULL`; bound flows persist it on every entity in the chain. A persisted binding is immutable: the token endpoint cannot switch legacy → bound or bound → another resource. No token `grant_id` is introduced in v1 (resolved decision §13.2): revocation stops refresh and live introspection, while already-issued access tokens remain valid until `exp` for signature-only verifiers (documented).

Repository contracts gain the fields for both file and Postgres implementations. Postgres migration **`0014`** adds:

- `resource_servers`, `resource_server_scopes`, `resource_server_client_grants` tables (the grant table includes `status`, `revoked_at`, `revoked_by`, optional `revoked_reason`; unique `(resource_server_id, client_id)` covers revoked tombstones).
- `resource_uris` permanent URI registry/tombstone table (primary key `canonical_uri`, state `active|tombstoned`, `resource_server_id` historical reference with no restrictive FK, timestamps and tombstone actor). Rows are inserted on Resource Server creation in the same transaction and are **never deleted**, including when the Resource Server is deleted (see §2.6). The file repository mirrors this registry as permanent files with the same never-delete semantics.
- Nullable resource columns + indexes/FKs on consents, authorization codes, pushed authorization requests, device authorizations, refresh tokens, MFA/consent sessions; update consent uniqueness to include resource.
- Widen `client_id` columns for CIMD URL client IDs (see §2.8) and hash file-repository path keys that currently use raw `client_id` as filename.

### 2.6 Canonical resource URI and URI namespace (normative)

Validation and canonicalization apply **only when `resource` is present**. Absence of `resource` selects legacy mode and is not `invalid_target`, unless a stored bound grant/code/device/refresh requires it.

**Namespace reservation (symmetric, normative).**

- The reserved URI set is every `canonical_uri` row in the permanent `resource_uris` registry, whether `active` or `tombstoned`.
- Creating or updating a Resource Server MUST reject (409 `resource_uri_reserved`) a canonical `resource_uri` that equals `authglow-internal`, the configured first-party `oauth2_client_id`, any existing repository `client_id`, any CIMD protected identifier, or any URI already present in `resource_uris`. Changing `resource_uri` on an existing Resource Server is always rejected (409 `resource_uri_immutable`).
- Creating or modifying an OAuth client through **any** path (admin API, DCR, RFC 7592 management, repository create/update, migration/import tooling) MUST reject a `client_id` exactly equal to any reserved URI. `client_id` is immutable on update.
- A CIMD-resolved client whose exact `client_id` equals any reserved URI MUST be rejected as an unknown client **before** allowlist evaluation or any outbound fetch.
- These checks MUST share one `ResourceUriNamespace` guard invoked by Resource Server create/update, `OAuth2ClientStorage.create_client`/`update_client`, DCR/RFC 7592/admin client handlers, and the client resolver. Comparison is exact raw-string against the canonical resource URI; `client_id` is never normalized or canonicalized. The resolver fails closed if a legacy pre-existing client row collides with a reserved URI.

**Permanent URI registry and tombstones (normative).**

- Every Resource Server creation inserts a `resource_uris` row (`canonical_uri` primary key, state `active`, `resource_server_id` historical reference with no restrictive FK so the tombstone survives resource deletion) in the same transaction as the `resource_servers` row. The registry primary key is the authoritative uniqueness constraint against reuse.
- Resource Server deletion is allowed only when no **active** consents or **active** grants reference it (revoked grant tombstones do not block and are removed with the resource while audit records remain; see §4.1/§4.2/§13.13). Deletion removes the Resource Server, scopes, active grants and historical revoked grant tombstones, but MUST transition its `resource_uris` row to `tombstoned` with tombstone timestamp/actor. No API, repository cleanup, retention job or migration may delete registry rows; the file repository mirrors the same permanent-file semantics.
- A requested `resource` whose registry row is `tombstoned` resolves as unknown/inactive and returns `invalid_target`; no new authorization, resource lookup or refresh may use it. Already-issued offline JWTs remain valid until `exp` for signature-only verifiers, but bound introspection cannot be active because no active Resource Server exists, and refresh is rejected.
- Tests MUST cover create → delete → recreate with the same URI rejected, update of another resource to a tombstoned URI rejected, tombstoned URI reserved against client creation, and concurrent create conflict mapping on both Postgres and file repositories.

Registered and requested `resource` values MUST pass one shared pure canonicalization function:

1. Absolute URI with authority (`scheme://host[:port][/path]`); reject relative/opaque/missing-host forms.
2. Scheme **`https` only**; `http` allowed only for loopback hosts (`localhost`, `127.0.0.1`, `::1`) under an explicit non-production dev setting and never in production. Reject other schemes (`api:`, `urn:`, etc.).
3. No userinfo, no fragment, no query in v1; length ≤ 2048; reject raw Unicode hosts (punycode only), backslashes, control characters, leading/trailing whitespace (do not trim).
4. Lowercase scheme and host (including IPv6 hex digits, keeping brackets); remove default port (`:443` for https, `:80` for http); keep non-default ports.
5. Path: **reject** malformed `%` escapes, percent-encoded controls/NUL, and percent-encoded `/` (`%2F`, `%2f`) or `\` (`%5C`, `%5c`) anywhere in the path; these are never decoded or normalized. Decode percent-encoded unreserved characters (`ALPHA / DIGIT / "-" / "." / "_" / "~"`) in one pass, then remove dot-segments per RFC 3986 §5.2.4 (so `%2e%2e` becomes `..` and is processed as a dot-segment). Uppercase the hex digits of remaining percent-escapes. Preserve empty segments and trailing slash on non-root paths.
6. Root path: normalize `https://host/` → `https://host` (host-only form without trailing slash). Do not Unicode-normalize or case-fold path.
7. Canonicalize at registration/update and at every incoming `resource` parameter before lookup/compare; store only the canonical form; token `aud` and consent/audit snapshots use the canonical form. OAuth form/query parsing decodes the parameter value once before the canonicalizer runs; any `%2F`/`%5C` still present in that decoded value is rejected. A client that wants to reference a resource containing an encoded slash cannot do so in v1; sending raw `%2F` in a query/form value denotes a path separator after OAuth parameter decoding and therefore refers to a different (canonicalized) path, never an alias of an encoded-slash URI.
8. Exact canonical match for Resource Server lookup. Canonicalize and dedupe multiple `resource` values; **more than one distinct canonical value → `invalid_target`** in v1. RFC 8707 §2 permits repeated `resource` values and multiple targets; accepting only one distinct canonical resource is explicit v1 local policy chosen to avoid multi-audience bearer tokens (RFC 8707 §3 discusses the risks), and is reported with the RFC-defined `invalid_target` error.

Canonicalization test vectors (normative):

| Input | Canonical |
|---|---|
| `HTTPS://MCP.Example.COM/MCP` | `https://mcp.example.com/MCP` |
| `https://mcp.example.com:443/mcp` | `https://mcp.example.com/mcp` |
| `https://mcp.example.com/` | `https://mcp.example.com` |
| `https://mcp.example.com:8443` | `https://mcp.example.com:8443` |
| `https://mcp.example.com/a/../b` | `https://mcp.example.com/b` |
| `https://mcp.example.com/%7Euser` | `https://mcp.example.com/~user` |
| `https://mcp.example.com/a/%2e%2e/b` | `https://mcp.example.com/b` |
| `https://mcp.example.com/%41%7e` | `https://mcp.example.com/A~` |
| `https://mcp.example.com/a%3ab` | `https://mcp.example.com/a%3Ab` |
| `https://mcp.example.com/a//b` | `https://mcp.example.com/a//b` |
| `https://mcp.example.com/a%2fb` | invalid (encoded `/` in path) |
| `https://mcp.example.com/a%5Cb` | invalid (encoded `\` in path) |
| `https://mcp.example.com/a%00b`, malformed escape `%2` | invalid |
| `mcp.example.com`, fragments, queries, userinfo, non-loopback `http://` | invalid |

### 2.7 Effective authorization algorithm (normative)

1. **Select mode.**
   - If a `resource` parameter is supplied: canonicalize, dedupe, require exactly one distinct value; resolve active Resource Server; enter **resource-bound mode**. Missing/multiple/invalid/unknown/inactive → `invalid_target`.
   - If no `resource` is supplied and the transaction has no stored binding: stay in **legacy mode** with existing behavior.
   - If the transaction already has a stored binding (`AuthorizationCode`, device authorization, refresh token): require consistency with the stored mode/binding. Mismatch/missing on a bound transaction → `invalid_target`; a `resource` on a legacy transaction → `invalid_target` (no in-place upgrade).
2. **Legacy mode:** existing client/grant/policy/scope/consent/audience behavior is untouched (`aud=client_id` or internal, existing allowed scopes, OIDC scopes including `openid`, existing refresh rotation, `/oauth2/userinfo`).
3. **Bound mode — grant state, flow policy and flow applicability.**
   - Resolve the client's grant state for `(resource, client)`:
     - **Revoked tombstone** (`status=revoked`): deny **all** bound flows for that client/resource with `invalid_target` on new authorization/PAR/device/token issuance; live checks in §3.8 fail for refresh/introspection. `any_client` MUST NOT restore access until an explicit administrative re-grant (§2.3, §13.13).
     - **Active explicit grant** (`status=active`): its scopes/flags govern the client and narrow `any_client`; user-delegated flows require `allow_user_delegation=true`, machine flows require `allow_client_credentials=true`.
     - **Never granted** (no row): user-delegated flows are allowed only when `client_access_policy == "any_client"`; machine flows are always denied (`invalid_target`) because `any_client` never grants M2M and an explicit active grant is required.
   - User-delegated (`authorization_code`, `device_code`, user-delegated `refresh`): `client_access_policy` MUST NOT be `"disabled"` (evaluated for user-delegated flows even when an active grant exists).
   - Machine (`client_credentials`): requires an active (non-revoked) explicit grant with `allow_client_credentials=true`; `client_access_policy` (`restricted`/`any_client`/`disabled`) is **not evaluated** for `client_credentials` and a valid M2M grant is not blocked by `client_access_policy=disabled`. Resource Server `is_active=false` still denies all flows.
4. **Bound mode — scopes.**
   - Active explicit grant exists → allowed = `grant.scopes ∩ resource.allowed_scopes` (relevant flow flag already required in step 3).
   - Revoked grant tombstone exists → denied in step 3 (no scope calculation, no `any_client` fallback).
   - Never granted + user-delegated + `client_access_policy == "any_client"` → allowed = `resource.allowed_scopes` (no `OAuth2Client.allowed_scopes` ceiling for resource scopes; DCR default `read` must not block MCP scopes).
   - Otherwise deny with `invalid_target` (client not allowed on resource).
   - Requested resource scopes outside `allowed` → `invalid_scope` (never silently drop).
5. **Bound mode — OIDC control scopes.** `openid`, `profile`, `email`, `phone`, `address`, `offline_access` are processed separately and are never emitted in the resource-bound access-token `scope`. The ID token keeps existing OIDC semantics; `/oauth2/userinfo` is not usable with a resource-bound access token (no `openid` scope).
6. **Consent.** User-delegated bound flows always require user consent unless explicitly exempt; `any_client` never bypasses consent. Legacy flows keep existing consent rules.

### 2.8 Dynamic clients and storage

- CIMD clients are **ephemeral**: resolved, cached in memory, never persisted in the OAuth2 client repository. Admin/RFC 7592 CRUD never lists or mutates CIMD clients.
- File repositories MUST hash/encode `client_id` in filenames; Postgres `client_id` columns must hold URL client IDs (migration).
- DCR/admin clients remain repository-backed and admin-visible.
- Every client create/update path enforces the symmetric `ResourceUriNamespace` guard (§2.6) before persistence; `client_id` is immutable on update (the Postgres repository already excludes it from the update SET, and the service/guard rejects attempted changes). CIMD resolution rejects a URL `client_id` that equals any active or tombstoned resource URI before allowlist evaluation or fetching.

---

## 3. Protocol requirements

### 3.1 Discovery

- Keep OIDC Discovery at `<issuer>/.well-known/openid-configuration`. For an issuer with path `/p`, that is `https://host/p/.well-known/openid-configuration`.
- Add **RFC 8414** metadata using the RFC 8414 §3 path-insertion rule: an issuer with **no path** is served at `https://host/.well-known/oauth-authorization-server`; an issuer with path `/p` (including a single or multiple path segments or a reverse-proxy prefix) is served at `https://host/.well-known/oauth-authorization-server/p` (for example `/tenant` → `/.well-known/oauth-authorization-server/tenant`, `/a/b` → `/.well-known/oauth-authorization-server/a/b`). Metadata is served **only** at the spec-defined URLs; wrong well-known variants return 404.
- `settings.issuer` is the single source of truth for the external issuer and every advertised URL. It MUST be validated at startup as an absolute HTTP(S) URI (HTTPS outside localhost), with no query, fragment or userinfo, canonical without trailing slash, preserving any path prefix. `issuer` in tokens, authorization responses (`iss`, RFC 9207), discovery documents and clients' configured issuer MUST be exactly this value. Endpoint URLs (`authorization_endpoint`, `token_endpoint`, `jwks_uri`, PAR/device/revocation/introspection/registration, etc.) are derived by prefixing the issuer's configured path; never derive issuer or endpoint URLs from `Host` or `X-Forwarded-*` headers.
- Behind a reverse proxy that exposes a path prefix, the operator configures `issuer` with that external prefix and configures the ASGI app/proxy consistently (prefix forwarded to the app or ASGI `root_path` set to the prefix) so both RFC 8414 and OIDC well-known routes and all endpoint routes are reachable under the external prefix. Discovery tests MUST cover this deployment mode (§11.2).
- Both documents MUST serve the same consistent `issuer`, `jwks_uri`, endpoints and capability fields, including `code_challenge_methods_supported: ["S256"]` and `authorization_response_iss_parameter_supported: true`.
- Advertise `client_id_metadata_document_supported: true` **only when CIMD is enabled**; otherwise omit/false.
- `scopes_supported` MUST reflect the effective accepted OIDC scopes; resource scopes are defined per Resource Server and surfaced through Protected Resource Metadata on the MCP server (not AS discovery).

### 3.2 Authorization endpoint (SPA page + `POST /api/oauth2/authorize`)

- Accept repeated `resource` form/query values. If present: canonicalize and enforce single distinct resource; enter resource-bound mode; missing/malformed/unknown/inactive/unauthorized → `invalid_target`. If absent: legacy mode with existing behavior; do not require a Resource Server for ordinary OIDC login.
- First-party internal clients remain on the internal profile and are not resource-bound.
- A bound-mode authorization request from a `dpop_bound` OAuth client is rejected with `invalid_request` after client/redirect validation (normal OAuth error redirect); no consent session or authorization code is created (§13.7).
- Validate client and `redirect_uri` before redirecting; after that, authorization errors (`invalid_target`, `invalid_scope`, etc.) use the normal OAuth redirect with `error`, `error_description`, `state` (if valid) and `iss`.
- Before redirect validation (invalid client/redirect), return the existing non-redirect JSON 400 error.
- In bound mode propagate `resource_server_id` / canonical `resource_uri` through consent, MFA, federation OAuth context and authorization-code creation. Legacy mode leaves these unset/null.
- Frontend authorize page forwards `resource` only when present into the authorize form, consent payload and MFA/federation continuations; absence must not change existing OIDC flow.

### 3.3 PAR (optional capability; carries `resource` when present)

- `POST /oauth2/par` accepts repeated `resource`. If present: validate/canonicalize at push time, persist binding on the pushed request. If absent: legacy PAR request, no resource columns.
- Pushed-request resolution restores the stored mode; a PAR request cannot override its binding.
- Invalid/unknown/unauthorized resource at PAR → `invalid_target` JSON error. A bound PAR request from a `dpop_bound` client → `invalid_request` JSON error; no pushed request is stored.

### 3.4 Device authorization

- Accept/validate/persist `resource` in device authorization when present; if absent: legacy device request. Enforce binding at token polling; display the resource on the user verification page only for bound transactions. A bound device request from a `dpop_bound` client → `invalid_request`; no device authorization is stored.

### 3.5 Token endpoint and grants

- `POST /oauth2/token` accepts repeated `resource` form values, but the grant chain determines compatibility:
  - legacy code/device/refresh + no `resource` → legacy behavior unchanged;
  - legacy code/device/refresh + `resource` present → `invalid_target` (no in-place upgrade; new authorization required);
  - bound code/device/refresh + missing/mismatched `resource` → `invalid_target`;
  - bound code/device/refresh + matching `resource` → bound token; binding preserved through rotation.
- `authorization_code`: bound token has `aud=canonical resource_uri`, `azp=client_id`, `typ=at+jwt`; legacy token keeps current `aud=client_id`.
- `refresh_token`: rotation preserves `NULL` → legacy or canonical resource → bound; cannot switch resource or exceed granted scopes.
- `device_code`: must match stored device authorization binding (legacy or bound).
- `client_credentials`:
  - with `resource` → bound mode, active (non-revoked) explicit M2M grant with `allow_client_credentials=true` required, `sub=client_id`, `aud=resource_uri`, `client_id`/`azp` = requesting client, no refresh token; `client_access_policy` (`restricted`/`any_client`/`disabled`) is not evaluated for `client_credentials` (a valid M2M grant is not blocked by `disabled`, while Resource Server `is_active=false` denies it); a revoked grant tombstone denies with `invalid_target`;
  - without `resource` → legacy M2M external behavior unchanged (`aud=authglow-internal` today), no refresh token, but the token MUST carry the reserved `client_id` claim equal to the requesting OAuth client;
  - **all** legacy and bound `client_credentials` access tokens MUST NOT authenticate `/api/*`, even though legacy tokens keep `aud=authglow-internal`. Distinguish them with the `client_id` claim (internal session tokens have no `client_id` claim and the claim is reserved from claim policy override); extend `is_internal_access_token` so it accepts only when `token_type == "access"` **and** `aud` is in `{INTERNAL_AUDIENCE, settings.oauth2_client_id}` **and not** (`aud == INTERNAL_AUDIENCE` with a `client_id` claim present). Do not rely on audience alone. Existing in-flight legacy `client_credentials` tokens minted before the claim exists remain accepted only until their `exp`; document that migration window.
- Validate resource/client metadata **before** consuming authorization codes or rotating refresh tokens; invalid target/metadata failure leaves code/refresh token intact.
- **DPoP exclusion for bound flows (v1, §13.7):** resource-bound grants MUST issue `token_type=Bearer` responses with no `cnf` claim. Before consuming a code/device code or rotating a refresh token, a bound grant request from a `dpop_bound=true` client or carrying a `DPoP` proof header MUST be rejected with `invalid_request` (no silent downgrade to Bearer). Legacy (non-bound) DPoP behavior is unchanged.
- Bound `authorization_code`, `device_code`, `refresh_token`, and `client_credentials` grants re-run live policy checks at token time before consuming the code or rotating the refresh token: Resource Server active and not tombstoned, client active, active grant/tombstone state (§2.7) valid, user active for user-delegated grants, consent valid for user-delegated grants, `client_access_policy != disabled` only for user-delegated grants, and effective scopes still allowed. A revoked grant tombstone is never bypassed via `any_client`. Error mapping is exact: at `authorization_code`/`device_code` exchange, resource/mode mismatch or unknown/inactive/tombstoned resource, unauthorized client/grant state (including revoked tombstone or policy denial) → `invalid_target`, invalid requested scope → `invalid_scope`, and all failures leave the code unconsumed; at `refresh_token`, resource/mode mismatch/`resource` supplied on legacy → `invalid_target`, while live-policy failures (revoked tombstone, policy denial, removed scope, consent/grant narrowing, disabled user/client/resource) → `invalid_grant` without rotation/consumption (§3.7); `client_credentials` policy denials → `invalid_target`. Other code/refresh lifecycle errors (expired/reused/PKCE failure) keep their existing error codes.
- Errors use RFC 6749 §5.2 flat JSON (`invalid_target`, `invalid_scope`, `invalid_client`, `invalid_request`) with `Cache-Control: no-store`.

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

- Header `typ` MUST be exactly `at+jwt` on issued bound tokens; Resource Servers MUST accept `at+jwt` or `application/at+jwt` (case-insensitive media-type comparison) and MUST reject missing `typ`, `typ=JWT` (including ID tokens) or any other value. Signed with the active RS256 key and `kid`.
- Bound access tokens MUST NOT contain `cnf`; they are Bearer-only in v1 (§13.7). The token-endpoint response uses `token_type=Bearer`.
- `aud` MUST be the canonical resource URI string (never `client_id` or `authglow-internal` for resource-bound tokens).
- For resource-bound access tokens, `client_id` is authoritative client identity for ownership/revocation (ownership falls back to `aud` only for legacy tokens without this claim, see §3.8); `azp` retained for compatibility; both equal the OAuth client.
- `scope` contains only resource scopes actually granted (no `openid`/`offline_access` leakage); do not add unconditional `email`; PII only via explicit claim policy.
- **Lifetime**: for resource-bound tokens the lifetime is the Resource Server `access_token_lifetime` when set, otherwise **15 minutes**. `OAuth2Client.access_token_lifetime` is ignored for bound tokens; no migration is needed. `exp`, `expires_in` and audit reflect the resolved lifetime. Legacy tokens keep current behavior (resolved decision §13.1).
- Legacy access tokens keep the current contract (`aud=client_id` or `authglow-internal`, existing scope list, existing email behavior, DPoP `cnf`/`DPoP` token type where an existing legacy client is DPoP-bound). ID tokens remain unchanged OIDC semantics (`aud=client_id`, `azp=client_id`, `typ=JWT`); resource servers reject ID tokens. AuthGlow's JWT encoder MUST support setting the JOSE `typ` header per token kind (bound access token `at+jwt`, legacy access/ID tokens unchanged).
- **Resource Server validation contract (offline verifier):** MUST verify RS256 signature with the JWKS `kid`, `iss` exact match, `aud` exact string equal to the canonical resource URI, `exp`/`nbf`, `scope`, and JOSE header `typ` in `{at+jwt, application/at+jwt}`. It MUST reject ID tokens and tokens for other resources, and MUST reject a bound-audience token that carries `cnf` (an offline Bearer verifier cannot enforce the DPoP proof; AuthGlow does not issue such bound tokens). The FastMCP baseline enforces this through the wrapper verifier in §9.1/§13.8 because FastMCP 4.2.12's `JWTVerifier` does not enforce `typ` itself.
- `TokenData` adds typed `client_id`; no token `grant_id` in v1; reserved claims protect `client_id` from override. Bound access tokens and legacy `client_credentials` tokens carry `client_id`; internal session tokens do not. `TokenData.email` MUST be optional and `decode_token` MUST accept missing `email` (same change shipped with bound-token support).
- **`/oauth2/userinfo` boundary:**
  - MUST reject access tokens whose JOSE header has `typ=at+jwt` or `typ=application/at+jwt` (resource-bound tokens), in addition to rejecting tokens without `openid`.
  - Accepts only legacy OIDC access tokens (`token_type=access`, `openid` scope) whose `aud` resolves to a valid OIDC client under the same resolution precedence as protocol paths: repository client (must be active) → configured first-party client → CIMD client resolved through the CIMD resolver when CIMD is enabled.
  - The “active client” rule MUST NOT be a repository-only lookup: CIMD clients are ephemeral and not in the repository. If CIMD is disabled or the URL client cannot be resolved, reject as unknown client.
  - A token whose `aud` is a registered Resource Server URI (active or tombstoned) is rejected (and bound tokens are already rejected by `typ`).
  - Ordinary legacy OIDC login (no `resource`) continues to work with `/userinfo`.

### 3.7 Refresh tokens

- Issued only when `offline_access` is granted; rotated on every refresh with reuse detection (existing behaviour).
- Binding is nullable: legacy refresh tokens have no binding and continue to rotate in legacy mode; bound refresh tokens are bound to the original resource and client.
- Refresh may narrow scopes but never switch resource/mode or exceed granted scopes; mismatch on a bound token or `resource` supplied for a legacy token → `invalid_target`. An explicit narrowing `scope` request on a bound refresh MUST be a subset of current granted scopes, current effective allowed scopes, and current consent; otherwise `invalid_scope` and no rotation.
- Live checks on bound refresh MUST run **before** rotation and MUST all pass: Resource Server exists/active/not tombstoned; OAuth client active; user active (refresh tokens are user-delegated); `client_access_policy != disabled`; no revoked grant tombstone for `(resource, client)`; if an active grant exists, `allow_user_delegation=true` and its scopes cover the refresh scopes; if never granted, `client_access_policy == any_client`; existing consent still covers the refresh scopes when required; every refresh scope is still in the Resource Server allowed scopes. Any failure → `invalid_grant`, audit with resource context and reason, and the refresh token remains unconsumed. Legacy refresh keeps existing checks.
- Existing refresh tokens do not “expire naturally”: they remain valid and legacy until normal expiry/revocation.

### 3.8 Revocation, live policy and introspection

Existing legacy revocation/introspection behavior for tokens with `aud=client_id` / first-party client remains unchanged.

**Revocation RFC 7009:**

- Refresh ownership by refresh token `client_id` (existing behavior). Access-token ownership: if the token carries the `client_id` claim (bound access tokens and newly minted `client_credentials` tokens), use `client_id`; if the token lacks `client_id` (legacy access tokens), use the token's `aud`, preserving current behavior. Do not replace the legacy fallback with a missing claim. A legacy access token revoked by its owning client MUST actually be invalidated (blacklisted) so subsequent use fails.
- Revoking a refresh token or consent blocks future refresh and live introspection (`active:false`), but does not introduce a `grant_id` cascade in v1: already-issued access tokens remain valid until their `exp` for verifiers that only check the signature/offline JWTs. This limitation MUST be documented. Existing refresh-family/reuse-detection behavior remains. Unknown/foreign tokens still return HTTP 200.
- Disabled/tombstoned Resource Server, revoked/narrowed grant, revoked/reduced consent, disabled client or disabled user blocks bound refresh with `invalid_grant` and makes bound introspection return `active:false`; legacy flows keep existing behavior.

**Live-policy semantics for bound tokens (normative, §13.9):**

A bound access token is **live-authorized** only if all of the following hold at the time of refresh/introspection; violating any one yields the all-or-nothing outcomes below:

1. Token is a valid bound access token: valid RS256 signature/JWKS `kid`, `typ` in `{at+jwt, application/at+jwt}`, exact `iss`, exact `aud` equal to the canonical resource URI, unexpired, `iat` valid, `jti` present and not blacklisted, `client_id` present and equal to `azp`, `scope` contains only Resource Server scopes, and no `cnf`.
2. Caller is the Resource Server's linked confidential introspection client (`introspection_client_id`); no linked client means introspection is disabled (JWKS-only). An authenticated caller that is not the linked client for the token's resource receives `{"active":false}` 200; missing/invalid caller credentials are 401 as stated below.
3. The Resource Server exists, is active and not tombstoned.
4. The OAuth client exists and is active (resolved by the same client resolver precedence as protocol paths; an unresolvable/non-URL unknown client fails).
5. For **user-delegated** tokens: the user exists and is active; `client_access_policy != "disabled"`; the bound consent for `(user, client, resource)` exists and covers every scope in the token; grant state permits the user-delegated flow for every token scope:
   - active explicit grant → `allow_user_delegation=true` and grant scopes cover every token scope;
   - revoked grant tombstone → fail (no `any_client` fallback);
   - never granted (no row) → `client_access_policy == "any_client"`.
6. For **`client_credentials`** tokens: an **active** (non-revoked) explicit grant exists with `allow_client_credentials=true` and covers every token scope. `client_access_policy` — including `disabled` — is **not evaluated** for `client_credentials`; user/consent checks do not apply. A revoked grant tombstone or missing grant fails.
7. Every scope in the token is still defined in the Resource Server's current `allowed_scopes`; if an active explicit grant exists it covers every token scope (active grant narrows `any_client`); a revoked grant tombstone always fails; `client_access_policy != disabled` is required only in the user-delegated branch (item 5), never for `client_credentials`.
8. No revocation/invalidation applies: token `jti` not blacklisted, refresh/consent not revoked, grant not revoked/revoked-tombstone, resource `is_active=true` and not tombstoned, client/user not disabled/deleted, and no CIMD metadata security change that invalidated consent (see §3.10).

Event → outcome matrix:

| Event | Offline JWKS verifier | Bound introspection | Bound refresh | New authorization |
|---|---|---|---|---|
| Refresh/family revoked or consent revoked | Token accepted until `exp` | `active:false` | `invalid_grant` | New consent required |
| Consent reduced to fewer scopes | Token accepted until `exp` | `active:false` if any token scope is no longer covered (never a partial `scope`) | `invalid_grant` (or explicit narrowing to still-allowed/consented scopes) | Only currently consented scopes |
| Scope removed from Resource Server | Token accepted until `exp` | `active:false` if token contains removed scope | `invalid_grant` | Removed scope rejected `invalid_scope` |
| Grant revoked (tombstone) | Token accepted until `exp` | `active:false` | `invalid_grant` | `invalid_target` for all bound authorization/`client_credentials` requests (no `any_client` fallback); only explicit admin re-grant restores |
| Grant narrowed while active (scopes/flags) | Token accepted until `exp` | `active:false` if flow/scopes no longer permitted | `invalid_grant` | Per narrowed active grant |
| `client_access_policy` set to `disabled` | Token accepted until `exp` | User-delegated: `active:false`; `client_credentials` with valid active M2M grant: remains `active:true` | User-delegated: `invalid_grant` (no `client_credentials` refresh) | User-delegated: `invalid_target`; `client_credentials` with valid active M2M grant: allowed |
| Resource Server `is_active=false` or deleted/tombstoned | Token accepted until `exp` | `active:false` | `invalid_grant` | `invalid_target` (blocks all flows including `client_credentials`) |
| Resource deleted/tombstoned | Token accepted until `exp` | `active:false` (resource absent/inactive) | `invalid_grant` | `invalid_target` |
| OAuth client disabled/deleted | Token accepted until `exp` | `active:false` | `invalid_grant` | `invalid_client` |
| User disabled/deleted (user-delegated token) | Token accepted until `exp` | `active:false` | `invalid_grant` | Login/authorization denied |
| Token access revoked via RFC 7009 | Token accepted until `exp` offline | `active:false` | Unchanged unless refresh/family revoked | Not applicable |

- **Policy applicability:** `client_access_policy=disabled` blocks only user-delegated flows; a `client_credentials` token with an active explicit grant and `allow_client_credentials=true` remains live-authorized and can be newly minted while the Resource Server itself is active. Only Resource Server `is_active=false` (or deletion/tombstone), grant revocation/removal, scope/resource changes or client revocation invalidate M2M access.
- **No partially valid token:** if any check fails, bound introspection MUST return `{"active": false}` with HTTP 200 (never a reduced `scope` or other token claims). `scope` and other fields are returned only when `active:true`.
- **User permissions:** in v1 MCP resource scopes are governed by Resource Server scope definition, client grant/policy, consent and user active state — not by AuthGlow RBAC role/permission changes. Reducing a user's MCP access means disabling/deleting the user or reducing/revoking consent; both are covered by the table. RBAC permission reductions affect admin APIs, not bound MCP token scopes.
- **Refresh:** live checks run before rotation (§3.7); failures return `invalid_grant` and leave the refresh token unconsumed.
- **Offline Resource Server expectations:** a JWKS-only verifier cannot observe live revocations or permission changes; it MUST enforce the token validation contract (§3.6), reject `cnf`, and rely on the short bound lifetime (15-minute default) to bound exposure. It MUST reject tokens that fail its validation with 401 `invalid_token`. A Resource Server needing immediate liveness MUST introspect (or validate via a service that does): `active:false` MUST be treated as 401 `invalid_token`; introspection transport/server errors MUST fail closed (reject the request); `active:false` responses MUST NOT be used as a source of partial scopes/claims.

**Introspection RFC 7662 (resource-bound):**

- Caller authenticates as the Resource Server's linked confidential client (`introspection_client_id`). No linked client → introspection disabled for that resource (JWKS only).
- `active:true` only when the live-authorized predicate above passes.
- Response MUST include: `active`, `scope`, `client_id` (token's OAuth client, never `aud`), `token_type` (`Bearer` for bound tokens), `exp`, `iat`, `sub`, `aud`, `iss`, `jti`. For bound tokens `email` and `username` MUST be omitted (the MCP server identifies the user with `sub`, resolved decision §13.3); legacy introspection behavior is unchanged.
- Unauthorized/inactive/refresh token for RS caller → `{"active": false}` with HTTP 200. Missing/invalid caller credentials → 401.
- Audit every introspection with resource and caller context (no token value logging), including `active` and denial reason where available.

### 3.9 Dynamic Client Registration (DCR)

- Keep `POST /oauth2/register` + RFC 7592 management endpoints as transitional fallback (MCP 2026-07-28 deprecates DCR but retains it ≥12 months).
- DCR **enabled by default**, disableable by settings.
- Anonymous DCR registers **public clients only**: `token_endpoint_auth_method=none`, `require_pkce=true`, `require_consent=true` (**breaking hardening**, not additive).
- Confidential clients are admin-created only (not anonymous DCR). Existing repository clients (including previously DCR-registered confidential clients) remain manageable by admins/RFC 7592; new anonymous confidential registrations are rejected.
- Default auth method when the request omits `token_endpoint_auth_method` is `none`: the client registers as public and no `client_secret` is returned. Explicit requests for shared-secret/confidential auth methods are rejected (resolved decision §13.4).
- Redirect URI validation: HTTPS or RFC 8252 loopback HTTP, exact matching; request size limits; conservative default allowed scopes (resource scopes are never gated by `OAuth2Client.allowed_scopes`).
- Per-IP rate limit on registration; audit every registration (client id, outcome, reason; no secrets). `client_secret` is not returned for public `none` clients.
- RFC 7592 management only for repository clients; CIMD clients are not mutable/deletable through DCR endpoints. RFC 7592 cannot change `client_id`; every generated/accepted `client_id` is checked by the symmetric namespace guard (§2.6) and must not equal any active/tombstoned resource URI.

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

**Resolution precedence** (single resolver used by protocol paths only): persisted client by exact ID → first-party configured client → CIMD (if enabled and URL-shaped) → unknown. Before any branch, the resolver rejects as unknown any exact `client_id` that equals an active or tombstoned resource URI or protected identifier (§2.6), and CIMD resolution MUST NOT perform any fetch for such an ID. CIMD clients follow the same opt-in mode selection: with `resource` → bound; without → legacy. For `/oauth2/userinfo` on a legacy OIDC token, a CIMD-shaped `aud` MUST be resolved through this resolver (§3.6); a repository-only lookup would exclude ephemeral CIMD clients.

**Client ID URL rules:** lowercase `https://` only, non-empty DNS host/global-IP literal (punycode only), optional port, non-root path required, no `.`/`..` segments (including percent-encoded), no query, no fragment, no userinfo, ≤2048 chars; reject IDs equal to issuer/protected identifiers or any reserved resource URI (§2.6). **Exact raw-string comparison** everywhere; no normalization of `client_id`.

**Fetch/SSRF (always enforced, never relaxed for self-hosted):** GET exact URL, `Accept: application/json`, `Accept-Encoding: identity`, no cookies/auth/user headers, `trust_env=False`; no redirects (3xx terminal); TLS verify (TLS ≥1.2); resolve DNS once, reject any non-global-unicast RFC 6890 address, pin connection to validated IP with SNI/hostname verification; timeout/size caps above.

**Document validation:** strict JSON; `client_id` exact match; `client_name` required non-empty ≤128 chars no control chars; `redirect_uris` required array (HTTPS or loopback HTTP, exact, no wildcard/fragment/userinfo, max 10, ≤2048 each); `grant_types` ∩ `{authorization_code, refresh_token}` non-empty; `response_types` ∩ `{code}` non-empty; reject `client_secret*` keys or shared-secret auth methods; auth method defaults to `none` when unspecified (never RFC 7591 `client_secret_basic`); v1 supports `none` and optional `private_key_jwt` with inline single RSA `jwks` only (never fetch `jwks_uri`); `scope` is upper bound only; reject invalid `jwks`/private key material; ignore `software_statement` as trust; informative URIs HTTPS/loopback only; never forward CIMD `logo_uri` to frontend (`client_logo_uri=None`), render links as escaped `rel=noopener noreferrer`.

**Redirect matching:** exact string match plus RFC 8252 §7.3 loopback port exception only for loopback IP literals (`127.0.0.1`, `[::1]`, `localhost`) keeping scheme/host/path/query exact; never equate different loopback hosts.

**Caching:** cache only validated 200 docs keyed by exact `client_id`; respect `Cache-Control` (`no-store`, `no-cache` conditional revalidation with ETag/Last-Modified), `max-age` TTL clamped to [60, 3600] (default 300); single-flight per `client_id`; per-host backoff; no negative caching. Security-relevant changes (`redirect_uris`, auth method, keys) require fresh consent and audit (existing bound consent no longer covers the changed client identity → live introspection `active:false`; refresh revoked) and `client_id` mismatch revokes outstanding refresh tokens for that client. Transient revalidation failure serves stale within grace and never revokes tokens; terminal failure deletes cache.

**Wire failures:**

- Authorization: terminal → non-redirect JSON 400 `invalid_client` (never redirect, no SSRF detail leak); transient → HTTP 503 `temporarily_unavailable` JSON.
- Token/PAR/refresh: terminal → `invalid_client`; transient → HTTP 503 with `Cache-Control: no-store`; do not consume code/refresh token on metadata failure.
- Unknown/non-URL client when CIMD disabled → existing invalid-client behaviour with no outbound fetch.

**Consent/display:** show `client_id` hostname and redirect URI hostname prominently; warn on unknown domains / localhost-only redirects; display metadata is untrusted; allowlist policy rejection is terminal and audited.

### 3.11 Scopes, PKCE, errors

- **PKCE S256 mandatory for all clients** on `authorization_code`, including confidential clients; reject non-S256/missing at authorize/PAR time (not only at token exchange). This is **breaking hardening**: existing clients using `plain` or missing PKCE must migrate; implementation must neutralize legacy opt-outs.
- Resource scopes validated/unique per Resource Server; OIDC control scopes processed separately; unknown/unauthorized scopes → `invalid_scope` (no silent filtering) on resource-bound flows. Legacy scope behavior is unchanged.
- `insufficient_scope` is a resource-server 403 `WWW-Authenticate` error; AuthGlow's AS endpoints do not emit it.
- Error envelope flat RFC 6749 §5.2 JSON; authorization redirects include `iss` per RFC 9207; never leak resource existence in generic `invalid_target` descriptions. Bound-flow DPoP incompatibility uses `invalid_request`; admin namespace/URI conflicts use 409 (`resource_uri_reserved` / `resource_uri_immutable`).

---

## 4. Admin, RBAC and audit

### 4.1 Admin UI — Resource Servers

- New **Resource Servers** section in Administration alongside OAuth Clients; list with name, canonical URI, kind (+ MCP badge), scopes, access policy, active state.
- Single create/edit form:
  - Name
  - Resource URI with live canonical preview; immutable after creation and never reusable
  - Kind (MCP Server / API)
  - Description
  - Client access policy (`restricted` / `any_client` / `disabled`), defaults MCP `any_client` / API `restricted`; helper text states the policy governs user-delegated flows only, user consent is still required for `any_client`, `disabled` blocks user-delegated flows but not a valid explicit M2M grant, and Resource Server disable (`is_active=false`) blocks all flows including M2M
  - Scope rows (name + display name + description)
  - Collapsible **Advanced**: consent appearance (description, admin-configured logo, policy/terms/privacy links), access token lifetime, introspection client selector
- Introspection client: select existing confidential client, or **Create dedicated client** inline (creates a 1:1 confidential client linked to this resource and shows the secret once). No linked client → documented JWKS-only mode.
- Explicit client grants managed from the Resource Server page (client, scopes, allow user delegation, allow client credentials); client detail shows read-only grants with link. Revoke transitions the grant to a `revoked` tombstone (shown as revoked/non-granting); restoring access requires an explicit admin re-grant; a revoked grant never falls back to `any_client`.
- Primary lifecycle action **Disable/Enable**; Delete allowed only with no active consents/grants (otherwise `409` instructing to disable); revoked grant tombstones do not block Resource deletion and are removed with the tombstoned resource while audit remains. Deleting leaves a permanent URI tombstone and the URI is never reusable; deleting/updating to a conflicting URI surfaces `409 resource_uri_reserved` / `resource_uri_immutable` clearly.
- All controls meet existing accessibility/token conventions (WCAG AA, 44px targets, focus rings).

### 4.2 Admin REST API

Prefix `/api/resource-servers` (admin-gated, RBAC):

- `GET /api/resource-servers` (list/filter active/kind)
- `POST /api/resource-servers` (create)
- `GET /api/resource-servers/{id}`
- `PUT /api/resource-servers/{id}` (mutable fields; URI change → 409 `resource_uri_immutable`)
- `DELETE /api/resource-servers/{id}` (409 when active consents or active grants reference it; revoked grant tombstones do not block and are removed with the resource while audit records remain; on success the URI registry row becomes permanently tombstoned)
- `POST /api/resource-servers` / `PUT` URI collision with reserved namespace → 409 `resource_uri_reserved`
- `POST /api/resource-servers/{id}/disable` and `/enable` (or PATCH active)
- `GET/POST/PUT/DELETE /api/resource-servers/{id}/client-grants`: `DELETE` is a soft revoke (`status=revoked` tombstone, never physical delete while the Resource Server exists); `POST`/`PUT` create a grant or explicitly re-grant a revoked row (`status=active`, fresh scopes/flags, cleared revocation fields, audit `granted`/`regranted`); revoked tombstones remain on `GET` with status so admins can see and re-grant them; `any_client` is never a fallback after revocation.
- `POST/DELETE /api/resource-servers/{id}/introspection-client` (link/unlink/create dedicated)
- Scopes can be included in create/update payload or dedicated subresource; validate names/descriptions.

### 4.3 RBAC

- New permissions **`resource_servers.read`** and **`resource_servers.manage`**, seeded into the `Authglow Administrator` role and visible in the role editor.
- Read operations accept `resource_servers.read` or `admin.read`; mutations require `resource_servers.manage` (no role bypass).
- Existing `clients.manage` does not implicitly grant resource server management.

### 4.4 Audit events

Add/update typed events and metadata (no tokens/secrets):

- Resource Server admin: created/updated/enabled/disabled/deleted, with `resource_server_id`, `resource_uri`, `name`, `kind`, `changed_fields`.
- Client grant: granted/updated/regranted/revoked with resource + client + scopes + flow flags (regrant is a distinct audit action after revocation).
- Introspection client linked/unlinked.
- Assist existing OAuth token/refresh/revoke/consent/device/client-credentials events with `resource_server_id` / `resource_uri`; introspected token `client_id`, caller, active, token type (not the token).
- Audit authorization/token/refresh/introspection denials caused by resource policy (`invalid_target`, `invalid_scope`, inactive resource, revoked grant/consent) without leaking secrets.
- CIMD resolution/fetch/policy failures and metadata changes (structured fields only, never document bodies/headers).

---

## 5. End-user consent experience

- Resource-bound consent screen adds a **resource card** above the scope list:
  - Resource name
  - Host plus expandable full canonical URI
  - Description
  - Policy / terms / privacy links when configured
  - Admin-configured logo or monogram fallback (never hotlink untrusted CIMD logos)
- Scope list uses the Resource Server's scope `display_name`/`description` with generic fallback in bound flows.
- Show the client identity (`client_id` hostname for CIMD / client name) and redirect URI hostname prominently; for loopback redirects show the hostname clearly.
- "Remember" copy refers to **this application and this resource** in bound flows.
- Consent storage/revocation per (user, client, resource) as in §2.4; user-facing and admin Consents pages show resource name/URI and allow revocation. Legacy consent flows without resource remain unchanged.
- Revoking/reducing bound consent affects refresh/renewal immediately and makes bound introspection return `active:false` when token scopes are no longer covered (no partial scope); offline JWT access tokens remain valid only until expiry (§3.8, §13.9). Legacy revocation behavior is unchanged.

---

## 6. OAuth Playground and verification surfaces

- Targeted resource-bound support in existing Playground (no full MCP client/simulator). Selecting/sending `resource` activates bound mode; without resource existing flows remain legacy.
- Shared **Resource Server picker** (name + canonical URI, suggested scopes, plus **Custom URI** option for negative testing) used in:
  - Authorization Code (optional resource in authorize URL and token request)
  - PKCE (same)
  - Client Credentials (optional; when present requires explicit grant)
  - Refresh Token (retain/display bound resource; legacy refresh stays legacy)
  - Introspection (resource context + linked confidential client)
- OIDC Discovery flow also displays RFC 8414 metadata and CIMD support flag.
- Token/response panel highlights `typ`, `aud`, `client_id`, `azp`, `scope` and adds **Verify with JWKS**: fetch `/.well-known/jwks.json`, verify RS256 signature, `iss`, `exp`, JOSE header `typ` (`at+jwt`/`application/at+jwt`) and `aud` equality with selected Resource Server; show pass/fail reasons (including rejection of `typ=JWT`/missing `typ` and tokens carrying `cnf`). Bound token claims only; legacy output unchanged.
- Other flows unchanged; Generic Request keeps free-form parameters. First-party dashboard client stays internal.

---

## 7. Self-hosted deployment constraints

- No non-standard relaxations: `resource_uri` HTTPS only (loopback HTTP only explicit dev mode); CIMD SSRF protections always enforced even if host is allowlisted; homelab MCP servers must be exposed over HTTPS/tunnel.
- AS endpoints/issuer HTTPS outside localhost; TLS terminates at AuthGlow/proxy as configured. Document short token lifetimes as offline-revocation bound; introspection for immediate liveness where configured (bound introspection is all-or-nothing, §3.8).
- Behind a reverse proxy with a path prefix, configure `issuer` with the external prefix and route/forward both RFC 8414 and OIDC well-known URLs plus API endpoints under it (§3.1); issuer/endpoints must not be derived from forwarded headers.

---

## 8. Compatibility, breaking changes and migration

1. **Additive / opt-in**
   - Resource binding activates only when `resource` is present on authorization/PAR/device/client_credentials or already bound on code/device/refresh.
   - Flows without `resource` keep current OIDC login, `/oauth2/userinfo`, M2M `client_credentials`, refresh rotation and DCR behavior (except the breaking hardening below).
   - Existing access/refresh tokens and auth codes stay legacy; no backfill; existing refresh tokens remain valid and legacy until normal expiry/revocation.
   - First-party internal clients keep internal audience profile.
   - Legacy DPoP-bound clients/flows keep existing DPoP behavior (`cnf`, `DPoP` token type); resource-bound flows are Bearer-only and reject DPoP-bound clients/proofs (§13.7).
2. **Breaking hardening (separate changelog entries and migration notes)**
   - DCR anonymous registration public-only (§3.9): new confidential DCR registrations rejected; existing repository clients remain manageable unless admins change them.
   - PKCE S256 mandatory for all authorization-code clients (§3.11): plain/missing rejected at authorize/PAR; clients must migrate.
   - `client_credentials` tokens no longer authenticate AuthGlow's own `/api/*` gate even though legacy tokens keep `aud=authglow-internal` (§3.5/§3.6): they carry the reserved `client_id` claim and the gate rejects `aud=authglow-internal` + `client_id`; pre-existing in-flight tokens remain accepted only until `exp`; external M2M token consumption otherwise unchanged.
   - Resource-bound tokens are new-format only (`typ=at+jwt`, `aud=resource_uri`, resource-only scope); resource servers must validate `iss`/`aud`/`typ` and reject ID tokens and bound-audience tokens with `cnf`; FastMCP users must use the wrapper verifier (§9.1/§13.8).
   - Resource-bound flows reject DPoP-bound clients and DPoP proofs with `invalid_request`; such clients must use a legacy flow or disable DPoP for bound/MCP use.
3. **Migration notes**
   - MCP/third-party resource clients: register Resource Server, send canonical `resource` on authorize/PAR/device/token/refresh, consent per resource, validate `aud`/`typ` and reject `cnf` in offline verifiers.
   - Legacy OIDC clients: no `resource` needed; keep using ID token/`/userinfo` as today (with `typ=at+jwt`/`application/at+jwt` rejected).
   - Legacy M2M: no `resource` needed; tokens keep current external behavior but cannot call AuthGlow admin APIs.
   - DCR/PKCE: update clients to public registration (where applicable) and S256 before upgrading.
   - Resource URI lifecycle: deleted Resource Server URIs are permanently tombstoned and cannot be recreated or reused as client IDs; plan client/URI namespaces accordingly.
   - Reverse proxies: update `issuer` to the exact external URL including any path prefix and route both RFC 8414/OIDC well-known metadata paths (§3.1).
4. Spec/implementation includes:
   - Migration note for existing OAuth integrations (register Resource Server, send `resource`, validate `aud`/`typ` on resource server).
   - Breaking-change entry in `CHANGELOG.md`, split additive vs breaking.
   - Updates to flow docs (`authorization-code-pkce`, `par`, `refresh-token-rotation`, DCR, device, etc.) and product guide.

---

## 9. Deliverables

### 9.1 Runnable FastMCP example — `examples/mcp-fastmcp-authglow/`

```
examples/mcp-fastmcp-authglow/
  README.md                 # setup, AuthGlow Resource Server, DCR/CIMD, Inspector + OpenCode (both paths)
  .env.example              # AUTHGLOW_ISSUER, MCP_PUBLIC_BASE_URL, MCP_AUDIENCE, MCP_SCOPES
  requirements.txt          # fastmcp==4.2.12 (pinned)
  verifier.py               # TypEnforcingJWTVerifier wrapper (typ + cnf checks)
  server.py                 # FastMCP + RemoteAuthProvider + wrapper verifier
  fastapi_app.py            # optional FastAPI app.mcp(auth=...) variant using the same verifier
  test_token_validation.py  # positive/negative token validation matrix
```

**`typ` validation is mandatory and cannot be delegated to FastMCP's `JWTVerifier`:** FastMCP 4.2.12's documented `JWTVerifier` validates signature/issuer/audience/expiry/scopes but does not expose or enforce JOSE header `typ`. The example MUST wrap it with a `TokenVerifier` that rejects missing/other `typ` (including a correctly signed token with valid `iss`/`aud` but `typ=JWT`) and rejects tokens carrying `cnf` before treating them as valid Bearer tokens. During implementation, verify the installed `fastmcp==4.2.12` source; the wrapper and negative test remain mandatory even if the library later adds `typ` enforcement.

Verified configuration baseline:

```python
import jwt
from fastmcp import FastMCP
from fastmcp.server.auth import AccessToken, RemoteAuthProvider, TokenVerifier
from fastmcp.server.auth.providers.jwt import JWTVerifier
from pydantic import AnyHttpUrl

ACCEPTED_TYP = {"at+jwt", "application/at+jwt"}


class TypEnforcingJWTVerifier(TokenVerifier):
    """Reject missing/wrong JOSE typ (e.g. ID tokens) and DPoP-bound cnf tokens."""

    def __init__(self, inner: JWTVerifier) -> None:
        self._inner = inner

    async def verify_token(self, token: str) -> AccessToken | None:
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError:
            return None
        typ = header.get("typ")
        if not isinstance(typ, str) or typ.lower() not in ACCEPTED_TYP:
            return None
        access = await self._inner.verify_token(token)
        if access is None or "cnf" in (getattr(access, "claims", None) or {}):
            return None
        return access


verifier = TypEnforcingJWTVerifier(
    JWTVerifier(
        jwks_uri=f"{ISSUER}/.well-known/jwks.json",
        issuer=ISSUER,
        audience=AUDIENCE,       # canonical resource URI = MCP_PUBLIC_BASE_URL + /mcp
        algorithm="RS256",
    )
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

`test_token_validation.py` MUST include: valid AuthGlow bound token accepted; `typ=application/at+jwt` accepted; correctly signed token with `typ=JWT`, missing `typ`, or another `typ` rejected; wrong/absent `aud`, wrong `iss`, expired, bad signature, missing scope rejected; token carrying `cnf` rejected; legacy token without `resource` (`typ=JWT`, `aud=client_id`) rejected; token for another Resource Server rejected.

### 9.2 Product guide — `docs/product/guides/mcp/`

Must cover:

1. Architecture/roles (MCP client ↔ FastMCP resource server ↔ AuthGlow AS) and endpoints, including Protected Resource Metadata (RFC 9728) values (`resource` = canonical URI, `authorization_servers`, scopes without `offline_access`) and `WWW-Authenticate` challenges.
2. Prerequisites/config (`ISSUER` exact including any path prefix, reachability, scope `mcp:tools`, FastMCP version, wrapper verifier).
3. AuthGlow setup: Resource Server creation, immutable/tombstoned URI lifecycle, discovery URLs for the configured issuer (including path-prefixed deployments), DCR public client and opt-in CIMD, exact redirect URIs.
4. Server setup: `verifier.py` wrapper + `JWTVerifier` + `RemoteAuthProvider`, why `typ` validation is custom, scope enforcement placement, optional `app.mcp(auth=...)`.
5. Verification without a client (`curl` checks for OIDC + RFC 8414 discovery, PRM, 401/403 challenges, valid/invalid tokens including signed `typ=JWT` and `typ` missing, `cnf` token rejection).
6. MCP Inspector walkthrough and expected trace.
7. **OpenCode** client walkthrough (real-client acceptance gate) split into two explicit runs: **CIMD disabled → DCR fallback** and **CIMD enabled → CIMD URL client**; expected flow, evidence, and limitations if the pinned OpenCode version lacks CIMD (must be recorded, not silently skipped).
8. Failure-case table (wrong/absent `aud`, wrong `iss`, expired, bad signature, `typ=JWT`, missing `typ`, `cnf` present, missing scope, revoked-but-unexpired, introspection `active:false`, introspection unreachable fail-closed, JWKS unreachable).
9. Security notes (exact redirects, no token passthrough, HTTPS, no `offline_access` in PRM scopes, short TTL, audience mandatory, DPoP excluded from resource-bound v1 so bound tokens are Bearer-only with no `cnf`, no `grant_id` revocation cascade: revoked refresh/consent stops refresh and live introspection, already-issued offline JWT valid until `exp`, live-policy matrix §3.8 and no-partial introspection).
10. Legacy vs bound modes: ordinary OIDC login without `resource` + `/userinfo`; bound MCP flow with `resource`/PKCE S256; `/userinfo` rejection of `at+jwt`/`application/at+jwt`; CIMD client behavior; DCR public-only and PKCE migration; `client_credentials` boundary (cannot call AuthGlow APIs); legacy DPoP unchanged.
11. Migration note (from old `aud=client_id` expectations to resource-bound audience; additive vs breaking changes; URI tombstones/namespace reservation; reverse-proxy issuer path prefix; DPoP-bound clients cannot use bound flows).
12. Revocation and permission-change playbook (grant/consent/scope/client/user/resource disable, introspection vs offline JWKS trade-off, refresh `invalid_grant`, audit).

---

## 10. Implementation phases and gates

- [x] **MCP-AUTH-01 — Phase 1: Protocol and storage core**
  - Implement the resolved §13 decisions (bound lifetime, no `grant_id`, no bound introspection email/username, DCR default `none`, canonicalization/encoded-slash rejection, URI registry/tombstones + symmetric namespace guard, DPoP exclusion for bound flows, `typ` issuance, live-policy introspection/revocation matrix, path-aware discovery).
  - ResourceServer/Scope/ClientGrant models, `resource_uris` registry/tombstones, repositories (file + Postgres), migration `0014`, canonicalization helper, `ResourceUriNamespace` guard, `invalid_target` error.
  - Opt-in `resource` binding through authorize/SPA/PAR/device/consent/MFA/federation/codes/refresh/token/client_credentials; legacy path preserved when `resource` absent; no binding downgrade/upgrade; strict PKCE S256 all clients; strict scopes for bound flows.
  - `client_credentials` distinction from internal API gate: reserved `client_id` claim on legacy/bound client_credentials tokens; gate rejects `aud=authglow-internal` with `client_id` present (external legacy token behavior preserved).
  - RFC 9068 access-token claims (`typ=at+jwt`, `aud=resource_uri`, `client_id`, `azp`, resource-only scope, no `cnf`, Bearer token type, bound lifetime RS value else 15 min with client field ignored); legacy token and ID-token contracts preserved; JWT encoder per-token `typ` header; `/userinfo` boundary (reject `at+jwt`/`application/at+jwt`, resolve repository/first-party/CIMD audience); bound DPoP rejection before code/refresh consumption; introspection/revocation ownership and all-or-nothing live-policy semantics (bound introspection omits email/username, never partial scope; no `grant_id`); RFC 8414 + OIDC path-aware discovery metadata; DCR public-only hardening (omitted auth method = `none`) + rate limits + audit; resource audit fields.
  - **Gate**: automated protocol/security/unit/integration tests pass, including canonicalization vectors (including encoded `/`/`\`), URI tombstone/namespace symmetry tests, legacy compatibility regression tests, negative internal API `client_credentials` test, lifetime resolution tests, introspection PII-absence/no-partial/live-policy tests, revocation/permission event matrix tests, DPoP exclusion tests, `typ` issuance/validation tests, discovery path-prefix matrix tests, DCR default/confidential rejection tests, wrapper verifier contract (accepts bound token; rejects `typ=JWT`, missing `typ`, `cnf`, wrong-aud/legacy token), existing first-party/internal tests unaffected. DCR/PKCE breaking behavior covered by tests.
  - **Done** (`00600fb`, `c64c486`, `141bbd8`, `6836ec9`, `ac9ad77`, `c2eeaad`, `6ea1490`, `52d5a11`): Resource Server/scope/grant models and URI registry/tombstones (file + Postgres migration 0014), canonicalization/namespace guard, opt-in resource binding through authorize/PAR/device/consent/MFA/federation/code/refresh/client_credentials, legacy no-resource behavior preserved, bound RS256 `typ=at+jwt` tokens/lifetime, PKCE S256 and public-only DCR hardening, internal API `client_credentials` boundary, bound introspection live-policy matrix including refresh-revocation `refresh_revoked`, discovery path-prefix metadata, DPoP exclusion, admin `dpop_bound` persistence, strict-client optional-field omissions for discovery/DCR/token responses, and `/oauth2/userinfo` rejection of both bound `typ` variants. Verified with the selected backend suite (343 passed: resource-bound flow, grants/introspection, DCR, discovery, DPoP, OIDC/UserInfo, token/client-API/device/offline/internal-gate suites), `examples/mcp-fastmcp-authglow/test_token_validation.py` (20 passed), and `acceptance_matrix.py` (105 checks, 0 failures).

- [x] **MCP-AUTH-02 — Phase 2: CIMD opt-in**
  - CIMD resolver with feature flag/allowlist/open modes, URL validation, SSRF/DNS-rebinding-safe fetch, document/redirect/scope/auth-method validation, namespace collision rejection before fetch, cache/stale/error semantics, discovery flag, audit; storage hardening for URL client IDs; 40+ deterministic tests with mocked transport/DNS.
  - Legacy OIDC `/userinfo` audience resolution of CIMD clients uses the resolver (no outbound fetch when disabled).
  - **Gate**: CIMD test matrix passes (syntax, namespace collision with resource URI/tombstone before fetch, allowlist, SSRF, redirect, document, auth methods, cache, terminal vs transient, metadata-change consent/refresh/live introspection, DCR coexistence); CIMD disabled path has zero outbound fetch.
  - **Done** (`b52add9`): full `CIMDResolver` (strict raw URL validation, namespace collision guard before allowlist/fetch, SSRF-safe masked/pinned DNS+HTTP fetch with streamed 5 KiB cap, document/auth-method/redirect validation, validated-only cache with ETag/304, TTL clamp, single-flight, per-host backoff, stale-if-error and terminal-vs-transient errors), single protocol client resolver (persisted → first-party → CIMD → unknown) wired through authorize/PAR/token/device/consent/MFA/federation/userinfo/introspection, ephemeral client construction (no logo forwarding), metadata-change/mismatch consent+refresh invalidation with audit, CIMD admin settings metadata, loopback production guard, and hashed file consent keys. Verified with `python -m pytest tests/unit/test_cimd.py tests/integration/test_cimd_flows.py` and existing OAuth/OIDC/device/resource-bound/DCR/userinfo regression selections.

- [x] **MCP-AUTH-03 — Phase 3: Admin UI and consent UI**
  - Resource Servers admin section/form/grants/lifecycle/introspection client; RBAC permissions + role editor; audit log visibility; 409 URI collision/immutability errors and tombstone messaging.
  - Consent resource card, scope descriptions, client/redirect/loopback display, per-(user, client, resource) consent memory, Consents user/admin surfaces, revocation with live-policy effects; legacy consent flows unchanged.
  - Playground resource picker/custom URI in target flows, Introspection context, OIDC Discovery RFC 8414/CIMD flag, token claim highlights + Verify with JWKS (including `typ`/`cnf` checks); flows without resource remain legacy.
  - **Gate**: frontend unit tests + admin/consent/Playground manual verification; accessibility checks pass.
  - **Done** (`e13082b`, `ac9ad77`, `c2eeaad`, `e14899e`, `943a7d7`): Resource Servers admin UI (lifecycle, grants, introspection client, 409 URI/tombstone messaging), RBAC/audit visibility, per-resource consent card and connected/admin consents surfaces, Playground resource picker/custom URI/introspection/OIDC RFC 8414/CIMD flag/Verify with JWKS (`verifyJwt`, `JwtDecoder`, `ResourceServerPicker`) including `typ`/`cnf` checks, with legacy flows unchanged. Verified with targeted Vitest suites (13 MCP/playground/consent/admin files, 77 passed; 9-file verification selection, 50 passed), plus `npm run typecheck`, `npm run lint`, and `npm run build` all green, and backend consent/resource-server API tests (`tests/unit/test_consent_resource_surfaces.py`, `tests/unit/test_resource_server_api.py`, `tests/integration/test_resource_grants_introspection.py`).

- [x] **MCP-AUTH-04 — Phase 4: Example, guide, acceptance**
  - `examples/mcp-fastmcp-authglow/` (including mandatory `TypEnforcingJWTVerifier` wrapper), `docs/product/guides/mcp/`, flow docs updates, migration/changelog notes (additive vs breaking).
  - **Gate**: full acceptance evidence using FastMCP sample + MCP Inspector + **OpenCode** with **separate CIMD-off/DCR and CIMD-on runs**; automated CI green; spec invariants §11 and review gates §12 verified; map/destination closed.
  - **Done** (`728c7da`, `6ab628d`, `6ea1490`, `52d5a11`): runnable FastMCP example with mandatory `TypEnforcingJWTVerifier`, product guide and flow docs, migration/changelog notes split additive vs breaking, reproducible `acceptance_matrix.py` (105 PASS / 0 FAIL), and recorded real OpenCode v2.6.7 Scenario A (DCR fallback) and Scenario B (CIMD `registration=cimd`, no `/oauth2/register`, `ping` → `pong`) in [`acceptance-evidence.md`](../../../../docs/product/guides/mcp/acceptance-evidence.md). All §11.1 invariants, §12 review/traceability/lifecycle/interaction checks, and §13.1–§13.14 decisions are verified; documented residual limitations are recorded in the evidence file.

---

## 11. Acceptance criteria and test matrix

### 11.1 Normative invariants (acceptance)

1. `ResourceServer.resource_uri` is absolute HTTPS (loopback HTTP only explicit dev mode), canonical per §2.6 (including rejection of malformed escapes and percent-encoded `/`/`\`), immutable, and permanently registered in `resource_uris`. Deletion leaves a permanent tombstone; the URI is never reused and is reserved (active or tombstoned) against client IDs; client creation/update rejects IDs equal to reserved URIs and resource creation/update rejects colliding IDs/identifiers symmetrically. Binding is opt-in: nullable on legacy rows/transactions; every bound access token has `aud` exactly equal to the canonical URI.
2. No bound access token has `aud=client_id` or `aud=authglow-internal`; `client_id`/`azp` = requesting client. Legacy tokens keep existing audiences; legacy `client_credentials` carries reserved `client_id`. AuthGlow's `/api/*` gate accepts only `token_type=access` with `aud` in `{INTERNAL_AUDIENCE, first-party oauth2_client_id}` and rejects `aud=INTERNAL_AUDIENCE` when a `client_id` claim is present; legacy and bound `client_credentials` tokens (even with `aud=authglow-internal`) are rejected. Existing in-flight legacy `client_credentials` tokens without `client_id` expire at `exp` (migration window documented).
3. Bound access-token header has `typ=at+jwt` (RS256, active `kid`) and no `cnf`; response/introspection token type is `Bearer`; ID token remains `typ=JWT`, `aud=client_id`, `azp=client_id`. Resource servers validate RS256/JWKS `kid`, `iss`, exact `aud`, `exp`/`nbf`, scope, and `typ` in `{at+jwt, application/at+jwt}`, rejecting ID tokens, wrong/missing `typ` (negative test: valid signed token with `typ=JWT`), and tokens carrying `cnf`. `/oauth2/userinfo` rejects `typ=at+jwt` and `typ=application/at+jwt`.
4. `resource` is optional; its presence (or stored binding) selects bound mode. Within bound mode `resource` is mandatory across authorize/PAR/device/token/refresh and stored on the chain; missing/multiple/invalid/unknown/inactive/tombstoned/unauthorized/mismatch → `invalid_target`; no mode switching. Legacy flows without `resource` stay unchanged; first-party internal exempt. `/oauth2/userinfo` accepts legacy OIDC tokens only with valid non-Resource-Server audience (repository active client, first-party, or CIMD via resolver).
5. Bound scopes are unique per Resource Server, valid tokens, exclude OIDC standard scopes/`offline_access`/`admin`; effective scopes = RS allowed ∩ grant/policy ∩ consent; `OAuth2Client.allowed_scopes` does not gate resource scopes; unknown/unauthorized → `invalid_scope`. Legacy scope behavior unchanged.
6. PKCE S256 mandatory for all clients on authorization_code; non-S256 rejected at authorize/PAR. Bound `client_credentials` requires resource + active (non-revoked) explicit grant, no refresh token, `sub=client_id`, and is not blocked by `client_access_policy=disabled`; legacy client_credentials keep existing external behavior but cannot call AuthGlow APIs.
7. `any_client` still requires user consent and permits user-delegated bound flows only when no grant row exists for `(resource, client)` (never granted); an active explicit grant narrows `any_client`; a revoked grant tombstone denies all bound flows for that client/resource with no fallback to `any_client` until explicit admin re-grant; `restricted` requires an active grant; `client_access_policy=disabled` denies user-delegated flows only and does not block `client_credentials` with a valid active M2M grant; `is_active=false` blocks all flows including M2M; legacy client policy unchanged.
8. Bound consent stored/checked per (user, client, resource) with granted scopes; consent screen shows resource name/URI/description/policy links/scope descriptions + client/redirect host display; consent for one resource never covers another/legacy; `prompt=none` returns `consent_required` when missing. Legacy consent unchanged.
9. Bound introspection requires the Resource Server's linked confidential client; `active:true` only when the full live-authorized predicate (§3.8) passes; any failure returns `{"active":false}` 200 with no partial `scope`. Response includes `active`, `scope`, `client_id` (token client), `token_type=Bearer`, `exp`, `iat`, `sub`, `aud`, `iss`, `jti` and MUST omit `email`/`username` for bound tokens. Legacy introspection/revocation unchanged.
10. Access-token revocation ownership uses token `client_id` when the claim is present (bound tokens and `client_credentials`) and falls back to token `aud` for legacy access tokens without `client_id` (existing behavior); revocation of a legacy access token by its owning client actually invalidates it; unknown/foreign returns 200. No `grant_id` cascade in v1: refresh/consent/grant/scope/client/user/resource events follow the §3.8 matrix — bound introspection `active:false` (no partial scope), bound refresh `invalid_grant` with no rotation/consumption, new authorization per current policy (revoked grant tombstone → `invalid_target` with no `any_client` fallback; policy `disabled` affects user-delegated only), already-issued offline JWTs accepted until `exp` (documented). Bound access-token lifetime = RS override else 15 minutes (client field ignored, legacy unchanged); legacy refresh unchanged.
11. Audit captures Resource Server/grant/CIMD/token/refresh/revocation/introspection/consent events with resource context and denial reasons; no tokens/secrets.
12. JWKS public and serves active+verifying keys; discovery issuer matches `iss` exactly; RFC 8414 is served using the issuer path-insertion rule and OIDC Discovery under `<issuer>/.well-known/openid-configuration`; both documents are consistent across issuer with no path, single path, multiple path segments and reverse-proxy path prefix; wrong well-known variants return 404; endpoints/issuer never derive from Host/X-Forwarded headers; `client_id_metadata_document_supported` only when CIMD enabled.
13. DCR anonymous registrations are public-only: omitted `token_endpoint_auth_method` defaults to `none`, explicit shared-secret/confidential methods are rejected, no `client_secret` returned; PKCE/consent required, rate-limited/audited; CIMD opt-in protections and error semantics per §3.10; no outbound fetch when CIMD disabled; DCR/RFC 7592/CIMD enforce the symmetric URI namespace guard and never change `client_id`.
14. Existing first-party/internal flows, legacy OIDC login + `/userinfo`, legacy M2M `client_credentials` (external use), existing refresh tokens, legacy DPoP flows and ID-token OIDC behaviour pass existing tests; first-party dashboard remains internal audience.
15. Resource-bound (MCP) flows issue Bearer-only tokens with no `cnf`; `dpop_bound` clients and DPoP proofs are rejected with `invalid_request` in bound mode before code/refresh consumption; legacy DPoP behavior is unchanged (§13.7).
16. Grant states are unambiguous: never-granted (no row), active grant, and revoked tombstone (`status=revoked`) are distinct; revoking a grant never physically deletes it while the Resource Server exists, keeps the unique `(resource, client)` slot and blocks user-delegated and M2M flows with no `any_client` fallback until explicit admin re-grant; `client_access_policy=disabled` never blocks `client_credentials` with an active M2M grant, while `is_active=false` blocks it.

### 11.2 Automated CI tests (release gate)

- Backend unit/integration: resource canonicalization vectors (§2.6), including `%2F`/`%5C` rejection, `%2e%2e` dot-segment handling, malformed escapes, double-encoding/form-decoding boundary; RFC 8707 pipeline across all endpoints/grants (single distinct resource policy); strict scopes/PKCE; token claims/audience/`typ`/no-`cnf`/Bearer/lifetime; introspection all-or-nothing live policy; consent per resource; DCR hardening; RBAC/admin/audit; migration/repository contracts for file + Postgres.
- URI registry/namespace suite: permanent tombstone on delete, reuse rejected for create/update, tombstoned/active URI rejected as client ID on admin create/update, DCR, RFC 7592 and CIMD resolution (no fetch on collision), reverse-direction client-ID collision rejected on Resource create/update, concurrent create conflict, file + Postgres parity.
- Compatibility regressions: no-resource OIDC login + `/userinfo`; legacy refresh rotation/revocation; legacy `client_credentials` external use; existing DCR repository clients still manageable; legacy DPoP-bound flow unchanged.
- Legacy access-token revocation regression: an access token without `client_id` (`aud=client_id`) revoked by its owning OAuth client is actually invalidated/blacklisted (subsequent bearer use rejected), while a foreign client cannot revoke it and still receives 200 no-op.
- Negative/security boundary: `client_credentials` token (legacy `aud=internal` with `client_id` claim and bound `aud=resource`) rejected by `/api/*`; internal session token `aud=internal` without `client_id` still accepted; first-party session `aud=oauth2_client_id` still accepted; `/userinfo` rejects `typ=at+jwt` and `application/at+jwt`; `/userinfo` accepts active repository/first-party client and CIMD client via resolver when enabled; CIMD unresolved/disabled rejected.
- DPoP exclusion tests: bound authorize/PAR/device/token for a `dpop_bound` client or with DPoP proof header → `invalid_request`; no code/refresh consumed; no bound token contains `cnf`; bound response/introspection `token_type=Bearer`; legacy DPoP regression suite unchanged.
- `typ` tests: issued bound token header exactly `at+jwt`; legacy/ID tokens unchanged; Resource Server wrapper accepts `at+jwt` and `application/at+jwt`; rejects correctly signed token with valid `iss`/`aud`/`exp` but `typ=JWT`, missing `typ`, other `typ`, or `cnf`.
- Mode mismatch matrix (legacy↔bound across authorize/PAR/device/code/refresh) leaves code/refresh intact; DCR omits auth method → registers public `none` without secret, explicit confidential/shared-secret requests rejected; PKCE plain/missing rejected at authorize/PAR; bound client_credentials requires an active grant (revoked tombstone denied).
- Grant revocation / `any_client` suite: revoking an explicit grant under `any_client` denies user-delegated and M2M new authorization (`invalid_target`), makes introspection `active:false` with no partial scope, denies refresh `invalid_grant` with no rotation, and never falls back to `any_client`; the revoked row remains unique/tombstoned; explicit admin re-grant restores access and audits regrant; M2M without grant denied even under `any_client`; revoked tombstone does not block Resource Server deletion and is removed with tombstoned resource; file + Postgres parity.
- Client-access-policy applicability suite: with `client_access_policy=disabled` and an active `allow_client_credentials=true` grant, bound `client_credentials` issuance succeeds and existing M2M token introspects `active:true`; user-delegated authorize/PAR/device are denied `invalid_target` and user-delegated refresh `invalid_grant`; `restricted`/`any_client` without active M2M grant deny `client_credentials`; revoked grant denies M2M; `is_active=false` denies all flows including M2M; legacy no-resource `client_credentials` unchanged.
- Lifetime tests: bound token uses Resource Server override when set, else 15 minutes; `OAuth2Client.access_token_lifetime` ignored for bound tokens; `exp`, `expires_in` and audit match; legacy token lifetime unchanged.
- Introspection matrix tests: bound response omits `email`/`username`, omits `scope` on inactive, never partial; legacy response retains existing behavior; every row of the §3.8 event→outcome matrix tested for introspection, refresh (`invalid_grant`, no rotation) and offline JWT acceptance until `exp`; introspection caller linked-client requirement and fail-closed RS behavior.
- CIMD suite with mocked DNS/HTTP: URL syntax, namespace collision before fetch, allowlist/open/loopback policy, SSRF/DNS-rebinding/redirect/size/timeout/content-type, document/auth validation, redirect loopback matching, cache/TTL/stale/terminal/transient, metadata-change consent/refresh/live introspection, DCR coexistence.
- Discovery contract tests: OIDC + RFC 8414 equality, `CIMD` flag, path matrix (issuer without path, single path, multiple path segments, reverse-proxy path prefix with both forwarded-prefix and `root_path` deployment modes), spec-only well-known URLs (wrong variants 404), Host/X-Forwarded header cannot alter issuer/endpoints; JWKS contract against wrapper + FastMCP `JWTVerifier` positive/negative matrix.
- Frontend tests: authorize param forwarding (only when present), consent resource card/scope descriptions, admin Resource Servers form/grants/introspection link/409 URI conflict messaging, RBAC, Playground resource picker/custom URI/Verify with JWKS including `typ`/`cnf` rejection/OIDC RFC 8414 display.
- Sample FastMCP validation tests (RSA test key + local JWKS) for the full positive/negative matrix; test that legacy token without `resource` is rejected by MCP server due `aud` and `typ`; test `typ=JWT` valid-signature token rejected; test `cnf` token rejected.

### 11.3 Manual/scripted end-to-end acceptance (evidence required)

Using `examples/mcp-fastmcp-authglow/` + MCP Inspector + **OpenCode**. Run and record the two CIMD/DCR scenarios **separately**:

1. Legacy smoke test first: ordinary OIDC client without `resource` logs in and `/userinfo` returns 200; legacy M2M token works externally and gets 401 on `/api/*`; legacy DPoP smoke (if configured) remains unchanged.
2. Start AuthGlow, create Resource Server (`kind=mcp_server`, canonical URI `http://localhost:<port>/mcp` in dev or HTTPS), scopes `mcp:tools`; verify URI immutability and (in a disposable environment) deletion tombstone rejects URI reuse/client-ID reuse.
3. Discovery checks: OIDC + RFC 8414 at the exact RFC URLs, `jwks_uri`, PKCE S256, issuer match; repeat the discovery checks for an issuer with a path prefix behind a reverse proxy and confirm advertised endpoint URLs include the prefix.
4. **Scenario A — CIMD disabled (DCR fallback):** register via DCR with omitted auth method (expect public `none`, no secret; explicit confidential rejected) → authorize → consent resource card → code + PKCE → token with `aud=resource URI`, `typ=at+jwt`, no `cnf`, `token_type=Bearer`, lifetime RS override or 15 minutes; verify OpenCode/Inspector use DCR fallback (documented `/oauth2/register` request observed).
5. **Scenario B — CIMD enabled (actual CIMD):** with allowlist permitting the tested client's metadata host, run OpenCode (pinned version that supports CIMD) so it presents a URL `client_id`; confirm AuthGlow fetches/validates the document, no `/oauth2/register` call occurs, client is ephemeral, then complete authorize/consent/PKCE/token with the same bound token claims. If the tested OpenCode version does not support CIMD, record this as a verification gap and prove the AS CIMD path with MCP Inspector/a scripted CIMD client; do **not** claim OpenCode CIMD compatibility from the DCR run. Also verify DCR remains available as fallback while CIMD is enabled.
6. MCP conformance/negative checks: MCP Inspector and OpenCode connect to FastMCP server; tools/list succeeds; missing scope yields 403 `insufficient_scope`; wrong audience/expired/bad signature/`typ=JWT`/missing `typ`/token with `cnf` rejected 401; PRM exposes correct `resource`, `authorization_servers`, scopes without `offline_access`; `/userinfo` rejects the MCP token and bound admin subject token gets 401 on `/api/*`.
7. Live policy/revocation evidence: refresh rotation keeps resource binding; exercise each §3.8 event (revoke refresh/consent, remove scope, revoke grant under `any_client` showing no fallback and admin re-grant restoring access, narrow active grant, `client_access_policy=disabled` denying user-delegated while an active M2M grant still mints/introspects `client_credentials` and `is_active=false` blocking M2M, disable client, disable user, disable/delete resource, revoke access token) showing introspection `active:false` with no partial scope, refresh `invalid_grant` without rotation, new authorization rejection, and offline JWT accepted only until `exp` (documented no-`grant_id` limitation); bound introspection via linked confidential client returns minimal claims without `email`/`username`; Playground Verify with JWKS passes/fails as expected including `typ`/`cnf`.
8. Record commands, screenshots/trace excerpts, scenario names (A/B), client IDs and results in PR/issue evidence.

### 11.4 Compatibility matrix

| Client | Role in acceptance |
|---|---|
| FastMCP 4.2.12 sample server + mandatory `TypEnforcingJWTVerifier` wrapper | Required sample/contract verification |
| MCP Inspector | Required interactive verification |
| OpenCode | Required real MCP client gate: separate CIMD-disabled/DCR run and CIMD-enabled/CIMD run; if pinned OpenCode lacks CIMD support record the gap and cover server-side CIMD with Inspector/scripted client |
| Other MCP clients (Claude Code, Claude Desktop, VS Code, Cursor, …) | Documented as not verified in this acceptance matrix |

---

## 12. Decision completeness and specification review gates

All §13 decisions are resolved and recorded below. Any change to scope or normative rules requires reopening the map ticket. A specification change is not complete until the gates in §12.1 and the traceability/lifecycle checks in §12.2–§12.4 pass; adding an explanatory note without a decision, verification requirement and applicable test does not close an issue.

### 12.1 Review gates (required before declaring the spec implementation-ready)

1. **Normative consistency:** every MUST/SHOULD/MAY is checked against the cited normative source (MCP Authorization 2026-07-28, RFC 8707, RFC 9068, RFC 8414, RFC 9207, RFC 9728, RFC 7662, RFC 7009, RFC 8252, RFC 9449, OIDC Discovery/Core, CIMD draft). Deliberate stricter local policies are stated as such with the RFC error they use (for example single distinct `resource` under RFC 8707 §2 and `invalid_target`).
2. **Internal consistency:** no contradiction between requirements, data model, API, algorithms, examples, code snippets and test vectors. Every change to a rule updates all references in the same edit (for example canonicalization rule ↔ vectors ↔ implementation notes ↔ tests).
3. **Security completeness:** every declared security control names its exact enforcement point (module/handler/service/example verifier) and at least one positive test plus one negative rejection test. A control with no enforcement point or no negative test is not accepted.
4. **Implementation completeness:** every relevant behavior resolves to an unambiguous implementation decision: error code/status, evaluation order, storage/transaction semantics, precedence rules, response shape, and behavior when a dependency fails (fail-open vs fail-closed stated explicitly).
5. **Negative testing:** for every security-relevant requirement there is a test proving rejection of the invalid behavior (including correctly signed but wrong-`typ` tokens, encoded-slash URIs, tombstoned URI reuse, namespace collisions, mode switching, bound DPoP attempts, stale/removed scopes, unauthorized introspection callers, SSRF/redirect cases, path-prefix discovery misuse).
6. **Lifecycle consistency:** for each entity verify create, update, disable/revoke and delete/expire behavior and their effect on already-issued tokens, refresh tokens, introspection, consent, audit and namespace reuse (§12.3).
7. **Cross-component scenario check:** actively try combinations where two individually correct components produce an unsafe or non-conformant result; the required review scenarios and expected outcomes are listed in §12.4.
8. **Evidence:** each security/boundary row in §12.2 is backed by an automated test named in §11.2 or a manual acceptance step in §11.3; unresolved limitations are explicitly recorded as limitations, not silently implied.

### 12.2 Security traceability matrix (security-critical controls)

| Control | Normative source | Enforcement point | Positive test | Negative test |
|---|---|---|---|---|
| Resource URI canonicalization and single-resource policy | RFC 8707 §2, RFC 3986 §5.2/6.2, §2.6 | shared canonicalizer at admin create/update, authorize, PAR, device, token, refresh | §2.6 positive vectors | encoded `/`/`\`, `%00`, malformed escapes rejected; multiple distinct `resource` → `invalid_target` |
| URI immutability, tombstone and symmetric namespace | §2.6, §13.6 | `resource_uris` registry; `ResourceUriNamespace` guard; client resolver | create/delete/tombstone, resource/client distinct names | reuse of tombstoned URI rejected; client ID equals active/tombstoned URI rejected on admin/DCR/RFC 7592/CIMD; reverse collision rejected; CIMD no fetch on collision |
| Resource binding propagation and no mode switch | RFC 8707, MCP 2026-07-28, §2.7/§3.2–3.5 | authorize, PAR, device, consent/MFA/federation, codes, refresh, token handlers | bound chain succeeds; legacy chain unchanged | missing/mismatched/invalid/inactive/unauthorized `resource`, legacy↔bound switch → `invalid_target`; code/refresh intact |
| Bound token claims, audience and lifetime | RFC 9068, RFC 8707, §3.6/§13.1 | token minting (`aud`, `client_id`, `azp`, scope, lifetime, `typ`) | valid bound token has exact `aud`, resource-only scope, RS lifetime/15 min | `aud=client_id`/legacy token rejected by MCP verifier; client lifetime ignored; no `email` leak |
| JOSE `typ` and ID-token isolation | RFC 9068 §2.1, §3.6/§13.8 | token minting, FastMCP wrapper verifier, `/oauth2/userinfo` | `at+jwt` issued/accepted, `application/at+jwt` accepted | correctly signed valid-claim token with `typ=JWT`, missing/other `typ` rejected; ID token rejected by RS; `/userinfo` rejects `at+jwt` variants |
| DPoP exclusion for bound flows | RFC 9449, §13.7 | bound authorize/PAR/device/token handlers, introspection response, example verifier | bound flow Bearer, no `cnf`, legacy DPoP tests pass | `dpop_bound` client or `DPoP` proof in bound mode → `invalid_request` before code/refresh consumption; `cnf` token rejected by offline RS |
| PKCE S256 | OAuth 2.1/MCP, §3.11 | authorize/PAR | S256 accepted | `plain`/missing rejected at authorize/PAR |
| Live policy for scopes/grants/consent/user/client/resource | §3.8/§13.9 | introspection service, refresh handler, token handler | active token under unchanged policy | every §3.8 event row: introspection `active:false` no partial scope; refresh `invalid_grant` no rotation; new authorization rejected |
| Grant state and policy applicability | §2.3/§2.7/§3.8/§13.13/§13.14 | grant service/API, authorize/PAR/device/token handlers, refresh and introspection | active grant under policy `disabled`: M2M allowed; never-granted `any_client`: user-delegated allowed, M2M denied | revoked grant tombstone under `any_client` denies all flows (no fallback) until admin re-grant; policy `disabled` denies user-delegated only; `is_active=false` denies M2M too |
| Revocation ownership | RFC 7009, §3.8 | revocation endpoint | owner revokes token/refresh | foreign client 200 no-op; legacy access token owner revoke actually blacklists |
| DCR public-only and CIMD fetch safety | MCP 2026-07-28, RFC 7591, §3.9/§3.10 | registration handler, CIMD resolver/fetch | omitted auth method → public `none`; allowlisted fetch succeeds | confidential DCR rejected; SSRF/DNS rebinding/redirect/size/timeout/content-type/loopback policy rejected; CIMD disabled zero fetch |
| Discovery path and issuer integrity | RFC 8414 §3, OIDC Discovery, §3.1/§13.10 | metadata builder and well-known routes | issuer no path/single path/multi path/proxy prefix served correctly | wrong well-known URL 404; Host/`X-Forwarded-*` cannot alter issuer/endpoints |
| Userinfo and internal API token boundaries | §3.5/§3.6 | `/oauth2/userinfo`, `is_internal_access_token`/API gate | legacy OIDC token and internal session accepted | `at+jwt` rejected at userinfo; legacy/bound `client_credentials` rejected by `/api/*` |
| Consent isolation and storage | §2.4/§5 | consent storage/check and revocation surfaces | per-(user,client,resource) consent remembered; fewer scopes no re-prompt | cross-resource/legacy consent never covers; deny stores nothing; revoke/reduce blocks refresh/introspection |

### 12.3 Lifecycle consistency matrix

| Entity | Create | Update | Disable / revoke | Delete / expire |
|---|---|---|---|---|
| Resource Server | canonical URI inserted into `resource_uris` active in same transaction; URI namespace checked | mutable metadata/scopes/policy/lifetime/introspection client; URI change rejected `resource_uri_immutable`; `client_access_policy=disabled` affects user-delegated flows only | `is_active=false` (Disable) blocks all flows including M2M new auth/refresh and makes introspection `active:false`; existing offline JWTs until `exp` | delete only if no active consents/grants; revoked grant tombstones removed with resource; URI row permanently `tombstoned`; never reusable |
| Resource Server scope | unique valid token scope; OIDC/reserved excluded | display/description editable; removal does not rewrite tokens | removal makes affected tokens introspection-inactive and refresh `invalid_grant` | no separate delete that frees URI/namespace |
| Client grant | unique `(resource, client)`; scopes subset RS scopes; at least one flow flag; initial `status=active` | active grant narrowing updates live policy immediately; widening does not widen existing consent; explicit admin regrant transitions revoked→active with fresh scopes/flags and audit | revoke = soft tombstone `status=revoked` (row preserved, slot unique); blocks all flows including user-delegated under `any_client`; affected tokens introspection-inactive | row is never physically deleted while Resource Server exists; removed only with Resource Server deletion (URI permanently tombstoned); audit retained |
| Bound consent | stored only on approval keyed `(user, client, resource)` | additional scopes re-prompt delta; fewer scopes do not re-prompt | reduce/revoke triggers live policy; `prompt=none` returns `consent_required` when missing | deny stores nothing; revoked consent can only be recreated by new consent |
| OAuth client | namespace guard before persistence; DCR public-only hardening | client metadata update; `client_id` immutable; namespace guard on any ID path | disable blocks new auth/refresh and makes introspection `active:false` | delete blocks refresh/introspection; legacy tokens until `exp`; resolver fail-closed on collision |
| Refresh token / family | issued only with `offline_access`, bound/legacy mode stored | rotation preserves binding; explicit narrowing only to currently allowed+consented scopes | reuse detection/revocation blocks future refresh; live checks before rotation | expiry/replacement cleanup; no mode/resource upgrade |
| Access token | bound: `typ=at+jwt`, exact `aud`, no `cnf`, Bearer, lifetime RS override else 15 min | not updated | RFC 7009 `jti` blacklist or live policy events; introspection all-or-nothing | `exp`; offline verifier residual window documented; no `grant_id` cascade v1 |
| Resource URI tombstone | inserted active with Resource Server | immutable canonical string | — | transitioned to `tombstoned` on Resource Server delete; never deleted; blocks resource/client reuse |

### 12.4 Reviewed cross-component scenarios (required checks)

- A CIMD URL `client_id` equals an active or tombstoned Resource URI → rejected as unknown before fetch; a client created by admin/DCR/RFC 7592 with that exact ID is rejected.
- Tombstoned Resource URI after delete → cannot recreate resource, cannot become client ID, old offline tokens expire naturally, introspection cannot be active.
- A `dpop_bound` client requests `resource` → rejected with `invalid_request` before consent/code/refresh consumption; same client without `resource` keeps legacy DPoP behavior.
- Correctly signed JWT with valid `iss`/`aud`/`exp` but `typ=JWT` (or missing `typ`) reaches the MCP resource server → wrapper rejects 401; a token with `cnf` is rejected by offline Bearer verification.
- Scope removed or grant narrowed while a bound token is unexpired → introspection returns `{"active":false}` without partial scope; refresh returns `invalid_grant` without rotation; offline verifier accepts only until `exp` (documented).
- Explicit grant on an `any_client` resource is revoked → the revoked tombstone denies user-delegated and M2M new authorization, refresh and introspection with no fallback to `any_client`; only explicit admin re-grant restores access.
- `client_access_policy=disabled` with an active `allow_client_credentials=true` grant → M2M `client_credentials` issuance and introspection remain valid; user-delegated flows are denied/blocked; Resource Server `is_active=false` blocks M2M too.
- Consent revoked while an offline token is unexpired → introspection `active:false`, refresh blocked, offline residual documented.
- CIMD metadata security-relevant change while refresh/consent exist → fresh consent required, existing consent no longer live-valid, refresh revoked, audit recorded.
- Discovery behind reverse proxy with path prefix and spoofed Host/`X-Forwarded-*` → issuer/endpoints come from configured `issuer`; RFC well-known paths work, non-spec variants 404.
- RFC 8707 request with repeated distinct `resource` values → deterministic `invalid_target` (explicit v1 policy, documented).
- User disabled vs RBAC permission removed → disabled user triggers live introspection/refresh failure; RBAC role reduction affects admin APIs only and does not silently change bound MCP scopes.

---

## 13. Resolved decisions (v1)

### 13.1 Access-token lifetime resolution / 15-minute default

- **Decision:** for resource-bound tokens, use the Resource Server `access_token_lifetime` when set; otherwise use **15 minutes**. Ignore `OAuth2Client.access_token_lifetime` for bound tokens. No migration; legacy tokens keep current behavior.
- **Consequences:** bound minting must actually apply the resolved lifetime to `exp`, `expires_in` and audit metadata; the 15-minute default is reachable and covered by tests. No change to the legacy global lifetime.

### 13.2 Stable grant identifier (`grant_id`)

- **Decision:** do not introduce a token `grant_id` in v1 (the admin `ResourceServerClientGrant.grant_id` remains an entity id only).
- **Consequences:** revoking a refresh token or consent stops future refresh and live introspection, but an already-issued access token remains valid until its `exp` for verifiers that only check the signature/offline JWTs. This limitation must be documented in the product guide and security notes; no `grant_id` schema/claim/migration is added.

### 13.3 `email`/`username` in introspection

- **Decision:** omit `email` and `username` from resource-bound introspection responses. The MCP server identifies the user by `sub`. Legacy introspection behavior is unchanged.
- **Consequences:** bound response contains only the required RFC 7662 fields (`active`, `scope`, `client_id`, `token_type`, `exp`, `iat`, `sub`, `aud`, `iss`, `jti`); adding PII later is a compatible extension. Tests assert absence for bound tokens and unchanged legacy responses.

### 13.4 Default `token_endpoint_auth_method` in DCR

- **Decision:** when `token_endpoint_auth_method` is omitted, default to `none` (public client, no secret returned). Explicit requests for confidential/shared-secret auth methods are rejected for anonymous DCR.
- **Consequences:** clients omitting the field register without friction and receive no `client_secret`; RFC 7591 default `client_secret_basic` is not used for anonymous DCR; existing repository clients remain manageable; tests cover omitted → `none` and explicit confidential rejection.

### 13.5 Canonical resource URI percent-encoding rule

- **Decision:** reject percent-encoded `/` (`%2F`/`%2f`) and `\` (`%5C`/`%5c`) anywhere in the resource path, plus malformed escapes and encoded NUL/controls; never normalize these to uppercase. Decode only unreserved characters (single pass), apply RFC 3986 dot-segment removal, and uppercase remaining escape hex digits. Replace the old contradictory vector `a%2fb → a%2Fb` with an invalid case; add positive/negative vectors in §2.6.
- **Rationale/consequences:** different URI parsers, reverse proxies and routers decode `%2F`/`%5C` at different stages, so accepting and uppercasing them creates ambiguous resource identity. Rejecting them keeps canonical identity unique; clients cannot reference a resource containing an encoded slash in v1. OAuth query/form decoding happens once before canonicalization, and any remaining encoded slash/backslash in the parameter value is rejected. Canonicalizer tests and admin/PAR/authorize/token/refresh entry points share one helper.

### 13.6 Permanent Resource URI registry, tombstones and symmetric namespace reservation

- **Decision:** add `resource_uris` (`canonical_uri` PK, `active|tombstoned`, `resource_server_id`, timestamps/tombstone actor) in migration 0014 with file-repository parity. Insert active on create in the same transaction; never delete a registry row; on allowed Resource Server delete transition to `tombstoned`. Enforce symmetric namespace checks through one `ResourceUriNamespace` guard at Resource Server create/update, `OAuth2ClientStorage.create_client`/`update_client`, DCR/RFC 7592/admin client paths and the client resolver; reject collision with 409 `resource_uri_reserved` and URI mutation with 409 `resource_uri_immutable`; CIMD rejects colliding URL client IDs before any fetch/resolution.
- **Consequences:** UNIQUE on live rows alone can no longer free a URI; tombstoned URIs remain reserved forever for both resources and client IDs; lookup of tombstoned resource returns `invalid_target`; old offline tokens remain until `exp`; file and Postgres contract tests cover reuse, reverse collision, CIMD collision and concurrent create.

### 13.7 DPoP excluded from resource-bound/MCP v1

- **Decision:** resource-bound tokens are Bearer-only: no `cnf` claim, token-endpoint response `token_type=Bearer`, bound introspection `token_type=Bearer`. Bound flows reject `dpop_bound=true` clients and `DPoP` proof headers with `invalid_request` before consuming codes/rotating refresh tokens; no silent downgrade. Legacy non-bound DPoP behavior remains unchanged.
- **Consequences:** avoids declaring a `cnf`-bound security feature without a complete DPoP-aware MCP resource-server verification path (FastMCP `JWTVerifier` does not validate DPoP proofs/`cnf.jkt`/`ath`/`htm`/`htu`). Offline bound verifiers additionally reject tokens containing `cnf`. Future DPoP support for MCP requires a documented verifier/example validating signature, `htu`/`htm`/`ath`, `cnf.jkt` match and replay, plus negative tests, before AuthGlow may issue `cnf`-bound tokens for resources.

### 13.8 JOSE `typ` enforcement and FastMCP wrapper

- **Decision:** AuthGlow issues bound tokens with JOSE header `typ=at+jwt`; Resource Servers accept `at+jwt` or `application/at+jwt` (case-insensitive) and reject missing `typ`, `typ=JWT` (including ID tokens) or other values. FastMCP 4.2.12's documented `JWTVerifier` does not enforce `typ`, so the runnable example MUST include `TypEnforcingJWTVerifier` wrapping `JWTVerifier` (and rejecting `cnf` tokens) for all FastMCP/FastAPI example paths.
- **Consequences:** negative test with a correctly signed token having valid `iss`/`aud`/`exp`/scope but `typ=JWT` must be rejected; missing/other `typ` rejected; `application/at+jwt` accepted; `/oauth2/userinfo` rejects both `at+jwt` variants. Verify installed FastMCP source during implementation; wrapper and tests remain mandatory regardless.

### 13.9 Live-policy semantics for revocation, permission changes and introspection

- **Decision:** bound introspection and refresh evaluate the full live-authorized predicate in §3.8 before returning success/rotating. Any failed check (expired/blacklisted token, wrong `typ`/`aud`/`iss`, resource `is_active=false`/tombstoned, client/user disabled, revoked grant tombstone (no `any_client` fallback), narrowed active grant/flow disallowed, `client_access_policy=disabled` on user-delegated only, consent revoked/reduced, scope removed from Resource Server, token `cnf` present, wrong/unlinked caller) yields introspect `{"active":false}` 200 with **no partial `scope`** and refresh `invalid_grant` without consuming/rotating the refresh token. Already-issued offline JWTs remain valid until `exp` for JWKS-only verifiers (documented residual, bounded by 15-min default). RBAC permission reductions do not change bound MCP scopes; user-level reduction means account disabled/deleted or consent reduced/revoked. Resource Servers needing immediate liveness MUST introspect, treat `active:false` as 401 `invalid_token`, and fail closed on introspection errors.
- **Consequences:** the §3.8 event→outcome matrix is normative and covered by automated tests for every row (offline, introspection, refresh, new authorization), including revoked-grant tombstone and policy-disabled M2M cases; guide documents offline residual vs introspection; no `grant_id` cascade v1.

### 13.10 Path-aware discovery with configured issuer as source of truth

- **Decision:** validate/configure `settings.issuer` once as canonical absolute HTTP(S) (HTTPS outside localhost), no query/fragment/userinfo/trailing slash, path prefix preserved. Serve OIDC Discovery at `<issuer>/.well-known/openid-configuration` and RFC 8414 using the §3 path-insertion rule (`https://host/.well-known/oauth-authorization-server[/path]` for no-path/path issuers). Serve only spec-defined well-known URLs (others 404); derive all advertised endpoints from issuer (including reverse-proxy prefix), never from Host/`X-Forwarded-*`. Support external prefix via forwarded path or ASGI `root_path`.
- **Consequences:** tests cover issuer without path, single path, multiple paths and reverse-proxy path prefix; both documents consistent with token `iss`/RFC 9207 `iss`/JWKS/endpoints; wrong well-known variants and spoofed host headers tested.

### 13.11 Dual CIMD/DCR MCP acceptance and RFC 8707 wording

- **Decision:** manual/scripted MCP acceptance has two separate required runs: (A) CIMD disabled proving DCR fallback (public `none`, no secret, `/oauth2/register` observed) and (B) CIMD enabled proving actual CIMD (URL client_id, metadata fetch, no registration call). If the pinned OpenCode version cannot do CIMD, record the gap and prove AS CIMD via Inspector/scripted CIMD client; DCR-only evidence cannot claim CIMD compatibility. Keep DCR fallback working with CIMD enabled.
- **Normative wording:** RFC 8707 §2 permits repeated `resource` values/multiple targets; v1 accepting only one distinct canonical resource and returning `invalid_target` is an explicit local policy, not an RFC prohibition; both auth and token requests are covered; PRM RFC 9728 checks included in acceptance.
- **Consequences:** separate evidence files/trace entries for A/B; guide documents both; tests cover CIMD enabled/disabled flag and DCR coexistence; conformance audit notes local policy.

### 13.12 Specification review process

- **Decision:** adopt the six review axes plus cross-component scenario check in §12.1, maintain the §12.2 security traceability matrix (control → normative source → enforcement point → positive/negative test), keep the §12.3 lifecycle matrix and §12.4 interaction scenarios current whenever behavior changes.
- **Consequences:** a spec change is only implementation-ready when every security control has an enforcement point and negative test, every MUST/SHOULD/MAY citation is consistent, and test vectors/examples/decisions are updated in the same edit; notes without decisions do not close feedback items.

### 13.13 Grant revocation is a permanent tombstone until explicit administrative re-grant

- **Decision:** `ResourceServerClientGrant` has `status` (`active|revoked`) plus `revoked_at`/`revoked_by`/optional `revoked_reason`; unique `(resource_server_id, client_id)` covers both. Revoking (admin `DELETE`) sets `status=revoked` and keeps the row/scopes/flags as a historical tombstone; it is never physically deleted while the Resource Server exists and is never automatically reactivated. Only an explicit admin `POST`/`PUT` re-grant transitions it back to `active` with fresh scopes/flags and audit. Authorization resolves three states — never granted (no row), active grant, revoked tombstone — and a revoked tombstone denies all bound flows (user-delegated and `client_credentials`) until re-grant; the `any_client` user-delegated fallback applies only to never-granted. Live policy/introspection/refresh fail on revoked tombstones. Resource Server deletion is allowed with only revoked tombstones (no active consents/grants); tombstones are removed with the permanently tombstoned resource while audit remains.
- **Consequences:** closes the `any_client` escalation after grant deletion; `DELETE` grant endpoint becomes soft revoke; `GET` exposes revoked tombstones; tests cover revoke under `any_client` (new auth `invalid_target`, introspection `active:false` no partial scope, refresh `invalid_grant` no rotation), explicit regrant restoration, M2M denial, file/Postgres parity and audit; migration 0014 includes the new grant columns.

### 13.14 `client_access_policy=disabled` governs user-delegated flows only

- **Decision:** keep `client_access_policy` semantics limited to user-delegated flows (`authorization_code`, `device_code`, user-delegated `refresh`): `disabled` denies user-delegated authorization/refresh and makes user-delegated tokens introspection-inactive even when an active grant exists. `client_credentials` is governed solely by an active explicit grant with `allow_client_credentials=true`; `client_access_policy` (`restricted`/`any_client`/`disabled`) is not evaluated for `client_credentials`, so an active M2M grant remains mintable/live-introspectable when policy is `disabled`. `ResourceServer.is_active=false` remains the global disable and blocks all flows including M2M.
- **Consequences:** §2.1, §2.7, §3.5, §3.8 and §4.1 use identical conditional semantics; tests cover valid M2M under policy `disabled` (issuance + introspection `active:true`), denied user-delegated flows under `disabled`, denied M2M without active grant/with revoked grant, and `is_active=false` denying M2M; no other field meaning changes.

---

## 14. Implementation and acceptance closeout

- **Status:** implemented and acceptance-verified; all phases (MCP-AUTH-01…04) ticked above with Done notes and commit/test references.
- **Evidence:** [`acceptance-evidence.md`](../../../product/guides/mcp/acceptance-evidence.md) records the scripted 105-check matrix (105 PASS / 0 FAIL), scenario separation A (DCR fallback) and B (real CIMD), MCP Inspector CLI and real OpenCode v2.6.7 runs for both scenarios, legacy smoke first, discovery with path-prefix run, §3.8 live-policy/revocation matrix, Playground Verify with JWKS typ/cnf negatives, §11.1 invariants, §12 gates/lifecycle/interactions, §13.1–§13.14 decisions and the selected backend/FastMCP/frontend/typecheck/lint/build results.
- **Known residuals:** no `grant_id` cascade in v1 (offline JWT accepted until `exp`; live introspection/refresh are immediate, documented in guide §9/§13.2); legacy in-flight `client_credentials` tokens without the reserved `client_id` claim accepted by `/api/*` only until `exp` (migration window); other MCP clients (Claude Code/Desktop, VS Code, Cursor) are not verified in this matrix; Playwright E2E was not run for Playground Verify (covered by frontend unit/component tests).
