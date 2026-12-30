# Performance & Capacity Reference

Measured performance of the PostgreSQL repository backend on the login and
refresh-token hot paths. These figures are a reproducible baseline for capacity
planning and for setting expectations with operators and end users — not a
service-level guarantee.

## Scenario and environment

- **Workload**: `LoginUser` full browser login ceremony (CSRF → authorize →
  authorization-code exchange) and `RefreshUser` refresh-token rotation, mixed
  at the Locust weights **1:3**. Authentication code hashing uses bcrypt cost
  **12** (about 217 ms per hash/verify on the test machine).
- **Driver**: [`backend/tests/load/run_baseline.py`](../../../backend/tests/load/run_baseline.py)
  (`--repository-backend postgres`), Locust 2.47, 60 s per run, spawn rate 5/s,
  rate limits disabled by pre-seeding `rate_limit_config`, zero intentional
  failures.
- **Database**: PostgreSQL 16 in a local Podman container; fresh empty database
  per tier, Alembic schema head `0013_pg23_tables`.
- **Machine**: Windows 11 dev laptop, 24 logical CPU cores, Python 3.13.5, local
  loopback. Latency is measured client-side and therefore includes local HTTP
  overhead.
- **Out of scope**: MFA, passkey, federation, admin listing and other cold
  paths; TLS/WAN latency; multi-machine load generation. Rates and latency vary
  with CPU count, `BCRYPT_ROUNDS`, network latency, and PostgreSQL placement.

## Database optimizations applied

The first PostgreSQL baseline showed one dominant database hotspot: every
authorize/token request rewrote the shared OAuth2 client row to update
`last_used_at`. Under concurrent load PostgreSQL serialized those updates on the
same row (mean statement time ≈116 ms in a 30-user sample). The following
changes were applied and verified with `pg_stat_statements`:

1. **Coalesced client usage tracking** — `OAuth2ClientRepository.touch_last_used`
   is now a narrow conditional `UPDATE`; the Postgres implementation only writes
   when `last_used_at` is older than `OAUTH_CLIENT_LAST_USED_INTERVAL_SECONDS`
   (60 s), otherwise the row does not match and no row lock/WAL is taken. The
   File backend keeps its previous update semantics. In the same 30-user sample
   the update time dropped from **15.1 s total over 130 calls** to **3.9 ms
   total over 198 calls (1 row actually updated)**.
2. **Configurable connection pool** — the SQLAlchemy engine now defaults to a
   `pool_size=10`, `max_overflow=20`, `pool_timeout=30 s`,
   `pool_recycle=1800 s` pool instead of the small built-in 5+10 default.
   Operators can tune `DATABASE_POOL_SIZE`, `DATABASE_MAX_OVERFLOW`,
   `DATABASE_POOL_TIMEOUT`, and `DATABASE_POOL_RECYCLE_SECONDS` (see
   `.env.example` and [Deployment](../../internals/architecture/deployment.md)).
   Budget total connections as
   `(pool_size + max_overflow) × uvicorn_workers ≤ PostgreSQL max_connections`
   minus reserve for admin/monitoring.
3. **No-op write avoidance** — `reset_failed_login_attempts` skips the `UPDATE`
   when the user already has zero failed attempts and no lockout.
4. **Multi-worker startup safety** — first-party OAuth2 client and RBAC default
   seeding tolerate concurrent startup races so multiple Uvicorn workers (or
   replicas) can boot against the same database without duplicate-key failures.

Other hot-path reads and writes already use primary-key/unique indexes and
sub-millisecond statements (`refresh_tokens` insert/update ≈0.1 ms, user lookup
≈0.03 ms, token blacklist lookup ≈0.01 ms on this machine).

## Before vs after (30 users, 1 Uvicorn worker, 60 s)

