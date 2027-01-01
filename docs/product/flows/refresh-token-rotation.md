# Refresh Token Flow — Rotation & Reuse Detection

Extends the session without re-authenticating the user. AuthGlow applies
**rotation on every use** and **reuse detection**.

---

## Standard

- **Refreshing an Access Token** — RFC 6749 §6
- **OAuth 2.0 Security BCP** — RFC 9700 (recommends rotation + family revocation)

---

## Actors

```mermaid
sequenceDiagram
    autonumber
    participant C as Client (RP)
    participant T as AuthGlow Token Endpoint
    participant S as RefreshTokenService
    actor U as User

    C->>T: POST /oauth2/token (grant_type=refresh_token, refresh_token, client_id)
    T->>S: validate_and_rotate(refresh_token, client_id)
    alt token used before
        S->>T: reuse detected -> revoke whole family + audit refresh_token_reuse_detected
        T-->>C: 401 invalid_grant "Token reuse detected - all tokens in family revoked"
    else valid
        S->>T: new access_token + new child refresh_token (fresh full lifetime)
        T-->>C: access_token, refresh_token, scope
    end
    U->>U: longer-lived session
```

---

## How we support it

Refresh tokens are **only issued when the granted scopes include
`offline_access`** (OIDC Core §11) — through Authorization Code, Device
Authorization, and the first-party dashboard callback. Clients that do not
request or are not granted `offline_access` receive an access-token-only
response, with no error.

```
POST /oauth2/token   (form URL-encoded)   grant_type=refresh_token
```

Parameters:

| Parameter      | Required | Notes |
|----------------|----------|-------|
| `grant_type`   | YES | `refresh_token` |
| `refresh_token`| YES | Form (or the first-party `auth_cookie_refresh_name` cookie). |
| `client_id`    | YES | Must match the token's owning client; confidential clients also authenticate with their configured method (`client_secret_basic`, `client_secret_post`, `client_secret_jwt`, `private_key_jwt`). The client must be registered for the `refresh_token` grant. |
| `scope`        | NO | RFC 6749 §6 scope narrowing: the issued scopes are the intersection with the originally granted scopes; a scope matching none of them is rejected without rotating the token. In bound mode the narrowed set must be a subset of current granted scopes, current effective allowed scopes and current consent, otherwise `invalid_scope` and no rotation. |
| `resource`     | conditional | Must match the refresh token's stored binding. Legacy (unbound) token + `resource` → `invalid_target` (no in-place upgrade). Bound token + missing/mismatched `resource` → `invalid_target` (no rotation/consumption). Bound token + matching canonical `resource` → bound rotation. |

`RefreshTokenService.validate_and_rotate`:

1. Looks up the refresh token by its HMAC-SHA256 `token_lookup` (O(1), keyed
   with `SECRET_KEY`), then verifies the plaintext against the stored bcrypt
   `token_hash`. The plaintext is never persisted.
2. Checks: not revoked, `client_id` matches, not expired.
3. For a **bound** refresh token, runs all live-policy checks **before**
   consuming/rotating:
   - resource exists, is active and is not tombstoned;
   - OAuth client is active;
   - the user exists and is active (refresh tokens are user-delegated);
   - `client_access_policy != "disabled"`;
   - no revoked grant tombstone for `(resource, client)` (no `any_client`
     fallback);
   - if an active explicit grant exists, `allow_user_delegation=true` and its
     scopes cover the refresh scopes; if never granted, policy must be
     `any_client`;
   - existing consent still covers the refresh scopes when required;
   - every refresh scope is still in the Resource Server's allowed scopes.
   Any failure returns `invalid_grant` (audit with resource context and
   reason) and leaves the refresh token unconsumed; no rotation occurs.
   Legacy refresh keeps its existing checks.
4. If already `used` → **reuse detected**: walk `parent_token_id` to the
   family root, revoke the whole **family** (the root and every descendant),
   emit the `refresh_token_reuse_detected` audit event, and refuse with
   `401 invalid_grant` and description
   `"Token reuse detected - all tokens in family revoked"`.
5. Otherwise mark `used`, create a **child refresh token**
   (`parent_token_id` = the previous token, `replaced_by` = the child) with a
   fresh full lifetime, and rotate. The child preserves the legacy/bound
   binding (`resource_server_id`/`resource_uri`); it cannot switch resource or
   exceed granted scopes.
6. Issue a new **access token** JWT (fresh `jti`, bound tokens keep
   `typ=at+jwt`, `aud=canonical resource_uri`, resource-only scope, no `cnf`,
   lifetime = Resource Server override else 15 minutes; legacy tokens keep
   `expires_in` = configured access-token lifetime, default 1800s) and return
   it with the new refresh token.

Protected by a `named_lock` on the lookup key plus optimistic-concurrency
(CAS) retries to avoid races on concurrent rotations.

Each rotated refresh token receives the full configured lifetime —
`REFRESH_TOKEN_EXPIRE_DAYS` (default **7 days**) — measured from the
rotation, not the original issuance. A revoked or expired token cannot be
rotated; revocation through `/oauth2/revoke` or logout breaks the chain.

Bound refresh-token rules (opt-in, spec §3.7/§3.8):

