# Token Revocation & Introspection

Two endpoints that let clients and resource servers manage the token
lifecycle: **revoke** (RFC 7009) and **inspect** (RFC 7662).

---

## Standard

- **Token Revocation Endpoint** — RFC 7009
- **Token Introspection Endpoint** — RFC 7662
- Access-token revocation — RFC 7009 + JWT `jti` blacklist

---

## Actors

```mermaid
sequenceDiagram
    autonumber
    participant C as Client (authenticated)
    participant R as AuthGlow /oauth2/revoke
    participant I as AuthGlow /oauth2/introspect
    participant G as AuthGlow Resource Server

    C->>R: POST /oauth2/revoke (token, token_type_hint, client auth)
    R-->>C: 200 {} (unknown token) / 401 invalid_client (bad client auth)
    C->>C: discard local token
    C->>I: POST /oauth2/introspect (token, client auth)
    I-->>C: { active, scope, client_id, exp, sub, ... }
    C->>G: GET /api (with access token)
    G-->>C: 200/401 depending on revocation
```

---

## Revocation — RFC 7009

```
POST /oauth2/revoke   (form)   token, token_type_hint, client_id, client_secret
```

Requires **client authentication** (HTTP Basic or form post):

- Missing credentials or a wrong `client_id`/`client_secret` → `401`
  `invalid_client` (RFC 6749 §5.2). Supplying both Basic and form
  credentials in one request → `400` `invalid_request`.
- **refresh_token** → revokes the token in the repository when it belongs
  to the authenticated client.
- **access_token** → decodes the JWT, checks that the token was issued to
  the authenticated client, and adds its `jti` to the persistent
  **blacklist** (stored via the configured repository backend, so it
  survives restarts and is shared by instances sharing storage).

