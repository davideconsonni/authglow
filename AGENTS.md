# AGENTS.md

Essential instructions for AI coding agents working in the AuthGlow repository.

## Project Overview

AuthGlow is an authentication and OAuth2/OIDC platform with a Python 3.13/FastAPI backend (`backend/`) and a React 19/TypeScript frontend (`frontend/`).

## Progressive Context Router

Before writing code or designing changes, consult the modular documentation on demand:

| Domain | Document to Read |
|---|---|
| Architecture & where to add code | [`ARCHITECTURE.md`](ARCHITECTURE.md) |
| Repositories & storage backends | [`docs/internals/architecture/repository-pattern.md`](docs/internals/architecture/repository-pattern.md) |
| RBAC permissions & admin gating | [`docs/internals/architecture/rbac-authorization.md`](docs/internals/architecture/rbac-authorization.md) |
| Custom token claims & resolvers | [`docs/internals/architecture/claim-policy.md`](docs/internals/architecture/claim-policy.md) |
| Audit logging integration | [`docs/internals/guides/audit-logging.md`](docs/internals/guides/audit-logging.md) |
| Secret management & GitGuardian | [`docs/internals/security/secret-management.md`](docs/internals/security/secret-management.md) |
| OAuth2 / OIDC protocol flows | [`docs/product/flows/README.md`](docs/product/flows/README.md) |
| Test lanes, shared gate, factory loop | [`TESTING.md`](TESTING.md) |
| Software factory blueprint (portable, agent-executable) | [`docs/internals/factory/software-factory-blueprint.md`](docs/internals/factory/software-factory-blueprint.md) |
| Visual design & CSS tokens | [`DESIGN.md`](DESIGN.md) |

## CodeGraph

If a `.codegraph/` index is present, use CodeGraph before grep, find, or reading source files to understand or locate code. It returns relevant symbols, source, call paths, and dependencies in one query. The exposed MCP tools are `codegraph_codegraph_explore` (symbols/flows/questions) and `codegraph_codegraph_node` (`{"file": "<path>"}` to read a code file, `{"symbol": "<name>"}` for a symbol); the shell fallback is `codegraph explore "<query>"` / `codegraph node <file>` without pipes. In the factory runner the `codegraph-guard` plugin removes `read`/`glob`/`grep` and blocks raw shell reads of code files; shell remains for git, tests, lint, build, docs and config.

## Build & Dev Commands

### Backend (from `backend/`)

```bash
uvicorn main:app --reload            # Dev server
pytest tests/unit/test_jwt.py        # Run single test file
python3 scripts/affected_tests.py --run  # Run only tests affected by changed files (or ./scripts/affected_tests.py --run)
python3 scripts/verify.py --mode affected --base origin/main  # Shared gate (see TESTING.md)
python3 scripts/verify.py --mode full  # Complete CI-equivalent gate (from repo root: backend/scripts/verify.py)
python scripts/check_docs.py             # Documentation drift check (links, endpoints, .env coverage)
pytest                                   # Run full suite (parallel via -n auto configured in pyproject.toml)
ruff check authglow/                 # Lint
ruff format authglow/                # Format
mypy authglow/                       # Type check
```

### Frontend (from `frontend/`)

```bash
npm run dev                          # Dev server
npm run build                        # Build (type-check + bundle)
npm run lint                         # Lint
npm test                             # Unit tests (vitest)
npm test -- path/to/file             # Run single test file
npx playwright test                  # E2E tests
```

## Anti-Regression & Testing Rules

The complete lane policy, commands and factory integration live in
[`TESTING.md`](TESTING.md). Read it before adding tests or touching the gate.

1. **Test Scope (Strict Enforcement)**:
   - **Never run bare `pytest`, `npm test`, or Playwright across the entire repository during task implementation.**
   - **Plans & Subagents**: When writing or executing implementation plans (e.g., via `writing-plans`, `executing-plans`, `subagent-driven-development`), every task's verification step MUST name the exact targeted test file (e.g., `pytest tests/unit/test_jwt.py`) or use `./scripts/affected_tests.py --run`. Writing generic `pytest` or `npm test` as a task verification command is forbidden.
   - **Backend mapping**: Run `./scripts/affected_tests.py --run` from `backend/` (or `python3 scripts/affected_tests.py --run`) to test only affected files.
   - **Frontend mapping**: Run `npx vitest related --run <changed files>` or `npm test -- path/to/file.test.ts`.
   - **Playwright/E2E**: Never run Playwright E2E suites during regular unit/service/component development unless the task specifically modifies an E2E spec.
   - **Shared gate**: Before declaring a task done, run the same gate as CI and the factory: `python backend/scripts/verify.py --mode affected --base origin/main` (or `--mode full` when a core/structural change requires it). Never finish with a red gate.
   - **Full Suite**: Run the full suite ONLY via `python backend/scripts/verify.py --mode full` or for `core/` changes / prior to final PR completion. Pytest is preconfigured with `-n auto` in `pyproject.toml` so it always parallelizes across all available CPU cores.
   - **Protected gate scripts**: `backend/scripts/verify.py`, `affected_tests.py`, `check_docs.py`, `factory_result_check.py`, `factory_loop.py` are not modified by factory branches; gate changes go through human review on `main`.
