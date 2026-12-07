# Quick Setup Guide

How to get AuthGlow running — from zero to signed in — in under 5 minutes.

---

## Local Development

Two terminals. Full experience (API + UI).

Choose your mode before starting the backend:

| Mode | Setting in `backend/.env` | First login |
|---|---|---|
| **Demo — try it immediately, no Docker** | `DEMO_MODE=true` | Admin created automatically; credentials shown on the login page. No setup token needed. |
| **Normal — create your own admin** | `DEMO_MODE=false` (default) | Create the admin using the setup token printed on first boot. |

### Terminal 1 — Backend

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
on first boot — copy the `token` value. In **demo mode**, skip this step.

### Terminal 2 — Frontend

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

If you've deployed AuthGlow (Render, Fly.io, Cloud Run, Railway, etc.) and are starting with an empty instance,
here's the minimal flow to create the first user and get a working API token.

### 0. Required environment variables

The defaults in `backend/.env.example` are localhost-only. On a remote instance set at minimum:

```bash
SECRET_KEY=<32+ random chars>   # required — the app refuses to boot without it
APP_ENV=production
ISSUER=https://<your-host>      # exact public origin (OIDC discovery + iss claim)
BASE_URL=https://<your-host>
FRONTEND_BASE_URL=https://<your-host>
OAUTH2_FIRST_PARTY_REDIRECT_URI=https://<your-host>/auth/callback
OAUTH2_CLIENT_ID=<non-placeholder value>
OAUTH2_CLIENT_SECRET=<non-placeholder value>  # required by the production validator only —
                                              # the dashboard is a public PKCE client
PASSKEY_RP_ID=<your-host>       # bare hostname; set only if you use passkeys
PASSKEY_ORIGIN=https://<your-host>
```

For a single-container deployment (backend + UI on one origin, as produced by the root `Dockerfile`)
all four URL values are the same origin. Full details: [Configuration](../../../README.md#configuration) in the root `README.md`.

### 1. Check if setup is needed

```bash
curl -s https://your-instance.example.com/api/setup/check
```

Expected response when setup is needed:

```json
{"needs_setup": true, "message": "Initial setup required"}
```

If you get `"needs_setup": false`, there are already users — skip to step 4.

### 2. Get the setup token

The setup token is a one-time secret generated automatically on first boot,
or pre-set via the `SETUP_TOKEN` environment variable.

**If you set `SETUP_TOKEN`** in your environment: use that value.

**If it was auto-generated** (you didn't set `SETUP_TOKEN`): check your platform's logs.
Search for `setup_token_generated` — you'll see an entry like:

```
setup_token_generated  token="VRaZSnTRCGPDr-630K7NxazJ0ICsN1Cqei8ZKYGxWq4"
```

| Platform | Where to find logs |
|---|---|
| Render | Dashboard → service → **Logs** tab |
| Fly.io | `fly logs` in terminal |
| Cloud Run | Cloud Console → Cloud Run → service → **Logs** |
| Railway | Dashboard → service → **Deployments** → view logs |
| Heroku | `heroku logs -t` in terminal |

If you can't find the log line (logs may have rotated), redeploy or restart the service
and watch live logs — the token is printed on every startup while no users exist.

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

**After this call succeeds, the setup token is consumed.** Subsequent calls return `404`.

### 4. Log in through OAuth2/OIDC

Open the frontend and choose **Sign in with AuthGlow**. The dashboard uses
Authorization Code + PKCE and creates httpOnly browser session cookies after
the callback. Third-party applications must register their own OAuth client
and use the standard `/oauth2/authorize` and `/oauth2/token` endpoints.

Response:

```json
{
  "access_token": "eyJhbGciOi...",
  "token_type": "Bearer",
  "expires_in": 1800,
  "refresh_token": "wMj934sR6A...",
  "scope": "read write admin",
  "id_token": null,
  "password_expired": false
}
```

### 5. Call a protected endpoint

```bash
curl -s https://your-instance.example.com/api/users/me \
  -H "Cookie: access_token=YOUR_ACCESS_TOKEN"
```

Response:

```json
{
  "id": "536a00f2-...",
  "email": "admin@example.com",
  "is_active": true,
  "scopes": ["read", "write", "admin"],
  "mfa_enabled": false,
  "email_verified": true,
  ...
}
```

### 6. Using Swagger UI

Open `https://your-instance.example.com/docs` in a browser:

1. Use the dashboard login or a registered OAuth2/OIDC client.
2. For API testing, send a valid Bearer access token issued by `/oauth2/token`.
3. The lock icon appears on protected endpoints.

### Token refresh

Access tokens expire after 30 minutes (configurable via `ACCESS_TOKEN_EXPIRE_MINUTES`).
To refresh without re-entering credentials:

The dashboard refreshes its httpOnly cookie session with
`POST /api/auth/refresh` (first-party cookies only — foreign refresh
cookies are rejected). External OAuth2 clients rotate refresh tokens using
`POST /oauth2/token` with `grant_type=refresh_token`.

---

## Troubleshooting

| Problem | Likely Cause | Fix |
|---|---|---|
| `403` on `/api/setup/create-admin` | Wrong or missing setup token | Verify token from logs or `SETUP_TOKEN` env var |
| `404` on `/api/setup/create-admin` | Setup already completed | Users exist — use the dashboard OAuth2 login |
| `500` on `/api/setup/create-admin` | `SETUP_TOKEN` not configured on server and auto-generation failed | Check server config, redeploy |
| `400` "Password validation failed" | Password doesn't meet policy | Use a password with uppercase, lowercase, digit, special char, 8+ chars |
| `401` on `/api/oauth2/authorize` | Invalid credentials or inactive user | Check the account status and retry |
| `423` on `/api/oauth2/authorize` | Account locked | Too many failed attempts — wait or unlock via admin |
| `401` on protected endpoints | Token expired (30 min default) | Refresh the token or log in again |
| App doesn't boot on a remote host | `SECRET_KEY` unset, or `OAUTH2_CLIENT_ID`/`OAUTH2_CLIENT_SECRET` left as `change-me-*` with `APP_ENV=production` | The startup validator refuses placeholders — set real values (see step 0) |
| `invalid_redirect_uri` on `/api/oauth2/authorize` | `OAUTH2_FIRST_PARTY_REDIRECT_URI` doesn't match the browser URL exactly | It's an exact string match — set it to `https://<your-host>/auth/callback` |
| Swagger can't reach API | CORS or `BASE_URL` mismatch | Set `BASE_URL` to your public URL; add frontend URL to `CORS_ALLOWED_ORIGINS` |

---

## Next Steps

- Register more users at `POST /api/users` (requires `allow_public_registration=true`)
- Create OAuth2 clients at `POST /api/oauth-clients` for third-party integrations
- Set up passkeys at `POST /api/passkey/register/begin`
- Explore every OAuth2 flow with the built-in OAuth Playground (`/admin/playground` in the frontend)
- Full feature list: [features.md](../reference/features.md)
