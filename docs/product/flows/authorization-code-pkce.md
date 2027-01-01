# Authorization Code + PKCE Flow

Browser-redirect authorization. This is the primary flow for web and
native apps, and the only one that produces an ID token (when the
`openid` scope is requested).

---

## Standard

- **Authorization Code Grant** — RFC 6749 §4.1
- **PKCE (Proof Key for Code Exchange)** — RFC 7636
- **OAuth 2.0 Security BCP** — RFC 9700
- OpenID Connect Core (for the `openid` scope) — OIDC Core 1.0

---

## Actors

```mermaid
sequenceDiagram
    autonumber
    actor U as User (Resource Owner)
    participant B as Browser
    participant C as Client (RP)
    participant A as AuthGlow (Authorization & Token)
    participant T as AuthGlow Token Endpoint
    actor R as Resource Server

    U->>B: starts the app
    B->>C: initiate sign-in
    C-->>A: /api/oauth2/authorize<br>(client_id, redirect_uri, code_challenge S256, state, scope)
    U->>A: log in (cookie or email+password) + MFA
    A->>U: consent screen (single page)
    U->>A: approve consent
    A-->>C: 302 redirect_uri?code=...&state=...
    C-->>T: /oauth2/token (code, code_verifier, client auth)
    T-->>C: access_token, refresh_token, id_token
    C->>R: GET /resource (Authorization: Bearer access_token)
    R-->>C: 200 resource
```

---

## How we support it

Two main steps: the **authorization request** (browser → AuthGlow) and the
**token request** (client → server, backchannel).

### 1. Authorization Request

```
POST /api/oauth2/authorize                (form URL-encoded)
```

> **Come chiamare authorize, per RP diretti (OA-202).** Il
> `authorization_endpoint` in discovery (`{issuer}/oauth2/authorize`) è un
> entry point **front-channel via browser**: l'RP redirige il browser con
> `GET .../oauth2/authorize?response_type=code&client_id=...&...`, la SPA
> (`OAuthAuthorizePage`) guida login+MFA+consenso e poi invia
> `POST /api/oauth2/authorize` internamente. Non chiamare
> `POST /api/oauth2/authorize` server-to-server al posto del browser.
> `response_mode` supportato: solo `query` (default); `fragment` non è
> implementato e non è pubblicizzato (code flow non ne ha bisogno).

Parameters (form):

| Parameter              | Required | Notes |
|------------------------|----------|-------|
| `client_id`            | YES | Must exist and be active. |
| `redirect_uri`         | YES | **Exact** match against registered `redirect_uris`. |
| `response_type`        | YES | `code` only (OIDC Core §3.1.2.1). Missing → `invalid_request`; implicit/hybrid → `unsupported_response_type`. |
| `scope`                | yes (default `read`) | Validated against the client scopes. In bound mode (`resource` present) resource scopes follow Resource Server allowed ∩ grant/policy ∩ consent; OIDC control scopes never leak into the bound access token. |
| `state`                | no (RECOMMENDED) | Opaque nonce, `secrets.token_urlsafe(32)`; echoed verbatim when valid, omitted when absent. Present-but-weak → `302 error=invalid_request` without echo (OA-201). Minimum length is `OAUTH2_STATE_MIN_LENGTH` (default 16, configurable down to 8 for interoperability testing). |
| `resource`             | no (opt-in) | RFC 8707 resource indicator. When present, canonicalized, deduped and restricted to **one distinct canonical value** (v1 local policy; more than one distinct value → `invalid_target`), resolved to an active Resource Server and enters **resource-bound mode**. Absent with no stored binding keeps legacy mode. Missing/malformed/unknown/inactive/tombstoned/unauthorized in a bound transaction → `invalid_target`; a `resource` on a legacy transaction → `invalid_target` (no in-place upgrade). |
| `code_challenge`       | YES | PKCE is **mandatory for all clients** (confidential included) on authorization code; legacy opt-outs are neutralized. |
| `code_challenge_method`| `S256` | Only `S256`; `plain` and missing are rejected at authorize/PAR (breaking hardening). |
| `nonce`                | no | Echoed in the ID token. |
| `prompt`               | no | `none`, `login`, `consent`, `select_account`. |
| `max_age`              | no | Force re-auth if `auth_time` is older. |
| `id_token_hint`        | no | Pre-identifies the user. |
| `claims`               | no | OIDC Core §5.5 — filters ID-token claims (JSON). |
| `acr_values`           | no | Requested ACR for the ID token. |
| `request_uri`          | no | PAR alternative (OA-501): when present, the stored pushed parameters replace all individual ones above; see `par.md` for the curl flow. |
| `request`              | never | JAR objects unsupported — rejected with `request_not_supported` (OIDC Core §3.1.2.6), never read (OA-502). |
| `response_mode`        | `query` only | Anything else (e.g. `form_post`) → `302 error=invalid_request` (OA-502). |

