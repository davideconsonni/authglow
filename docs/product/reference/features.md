# AuthGlow - Feature Catalog

> Complete feature catalog. This file serves as a single reference for regenerating documentation, frontend (React), and consent screens.  
> For implementation details, consult the source code (`authglow/api/`, `authglow/services/`, `authglow/models/`).

---

## 1. User Authentication & Lifecycle

### Public Registration
- Endpoint `POST /api/users` — self-registration with password validation
- Disableable via env `ALLOW_PUBLIC_REGISTRATION=false`
- Configurable password policy: minimum length, uppercase/lowercase/digits/special characters required
- On registration: verification email + welcome email sent
- Audit log: event `user_registered`

### Login
- **Dashboard login**: Authorization Code + PKCE via `/oauth2/authorize` and `/oauth2/token`; the dashboard receives httpOnly session cookies after the callback
- **OAuth2/OIDC login**: `/oauth2/authorize` → login form → redirect with authorization code
- Rate limiting: 30 requests/minute on `POST /api/oauth2/authorize`; MFA verification 10/minute; cookie refresh 30/minute
- Automatic account lockout after 5 consecutive failed attempts (15 minutes)
- User enumeration protection: identical error messages for nonexistent email and wrong password
- Timing side-channel protection: dummy bcrypt verification on unknown-email and expired-password paths (`TIMING_LEAK_PROTECTION=true`), plus a dummy repository read and 0–49 ms jitter in `UserService.get_user_by_email`

### User Invitation (Admin)
- `POST /api/users/invite` — admin invites a new user
- Temporary password generation, welcome email with verification link
- Audit log: event `user_invited`

### Password Reset
- `POST /api/password/reset/request` — request reset (5/hour, anti-abuse)
- Always returns "success" to prevent email enumeration
- One-time token with 30-minute expiration
- `POST /api/password/reset/confirm` — set new password with validation
- Automatic revocation of user's pre-existing active tokens

### Password Change (authenticated user)
- `POST /api/profile/me/change-password` — requires the current password
- Prevents reuse of the same password
- Expired passwords are changed with `POST /api/auth/expired-password/change` after signing in

### Email Verification
- Verification email sent upon registration
- `GET /auth/verify-email?token=...` — SPA confirmation page
- `POST /api/email/verify` — API verification (10/hour)
- `POST /api/email/resend-verification` — resend email (3/hour)

### Phone Verification
- OTP (6-digit numeric code, 10-minute expiry) via pluggable provider
- `POST /api/phone/request` — generate + send code (5/hour)
- `POST /api/phone/verify` — prove code, sets `phone_verified` (10/hour; attempt-capped)
- Providers: `always_allow` (dev default), `infobip_sms`, `infobip_whatsapp` (template-first)
- Message template with `{code}` placeholder; overridable via env and admin settings UI
- Changing the number (profile or admin) resets `phone_verified` automatically
- Feeds OIDC `phone_number_verified` claim (`phone` scope)
- Audit log: events `phone_verification_sent`, `phone_verified`, `phone_verification_failed`
- Full documentation: [phone-verification.md](../guides/phone-verification.md)

### Account Lifecycle
- **Deactivation**: `POST /api/profile/me/deactivate` — account deactivated but recoverable (blocked for federated users)
- **Reactivation**: `POST /api/profile/me/reactivate`
- **Permanent deletion**: `DELETE /api/profile/me` — requires password and explicit confirmation (blocked for federated users)

### Lockout & Brute-Force Protection
- Account lock after N failed attempts (default 5)
- Automatic unlock after timeout (default 15 minutes)
- Counter reset on successful login
- Separate lockout for API keys (5 attempts, 15 minutes)
- Separate lockout for MFA backup codes (3 attempts, 30 seconds)

---

## 2. Multi-Factor Authentication (MFA)

### TOTP (Time-based One-Time Password)
- Standard RFC 6238 algorithm with Google Authenticator / compatible apps
- Enrollment: `POST /api/mfa/enroll` → returns secret, QR code (base64), 10 backup codes
- QR code generated server-side with `qrcode` library
- Enrollment verification: `POST /api/mfa/verify` with first TOTP code
- TOTP secret encrypted at rest (AES-GCM) with key derived from `SECRET_KEY`

### Backup Codes
- 10 one-time codes generated at enrollment
- Usable instead of TOTP (8+ characters)
- Regeneratable: `POST /api/mfa/regenerate-backup-codes`
- Dedicated lockout: 3 failed attempts → 30-second wait
- Codes are hash-verified (bcrypt), never in plaintext after generation

### Trusted Devices
- "Remember this device" option during MFA login
- Fingerprinting: user-agent + IP
- Trusted device list: `GET /api/mfa/trusted-devices`
- Removal: `DELETE /api/mfa/trusted-devices/{id}`
- Trusted device → skip MFA on subsequent logins

### MFA in OAuth2 Flow
- `POST /api/oauth2/authorize` returns `mfa_required: true` + `session_token` instead of an authorization code when MFA is active; the SPA renders the MFA step inline (no redirect to a separate page)
- `POST /api/mfa/verify-oauth-login` (10/minute) — receives `session_token` + `code`, verifies the code, then either returns `consent_session_token` (consent still required) or completes the authorization code
- `POST /oauth2/mfa-verify` (10/minute) — form-based variant (`session_token`, `code`, optional `trust_device`) that verifies the code and returns `authorization_code` + `redirect_url`
- Trust device option available in OAuth2 flow as well

### MFA in first-party login
- `POST /api/oauth2/authorize` returns `mfa_required: true` + `session_token` when MFA is active
- `POST /api/mfa/verify-login` (10/minute) — receives `session_token`, `code`, and optional `trust_device` in the body, verifies the code, rotates a session refresh token and sets the httpOnly session cookies

### MFA Administration
- Admin can reset a user's MFA: `POST /api/admin/users/{id}/reset-mfa` (blocked for federated users — managed by external IdP)
- Admin dashboard shows percentage of users with MFA enabled
- User filter by `mfa_enabled` in admin search

---

## 3. Passkeys (WebAuthn / FIDO2)

### Registration
- `POST /api/passkey/register/begin` — generates credential creation options
- Relying Party ID and Origin configurable via env
- On a deployed instance both must match the public origin (bare hostname in `PASSKEY_RP_ID`, full URL in `PASSKEY_ORIGIN`) — see the URL-variables table in the root README
- Excludes already-registered passkeys to prevent duplicates
- `POST /api/passkey/register/complete` — verifies attestation, saves credential
- Challenge with 5-minute expiration

### Passwordless Authentication
- `POST /api/passkey/auth/begin` — receives email, returns assertion options (30/minute)
- `POST /api/passkey/auth/complete` — verifies assertion (30/minute), sets the httpOnly auth cookies and returns `access_token` + `refresh_token` (access token tagged with the internal first-party audience; inactive users get `401`, suspended users `423`)
- Supports platform authenticator (Touch ID, Windows Hello) and cross-platform (YubiKey)
- Available on both standard login page and OAuth2 authorize page

### Passkey Metadata
- Tracking: `device_type`, `transports`, `backup_eligible`, `backup_state`
- `last_used_at` updated on every authentication
- Sign count to detect authenticator cloning

### User Management
- `GET /api/passkey/list` — lists user's passkeys
- `DELETE /api/passkey/{credential_id}` — removes a passkey
- Managed from the SPA **Security** page (`/security`, `PasskeyManager`); there is no standalone `/passkeys` route

### Admin Management
- `GET /api/admin/users/{id}/passkeys` — passkey count
- `GET /api/admin/users/{id}/passkeys/list` — full list
- `DELETE /api/admin/users/{id}/passkeys/{credential_id}` — forced removal

---

## 4. OAuth 2.0 Authorization Server

### Authorization Code Flow (with PKCE)
- `GET /oauth2/authorize` — single-page login + consent flow (inline)
- `GET /api/oauth2/authorize-info` — returns public client info (name, logo, branding) for the login page
- `POST /api/oauth2/authorize` — authenticates user, returns consent data inline (no separate consent page)
- Verifies `client_id`, `redirect_uri` (exact match against client whitelist)
- Scope validation against client configuration
- PKCE mandatory for **all** clients: `ENFORCE_PKCE=true` by default requires `code_challenge_method=S256`; `plain` is rejected. Per-client `require_pkce` adds the same requirement for that client
- If `require_consent=false`: skips consent, returns auth code directly
- One-time authorization code with expiration (default 10 minutes, `OAUTH2_AUTHORIZATION_CODE_EXPIRE_MINUTES`)
- Race-condition protection: lock + optimistic concurrency versioning on code redemption

### Token Endpoint
- `POST /oauth2/token` (60/minute) — supports 4 grant types: `authorization_code`, `client_credentials`, `refresh_token`, and `urn:ietf:params:oauth:grant-type:device_code`

#### Authorization Code → Token
- Requires `code`, `redirect_uri`, client authentication (public clients send `client_id` without a secret)
- Client auth methods: `client_secret_basic` (HTTP Basic Auth), `client_secret_post`, `client_secret_jwt`, `private_key_jwt`, or `none` for public clients
- Public vs confidential clients: secret required only for confidential
- PKCE validation: `code_verifier` → SHA256 → compared with `code_challenge`; S256 is mandatory for every client
- Issues: access token (JWT RS256), refresh token **only when the granted scopes include `offline_access`** (OIDC Core §11), ID token (if scope `openid`)
- Refresh token with automatic rotation

#### Client Credentials
- `grant_type=client_credentials` with `client_id` + `client_secret` (form body) or HTTP Basic Auth header (`client_secret_basic`), or the JWT client-auth methods
- Token tied to client, no real user
- Perfect for M2M / service-to-service

#### Refresh Token
- `grant_type=refresh_token` with rotation; requires client authentication and the client must be registered for the `refresh_token` grant
- Old refresh token invalidated, new one issued with a fresh full lifetime (`REFRESH_TOKEN_EXPIRE_DAYS`, default 7 days)
- Presenting an already-used token triggers whole-family revocation (theft detection) and returns `401 invalid_grant` with description `Token reuse detected - all tokens in family revoked`
- IP address tracked for audit; RFC 6749 §6 `scope` narrowing supported

### Token Revocation (RFC 7009)
- `POST /oauth2/revoke` (60/minute) — revokes refresh tokens and access tokens
- Requires client authentication (HTTP Basic or form post). Missing credentials or a wrong client secret → `401 invalid_client`; supplying both Basic and form credentials → `400 invalid_request`
- For JWT access tokens: the `jti` is added to the persistent **blacklist** stored through the repository backend (survives restarts and is shared across instances sharing storage), not an in-process set
- Unknown, expired, invalid, or non-owned tokens return `200 {}` without changing anything (anti-scanning, RFC 7009 §2.2); tokens owned by another client are silently ignored

