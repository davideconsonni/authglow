# Deployment, Caching & Sandbox Architecture

This document describes AuthGlow's deployment topology, container packaging, cache backends, and public sandbox demo mode.

## Single-Container Deployment

AuthGlow is designed to ship as a single container image serving both the FastAPI REST API and the compiled React SPA on a single port under a single Uvicorn process. It requires no reverse proxy (nginx), process manager, or docker-compose orchestration.

It runs unchanged on AWS ECS/Fargate, Google Cloud Run, Fly.io, Railway, Render, or any container environment injecting a `$PORT` environment variable.

### Build Targets

- **Full Application (`Dockerfile`)**:
  - Multi-stage build: compiles the SPA using `node:26-slim`.
  - Final stage copies `frontend/dist` to `FRONTEND_DIST_DIR=/app/frontend/dist` in a `python:3.13-slim` base image.
  - Serves both API endpoints and the React single-page application from the same origin.
  - Published on Docker Hub as `hellview/authglow`.
- **API-Only (`backend/Dockerfile`)**:
  - Python-only image serving the pure REST API and OpenAPI Swagger documentation.
  - Used when the frontend is hosted on a separate CDN or external origin.
  - Published on Docker Hub as `hellview/authglow-backend`.

### Docker Hub Distribution

Both images are published to Docker Hub for `linux/amd64` and `linux/arm64` by
`.github/workflows/docker-publish.yml`:

- **Trigger**: push of any `v*` tag (and manual `workflow_dispatch` with an optional
  `dry_run`, which builds and smoke-tests both images without pushing). Non-tag
  runs never push.
- **Tags** (from `docker/metadata-action`): release tags such as `v1.0.0` publish
  `1.0.0`, `1.0`, `1`, and `latest`. Pre-release tags (for example `v1.1.0-rc.1`)
  publish only their exact version and never move `latest`. Pin an exact version
  tag or image digest for production.
- **Pre-push smoke test**: each matrix entry builds `linux/amd64` locally, starts
  the container on a fixed port with an ephemeral data dir and test secret, and
  verifies `GET /health`. The full image also verifies the SPA shell on `/` and
  `/setup`; the API-only image verifies `/` returns the API identity JSON and
  `/setup` returns `404`.
- **Multi-arch push**: after the smoke test, Buildx builds `linux/amd64,linux/arm64`
  (QEMU emulates arm64) and pushes the manifest list with GitHub Actions layer
  caching.
- **Repository bootstrap and descriptions**: the workflow logs into Docker Hub
  with `DOCKERHUB_USERNAME` / `DOCKERHUB_TOKEN`, creates the two public
  repositories if they do not exist yet (best-effort), and syncs their
  descriptions from `.github/dockerhub/authglow.md` and
  `.github/dockerhub/authglow-backend.md`.
- **Runtime conventions**: both images run as `appuser` (uid/gid 1000), listen on
  `PORT` (default `8080`), honor `UVICORN_WORKERS` (default `1`), and persist
  state under `/app/data` (mount a volume there; bind mounts must be writable by
  uid 1000).

End-user documentation for the images lives in
[docs/product/getting-started/docker.md](../../product/getting-started/docker.md).

### Single-Origin Routing

- The frontend is built with relative API paths (`API_URL = import.meta.env.VITE_API_URL ?? ''`).
- API and SPA share the exact same origin; cookies and CSRF tokens avoid cross-origin and third-party cookie restrictions.
- In `backend/main.py`, static assets are mounted under `/assets`, while a catch-all route `/{path:path}` serves the React entry point (`index.html`) for client-side routing.
- Reserved server routes (`/api`, `/docs`, `/.well-known`, `/oauth2/*`) preserve standard 404 responses for unmapped paths.

### Immutable Configuration