| Metric | Before optimization | After optimization | Change |
|---|---:|---:|---:|
| Throughput (all requests) | 13.27 req/s | **17.05 req/s** | +28% |
| Login end-to-end p50 / p95 / p99 | 1900 / 5200 / 6500 ms | **1300 / 1900 / 2500 ms** | −32% / −63% / −62% |
| Login authorize p50 / p95 | 930 / 1400 ms | **840 / 1300 ms** | −10% / −7% |
| Login token exchange p50 / p95 / p99 | 870 / 4200 / 5200 ms | **380 / 640 / 880 ms** | −56% / −85% / −83% |
| Refresh rotation p50 / p95 / p99 | 1400 / 4000 / 5300 ms | **660 / 880 / 1200 ms** | −53% / −78% / −77% |
| Failed requests | 0 | **0** | — |

## Concurrency and worker scaling (PostgreSQL, 60 s runs)

| VUs | Uvicorn workers | Requests | Failed | Aggregate req/s | Login e2e p50 / p95 (ms) | Token exchange p50 / p95 (ms) | Refresh rotation p50 / p95 (ms) |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 30 | 1 | 1011 | 0 | 17.05 | 1300 / 1900 | 380 / 640 | 660 / 880 |
| 60 | 1 | 1122 | 0 | 18.90 | 4000 / 5600 | 1500 / 2600 | 1900 / 2800 |
| 60 | 4 | 1954 | 0 | 32.94 | 1200 / 1400 | 380 / 520 | 610 / 780 |
| 100 | 4 | 2488 | 0 | 41.91 | 2000 / 3300 | 580 / 1100 | 930 / 1500 |
| 100 | 4 separate instances × 1 worker | 2461 | 0 | 41.45 | 2100 / 3200 | 570 / 1000 | 960 / 1500 |

The last row is four independent Uvicorn processes on distinct ports (one
worker each) sharing the same PostgreSQL database and keyring/files directory;
virtual users are spread evenly across instances and each VU sticks to one
instance for its refresh chain. It matches the 4-worker single-instance result
within noise, confirming that separate application instances scale the same way
as in-process workers. All instances must share `SECRET_KEY`, `KEYS_DIR` and the
same database.

Reading the table:

- With **one worker**, the throughput ceiling is around **19 requests/s**:
  concurrency above 30 queues on the single Python event loop/process, so
  latency rises sharply (a single refresh rotation has a **≈500 ms** floor
  because it performs two bcrypt cost-12 operations). The database is no longer
  the bottleneck in this range.
- With **4 workers**, the same 60-user load keeps latency close to the
  30-user single-worker level and raises throughput to **32.9 req/s**; at
  100 users it reaches **41.9 req/s** with **zero failures**.
- Plan workers/replicas according to expected concurrency, and size the
  database pool alongside `UVICORN_WORKERS` using the connection budget above.
  For multi-replica deployments also consider the shared cache/rate-limiter
  options in [Deployment](../../internals/architecture/deployment.md#process-scaling).

## Reproducing a measurement

Start a disposable PostgreSQL, then run the driver from `backend/` (it renders
the schema, disables rate limits in the database, seeds users through the public
APIs and writes `summary.md` plus CSVs under `tests/load/results/`):

```bash
podman run -d --rm --name authglow-pg \
  -e POSTGRES_PASSWORD=localdev -e POSTGRES_DB=authglow_load \
  -p 127.0.0.1:55432:5432 postgres:16

.venv/Scripts/python tests/load/run_baseline.py \
  --repository-backend postgres \
  --database-url postgresql://postgres:localdev@127.0.0.1:55432/authglow_load \
  --users 30 --duration 60s

# Same scenario spread over four Uvicorn workers in one instance:
.venv/Scripts/python tests/load/run_baseline.py \
  --repository-backend postgres \
  --database-url postgresql://postgres:localdev@127.0.0.1:55432/authglow_load_4w \
  --users 60 --workers 4 --duration 60s

# Four separate single-worker Uvicorn processes (distinct ports) sharing DB/keyring:
.venv/Scripts/python tests/load/run_baseline.py \
  --repository-backend postgres \
  --database-url postgresql://postgres:localdev@127.0.0.1:55432/authglow_load_4i \
  --instances 4 --users 100 --duration 60s
```

See the [load harness README](../../../backend/tests/load/README.md) for flags,
staging mode, and how to read the per-request CSVs. For database diagnostics,
enable `pg_stat_statements` and compare statement call counts before/after a
change; connection-pool health can be watched via `pg_stat_activity`.