### Token Introspection (RFC 7662)
- `POST /oauth2/introspect` (120/minute) — resource server queries token metadata
- Requires client authentication (`401 invalid_client` on failure)
- Supports access token and refresh token
- Ownership/audience binding: tokens belonging to another client return `{"active": false}`
- Standard RFC 7662 response with `active`, `scope`, `sub`, `exp`, `iat`, `client_id`, etc.; refresh-token responses also include `username`/`email` when active

### Logout (RP-Initiated)
- `GET /oauth2/logout` (60/minute) — supports `id_token_hint`, `post_logout_redirect_uri`, `state`
  - When `post_logout_redirect_uri` is given, `id_token_hint` is required (`400` otherwise); the redirect URI must exactly match one of the client's `allowed_post_logout_redirect_uris` (the client is resolved from the ID token's `aud`)
  - Revokes the session's refresh tokens scoped to the client audience (the client identified by the ID token, or the first-party client for legacy tokens without `aud`), clears auth cookies, and appends `state` to the redirect. GET logout carries no bearer token, so it does not blacklist access-token JTIs; access tokens expire naturally (30 minutes by default)
  - Supports **front-channel logout**: if other clients in the session registered a `frontchannel_logout_uri`, renders hidden iframes with each client's own pairwise `sid` before redirecting
- `POST /oauth2/logout` (60/minute) — requires `Authorization: Bearer <access_token>`; decodes the token, revokes the session refresh tokens, blacklists the access-token `jti`, audits `oidc_logout_post`, and returns `{message: "Logged out successfully", note: ...}`
- The response still reminds clients to delete their local tokens

### Callback Endpoint
- The SPA receives the redirect at `/auth/callback`; the OAuth Playground uses `/admin/playground/oauth/callback`

---

## 5. OpenID Connect (OIDC)

### Discovery
- `GET /.well-known/openid-configuration` — complete OIDC metadata
- `GET /.well-known/jwks.json` — public keys in JWK format (RFC 7517)
- Includes only `active` and `verifying` keys (excludes `revoked`)

### ID Token
- Issued with `authorization_code` grant when scope `openid` is requested
- Contains user claims based on scopes: `profile`, `email`, `phone`, `address`
- RS256-signed with active keyring key
- Supports `nonce` to prevent replay
- Includes `auth_time` claim
- Includes `acr` / `amr` (authentication context class and methods) and `at_hash` / `c_hash` (token / code binding)
- Optional `sid` (session id) for OIDC session management

### UserInfo Endpoint
- `GET /oauth2/userinfo` — returns user claims via Bearer token
- Requires `openid` scope in token
- Supported scopes: `openid`, `profile`, `email`, `phone`, `address`

### Supported Standards
- Scopes: `openid`, `profile`, `email`, `phone`, `address`, `offline_access`
- Response types: `code` only — implicit (`token` / `id_token`) is rejected (OAuth 2.0 Security BCP)
- Grant types: `authorization_code`, `refresh_token`, `client_credentials`, `urn:ietf:params:oauth:grant-type:device_code` (RFC 8628); ROPC (`password`) is not supported
- Client authentication: `client_secret_basic`, `client_secret_post`, `client_secret_jwt`, `private_key_jwt`, `none` (public clients)
- PKCE: `S256` mandatory for all clients (`ENFORCE_PKCE=true` by default; `plain` rejected)

---

## 6. OAuth2 / OIDC Authentication Flows

This section describes the complete OAuth2/OIDC authentication flows handled by AuthGlow,
from the protocol perspective (request/response sequence).

### Authorization Code Flow (with PKCE) — for Web Apps and SPAs

The main flow for web and single-page applications, the only one involving
direct user interaction with AuthGlow (login, consent — on the same page).

```
  User            Client App          AuthGlow             Resource Server
    |                  |                   |                       |
    |  (1) click login |                   |                       |
    |<-----------------|                   |                       |
    |                  | (2) GET /oauth2/authorize                |
    |                  |  ?response_type=code                     |
    |                  |  &client_id=...                          |
    |                  |  &redirect_uri=...                       |
    |                  |  &scope=openid profile email             |
    |                  |  &state=random                           |
    |                  |  &code_challenge=SHA256(verifier)        |
    |                  |  &code_challenge_method=S256             |
    |                  |------------------>|                       |
    |                  |                   |                       |
    |                  | (3) Login page with                      |
    |                  |  client branding (logo, name, etc.)      |
    |                  |<------------------|                       |
    |                  |                   |                       |
    |  (4) enter email |                   |                       |
    |     + password   |                   |                       |
    |<-----------------|                   |                       |
    |                  | (5) POST /api/oauth2/authorize               |
    |                  |  email, password, client_id, ...         |
    |                  |------------------>|                       |
    |                  |                   | (6) Validation:       |
    |                  |                   |  - credentials        |
    |                  |                   |  - client_id          |
    |                  |                   |  - redirect_uri       |
    |                  |                   |  - authorized scopes  |
    |                  |                   |  - account lockout?   |
    |                  |                   |                       |
    |                  |                   | (7) If MFA active and |
    |                  |                   |  device NOT trusted   |
    |                  |                   |  → mfa_required +     |
    |                  |                   |    session_token      |
    |                  | (7a) MFA step     |                       |
    |                  |<------------------|                       |
    |                  | (7b) POST /api/mfa/verify-oauth-login     |
    |                  |  code, session_token                     |
    |                  |  (or /oauth2/mfa-verify form variant)     |
    |                  |------------------>|                       |
    |                  |                   |                       |
    |                  | (8) If MFA OK (or skip), consent screen   |
    |                  |  shown INLINE (same page, no redirect)    |
    |                  |  with client branding, logo, links        |
    |                  |<------------------| (inline response)     |
    |                  |                   |                       |
    |  (9) review      | (10) Consent screen (inline)             |
    |   scopes         |<------------------|                       |
    |<-----------------|                   |                       |
|                  | (11) POST /oauth2/consent                |
|                  |  approved=true                           |
|                  |  session_token                           |
    |                  |------------------>|                       |
    |                  |                   |                       |
    |                  | (12) Redirect with authorization code     |
    |                  |  ?code=AUTH_CODE&state=...               |
    |                  |<------------------| (303 redirect)        |
    |                  |                   |                       |
    |                  | (13) POST /oauth2/token                  |
    |                  |  grant_type=authorization_code           |
    |                  |  code=AUTH_CODE                          |
    |                  |  redirect_uri=...                        |
    |                  |  code_verifier=PLAINTEXT (for PKCE)      |
    |                  |  + client auth (Basic or form)           |
    |                  |------------------>|                       |
    |                  |                   | (14) Validation:      |
    |                  |                   |  - code exists        |
    |                  |                   |  - client_id match    |
    |                  |                   |  - redirect_uri match |
    |                  |                   |  - PKCE S256 verifier |
    |                  |                   |  - code not used      |
    |                  |                   |                       |
    |                  | (15) Token response                      |
    |                  |  { access_token, refresh_token,          |
    |                  |    token_type, expires_in,               |
    |                  |    id_token (if scope=openid) }          |
    |                  |<------------------|                       |
    |                  |                   |                       |
    |                  | (16) GET /api/resource                   |
    |                  |  Authorization: Bearer <access_token>    |
    |                  |------------------------------------------>|
    |                  |                   |                       |
    |                  | (17) Resource data                        |
    |                  |<------------------------------------------|
```

**Flow specifics:**
- **Single-page**: login, MFA, and consent all happen on the same `/oauth2/authorize` page — no separate redirects between phases
- **PKCE**: S256 mandatory for **all** clients (`ENFORCE_PKCE=true` by default); `plain` is rejected. Per-client `require_pkce` also applies
- **MFA**: if the user has MFA active and the device is not trusted, `POST /api/oauth2/authorize` returns `mfa_required: true` + `session_token` and the SPA shows the MFA step inline; after verification (`POST /api/mfa/verify-oauth-login` or `POST /oauth2/mfa-verify`) consent proceeds
- **Consent skip**: if `require_consent=false` on the client, consent is skipped entirely and the auth code is returned directly after login
- **Consent auto-skip**: if the user has already consented (consent is always remembered), authorization returns the redirect directly (no consent phase)
- **One-time code**: authorization code is single-use (protected by lock + cross-process CAS); default lifetime 10 minutes
- **Refresh token rotation**: refresh tokens are issued only when the granted scopes include `offline_access`. Each use invalidates the previous token and issues a new one with a fresh full lifetime; if an already-used token is presented again, its entire token **family** is revoked (`401 invalid_grant`, `Token reuse detected - all tokens in family revoked`) and `refresh_token_reuse_detected` is audited
- **ID token**: issued only if `openid` is among the requested scopes; RS256-signed, contains `nonce` and `auth_time`

### Client Credentials Flow — Machine-to-Machine

Service-to-service authentication flow without user interaction.

```
  Client App (M2M)          AuthGlow               Resource API
        |                      |                        |
        | (1) POST /oauth2/token                       |
        |  grant_type=client_credentials               |
        |  client_id=...                               |
        |  client_secret=...                           |
        |  scope=read write                            |
        |--------------------->|                        |
        |                      | (2) Validation:        |
        |                      |  - client_id & secret  |
        |                      |  - client active?      |
        |                      |  - authorized scopes   |
        |                      |                        |
        | (3) Token response   |                        |
        |  { access_token,     |                        |
        |    token_type,       |                        |
        |    expires_in }      |                        |
        |<---------------------|                        |
        |                      |                        |
        | (4) GET /api/secure                           |
        |  Authorization: Bearer <access_token>         |
        |---------------------------------------------->|
        |                      |                        |
        | (5) Resource data    |                        |
        |<----------------------------------------------|
```

**Specifics:**
- No refresh token issued (ephemeral)
- Token tied to `client_id` (not a real user)
- Scopes limited to those granted to the client
- Perfect for automation, CI/CD, cron jobs, microservices

### Refresh Token Flow — Rotation and Theft Detection

Flow for obtaining new access tokens without requiring login.

```
  Client App                 AuthGlow
      |                         |
      | (1) POST /oauth2/token |
      |  grant_type=refresh_token
      |  refresh_token=RT_OLD
      |  client_id=...
      |------------------------>|
      |                         | (2) Validation:
      |                         |  - RT exists?
      |                         |  - RT expired?
      |                         |  - RT already used? → THEFT! Revoke whole token family
      |                         |  - RT revoked?
      |                         |  - client_id match?
      |                         |  - client authenticated?
      |                         |
      | (3a) Success:          |
      |  { access_token,       |
      |    refresh_token=RT_NEW,  ← new RT, old one invalidated
      |    token_type,         |
      |    expires_in }        |
      |<------------------------|
      |                         |
      | (3b) Theft detected:    |
      |  401 invalid_grant      |
      |  "Token reuse detected  |
      |  - all tokens in family |
      |  revoked"               |
      |<------------------------|
```

