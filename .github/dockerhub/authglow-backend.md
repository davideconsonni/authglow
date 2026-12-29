# AuthGlow (API only)

The **API-only** AuthGlow image: a self-hosted OAuth 2.0 / OpenID Connect server, user management API, and admin REST API, without the bundled React single-page app.

Use this image when you host the AuthGlow frontend separately (for example behind a CDN or on a different origin), or when you only need the OAuth2/OIDC endpoints and admin API. If you want the complete ready-to-use application in one container, use [`hellview/authglow`](https://hub.docker.com/r/hellview/authglow) instead.

- Source code: <https://github.com/davideconsonni/authglow>
- Documentation: <https://github.com/davideconsonni/authglow/blob/main/README.md>
- Docker guide: <https://github.com/davideconsonni/authglow/blob/main/docs/product/getting-started/docker.md>
- Deployment architecture: <https://github.com/davideconsonni/authglow/blob/main/docs/internals/architecture/deployment.md>

## Quick start

```bash
docker run -d --name authglow-backend \
  -p 8080:8080 \
  -e PORT=8080 \
  -e SECRET_KEY="$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')" \
  -e ISSUER="https://auth.example.com" \
  -e BASE_URL="https://auth.example.com" \
  -e FRONTEND_BASE_URL="https://app.example.com" \
  -e OAUTH2_FIRST_PARTY_REDIRECT_URI="https://app.example.com/auth/callback" \
  -e CORS_ALLOWED_ORIGINS="https://app.example.com" \
  -v authglow-data:/app/data \
  hellview/authglow-backend:1.0.0
```

Check it is running:

```bash
curl http://localhost:8080/health
# {"status":"healthy"}
```

There is no SPA bundle inside: `GET /` returns `{"status":"ok","app":"AuthGlow API"}` and SPA routes such as `/setup` return `404`. On the full `hellview/authglow` image, `GET /` serves the login application instead.

## What's included

- OAuth 2.0 / OpenID Connect server: Authorization Code + PKCE (mandatory S256), Client Credentials, Device Authorization Grant, Refresh Token rotation with family reuse detection, PAR, DPoP, dynamic client registration, token introspection and revocation, RP-initiated logout.
- User lifecycle API: registration, email verification, password reset, MFA (TOTP, backup codes), passkeys, phone verification, federation with any OpenID Connect provider.
- Admin REST API and runtime settings, RBAC, claim policies, webhooks, API keys, signing key rotation, structured audit log.
- Interactive API docs at `/docs`, `/redoc`, and `/openapi.json` when `ENABLE_DOCS=true`.
- File-based storage on local disk (or S3 / Google Cloud Storage / Azure Blob via `STORAGE_BACKEND`).

## Configuration essentials

| Variable | Purpose | Default |
|---|---|---|
| `SECRET_KEY` | Encryption key for sessions, cookies, and keys at rest (32+ random characters, **required**) | - |
| `ISSUER` | Public issuer URL used in discovery and token `iss` claims | `http://localhost:8000` |
| `BASE_URL` | Public base URL of the API (federation callback, links) | `http://localhost:8000` |
| `FRONTEND_BASE_URL` | Public URL of the separately hosted SPA | `http://localhost:5173` |
| `OAUTH2_FIRST_PARTY_REDIRECT_URI` | First-party dashboard callback URL | `http://localhost:5173/auth/callback` |
| `CORS_ALLOWED_ORIGINS` | Comma-separated allowed SPA origins (cross-origin deployment) | localhost origins |
| `SETUP_TOKEN` | Pre-set the one-time admin setup token instead of auto-generating it | auto-generated |
| `PORT` | Port the container listens on | `8080` |
| `UVICORN_WORKERS` | Worker processes inside the container (opt-in; scaling replicas is preferred) | `1` |
| `ENABLE_DOCS` | Expose OpenAPI docs at `/docs` | `false` |

The full list lives in [`backend/.env.example`](https://github.com/davideconsonni/authglow/blob/main/backend/.env.example) and in the [configuration section](https://github.com/davideconsonni/authglow/blob/main/README.md#configuration) of the README.

When pairing this image with an externally hosted SPA, set `CORS_ALLOWED_ORIGINS` to the SPA origin and configure `AUTH_COOKIE_DOMAIN` only if the SPA and API share a parent domain. See [`backend/.env.example`](https://github.com/davideconsonni/authglow/blob/main/backend/.env.example) for cookie and CORS settings.

## Data persistence

Mount a volume at `/app/data` to keep users, sessions, tokens, signing keys, and the setup token. The first-boot setup token is stored in `/app/data/keys/setup_token` and logged once as `setup_token_generated`.

The image runs as the unprivileged user `appuser` (uid/gid `1000`). Named volumes inherit the right ownership automatically; host bind mounts must be writable by uid `1000`.

## Health check

The image includes a `HEALTHCHECK` against `GET /health` on `$PORT` (default `8080`).

## Tags and platforms

- Multi-arch images for `linux/amd64` and `linux/arm64`.
- Release tags: `1.0.0` (exact version), `1.0`, `1`, and `latest`.
- Pre-releases (for example `1.1.0-rc.1`) are published under the exact version tag only and never move `latest`.
- For production, pin an exact version tag (for example `hellview/authglow-backend:1.0.0`) or an image digest.

## License

MIT - see [LICENSE](https://github.com/davideconsonni/authglow/blob/main/LICENSE).
