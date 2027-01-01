# Changelog

## [Unreleased]

### Added
- Software factory portable bundle: `docs/internals/factory/README.md` (zip-and-hand-off guide with a ready prompt for a coding agent) plus `docs/internals/factory/reference/` with the sanitized working AuthGlow implementation (workflows, orchestrator scripts, gate, affected mapper, result check, docs check, CodeGraph config/guard/warmup, agent profile, unit tests). `backend/scripts/export_factory_kit.py` exports the copies and `backend/tests/unit/test_factory_kit.py` keeps them in sync and free of provider literals; the reference README maps each file to its destination and the adaptations another repository needs.
- Software factory blueprint (`docs/internals/factory/software-factory-blueprint.md`): portable, agent-executable specification for bootstrapping the issue-to-PR factory in another repository, covering durable branches, the shared adaptive verification gate, bounded repair loop, CodeGraph enforcement, batch/epic mode, GitHub App PR authentication, observability, security, phased implementation, a proof-run matrix and embedded templates.
- PostgreSQL performance and capacity reference (`docs/product/reference/performance.md`) with measured login/refresh baselines, before/after optimization results and multi-instance throughput; the load harness now supports separate instances via `run_baseline.py --instances N`.

### Changed
- Factory batch planning visibility: at the start of every batch run `factory_batch.py` publishes the descendant map (state, blocker states, projected order, waiting external blockers or cycle) to the job log, the GitHub step summary and a comment on the spec issue, so the processing order is visible before the first child starts.
- Factory batch pipeline split into visible sequential jobs: `plan` computes the map and emits the ordered `tickets` matrix, `child` runs each descendant as its own GitHub matrix job (`factory (148)`, …) with `max-parallel: 1` via the reusable `factory-child.yml` (a light `--decide-child N` guard skips children that are not the next planned action), and `finalize` validates completion before running the single final full gate and PR; child branches are now `factory/epic-<N>-issue-<M>` so they no longer collide with the `factory/epic-<N>` ref.
- Factory workflow and test policy: single shared verification gate (`backend/scripts/verify.py`) used by CI, the factory agent and manual runs; bounded in-session repair loop with delta then full gates; durable `factory/issue-<N>` branches that resume after failures and `needs-info`; agent-assisted `main` conflict resolution with rollback; Postgres service parity and protected gate scripts. Test lanes and commands are documented in `TESTING.md`.
- CI speedups: pull-request test runs cancel superseded pushes via `concurrency`, pip dependencies are cached, advisory `ruff`/`mypy`/`pip-audit` moved to a parallel job, the frontend production build is part of the full gate, and the container smoke job runs on PRs only for Dockerfile/packaging changes (always on `main`, schedule and dispatch).
- Factory batch mode: applying `factory` to an issue with GitHub sub-issues treats it as a spec, processes descendants one at a time in `blocked_by` order on a durable `factory/epic-<N>` branch, integrates green children automatically, pauses on `needs-info`/failures with resume on re-label, and opens one final PR closing the spec and all descendants.
- Factory GitHub App authentication: `factory.yml` creates a short-lived installation token with `actions/create-github-app-token` (repository variable `FACTORY_APP_CLIENT_ID`, secret `FACTORY_APP_PRIVATE_KEY`) for PR and issue operations, so pull-request checks start automatically instead of waiting for manual approval; falls back to `github.token` when the App is not configured.
- Factory test budget and live visibility: the agent runs targeted tests only (never the full suite), the workflow runs an adaptive `affected` gate on the first attempt (full default suites only for structurally global changes) and a compact delta for repair rounds, and agent text/tool activity is streamed into the Actions log instead of staying hidden in `events.jsonl`.
- Adaptive affected-test mapping: `config.py` and `resource_uri.py` no longer escalate every test; only truly global core/repository/conftest triggers escalate to FULL, API/middleware/`main.py` select the integration folder plus mapped tests without adding the whole unit suite, and other core runtime modules escalate to the unit suite plus mapped tests.
- Factory agent timeouts are configurable (`FACTORY_INITIAL_TIMEOUT_SECONDS`, `FACTORY_REPAIR_TIMEOUT_SECONDS`; workflow uses 2700 s and 1200 s, up from 1500 s/900 s) and propagated to batch children; CLI flags `--initial-timeout` / `--repair-timeout` available for single and batch runs.
- Factory pre-push sync: before every push the branch fetches and merges the latest base branch (`origin/main` or epic branch) so a stale branch cannot trip GitHub's workflow-file permission check when `main` advanced during the run; failure comments now only claim a preserved branch when the remote ref actually exists.
- Adaptive test selection now unions the heuristic mapping with CodeGraph's graph-derived `codegraph affected --depth 3` output in `affected` mode (opt-in via `VERIFY_CODEGRAPH_AFFECTED=1`, already enabled in the factory job); filtered to backend test files, excluding conftest/performance/load, and non-fatal if CodeGraph is unavailable.
- Factory runner installs TypeScript `6.0.3`, `typescript-language-server` `6.1.0` and `basedpyright` `1.40.3` alongside CodeGraph for more accurate cross-language symbol resolution; versions are verified in the job log.
- Evaluated `pytest-testmon` with a temporary experiment workflow: it did not reduce the selection on a sample change (75 s vs 78 s full suite, compared with 4 s / 38 tests for the adaptive affected gate), so it is not adopted and the experiment workflow was removed.
- Factory CodeGraph integration: the factory job installs the pinned CodeGraph CLI, builds `.codegraph/` after checkout, syncs the index before every agent attempt, exposes CodeGraph through project `opencode.json` with Code Mode, and requires the agent to query CodeGraph before grep/read/glob; factory runs upload their attempt events as artifacts for inspection.
- CodeGraph tool naming in factory guidance: use the exact OpenCode Code Mode path `tools["codegraph"].codegraph_explore({...})` inside `execute` (never bare `codegraph_explore`/`codegraph_codegraph_explore`, which fail as unavailable tools); shell `codegraph explore` as fallback.
- Factory CodeGraph enforcement ported from the ticket-advisor setup: OpenCode project config uses `mcp.servers.codegraph` with `codemode: false`, `protocol: legacy` and `CODEGRAPH_MCP_TOOLS=explore,node` (exposed as `codegraph_codegraph_explore`/`codegraph_codegraph_node`); `.opencode/plugins/codegraph-guard.ts` removes `read`/`glob`/`grep` and blocks raw shell code reads; `.github/scripts/check_codegraph_mcp.py` validates MCP tools and effective OpenCode config; pre-agent CodeGraph warmup verifies a real tool call and continues the same session; issue-title `codegraph explore` context is preloaded into the prompt.
- Frontend brand identity refreshed with the new AuthGlow shield logo and the two-tone Auth/Glow wordmark across sidebar, auth layouts, setup, email-verification, consent, device-verification, admin, and playground screens; new shield favicon with a theme-aware interior (white in light mode, dark in dark mode); README header now uses the logo.
- Dependencies refreshed to latest: backend `requirements.txt` (FastAPI 0.170.6, uvicorn 0.58, cryptography 51, webauthn 3.1, pyotp 2.12.5; `starlette<1.8.0` and `wrapt<1.17` caps kept), checktool (`httpx` 0.29, `cryptography` 51, `pyotp` 2.12.5), load-test `locust` 2.49, and frontend 23 packages (`typescript` stays at 6.0.3 for the `typescript-eslint` peer range `<6.1.0`).
- PostgreSQL OAuth2 client usage tracking coalesces `last_used_at` writes to at most once per 60 s per client; the SQLAlchemy connection pool is configurable (`DATABASE_POOL_SIZE`, `DATABASE_MAX_OVERFLOW`, `DATABASE_POOL_TIMEOUT`, `DATABASE_POOL_RECYCLE_SECONDS`). Multi-worker startup tolerates concurrent first-party client and RBAC default seeding.

