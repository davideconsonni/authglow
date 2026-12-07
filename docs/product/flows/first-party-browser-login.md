# First-Party Browser Login (Authorization Code + PKCE)

The AuthGlow dashboard is an OAuth2/OIDC public client. It uses the same
Authorization Code + PKCE flow available to other public applications and
receives a standard OAuth token response plus httpOnly browser session
cookies after the callback (OA-301: one wire format for every client).

## Configuration

Set the dashboard client values through:

```text
OAUTH2_CLIENT_ID
OAUTH2_FIRST_PARTY_REDIRECT_URI=https://authglow.example.com/auth/callback
```

On a remote (non-localhost) deployment also point `ISSUER` and
`OAUTH2_FIRST_PARTY_REDIRECT_URI` at the public origin — the authorize
endpoint matches the first-party `redirect_uri` against that exact string,
so a localhost default on a remote host breaks the login. See the
"URL variables for a real deployment" table in the root `README.md`.

The configured client is public, requires PKCE S256, and is restricted to the
exact first-party redirect URI. `OAUTH2_CLIENT_SECRET` is required only by
the production startup validator (`APP_ENV=production` refuses placeholder
values): it is never sent by the browser and is not part of this flow.

## Flow

```mermaid
sequenceDiagram
    autonumber
    actor U as User
    participant B as AuthGlow Frontend
    participant A as OAuth Authorize UI
    participant T as OAuth Token Endpoint
    participant S as Browser Session

    U->>B: clicks Sign in with AuthGlow
    B->>B: generates state, nonce, and PKCE verifier
    B->>A: Authorization Code request
    U->>A: completes credentials/MFA/consent
    A-->>B: redirect with code and state
    B->>B: validates redirect, state, and nonce transaction
    B->>T: authorization_code + code_verifier
    T-->>B: OAuth token response + httpOnly cookies
    B->>S: verifies current user through cookie session
    B-->>U: signed in
    B->>T: cookie refresh endpoint when access expires
```

## Endpoints

| Method | Path | Role |
|--------|------|------|
| GET | `/oauth2/authorize` | Authorization UI (SPA page) |
| POST | `/api/oauth2/authorize` | Login, MFA and code issuance |
| POST | `/oauth2/token` | Authorization code exchange |
| POST | `/api/auth/refresh` | First-party cookie session rotation |
| POST | `/api/auth/logout` | First-party session logout |

`/api/token` is not registered. Password login is not exposed as an
application-specific authentication protocol.

## Security properties

- Passwords are entered only in the AuthGlow authorization UI.
- The dashboard uses Authorization Code + PKCE S256.
- `state` and `nonce` are generated with a CSPRNG and validated on callback.
- Access and refresh tokens are not persisted in browser storage.
- The browser receives httpOnly cookies for its local session.
- Third-party applications must register their own client and use discovery.
- `POST /api/auth/refresh` is first-party-only: it resolves the owning
  client from the cookie and applies the same policy gates as the
  standard refresh branch (grant registration + DPoP proof when the
  owner is bound, shared rotation audit). Foreign cookies are rejected
  (401); bound owners without proof get `400 missing_dpop_proof`.
