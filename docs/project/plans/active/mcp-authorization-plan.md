---
type: plan
status: ready
ids: MCP-AUTH-NNN
---

# AuthGlow as MCP Authorization Server — Implementation Specification

> **Status**: implementation-ready specification — all §13 decisions resolved; no production code written.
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
- Making PAR or DPoP mandatory in the MCP flow (both remain supported optional AuthGlow capabilities; DPoP `cnf` continues to be honoured when used).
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

- `OAuth2Consent` gains `resource_server_id` (nullable for first-party/internal/legacy) and `resource_uri` (canonical snapshot for display/audit).
- Resource-bound consent is keyed by **(user, client, resource_server_id)** with granted scopes. Consent for one resource never covers another or a legacy flow.
- Legacy consent (flows without `resource`) remains keyed as today and continues to work unchanged.
- Requesting new scopes for the same bound resource re-prompts for the delta; requesting fewer scopes does not re-prompt; denying stores nothing.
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

- `resource_servers`, `resource_server_scopes`, `resource_server_client_grants` tables.
- Nullable resource columns + indexes/FKs on consents, authorization codes, pushed authorization requests, device authorizations, refresh tokens, MFA/consent sessions; update consent uniqueness to include resource.
- Widen `client_id` columns for CIMD URL client IDs (see §2.8) and hash file-repository path keys that currently use raw `client_id` as filename.

### 2.6 Canonical resource URI (normative)

Validation and canonicalization apply **only when `resource` is present**. Absence of `resource` selects legacy mode and is not `invalid_target`, unless a stored bound grant/code/device/refresh requires it.

Reserve the resource-URI namespace: reject a `ResourceServer.resource_uri` that equals `authglow-internal`, the configured first-party `oauth2_client_id`, or an existing repository `client_id`; reject a CIMD/resolved client whose exact `client_id` equals a registered `resource_uri`.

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

1. **Select mode.**
   - If a `resource` parameter is supplied: canonicalize, dedupe, require exactly one distinct value; resolve active Resource Server; enter **resource-bound mode**. Missing/multiple/invalid/unknown/inactive → `invalid_target`.
   - If no `resource` is supplied and the transaction has no stored binding: stay in **legacy mode** with existing behavior.
   - If the transaction already has a stored binding (`AuthorizationCode`, device authorization, refresh token): require consistency with the stored mode/binding. Mismatch/missing on a bound transaction → `invalid_target`; a `resource` on a legacy transaction → `invalid_target` (no in-place upgrade).
2. **Legacy mode:** existing client/grant/policy/scope/consent/audience behavior is untouched (`aud=client_id` or internal, existing allowed scopes, OIDC scopes including `openid`, existing refresh rotation, `/oauth2/userinfo`).
3. **Bound mode — flow policy.**
   - User-delegated (`authorization_code`, `device_code`, `refresh`): `client_access_policy != "disabled"`.
   - Machine (`client_credentials`): explicit grant with `allow_client_credentials=true`; `any_client` never grants M2M.
4. **Bound mode — scopes.**
   - Explicit grant exists → require the relevant flow flag; allowed = `grant.scopes ∩ resource.allowed_scopes`.
   - No grant + user-delegated + `any_client` → allowed = `resource.allowed_scopes` (no `OAuth2Client.allowed_scopes` ceiling for resource scopes; DCR default `read` must not block MCP scopes).
   - Otherwise deny with `invalid_target` (client not allowed on resource).
   - Requested resource scopes outside `allowed` → `invalid_scope` (never silently drop).
5. **Bound mode — OIDC control scopes.** `openid`, `profile`, `email`, `phone`, `address`, `offline_access` are processed separately and are never emitted in the resource-bound access-token `scope`. The ID token keeps existing OIDC semantics; `/oauth2/userinfo` is not usable with a resource-bound access token (no `openid` scope).
6. **Consent.** User-delegated bound flows always require user consent unless explicitly exempt; `any_client` never bypasses consent. Legacy flows keep existing consent rules.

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

