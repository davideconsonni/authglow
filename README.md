<p align="center">
  <img src="frontend/src/assets/authglow-logo.svg" alt="AuthGlow" width="264" height="64">
</p>

<p align="center">
  Self-hosted login, OAuth 2.0 / OpenID Connect, and user management for your apps. No database to manage - data lives in files.
</p>

<p align="center">
  <img alt="Python" src="https://img.shields.io/badge/python-3.13+-blue.svg">
  <img alt="License" src="https://img.shields.io/badge/license-MIT-green.svg">
  <a href="https://github.com/davideconsonni/authglow/actions/workflows/test.yml"><img alt="Test Suite" src="https://github.com/davideconsonni/authglow/actions/workflows/test.yml/badge.svg"></a>
  <a href="https://codecov.io/gh/davideconsonni/authglow"><img alt="Coverage" src="https://codecov.io/gh/davideconsonni/authglow/branch/main/graph/badge.svg"></a>
  <a href="https://hub.docker.com/r/hellview/authglow"><img alt="Docker Hub authglow" src="https://img.shields.io/docker/v/hellview/authglow?label=hellview%2Fauthglow&sort=semver"></a>
  <a href="https://hub.docker.com/r/hellview/authglow-backend"><img alt="Docker Hub authglow-backend" src="https://img.shields.io/docker/v/hellview/authglow-backend?label=hellview%2Fauthglow-backend&sort=semver"></a>
</p>

---

## What is AuthGlow?

If you're building an app and need **sign-up, login, password reset, MFA, "Sign in with Google", and OAuth2 tokens** - run AuthGlow next to your app and let it handle identity instead of building it yourself.

You get:

- A ready-made **login UI** (sign-in, registration, MFA, passkeys, profile, admin dashboard)
- A standards-based **OAuth 2.0 / OpenID Connect server** your app talks to (Authorization Code + PKCE, refresh tokens, introspection, revocation, logout, device grant, PAR, DPoP)
- An **admin console** to manage users, OAuth clients, sessions, consent, API keys, roles, signing keys, and federation providers

A good fit for side projects, small-team apps, internal tools, and homelab setups. If you need multi-region scale, complex enterprise provisioning (SCIM), or a managed SLA, a hosted provider will serve you better.

---

## Screenshots

<p align="center">
  <img src="images/01-sign-in.png" alt="Sign-in screen with demo credentials" width="48%">
  <img src="images/02-dashboard.png" alt="User dashboard" width="48%">
</p>
<p align="center">
  <img src="images/07-playground.png" alt="OAuth Playground" width="48%">
  <img src="images/06-oauth-clients.png" alt="OAuth2 client management" width="48%">
</p>
<p align="center">
  <img src="images/10-api-keys.png" alt="API key creation" width="48%">
  <img src="images/14-register.png" alt="Account registration" width="48%">
</p>

---

## Try it

A public demo instance is available - to keep it out of search indexes the address is written out below instead of linked (copy it into your browser):

```text
https://authglow-demo [dot] onrender [dot] com
```

The demo runs in demo mode: log in with the demo admin account shown on the page and look around (admin dashboard, OAuth Playground, security settings). Data resets on restart.

---

## Quick start

### Option A - Docker (recommended)

Official images are published on Docker Hub for `linux/amd64` and `linux/arm64`:

