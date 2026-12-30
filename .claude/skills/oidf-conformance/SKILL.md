---
name: oidf-conformance
description: Run the OpenID Foundation conformance suite (self-hosted in podman with Playwright login automation) against AuthGlow for the OIDC Core Basic OP certification profile, create the test plan, drive browser interactions, and collect a pass/fail/warning report. Use when the user asks to run or re-run OIDF/OpenID conformance or certification tests, reproduce a conformance failure, or verify AuthGlow OIDC protocol behaviour with the official suite.
---

# OIDF Conformance Suite — AuthGlow Basic OP

Runs the OIDF conformance suite v5.3.x (dev mode, no API token) in podman against
AuthGlow built from the current repo, for the
`oidcc-basic-certification-test-plan` (35 modules). Scripts in `scripts/` do the
API calls and Playwright browser automation; this file lists the steps and the
gotchas that will otherwise cost time.

Working directory: use a temp dir outside the repo, e.g.
`%LOCALAPPDATA%\Temp\opencode\oidf-suite` (called `$WORK` below).

## Prerequisites

- Podman machine running (`podman machine start`), enough memory (2 GB works, 4+ safer).
- Repo frontend deps installed (`cd frontend && npm ci`) for Playwright Chromium.
- Image built from current code (rebuild after any backend/frontend change):
  `podman build -t authglow-conformance:local .` from repo root (takes ~3-5 min).

## Steps

1. **Write `$WORK/compose.yml`** from `scripts/compose.yml`. Generate a secret
   (`python -c "import secrets;print(secrets.token_urlsafe(48))"`) and set
   `AUTHGLOW_SECRET_KEY` in the environment (or edit the file). Then:
   `podman compose -f compose.yml up -d` (from `$WORK`).
   Wait until `http://127.0.0.1:8080/api/meta` returns JSON and
   `curl.exe -sk --resolve localhost.emobix.co.uk:8443:127.0.0.1 https://localhost.emobix.co.uk:8443/api/info` works (first boot ~20 s).
2. **Register clients + create test plan**:
   `python scripts/setup_plan.py "$WORK"` (writes `clients.json`, `plan_id.txt`).
   Then set `require_pkce=false` on the 3 clients:
   read `demo_user_email`/`demo_user_password` from `GET http://127.0.0.1:8080/api/meta`
   and run
   `node scripts/admin_update_clients.js http://authglow:8080 <email> <password> "$WORK/clients.json"`.
3. **Run all 35 modules**:
   `python scripts/run_plan.py "$WORK"` (optionally pass module names to run a subset).
   It drives each suite browser interaction with `visit.js` (login, consent,
   prompt=none silent submission) and writes `$WORK/results.json` + `report.md`.
   Expect ~5-8 minutes; results print one JSON line per module.
4. **Read results**: every module must be `PASSED`, `WARNING`, `REVIEW` or
   `SKIPPED` (OIDF accepts all four for certification). `INTERRUPTED`/`FAILED`
   are regressions. `REVIEW` modules have passed an automated-check phase and are
   parked waiting for a screenshot upload in the real certification UI; the
   runner detects the `REVIEW` log entry and stops waiting after a few seconds.

## Gotchas (hard-won)

- **Mongo volume**: use a named volume (`mongo-data:/data/db`), never a Windows
  bind mount — WiredTiger fails with `Operation not permitted`.
- **Issuer is `http://authglow:8080`** (podman network DNS). Set
  `ISSUER=BASE_URL=FRONTEND_BASE_URL=http://authglow:8080`, hostname `authglow`.
  From the Windows host use `http://127.0.0.1:8080` and Playwright's
  `--host-resolver-rules=MAP localhost.emobix.co.uk 127.0.0.1, MAP authglow 127.0.0.1`.
- **CSRF/CORS**: `CORS_ALLOWED_ORIGINS=http://authglow:8080` or SPA login POSTs get
  403 `untrusted_origin`.
- **PKCE**: `ENFORCE_PKCE=false` plus per-client `require_pkce=false` (DCR forces it
  true; `admin_update_clients.js` patches it via the admin API). Basic OP tests
  intentionally send no PKCE challenge.
- **State length**: Basic OP suite sends 10-char `state`; set
  `OAUTH2_STATE_MIN_LENGTH=10` (configurable, default 16 is kept in production).
- **Insecure origin**: the SPA uses `crypto.subtle`; launch Playwright with
  `channel: 'chromium'` **and**
  `--unsafely-treat-insecure-origin-as-secure=http://authglow:8080`
  (the default headless shell ignores that flag).
- **Suite UI host**: `https://localhost.emobix.co.uk:8443`; self-signed cert →
  Playwright `ignoreHTTPSErrors: true`; curl uses `-k --resolve`.
- **Browser flow**: AuthGlow's `/oauth2/authorize` is a React SPA. Login fields:
  `#oauth-email`, `#oauth-password`, submit `button.login-btn`; consent approve
  `.consent-approve-btn` (check the "remember" checkbox). The SPA auto-submits
  `prompt=none`; the runner passes `--no-login` when `prompt=none` is in the URL.
- **Cookies**: the runner keeps cookies across modules in `state.json`, except
  `oidcc-prompt-none-not-logged-in` where it clears them.
- **Suite API**: dev mode needs no token (`/api/plan`, `/api/runner`,
  `/api/info/{id}`, `/api/log/{id}`, `/api/runner/browser/{id}`); Python `suite.py`
  maps `localhost.emobix.co.uk` to `127.0.0.1` and disables TLS verification.
- **REVIEW placeholders** (`prompt-login`, `max-age-1`, `ensure-registered-redirect-uri`,
  `ensure-request-object-with-redirect-uri`): modules `setStatus(WAITING)` after
  checks and wait for a screenshot upload; log has a `REVIEW` entry like
  `Show redirect URI error page` / `The server must ask the user to login...`.
- **Client plan**: alias `authglow-basic`, redirect URI
  `https://localhost.emobix.co.uk:8443/test/a/authglow-basic/callback`, static
  clients `client`, `client2` (basic) and `client_secret_post` (post).
- **Cleanup**: `podman compose -f $WORK/compose.yml down` (add `-v` to wipe data).

## Scripts

- `scripts/compose.yml` — 4-service stack (mongo + suite server + nginx + authglow).
- `scripts/suite.py` — suite REST API client.
- `scripts/setup_plan.py` — DCR registers the 3 clients and creates the OIDF plan.
- `scripts/admin_update_clients.js` — logs into the AuthGlow SPA and PUTs `require_pkce=false`.
- `scripts/visit.js` — Playwright driver for one authorize URL (login/consent/callback).
- `scripts/run_plan.py` — runs plan modules, handles browser URLs, writes results/report.
