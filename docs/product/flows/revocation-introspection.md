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