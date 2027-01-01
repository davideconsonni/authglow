# Device Authorization Grant (RFC 8628)

For devices without a browser or with poor input (TV, CLI, IoT, smart
display). The user completes approval on a separate device.

---

## Standard

- **Device Authorization Grant** — RFC 8628

---

## Actors

```mermaid
sequenceDiagram
    autonumber
    participant D as Device (Client)
    participant A as AuthGlow Authorization
    participant V as AuthGlow Verify/Approve
    participant T as AuthGlow Token Endpoint
    actor U as User

    D->>A: POST /oauth2/device/authorize (client_id, scope, client_secret for confidential clients)
    A-->>D: device_code, user_code, verification_uri, interval
    D-->>U: "Enter code XXXX-XXXX on the other device"
    U->>V: visits verification_uri (/oauth2/device/verify)
    U->>V: POST /api/oauth2/device/verify (user_code)
    U->>V: POST /api/oauth2/device/approve (user_code)
    V->>V: mark device authorization authorized
    D->>T: POST /oauth2/token (grant_type=device_code, device_code, client_id)
    loop while pending
        T-->>D: authorization_pending / slow_down
    end
    T-->>D: access_token (+ refresh_token only if offline_access was granted)
```

---

## How we support it

### Opt-in resource binding (MCP / RFC 8707)

`POST /oauth2/device/authorize` accepts repeated `resource` form values. When
present, the value is canonicalized, must be one distinct active Resource
Server (`invalid_target` otherwise), and the binding is persisted on the device
authorization. The user verification page displays the resource only for bound
transactions. Token polling must present the matching canonical `resource`;
mismatch/missing on a bound device code or a `resource` on a legacy device code
→ `invalid_target` without consuming the code. A bound device request from a
`dpop_bound=true` client or carrying a `DPoP` proof header is rejected with
`invalid_request`; no device authorization is stored. Consent and access tokens
follow the bound rules (`aud` canonical resource URI, `typ=at+jwt`, resource
scopes, Bearer/no `cnf`, 15-minute default or Resource Server lifetime). Legacy
device requests without `resource` keep the existing behavior.

### Device → server (init)

```
POST /oauth2/device/authorize   (form)   client_id, scope, [client_secret]
```

Validation performed before a code is issued:

- The client must exist and be active; otherwise `401 invalid_client`.
- Confidential clients must present `client_secret` (form post); a missing
  or wrong secret is `401 invalid_client`. Public clients (`token_endpoint_auth_method: none`) omit it.
- The client registration must include the device grant
  (`urn:ietf:params:oauth:grant-type:device_code`); otherwise `400 unauthorized_client`.
- `scope` defaults to `read` and is validated against the client's allowed
  scopes; unknown scopes are `400 invalid_scope`.

Response (RFC 8628 §3.2):

```json
{
  "device_code":               "...",
  "user_code":                 "A1B2-C3D4",
  "verification_uri":          "https://app.example.com/oauth2/device/verify",
  "verification_uri_complete": "https://app.example.com/oauth2/device/verify?user_code=A1B2-C3D4",
  "expires_in":                600,
  "interval":                  5
}
```

Defaults: `DEVICE_CODE_EXPIRE_SECONDS=600` (10 minutes) and
`DEVICE_POLL_INTERVAL_SECONDS=5` (seconds). The `user_code` is generated as
two groups of four uppercase hexadecimal characters (`XXXX-XXXX`, from 4
random bytes). `verification_uri` is built from `FRONTEND_BASE_URL`
(`<FRONTEND_BASE_URL>/oauth2/device/verify`), so set it to the public URL of
the SPA.

### User approves (on another device)

The user opens the `verification_uri` (the SPA route
`/oauth2/device/verify`, pre-filled with `user_code` when using
`verification_uri_complete`; the page is also linked from
`/device-authorizations`). The verify/approve endpoints **require an
authenticated user session** (cookie/first-party):