RFC 7009 §2.2 requires `200 {}` for an unknown, expired, or already-revoked
token so the endpoint does not leak whether a token exists. AuthGlow
honours this: a valid client always receives `200 {}` for tokens it may
not revoke (unknown tokens, another client's tokens, invalid JWTs), while
client authentication failures are reported as `401 invalid_client`.

## Introspection — RFC 7662

```
POST /oauth2/introspect   (form)   token, token_type_hint, client_id, client_secret
```

Requires **client authentication** (HTTP Basic or form post; failures return
`401 invalid_client`). Both access tokens and refresh tokens can be
introspected. Example response for an access token:

```json
{
  "active":     true,
  "scope":      "openid profile",
  "client_id":  "...",
  "token_type": "access_token",
  "exp":        1690000000,
  "iat":        1689996400,
  "sub":        "user-id",
  "email":      "user@example.com",
  "username":   "user@example.com"
}
```

For **access tokens** (JWT):

- **Audience binding**: if the token `aud` is NOT the introspecting
  client (or the token has no `aud` and the caller is not the configured
  first-party client), returns `active=false` (RFC 7662 §2.2 — do not leak
  why).
- **Expiry and blacklist checks**: an expired token or a revoked `jti`
  (including tokens revoked through `/oauth2/revoke` or logout) →
  `active=false`.

For **refresh tokens**:

- **Ownership check**: a refresh token issued to another client →
  `active=false`.
- **Active check**: `active` is true only while the token is not revoked,
  not already rotated (`used`), and not expired. The response includes
  `token_type: "refresh_token"`, `scope`, `client_id`, `exp`, `iat`, `sub`,
  and (when active) `username` and `email`.

Unknown or malformed tokens return `{"active": false}`.

---

## Resource-bound tokens (MCP / Resource Servers)

Resource-bound access tokens (`aud=<canonical resource_uri>`) use a separate
all-or-nothing live policy on top of the legacy flows above. Legacy tokens
with `aud=<client_id>` keep their existing revocation/introspection behavior
unchanged.

### Introspection client

Each Resource Server can link **one** active confidential OAuth client for
RFC 7662 introspection (`introspection_client_id`). Admins can select an
existing active confidential client, create a dedicated confidential client
inline (the client secret is shown once), or unlink it from the Resource
Server. The link is managed through
`POST/DELETE /api/resource-servers/{id}/introspection-client` (and the
Resource Server admin form).

**No linked client means introspection is disabled for that resource
(JWKS-only mode):** resource servers verify bound tokens offline against
JWKS and rely on the short bound lifetime (15 minutes by default) until the
token's `exp`.

### Bound introspection semantics

- Only the linked confidential client authenticates as caller. Missing or
  invalid client credentials return `401 invalid_client`; an authenticated
  caller that is not the linked client for the token's resource receives
  `{"active": false}` with HTTP `200`.
- `active: true` is returned only when the full live-authorized predicate
  passes: valid RS256/JWKS `kid`, `typ` in `{at+jwt, application/at+jwt}`,
  exact `iss`/`aud`, unexpired, `jti` present and not blacklisted,
  `client_id == azp`, no `cnf`, Resource Server active and not tombstoned,
  OAuth client active, grant/policy/consent/scope checks for the flow, and
  (user-delegated) user active with valid bound consent.
- The active response contains `active`, `scope`, `client_id` (the token's
  OAuth client, never `aud`), `token_type: "Bearer"`, `exp`, `iat`, `sub`,
  `aud`, `iss`, `jti`. **`email` and `username` are omitted for bound
  tokens** — MCP servers identify the user by `sub`. Legacy introspection
  keeps its existing fields unchanged.
- Any failed check returns exactly `{"active": false}` with HTTP `200` and
  **no partial `scope` or other claims**. Bound refresh tokens are never
  `active` via introspection.
- Policy nuances: `client_access_policy=disabled` blocks user-delegated
  tokens but a `client_credentials` token with an active
  `allow_client_credentials=true` grant remains `active: true`; Resource
  Server `is_active=false` (or deletion/tombstoning), disabled client/user,
  revoked grant tombstone (no `any_client` fallback), narrowed grant,
  revoked/reduced consent, removed scope, `typ`/`iss`/`aud` mismatch,
  blacklisting, expiry or `cnf` make it inactive. RBAC permission changes
  affect admin APIs only and never alter bound MCP token scopes.

### Resource-bound revocation ownership

- Access-token ownership uses the token `client_id` claim when present
  (resource-bound tokens and `client_credentials` tokens) and falls back to
  the token `aud` for legacy access tokens without `client_id` (existing
  behavior). Unknown or foreign tokens return HTTP `200 {}` as a no-op; a
  legacy access token revoked by its owning client is actually blacklisted
  and subsequent use is rejected.
- **No `grant_id` cascade in v1:** revoking a refresh token or consent
  blocks future refresh (`invalid_grant`, refresh token unconsumed) and
  live introspection of affected bound tokens, while already-issued access
  tokens remain valid until their `exp` for signature-only/offline JWKS
  verifiers. This is a documented residual bounded by the short bound token
  lifetime; Resource Servers needing immediate liveness must introspect and
  treat `active: false` (or introspection errors, fail closed) as
  `401 invalid_token`.

### Audit

Introspection and revocation audit records carry caller `client_id`,
token-client `client_id`, and resource context (`resource_server_id` /
`resource_uri`) where applicable, plus `active` and denial/revocation
reason. Token values and secrets are never logged.

---

## Conformance

| Aspect | Revocation | Introspection |
|--------|-----------|---------------|
| RFC | 7009 **conformant** | 7662 **conformant** |
| Client auth | Yes (Basic or form) — failures → `401 invalid_client` | Yes (Basic or form) — failures → `401 invalid_client` |
| Unknown/non-owned token | `200 {}` (no information leak) | `{"active": false}` |
| Ownership binding | custom: tokens issued to another client are silently left untouched | custom: `active:false` on `aud` or client mismatch |
| Access token | persistent `jti` blacklist | expiry + blacklist respected |
| Refresh token | revoked in the repository | `active` reflects revoked/used/expired state |

---

## Endpoints

| Method | Path | Standard |
|--------|------|----------|
| POST | `/oauth2/revoke` | RFC 7009 |
| POST | `/oauth2/introspect` | RFC 7662 |

---

> **Custom vs standard**: both conformant. The only extension is the
> audience binding in introspection (only the target client can get active
> info on a token) — a stricter, safer behavior than the RFC requires.