### Fixed
- Factory resume runs always execute the latest orchestrator scripts: the workflow pre-merges `origin/<base>` into a resumed branch that is behind before `factory_loop.py`/`factory_batch.py` run (aborting on conflict and leaving it to the loop), so a long-lived `factory/epic-<N>` or `factory/issue-<N>` branch no longer runs a stale factory script from when it was created.
- Factory batch mode no longer crashes on the first child: `BatchRunner` now initializes and reads a single `graph` attribute in `run()`, `_run_child` and `_finish_batch` (previously `_graph` was never defined). The PR-opening step reuses an open PR already present for the branch and retries `gh pr create` three times with backoff, so transient GitHub GraphQL errors no longer fail a green run.
- Factory credential isolation: the OpenCode agent and CodeGraph warmup are spawned with an explicit allowlisted environment (no `GH_TOKEN`, GitHub/App/OIDC tokens, `FACTORY_GIT_TOKEN` or `GIT_CONFIG_*`); `actions/checkout` uses `persist-credentials: false`; remote git auth uses a non-persistent header from `FACTORY_GIT_TOKEN`; tokens are scoped only to steps that need them; verification/CodeGraph helper subprocesses get no tokens; and `backend/tests/unit/test_factory_credentials.py` proves via a probe agent that shell, Python, curl and `.git/config` cannot recover or use GitHub credentials.
- AuthGlow's own APIs and browser session now accept only access tokens issued for AuthGlow (`authglow-internal` or the first-party client). **Breaking:** OAuth clients that called `/api/*` with a token issued to their own `client_id` now receive 401; `/oauth2/userinfo` is unchanged.
- Frontend design and accessibility pass across the SPA: WCAG AA contrast and control borders in light/dark themes, 2px focus indicators, 44px touch targets, visible form labels and search names, corrected heading order, responsive admin settings, reduced-motion support, lockfile-free IBM Plex Sans typography, clearer sign-in/passkey/MFA/error states, and plain-language error mapping on the login flow.
- Rate-limit route enumeration (`iter_effective_routes`) now supports FastAPI 0.170 candidate objects, restoring admin rate-limit overrides on the updated framework.
- Removed the shared `oauth2_clients` row-lock hotspot that dominated login/refresh latency under concurrency (30-user/60 s load: aggregate 13.27 → 17.05 req/s, refresh p95 4000 → 880 ms, zero failures); no-op failed-login counter updates are skipped.

