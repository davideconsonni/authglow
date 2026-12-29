# Quick Setup Guide

How to get AuthGlow running - from zero to signed in - in under 5 minutes.

---

## Option 1 - Docker (published image)

The fastest way to run the complete application (API + UI) with no local toolchain:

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

1. Confirm it is healthy: `curl http://localhost:8080/health` -> `{"status":"healthy"}`.
2. Open **http://localhost:8080/setup**.
3. Paste the setup token and create the administrator account.
4. Sign in at **http://localhost:8080/auth/login**.

**Where is the setup token?** On first boot AuthGlow generates it, stores it in
`/app/data/keys/setup_token`, and logs it once as `setup_token_generated`:

```bash
docker logs authglow 2>&1 | grep setup_token_generated
```

Set `SETUP_TOKEN=<your token>` in the environment if you prefer to choose it.

**Try demo mode instead:** add `-e DEMO_MODE=true` to the `docker run` command. A
demo admin is seeded at boot and its credentials are shown on the login page;
skip `/setup`. Data resets on restart - never use demo mode for real accounts.

Images and API-only variant (`hellview/authglow-backend`): [Docker guide](docker.md).

---

## Option 2 - Local Development

Two terminals. Full experience (API + UI).

Choose your mode before starting the backend:

| Mode | Setting in `backend/.env` | First login |
|---|---|---|
| **Demo - try it immediately, no Docker** | `DEMO_MODE=true` | Admin created automatically; credentials shown on the login page. No setup token needed. |
| **Normal - create your own admin** | `DEMO_MODE=false` (default) | Create the admin using the setup token generated on first boot. |

### Terminal 1 - Backend

```bash
git clone https://github.com/davideconsonni/authglow.git
cd authglow/backend

python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env
# Open .env and set a SECRET_KEY (32+ random chars):
#   python -c "import secrets; print(secrets.token_urlsafe(48))"
# For a ready-to-use local demo, also change DEMO_MODE=false to DEMO_MODE=true.
# Leave DEMO_MODE=false for normal setup.

python main.py
```

API live at **http://localhost:8000** (Swagger UI at [`/docs`](http://localhost:8000/docs)
only if you set `ENABLE_DOCS=true`).
In **normal mode**, watch the console for a line containing `setup_token_generated`
on first boot - copy the `token` value. It is also saved in
`backend/data/keys/setup_token` so later restarts keep the same token (the log
line is only printed the first time). In **demo mode**, skip this step.

### Terminal 2 - Frontend

```bash
cd authglow/frontend
cp .env.example .env
# Change VITE_API_URL to http://localhost:8000

npm install && npm run dev
```

**Demo mode:** open **http://localhost:5173/auth/login** and use the demo admin
credentials displayed on the page. Do not go through `/setup`.

**Normal mode:** open **http://localhost:5173/setup**, paste the setup token,
and create your admin account. Sign in normally from `/auth/login`.

### Local demo safety and persistence

Use a separate checkout with no real data and keep the demo local: admin
credentials are intentionally public. The demo password rotates on every
backend restart, but demo mode does **not** erase local files in `backend/data/`.
The reset-on-restart banner assumes ephemeral storage, not the default local disk.

For normal use, stop the demo and use a separate checkout with `DEMO_MODE=false`
and create your own admin through `/setup`.

---

## Deployed / Remote Instance

If you've deployed AuthGlow (Render, Fly.io, Cloud Run, Railway, Docker, etc.) and are starting with an empty instance,
here's the minimal flow to create the first user and get a working API token.

### 0. Required environment variables

The defaults in `backend/.env.example` are localhost-only. On a remote instance set at minimum:

```bash
SECRET_KEY=<32+ random chars>   # required - the app refuses to boot without it
APP_ENV=production
ISSUER=https://<your-host>      # exact public origin (OIDC discovery + iss claim)
BASE_URL=https://<your-host>
FRONTEND_BASE_URL=https://<your-host>
OAUTH2_FIRST_PARTY_REDIRECT_URI=https://<your-host>/auth/callback
OAUTH2_CLIENT_ID=<non-placeholder value>
OAUTH2_CLIENT_SECRET=<non-placeholder value>  # required by the production validator only -
                                              # the dashboard is a public PKCE client
PASSKEY_RP_ID=<your-host>       # bare hostname; set only if you use passkeys
PASSKEY_ORIGIN=https://<your-host>
```

