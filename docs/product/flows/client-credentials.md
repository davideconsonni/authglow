# Client Credentials Flow

Machine-to-machine authentication: the client authenticates as itself, no
end user involved.

---

## Standard

- **Client Credentials Grant** — RFC 6749 §4.4

---

## Actors

```mermaid
sequenceDiagram
    autonumber
    participant C as Client (Machine)
    participant T as AuthGlow Token Endpoint
    participant R as Resource Server

    C->>T: POST /oauth2/token<br>(grant_type=client_credentials, client auth, scope)
    T->>T: validate client (Basic / post / jwt-bearer) + scopes
    T-->>C: access_token (Bearer | DPoP), expires_in
    C->>R: GET /resource (Authorization: Bearer access_token)
    R-->>C: 200 resource
```

---

## How we support it

```
POST /oauth2/token   (form URL-encoded)   grant_type=client_credentials
```

Parameters:

| Parameter       | Required | Notes |
|-----------------|----------|-------|
| `grant_type`    | YES | `client_credentials` |
| `client_id`     | YES | Form or HTTP Basic. |
| `client_secret` | YES | Form or HTTP Basic. |
| `scope`         | no | Validated against the client `allowed_scopes`. |
| `client_assertion` / `client_assertion_type` | no | JWT-Bearer auth (RFC 7523), stronger alternative to the secret (T.2). |
| `resource` | no (opt-in) | RFC 8707 resource indicator. With `resource`: enters **bound M2M mode** → requires an active explicit grant for `(resource, client)` with `allow_client_credentials=true`, issues `aud=canonical resource_uri`, `typ=at+jwt`, `sub=client_id`, `client_id`/`azp`=client, Bearer/no `cnf`, no refresh token; `client_access_policy` is **not** evaluated for M2M (a valid active grant works even when policy is `disabled`); revoked grant tombstone/unknown/inactive/tombstoned resource → `invalid_target`; `ResourceServer.is_active=false` blocks M2M too; absent → legacy M2M behavior unchanged (`aud=authglow-internal`). |

Client authentication:

1. `client_secret_basic` (HTTP Basic) or `client_secret_post` (form).
2. Or **JWT-Bearer** `client_assertion` (HS256/RS256) — FAPI-aligned.

The scope is always validated: unknown scopes are filtered or rejected
(see `oauth2_reject_unknown_scopes`).

```json
{
  "access_token": "...",
  "token_type":   "Bearer",
  "expires_in":   1800,
  "scope":        "api"
}
```

The token subject is the `client_id` (no user). For `dpop_bound` clients a
DPoP proof is required and the token is issued with a `cnf` claim (legacy
non-bound flow only; resource-bound flows reject DPoP proofs/clients with
`invalid_request`).

### Resource-bound M2M (opt-in)

With `resource=<canonical URI>`:

- Requires an **active explicit grant** for `(resource, client)` with
  `allow_client_credentials=true`; `any_client` never grants M2M. Never-granted
  and revoked-tombstone states are denied `invalid_target`.
- Returns a Bearer access token with `aud=resource_uri`, `client_id` and
  `azp` equal to the requesting client, `sub=client_id`, resource-only scope,
  `typ=at+jwt`, no `cnf`, lifetime Resource Server override else 15 minutes,
  and **no refresh token**.
- `client_access_policy=disabled` does not block M2M while the explicit active
  grant remains; `ResourceServer.is_active=false` (or deletion/tombstone)
  blocks M2M too.
- Live policy is re-evaluated at introspection: missing/revoked grant or
  disabled/tombstoned resource/client makes `active:false`.

### Internal AuthGlow API boundary (breaking hardening)

Every legacy and bound `client_credentials` access token carries the reserved
`client_id` claim equal to the requesting OAuth client. `is_internal_access_token`
accepts only `token_type=access` with `aud` in
`{INTERNAL_AUDIENCE, settings.oauth2_client_id}` **and not**
(`aud == INTERNAL_AUDIENCE` with a `client_id` claim present). Therefore even
legacy M2M tokens with `aud=authglow-internal` are rejected by AuthGlow's own
`/api/*` gate; use them only externally or use an internal/first-party session
token. Existing in-flight legacy `client_credentials` tokens minted before the
`client_id` claim existed remain accepted only until their `exp` (migration
window).

---

## Conformance

| Aspect | Status |
|--------|--------|
| RFC 6749 §4.4 | **Conformant**. |
| Scope | **Strictly validated** — scopes outside `allowed_scopes` are filtered or rejected (no custom scope issued). Bound M2M effective scopes come from the active explicit grant ∩ Resource Server allowed scopes (`OAuth2Client.allowed_scopes` does not gate resource scopes). |
| Resource binding | **Opt-in** via `resource`: requires active grant with `allow_client_credentials=true`; `sub=client_id`, `aud=resource_uri`, `typ=at+jwt`, Bearer/no `cnf`, no refresh; revoked/narrowed grant, removed scope or `is_active=false` block; `client_access_policy=disabled` does not block a valid M2M grant. |
| Legacy M2M boundary | Legacy tokens keep external behaviour (`aud=authglow-internal` today) and carry reserved `client_id`; cannot call AuthGlow `/api/*` even with `aud=authglow-internal`; in-flight pre-claim tokens accepted until `exp` only. |
| Clients without `client_credentials` grant | Rejected via `grant_types`. |
| Lifetime | Legacy: global `ACCESS_TOKEN_EXPIRE_MINUTES` (default 30 minutes). Bound: Resource Server `access_token_lifetime` when set, else 15 minutes (client `access_token_lifetime` ignored). |
| DPoP | Legacy DPoP-bound clients keep existing behaviour; bound `client_credentials` rejects `dpop_bound` clients/`DPoP` proof headers with `invalid_request` before issuance. |
| ROPC | Never allowed here. |

---

## Endpoints

| Method | Path | Role |
|--------|------|------|
| POST | `/oauth2/token` | Exchange client credentials for an access token |

---

> **Custom vs standard**: conformant to RFC 6749 §4.4. Additions are strict
> scope validation, optional `client_assertion` (RFC 7523) as an
> authentication method, and opt-in resource-bound M2M tokens with an explicit
> active grant and canonical resource audience — all additive except the
> documented breaking internal-API boundary (all `client_credentials` tokens
> cannot call AuthGlow `/api/*`).