# AuthGlow

Self-hosted login, OAuth 2.0 / OpenID Connect, and user management for your apps - with no database to manage. Users, sessions, tokens, and signing keys live in files under a single data directory.

This image is the **complete AuthGlow application**: the FastAPI backend and the compiled React single-page app served from one origin on one port. No reverse proxy, no sidecar, and no separate frontend build are required.

- Source code: <https://github.com/davideconsonni/authglow>
- Documentation: <https://github.com/davideconsonni/authglow/blob/main/README.md>
- Docker guide: <https://github.com/davideconsonni/authglow/blob/main/docs/product/getting-started/docker.md>
- Feature catalog: <https://github.com/davideconsonni/authglow/blob/main/docs/product/reference/features.md>

## Quick start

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

1. Open `http://localhost:8080/setup`.
2. Paste the setup token. On first boot AuthGlow generates it, stores it in `/app/data/keys/setup_token`, and prints a single `setup_token_generated` log line (`docker logs authglow`). Set `SETUP_TOKEN` if you prefer to choose it yourself.
3. Create the administrator account, then sign in.

To try the sandbox without creating an admin, add `-e DEMO_MODE=true`: a demo administrator is seeded at boot and its credentials are shown on the login page (data resets when the container is recreated).

## What's included

- Email + password, passkeys (WebAuthn/FIDO2), TOTP MFA with backup codes and trusted devices, phone OTP, and federation through any OpenID Connect provider (Google, Microsoft Entra ID, Keycloak, CIE, Auth0, Okta, ...).
- OAuth 2.0 / OpenID Connect server: Authorization Code + PKCE (mandatory S256), Client Credentials, Device Authorization Grant, Refresh Token rotation with family reuse detection, PAR, DPoP, token introspection and revocation, RP-initiated logout.
- Admin dashboard with users, OAuth clients, sessions, consents, API keys, RBAC roles, signing keys, federation providers, webhooks, runtime settings, and an OAuth Playground.
- File-based storage on local disk (or S3 / Google Cloud Storage / Azure Blob via `STORAGE_BACKEND`), structured audit log, rate limiting, CSRF protection, and security headers.

## Configuration

Everything is configured with environment variables. The main ones:

| Variable | Purpose | Default |
|---|---|---|
| `SECRET_KEY` | Encryption key for sessions, cookies, and keys at rest (32+ random characters, **required**) | - |
| `ISSUER` | Public issuer URL used in discovery and token `iss` claims | `http://localhost:8000` |
| `BASE_URL` | Public base URL of the API (federation callback, links) | `http://localhost:8000` |
| `FRONTEND_BASE_URL` | Public URL of the SPA (device verification, links) | `http://localhost:5173` |
| `OAUTH2_FIRST_PARTY_REDIRECT_URI` | First-party dashboard callback URL | `http://localhost:5173/auth/callback` |
| `PASSKEY_RP_ID` / `PASSKEY_ORIGIN` | Passkey relying-party hostname and full origin (must match the public origin) | `localhost` / `http://localhost:5173` |
| `SETUP_TOKEN` | Pre-set the one-time admin setup token instead of auto-generating it | auto-generated |
| `PORT` | Port the container listens on | `8080` |
| `UVICORN_WORKERS` | Worker processes inside the container (opt-in; scaling replicas is preferred) | `1` |
| `DEMO_MODE` | Seed a public sandbox admin with credentials shown on the login page | `false` |
| `ENABLE_DOCS` | Expose interactive API docs at `/docs` | `false` |

For a real deployment, set the public URLs to your HTTPS origin, for example:

```bash
ISSUER=https://auth.example.com
BASE_URL=https://auth.example.com
FRONTEND_BASE_URL=https://auth.example.com
OAUTH2_FIRST_PARTY_REDIRECT_URI=https://auth.example.com/auth/callback
PASSKEY_RP_ID=auth.example.com
PASSKEY_ORIGIN=https://auth.example.com
```

The full list lives in [`backend/.env.example`](https://github.com/davideconsonni/authglow/blob/main/backend/.env.example) and in the [configuration section](https://github.com/davideconsonni/authglow/blob/main/README.md#configuration) of the README. Email delivery (`EMAIL_BACKEND`: `console`, `file_storage`, `smtp`, `sendgrid`, `mailgun`, `resend`) and phone OTP providers are configured the same way.

## Data persistence

Mount a volume at `/app/data` to keep users, sessions, tokens, signing keys, and the setup token across container replacements. Backing up that directory backs up AuthGlow.

The image runs as the unprivileged user `appuser` (uid/gid `1000`). Named volumes inherit the right ownership automatically; if you use a host bind mount, make sure it is writable by uid `1000`.

## Health check

The image includes a `HEALTHCHECK` against `GET /health` (JSON `{"status":"healthy"}`). It listens on `$PORT` (default `8080`).

## Tags and platforms

- Multi-arch images for `linux/amd64` and `linux/arm64`.
- Release tags: `1.0.0` (exact version), `1.0`, `1`, and `latest`.
- Pre-releases (for example `1.1.0-rc.1`) are published under the exact version tag only and never move `latest`.
- For production, pin an exact version tag (for example `hellview/authglow:1.0.0`) or an image digest.

## API-only variant

Need just the API without the bundled SPA? Use [`hellview/authglow-backend`](https://hub.docker.com/r/hellview/authglow-backend):

```bash
docker run -d --name authglow-api -p 8080:8080 \
  -e SECRET_KEY="<32+ random characters>" \
  -v authglow-data:/app/data \
  hellview/authglow-backend:1.0.0
```

## License

MIT - see [LICENSE](https://github.com/davideconsonni/authglow/blob/main/LICENSE).