**Specifics:**
- Refresh tokens are issued only when the granted scopes include `offline_access`
- Each use invalidates the previous refresh token (rotation)
- New refresh token gets a fresh full lifetime (`REFRESH_TOKEN_EXPIRE_DAYS`, default 7 days), measured from the rotation
- If an already-used token is presented again → automatic revocation of the whole token **family** (`parent_token_id` chain) and audit event `refresh_token_reuse_detected`
- Refresh tokens are opaque: stored as bcrypt `token_hash` plus an HMAC-SHA256 `token_lookup` (keyed with `SECRET_KEY`) used for O(1) lookup; the plaintext is never persisted

### OpenID Connect Discovery Flow

Auto-configuration flow for OIDC clients.

```
  Client OIDC              AuthGlow
      |                        |
      | (1) GET /.well-known/openid-configuration
      |   (OIDC metadata)      |
      |----------------------->|
      | (2) JSON with all      |
      |   endpoints and        |
      |   supported capabilities|
      |<-----------------------|
      |                        |
      | (3) GET /.well-known/jwks.json
      |   (public keys)        |
      |----------------------->|
      | (4) JSON JWK set with  |
      |   active and verifying |
      |   RSA keys             |
      |<-----------------------|
      |                        |
      | (5) GET /oauth2/userinfo
      |  Authorization: Bearer <access_token>
      |----------------------->|
      | (6) User claims        |
      |  (sub, email, name,    |
      |   picture, etc.)       |
      |<-----------------------|
```

### OpenID Connect Logout (RP-Initiated)

```
  User          Client App          AuthGlow
    |                |                   |
    | (1) click      |                   |
    |  "logout"      |                   |
    |<---------------|                   |
    |                | (2) GET /oauth2/logout
    |                |  ?id_token_hint=ID_TOKEN
    |                |  &post_logout_redirect_uri=...
    |                |  &state=...
    |                |------------------>|
    |                |                   | (3) Validate ID token
    |                |                   |  Verify redirect URI
    |                |                   |  Audit log
    |                |                   |
    |                | (4) Redirect to   |
    |                |  post_logout_redirect_uri
    |                |<------------------|
    |                |                   |
    | (5) landing page                   |
    |<---------------|                   |
```

**Note:** Logout is server-side session termination, not stateless:
- `GET /oauth2/logout` requires `id_token_hint` whenever `post_logout_redirect_uri` is supplied, validates the redirect against the client's `allowed_post_logout_redirect_uris`, revokes the session's refresh tokens scoped to the ID token audience, clears auth cookies, and (if the client registered `frontchannel_logout_uri` on any session client) renders front-channel logout iframes carrying each client's pairwise `sid` before redirecting with `state`.
- `POST /oauth2/logout` requires `Authorization: Bearer <access_token>`; it blacklists the access-token `jti`, revokes the session refresh tokens for the token audience, audits `oidc_logout_post`, and returns a JSON acknowledgement.
- Access tokens are JWTs and expire client-side; blacklisted JTIs are rejected immediately. The client should still delete its local tokens.

### Token Revocation (RFC 7009)

```
  Client App (authenticated)  AuthGlow
      |                           |
      | POST /oauth2/revoke       |
      |  token=REFRESH_OR_ACCESS  |
      |  token_type_hint=...      |
      |  client auth (Basic/form) |
      |-------------------------->|
      |                           | Bad/missing client auth → 401 invalid_client
      |                           | Refresh token (owned) → revoked
      |                           | Access JWT (owned) → jti added to persistent blacklist
      |                           | Unknown/non-owned token → no-op
      | 200 {}                    |
      |<--------------------------|  ← RFC 7009 §2.2: valid client, 200 for any token
```

Note: client authentication failures are **not** swallowed as `200 {}`; they return
`401 invalid_client` (RFC 6749 §5.2). Supplying both Basic and form credentials →
`400 invalid_request`.

### Token Introspection (RFC 7662)

```
  Resource Server            AuthGlow
      |                         |
      | POST /oauth2/introspect |
      |  token=ACCESS_OR_RT     |
      |  (client auth required) |
      |------------------------>|
      |                         | For JWT access token:
      |                         |  decode, verify expiration
      |                         | For refresh token:
      |                         |  verify DB, revocation status
      |                         |
      | { active: true/false,   |
      |   scope, sub, exp,      |
      |   client_id, username } |
      |<------------------------|
```

### OAuth2/OIDC Endpoint Overview

| Endpoint | Method | RFC | Description |
|----------|--------|-----|-------------|
| `/oauth2/authorize` | GET | 6749 | Authorization page (SPA route; the `authorization_endpoint` advertised in discovery) |
| `/api/oauth2/authorize` | POST | 6749 | Authorization request: authenticates and returns consent data, an MFA challenge, or a code |
| `/oauth2/token` | POST | 6749, 8628 | Token endpoint (authorization_code, client_credentials, refresh_token, device_code) |
| `/oauth2/revoke` | POST | 7009 | Token revocation |
| `/oauth2/introspect` | POST | 7662 | Token introspection |
| `/oauth2/userinfo` | GET | OIDC | UserInfo endpoint |
| `/oauth2/logout` | GET, POST | OIDC | RP-Initiated logout |
| `/oauth2/consent` | POST | — | Process consent decision (called inline from authorize page) |
| `/api/oauth2/consent/check` | POST | — | Check if user has existing consent (auto-skip) |
| `/api/oauth2/authorize-info` | GET | — | Public client info for the authorize login page |
| `/oauth2/mfa-verify` | POST | — | MFA verification during OAuth2 flow |
| `/oauth2/device/authorize` | POST | 8628 | Device Authorization Grant — issues `device_code` + `user_code` |
| `/api/oauth2/device/verify` | POST | 8628 | Verify the `user_code` the user entered |
| `/api/oauth2/device/approve` | POST | 8628 | Approve an authorization request |
| `/api/oauth2/device/deny` | POST | 8628 | Deny an authorization request |
| `/api/oauth2/device/authorizations` | GET | 8628 | List the current user's device authorization requests |
| `/api/oauth2/device/authorizations/{user_code}/revoke` | POST | 8628 | Revoke a device authorization request |
| `/.well-known/openid-configuration` | GET | OIDC | Discovery metadata |
| `/.well-known/jwks.json` | GET | 7517 | JWK Set |
| `/api/meta` | GET | — | Public metadata: `demo_mode`, banner text, and (when enabled) demo credentials |
| `/api/demo/inbox` | GET | — | Demo only: emails "sent" to a given address (verification/reset codes); `404` when demo is off |
| `/oauth2/jwks/status` | GET | — | Keyring status (active / verifying / revoked keys) |
| `/oauth2/register` | POST | 7591 | Dynamic Client Registration |
| `/oauth2/register/{client_id}` | GET, PUT, DELETE | 7592 | DCR management (read / update / delete a registered client) |
| `/oauth2/par` | POST | 9126 | Pushed Authorization Requests (OA-501) |

---

## 7. OAuth2 Client Management

### Client CRUD (Admin)
- `POST /api/oauth-clients` — create OAuth2 client (60/hour rate limit)
- `GET /api/oauth-clients` — list with pagination and `active_only` filter
- `GET /api/oauth-clients/{id}` — single client detail
- `PUT /api/oauth-clients/{id}` — update (120/hour)
- `DELETE /api/oauth-clients/{id}` — delete (60/hour)
- Client secret is shown ONLY ONCE at creation

### Client Properties
- `client_name`, `description`, `logo_uri`, `homepage_uri`, `terms_uri`, `privacy_uri`
- `branding` — typed `ClientBranding` object for consent-screen theming: `primary_color`, `surface_color`, `text_color`, `font_family`, `border_radius`, `logo_url`, plus optional `light` and `dark` `BrandingVariant` overrides (no arbitrary CSS)
- `redirect_uris` — whitelist URI list for callback
- `allowed_post_logout_redirect_uris` — exact-match whitelist for RP-Initiated Logout redirects
- `frontchannel_logout_uri` — optional OIDC Front-Channel Logout iframe URL
- `allowed_scopes` — authorized scopes for this client
- `grant_types` — allowed grant types (authorization_code, client_credentials, refresh_token, device_code, etc.)
- `token_endpoint_auth_method` — `client_secret_basic`, `client_secret_post`, `client_secret_jwt`, `private_key_jwt`, or `none` (public)
- `public_jwk` — public JWK registered for `private_key_jwt` client auth
- `client_secret_jwt_key` — server-minted symmetric key for HS256 `client_secret_jwt` (shown once, Fernet-encrypted at rest)
- `dpop_bound` — if true, token endpoint requires a DPoP proof (RFC 9449) and issues sender-constrained tokens
- `require_par` — if true, authorize requires a pushed `request_uri` (RFC 9126, OA-501)
- `is_confidential` — if true, requires client_secret for token endpoint
- `require_pkce` — if true, PKCE is mandatory for this client (S256 is already mandatory for every client while `ENFORCE_PKCE=true`, the default)
- `require_consent` — if true, always show consent screen; if false, skip consent and return auth code directly
- `access_token_lifetime` / `refresh_token_lifetime` — per-client TTL fields stored on the client record (exposed via the API). Access-token issuance currently uses the global `ACCESS_TOKEN_EXPIRE_MINUTES` (default 30) and refresh tokens the global `REFRESH_TOKEN_EXPIRE_DAYS` (default 7 days)
- Activation/deactivation: `POST /api/oauth-clients/{id}/activate` and `/deactivate`

### Secret Rotation
- `POST /api/oauth-clients/{id}/rotate-secret` (60/day) — new secret shown only once
- `POST /api/oauth-clients/{id}/rotate-jwt-key` (60/day) — rotates the symmetric `client_secret_jwt` key

### Default Client (Fallback)
- Predefined client via env (`OAUTH2_CLIENT_ID`/`OAUTH2_CLIENT_SECRET`)
- Acts as fallback if no dynamic client matches

---

## 8. OAuth2 Consent Management

### Consent Screen
- Single-page inline consent: login → consent all on `/oauth2/authorize` (no separate consent page)
- Shows: client logo, name, description, requested scopes with descriptions, branding links
- Per-client branding via the typed `ClientBranding` fields (`primary_color`, `surface_color`, `text_color`, `font_family`, `border_radius`, `logo_url`, optional light/dark variants) — no arbitrary CSS
- Neutral default theme (slate/white) when no branding is configured
- If user `require_consent=false` on client: consent skipped entirely
- If user already consented: auto-skip consent screen (consent is always persisted automatically)
- `POST /oauth2/consent` — approve/deny; consent is always persisted automatically
- "Consent is always persisted automatically — no checkbox required."
- Denial → redirect with `error=access_denied`
- `GET /api/oauth2/authorize-info` — public endpoint returning client branding for the login page