| Image | Contents | Use when |
|---|---|---|
| [`hellview/authglow`](https://hub.docker.com/r/hellview/authglow) | API + React SPA, single origin and port | You want the complete AuthGlow (default) |
| [`hellview/authglow-backend`](https://hub.docker.com/r/hellview/authglow-backend) | API only, no bundled UI | You host the SPA separately or only need the OAuth2/OIDC and admin APIs |

Release tags publish `1.0.0`, `1.0`, `1`, and `latest` (pre-releases get only their exact version tag and never move `latest`). Pin a version tag or digest for production deployments.

```bash
docker run -d --name authglow \
  -p 8080:8080 \
  -e PORT=8080 \
  -e SECRET_KEY="$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')" \
  -e ISSUER="http://localhost:8080" \
  -e BASE_URL="http://localhost:8080" \
  -e FRONTEND_BASE_URL="http://localhost:8080" \
  -e OAUTH2_FIRST_PARTY_REDIRECT_URI="http://localhost:8080/auth/callback" \
  -e PASSKEY_RP_ID="localhost" \
  -e PASSKEY_ORIGIN="http://localhost:8080" \
  -v authglow-data:/app/data \
  hellview/authglow:1.0.0
```

Open `http://localhost:8080/setup`, paste the setup token, and create your admin account. On first boot AuthGlow generates the token, stores it in `/app/data/keys/setup_token`, and writes it once to the log as `setup_token_generated` (`docker logs authglow`); set `SETUP_TOKEN` to choose it yourself. That's it - log in and explore.

<details>
<summary><strong>Just looking around? Start in demo mode (no setup step)</strong></summary>

Add `-e DEMO_MODE=true` to the `docker run` above. A demo admin account is seeded at boot and its credentials are shown right on the login page (click to copy) - no setup token, no admin creation. Data is ephemeral and resets on restart, and a banner reminds everyone it's a sandbox. Good for a first look or a public evaluation instance; don't use it for anything real.

</details>

> Prefer to build from source? Run `docker build -t authglow .` in the repository root (or `docker build -f backend/Dockerfile -t authglow-backend backend/` for the API-only image) and use `authglow` in place of the Docker Hub image name. Full Docker walkthrough, tags, volumes, and API-only setup: [Docker guide](docs/product/getting-started/docker.md).

### Option B - Local development (backend + frontend separately)

Prerequisites: Python 3.13+, Node.js, Git.

Choose **demo mode** to explore immediately with a ready-made admin account (no Docker or setup token required), or **normal mode** to create your own admin.

**Backend:**

```bash
git clone https://github.com/davideconsonni/authglow.git
cd authglow/backend

python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate

pip install -r requirements.txt
cp .env.example .env
# Edit .env: set SECRET_KEY to a random value of at least 32 characters
# Choose the startup mode in .env:
#   DEMO_MODE=true   -> ready-to-use demo admin, credentials on the login page
#   DEMO_MODE=false  -> normal setup with your own admin (default)

python main.py
```

The API listens on `http://localhost:8000`. In normal mode, the setup token is generated on first boot, printed once in the log as `setup_token_generated`, and stored in `backend/data/keys/setup_token` (or set `SETUP_TOKEN` yourself). Demo mode creates the admin automatically. Interactive API docs at `/docs` are enabled with `ENABLE_DOCS=true`.

**Frontend:**

```bash
cd authglow/frontend
cp .env.example .env
# Set VITE_API_URL=http://localhost:8000

npm install
npm run dev
```

| Mode | Open in your browser | Sign in |
|---|---|---|
| Demo (`DEMO_MODE=true`) | `http://localhost:5173/auth/login` | Use the demo admin credentials shown on the page; skip `/setup`. |
| Normal (`DEMO_MODE=false`) | `http://localhost:5173/setup` | Submit the setup token, create your administrator account, then sign in. |

The default OAuth2 client in `.env.example` already works with the OAuth Playground, so no extra configuration is needed to try the flows.

**Demo safety:** use a separate checkout with no real data and keep it local. Demo mode intentionally exposes admin credentials; the demo password changes on every backend restart, but local files in `backend/data/` are **not** automatically erased. The reset-on-restart banner assumes ephemeral storage. For normal use, stop the demo and use a separate checkout with `DEMO_MODE=false` and your own admin account.

---

## What you get

**Sign-in options for your users**

- Email + password, with password reset and email verification
- Passkeys (WebAuthn/FIDO2) for passwordless sign-in
- TOTP authenticator apps, backup codes, trusted devices
- Phone verification via one-time codes (development passthrough, or Infobip SMS/WhatsApp)
- Federated sign-in via any OpenID Connect provider (Google, Microsoft Entra ID, Keycloak, CIE, Auth0, Okta, ...)

**OAuth 2.0 / OIDC for your apps**

- Authorization Code with mandatory PKCE (S256), Client Credentials, Device Authorization Grant
- Refresh token rotation with family reuse detection
- Token introspection, revocation, RP-initiated logout
- Pushed Authorization Requests (PAR) and DPoP sender-constrained tokens
- `client_secret_basic`, `client_secret_post`, `client_secret_jwt`, `private_key_jwt`, and public clients
- Dynamic Client Registration and scoped API keys (bcrypt-hashed, never stored in plaintext)

**Admin and customization**

- Admin dashboard: users, OAuth clients, sessions, consents, API keys, RBAC roles, signing keys, federation providers, webhooks, runtime settings, audit log
- Role-based access control with per-route permission enforcement
- Per-client consent-screen branding (colors, font, radius, logo, light/dark variants) and token claim policies
- Customizable email templates (`COMPANY_NAME`) and light/dark UI themes
- Built-in OAuth Playground to try each flow against your own instance

**Operations**

- No database: users, sessions, tokens, and keys are stored as files (see [Where is data kept?](#where-is-data-kept))
- Rate limiting, CSRF protection, security headers, HTTPS enforcement, structured audit log
- Single-container image (API + UI on one port) or API-only image, multi-arch `linux/amd64` + `linux/arm64`

Full endpoint catalog: [Feature catalog](docs/product/reference/features.md)

---

## Using AuthGlow

Once the instance is running, the typical path is: **create a client -> get a token -> call with that token**. The easiest way to see every flow working against your own instance is the built-in **OAuth Playground** (admin UI), which walks through each step live.

### 1. Create an OAuth2 client

Via the admin UI (**OAuth clients** page), or programmatically with Dynamic Client Registration:

```bash
curl -X POST http://localhost:8080/oauth2/register \
  -H 'Content-Type: application/json' \
  -d '{
    "client_name": "My app",
    "redirect_uris": ["http://localhost:3000/callback"],
    "grant_types": ["authorization_code", "refresh_token"]
  }'
```

The response contains `client_id` and `client_secret` - the secret is shown **only here** and can't be retrieved later. Public clients (`"token_endpoint_auth_method": "none"`) get no secret and must use PKCE.

### 2a. Machine-to-machine: Client Credentials

For backend services with no user involved:

```bash
curl -X POST http://localhost:8080/oauth2/token \
  -u 'YOUR_CLIENT_ID:YOUR_CLIENT_SECRET' \
  -d 'grant_type=client_credentials' \
  -d 'scope=read'
```

Response: `{"access_token": "...", "token_type": "Bearer", "expires_in": 1800, ...}`.

### 2b. User login: Authorization Code + PKCE

For web/mobile apps: send the user to the authorize page with your `client_id`, `redirect_uri`, `code_challenge`, and `scope=openid profile email offline_access` (include `offline_access` if you want a refresh token). They sign in (password, passkey, or federated provider), approve consent, and your `redirect_uri` receives a `code` - exchange it at `POST /oauth2/token` with `grant_type=authorization_code` and `code_verifier`. Refresh tokens rotate on every use; presenting an already-used one revokes the whole token family.

### 3. Use the token

```bash
# Who is this token for?
curl http://localhost:8080/oauth2/userinfo \
  -H 'Authorization: Bearer YOUR_ACCESS_TOKEN'

# Is this token still valid? (for resource servers)
curl -X POST http://localhost:8080/oauth2/introspect \
  -u 'YOUR_CLIENT_ID:YOUR_CLIENT_SECRET' \
  -d 'token=YOUR_ACCESS_TOKEN'

# Revoke a token
curl -X POST http://localhost:8080/oauth2/revoke \
  -u 'YOUR_CLIENT_ID:YOUR_CLIENT_SECRET' \
  -d 'token=YOUR_REFRESH_TOKEN'
```

Server-to-server without the OAuth dance: create a scoped **API key** in the admin UI (also shown once), then send it as `X-API-Key: ak_...` or `Authorization: Bearer ak_...`.

Your app can discover everything automatically at `/.well-known/openid-configuration`, with public signing keys at `/.well-known/jwks.json`.

Step-by-step guides per flow: [OAuth2/OIDC flows](docs/product/flows/README.md).

### Integrating with an AI coding assistant

This repo ships an **integration skill** that teaches an AI agent how to connect your app to AuthGlow correctly: `.claude/skills/authglow-integration/`. It picks the right flow for your app type, uses your framework's maintained OIDC library instead of hand-rolled crypto, and refuses to finish until a security checklist passes.

The skill lives in `.claude/skills/`, which is read natively by Claude Code and by OpenCode and GitHub Copilot through their Claude-compatible discovery. Prompt your session with:

```text
Integrate this application with the AuthGlow instance at <issuer>.
Inspect the project first, choose the correct OAuth2/OIDC flow,
implement it with the framework's maintained library, and complete
the security/compliance checklist before reporting success.
```

It also handles auditing an existing integration, migrating from another provider, and troubleshooting login failures. Details: [.claude/skills/authglow-integration/README.md](.claude/skills/authglow-integration/README.md).

---

## Configuration

Everything is configured through environment variables - [backend/.env.example](backend/.env.example) documents every setting with examples.

The only strictly required variable is:

```bash
# Generate one with: python3 -c "import secrets; print(secrets.token_urlsafe(48))"
SECRET_KEY=at-least-32-random-characters
```

Before exposing an instance publicly, also set the public URLs to your real origin (they default to localhost).

### URL variables for a real deployment

| Variable | Example | Notes |
|---|---|---|
| `ISSUER` | `https://auth.example.com` | Public origin used in OIDC discovery and token `iss` claims; must match the URL users and apps reach |
| `BASE_URL` | `https://auth.example.com` | Public base URL of the API (federation callback, links in emails) |
| `FRONTEND_BASE_URL` | `https://auth.example.com` | Public base URL of the SPA (device verification URI, frontend links) |
| `OAUTH2_FIRST_PARTY_REDIRECT_URI` | `https://auth.example.com/auth/callback` | Exact callback of the first-party dashboard client |
| `PASSKEY_RP_ID` | `auth.example.com` | Bare hostname (no scheme, no port) of the public origin |
| `PASSKEY_ORIGIN` | `https://auth.example.com` | Full origin including scheme |

For a single-container deployment all the URLs point at the same origin; with a separately hosted SPA, `BASE_URL`/`ISSUER` point at the API while `FRONTEND_BASE_URL` and `OAUTH2_FIRST_PARTY_REDIRECT_URI` point at the SPA.

```bash
APP_ENV=production
ISSUER=https://auth.example.com
BASE_URL=https://auth.example.com
FRONTEND_BASE_URL=https://auth.example.com
OAUTH2_FIRST_PARTY_REDIRECT_URI=https://auth.example.com/auth/callback
OAUTH2_CLIENT_ID=change-me-in-production
OAUTH2_CLIENT_SECRET=replace-with-a-random-secret
PASSKEY_RP_ID=auth.example.com
PASSKEY_ORIGIN=https://auth.example.com
```

The app refuses to start in production (`APP_ENV=production`) with placeholder secrets or localhost passkey settings, so misconfiguration fails loudly instead of silently. `OAUTH2_CLIENT_ID`/`OAUTH2_CLIENT_SECRET` identify the dashboard's public PKCE client; the secret is only checked by the production startup validator.

Other useful settings:

| Variable | Purpose | Default |
|---|---|---|
| `PORT` | Listen port inside the container | `8080` in the images (`8000` locally) |
| `SETUP_TOKEN` | Pre-set the one-time admin setup token instead of auto-generating it | auto-generated once, stored in `<KEYS_DIR>/setup_token` |
| `DEMO_MODE` | Seed a public sandbox admin with credentials shown on the login page | `false` |
| `ENABLE_DOCS` | Expose interactive API docs (`/docs`, `/redoc`, `/openapi.json`) | `false` |
| `STORAGE_BACKEND` / `STORAGE_PATH` | Switch file storage to `s3`, `gcs`, or `abfs` | `file` |
| `UVICORN_WORKERS` | Worker processes inside one container (opt-in; scaling replicas is preferred) | `1` |

Email delivery (`EMAIL_BACKEND`: `console`, `file_storage`, `smtp`, `sendgrid`, `mailgun`, `resend`) and phone OTP providers are documented with examples in `backend/.env.example`.

---

## Where is data kept?

In files - there is no database to install, migrate, or back up separately.

- By default everything (users, sessions, tokens, signing keys, setup token) lives under the data directory (`/app/data` in Docker, `./data` locally). **Back up that directory and you've backed up AuthGlow.**
- The storage code is organized as repositories - one repository per entity (users, sessions, tokens, ...), all file-based.
- Instead of local disk, the file layer can read/write an object store: set `STORAGE_BACKEND` to `s3`, `gcs`, or `abfs` with `STORAGE_PATH` pointing at your bucket/container (examples in `backend/.env.example`). This is how you share state between multiple instances - each instance with its own local disk will generate its own signing keys and disagree about tokens.

---

## Architecture

```
authglow/
|-- backend/
|   |-- authglow/
|   |   |-- api/            HTTP layer (FastAPI routers, one module per domain)
|   |   |-- core/           config, crypto, rate limiting, concurrency
|   |   |-- middleware/     security headers, HTTPS enforcement, body-size limits
|   |   |-- models/         request/response schemas (Pydantic)
|   |   |-- repositories/   storage layer (one file-backed repository per entity)
|   |   |-- services/       business logic: JWT, OAuth2, MFA, passkeys, RBAC, email, federation
|   |   |-- templates/      email templates
|   |-- tests/              pytest suite (unit, integration, conformance, contracts)
|   |-- main.py             entry point
|   |-- Dockerfile          API-only image (hellview/authglow-backend)
|
|-- frontend/
|   |-- src/
|   |   |-- components/     feature components plus ui/ primitives, layout/, shared/
|   |   |-- pages/          route components (auth, admin, dashboard, setup, ...)
|   |   |-- stores/         client state (Zustand)
|   |   |-- hooks/          custom hooks
|   |-- e2e/                Playwright end-to-end tests
|
|-- Dockerfile              full image: API + SPA (hellview/authglow)
|-- .github/workflows/      CI, docs drift, Docker Hub publishing
```

Stack: Python 3.13+ / FastAPI / Pydantic v2 - TypeScript / React 19 / Vite / Tailwind CSS / Zustand / TanStack Query.

Details: [ARCHITECTURE.md](ARCHITECTURE.md) - [AGENTS.md](AGENTS.md) (contributor guide) - [DESIGN.md](DESIGN.md) (design system)

---

## Testing

```bash
cd backend
pytest -q --tb=line -n auto       # full suite, parallelized
ruff check authglow/ && mypy authglow/
```

```bash
cd frontend
npm test          # Vitest unit tests
npm run lint      # ESLint
npm run typecheck # TypeScript type-check (tsc --noEmit)
npm run build     # production bundle
npm run test:e2e  # Playwright end-to-end tests
```

---

## Documentation

- [Docker guide](docs/product/getting-started/docker.md) - published images, tags, volumes, API-only deployment
- [Quick setup](docs/product/getting-started/quick-setup.md) - local and deployed setup walkthrough
- [OAuth2/OIDC flows](docs/product/flows/README.md) - per-flow guides
- [Feature catalog](docs/product/reference/features.md) - complete feature and endpoint catalog
- [Conformance report](CONFORMANCE.md) - OIDF Basic OP self-test results (not official certification)
- [Deployment architecture](docs/internals/architecture/deployment.md) - containers, scaling, caching, demo sandbox
- [CIE integration](docs/product/guides/federation/cie.md) - Italian Electronic Identity Card
- [Google OIDC integration](docs/product/guides/federation/google.md) - Google sign-in
- [SECURITY.md](SECURITY.md) - how to report vulnerabilities

---

## Contributing

Bug reports and pull requests are welcome. Please read [AGENTS.md](AGENTS.md) for code style and test conventions first. For security vulnerabilities, follow [SECURITY.md](SECURITY.md) instead of opening a public issue.

---

## Project status

Active development on `main`. Releases are tagged on the `release` branch - the latest is [`v1.0.0`](https://github.com/davideconsonni/authglow/releases/tag/v1.0.0); pin a tag for deployments you care about. Each release tag also publishes the Docker images described above.

---

## License

MIT - see [LICENSE](LICENSE).