The endpoint:

1. Verifies client, PKCE S256, `redirect_uri`, `resource` (if present) and
   state safety (OA-201, ex VAPT-044). A bound-mode request from a `dpop_bound`
   client is rejected with `invalid_request` after client/redirect validation
   (normal OAuth error redirect; no consent session or code is created).
2. Authenticates the user (cookie-first, then `email`+`password`).
3. Runs MFA if required, then a single-page (login → MFA → consent). In bound
   mode `resource_server_id`/canonical `resource_uri` propagate through consent,
   MFA and federation continuations; consent is per `(user, client, resource)`
   and never reused for another resource or a legacy flow.
4. Issues an **authorization code** (single-use, short-lived) bound to the
   legacy/bound mode (and resource binding when bound) and redirects:

```
HTTP 302  Location: {redirect_uri}?code={code}&state={state}&iss={issuer}
```

If `prompt=none` and not authenticated → `302 ?error=login_required`;
missing bound consent → `consent_required`.

### Token request (backchannel)

```
POST /oauth2/token   (form URL-encoded)   grant_type=authorization_code
```

- `code`, `redirect_uri`, `code_verifier` are required.
- **Confidential** clients authenticate (Basic or `client_assertion`);
  **public** clients authenticate with `client_id` only (PKCE acts as
  the authenticator).
- PKCE `S256`: `SHA256(code_verifier)` MUST match the stored
  `code_challenge`; missing/`plain` non-S256 is rejected at authorize/PAR time.
- The code is **marked used** (CAS-protected) → not reusable.
- `resource` on the token request is checked against the stored binding:
  legacy code + no `resource` → legacy token; legacy code + `resource` →
  `invalid_target` (no in-place upgrade); bound code + missing/mismatched
  `resource` → `invalid_target` (code remains unconsumed); bound code + matching
  canonical `resource` → bound token. Resource/client metadata and live policy
  are validated **before** consuming the code.
- Issues: **access token** (JWT), an **ID token** when `openid` is among the
  scopes, and a rotating **refresh token** only when `offline_access` is among
  the granted scopes.

**Legacy token response** (no `resource`):

```json
{
  "access_token":  "...",
  "token_type":    "Bearer",
  "expires_in":    1800,
  "refresh_token": "...",
  "scope":         "openid profile offline_access",
  "id_token":      "..."
}
```

**Resource-bound token response** (`resource` present/stored):

```json
{
  "access_token":  "<JWT header typ=at+jwt, alg=RS256, kid=...>",
  "token_type":    "Bearer",
  "expires_in":    900,
  "scope":         "mcp:tools",
  "id_token":      "<ID token remains typ=JWT, aud=client_id>"
}
```

Bound access-token contract (RFC 9068 / spec §3.6):

- Header `typ` is exactly `at+jwt`; signed RS256 with the active `kid`.
- `aud` is exactly the canonical `resource_uri` (never `client_id` or
  `authglow-internal`); `client_id` and `azp` equal the requesting OAuth
  client; `sub` is the user (or client for `client_credentials`); `scope`
  contains only resource scopes actually granted (no `openid`/`offline_access`
  leakage); `iss` is the exact configured issuer; `jti` is unique.
- No `cnf` claim; `token_type=Bearer`. Bound flows reject `dpop_bound` clients
  and `DPoP` proof headers with `invalid_request` before code/refresh
  consumption (no silent downgrade). Legacy DPoP remains unchanged.
- Lifetime is the Resource Server `access_token_lifetime` when set, otherwise
  **15 minutes**; `OAuth2Client.access_token_lifetime` is ignored for bound
  tokens. `expires_in` and `exp` reflect the resolved lifetime.