- Accept repeated `resource` form/query values. If present: canonicalize and enforce single distinct resource; enter resource-bound mode; missing/malformed/unknown/inactive/unauthorized → `invalid_target`. If absent: legacy mode with existing behavior; do not require a Resource Server for ordinary OIDC login.
- First-party internal clients remain on the internal profile and are not resource-bound.
- Validate client and `redirect_uri` before redirecting; after that, authorization errors (`invalid_target`, `invalid_scope`, etc.) use the normal OAuth redirect with `error`, `error_description`, `state` (if valid) and `iss`.
- Before redirect validation (invalid client/redirect), return the existing non-redirect JSON 400 error.
- In bound mode propagate `resource_server_id` / canonical `resource_uri` through consent, MFA, federation OAuth context and authorization-code creation. Legacy mode leaves these unset/null.
- Frontend authorize page forwards `resource` only when present into the authorize form, consent payload and MFA/federation continuations; absence must not change existing OIDC flow.

### 3.3 PAR (optional capability; carries `resource` when present)

- `POST /oauth2/par` accepts repeated `resource`. If present: validate/canonicalize at push time, persist binding on the pushed request. If absent: legacy PAR request, no resource columns.
- Pushed-request resolution restores the stored mode; a PAR request cannot override its binding.
- Invalid/unknown/unauthorized resource at PAR → `invalid_target` JSON error.

### 3.4 Device authorization

- Accept/validate/persist `resource` in device authorization when present; if absent: legacy device request. Enforce binding at token polling; display the resource on the user verification page only for bound transactions.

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
  - with `resource` → bound mode, explicit M2M grant required, `sub=client_id`, `aud=resource_uri`, `client_id`/`azp` = requesting client, no refresh token;
  - without `resource` → legacy M2M external behavior unchanged (`aud=authglow-internal` today), no refresh token, but the token MUST carry the reserved `client_id` claim equal to the requesting OAuth client;
  - **all** legacy and bound `client_credentials` access tokens MUST NOT authenticate `/api/*`, even though legacy tokens keep `aud=authglow-internal`. Distinguish them with the `client_id` claim (internal session tokens have no `client_id` claim and the claim is reserved from claim policy override); extend `is_internal_access_token` so it accepts only when `token_type == "access"` **and** `aud` is in `{INTERNAL_AUDIENCE, settings.oauth2_client_id}` **and not** (`aud == INTERNAL_AUDIENCE` with a `client_id` claim present). Do not rely on audience alone. Existing in-flight legacy `client_credentials` tokens minted before the claim exists remain accepted only until their `exp`; document that migration window.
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
- For resource-bound access tokens, `client_id` is authoritative client identity for ownership/revocation (ownership falls back to `aud` only for legacy tokens without this claim, see §3.8); `azp` retained for compatibility; both equal the OAuth client.
- `scope` contains only resource scopes actually granted (no `openid`/`offline_access` leakage); do not add unconditional `email`; PII only via explicit claim policy.
- **Lifetime**: for resource-bound tokens the lifetime is the Resource Server `access_token_lifetime` when set, otherwise **15 minutes**. `OAuth2Client.access_token_lifetime` is ignored for bound tokens; no migration is needed. `exp`, `expires_in` and audit reflect the resolved lifetime. Legacy tokens keep current behavior (resolved decision §13.1).
- Legacy access tokens keep the current contract (`aud=client_id` or `authglow-internal`, existing scope list, existing email behavior). ID tokens remain unchanged OIDC semantics (`aud=client_id`, `azp=client_id`, `typ=JWT`); resource servers reject ID tokens.
- `TokenData` adds typed `client_id`; no token `grant_id` in v1; reserved claims protect `client_id` from override. Bound access tokens and legacy `client_credentials` tokens carry `client_id`; internal session tokens do not. `TokenData.email` MUST be optional and `decode_token` MUST accept missing `email` (same change shipped with bound-token support).
- **`/oauth2/userinfo` boundary:**
  - MUST reject access tokens whose JOSE header has `typ=at+jwt` (resource-bound tokens), in addition to rejecting tokens without `openid`.
  - Accepts only legacy OIDC access tokens (`token_type=access`, `openid` scope) whose `aud` resolves to a valid OIDC client under the same resolution precedence as protocol paths: repository client (must be active) → configured first-party client → CIMD client resolved through the CIMD resolver when CIMD is enabled.
  - The “active client” rule MUST NOT be a repository-only lookup: CIMD clients are ephemeral and not in the repository. If CIMD is disabled or the URL client cannot be resolved, reject as unknown client.
  - A token whose `aud` is a registered Resource Server URI is rejected (and bound tokens are already rejected by `typ=at+jwt`).
  - Ordinary legacy OIDC login (no `resource`) continues to work with `/userinfo`.

### 3.7 Refresh tokens

