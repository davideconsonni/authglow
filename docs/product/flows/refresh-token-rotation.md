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
| `scope`        | NO | RFC 6749 §6 scope narrowing: the issued scopes are the intersection with the originally granted scopes; a scope matching none of them is rejected without rotating the token. |

`RefreshTokenService.validate_and_rotate`:

1. Looks up the refresh token by its HMAC-SHA256 `token_lookup` (O(1), keyed
   with `SECRET_KEY`), then verifies the plaintext against the stored bcrypt
   `token_hash`. The plaintext is never persisted.
2. Checks: not revoked, `client_id` matches, not expired.
3. If already `used` → **reuse detected**: walk `parent_token_id` to the
   family root, revoke the whole **family** (the root and every descendant),
   emit the `refresh_token_reuse_detected` audit event, and refuse with
   `401 invalid_grant` and description
   `"Token reuse detected - all tokens in family revoked"`.
4. Otherwise mark `used`, create a **child refresh token**
   (`parent_token_id` = the previous token, `replaced_by` = the child) with a
   fresh full lifetime, and rotate.
5. Issue a new **access token** JWT (fresh `jti`, `expires_in` = configured
   access-token lifetime, default 1800s) and return it with the new refresh
   token.

Protected by a `named_lock` on the lookup key plus optimistic-concurrency
(CAS) retries to avoid races on concurrent rotations.

Each rotated refresh token receives the full configured lifetime —
`REFRESH_TOKEN_EXPIRE_DAYS` (default **7 days**) — measured from the
rotation, not the original issuance. A revoked or expired token cannot be
rotated; revocation through `/oauth2/revoke` or logout breaks the chain.

```json
{
  "access_token":  "...",
  "token_type":    "Bearer",
  "expires_in":    1800,
  "refresh_token": "<NEW>",
  "scope":         "openid profile offline_access"
}
```

---

## Conformance

| Aspect | Status |
|--------|--------|
| RFC 6749 §6 | **Conformant** (includes rotation, which is recommended, not required). |
| Issuance | Refresh token only when `offline_access` is granted (OIDC Core §11). |
| Automatic rotation | Always on. Every refresh issues a new refresh token (fresh full `REFRESH_TOKEN_EXPIRE_DAYS` lifetime, default 7 days) and invalidates the previous one. |
| Reuse detection | **Custom, stricter than the standard**: a reused refresh token revokes the entire token family (`400 invalid_grant`, description `Token reuse detected - all tokens in family revoked`) and logs `refresh_token_reuse_detected` (RFC 9700 BCP recommends this). Invalid/expired/client-mismatched refresh tokens also return `400 invalid_grant` (RFC 6749 §5.2). |
| Token response headers | Every `/oauth2/token` response (success and error) carries `Cache-Control: no-store` and `Pragma: no-cache` (RFC 6749 §5.1). |
| Client binding | The token must be presented by its owning client, authenticated with its registered method; the client must allow the `refresh_token` grant. |
| Storage | Only `token_lookup` (HMAC-SHA256 with `SECRET_KEY`) and `token_hash` (bcrypt) are persisted; the plaintext token never reaches disk. |
| Cookie fallback | The refresh token may arrive via httpOnly cookie (front-end first-party flow). |
| Replay | Fresh `jti` per refresh; reuse of the old token revokes the family. |
| Cookie flow policy (OA-103) | `POST /api/auth/refresh` is first-party-only and enforces the same gates: owner resolved from the cookie, grant registration, DPoP proof when bound (`400 missing_dpop_proof`), shared rotation audit with family. |
| Session management | `GET /api/tokens/refresh/list`, single revoke, or revoke-all ("log out from all devices"). |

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
> (**custom**).