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
- `STORAGE_PATH` / `KEYS_DIR`: Directory for file repositories and the JWT keyring (mount a volume for persistence; `KEYS_DIR` is required on both repository backends).
- `STORAGE_BACKEND`: `file` (local), `s3`, `gcs`, or `abfs` via fsspec (used by the file repository backend and always by the keystore).
- `REPOSITORY_BACKEND`: `file` (default) or `postgres`. The Postgres backend requires `DATABASE_URL` and a migrated schema.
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
  interval, so no in-process coordination is required across replicas or workers. With PostgreSQL,
  every instance must point at the same database with the same `SECRET_KEY` and a shared `KEYS_DIR`
  (or shared fsspec keystore); startup handles first-party client/RBAC default races across workers.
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

### PostgreSQL Repository Backend

`REPOSITORY_BACKEND=postgres` selects the SQLAlchemy async + asyncpg stack for
all entity repositories (PG-12…PG-23): identity, RBAC, preferences/federation/
claim policies, runtime config singletons, OAuth2/OIDC flows, sessions/MFA/
passkeys, API keys, verification/reset/CSRF tokens, token blacklist, audit
trail and webhooks. The JWT keyring is the sole exception and always stays on
the file/fsspec keystore under `KEYS_DIR` (D1). The engine and session factory
are created lazily in the application lifespan (no connection at import time)
and disposed on shutdown; `@transactional` flows share one `AsyncSession`
through the `postgres` Unit of Work.

#### Setup from an empty database

1. Provision an **empty** PostgreSQL database (no data migration from the file
   backend is provided or needed — D5) and set `DATABASE_URL`
   (`postgresql://user:password@host:5432/dbname`). The value is a secret: it
   is never logged and is excluded from the admin settings API.
2. Apply migrations explicitly from `backend/` — startup never auto-upgrades:
   ```bash
   DATABASE_URL=postgresql://user:password@host:5432/dbname alembic upgrade head
   # optional offline review of the SQL:
   DATABASE_URL=postgresql://user:password@host:5432/dbname alembic upgrade head --sql
   ```
   The current head is revision `0013_pg23_tables` (13 revisions: the empty
   `0001_baseline` plus one per entity task `0002`…`0013`). Each revision has
   a matching `downgrade()` that drops only its own objects.
3. Start the app with `REPOSITORY_BACKEND=postgres` (plus `DATABASE_URL` and
   `KEYS_DIR`, which must be a persisted volume). Startup verifies that
   PostgreSQL is reachable and that `alembic_version` is at the Alembic head; a
   missing or stale schema fails fast with a clear error naming
   `alembic upgrade head`.

Probes: `GET /health` remains the liveness probe; `GET /health/ready` is the
readiness probe and runs `SELECT 1` against PostgreSQL when the Postgres
backend is selected (HTTP 503 when the database is unavailable).

Schema conventions, per-table columns/indices and migration ownership are in
[PostgreSQL Schema Conventions](postgres-schema.md).

Connection pool: each process opens a SQLAlchemy async pool with defaults
`DATABASE_POOL_SIZE=10`, `DATABASE_MAX_OVERFLOW=20`,
`DATABASE_POOL_TIMEOUT=30` seconds, and `DATABASE_POOL_RECYCLE_SECONDS=1800`.
Budget the maximum as `(pool_size + max_overflow) × workers` below PostgreSQL
`max_connections` (leave headroom for admin/monitoring), and lower the
per-worker values when raising `UVICORN_WORKERS` or replica count. Multi-worker
startup safely tolerates the first-party client and RBAC default-seed races.
Measured throughput/latency and tuning guidance are in
[Performance & Capacity Reference](../../product/reference/performance.md).

#### Backup and rollback

- **Database backup** (custom format, restorable with `pg_restore`):
  ```bash
  pg_dump --format=custom \
    --file="authglow-$(date -u +%Y%m%dT%H%M%SZ).dump" "$DATABASE_URL"
  ```
  Also back up `KEYS_DIR` (JWT signing keys) and keep `SECRET_KEY` safe: PII
  columns are AES-256-GCM ciphertext and lookup/blacklist keys are HMACs keyed
  by `SECRET_KEY`; a DB dump without the key material is unreadable.
- **Database restore** into a fresh empty database:
  ```bash
  pg_restore --clean --if-exists --no-owner --dbname "$DATABASE_URL" authglow-<ts>.dump
  alembic current   # must match the expected head; otherwise run alembic upgrade head
  ```
- **Schema rollback**: from `backend/` with `DATABASE_URL` set, run
  `alembic downgrade <revision>` (for example `alembic downgrade -1` for the
  last revision, or `alembic downgrade 0012_pg22_tables`). Prefer a dump
  restore when rolling back after live writes.
- **Application rollback to the file backend**: stop the app, restore the
  previous image/version and start with `REPOSITORY_BACKEND=file` against the
  existing `STORAGE_PATH`/`KEYS_DIR` volume. Because no data migration was
  performed (D5), the file store only contains pre-cutover data; rows written
  to PostgreSQL after cutover are not mirrored back and must be exported or
  accepted as lost if you switch back permanently.

### Testing the PostgreSQL Backend

- Unit tests never need a database. Integration tests (`tests/integration/`),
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
- **Contract suite** (`tests/contracts/`): every protocol contract runs against
  both `file` and `postgres`; the `postgres` builder creates a temporary
  database per test, runs `alembic upgrade head` in a worker thread and drops
  it afterwards. As of PG-23 there are zero contract skips.
- **Integration suite** (`tests/integration/`): migration reproducibility,
  Postgres UoW atomicity, RBAC, tokens, OAuth/PAR, MFA/passkey, audit and
  webhook repository tests run when the URL is set.
- **Load baseline on Postgres**:
  ```bash
  cd backend
  .venv/Scripts/python tests/load/run_baseline.py \
    --repository-backend postgres \
    --database-url postgresql://postgres:localdev@127.0.0.1:55432/authglow_load \
    --users 30 --duration 60s
  ```
  The driver expects an empty disposable database, applies `alembic upgrade
  head`, disables rate limits in `rate_limit_config` and boots uvicorn with
  `REPOSITORY_BACKEND=postgres`. The PG-24 baseline and the follow-up database
  optimization measurements (30/60/100 users, 1 vs 4 workers, 60 s runs,
  bcrypt 12) completed with zero failed requests; current numbers and the
  before/after comparison are in
  [Performance & Capacity Reference](../../product/reference/performance.md).
- CI (`.github/workflows/test.yml`) runs on pull requests and pushes to
  `main`/`release` that touch `backend/**`, plus the daily cron and manual
  dispatch. The `backend-tests` job provides a `postgres:16` service, applies
  `alembic upgrade head` to it, and runs pytest with
  `AUTHGLOW_TEST_DATABASE_URL` set so the integration and contract suites
  execute against PostgreSQL.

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