2. **Bash Timeout**: Pass `timeout: 300000` to the Bash/shell tool when executing the full test suite.
3. **Test Isolation**:
   - Never modify `tests/conftest.py` for isolated feature testing.
   - Inject `settings=test_settings` explicitly in service/repository constructors to bypass `lru_cache` and prevent state contamination across workers.
   - Keep `bcrypt_rounds=4` in test settings.
   - Never hardcode real secrets or generic password hashes: use `secrets.token_urlsafe()` and test fixtures from `conftest.py`.
4. **Pre-Existing Failures**: Separate test failures into (a) files you touched (must fix) and (b) untouched files (report clearly, ask user before investigating).
5. **Testing Pitfalls** (each cost a debug cycle at least once — follow them):
   - Direct handler tests need a real `starlette.requests.Request` (use the `http_request` fixture in `tests/conftest.py`); a `MagicMock` request raises `parameter 'request' must be an instance of starlette.requests.Request` before the handler body runs.
   - pytest-asyncio runs in `auto` mode: plain `async def` tests already execute; add `@pytest.mark.asyncio` only where the file already uses it, for consistency. Sync tests may drive `asyncio.run()`.
   - Assert structure, not wall time: thread names (see the `cpu_pool_probe` fixture), tick counters during a known-duration job, "dispatch completes while a 1-worker pool is occupied". If a timing threshold is unavoidable, use a ≥3× margin.
   - bcrypt runs at `bcrypt_rounds=4` in tests (~1-2 ms): loop-blocking assertions cannot detect a real hash — inject a `time.sleep` job of measurable duration instead.
   - Concurrency API gotchas: `loop.set_default_executor(None)` raises (it requires an executor instance); `ThreadPoolExecutor.max_workers` is private (`_max_workers`); `asyncio.to_thread` binds to the *running loop's* default executor, while `core/executors.run_cpu_bound` uses a process-global pool with no loop affinity.
   - `tests/conftest.py` patches `get_settings` in the *service* module namespaces only — API modules keep their own import binding. When a route reads a settings flag, patch the module attribute explicitly (`monkeypatch.setattr(api_module, "settings", ...)`) or gate on `get_settings()` deliberately.
   - Windows/PowerShell: never pipe pytest output into `Select-String`/`tail` (subprocess buffering causes false tool timeouts); run pytest directly or use a background shell.
   - `scripts/affected_tests.py --run` inspects the working tree; `--base` is only for committed diffs.

## Core Conventions

### Backend (Python 3.13)
- **Formatting**: ruff (line length 100, double quotes).
- **Typing**: Return type annotations required on all functions. Use `Optional[T]` (not `T | None`).
- **Dates & Times**: Always use `utcnow()` from `authglow.core.datetime` (never naive datetimes).
- **Logging**: `structlog.get_logger("authglow.audit")` exclusively. Structured JSON, no stdlib `logging`.
- **Async I/O**: File I/O via `async_io.py:AsyncFileSystem`. CPU operations (bcrypt) via `asyncio.to_thread()`.
- **Error Handling**: `fastapi.HTTPException` with explicit status codes. Domain exceptions mapped in route handlers.

### Frontend (TypeScript / React)
- **Typing**: Strict TypeScript, `verbatimModuleSyntax`, `import type` for types.
- **Components**: Functional components only. Named exports. Props interfaces named `<Component>Props`.
- **Styling**: Tailwind CSS with design tokens (`DESIGN.md`). Combine classes via `cn()`.
- **State**: Zustand for client stores, TanStack Query for server state.
- **Routing**: Import paths aliased via `@/` (maps to `src/*`). No barrel `index.ts` files.

## Agent skills

### Issue tracker

Issues and specs for this repo live in GitHub Issues (`davideconsonni/authglow`), managed via the `gh` CLI. See `docs/agents/issue-tracker.md`.

### Triage labels

Triage uses the five canonical labels: `needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: `GLOSSARY.md` at the repo root and ADRs in `docs/adr/`. See `docs/agents/domain.md`.