- Resource Servers must validate RS256/JWKS `kid`, exact `iss`, exact `aud`,
  `exp`/`nbf`, `scope`, and JOSE `typ` in `{at+jwt, application/at+jwt}`
  (case-insensitive), rejecting missing/wrong `typ` (including `typ=JWT`/ID
  tokens) and tokens carrying `cnf`. FastMCP 4.2.12 needs the wrapper verifier
  in the MCP example.

In **bound mode** (`resource` present) the response is Bearer-only
(`token_type=Bearer`, no `cnf`), the access-token header carries
`typ=at+jwt`, `aud` is the canonical Resource Server URI, `client_id`/`azp`
identify the requesting client, `scope` contains only granted resource scopes
and the lifetime is the Resource Server's `access_token_lifetime` when set,
otherwise **15 minutes** (the client's `access_token_lifetime` is ignored for
bound tokens). `offline_access` still controls refresh-token issuance but is
never emitted in the bound access-token `scope` or PRM `scopes_supported`.

---

## Resource-bound mode (MCP / RFC 8707 opt-in)

Resource binding is opt-in and activates only when `resource` is supplied (or
already stored on a code/device/refresh/consent/MFA/federation transaction).

- **Mode selection and consistency:** no `resource` + no stored binding stays
  legacy (existing `aud=client_id`, OIDC `/userinfo`, scope and consent
  behaviour). A bound code/device/refresh requires the matching canonical
  `resource` at token/refresh time; missing/mismatched → `invalid_target`
  without consuming the code or rotating the refresh token. A legacy
  transaction rejects a `resource` (`invalid_target`) — there is no in-place
  legacy↔bound switch.
- **Binding propagation:** canonical `resource_server_id` / `resource_uri`
  are persisted through consent, MFA, federation continuations, authorization
  code, device authorization and refresh-token rotation. Consent is stored per
  `(user, client, resource)` with granted scopes; consent for one resource
  never covers another or a legacy flow; `prompt=none` returns
  `consent_required` when missing.
- **Bound access-token contract (RFC 9068):**

  ```json
  {
    "header": {"alg": "RS256", "typ": "at+jwt", "kid": "<active-kid>"},
    "aud": "https://mcp.example.com/mcp",
    "client_id": "<oauth client_id>",
    "azp": "<oauth client_id>",
    "scope": "mcp:tools",
    "sub": "<user id>",
    "iss": "<issuer>",
    "iat": 0,
    "exp": 0,
    "jti": "<unique id>"
  }
  ```

  Resource Servers MUST accept only JOSE `typ` `at+jwt` or
  `application/at+jwt` (case-insensitive), reject missing `typ`, `typ=JWT`
  (including validly signed ID tokens) and other values, verify RS256/JWKS
  `kid`, exact `iss`, exact `aud` equal to the canonical resource URI,
  `exp`/`nbf` and `scope`, and reject tokens carrying `cnf`. The runnable
  FastMCP example enforces `typ`/`cnf` with `TypEnforcingJWTVerifier` because
  FastMCP 4.2.12's `JWTVerifier` does not check `typ`. ID tokens remain
  `typ=JWT`, `aud=client_id`, `azp=client_id`.
- **DPoP exclusion (v1):** a bound request from a `dpop_bound=true` client or
  carrying a `DPoP` proof header is rejected with `invalid_request` (after
  client/redirect validation, before consent/code/refresh consumption or
  rotation) and never silently downgraded to Bearer. Legacy DPoP flows are
  unchanged; bound tokens never carry `cnf`.
- **Errors:** after client/redirect validation, bound errors use the normal
  OAuth redirect with `error`, `error_description`, `state` (if valid) and
  `iss` (RFC 9207): `invalid_target` (resource/mode/grant/policy/tombstone),
  `invalid_scope` (unknown/unauthorized scope, never silently dropped),
  `invalid_request` (bound DPoP incompatibility). Before redirect validation,
  invalid client/redirect returns the existing non-redirect JSON 400 error.
  `insufficient_scope` is a Resource Server 403 challenge, never an AS
  authorize error.

---

## Conformance