- Binding is nullable: legacy refresh tokens have no `resource` binding and
  keep rotating in legacy mode; bound refresh tokens preserve
  `resource_server_id`/canonical `resource_uri` on every rotation. Mode/resource
  switching is impossible (`invalid_target`; token unconsumed).
- Refresh is issued only with `offline_access`; that OIDC control scope is
  never emitted in a bound access token's `scope`.
- Live-policy failures for bound refresh (`invalid_grant`, no rotation/
  consumption): disabled/tombstoned Resource Server, disabled/deleted client or
  user, `client_access_policy=disabled` (user-delegated), revoked grant
  tombstone (no `any_client` fallback), narrowed active grant/flow flags,
  revoked/reduced consent, removed Resource Server scope, or scope no longer
  allowed. Offline JWKS access tokens remain valid until their `exp`
  (documented residual; no `grant_id` cascade in v1).
- `client_access_policy=disabled` blocks user-delegated refresh only; there is
  no `client_credentials` refresh. `ResourceServer.is_active=false` blocks all
  flows including M2M.
- Legacy refresh tokens remain valid and legacy until normal expiry/revocation;
  existing reuse detection/family revocation is unchanged.

```json
{
  "access_token":  "...",
  "token_type":    "Bearer",
  "expires_in":    1800,
  "refresh_token": "<NEW>",
  "scope":         "openid profile offline_access"
}
```

For a bound refresh the response carries a bound access token (Bearer; header
`typ=at+jwt`; `aud` canonical resource URI; `expires_in` is the Resource Server
lifetime or 900 s default) and preserves the resource binding on the rotated
refresh token.

---

## Conformance

| Aspect | Status |
|--------|--------|
| RFC 6749 §6 | **Conformant** (includes rotation, which is recommended, not required). |
| Issuance | Refresh token only when `offline_access` is granted (OIDC Core §11). |
| Automatic rotation | Always on. Every refresh issues a new refresh token (fresh full `REFRESH_TOKEN_EXPIRE_DAYS` lifetime, default 7 days) and invalidates the previous one. |
| Resource binding | Nullable legacy vs bound; binding preserved through rotation; no resource/mode switch (`invalid_target`); bound live-policy failures `invalid_grant` without rotation. |
| Reuse detection | **Custom, stricter than the standard**: a reused refresh token revokes the entire token family (`400 invalid_grant`, description `Token reuse detected - all tokens in family revoked`) and logs `refresh_token_reuse_detected` (RFC 9700 BCP recommends this). Invalid/expired/client-mismatched refresh tokens also return `400 invalid_grant` (RFC 6749 §5.2). |
| Token response headers | Every `/oauth2/token` response (success and error) carries `Cache-Control: no-store` and `Pragma: no-cache` (RFC 6749 §5.1). |
| Client binding | The token must be presented by its owning client, authenticated with its registered method; the client must allow the `refresh_token` grant. |
| Storage | Only `token_lookup` (HMAC-SHA256 with `SECRET_KEY`) and `token_hash` (bcrypt) are persisted; the plaintext token never reaches disk. |
| Cookie fallback | The refresh token may arrive via httpOnly cookie (front-end first-party flow). |
| Replay | Fresh `jti` per refresh; reuse of the old token revokes the family. |
| Cookie flow policy (OA-103) | `POST /api/auth/refresh` is first-party-only and enforces the same gates: owner resolved from the cookie, grant registration, DPoP proof when bound (`400 missing_dpop_proof`), shared rotation audit with family. Bound MCP access tokens are never delivered via the first-party cookie flow. |
| Session management | `GET /api/tokens/refresh/list`, single revoke, or revoke-all ("log out from all devices"). |
| Live policy / revocation | Bound refresh re-checks resource/client/user/grant/policy/consent/scope before rotation; any failure `invalid_grant` with the token unconsumed. Revoking a refresh token/family or consent stops future refresh and live introspection (`active:false`), while already-issued offline JWTs remain valid until `exp` (no `grant_id` cascade v1). RBAC role changes do not alter bound MCP scopes. |

---

## Endpoints

| Method | Path | Role |
|--------|------|------|
| POST | `/oauth2/token` | Renew access + refresh (rotation) |
| POST | `/api/auth/refresh` | First-party cookie session rotation (same gates, `{"ok": True}` response) |
| GET | `/api/tokens/refresh/list` | List the user's active refresh tokens |
| POST | `/api/tokens/refresh/revoke-all` | Revoke all of the user's refresh tokens |
| DELETE | `/api/tokens/refresh/{token_id}` | Revoke a single refresh token |
| POST | `/oauth2/revoke` | Revoke (RFC 7009) — breaks pending rotation |

---

> **Custom vs standard**: the flow follows RFC 6749 §6 and RFC 9700, but
> promotes rotation to mandatory and applies **whole-family revocation** on
> reuse — stricter than the default. Refresh tokens are opaque
> (HMAC-indexed, bcrypt-hashed) rather than JWTs. In addition the first-party
> client may renew by passing the refresh token in an httpOnly cookie
> (**custom**). In resource-bound mode the refresh token carries an immutable
> resource/client binding, checks live policy before rotating, and returns
> `invalid_grant` without consuming the token on policy failures; legacy
> refresh tokens keep the existing behavior.