| Method | Path | Role |
|--------|------|------|
| POST | `/api/oauth2/device/verify` | Look up the `user_code`, return client + scopes (404 invalid/expired, 400 no longer pending) |
| POST | `/api/oauth2/device/approve` | Approve the device (`user_code`) |
| POST | `/api/oauth2/device/deny` | Reject |
| GET | `/api/oauth2/device/authorizations` | List the user's device authorizations |
| POST | `/api/oauth2/device/authorizations/{user_code}/revoke` | Revoke the user's device authorization |

### Device polls

```
POST /oauth2/token   grant_type=urn:ietf:params:oauth:grant-type:device_code
     device_code=...
     client_id=...        (plus client_secret / client assertion as usual)
```

The token endpoint authenticates the client using the same rules as the
other grants (`client_secret_basic`, `client_secret_post`,
`client_secret_jwt`, `private_key_jwt`; public clients send `client_id`),
requires the `refresh_token` grant to be registered when rotating later, and
binds the `device_code` to the client it was issued to (a different client
gets `invalid_grant`). Clients with a DPoP key bound must send a DPoP proof.

> **Deprecation (OA-101):** the legacy `code=` alias is still accepted for one
> release (use is logged as `device_code_alias_used`) but will be removed —
> always send the canonical `device_code=` parameter.

Pending responses (RFC 8628 §3.5):

| Error | Meaning |
|--------|---------|
| `authorization_pending` | User has not answered yet — keep polling at `interval` (not an error) |
| `slow_down` | Polling too fast — the server persists `interval += 5` seconds and returns the new value in the error description |
| `access_denied` | User rejected the request |
| `expired_token` | `device_code` expired |

Once the user has approved: issues an access token and, **only when the
granted scopes include `offline_access`**, a rotating refresh token
(OIDC Core §11). Without `offline_access` the response contains no
refresh token.

---

## Conformance

| Aspect | Status |
|--------|--------|
| Device auth endpoint | RFC 8628 §3.1 **conformant**; requires client authentication for confidential clients. |
| `user_code` | 8-character uppercase hex in `XXXX-XXXX` format (e.g. `A1B2-C3D4`). |
| Polling | Minimum interval enforced server-side (`interval` + persisted `slow_down` increment of 5s). |
| Approval | **Custom**: requires an authenticated user session on `/api/oauth2/device/*` (first-party AuthGlow API, not part of RFC 8628); SPA page at `/oauth2/device/verify`. |
| `verification_uri` | Built from `FRONTEND_BASE_URL` + `/oauth2/device/verify`. |
| `verification_uri_complete` | Issued (`?user_code=...`, UX optimization). |
| Scopes | Default `read`; validated against the client's allowed scopes. Bound mode processes resource scopes separately (RS allowed ∩ grant/policy ∩ consent; no OIDC/reserved scopes; no `offline_access` in bound access-token scope). |
| Resource binding | Opt-in `resource` at device authorize, persisted on the device authorization, matching `resource` required at token polling (`invalid_target` otherwise); bound `dpop_bound` client → `invalid_request`; binding preserved on issued access/refresh tokens. |
| Refresh token | Only issued when the granted scopes include `offline_access`; bound refresh preserves resource binding and runs live policy checks before rotation. |

---

## Endpoints

| Method | Path | Standard | Role |
|--------|------|----------|------|
| POST | `/oauth2/device/authorize` | RFC 8628 §3.1 | Start the flow |
| POST | `/oauth2/token` | RFC 8628 §3.4 | Poll → token |
| POST | `/api/oauth2/device/verify` | custom | Look up user_code (user auth) |
| POST | `/api/oauth2/device/approve` | custom | Approve |
| POST | `/api/oauth2/device/deny` | custom | Reject |
| GET | `/api/oauth2/device/authorizations` | custom | List my authorizations |
| POST | `/api/oauth2/device/authorizations/{user_code}/revoke` | custom | Revoke |

---

> **Custom vs standard**: device initiation and polling follow RFC 8628.
> The verify/approve APIs (`/api/oauth2/device/*`) are a **custom
> first-party extension** that requires an authenticated user session is
> not part of the standard — it serves the front-end approval flow.