- Issued only when `offline_access` is granted; rotated on every refresh with reuse detection (existing behaviour).
- Binding is nullable: legacy refresh tokens have no binding and continue to rotate in legacy mode; bound refresh tokens are bound to the original resource and client.
- Refresh may narrow scopes but never switch resource/mode or exceed granted scopes; mismatch on a bound token or resource supplied for a legacy token → `invalid_target`.
- Live checks on bound refresh: Resource Server active, client grant/policy still permits the flow, consent still valid when required; failures → `invalid_grant` and audit with resource context. Legacy refresh keeps existing checks.
- Existing refresh tokens do not “expire naturally”: they remain valid and legacy until normal expiry/revocation.

### 3.8 Revocation and introspection

Existing legacy revocation/introspection behavior for tokens with `aud=client_id` / first-party client remains unchanged.

**Revocation RFC 7009:**

- Refresh ownership by refresh token `client_id` (existing behavior). Access-token ownership: if the token carries the `client_id` claim (bound access tokens and newly minted `client_credentials` tokens), use `client_id`; if the token lacks `client_id` (legacy access tokens), use the token's `aud`, preserving current behavior. Do not replace the legacy fallback with a missing claim. A legacy access token revoked by its owning client MUST actually be invalidated (blacklisted) so subsequent use fails.
- Revoking a refresh token or consent blocks future refresh and live introspection (`active:false`), but does not introduce a `grant_id` cascade in v1: already-issued access tokens remain valid until their `exp` for verifiers that only check the signature/offline JWTs. This limitation MUST be documented. Existing refresh-family/reuse-detection behavior remains. Unknown/foreign tokens still return HTTP 200.
- Disabled Resource Server/revoked grant/consent blocks bound refresh and bound introspection (`active:false`); legacy flows keep existing behavior.

**Introspection RFC 7662 (resource-bound):**