### Consent Administration
- `GET /api/admin/oauth-consents` — list all consents with pagination
- Filter by user email
- Includes: user, client, scope, dates, revocation status
- `POST /api/admin/oauth-consents/{id}/revoke` — revoke consent

### Consent Preview
- Eye/Preview button in the OAuth Clients table (only for clients with `require_consent=true`)
- Modal preview shows the exact consent screen with the client's branding, scopes, and logo applied

### Scope Descriptions
- `openid`, `profile`, `email`, `phone`, `address`, `offline_access`, `read`, `write` with human-readable descriptions
- Custom scopes use generic fallback description (`Access to {scope}`)
- Descriptions shown in consent screen and admin preview

---

## 9. Refresh Token Management

### Creation and Rotation
- Refresh tokens created during the `authorization_code` and `device_code` grants, and by the first-party dashboard flow — **only when the granted scopes include `offline_access`** (OIDC Core §11)
- Automatic rotation: each use invalidates the previous one and generates a new child token (`parent_token_id` chain)
- Theft detection: if an already-used token is presented again → revocation of the token's whole **family** (root + descendants), `401 invalid_grant` (`Token reuse detected - all tokens in family revoked`), audit event `refresh_token_reuse_detected`
- Configurable expiration: `REFRESH_TOKEN_EXPIRE_DAYS` (default 7 days), reset to the full lifetime on every rotation. The client model also carries a `refresh_token_lifetime` field, but issuance currently reads the global setting
- Storage: bcrypt `token_hash` + HMAC-SHA256 `token_lookup` keyed with `SECRET_KEY`; the plaintext token is never persisted
- IP address and user-agent recorded; client must be authenticated and registered for the `refresh_token` grant

### Cache
- In-memory cache of valid refresh tokens (TTL 60s, max 5000 entries)
- Reduces I/O on storage for frequent validations

### Administration
- `GET /api/admin/sessions` — list active sessions with details (user, client, IP, scopes)
- `POST /api/admin/tokens/refresh/{id}/revoke` — admin forced revocation
- `POST /api/admin/sessions/cleanup` — cleanup expired tokens
- `POST /api/tokens/refresh/revoke-all` — user revokes all their tokens (logout everywhere)

---

## 10. API Key Management

### Creation and Usage
- `POST /api/keys` — create API key (60/hour) with name, scopes, optional expiration
- Key (plaintext) shown ONLY ONCE
- Format: `ak_` + random (stored as bcrypt hash)
- Usable via `X-API-Key` header or `Authorization: Bearer ak_...`
- `POST /api/token/api-key` — exchange API key for JWT access token (10/minute)

### CRUD
- `GET /api/keys` — list own keys
- `GET /api/keys/{id}` — single key detail (owner or admin)
- `PATCH /api/keys/{id}` — update (name, scopes, status)
- `POST /api/keys/{id}/revoke` — revoke (deactivates but retains)
- `DELETE /api/keys/{id}` — permanent deletion

### Security
- Brute-force lockout: after 5 failed attempts → 15-minute lock
- Audit trail: creation, usage, revocation, lockout
- Usage tracking: IP, user-agent, last use timestamp
- Keys are bcrypt-hashed — never in plaintext after creation

### Administration
- `GET /api/admin/keys` — global list with pagination and filtering
- `GET /api/admin/users/{id}/keys` — keys for a specific user
- `POST /api/admin/keys/cleanup` — cleanup expired/inactive keys

---

## 11. Role-Based Access Control (RBAC)

### Permission Management
- Full CRUD: `POST/GET/DELETE /api/rbac/permissions` (plus `GET /api/rbac/permissions/{permission_id}`)
- Each permission has `name` and `description`
- Seeded permission vocabulary: `users.manage`, `sessions.manage`, `clients.manage`, `resource_servers.read`, `resource_servers.manage`, `keys.manage`, `system.manage`, `roles.manage`, `admin.read`, `roles.read`
- Admin authority is **role-based, not scope-based**: holding the OAuth `admin` scope does not grant admin endpoints. The seeded **Authglow Administrator** role grants the administrative permissions, and routes are gated with `require_user_with_permission(...)` / admin-role checks

### Role Management
- Full CRUD: `POST/GET/PATCH/DELETE /api/rbac/roles`
- Each role has: `name`, `description`, `permissions` (list), `is_system`
- System roles are not editable/deletable
- `PATCH` supports partial update
- `GET /api/rbac/roles/{id}` returns full details with permission expand

### User-Role Assignment
- `POST /api/rbac/user-roles` — assign role to user
- Supports assignment expiration (`expires_at`)
- `DELETE /api/rbac/user-roles/{user_id}/{role_id}` — remove role
- `GET /api/rbac/user-roles/{user_id}` — roles for a user (with role name and email)
- Users can see their own roles; viewing others' roles requires `roles.read`

### User Permissions
- `GET /api/rbac/users/{user_id}/permissions` — all effective permissions
- Calculated as union of permissions across all assigned roles
- Includes `is_admin` flag
- Cache and recursive resolution

---

## 12. Admin Dashboard & Management

### Dashboard Statistics
- `GET /api/admin/stats` — aggregate statistics:
  - Total, active, inactive users
  - Users with MFA and percentage
  - New users: today, this week, this month

### User Management
- Search with filters: free text (email, first name, last name), `is_active`, `mfa_enabled`
- Server-side pagination: `limit` (max 500) and `offset`
- `GET /api/admin/users/search` — search and filter
- `GET /api/admin/users/{id}` — user detail (AdminUserDetail)
- `PUT /api/admin/users/{id}` — modify (active, email verified, scopes, name)
- `DELETE /api/admin/users/{id}` — delete (cannot delete self; blocked for federated users)
- Prevents self-deactivation/deletion

### Bulk Operations
- `POST /api/admin/users/bulk` — bulk operations:
  - `activate` / `deactivate`
  - `assign_scope` / `remove_scope`
  - `delete`
- Success/failure report per user

### Session Management
- `GET /api/admin/sessions` — all active sessions with details
- `POST /api/admin/tokens/refresh/{id}/revoke`
- `POST /api/admin/sessions/cleanup`
- SPA route: `/admin/sessions`

### Consent Management
- `GET /api/admin/oauth-consents` — consent list with email filter
- `POST /api/admin/oauth-consents/{id}/revoke`
- SPA route: `/admin/consents`

### Password Reset Admin
- `GET /api/admin/password-resets` — reset token list (with `active_only` filter)
- `GET /api/admin/users/{id}/password-resets` — token for a specific user
- `POST /api/admin/users/{id}/revoke-resets` — revoke all active tokens
- `POST /api/admin/password-resets/cleanup` — cleanup expired
- `GET /api/admin/password-resets/stats` — statistics

### Admin SPA Routes
- `/admin` — dashboard
- `/admin/users` — user management
- `/admin/oauth-clients` — OAuth2 clients
- `/admin/api-keys` — API keys
- `/admin/password-resets` — password resets
- `/admin/sessions` — active sessions
- `/admin/consents` — OAuth2 consents
- `/admin/rbac` — roles and permissions
- `/admin/jwk-keys` — JWK keys
- `/admin/federation` — federation providers
- `/admin/device-authorizations` — device authorization requests (+ `/admin/device-authorizations/new` tool)
- `/admin/settings` — runtime settings (editable; restart-required fields flagged)
- `/admin/rate-limits` — rate-limit configuration and live status
- `/admin/webhooks` — webhooks and deliveries
- `/admin/playground` — OAuth Playground
- `/admin/playground/oauth/callback` — OAuth Playground redirect callback

### Admin Settings & Rate Limits
- `GET /api/admin/settings` — current runtime settings grouped by category (secrets excluded), with `restart_required` metadata (60/minute)
- `PATCH /api/admin/settings` — update overridable runtime settings, persisted via `SettingsOverrideService` (60/minute)
- `GET /api/admin/settings/schema` — settings schema metadata for the settings UI (60/minute)
- `GET /api/admin/rate-limits` — current per-route rate limits (60/minute)
- `PUT /api/admin/rate-limits/config` — update per-route rate-limit overrides (30/minute)
- `GET /api/admin/rate-limits/status` — live rate-limit status (60/minute)

### JWK Key Management
- `GET /api/admin/jwk-keys` — keyring status (all keys)
- `POST /api/admin/jwk-keys/rotate` — rotate active key
- `POST /api/admin/jwk-keys/{kid}/revoke` — revoke key (not the active one)
- Active key is copied to `private_key.pem` / `public_key.pem` for compatibility (regular file copies, not symlinks, so the keystore works on Windows too)

---

## 13. User Profile & Preferences

### User Profile
- `GET /api/profile/me` — full profile (UserProfileResponse)
- `PATCH /api/profile/me` — update profile (name, avatar, bio, etc.)
- `GET /api/users/me` — basic authenticated user info

### Password Change
- `POST /api/profile/me/change-password` — requires current + new password

### Email Change
- `POST /api/profile/me/change-email` — requires password for confirmation, sends verification

### User Preferences
- `GET /api/profile/me/preferences` — saved preferences
- `PATCH /api/profile/me/preferences` — update preferences
- Model: `UserPreferences` (`email_notifications`, `security_alerts`, `marketing_emails`, `theme`, `language`, `timezone`, `profile_visibility`, `show_email`, `session_timeout`, `require_mfa_always`)

### User SPA Routes
- `/dashboard` — personal dashboard
- `/profile` — profile management
- `/security` — security settings, including passkey management (`PasskeyManager`) and MFA
- `/sessions` — active refresh-token sessions
- `/api-keys` — personal API keys
- `/device-authorizations` — approved/pending device authorization grants

---

## 14. Security Features