## [1.0.1] - 2026-12-30

### Added
- Self-hosted OpenID Foundation Basic OP conformance self-test documented in `CONFORMANCE.md`: 30 PASSED, 4 REVIEW, 1 SKIPPED, 0 WARNING, 0 FAILED (not official OIDF certification); reproducible local suite workflow and Playwright automation in `.claude/skills/oidf-conformance/`.
- OAuth2/OIDC conformance fixes for the OpenID Connect Basic OP profile: UserInfo supports GET and POST (bearer header or form-body `access_token`) and omits unset claims instead of returning `null`; the authorize endpoint requires `response_type`, rejects JAR `request=` with `request_not_supported`, establishes the OP browser session cookie on login, forwards `prompt`/`max_age`/`claims`/`id_token_hint`/`request`/`login_hint`/`acr_values`/`request_uri` from the SPA and handles `prompt=none` without UI; new `OAUTH2_STATE_MIN_LENGTH` setting (default 16) for state-length interop.

### Fixed
- OAuth token endpoint responses (success and error) now send `Cache-Control: no-store` and `Pragma: no-cache`; invalid refresh tokens return `400 invalid_grant` (was 401); the user cache is invalidated on login so `auth_time`/`max_age` stay fresh; the ID token no longer includes the internal `token_version` claim. `ENFORCE_PKCE` / per-client `require_pkce` are now honoured consistently at the token endpoint.
- OIDC UserInfo/ID token scope handling: the full standard claim set (`profile`/`email`/`phone`/`address`) is stored on users and returned from UserInfo; the `claims` request parameter is applied to UserInfo (`essential`/`value`/`values`) as documented; standard scope claims are no longer echoed in the ID token unless requested via `claims.id_token`; the browser session cookie preserves `acr`/`amr`; a replayed authorization code revokes the access token issued from it.

## [1.0.0] - 2026-12-29

