# OIDC RP-Initiated Logout

Lets a relying party end the user's session through AuthGlow, and propagate
the logout across the applications connected to it.

---

## Standard

- **OpenID Connect RP-Initiated Logout 1.0**
- **OpenID Connect Front-Channel Logout 1.0** (for clients that register a `frontchannel_logout_uri`)

---

## Actors

```mermaid
sequenceDiagram
    autonumber
    actor U as User
    participant B as Browser
    participant A as AuthGlow Logout (/oauth2/logout)
    participant C as RP A
    participant D as RP B (front-channel)

    U->>B: clicks "sign out" on RP A
    B->>A: GET /oauth2/logout (id_token_hint, post_logout_redirect_uri, state)
    A->>A: validate id_token_hint + allowed_post_logout_redirect_uris
    A->>A: revoke session refresh tokens (scoped to aud) + clear auth cookies
    opt any session client registered frontchannel_logout_uri
        A-->>B: HTML page with hidden iframes (iss + pairwise sid) and delayed redirect
        B-->>D: GET frontchannel_logout_uri?iss=...&sid=...
    end
    A-->>B: 303 redirect to post_logout_redirect_uri (with state)
    B-->>U: signed out
```

---

## How we support it

```
GET /oauth2/logout?id_token_hint=...&post_logout_redirect_uri=...&state=...
```

Or `POST /oauth2/logout` with `Authorization: Bearer <access_token>`.

### GET `/oauth2/logout` (60/minute)

1. If a `post_logout_redirect_uri` is present, **`id_token_hint` is
   required** (`400` otherwise) — it identifies the client.
2. Validates `id_token_hint` (signature + `aud` + expiry) and resolves the
   client from its `aud`.
3. Verifies that `post_logout_redirect_uri` exactly matches an entry in the
   client's `allowed_post_logout_redirect_uris`; otherwise `400`.
4. Audits `oidc_logout`.
5. Resolves front-channel logout targets **before** revoking: the hint client
   plus every client holding an active refresh token for the user. Only
   clients with `frontchannel_logout_uri` are targeted.
6. Revokes the session's refresh tokens scoped to the ID token's `aud`
   (`_revoke_session_tokens`); clients other than that audience are untouched.
7. Clears the AuthGlow auth cookies.
8. **Front-Channel Logout** (OA-204): when targets exist, returns an HTML page
   with one hidden `<iframe>` per target pointing at
   `frontchannel_logout_uri?iss=<issuer>&sid=<pairwise sid>`, followed by a
   JavaScript redirect to `post_logout_redirect_uri` (with `state`) after 2
   seconds. With no targets, returns a `303` redirect directly.
9. Without `post_logout_redirect_uri`, the endpoint audits `oidc_logout` and
   revokes refresh tokens when a valid `id_token_hint` is supplied, clears the
   auth cookies, and returns a JSON acknowledgement.

Each iframe carries that client's OWN pairwise `sid`
(`HMAC-SHA256(secret_key, user_id | client_id | auth_time)`, truncated to
32 hex chars): stable within a login, fresh on the next login, and never
shared across clients (no cross-client correlation). A client with a logout
URI but no active session for the user gets no iframe. Known limits: two
logins within the same second share the `sid`; `auth_time=None` (legacy)
never rotates; parallel logins may notify with the latest login's `sid`
(fail-safe: missed notification, never a leak).

### POST `/oauth2/logout` (60/minute)

Requires `Authorization: Bearer <access_token>`. AuthGlow decodes the token
and, when valid:

1. Blacklists the access-token `jti` through the persistent token blacklist
   repository.
2. Revokes the session's refresh tokens scoped to the token's `aud`.
3. Audits `oidc_logout_post`.
4. Returns `{ "message": "Logged out successfully", "note": ... }`.

The client should still delete its local access and ID tokens. Access tokens
are JWTs and expire naturally (`ACCESS_TOKEN_EXPIRE_MINUTES`, default 30);
blacklisted JTIs are rejected immediately. `GET /oauth2/logout` carries no
bearer token, so it does not blacklist access-token JTIs.

---

## Conformance

| Aspect | Status |
|--------|--------|
| RP-Initiated Logout 1.0 | **Conformant**. |
| `post_logout_redirect_uri` | Exact match against `allowed_post_logout_redirect_uris`. |
| `id_token_hint` + redirect | **Custom, stricter**: required when asking for a redirect. |
| Front-Channel Logout | Supported (iframe `iss` + `sid`), session-targeted (OA-204). |
| `sid` | Derived pairwise `HMAC(user\|client\|auth_time)` (OA-204) — stable per login, rotated per login, never random-fresh. |
| Back-Channel Logout | `backchannel_logout_uri` is stored on the client but **not** executed (no back-channel sender implemented). |
| `state` | Re-appended to the redirect URL. |

---

## Endpoints

| Method | Path | Role |
|--------|------|------|
| GET | `/oauth2/logout` | RP-Initiated Logout (query params; browser redirect flow) |
| POST | `/oauth2/logout` | Bearer-token logout (blacklists JTI, revokes session refresh tokens, audits) |

---

> **Custom vs standard**: the main difference is that `id_token_hint` is
> required when a redirect is requested (the standard recommends it).
> Server-side termination is real: refresh tokens are revoked scoped to the
> token audience (OA-102), POST additionally blacklists the access-token
> `jti`, and auth cookies are cleared on GET. No back-channel logout HTTP
> calls are made.