| Aspect | Status |
|--------|--------|
| PKCE | **Stricter than the standard (breaking hardening)**. MANDATORY for all clients (not just public), `S256` only; `plain`/missing rejected at authorize and PAR. RFC 7636 + Security BCP require PKCE for **public** clients; here it is required **also for confidential** ones. |
| Resource indicators (RFC 8707) | **Opt-in**: `resource` selects bound mode; exactly one distinct canonical resource per v1 transaction (`invalid_target` otherwise); binding persisted through code/device/refresh; no legacy↔bound upgrade/downgrade. |
| Bound token contract | `typ=at+jwt`, `aud`=canonical resource URI, `client_id`/`azp`=client, resource-only scope, no `cnf`, Bearer, RS lifetime or 15-minute default. Legacy tokens keep `aud=client_id`, `typ=JWT`. |
| Redirect URI | Exact match; dynamic registration. |
| State | **Conformant**: RECOMMENDED, echoed verbatim when valid (floor default 16, configurable via `OAUTH2_STATE_MIN_LENGTH`; max 512; safe charset), omitted when absent; weak values → `invalid_request` redirect without echo. |
| Scope | **Conformant** (OA-203, RFC 6749 §5.2): scope beyond user grant → `400 invalid_scope`, never a silently reduced token. In bound mode effective scopes are RS allowed ∩ grant/policy ∩ consent; OIDC/reserved scopes are never resource scopes. Client-level unknown scopes still filtered per `oauth2_reject_unknown_scopes` (known residual). |
| Consent flow | **Custom UX**: login, MFA and consent all on the **same page** (`/oauth2/authorize`, no inter-phase redirect). Bound consent is per `(user, client, resource)`. |
| Consent memory | "remember" consent → `consent/check` auto-creates the code without re-prompting. `any_client` never bypasses consent. |
| DPoP | Legacy DPoP unchanged. Bound flows reject `dpop_bound` clients/`DPoP` proof headers with `invalid_request`; bound tokens are Bearer-only with no `cnf`. |
| Response type | **Required** (`code` only; missing → `invalid_request`). **Implicit flow rejected** (at the client model level). JAR `request=` rejected with `request_not_supported` (OIDC Core §3.1.2.6). |
| Internal grant auth | Third-party authorize login establishes the OP browser session cookie (SSO), preserving `acr`/`amr`, so `prompt=none`, `max_age` and `id_token_hint` work on subsequent requests. |
| ID token claims | Standard `profile`/`email`/`phone`/`address` claims are returned from UserInfo per OIDC Core §5.4; the ID token carries them only when requested via the `claims` parameter's `id_token` section (plus claim-policy custom claims). |
| Code reuse | A replayed already-used code returns `400 invalid_grant` and revokes the access token issued from that code (RFC 9700 §4.1.2). |
| Response mode | `query` only (OA-202). `fragment`/`form_post` neither emitted nor advertised. |
| Refresh token | Only with scope `offline_access` (OIDC Core §11, OA-206): without it the token response is access-token-only (`id_token` still included for `openid`), no error. Ask `offline_access` up front if you need long-lived sessions. |
| ACR | Values `0/1/2/3` (password, MFA, passkey) exposed in the ID token. |
| Error codes (OA-302) | `invalid_grant`/400: bad/expired code, wrong verifier, redirect mismatch, code issued to another client. `invalid_client`/401: confidential client auth failed only. Bound mode adds `invalid_target`, `invalid_scope`, and `invalid_request` for DPoP incompatibility. |
| Token hashes | `at_hash` always in the ID token; `c_hash` bound to the redeemed code (OA-303, OIDC Core §3.3.2.11). |

---

## Endpoints

| Method | Path | Role |
|--------|------|------|
| POST | `/api/oauth2/authorize` | Auth request + login + MFA + consent |
| POST | `/oauth2/token` | Exchange code+verifier for tokens |
| GET | `/api/oauth2/authorize-info` | Public client info for the page |
| GET | `/api/oauth2/consent/check` | Check remembered consent |
| POST | `/oauth2/consent` | Consent decision |
| GET | `/oauth2/userinfo` | User claims (legacy OIDC only; rejects bound `at+jwt`/`application/at+jwt` tokens) |
| POST | `/oauth2/userinfo` | User claims; access token in Authorization header or form body |

---

> **Custom vs standard**: while staying within the standard, this flow adds
> (1) mandatory PKCE S256 everywhere, (2) validated `state` with redirect-error
> on weak values (never echoed), (3) a
> single-page UI, (4) refresh-token rotation, (5) explicit rejection of
> `implicit` and `password`, and (6) opt-in RFC 8707 resource binding for MCP
> (canonical single-resource audience, `typ=at+jwt`, Bearer-only, per-resource
> consent, bound DPoP rejection). Everything else follows RFC 6749 / RFC 7636.