Every setting is configurable via environment variables mapped to the Pydantic `Settings` model:
- `PORT`: Injected by hosting platforms.
- `STORAGE_PATH` / `KEYS_DIR`: Directory for file repositories and keyring (mount a volume for persistence).
- `STORAGE_BACKEND`: `file` (local), `s3`, `gcs`, or `abfs` via fsspec.
- `REPOSITORY_BACKEND`: `file` (default) or `postgres`. The Postgres backend requires `DATABASE_URL` and is not registered yet — selecting it fails fast until the implementation lands.
- `DATABASE_URL`: PostgreSQL connection URL (`postgresql://user:password@host:5432/dbname`) used when `REPOSITORY_BACKEND=postgres`. Treat it as a secret: it is never logged and is excluded from the admin settings API.
- Public URLs: `ISSUER`, `BASE_URL`, `FRONTEND_BASE_URL`, `PASSKEY_RP_ID`, `PASSKEY_ORIGIN`.

Both Docker images run as an unprivileged user (`USER appuser`) and include a native `HEALTHCHECK` against `/health`.

### Process Scaling

By default every container runs a **single Uvicorn process** (one event loop). The images expose
`UVICORN_WORKERS` (default `1`), passed to `uvicorn --workers`, so multiple worker processes can run
inside one container — deliberately opt-in, not a default.

- **Replicas are the recommended path.** Cloud Run, Fly.io, Railway, ECS and friends scale by running
  more instances of the image; several platforms (Cloud Run first) allocate CPU per instance in a way
  that makes in-container workers useless. The app is already built for multiple independent
  processes sharing storage: JSON record writes are atomic and carry an optimistic `_version` for
  compare-and-swap, and the JWT keyring and root-index caches re-probe the storage layer on a fixed
  interval, so no in-process coordination is required across replicas or workers.
- **Before raising `UVICORN_WORKERS`**, account for the state that is per-process and would be
  multiplied by N:
  - In-memory caches (`CACHE_BACKEND=memory`) become N private copies with no shared invalidation —
    set `CACHE_BACKEND=redis` instead.
  - Rate-limiter counters are per-process, so an effective limit becomes N × the configured one —
    use a shared storage backend before relying on limits.
  - Background maintenance tasks (blacklist sweeper, admin-config refresher) run once per process;
    they are idempotent, but N× the same work.
- **Storage-level races behave like multi-replica:** the read-modify-write on the refresh-token index
  files is serialized by an in-process lock plus atomic writes. That is safe between workers on the
  same host only as much as it is between replicas on a shared volume — increasing workers increases
  the number of concurrent writers, it does not add cross-process mutual exclusion.

`UVICORN_WORKERS` is read by the images' `CMD`; the application settings do not consume it.

### PostgreSQL Repository Backend (PG-09 foundation)

`REPOSITORY_BACKEND=postgres` selects the SQLAlchemy async + asyncpg stack. The
engine and session factory are created lazily in the application lifespan (no
connection at import time) and disposed on shutdown.

1. Provision an empty PostgreSQL database and set `DATABASE_URL`
   (`postgresql://user:password@host:5432/dbname`). The value is a secret: it
   is never logged and is excluded from the admin settings API.
2. Apply migrations explicitly from `backend/` — startup never auto-upgrades:
   ```bash
   DATABASE_URL=postgresql://user:password@host:5432/dbname alembic upgrade head
   ```
3. Start the app with `REPOSITORY_BACKEND=postgres`. Startup verifies that
   PostgreSQL is reachable and that `alembic_version` is at the Alembic head;
   a missing or stale schema fails fast with a clear error naming
   `alembic upgrade head`.

Probes: `GET /health` remains the liveness probe; `GET /health/ready` is the
readiness probe and runs `SELECT 1` against PostgreSQL when the Postgres
backend is selected (HTTP 503 when the database is unavailable).