For a single-container deployment (backend + UI on one origin, as produced by the root `Dockerfile`
and the `hellview/authglow` image) all four URL values are the same origin. Full details:
[Configuration](../../../README.md#configuration) in the root `README.md`.

If you use the API-only image (`hellview/authglow-backend`) with a separately hosted SPA, point
`BASE_URL`/`ISSUER` at the API origin, `FRONTEND_BASE_URL` and `OAUTH2_FIRST_PARTY_REDIRECT_URI` at
the SPA origin, and add the SPA origin to `CORS_ALLOWED_ORIGINS`.

### 1. Check if setup is needed

```bash
curl -s https://your-instance.example.com/api/setup/check
```

Expected response when setup is needed:

```json
{"needs_setup": true, "message": "Initial setup required"}
```

If you get `"needs_setup": false`, there are already users - skip to step 4.

### 2. Get the setup token

The setup token is a one-time secret required by `POST /api/setup/create-admin`
(RFC 7591 initial access token pattern). Choose one of:

**Option A - set it yourself (recommended for CI/CD):** set `SETUP_TOKEN=<value>` in the environment
and restart/redeploy. The environment value always wins over an auto-generated one.

**Option B - auto-generated on first boot:** when `SETUP_TOKEN` is unset, AuthGlow generates a token
on first startup, persists it to `<KEYS_DIR>/setup_token` (in Docker: `/app/data/keys/setup_token`),
and logs it **once** as:

```
setup_token_generated  token="VRaZSnTRCGPDr-630K7NxazJ0ICsN1Cqei8ZKYGxWq4"
```

Later boots reuse the persisted token and do **not** print the line again. Search your platform's
logs for `setup_token_generated`, or read the token from the persisted file (e.g.
`docker exec authglow cat /app/data/keys/setup_token`). If the file is missing, deleting it and
restarting generates (and logs) a new token.

| Platform | Where to find logs |
|---|---|
| Docker | `docker logs <container> 2>&1 \| grep setup_token_generated` |
| Render | Dashboard -> service -> **Logs** tab |
| Fly.io | `fly logs` in terminal |
| Cloud Run | Cloud Console -> Cloud Run -> service -> **Logs** |
| Railway | Dashboard -> service -> **Deployments** -> view logs |
| Heroku | `heroku logs -t` in terminal |

### 3. Create the admin account

Use the setup token as a Bearer token:

```bash
curl -s -X POST https://your-instance.example.com/api/setup/create-admin \
  -H "Authorization: Bearer YOUR_SETUP_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "email": "admin@example.com",
    "password": "SecurePwd1!",
    "first_name": "Admin",
    "last_name": "User"
  }'
```

**Password requirements** (default policy):
- At least 8 characters
- At least one uppercase letter
- At least one lowercase letter
- At least one digit
- At least one special character (!@#$%^&*...)

Success response:

```json
{
  "message": "Administrator account created successfully",
  "user_id": "536a00f2-2998-4d47-a35d-220a5995fa6e",
  "email": "admin@example.com"
}
```

The new user is assigned the **Authglow Administrator** RBAC role. **After this call succeeds,
setup is complete**: subsequent calls return `404` ("Setup endpoint is not available."), and
`GET /api/setup/check` returns `needs_setup: false`.

### 4. Log in through OAuth2/OIDC

Open the frontend and sign in at `/auth/login`. The dashboard is a first-party public PKCE
client: it runs Authorization Code + PKCE against `/oauth2/authorize` and `/oauth2/token`, and
the token endpoint sets httpOnly browser session cookies after the callback. Third-party
applications must register their own OAuth client and use the standard `/oauth2/authorize` and
`/oauth2/token` endpoints.

Example token-endpoint response for an authorization-code exchange (with `offline_access`
granted, so a refresh token is included; `id_token` is present when `openid` was requested):

```json
{
  "access_token": "eyJhbGciOi...",
  "token_type": "Bearer",
  "expires_in": 1800,
  "refresh_token": "wMj934sR6A...",
  "scope": "openid profile email offline_access",
  "id_token": "eyJhbGciOi...",
  "password_expired": false
}
```

Without the `offline_access` scope the response has no refresh token; without `openid` it has no
ID token.

### 5. Call a protected endpoint

With the browser session cookie (`access_token` is an httpOnly cookie scoped to `/api`):

```bash
curl -s https://your-instance.example.com/api/users/me \
  -H "Cookie: access_token=YOUR_ACCESS_TOKEN"
```

Response (truncated - the full `UserResponse` also includes `roles`, `permissions`, `is_admin`,
and verification flags):

```json
{
  "id": "536a00f2-2998-4d47-a35d-220a5995fa6e",
  "email": "admin@example.com",
  "is_active": true,
  "created_at": "2026-12-29T10:00:00Z",
  "first_name": "Admin",
  "last_name": "User",
  "scopes": ["read", "write"],
  "roles": ["Authglow Administrator"],
  "permissions": ["users.manage", "sessions.manage", "clients.manage", "keys.manage", "system.manage", "roles.manage", "admin.read"],
  "is_admin": true,
  "mfa_enabled": false,
  "email_verified": true,
  "phone_verified": false,
  "is_federated": false,
  "is_bootstrap": true
}
```

For service-to-service calls, create a scoped API key with `POST /api/keys` and send it as
`X-API-Key: ak_...` or `Authorization: Bearer ak_...`.

### 6. Using Swagger UI

If you set `ENABLE_DOCS=true`, open `https://your-instance.example.com/docs` in a browser:

1. Use the dashboard login or a registered OAuth2/OIDC client.
2. For API testing, send a valid Bearer access token issued by `/oauth2/token`.
3. The lock icon appears on protected endpoints.

### Token refresh

Access tokens expire after 30 minutes (`ACCESS_TOKEN_EXPIRE_MINUTES=30`; the per-client
`access_token_lifetime` field is stored but not used for issuance yet). To refresh without
re-entering credentials:

- The dashboard refreshes its httpOnly cookie session with `POST /api/auth/refresh`
  (first-party cookies only - foreign refresh cookies are rejected).
- External OAuth2 clients rotate refresh tokens using `POST /oauth2/token` with
  `grant_type=refresh_token` (a refresh token is issued only when `offline_access` was granted).

---

## Troubleshooting

| Problem | Likely Cause | Fix |
|---|---|---|
| `403` on `/api/setup/create-admin` | Wrong or missing setup token | Verify the token from logs, `<KEYS_DIR>/setup_token`, or the `SETUP_TOKEN` env var |
| `404` on `/api/setup/create-admin` | Setup already completed | Users exist - sign in at `/auth/login` |
| `500` on `/api/setup/create-admin` | `SETUP_TOKEN` not configured on server and auto-generation failed | Check server config and that `<KEYS_DIR>` is writable, then redeploy |
| Can't find the setup token in logs | Line is logged only once on first generation; token is persisted | Read `<KEYS_DIR>/setup_token` on the server/volume, or set `SETUP_TOKEN` and restart |
| `400` "Password validation failed" | Password doesn't meet policy | Use a password with uppercase, lowercase, digit, special char, 8+ chars |
| `401` on `/api/oauth2/authorize` | Invalid credentials or inactive user | Check the account status and retry |
| `423` on `/api/oauth2/authorize` | Account locked | Too many failed attempts - wait or unlock via admin |
| `401` on protected endpoints | Token expired (30 min default) | Refresh the token or log in again |
| App doesn't boot on a remote host | `SECRET_KEY` unset, or `OAUTH2_CLIENT_ID`/`OAUTH2_CLIENT_SECRET` left as `change-me-*` with `APP_ENV=production` | The startup validator refuses placeholders - set real values (see step 0) |
| `invalid_redirect_uri` on `/api/oauth2/authorize` | `OAUTH2_FIRST_PARTY_REDIRECT_URI` doesn't match the browser URL exactly | It's an exact string match - set it to `https://<your-host>/auth/callback` |
| Swagger can't reach API | CORS or `BASE_URL` mismatch | Set `BASE_URL` to your public URL; add frontend URL to `CORS_ALLOWED_ORIGINS` |

---

## Next Steps

- Read the [Docker guide](docker.md) for image tags, volumes, API-only deployment, and upgrades
- Register more users at `POST /api/users` (requires `allow_public_registration=true`) or invite them with `POST /api/users/invite`
- Create OAuth2 clients at `POST /api/oauth-clients` for third-party integrations
- Register passkeys via `POST /api/passkey/register/begin` (or from the **Security** page in the UI)
- Explore every OAuth2 flow with the built-in OAuth Playground (`/admin/playground`)
- Full feature list: [features.md](../reference/features.md)
