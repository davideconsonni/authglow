# Docker Guide

AuthGlow ships as two container images on Docker Hub, both built for `linux/amd64` and `linux/arm64`:

| Image | Contents | When to use |
|---|---|---|
| `hellview/authglow` | FastAPI API + compiled React SPA served from one origin on one port | Default. One container, no reverse proxy or extra services needed |
| `hellview/authglow-backend` | FastAPI API only (no SPA assets) | You host the SPA separately, or you only consume the OAuth2/OIDC and admin APIs |

The API-only image can also be built from source with `docker build -f backend/Dockerfile -t authglow-backend backend/`; the full image with `docker build -t authglow .`.

---

## Quick start (full image)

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

Then:

1. Check the container is healthy: `curl http://localhost:8080/health` returns `{"status":"healthy"}`.
2. Open `http://localhost:8080/setup`.
3. Paste the setup token and create the administrator account.

### Where is the setup token?

On first boot AuthGlow generates a one-time setup token, stores it at `/app/data/keys/setup_token`, and writes it once to the container log as `setup_token_generated`:

```bash
docker logs authglow 2>&1 | grep setup_token_generated
```

If the token was consumed or you prefer to choose it, set `SETUP_TOKEN=<your token>` and restart with an empty data directory (or read the file from the volume). The token persists across restarts of the same volume.

### Try demo mode

Add `-e DEMO_MODE=true` to seed a demo administrator at boot. Its credentials are shown on the login page (and returned by `GET /api/meta`), no setup step is needed, and data is ephemeral. Do not use demo mode for a real deployment.

---

## Configuration

All settings are environment variables; [`backend/.env.example`](../../../backend/.env.example) documents every one with examples. The essential variables for a real HTTPS deployment:

```bash
APP_ENV=production
SECRET_KEY=<32+ random characters>
ISSUER=https://auth.example.com
BASE_URL=https://auth.example.com
FRONTEND_BASE_URL=https://auth.example.com
OAUTH2_FIRST_PARTY_REDIRECT_URI=https://auth.example.com/auth/callback
OAUTH2_CLIENT_ID=<non-placeholder value>
OAUTH2_CLIENT_SECRET=<random value>
PASSKEY_RP_ID=auth.example.com
PASSKEY_ORIGIN=https://auth.example.com
```

- In production the app refuses placeholder `SECRET_KEY` / OAuth2 client values and localhost passkey settings.
- `PORT` defaults to `8080` in both images.
- `UVICORN_WORKERS` defaults to `1`. Scaling replicas is preferred; read [Process Scaling](../../internals/architecture/deployment.md#process-scaling) before raising it.
- Email delivery is selected with `EMAIL_BACKEND` (`console`, `file_storage`, `smtp`, `sendgrid`, `mailgun`, `resend`). The default `console` backend only prints emails to the container log.
- Public API docs are off by default; set `ENABLE_DOCS=true` to expose `/docs`, `/redoc`, and `/openapi.json`.

See the [configuration section](../../../README.md#configuration) of the root README for the URL variable table.

---

## Persistence and permissions

Mount a volume at `/app/data` (or set `STORAGE_PATH` / `KEYS_DIR` to another shared location):

- `data/keys/` - JWT signing keyring and `setup_token`
- `data/users/` - users, sessions, tokens, OAuth clients, consents, RBAC, and other records

Without a volume everything is lost when the container is replaced, including the signing keys (all issued tokens become invalid).

Both images run as the unprivileged user `appuser` (uid/gid `1000`). Named Docker volumes inherit ownership from the image automatically; if you use a host bind mount, make sure the directory is writable by uid `1000` (for example `chown -R 1000:1000 /srv/authglow`).

For multi-replica deployments, use a shared storage backend instead of local disk: set `STORAGE_BACKEND=s3|gcs|abfs` and `STORAGE_PATH` to your bucket/container, and route `KEYS_DIR` to the same shared location so every replica shares the keyring. See [Deployment, Caching & Sandbox Architecture](../../internals/architecture/deployment.md).

---

## API-only image

`hellview/authglow-backend` serves the same API routes and OAuth2/OIDC endpoints but does not bundle the React SPA. `GET /` returns the API identity JSON (`{"status":"ok","app":"AuthGlow API"}`) instead of the SPA shell, SPA routes such as `/setup` return `404`, and `/health`, `/docs` (when enabled), and the API routes respond normally.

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

When the SPA runs on a different origin, set `CORS_ALLOWED_ORIGINS` to that origin and serve the frontend build from `frontend/` (built with `VITE_API_URL` pointing at the API). The bundled SPA in `hellview/authglow` uses same-origin relative API paths, so it needs no rebuild per host.

---

## Tags, releases, and health checks

- Release tags follow the repository tags: pushing `v1.0.0` publishes `1.0.0`, `1.0`, `1`, and `latest` for both images.
- Pre-release tags (for example `v1.1.0-rc.1`) publish only their exact version tag and never move `latest`.
- Workflow dispatches or non-tag runs publish nothing; a dry-run dispatch builds and smoke-tests both images without pushing.
- Pin an exact version (`hellview/authglow:1.0.0`) or a digest for production.
- Both images declare a `HEALTHCHECK` against `GET http://127.0.0.1:$PORT/health` with a 30s interval, 3s timeout, 15s start period, and 3 retries.

Images are built and published by [`.github/workflows/docker-publish.yml`](../../../.github/workflows/docker-publish.yml), which smoke-tests the `linux/amd64` build (`/health`, plus the SPA shell on `/` and `/setup` for the full image) before pushing the multi-arch manifest list.

---

## Reverse proxy / TLS

Terminate HTTPS in front of the container (or use your platform's managed TLS) and set the public URL variables to the HTTPS origin. Uvicorn trusts forwarded headers through the app's proxy-headers middleware; make sure your proxy sets `X-Forwarded-For` and `X-Forwarded-Proto`. `ISSUER`, `BASE_URL`, `FRONTEND_BASE_URL`, `PASSKEY_RP_ID`, and `PASSKEY_ORIGIN` must match the public origin exactly.