The Postgres repository implementations land in Wave 2–4 (PG-12…PG-23). As of
PG-12 the identity entities (`user`, `email_index`, `federated_identity`) are
available; PG-13 adds the RBAC entities (`permission`, `role`, `user_role`);
PG-14 adds `user_preferences`, `federation_provider`, `claim_policy` and
`api_key_claim_policy`; PG-15 adds the `settings_override` and
`rate_limit_config` singletons; PG-16 adds `oauth2_client`, `oauth2_consent`,
`device_authorization` and `pushed_authorization_request`; PG-17 adds
`authorization_code` and `refresh_token`; PG-18 adds `session`, MFA
(`backup_code`, `backup_code_attempt`, `trusted_device`) and WebAuthn
(`passkey`, `webauthn_challenge`); PG-19 adds `api_key`; PG-20 adds
`email_verification`, `phone_verification`, `password_reset` and `csrf_token`;
PG-21 adds `token_blacklist`; PG-22 adds the audit repositories
(`login_history`, `admin_action`, `security_event`); PG-23 adds `webhook` and
`webhook_delivery`. The `postgres` Unit of Work shares one transaction per
`@transactional` flow;
selecting an entity not implemented yet fails fast at repository resolution
with "Backend 'postgres' has no repository for entity …".

### Testing the PostgreSQL Backend (PG-11)

- Unit tests never need a database. Integration tests (`tests/integration/`)
  and the Postgres contract builder are gated on `AUTHGLOW_TEST_DATABASE_URL`;
  when it is unset they are skipped.
- Locally with podman (D4):
  ```bash
  podman run -d --rm --name authglow-pg \
    -e POSTGRES_PASSWORD=localdev -e POSTGRES_DB=authglow_test \
    -p 127.0.0.1:55432:5432 postgres:16
  export AUTHGLOW_TEST_DATABASE_URL=postgresql://postgres:localdev@127.0.0.1:55432/authglow_test
  cd backend && pytest tests/integration/test_postgres_migrations.py
  ```
  Each test creates and drops its own temporary database, so the suite is
  safe under `pytest -n auto`.
- CI (`.github/workflows/test.yml`) runs on pull requests and pushes to
  `main`/`release` that touch `backend/**`, plus the daily cron and manual
  dispatch. The `backend-tests` job provides a `postgres:16` service, applies
  `alembic upgrade head` to it, and runs pytest with
  `AUTHGLOW_TEST_DATABASE_URL` set so the integration tests execute. The
  contract suite registers its `postgres` builder in PG-12, when the first
  Postgres repositories exist.

## Cache Backends

AuthGlow abstracts cache operations in `backend/authglow/core/cache.py` via the `CacheBackend` protocol:

- **`InMemoryCacheBackend`**: Local bounded TTL eviction cache for single-process and test environments.
- **`RedisCacheBackend`**: Shared asynchronous cache using `redis.asyncio` for multi-worker and multi-replica deployments.
- **Configuration**: Selected via `CACHE_BACKEND=memory|redis` and `REDIS_URL`. Business services consume the namespace facade and remain agnostic of the underlying backend.

## Demo Sandbox Mode

Demo mode is an isolated public sandbox mode allowing anonymous visitors to explore AuthGlow without pre-provisioned credentials.

- **Production Security Maintained**: Demo mode is orthogonal to `app_env`. A demo instance runs with `app_env=production`, ensuring all cryptographic and OAuth2 validators remain enforced.
- **Ephemeral Credentials**: On startup, `seed_demo_user()` creates or resets a demo user (`admin@example.com`) assigned the "Authglow Administrator" RBAC role. The password is generated in memory using `secrets.token_urlsafe(16)` and is **never persisted or logged**.
- **Public Meta Endpoint**: `GET /api/meta` returns `demo_mode=true` and temporary credentials to render a warning banner in the SPA.
- **Stateless Isolation**: When deployed on ephemeral infrastructure (e.g. Render free tier), state resets on container restart, eliminating lasting impact from sandbox activity.