- Caller authenticates as the Resource Server's linked confidential client (`introspection_client_id`). No linked client → introspection disabled for that resource (JWKS only).
- Active only when token is a valid access token, not expired/blacklisted, `aud` equals the resource URI, Resource Server active, and live client grant/consent policy permits.
- Response MUST include: `active`, `scope`, `client_id` (token's OAuth client, never `aud`), `token_type` (`Bearer` or `DPoP`), `exp`, `iat`, `sub`, `aud`, `iss`, `jti`. For bound tokens `email` and `username` MUST be omitted (the MCP server identifies the user with `sub`, resolved decision §13.3); legacy introspection behavior is unchanged.
- Unauthorized/inactive/refresh token for RS caller → `{"active": false}` with HTTP 200. Missing/invalid caller credentials → 401.
- Audit every introspection with resource and caller context (no token value logging).

### 3.9 Dynamic Client Registration (DCR)

- Keep `POST /oauth2/register` + RFC 7592 management endpoints as transitional fallback (MCP 2026-07-28 deprecates DCR but retains it ≥12 months).
- DCR **enabled by default**, disableable by settings.
- Anonymous DCR registers **public clients only**: `token_endpoint_auth_method=none`, `require_pkce=true`, `require_consent=true` (**breaking hardening**, not additive).
- Confidential clients are admin-created only (not anonymous DCR). Existing repository clients (including previously DCR-registered confidential clients) remain manageable by admins/RFC 7592; new anonymous confidential registrations are rejected.
- Default auth method when the request omits `token_endpoint_auth_method` is `none`: the client registers as public and no `client_secret` is returned. Explicit requests for shared-secret/confidential auth methods are rejected (resolved decision §13.4).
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

**Resolution precedence** (single resolver used by protocol paths only): persisted client by exact ID → first-party configured client → CIMD (if enabled and URL-shaped) → unknown. CIMD clients follow the same opt-in mode selection: with `resource` → bound; without → legacy. For `/oauth2/userinfo` on a legacy OIDC token, a CIMD-shaped `aud` MUST be resolved through this resolver (§3.6); a repository-only lookup would exclude ephemeral CIMD clients.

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

- **PKCE S256 mandatory for all clients** on `authorization_code`, including confidential clients; reject non-S256/missing at authorize/PAR time (not only at token exchange). This is **breaking hardening**: existing clients using `plain` or missing PKCE must migrate; implementation must neutralize legacy opt-outs.
- Resource scopes validated/unique per Resource Server; OIDC control scopes processed separately; unknown/unauthorized scopes → `invalid_scope` (no silent filtering) on resource-bound flows. Legacy scope behavior is unchanged.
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
- Revoking bound consent affects refresh/renewal immediately; offline JWT access tokens remain valid only until expiry. Legacy revocation behavior is unchanged.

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
- Token/response panel highlights `typ`, `aud`, `client_id`, `azp`, `scope` and adds **Verify with JWKS**: fetch `/.well-known/jwks.json`, verify RS256 signature, `iss`, `exp`, and `aud` equality with selected Resource Server; show pass/fail reasons. Bound token claims only; legacy output unchanged.
- Other flows unchanged; Generic Request keeps free-form parameters. First-party dashboard client stays internal.

---

## 7. Self-hosted deployment constraints

- No non-standard relaxations: `resource_uri` HTTPS only (loopback HTTP only explicit dev mode); CIMD SSRF protections always enforced even if host is allowlisted; homelab MCP servers must be exposed over HTTPS/tunnel.
- AS endpoints/issuer HTTPS outside localhost; TLS terminates at AuthGlow/proxy as configured. Document short token lifetimes as offline-revocation bound; introspection for immediate liveness where configured.

---

## 8. Compatibility, breaking changes and migration

1. **Additive / opt-in**
   - Resource binding activates only when `resource` is present on authorization/PAR/device/client_credentials or already bound on code/device/refresh.
   - Flows without `resource` keep current OIDC login, `/oauth2/userinfo`, M2M `client_credentials`, refresh rotation and DCR behavior (except the breaking hardening below).
   - Existing access/refresh tokens and auth codes stay legacy; no backfill; existing refresh tokens remain valid and legacy until normal expiry/revocation.
   - First-party internal clients keep internal audience profile.
2. **Breaking hardening (separate changelog entries and migration notes)**
   - DCR anonymous registration public-only (§3.9): new confidential DCR registrations rejected; existing repository clients remain manageable unless admins change them.
   - PKCE S256 mandatory for all authorization-code clients (§3.11): plain/missing rejected at authorize/PAR; clients must migrate.
   - `client_credentials` tokens no longer authenticate AuthGlow's own `/api/*` gate even though legacy tokens keep `aud=authglow-internal` (§3.5/§3.6): they carry the reserved `client_id` claim and the gate rejects `aud=authglow-internal` + `client_id`; pre-existing in-flight tokens remain accepted only until `exp`; external M2M token consumption otherwise unchanged.
   - Resource-bound tokens are new-format only (`typ=at+jwt`, `aud=resource_uri`, resource-only scope); resource servers must validate `iss`/`aud`/`typ` and reject ID tokens.
3. **Migration notes**
   - MCP/third-party resource clients: register Resource Server, send canonical `resource` on authorize/PAR/device/token/refresh, consent per resource, validate `aud`/`typ`.
   - Legacy OIDC clients: no `resource` needed; keep using ID token/`/userinfo` as today (with `typ=at+jwt` rejected).
   - Legacy M2M: no `resource` needed; tokens keep current external behavior but cannot call AuthGlow admin APIs.
   - DCR/PKCE: update clients to public registration (where applicable) and S256 before upgrading.
4. Spec/implementation includes:
   - Migration note for existing OAuth integrations (register Resource Server, send `resource`, validate `aud`/`typ` on resource server).
   - Breaking-change entry in `CHANGELOG.md`, split additive vs breaking.
   - Updates to flow docs (`authorization-code-pkce`, `par`, `refresh-token-rotation`, DCR, device, etc.) and product guide.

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
9. Security notes (exact redirects, no token passthrough, HTTPS, no `offline_access` in PRM scopes, short TTL, audience mandatory, no `grant_id` revocation cascade: revoked refresh/consent stops refresh and live introspection, already-issued offline JWT valid until `exp`).
10. Legacy vs bound modes: ordinary OIDC login without `resource` + `/userinfo`; bound MCP flow with `resource`/PKCE S256; `/userinfo` rejection of `at+jwt`; CIMD client behavior; DCR public-only and PKCE migration; `client_credentials` boundary (cannot call AuthGlow APIs).
11. Migration note (from old `aud=client_id` expectations to resource-bound audience; additive vs breaking changes).

---

## 10. Implementation phases and gates

- [ ] **MCP-AUTH-01 — Phase 1: Protocol and storage core**
  - Implement the resolved §13 decisions (bound lifetime, no `grant_id`, no bound introspection email/username, DCR default `none`).
  - ResourceServer/Scope/ClientGrant models, repositories (file + Postgres), migration `0014`, canonicalization helper, `invalid_target` error.
  - Opt-in `resource` binding through authorize/SPA/PAR/device/consent/MFA/federation/codes/refresh/token/client_credentials; legacy path preserved when `resource` absent; no binding downgrade/upgrade; strict PKCE S256 all clients; strict scopes for bound flows.
  - `client_credentials` distinction from internal API gate: reserved `client_id` claim on legacy/bound client_credentials tokens; gate rejects `aud=authglow-internal` with `client_id` present (external legacy token behavior preserved).
  - RFC 9068 access-token claims (`typ=at+jwt`, `aud=resource_uri`, `client_id`, `azp`, resource-only scope, bound lifetime RS value else 15 min with client field ignored); legacy token and ID-token contracts preserved; `/userinfo` boundary (reject `at+jwt`, resolve repository/first-party/CIMD audience); introspection/revocation ownership and response fixes (bound introspection omits email/username; no `grant_id`); RFC 8414 + OIDC discovery metadata; DCR public-only hardening (omitted auth method = `none`) + rate limits + audit; resource audit fields.
  - **Gate**: automated protocol/security/unit/integration tests pass, including legacy compatibility regression tests, negative internal API `client_credentials` test, lifetime resolution tests, introspection PII-absence tests, DCR default/confidential rejection tests, FastMCP `JWTVerifier` accepts bound token and rejects legacy/wrong-aud token, existing first-party/internal tests unaffected. DCR/PKCE breaking behavior covered by tests.

- [ ] **MCP-AUTH-02 — Phase 2: CIMD opt-in**
  - CIMD resolver with feature flag/allowlist/open modes, URL validation, SSRF/DNS-rebinding-safe fetch, document/redirect/scope/auth-method validation, cache/stale/error semantics, discovery flag, audit; storage hardening for URL client IDs; 40+ deterministic tests with mocked transport/DNS.
  - Legacy OIDC `/userinfo` audience resolution of CIMD clients uses the resolver (no outbound fetch when disabled).
  - **Gate**: CIMD test matrix passes (syntax, allowlist, SSRF, redirect, document, auth methods, cache, terminal vs transient, DCR coexistence); CIMD disabled path has zero outbound fetch.

- [ ] **MCP-AUTH-03 — Phase 3: Admin UI and consent UI**
  - Resource Servers admin section/form/grants/lifecycle/introspection client; RBAC permissions + role editor; audit log visibility.
  - Consent resource card, scope descriptions, client/redirect/loopback display, per-(user, client, resource) consent memory, Consents user/admin surfaces, revocation; legacy consent flows unchanged.
  - Playground resource picker/custom URI in target flows, Introspection context, OIDC Discovery RFC 8414/CIMD flag, token claim highlights + Verify with JWKS; flows without resource remain legacy.
  - **Gate**: frontend unit tests + admin/consent/Playground manual verification; accessibility checks pass.

- [ ] **MCP-AUTH-04 — Phase 4: Example, guide, acceptance**
  - `examples/mcp-fastmcp-authglow/`, `docs/product/guides/mcp/`, flow docs updates, migration/changelog notes (additive vs breaking).
  - **Gate**: full acceptance evidence using FastMCP sample + MCP Inspector + **OpenCode**; automated CI green; spec invariants §11 verified; map/destination closed.

---

## 11. Acceptance criteria and test matrix

### 11.1 Normative invariants (acceptance)

1. `ResourceServer.resource_uri` is absolute HTTPS (loopback HTTP only explicit dev mode), canonical per §2.6, unique, immutable, never reused; reserved against internal audiences/client IDs. Binding is opt-in: nullable on legacy rows/transactions; every bound access token has `aud` exactly equal to it.
2. No bound access token has `aud=client_id` or `aud=authglow-internal`; `client_id`/`azp` = requesting client. Legacy tokens keep existing audiences; legacy `client_credentials` carries reserved `client_id`. AuthGlow's `/api/*` gate accepts only `token_type=access` with `aud` in `{INTERNAL_AUDIENCE, first-party oauth2_client_id}` and rejects `aud=INTERNAL_AUDIENCE` when a `client_id` claim is present; legacy and bound `client_credentials` tokens (even with `aud=authglow-internal`) are rejected. Existing in-flight legacy `client_credentials` tokens without `client_id` expire at `exp` (migration window documented).
3. Bound access-token header has `typ=at+jwt` (RS256, active `kid`); ID token remains `typ=JWT`, `aud=client_id`, `azp=client_id`; resource servers reject ID tokens; `/oauth2/userinfo` rejects `typ=at+jwt`.
4. `resource` is optional; its presence (or stored binding) selects bound mode. Within bound mode `resource` is mandatory across authorize/PAR/device/token/refresh and stored on the chain; missing/multiple/invalid/unknown/inactive/unauthorized/mismatch → `invalid_target`; no mode switching. Legacy flows without `resource` stay unchanged; first-party internal exempt. `/oauth2/userinfo` accepts legacy OIDC tokens only with valid non-Resource-Server audience (repository active client, first-party, or CIMD via resolver).
5. Bound scopes are unique per Resource Server, valid tokens, exclude OIDC standard scopes/`offline_access`/`admin`; effective scopes = RS allowed ∩ grant/policy ∩ consent; `OAuth2Client.allowed_scopes` does not gate resource scopes; unknown/unauthorized → `invalid_scope`. Legacy scope behavior unchanged.
6. PKCE S256 mandatory for all clients on authorization_code; non-S256 rejected at authorize/PAR. Bound `client_credentials` requires resource + explicit grant, no refresh token, `sub=client_id`; legacy client_credentials keep existing external behavior but cannot call AuthGlow APIs.
7. `any_client` still requires user consent; `restricted` requires explicit grant; `disabled` denies all new bound auth; explicit grant narrows `any_client`; legacy client policy unchanged.
8. Bound consent stored/checked per (user, client, resource) with granted scopes; consent screen shows resource name/URI/description/policy links/scope descriptions + client/redirect host display; consent for one resource never covers another/legacy; `prompt=none` returns `consent_required` when missing. Legacy consent unchanged.
9. Bound introspection requires linked confidential client; active only for matching `aud` and live policy; response includes `active`, `scope`, `client_id` (token client), `token_type` (`Bearer`/`DPoP`), `exp`, `iat`, `sub`, `aud`, `iss`, `jti` and MUST omit `email`/`username` for bound tokens; inactive/unauthorized → `{"active":false}` 200. Legacy introspection/revocation unchanged.
10. Access-token revocation ownership uses token `client_id` when the claim is present (bound tokens and `client_credentials`) and falls back to token `aud` for legacy access tokens without `client_id` (existing behavior); revocation of a legacy access token by its owning client actually invalidates it; unknown/foreign returns 200; no `grant_id` cascade in v1—revoking refresh/consent blocks future refresh and live introspection while already-issued offline access tokens remain valid until `exp` for signature-only verifiers (documented); disabled resource/revoked consent/grant blocks bound refresh; bound access tokens use lifetime = RS override else 15 minutes (client field ignored, legacy unchanged). Legacy refresh unchanged.
11. Audit captures Resource Server/grant/CIMD/token/refresh/revocation/introspection/consent events with resource context and denial reasons; no tokens/secrets.
12. JWKS public and serves active+verifying keys; discovery issuer matches `iss`; RFC 8414 and OIDC discovery consistent; `client_id_metadata_document_supported` only when CIMD enabled.
13. DCR anonymous registrations are public-only: omitted `token_endpoint_auth_method` defaults to `none`, explicit shared-secret/confidential methods are rejected, no `client_secret` returned; PKCE/consent required, rate-limited/audited; CIMD opt-in protections and error semantics per §3.10; no outbound fetch when CIMD disabled.
14. Existing first-party/internal flows, legacy OIDC login + `/userinfo`, legacy M2M `client_credentials` (external use), existing refresh tokens, and ID-token OIDC behaviour pass existing tests; first-party dashboard remains internal audience.

### 11.2 Automated CI tests (release gate)

- Backend unit/integration: resource canonicalization vectors (§2.6), RFC 8707 pipeline across all endpoints/grants, strict scopes/PKCE, token claims/audience/typ/lifetime, introspection/revocation/live policy, consent per resource, DCR hardening, RBAC/admin/audit, migration/repository contracts for file + Postgres.
- Compatibility regressions: no-resource OIDC login + `/userinfo`; legacy refresh rotation/revocation; legacy `client_credentials` external use; existing DCR repository clients still manageable.
- Legacy access-token revocation regression: an access token without `client_id` (`aud=client_id`) revoked by its owning OAuth client is actually invalidated/blacklisted (subsequent bearer use rejected), while a foreign client cannot revoke it and still receives 200 no-op.
- Negative/security boundary: `client_credentials` token (legacy `aud=internal` with `client_id` claim and bound `aud=resource`) rejected by `/api/*`; internal session token `aud=internal` without `client_id` still accepted; first-party session `aud=oauth2_client_id` still accepted; `/userinfo` rejects `typ=at+jwt`; `/userinfo` accepts active repository/first-party client and CIMD client via resolver when enabled; CIMD unresolved/disabled rejected.
- Mode mismatch matrix (legacy↔bound across authorize/PAR/device/code/refresh) leaves code/refresh intact; DCR omits auth method → registers public `none` without secret, explicit confidential/shared-secret requests rejected; PKCE plain/missing rejected at authorize/PAR; bound client_credentials requires grant.
- Lifetime tests: bound token uses Resource Server override when set, else 15 minutes; `OAuth2Client.access_token_lifetime` ignored for bound tokens; `exp`, `expires_in` and audit match; legacy token lifetime unchanged.
- Introspection PII tests: bound response omits `email`/`username`; legacy response retains existing behavior.
- Revocation v1 tests: revoking refresh/consent blocks refresh and bound introspection; no `grant_id` cascade — an already-issued access token remains accepted offline until `exp` (documented behavior).
- CIMD suite with mocked DNS/HTTP: URL syntax, allowlist/open/loopback policy, SSRF/DNS-rebinding/redirect/size/timeout/content-type, document/auth validation, redirect loopback matching, cache/TTL/stale/terminal/transient, metadata-change consent, DCR coexistence.
- Discovery contract tests: OIDC + RFC 8414 equality and CIMD flag; JWKS contract against FastMCP `JWTVerifier` (valid token accepted; wrong/absent `aud`, wrong `iss`, expired, wrong `typ`, bad signature, missing scope failure cases).
- Frontend tests: authorize param forwarding (only when present), consent resource card/scope descriptions, admin Resource Servers form/grants/introspection link, RBAC, Playground resource picker/custom URI/Verify with JWKS/OIDC RFC 8414 display.
- Sample FastMCP validation tests (RSA test key + local JWKS) for token validation matrix; test that legacy token without `resource` is rejected by MCP server due `aud`.

### 11.3 Manual/scripted end-to-end acceptance (evidence required)

Using `examples/mcp-fastmcp-authglow/` + MCP Inspector + **OpenCode**:

1. Legacy smoke test first: ordinary OIDC client without `resource` logs in and `/userinfo` returns 200; legacy M2M token works externally and gets 401 on `/api/*`.
2. Start AuthGlow, create Resource Server (`kind=mcp_server`, canonical URI `http://localhost:<port>/mcp` in dev or HTTPS), scopes `mcp:tools`.
3. Discovery checks: OIDC + RFC 8414, `jwks_uri`, PKCE S256, issuer.
4. DCR public client registration with omitted auth method (expects public `none`, no secret; explicit confidential rejected) and opt-in CIMD if enabled → authorize → consent resource card → code + PKCE → token with `aud=resource URI`, `typ=at+jwt`, lifetime RS override or 15 minutes.
5. MCP Inspector and OpenCode connect to FastMCP server; tools/list succeeds; missing scope yields 403 `insufficient_scope`; wrong audience/expired/bad signature rejected (401). Verify `/userinfo` rejects the MCP token (`typ=at+jwt`) and bound admin subject token gets 401 on `/api/*`.
6. Refresh rotation keeps resource binding; revocation/disable behavior verified (revoking refresh stops refresh/introspection; already-issued JWT remains valid until `exp` per no-`grant_id` v1 behavior, documented); introspection via linked confidential client returns minimal bound claims without `email`/`username`; Playground Verify with JWKS passes/fails as expected.
7. Record commands, screenshots/trace excerpts, and results in PR/issue evidence.

### 11.4 Compatibility matrix

| Client | Role in acceptance |
|---|---|
| FastMCP 4.2.12 sample server | Required sample/contract verification |
| MCP Inspector | Required interactive verification |
| OpenCode | Required real MCP client gate |
| Other MCP clients (Claude Code, Claude Desktop, VS Code, Cursor, …) | Documented as not verified in this acceptance matrix |

---

## 12. Decision completeness

All §13 decisions are resolved and recorded below. Any change to scope or normative rules requires reopening the map ticket.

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