### Added
- Official Docker images published to Docker Hub: `hellview/authglow` (API + React SPA, single container) and `hellview/authglow-backend` (API only), built for `linux/amd64` and `linux/arm64` by `.github/workflows/docker-publish.yml` on every `v*` tag push. Release tags produce `1.0.0`, `1.0`, `1`, and `latest` (pre-releases never move `latest`); the workflow supports a dry-run `workflow_dispatch`, smoke-tests the image (`/health`, SPA index for the full image) before pushing, and syncs the Docker Hub repository descriptions; both images now declare a `/health` `HEALTHCHECK`.
- Documentation pass for 1.0.0: README and quick-setup rewritten around the published images and the two-image matrix; OAuth2/OIDC flow docs and the feature catalog fact-checked against the implementation (PKCE enforcement, persistent JTI blacklist, revocation/introspection errors, refresh-token family revocation and lifetimes, device grant defaults, federation generic-OIDC model, deployment/Docker documentation).
- Postgres backend pre-work (plan `PG-01..07`): explicit keyring bootstrap independent of the repository backend, a Unit of Work seam (`repositories/uow.py`) with transactional compound flows, async token-blacklist and JWT revocation checks, repository-internal lookup indexes, a shared `email_lookup` HMAC key plus shared user PII encryption helpers, and a backend-neutral repository contract test suite (`tests/contracts/`).

### Changed
- Backend dependencies regenerated from `requirements.in` for Linux x86_64 with wheels only: FastAPI 0.165.2, uvicorn 0.56, httpx 0.29, pydantic 2.14.4, bcrypt 5.1, redis 8.2 and cachetools 8, with the documented `starlette<1.8.0` and `wrapt<1.17` caps kept.
- Factory workflow: plan-derived issues carry `Plan item: <ID>`; the factory agent updates the matching active plan checkbox and Done note, and the PR body shows the verified acceptance criteria checked instead of the original unchecked issue list.
- Frontend dependencies bumped (`jest-dom` 8, `jsdom` 31 and minor/patch updates). `typescript` stays at 6.0.3 because the `typescript-eslint` peer range is `<6.1.0`.

