# Pushed Authorization Requests (PAR)

Clients push authorization parameters to the server over an
authenticated backchannel and receive a short-lived single-use
`request_uri`. The browser then carries only `client_id` +
`request_uri` instead of the full parameter set (OA-501).

---

## Standard

- **Pushed Authorization Request Endpoint** — RFC 9126
- Required building block of the FAPI 2.0 Security Profile

---

## Actors

```mermaid
sequenceDiagram
    autonumber
    participant C as Client (RP)
    participant P as AuthGlow PAR Endpoint
    participant B as Browser
    participant A as AuthGlow Authorize

    C-->>P: POST /oauth2/par (client auth + authorize params)
    P-->>C: 201 {request_uri, expires_in}
    C->>B: redirect with client_id + request_uri
    B->>A: authorize (request_uri only)
    A->>A: resolve + single-use consume + bind to client
    U->>A: log in + consent (unchanged)
    A-->>C: 302 redirect_uri?code=...&state=...
```

---

## How we support it

### 1. Push (backchannel, authenticated)

```
POST /oauth2/par   (form URL-encoded)
```

Auth like the token endpoint (`client_secret_basic`,
`client_secret_post`, `client_secret_jwt`, `private_key_jwt`;
public clients with `client_id` only). Same validations as
authorize (redirect exact-match, PKCE, grant, scopes).

`resource` is accepted (repeatable) as an **opt-in** resource indicator
(RFC 8707):

- If present: canonicalize, dedupe and require exactly one distinct canonical
  resource (`invalid_target` if missing/malformed/unknown/inactive/tombstoned/
  unauthorized or multiple distinct values), validate the effective bound
  policy/scopes for the client, and persist `resource_server_id` /
  `resource_uri` on the pushed authorization request. Pushed-request resolution
  restores the stored mode; a PAR request cannot override its binding.
- If absent: legacy PAR request, no resource columns.
- Invalid/unknown/unauthorized resource at PAR → `invalid_target` JSON error
  (no redirect — the client has not been sent anywhere yet). A bound PAR
  request from a `dpop_bound=true` client or carrying a `DPoP` proof header →
  `invalid_request` JSON error; no pushed request is stored. PKCE S256 is
  mandatory for all clients (`plain`/missing rejected at PAR).

```
201 { "request_uri": "urn:ietf:params:oauth:request_uri:<opaque>",
      "expires_in": 90 }
```

TTL 90s (`par_request_uri_ttl_seconds`), single-use, bound to the
pushing client. Errors are direct RFC 6749 §5.2 bodies (no
redirect — the client has not been sent anywhere yet).

### 2. Authorize with `request_uri`

```
POST /api/oauth2/authorize   (form)   client_id + request_uri
```

The stored parameters replace the front-channel ones
(`scope`, `state`, PKCE, `nonce`, `prompt`, `max_age`, `claims`, and the
legacy/bound mode with its canonical `resource` binding). A PAR request cannot
override its stored binding: supplying a different/missing `resource` at
authorize/token on a bound request, or a `resource` on a legacy request, yields
`invalid_target`. Unknown/expired/used/foreign `request_uri` → 302
`error=invalid_request`. Clients flagged `require_par` that call
without `request_uri` → 302 `error=invalid_request`.

### 3. curl example (standard confidential client)

Replace the `YOUR_*` placeholders with your values (`BASE` is the
AuthGlow origin, e.g. `https://auth.example.com`).

```bash
# 1. Push (backchannel, HTTP Basic like the token endpoint)
curl -s -X POST "$BASE/oauth2/par" \
  -u "YOUR_CLIENT_ID:YOUR_CLIENT_SECRET" \
  --data-urlencode "redirect_uri=https://app.example.com/cb" \
  --data-urlencode "scope=openid read offline_access" \
  --data-urlencode "state=YOUR_STATE" \
  --data-urlencode "code_challenge=YOUR_CODE_CHALLENGE" \
  --data-urlencode "code_challenge_method=S256" \
  --data-urlencode "resource=https://mcp.example.com/mcp"   # optional: activates bound mode
# 201 {"request_uri":"urn:ietf:params:oauth:request_uri:<opaque>","expires_in":90}

# 2. Authorize with the request_uri (front channel, 90s to spend it)
curl -s -X POST "$BASE/api/oauth2/authorize" \
  --data-urlencode "client_id=YOUR_CLIENT_ID" \
  --data-urlencode "redirect_uri=https://app.example.com/cb" \
  --data-urlencode "request_uri=urn:ietf:params:oauth:request_uri:<opaque>" \
  --data-urlencode "email=YOUR_EMAIL" \
  --data-urlencode "password=YOUR_PASSWORD"
# 200 {"redirect_url":"https://app.example.com/cb?code=...&state=..."}
# (consent/MFA gates may apply first — same as the classic flow)
```

For a bound PAR request, pass the same canonical `resource` to
`POST /oauth2/token` when redeeming the code; the stored binding cannot be
changed to another resource or removed at token time (`invalid_target`; code
stays unconsumed on mode/metadata mismatch). Consent is per
`(user, client, resource)`.

Error cases (all `302` back to `redirect_uri` with `error=invalid_request`):
stale/reused/foreign `request_uri`, `require_par` client without
`request_uri`, `request=` (JAR, unsupported), `response_mode=form_post`.
Bound PAR errors are direct JSON: `invalid_target` (resource/mode/grant/policy
denial, revoked grant tombstone, multiple distinct `resource`),
`invalid_scope` (unknown/unauthorized resource scope), `invalid_request`
(bound DPoP incompatibility).

---

## Conformance

| Aspect | Status |
|--------|--------|
| `request_uri` format | `urn:ietf:params:oauth:request_uri:` + opaque id (RFC 9126 §2.2) |
| TTL | 90s default, configurable |
| Single-use | consume-on-first-presentation (CAS + lock) |
| Client binding | stored `client_id` must match the presenter |
| Resource binding (opt-in) | `resource` canonicalized/validated at push time (single distinct canonical value), persisted on the pushed request; restored by authorize; token/refresh must match the binding (no legacy↔bound switch). |
| PKCE | S256 mandatory for every client (`plain`/missing rejected at PAR). |
| DPoP | Bound PAR requests from `dpop_bound` clients or with a `DPoP` proof are rejected `invalid_request`; legacy DPoP unchanged. |
| `require_par` | Opt-in per client (default off — tightening only) |
| Discovery | `pushed_authorization_request_endpoint` advertised |

---

## Endpoints

| Method | Path | Role |
|--------|------|------|
| POST | `/oauth2/par` | Push params, get `request_uri` (201) |

---

> **Custom vs standard**: `require_par` is our FAPI opt-in flag; everything
> else follows RFC 9126. The token endpoint never sees `request_uri` — it only
> ever redeems `code` as before.

---

## Unsupported: JAR `request=` and `response_mode=form_post` (OA-502)

JWT-secured request objects (`request=`, OIDC Core §6) and pre-registered
`request_uri` values are **not supported**: `authorize` rejects them with a
302 `error=invalid_request` (never silently ignored). The only integrity-
preserving path is PAR (the FAPI 2.0 direction: JAR → PAR). `response_mode=form_post`
is rejected as well — the only response mode issued is `query`.