### Rate Limiting
- Per-IP with `slowapi` (in-memory storage, suitable for single-process; use an orchestrator/gateway limiter when scaling horizontally)
- Per-route limits and overridable configuration, e.g. `POST /api/oauth2/authorize` 30/min, `POST /oauth2/token` 60/min, `POST /api/users` 120/min, password reset request 5/hour, MFA verify 10/min, passkey authentication 30/min, API key creation 60/hour, OAuth client creation 60/hour. See [§30](#30-oidc-endpoint-rate-limits) and `/api/admin/rate-limits`
- `SlowAPIMiddleware` integrated; live limits and config are exposed on `/admin/rate-limits`

### CSRF Protection
- CSRF token bound to the HttpOnly `csrf_session_id` cookie and validated by `CSRFMiddleware` on cookie-authenticated state-changing requests; bearer-token requests are CSRF-immune by construction
- Token expiration: 30 minutes
- Tokens are persisted through the repository layer; failures emit `csrf_token_mismatch`

### CORS
- Configurable via env: `CORS_ALLOWED_ORIGINS`, `CORS_ALLOW_CREDENTIALS`, etc.
- Automatic warning if `credentials=true` with wildcard headers (violation of Fetch standard)
- Support for multiple origins, specific methods and headers

### Security Headers (OWASP)
- Content-Security-Policy (configurable)
- X-Frame-Options: DENY
- X-Content-Type-Options: nosniff
- Referrer-Policy: strict-origin-when-cross-origin
- X-Permitted-Cross-Domain-Policies: none
- HSTS (HTTP Strict Transport Security) with max-age and includeSubdomains
- Permissions-Policy (configurable)

### HTTPS Enforcement
- HTTP → HTTPS redirect middleware in production
- Configurable status code (default 301)
- Disableable via `ENFORCE_HTTPS=false` for local development

### Request Body Size Limiter
- Middleware rejecting payloads over `MAX_REQUEST_BODY_SIZE_MB` (default 10MB)
- Protects against DoS via oversized payloads

### Timing Side-Channel Protection
- Dummy bcrypt verification on unknown-email login and expired-password paths (`verify_dummy_password_async`, VAPT-050)
- Dummy repository read plus 0–49 ms random jitter in `UserService.get_user_by_email` to normalize found vs. not-found profiles
- Disableable via `TIMING_LEAK_PROTECTION=false`

### Password Policy
- Configurable minimum length (default 8)
- Configurable requirements: uppercase, lowercase, digits, special characters
- Server-side validation on registration, change, reset

### Password Hashing
- bcrypt for all passwords (users, API key hash, backup codes)
- TOTP secret encrypted with AES-GCM (key derived from SECRET_KEY)
- RSA private keys encrypted at rest

### Secure Token Design
- JWT signed with RS256 (RSA 2048 bit)
- ID token, access token, refresh token with separate scopes and TTLs
- Refresh token: bcrypt hash plus an HMAC-SHA256 lookup keyed with `SECRET_KEY`, never stored in plaintext
- Automatic key rotation with configurable period (default 90 days)

---

## 15. Storage System (fsspec & Repository Layer)

### Storage Architecture
- Services depend on repository Protocols (`authglow/repositories/protocols/`), not concrete files
- `REPOSITORY_BACKEND` selects the repository implementation: `file` (default) or `postgres` (requires `DATABASE_URL` plus an explicit `alembic upgrade head` schema). A new backend registers via `register_backend()`
- The `file` repository reads/writes JSON through an fsspec filesystem selected by `STORAGE_BACKEND` (`file`, `s3`, `gcs`, `abfs`) and rooted at `STORAGE_PATH`
- JWT keyring persistence lives under `KEYS_DIR` (fsspec file store, independent of `REPOSITORY_BACKEND`)

### Supported Object Stores
- **file** - local filesystem, human-readable JSON
- **s3** - AWS S3
- **gcs** - Google Cloud Storage
- **abfs** - Azure Blob Storage

### Configuration
- `STORAGE_BACKEND`, `STORAGE_PATH`, `KEYS_DIR` via env
- Cloud-specific credentials: `AWS_ACCESS_KEY_ID`, `GOOGLE_APPLICATION_CREDENTIALS`, etc.
- Transparent switch: no service or API code changes needed

### Stored Data
- Users, email index, user preferences, login history, security events, admin actions
- Sessions, refresh tokens, token blacklist, authorization codes, PAR requests, device authorizations
- OAuth2 clients, consents, federated identities, federation providers
- API keys, API-key claim policies, client and global claim policies
- Email verification, phone verification, password reset tokens, CSRF tokens
- MFA secrets, backup codes, trusted devices, passkeys and WebAuthn challenges
- RBAC roles, permissions, user-role assignments
- Settings overrides, rate-limit config, webhooks and deliveries
- JWT keyring (`keys_dir`), including the persisted setup token

### Concurrency
- Named in-process locks for read-modify-write operations
- Optimistic concurrency versioning for cross-process (authorization code redemption)
- Separate locks per resource (`user:<id>`, `email_index`, etc.)

### Cache
- In-memory user cache (TTL 300s, max 2000 entries)
- Refresh token cache keyed by `token_lookup` (TTL 60s, max 5000 entries)
- Backed by `cachetools.TTLCache`; optional Redis support in the cache layer

---

## 16. Email System

### Supported Providers
- **console** — prints to stdout (development)
- **file_storage** — saves JSON to filesystem (debug)
- **smtp** — sends via SMTP server
- **sendgrid** — SendGrid API
- **mailgun** — Mailgun API
- **resend** — Resend API

### Email Templates
- HTML + text for each type:
  - **email_verification** — email verification link
  - **welcome** — welcome with temporary password (invite) or without (registration)
  - **password_reset** — reset link with expiration
  - **security_alert** — security event notification
- Jinja2 templates stored as files under `backend/authglow/templates/emails/` (edited in source/deployment, not from the admin UI)
- Variables: `user_name`, `verification_url`, `reset_url`, `company_name`, etc.

### Configuration
- `EMAIL_BACKEND`, `EMAIL_FROM_ADDRESS`, `EMAIL_FROM_NAME`
- SMTP: host, port, username, password, TLS
- SendGrid: API key
- Mailgun: API key, domain, optional API base URL for EU domains
- Resend: API key, optional API base URL

---

## 17. UI Customization & Theming

### Server-side Branding Settings
- Scalar settings: `COMPANY_NAME` (default `"AuthGlow"`), `LOGO_URL` (optional), `FAVICON_URL` (optional)
- Available via environment variables and the runtime settings API (`GET/PATCH /api/admin/settings`, persisted by `SettingsOverrideService`); email templates use `company_name`
- The bundled SPA ships with its built-in AuthGlow branding and design tokens; it does not currently fetch these Settings
- There are no `UI_*` theming variables, no `ui_context` dictionary, and no server-rendered Jinja2 page templates - the UI is a React SPA

### Per-client Consent Branding
- Each OAuth2 client can define a typed `ClientBranding` object (`primary_color`, `surface_color`, `text_color`, `font_family`, `border_radius`, `logo_url`, plus optional `light` and `dark` `BrandingVariant` overrides)
- Applied to the authorize/consent screen rendered by the SPA; arbitrary custom CSS is not supported

### SPA Theme
- Themes: `professional` (default light), `dark`, and `auto` (follows `prefers-color-scheme`)
- Stored in `localStorage` under `auth-theme` and synced to the user's profile preferences (`theme`) when signed in
- Theme switcher available in the SPA; theme tokens are implemented with Tailwind CSS and CSS custom properties

---

## 18. Initial Setup Wizard

### Flow
- `GET /api/setup/check` (20/minute) - returns `{needs_setup, message}`; setup is needed when the user store is empty
- `/setup` - SPA wizard route (guarded when setup is already complete)
- `POST /api/setup/create-admin` (5/minute) - create the first administrator
  - Requires `Authorization: Bearer <setup_token>` (403 when missing or invalid; 500 if no setup token is configured)
  - Returns `404` once any user exists
  - Validates the password policy (400 on failure)
  - Sets scopes `["read", "write"]`, `is_bootstrap=True`, `email_verified=True`, and assigns the seeded **Authglow Administrator** RBAC role
  - Returns `{message, user_id, email}`; protected by a named lock to prevent concurrent creation

### Setup Token
- Configured explicitly via `SETUP_TOKEN`, or generated on first boot and persisted to `<keys_dir>/setup_token`
- The generated token is logged once at `WARNING` as `setup_token_generated` and reused across restarts (no regeneration on reload)
- The token remains on disk after setup; the endpoint is permanently closed once the first user exists

---

## 19. Audit Logging

### Tracked Events
Audit events are structured JSON logs written through `structlog` (`authglow.audit`). Examples by area:
- **Authentication & sessions**: `login_success`, `login_failed`, `logout`, `session_created`, `session_revoked`, `account_locked`, `account_unlocked`
- **Account & profile**: `user_registered`, `user_invited`, `profile_updated`, `email_changed`, `email_verified`, `email_verification_failed`, `phone_verified`, `phone_verification_failed`, `password_changed`, `password_reset_requested`, `password_reset_completed`, `password_reset_failed`, `account_deleted`
- **MFA, passkeys & trusted devices**: `mfa_enabled`, `mfa_disabled`, `mfa_verified`, `mfa_failed`, `backup_codes_generated`, `backup_code_used`, `backup_code_failed`, `passkey_registered`, `passkey_authenticated`, `passkey_authentication_failed`, `passkey_deleted`, `trusted_device_added`, `trusted_device_removed`
- **OAuth2/OIDC**: `authorization_code_issued`, `authorization_code_redeemed`, `access_token_issued`, `access_token_refreshed`, `id_token_issued`, `refresh_token_issued`, `refresh_token_rotated`, `refresh_token_revoked`, **`refresh_token_reuse_detected`**, `token_introspected`, `consent_granted`, `oauth2_consent_denied`, `consent_revoked`, `device_code_created`, `device_code_authorized`, `device_code_denied`, `device_code_expired`, `oidc_logout`, `oidc_logout_post`, `par_request_created`
- **OAuth2 clients & admin**: `oauth_client_created/updated/deleted/activated/deactivated`, `oauth_client_secret_rotated`, `oauth_client_jwt_key_rotated`, DCR `oauth_client_dynamic_registration/updated_dcr/deleted_dcr`, `admin_user_created/updated/deleted`, `admin_role_assigned/removed`, `admin_consent_revoked`, `admin_token_revoked`, `admin_mfa_reset`, `admin_revoked_password_resets`, `jwk_key_rotated`, `jwk_key_revoked`
- **API keys**: `api_key_created`, `api_key_used`, `api_key_revoked`, `api_key_rotated`, `api_key_expired`, `api_key_invalid`, `api_key_locked`
- **Federation**: `federated_login_initiated`, `federated_login_success`, `federated_login_failed`, `federated_account_linked`, `federated_account_unlinked`
- **Security & system**: `csrf_token_mismatch`, `rate_limit_exceeded`, `brute_force_detected`, `suspicious_activity`, `all_refresh_tokens_revoked`, `unhandled_exception`

### Severity Levels
- Default levels: `info`, `warning`, `critical`; callers can override with `info`/`warning`/`error` (unhandled exceptions use `error`)

### Email Privacy
- `AUDIT_EMAIL_LOG_LEVEL`: `hash` (default, SHA-256-based), `mask` (obscures local/domain parts), `none` (plaintext; rejected in production)
- IP addresses are truncated/masked and user agents truncated regardless of level

---

## 20. JWK Key Management

### Keyring
- Multi-key system with keyring (`data/keys/keyring.json`)
- Each key has: `kid` (unique ID), `created_at`, `status`, `algorithm`, `key_size`
- States: `active` (only one), `verifying` (to validate existing tokens after rotation), `revoked`
- Smart loading: migrates legacy format, generates new keys if absent, auto-rotates

### Auto-Rotation
- Configurable period: `JWT_KEY_ROTATION_DAYS` (default 90)
- Disableable: `JWT_AUTO_ROTATE=false`
- On rotation: new key `active`, old key → `verifying`
- JWKS endpoint exposes both `active` and `verifying` (not `revoked`)

### Manual Rotation
- `POST /api/admin/jwk-keys/rotate` — immediate
- `POST /api/admin/jwk-keys/{kid}/revoke` — revoke (not the active one)

### Backward Compatibility
- Symlinks `private_key.pem` and `public_key.pem` → active key
- Legacy format supported and automatically migrated

### Encryption
- Private keys encrypted with AES-GCM (key derived from `SECRET_KEY`)
- Public keys in plaintext (needed for JWT/JWKS verification)

---

## 21. Middleware & Infrastructure

### Middleware Stack

Requests pass through, outermost first:
1. `RequestIDMiddleware` — correlation ID, set before any other middleware
2. `CORSMiddleware` — cross-origin headers
3. `CSRFMiddleware` — CSRF gate, outside the routers
4. `HttpsEnforcementMiddleware` — HTTP→HTTPS redirect
5. `MaxBodySizeMiddleware` — request size limit
6. `SecurityHeadersMiddleware` — OWASP headers
7. `SlowAPIMiddleware` — rate limiting
8. `ProxyHeadersMiddleware` — trusted proxy headers (innermost)

### Framework
- **FastAPI** with `uvicorn`
- OpenAPI docs (`/docs`, `/redoc`, `/openapi.json`) are **off by default**; enable via env `ENABLE_DOCS=true`
- Health check: `GET /health` (liveness); readiness: `GET /health/ready` (checks PostgreSQL when `REPOSITORY_BACKEND=postgres`)

### Configuration
- `pydantic-settings` with `.env` file
- Automatic validation (`SECRET_KEY` min 32 characters, warning for placeholder)
- `get_settings()` with `@lru_cache` (singleton)

### Docker
- Two images published on Docker Hub for `linux/amd64` and `linux/arm64`:
  - `hellview/authglow` (root `Dockerfile`): Python 3.13-slim runtime with the FastAPI API and the pre-built React SPA served from one origin
  - `hellview/authglow-backend` (`backend/Dockerfile`): API only (no SPA assets)
- Both run as the unprivileged `appuser` (uid 1000), default to `PORT=8080` and `UVICORN_WORKERS=1`, and declare a `HEALTHCHECK` against `GET http://127.0.0.1:$PORT/health`
- Volume for data persistence (`/app/data`); `.env` or environment variables for runtime configuration
- Published automatically on `v*` tag pushes by `.github/workflows/docker-publish.yml`; see [Docker Guide](../getting-started/docker.md)

### Test Suite
- Unit tests (150 files): services, models, API handlers, and repository Protocol conformance checks
- Integration tests (43 files): API endpoints, CORS, HTTPS, rate limits, security headers
- Conformance tests (2 files): OAuth2/OIDC matrix and PAR (`tests/conformance/`)
- Contract tests (5 files): API and protocol contracts (`tests/contracts/`)
- A parametrized Protocol conformance suite (`tests/unit/repositories/test_protocols.py`) drives contract checks across every repository implementation
- `conftest.py` with shared fixtures
- `pytest` with `asyncio_mode=auto` (performance micro-benchmarks excluded by default via `-m 'not performance'`)
- Frontend: 91 Vitest test files and 10 Playwright specs (`frontend/e2e/`)

---

## Application Module Overview

| Module | API Router | Service | Models |
|--------|-----------|---------|--------|
| Auth (aggregator) | `api/auth.py` (mounts `oauth_authorize.py`, `oauth_token.py`, `session.py`, `account.py`, `auth_public.py`) | `services/jwt.py`, `services/password.py`, `services/oauth2.py`, `services/auth/token_blacklist.py` | `models/user.py`, `models/token.py` |
| MFA | `api/mfa.py` | `services/mfa.py` | `models/mfa.py` |
| Passkeys | `api/passkey.py` | `services/passkey.py` | `models/passkey.py` |
| OAuth2 Adv. | `api/oauth2_advanced.py` | `services/refresh_token.py`, `services/dpop.py` | `models/refresh_token.py` |
| OAuth2 Clients | `api/oauth_client.py` | `services/oauth_client.py`, `services/client_jwt_auth.py` | `models/oauth_client.py` |
| OAuth2 Consent | `api/oauth_consent_handler.py` | `services/oauth_consent.py`, `services/session.py` | `models/oauth_consent.py`, `models/session.py` |
| OIDC | `api/oidc.py` | `services/oidc.py`, `services/jwt.py`, `services/oidc_claims.py`, `services/acr.py` | `models/oidc.py` |
| PAR | `api/par.py` | `services/par.py` | `models/par.py` |
| Device Auth | `api/device_auth.py` | `services/device_auth.py` | `models/token.py` (`DeviceAuthorization`) |
| Claim Policy | `api/claim_policy.py` | `services/claim_policy.py` | `models/claim_policy.py`, `models/api_key_claim_policy.py` |
| OAuth2 Clients (Admin) | — | `services/oauth_client.py` | `models/oauth_client.py` |
| RBAC | `api/rbac.py` | `services/rbac.py` | `models/rbac.py` |
| API Keys | `api/api_key.py` | `services/api_key.py` | `models/api_key.py` |
| Webhooks | `api/webhooks.py` | `services/webhook_dispatcher.py` | `models/webhook.py`, `models/webhook_delivery.py`, `models/webhook_events.py` |
| Password Reset | `api/password_reset.py` | `services/password_reset.py` | `models/password_reset.py` |
| Email Verify | `api/email_verification.py` | `services/email_verification.py` | `models/email_verification.py` |
| Phone Verify | `api/phone_verification.py` | `services/phone_verification.py`, `services/phone/` | `models/phone_verification.py` |
| User Profile | `api/user_profile.py` | `services/user_profile.py` | `models/user_profile.py`, `models/user_preferences.py` |
| Admin | `api/admin.py` (aggregates `admin_users.py`, `admin_sessions.py`, `admin_consents.py`, `admin_keys.py`, `admin_device.py`, `admin_stats.py`), `api/admin_settings.py` | uses user, audit, mfa, passkey, device-auth and rate-limit services | `models/admin.py`, `models/rate_limit_config.py` |
| Setup | `api/setup.py` | — | — |
| Meta / Demo | `api/meta.py`, `api/demo.py` | `services/demo.py`, `services/email/demo_mailbox.py` | — |
| Core | — | `services/audit.py`, `services/csrf.py`, `services/email/`, `services/security_event.py`, `services/security_notifications.py`, `services/login_history.py`, `services/admin_action.py`, `services/settings_override.py`, `services/rate_limit_config.py` | — |
| Config | — | `core/config.py`, `core/crypto.py`, `core/cache.py`, `core/rate_limit.py`, `core/concurrency.py`, `core/password.py`, `core/permissions.py`, `core/datetime.py`, `core/async_io.py`, `core/http_client.py`, `core/jwt_singleton.py`, `core/pii.py` | — |
| Middleware | — | `middleware/security_headers.py`, `middleware/request_body_size.py`, `middleware/https_enforcement.py`, `middleware/proxy_headers.py`, `middleware/request_id.py`, `middleware/csrf.py`, `middleware/settings_base.py` | — |
| Federation | `api/federation.py` | `services/federation.py`, `services/federation_provider.py`, `services/federation_state.py`, `services/federation_callback.py` | `models/federation.py` |
| Email | — | `services/email/base.py`, `console.py`, `factory.py`, `file_storage.py`, `smtp.py`, `sendgrid.py`, `mailgun.py`, `resend.py` | `models/email.py` |

---

## 22. OIDC Federation (External Identity Providers)

AuthGlow can act as a generic OIDC Relying Party, delegating authentication to external identity providers. All providers use the same configuration and code path - there are no provider-specific adapters (SPID, GitHub, Facebook, Apple, and others are configured as OIDC providers if they expose a compatible OIDC discovery endpoint).

### Federated Login
- OIDC Discovery from the provider's `issuer` (`.well-known/openid-configuration`)
- Authorization Code flow toward the external IdP with the provider's configured scopes and a signed, stateless `state` JWT (HS256, 10-minute expiry, binding `provider_id`, `nonce`, and optional OAuth2 context)
- Static callback URI: `${BASE_URL}/api/federation/callback` (no `?provider_id=` suffix required; the provider is resolved from the signed state, and a `provider_id` query parameter, if supplied, must match the state)
- ID token validation: signature via the provider JWKS, `iss`, `aud`, `exp`, `iat`, and `nonce` (when present); UserInfo is fetched and claims are mapped
- Identity resolution on `(provider_id, external_id)`: existing links are reused; an existing local account with the same email is linked only when the IdP asserts `email_verified` (otherwise `403`); inactive accounts get `403`, suspended accounts `423`
- New federated users are created with `email_verified=true`, scopes `["read"]`, a random unusable password hash, and `is_federated=true`
- Subsequent logins can refresh `first_name` (from mapped `given_name` or `name`) and `last_name` (from `family_name`); `picture` is mapped but not copied to the user record
- OAuth2 bridge: when initiated with `client_id` and `oauth_redirect_uri` (plus optional `scope`, `app_state`, `code_challenge`, `code_challenge_method`, `response_type`, `oidc_nonce`), the callback continues into AuthGlow's OAuth2 authorization-code/consent flow
- Per-provider enable/disable toggle without deleting configuration

### Configuration Model (`ExternalIdpConfig`)
- `label`, `description`, `issuer` (http/https only), `client_id`, `client_secret`, `scopes` (default `["openid","profile","email"]`), `icon_uri`, `logo_uri`
- `enabled` (default `true`)
- `auth_levels` - optional list stored as metadata (e.g. `["L1","L2","L3"]`); `acr_values` is forwarded to the IdP only when explicitly supplied on the login endpoint
- `visible_contexts` - default `["dashboard","oauth2"]`; filters where the provider appears in the login UI
- `claims_mapping` - object `{external_idp_claim: local_field}`; default:
  `{"sub": "external_id", "email": "email", "name": "name", "given_name": "given_name", "family_name": "family_name", "picture": "picture"}`
- `rate_limit_per_minute` - optional per-provider override (1-1000)
- API responses use `ExternalIdpConfigResponse` and omit `client_secret`

### Admin Endpoints
- `POST /api/federation/providers` - create provider (30/minute; permission `clients.manage`; validates issuer scheme)
- `GET /api/federation/admin/providers` - list all providers including disabled (permission `clients.manage` or `admin.read`)
- `GET /api/federation/admin/providers/{provider_id}` - single provider (same permissions)
- `PUT /api/federation/admin/providers/{provider_id}` - partial update (60/minute; `clients.manage`)
- `DELETE /api/federation/admin/providers/{provider_id}` - delete (60/minute; `clients.manage`)
- `PATCH /api/federation/admin/providers/{provider_id}/toggle` - flip `enabled` (`clients.manage`)

### Public Endpoints
- `GET /api/federation/providers` (120/minute) - enabled providers; optional `?context=dashboard|oauth2` filters by `visible_contexts`; returns `id`, `label`, `description`, `icon_uri`, `logo_uri`
- `GET /api/federation/login/{provider_id}` (20/minute) - starts the federated login; `404` if missing/disabled, `502` if the IdP cannot be reached; accepts `redirect_uri`, `acr_values`, and optional OAuth2 bridge parameters
- `GET /api/federation/callback` (30/minute) - handles the IdP redirect; `400` on invalid/expired state or provider mismatch
- `POST /api/oauth2/federated-consent` - exchanges the pending consent-session cookie (`__Host-authglow-consent-session`) for consent-screen data when federation bridges into an OAuth2 consent flow

### Login UI Integration
- Federation buttons render below the password form under "or continue with"
- Shown on the standard login page (`/auth/login`, `context=dashboard`) and the OAuth2 authorize page (`/oauth2/authorize`, `context=oauth2`)
- Provider icon/logo and label come from the public providers endpoint; nothing renders when no provider matches the context

### Integration Guides
- [Google](../guides/federation/google.md)
- [CIE (Carta d'Identita Elettronica)](../guides/federation/cie.md) - CIE-specific claims such as `codice_fiscale` and `nis` can be added to `claims_mapping`; only `external_id`, `email`, `given_name`/`name`, and `family_name` are written to the local user by the current callback

---

## 23. Supported OAuth 2.0 / OIDC Standards

| Standard                                    | Version  | Status                  |
|---------------------------------------------|----------|-------------------------|
| OAuth 2.0                                   | RFC 6749 | Compliant (no ROPC)     |
| OAuth 2.0 Authorization Server Metadata      | RFC 8414 | Compliant               |
| OIDC Core 1.0                               | Spec 1.0 | Compliant               |
| OIDC Discovery 1.0                          | Spec 1.0 | Compliant            |
| OIDC Dynamic Client Registration            | RFC 7591 | Compliant, except `software_statement` (rejected: no trust anchor, OA-205) |
| Pushed Authorization Requests               | RFC 9126 | Compliant (`require_par` opt-in, OA-501) |
| OIDC DCR Management                          | RFC 7592 | Compliant            |
| PKCE                                        | RFC 7636 | Mandatory, S256 only    |
| Token Revocation                            | RFC 7009 | Compliant               |
| Token Introspection                         | RFC 7662 | Compliant               |
| JWT Profile for OAuth 2.0 Client Auth       | RFC 7523 | Compliant            |
| Device Authorization Grant                  | RFC 8628 | Compliant                |
| DPoP (sender-constrained tokens)            | RFC 9449 | Compliant, ES256              |
| FAPI 2.0 Security Profile                    | Part 2   | Partial — see section 31 |
| OAuth 2.0 Security BCP                       | RFC 9700 | Compliant               |

---

## 24. Client Authentication Methods

Per RFC 7591 §2, the `token_endpoint_auth_method` field on a client
registration declares how the client authenticates to the token
endpoint:

| Method                | Algorithm | Use case                                                              |
|-----------------------|-----------|----------------------------------------------------------------------|
| `client_secret_basic` | (secret)  | Standard HTTP Basic auth. Server stores a bcrypt hash of the secret.   |
| `client_secret_post`  | (secret)  | Client secret in the form body. Same hashing as Basic.                 |
| `client_secret_jwt`   | HS256     | FAPI-aligned symmetric client auth (RFC 7523). Key is server-minted. |
| `private_key_jwt`     | RS256     | FAPI-aligned asymmetric client auth. Public JWK registered at DCR.   |
| `none`                | —         | Public clients only. PKCE mandatory.                                   |

### `client_secret_jwt` (HS256, RFC 7523)

The client signs a JWT with a per-client symmetric key (`client_secret_jwt_key`).
The server mints the key at client creation and shows it exactly once; the
plaintext is never persisted, only a Fernet-encrypted copy is stored on disk.
The JWT must include `iss`, `sub`, `aud`, `exp`, and `jti`; `aud` must equal
the token endpoint URL; single-use `jti` provides replay protection.

### `private_key_jwt` (RS256, RFC 7523)

The client registers a public JWK (`public_jwk`) at DCR time and signs the
assertion with the matching private key. Verification rules are identical to
`client_secret_jwt`, using the registered JWK instead of the symmetric key.

---

## 25. DPoP — Sender-Constrained Tokens (RFC 9449)

Opt-in per client via the `dpop_bound` flag. When enabled:

- The token endpoint requires a DPoP proof JWT in the `DPoP:` header on every
  request. ES256 only.
- Access tokens are issued with `cnf={"jkt": "<thumbprint>"}` (RFC 7800) and
  `token_type=DPoP` (instead of `Bearer`).
- UserInfo requires a fresh proof with `ath` bound to the token's SHA-256.

DPoP proof claims: `htm`, `htu`, `iat` (short-lived, max 120s), `jti`
(replay-protected via an in-process cache), and `jwk` in the header.

---

## 26. OIDC ID Token Claims and ACR Mapping

`services/jwt.py:create_id_token` emits standard OIDC claims. Required claims
(`iss`, `sub`, `aud`, `exp`, `iat`) are always set; optional claims are set
when the corresponding scope or parameter is present: `auth_time`, `nonce`,
`acr`, `amr`, `azp`, `sid`, `at_hash`, `c_hash`.

**ACR / AMR mapping** (`services/acr.py`):

| Auth path                                | `acr` value         | `amr` value             |
|-----------------------------------------|--------------------|--------------------------|
| Password only                           | `1`                | `["pwd"]`                |
| Password + TOTP / backup code           | `2`                | `["pwd", "mfa"]`         |
| Password + WebAuthn / Passkey           | `3`                | `["pwd", "mfa"]`         |
| `prompt=none` (no interactive auth)     | `0`                | `[]`                     |

The `at_hash` and `c_hash` claims bind the ID token to the access token and
the authorization code respectively (left-half SHA-256), and `sid` links it to
the auth session.

---

## 27. OIDC Authorization Request Parameters

| Parameter          | Required | Notes                                                   |
|--------------------|----------|---------------------------------------------------------|
| `response_type`    | YES      | `code` only — implicit rejected.                         |
| `client_id`        | YES      | Must match a registered client.                         |
| `redirect_uri`     | YES      | Exact match against `redirect_uris` (HTTPS, localhost excepted). |
| `scope`            | yes (typical `openid`) | Standard OIDC scopes.                               |
| `state`            | recommended | Validated, persisted on the authorization code.       |
| `code_challenge`   | YES (S256) | PKCE mandatory.                                          |
| `code_challenge_method` | `S256` only | `plain` rejected.                                  |
| `nonce`            | optional      | Echoed in the ID token.                                 |
| `prompt`           | optional      | `none`, `login`, `consent`, `select_account`.           |
| `max_age`          | optional      | Forces re-authentication if `auth_time` is older.       |
| `id_token_hint`    | optional      | Pre-fills the login form.                               |
| `acr_values`       | optional      | Requested Authentication Context Class.                 |
| `login_hint`       | optional      | Pre-fills the email.                                    |
| `ui_locales`       | optional      | UI language preference.                                 |

---

## 28. OIDC Session Management & Logout

| Endpoint                  | Method | Notes                                                                      |
|---------------------------|--------|----------------------------------------------------------------------------|
| `GET /oauth2/logout`      | GET    | RP-Initiated Logout. When `post_logout_redirect_uri` is present, `id_token_hint` is required (`400` otherwise). Resolves the client from the ID token `aud`, validates the redirect against `allowed_post_logout_redirect_uris`, revokes the session's refresh tokens scoped to that audience, clears auth cookies, renders front-channel logout iframes (if any session client registered `frontchannel_logout_uri`), and redirects with `state` appended. |
| `POST /oauth2/logout`     | POST   | Requires `Authorization: Bearer <access_token>`. Decodes the token, blacklists the access-token `jti`, revokes the session's refresh tokens for the token audience, audits `oidc_logout_post`, and returns `{message, note}`. |
| `GET /oauth2/userinfo`    | GET    | Standard OIDC claims scoped to the granted `scope`. |

- Logout parameters: `id_token_hint`, `post_logout_redirect_uri`, and `state`
- Front-channel logout iframes carry each client's own pairwise `sid` (never another client's `sid`); a lookup failure degrades to the hint client only
- `GET /oauth2/logout` carries no bearer token and therefore does not blacklist access-token JTIs; access tokens expire naturally (`ACCESS_TOKEN_EXPIRE_MINUTES`, default 30)
- `POST /oauth2/logout` persists the JTI blacklist through the token blacklist repository, so revocation survives restarts and is shared across instances using the same storage
- Clients should still delete their local tokens after logout

---

## 29. Discovery (`/.well-known/openid-configuration`)

Advertises issuer, authorization / token / userinfo / device-authorization
endpoints, `jwks_uri`, `registration_endpoint`, supported scopes, grant types
(`authorization_code`, `refresh_token`, `client_credentials`,
`urn:ietf:params:oauth:grant-type:device_code`), response types (`code` only),
`token_endpoint_auth_methods_supported`, `code_challenge_methods_supported`
(`S256`), `claims_supported`, and `dpop_signing_alg_values_supported`
(`ES256`).

---

## 30. OAuth2 / OIDC Endpoint Rate Limits

All limits are per client IP via `slowapi` (`get_remote_address`) unless noted; admins can inspect and override them from `/admin/rate-limits` (`GET /api/admin/rate-limits`, `PUT /api/admin/rate-limits/config`).

| Endpoint                                     | Rate limit        |
|----------------------------------------------|-------------------|
| `GET /.well-known/openid-configuration`      | 120/minute        |
| `GET /.well-known/jwks.json`                 | 120/minute        |
| `GET /oauth2/jwks/status`                    | 120/minute        |
| `GET /oauth2/userinfo`                       | 120/minute        |
| `GET /oauth2/logout`                         | 60/minute         |
| `POST /oauth2/logout`                        | 60/minute         |
| `POST /api/oauth2/authorize`                 | 30/minute         |
| `POST /api/oauth2/consent/check`             | 30/minute         |
| `POST /oauth2/consent`                       | 30/minute         |
| `POST /oauth2/token`                         | 60/minute         |
| `POST /api/token/api-key`                    | 10/minute         |
| `POST /oauth2/revoke`                        | 60/minute         |
| `POST /oauth2/introspect`                    | 120/minute        |
| `POST /oauth2/par`                           | 60/minute         |
| `POST /oauth2/device/authorize`              | 30/minute         |
| `POST /api/oauth2/device/verify`             | 30/minute         |
| `POST /api/oauth2/device/approve`            | 30/minute         |
| `POST /api/oauth2/device/deny`               | 30/minute         |
| `POST /api/oauth2/device/authorizations/{user_code}/revoke` | 30/minute |
| `GET /api/oauth2/device/authorizations`      | 60/minute         |
| `POST /oauth2/register`                      | 120/minute        |
| `GET /oauth2/register/{id}`                  | 120/minute        |
| `PUT /oauth2/register/{id}`                  | 120/minute        |
| `DELETE /oauth2/register/{id}`               | 60/minute         |
| `POST /oauth2/mfa-verify`                    | 10/minute         |
| `POST /api/mfa/verify-login`                 | 10/minute         |
| `POST /api/mfa/verify-oauth-login`           | 10/minute         |
| `POST /api/passkey/auth/begin`               | 30/minute         |
| `POST /api/passkey/auth/complete`            | 30/minute         |
| `POST /api/users` (registration)             | 120/minute        |
| `POST /api/password/reset/request`           | 5/hour            |
| `POST /api/password/reset/confirm`           | 10/hour           |
| `POST /api/email/verify`                     | 10/hour           |
| `POST /api/email/resend-verification`        | 3/hour            |
| `POST /api/phone/request`                    | 5/hour            |
| `POST /api/phone/verify`                     | 10/hour           |
| `GET /api/federation/providers`              | 120/minute        |
| `GET /api/federation/login/{provider_id}`    | 20/minute         |
| `GET /api/federation/callback`               | 30/minute         |
| `POST /api/federation/providers`             | 30/minute         |
| `PUT/DELETE /api/federation/admin/providers/{provider_id}` | 60/minute |
| `GET /api/meta`                              | 60/minute         |
| `GET /api/demo/inbox`                        | 60/minute         |

Notes:
- The limiter uses in-memory storage, so counters are per process; use an external gateway or orchestrator limiter when scaling horizontally
- Per-client `rate_limit_per_minute` is stored on federation providers; per-route overrides are persisted through the rate-limit config repository and refreshed by workers

---

## 31. FAPI 2.0 Capability Summary

| FAPI 2.0 requirement                        | Status | Where                                              |
|---------------------------------------------|--------|----------------------------------------------------|
| Asymmetric client auth (`private_key_jwt`)  | ✅     | `client_jwt_auth.py` — `OAuth2Client.public_jwk`   |
| Symmetric client auth (`client_secret_jwt`) | ✅     | `client_jwt_auth.py` — `client_secret_jwt_key`     |
| PKCE with S256                              | ✅ default-on | `Settings.enforce_pkce` (default True)        |
| `state` parameter validation                | ✅     | authorization endpoint                             |
| HTTPS-only redirect URIs                    | ✅     | `oidc.py:_validate_redirect_uri`                   |
| `amr` / `acr` claim propagation             | ✅     | `services/acr.py`                                  |
| `at_hash` / `c_hash` on ID token            | ✅     | `services/jwt.py`                                  |
| Refresh-token rotation (single-use)         | ✅     | `RefreshTokenService.validate_and_rotate`          |
| DPoP sender-constrained tokens              | ✅ opt-in | `services/dpop.py` — `dpop_bound` (OA-503)       |
| PAR (Pushed Authorization Requests)         | ✅ opt-in | `api/par.py` — `require_par` (OA-501)            |
| JAR `request=` objects                      | ❌ by decision | rejected, use PAR (OA-502)                   |
| JARM (JWT-secured Auth Response)            | ❌ non-goal | superseded — only `code` is emitted (OA-502) |
| mTLS client authentication                  | ❌ waived | needs TLS-infra project (OA-503)                  |
| `aud` presence on resource servers          | ✅     | choke points require `aud` (OA-504)                |
| Code lifetime ≤ 30s                         | 🟡     | Set `OAUTH2_AUTHORIZATION_CODE_EXPIRE_MINUTES=0.5` |

See [FAPI.md](FAPI.md) for the decided profile (default vs opt-in), derogations, and follow-ups (OA-505).

---

## 32. Demo Mode (Public Sandbox)

Opt-in public sandbox for letting anonymous visitors log in and try the
product. **Orthogonal to `app_env`** — a demo deployment keeps
`app_env=production`, so every production security validator (SECRET_KEY
strength, OAuth2 defaults, DEBUG) still applies. Enabled with `DEMO_MODE=true`.

- **Seeded demo admin** - on startup `seed_demo_user()` (`services/demo.py`)
  creates (or refreshes) the well-known demo user (`DEMO_USER_EMAIL`, default
  `admin@example.com`) with OAuth scopes `["read", "write"]` and the
  **Authglow Administrator** RBAC role (admin authority comes from the role,
  not a scope). The password is generated at boot with
  `secrets.token_urlsafe(16)`, rotates on every restart, and is
  **never logged or persisted**. The seed is idempotent - on a stateless demo
  instance (no disk) the user is recreated after every reset.
- **Warning banner + demo credentials** - `GET /api/meta` (public,
  rate-limited `60/minute`) returns `{"demo_mode": false}` when demo mode is
  off; when `demo_mode=true` it also returns `demo_banner_text`, the demo
  email, and the boot-time password. The frontend surfaces a warning banner on
  the login page, the OAuth authorize page, and inside the app shell for
  authenticated users.
- **Demo inbox (no mail provider needed)** - demo instances typically run
  without an SMTP/API provider (`EMAIL_BACKEND=console`), so emails land on
  `stderr` and anonymous visitors never see their verification/reset codes.
  When `demo_mode=true` the email factory wraps every provider in
  `DemoCapturingEmailProvider` (`services/email/demo_mailbox.py`): the send
  still goes to the configured provider (console output is unchanged for the
  operator) and the rendered message is also captured in an **in-memory
  mailbox** (wiped on every restart, like the rest of the stateless demo
  data). `GET /api/demo/inbox?email=...` (public, rate-limited `60/minute`)
  returns the emails addressed to that address, and the frontend shows them
  in a "Demo inbox" panel on the post-registration login page, the email
  verification page, and the password-reset "check your email" screen, so the
  visitor can copy the code directly.
- **Security rationale** — the demo credential self-expires on every boot,
  demo mode is off by default, and the intended deployment has no persistent
  storage, so a compromised demo admin cannot cause lasting damage. The demo
  inbox is public by design (codes for a given address are visible to anyone
  who knows it — the same exposure as the demo password on `/api/meta`) and
  is a hard `404` when `demo_mode=false`.

---

## 33. Change Log

| Date       | Change                                                                         |
|------------|--------------------------------------------------------------------------------|
| 2026-12-29 | 1.0.0 documentation pass: corrected OAuth2/OIDC endpoint behavior (PKCE, offline_access, logout, revocation/introspection, device flow), federation endpoints, RBAC vocabulary, SPA routes, theming, storage repository layer, Docker images, rate limits, audit events, and demo mode details. |
| 2026-12    | Catalog realigned with the current API surface: router split (`api/auth.py` aggregator), middleware stack, test counts, endpoint paths. |
| 2026-09    | Added PAR (`POST /oauth2/par`, RFC 9126) and its conformance coverage.         |
| 2026-08    | Added demo inbox (`GET /api/demo/inbox`, in-memory email capture in demo mode). |
| 2026-08    | Added demo mode (`/api/meta`, seeded sandbox admin, warning banner).          |
| 2026-08    | Unified replacement of the root and `docs/` FEATURES catalogs into this file.  |
| 2026-06-27 | OIDC/FAPI standards catalog (device auth, DPoP, client JWT auth, FAPI 2.0).    |


---

## Resource Servers (MCP / API catalog)

- Admin section `/admin/resource-servers` and API `/api/resource-servers` (create, list, view, edit, enable/disable, delete)
- Canonical immutable `resource_uri` with live preview; invalid URIs rejected; permanent `resource_uris` registry/tombstones prevent reuse
- Defaults: MCP Server `any_client`, API `restricted`; `client_access_policy` governs user-delegated flows only (`disabled` does not block an explicit M2M grant; `is_active=false` blocks all flows)
- Scope definitions (name, display name, description; no OIDC standard scopes, `offline_access` or reserved `admin`)
- Optional Advanced consent metadata (logo/documentation/policy/terms links), access-token lifetime 300–86400s and introspection client
- Introspection client: select an existing active confidential OAuth client, create a dedicated confidential client inline (one-time secret display) or unlink via `POST/DELETE /api/resource-servers/{id}/introspection-client`; no linked client leaves the Resource Server in JWKS-only mode (bound introspection disabled)
- Bound RFC 7662 introspection (linked confidential caller only, all-or-nothing active response without `email`/`username`, HTTP 200 `{"active": false}` on any live-policy failure, no partial scope); legacy introspection/revocation unchanged
- Revocation ownership uses token `client_id` when present and falls back to `aud` for legacy access tokens; legacy access tokens are actually blacklisted on owner revocation; no `grant_id` cascade in v1 (refresh/consent revocation blocks refresh and live introspection while offline JWTs remain valid until `exp`)
- RBAC permissions `resource_servers.read` / `resource_servers.manage` (`admin.read` grants read); audit events on create/update/enable/disable/delete and introspection client link/unlink
- Client grants support soft-revoke tombstones (`status=revoked`) and explicit re-grant
- End-to-end MCP integration guide: [`docs/product/guides/mcp/README.md`](../guides/mcp/README.md) and runnable FastMCP example in `examples/mcp-fastmcp-authglow/` (RemoteAuthProvider + JWTVerifier + mandatory `TypEnforcingJWTVerifier`, pinned `fastmcp==4.2.12`, token-validation failure matrix)
- Protocol flow updates for opt-in resource indicators/bound vs legacy audiences, DCR public-only hardening and CIMD: [`authorization-code-pkce.md`](../flows/authorization-code-pkce.md), [`par.md`](../flows/par.md), [`refresh-token-rotation.md`](../flows/refresh-token-rotation.md), [`dcr.md`](../flows/dcr.md), [`client-credentials.md`](../flows/client-credentials.md), [`device-authorization.md`](../flows/device-authorization.md), [`oidc-userinfo.md`](../flows/oidc-userinfo.md), [`dpop.md`](../flows/dpop.md)