### Fixed
- `cross-spawn` 7.0.6 (transitive dependency of ESLint) is upgraded to 7.1.2, closing the Windows command-injection advisory [GHSA-ghv9-86vm-4v8m](https://github.com/advisories/GHSA-ghv9-86vm-4v8m) (CVE-2026-137199). `npm audit` on the frontend is clean.

## [0.3.0] - 2026-12-07

### Added
- Docker images read a `UVICORN_WORKERS` environment variable (default `1`) and pass it to `uvicorn --workers`, so running several worker processes inside one container is an explicit opt-in instead of an undocumented limitation. `docs/internals/architecture/deployment.md` gains a "Process Scaling" section: orchestrator replicas remain the recommended path, and the per-process state that multiplies with workers (in-memory caches, rate-limiter counters, background sweeps) is listed with the configuration to set first.

### Changed
- Backend OAuth and federation endpoints are split into testable modules without changing behavior: the token endpoint delegates each grant to `services/oauth/grants/*` (860 → 105 lines), `POST /api/oauth2/authorize` is driven by a typed request context (609 → 146 lines), and the federation callback returns its outcome to the router (429 → 125 lines). Protocol errors, audit payloads and redirect shapes are unchanged.
- `api/auth.py` is no longer a monolith: it is now an 80-line router aggregator. The token endpoints live in `api/oauth_token.py`, the cookie-session endpoints in `api/session.py`, invite/registration in `api/account.py`, the public SPA endpoints (CSRF token, first-party OIDC config, scopes) in `api/auth_public.py`, the authorize endpoint in `api/oauth_authorize.py`, and the shared OAuth HTTP helpers and `get_current_user` in `api/oauth_shared.py`. Every other module imports those symbols from their home module instead of from `api.auth`.
- Tests inject services through `app.dependency_overrides` or explicit arguments instead of patching class names in router namespaces, so modules can move without rewriting the tests. The migration is complete: the only remaining namespace patches target an error handler (not a route, no dependency injection) and two pure password helpers.
- The user-storage and audit-service dependencies are now defined once in `api/dependencies.py` and re-exported by the modules that used to duplicate them (14 and 8 identical factories), so tests can override one object regardless of which router owns the endpoint.
- The same consolidation covers the remaining duplicated factories (`get_mfa_service`, `get_oauth2_service`, `get_refresh_token_service`, `get_api_key_service`, `get_par_service`, `get_client_storage`, `get_claim_policy_service`): each now has a single definition and the router modules re-export it.
- Inline `Depends(lambda: Service())` dependencies were replaced by named factories (`get_session_service`, `get_oauth2_consent_service` added), so the consent and MFA login flows can now be stubbed through `app.dependency_overrides` like the rest.
- The four ASGI middlewares (HTTPS enforcement, proxy headers, body size, security headers) share one `SettingsAwareMiddleware` base instead of four identical `__init__`/`_get_settings` pairs.
- Type checking is ratcheted: the strict bundle is enforced on `authglow.core` and `authglow.models`, `disallow_untyped_defs` on `authglow.repositories`, `authglow.services` and `authglow.api`, and `mypy authglow/` is clean.
- JSON payload annotations use a single `JsonDict` alias (`core/json_types.py`) instead of repeating `Dict[str, Any]`; the cache and async file-system wrappers now expose typed values and signatures. `Any` occurrences drop from 374 to 114 with no runtime change.
- The frontend gains shared UI primitives in `components/ui/` (`Button`, `IconButton`, `Input`, `Field`, `Loader`, `Table`, `SearchInput`) with the variants documented in `DESIGN.md` §44, replacing hand-written buttons, inputs and spinners. `LoadingState` is now a thin wrapper over `Loader`, and the seven admin surfaces with the most hand-written controls (user drawer, API keys, users, OAuth client form, RBAC, OAuth clients, webhooks - about 115 buttons) now use the primitives with unchanged `data-testid` attributes.
- The RBAC page and the admin API keys page are split into focused sibling components (roles/permissions/assignments; table plus four dialogs) with shared type modules, so each extracted file stays under 300 lines with no behavior change.
- The OAuth client form is split as well: state/validation live in a `useOAuthClientForm` hook, the wizard steps in `OAuthClientWizardSteps` and the field sections in dedicated files, taking the form from 1251 to 362 lines with the same markup and behavior.
- The user detail drawer is split the same way: `useUserDrawer` owns queries, focus trap and mutations, `UserDrawerProfileTab` the profile panel and `UserRolesSection` the role assignment block, taking the drawer from 873 to 313 lines.
- The remaining oversized frontend files are split too: the user API keys page, the OAuth authorize login card, the webhooks page, the safeword dialog and the token preview flow now delegate to focused sibling modules, leaving every page under ~365 lines with unchanged behavior.
- TanStack Query keys live in a single `lib/queryKeys.ts` with per-resource factories. API keys, users, RBAC, OAuth clients, claim policies, dashboard, admin lists and profile all read from it, so cross-page invalidation no longer depends on duplicated string literals; no query key string is left outside that module.
- Frontend domain types are centralised in `types/{user,oauthClient,apiKey,claimPolicy}.ts`. The admin/user API-key modules keep only re-exports and form defaults, `pages/admin/userTypes.ts` is gone, and the OAuth/claim config modules re-export the shared models, so each contract is defined once.

### Fixed
- Per-key asyncio locks guarding concurrent read-modify-write sequences were created once and kept forever, so every new identifier seen by the process (authorization codes, PAR requests, reset tokens, consents — a fresh key per request on the hot paths) permanently grew the process memory. Entries are now removed when the last coroutine holding or waiting on a key leaves. As a side effect, a lock that was contended under one event loop can no longer poison a later loop with `RuntimeError: bound to a different event loop`.
- Refresh-token rotation under concurrent load no longer corrupts the encrypted token index files: every index update now runs as a single locked, atomic write per file, so `/oauth2/token` no longer returns HTTP 500 when a reader hits a half-written index and freshly issued refresh tokens are no longer silently lost (`invalid_grant` on valid sessions). A damaged or tampered index payload now degrades to the documented empty-index behavior instead of raising a decryption error.

## [0.2.2] - 2026-11-08

### Fixed
- Concurrent writes to different records no longer serialize behind a single process-wide lock: CAS (optimistic-concurrency) writes in the file storage layer take a per-record-path lock, so refresh-token rotation, authorization-code redemption, and other record writes on different records proceed in parallel under load.
- Email-index and federated-identity lookups no longer re-read and re-parse the entire index file on every request cache miss. The file storage layer keeps one process-wide repository per index with a periodic staleness probe (configurable via `STORAGE_INDEX_REFRESH_SECONDS`, default 60, `0` disables), so the login hot path reads the whole index at most once per interval per replica instead of once per miss; write paths still merge against on-disk content, so records created by other replicas are never lost. Cross-replica visibility of new signups/federated links is now bounded by the probe interval (same trade-off already documented for the JWT keyring).
- Password-reset token issuance/verification and API-key creation/rotation no longer run bcrypt on the event loop (~200-300 ms of dead latency for every in-flight request per call). All bcrypt work now runs on a dedicated CPU-sized thread pool (one worker per core), separated from the widened default executor that serves file/network I/O, so login bursts can no longer queue record reads behind hashing jobs.
- Timing side-channel on credential endpoints (VAPT-050): a login with an unknown email and an expired-password change for an unknown account now pay a real bcrypt comparison against a throwaway dummy hash, so unknown-user responses are indistinguishable from wrong-password ones by latency. Gated by the existing `TIMING_LEAK_PROTECTION` setting (on by default).
- The JWT revocation blacklist no longer grows unboundedly on disk: entries whose token expiry has passed are now deleted by a periodic background sweep (every `TOKEN_BLACKLIST_CLEANUP_SECONDS`, default 900, `0` disables), so startup re-hydration cost stays roughly constant with deploy age. Every replica sweeps idempotently; expired entries were already ignored by in-memory checks, so no revocation window changes.

## [0.2.1] - 2026-11-05

### Fixed
- Pin Starlette <1.8.0 to resolve a breaking incompatibility between Starlette 1.10 `FileResponse` and `BaseHTTPMiddleware` (slowapi) that caused 502 Bad Gateway / crashes on SPA file routes (`/dashboard`, `/auth`, etc.).

## [0.2.0] - 2026-11-05

### Added
- AuthGlow black-box checktool console CLI (`checktool/`) for end-to-end verification against live instances.
- Extended test suites and coverage across API endpoints, admin actions, OAuth flows, and repository protocols.
- API proxy configuration support and verification tests.

### Changed
- Upgraded backend dependencies (FastAPI 0.162, Starlette 1.10, Pydantic 2.14, Pytest 9.2, Pillow 13.0, etc.) and frontend dependencies (Vite 8.3, Vitest 5.1, Radix UI primitives, React Hook Form 7.91, etc.).
- Python runtime floor raised to Python 3.13.

### Fixed
- Passkey login no longer issues tokens for deactivated accounts (401) and returns a structured suspension deadline (423) that the UI renders in local time; the same suspension payload is now shared by the password, federated, MFA and passkey flows.
- OAuth2 token endpoint now enforces the exact registered `token_endpoint_auth_method` (client_secret_basic only via HTTP Basic, client_secret_post only via form body, JWT methods only via assertion, `none` without secret; one method per request). Clients using the wrong channel now get `invalid_client` and must switch to the registered method.
- Admin user actions (suspend/unsuspend, create, delete, update, failed-attempts reset, revoke-all sessions, bulk operations) now appear in the profile Security Events tab, not just the audit log.

## [0.1.0] - 2026-09-14

First public release of AuthGlow: self-hosted identity with no database to manage (file-based storage).

### Added
- Sign-in: email+password with reset/verification, WebAuthn passkeys, TOTP + backup codes + trusted devices, phone OTP, OIDC federation (Google, Entra ID, Apple, GitHub, Keycloak, CIE/SPID).
- OAuth2/OIDC server: Authorization Code + PKCE, Client Credentials, refresh-token rotation with reuse detection, introspection, revocation, logout, PAR, Device Grant, DPoP, scoped API keys.
- Admin console: users, OAuth2 clients, sessions, consents, API keys, roles/RBAC, signing keys, audit log; per-client branding and white-labeling.
- Operations: single container (API+UI on one port), rate limiting, CSRF, security headers, HTTPS enforcement, structured audit log, OAuth Playground, demo mode.

Full details: `docs/product/reference/features.md`.
