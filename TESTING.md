# Testing policy

AuthGlow has one verification gate shared by manual runs, CI and the factory
workflow: [`backend/scripts/verify.py`](backend/scripts/verify.py). Do not
recreate ad-hoc test selections in scripts or prompts; call the gate.

## The gate and its modes

Run it from the repository root (or check the exact command printed by CI):

```bash
# Authoritative gate: same checks as the blocking CI "Test Suite" jobs
python backend/scripts/verify.py --mode full

# Only what your branch/working tree can affect (use after committing for a branch diff)
python backend/scripts/verify.py --mode affected --base origin/main

# Incremental feedback used by the factory repair loop
python backend/scripts/verify.py --mode delta --from <base-sha> --to <head-sha> \
  --failed-nodes <file-with-node-ids>
```

Useful flags: `--component all|backend|frontend|docs` (CI splits the backend
and frontend jobs), `--coverage` (CI coverage uploads), `--log-dir DIR`,
`--digest-out FILE`, `--summary-out FILE`, `--failed-nodes-out FILE`.

In `affected` mode (not delta, not FULL), setting `VERIFY_CODEGRAPH_AFFECTED=1`
(already set in the factory job) unions the heuristic selection with
`codegraph affected --depth 3 --stdin --quiet`, filtered to
`backend/tests/**/test_*.py` excluding `conftest.py`, `performance/` and
`load/`. It is an add-only signal: if CodeGraph is missing or fails, the
heuristic mapping still runs. To compare locally:
`VERIFY_CODEGRAPH_AFFECTED=1 python backend/scripts/verify.py --mode affected --base origin/main`.

`delta` is the compact repair lane: previously failing pytest node IDs plus
tests directly mapped from the last diff (changed test files, invariants,
content/name matches). It deliberately does not expand structural triggers or
the whole integration folder; the adaptive `affected` gate is always evaluated
right after a green delta, so mapped coverage is not skipped. `affected`
escalates to the full default suites only for structurally global triggers
(conftest, dependency pins, keyring bootstrap, repository protocol bases);
localized changes such as `config.py`, a single API module or a service select
only mapped tests/invariants (API/main wiring includes the integration folder).
`full` remains the CI-equivalent gate and the final gate of batch/epic runs.

The backend tests that need PostgreSQL read `AUTHGLOW_TEST_DATABASE_URL`
(for example `postgresql://postgres:postgres@localhost:5432/authglow_test`).
In CI and in the factory job that variable points at a `postgres:16` service
container: CI applies Alembic migrations to the service database first, while
the factory relies on the migration SQL dry-run and the per-test migrated
temporary databases (Postgres test fixtures create and drop their own
databases). Without the variable those tests are skipped locally by design —
that is not a green gate for a PR.

## Test lanes

| Suite | Location | When it runs |
|---|---|---|
| Unit + global invariants | `backend/tests/unit/` (includes `test_admin_settings.py`, `test_rbac.py`) | Always in `affected`, `delta` (mapped) and `full` |
| Integration | `backend/tests/integration/` | `full`; selected by mapping in `affected`/`delta`; Postgres tests require `AUTHGLOW_TEST_DATABASE_URL` |
| Contracts | `backend/tests/contracts/` | `full`; selected when repositories/models/protocols/migrations change |
| Conformance | `backend/tests/conformance/` | `full`; selected when API/services/OAuth/OIDC flows change |
| Performance | `backend/tests/performance/` | Never in PR/factory gates; only manually with `pytest -m performance` |
| Load | `backend/tests/load/` | Manual only (Locust), not part of pytest |
| Frontend unit/component | `frontend/src/**/*.test.tsx` | `vitest related` on the delta/affected files; full Vitest in `full` |
| Frontend typecheck, lint + production build | `frontend/` | Typecheck/lint on every frontend change; production build in the `full` gate |
| Documentation drift | `backend/scripts/check_docs.py` | Always in `full`; when docs/API/env/config change in `affected`/`delta` |
| Migrations | Alembic SQL dry-run | Always in `full`; when migrations change in `affected`/`delta` |
| Playwright E2E / functional | `frontend` E2E configs | Dedicated manual/workflow lane; never in the factory loop |
| Container smoke | `.github/workflows/test.yml` | CI only (`container-smoke` job); always on `main`/schedule, on PRs only for container/packaging changes; not part of the factory gate |

`FULL` in `affected_tests.py` means the CI default pytest selection: `unit`,
`integration`, `contracts`, `conformance` (performance is excluded by the
`performance` marker). The `full` gate also runs frontend full Vitest,
typecheck/lint, docs and the migration SQL dry-run.

Static checks (`ruff`, `mypy`, `pip-audit`) stay advisory in CI until the
repository is clean; they run in a separate parallel job, and do not add them
to the factory loop. Pull-request test runs cancel superseded pushes via
`concurrency`, and the container smoke job runs on PRs only when Dockerfile or
packaging/requirements files change (it still runs on `main`, schedule and
manual dispatch).

## Fast local loop

During development run targeted tests only — the exact test files or node
ids you are touching:

```bash
cd backend
python -m pytest tests/unit/test_rbac.py -q --tb=line
python scripts/affected_tests.py --run          # working tree changes
python scripts/affected_tests.py --base origin/main  # committed branch diff
```

Before declaring a change done (and before opening a PR), run the same gate
the factory runs:

```bash
python backend/scripts/verify.py --mode affected --base origin/main
# or, for the complete CI-equivalent gate:
python backend/scripts/verify.py --mode full
```

The factory agent commits and runs targeted tests only; it is explicitly
forbidden from running the full suite during implementation. The workflow
runs the authoritative gate itself: the first attempt runs the adaptive
`affected` gate once (skipping `delta` because the whole branch is new), while
repair rounds run a compact `delta` (previously failing node IDs + directly
mapped/changed tests) followed by the adaptive `affected` gate when the delta
is green. `affected` becomes the full default suite only when the mapping
escalates structurally, so a localized change runs dozens of tests rather than
the whole 3600-test suite. A red gate is not a finished task; the factory
sends the digest back to the agent for repair.

## Global invariants

Some tests guard cross-file registries and are expected to fail when the
registry changes without the matching update:

- `backend/tests/unit/test_admin_settings.py` — every `Settings` field in
  `core/config.py` must be in admin settings `_FIELD_META` or explicitly
  excluded/documented.
- `backend/tests/unit/test_rbac.py` — the seeded permission catalog and its
  count must match `services/rbac.py`.
- Repository contract tests in `backend/tests/contracts/` — file and Postgres
  backends must satisfy the same protocols.

When you add a setting, permission, repository or migration, update the
corresponding invariant in the same change. Do not delete or weaken the
assertions to make the gate pass.

## CI and the factory

`.github/workflows/test.yml` calls the same `verify.py` modes
(`--component backend/frontend`), with a Postgres service and Alembic
migrations applied. `.github/workflows/factory.yml` provides the same
Postgres service and runs `factory/loop.py`, which:

1. installs the pinned CodeGraph CLI plus TypeScript/basedpyright language
   servers (`typescript@6.0.3`, `typescript-language-server@6.1.0`,
   `basedpyright@1.40.3`) for accurate symbol resolution, builds the
   `.codegraph/` index on the branch (and syncs it before every agent attempt) and exposes
   CodeGraph via project `opencode.json` (`mcp.servers.codegraph`,
   `codemode: false`, tools exposed as `codegraph_codegraph_explore` /
   `codegraph_codegraph_node`), loaded by `check_codegraph_mcp.py` and
   verified by an OpenCode warmup; `.opencode/plugins/codegraph-guard.ts`
   removes `read`/`glob`/`grep` and blocks raw shell reads of code files; the
   agent must use CodeGraph before raw search;
2. runs the agent (`implement`, `continue` after `needs-info` or after an
   interrupted attempt, `conflict` resolution, or `repair`) while streaming
   agent text and tool activity to the Actions log;
3. commits any leftovers locally after every attempt (never pushes from the
   agent job); if the agent fails or times out, partial work is saved as a
   `Factory-State: wip` commit. A separate read-only upload step stores the
   bundle, `result.json`, PR body, acceptance, needs-info, verification and logs
   as an artifact (always, including failures); issue comments are filtered to
   `OWNER`/`MEMBER`/`COLLABORATOR` or `github-actions` authors before entering
   the prompt;
4. a fresh-runner `publish` job checks out `main`, runs only main scripts, treats
   the artifact as untrusted (verify bundle/ref/ancestor, reject denylist paths
   using `git diff --no-renames -z` so renames and non-ASCII paths are checked,
   rebuild issue text from GitHub, bound and neutralize agent closing keywords,
   re-run plan/acceptance), merges base if needed, pushes, and opens the PR or
   posts questions/failure labels;
5. on the first attempt runs the adaptive `affected` gate once (full default
   suites only when the mapping escalates structurally); on repair rounds runs
   the compact `delta` gate (previously failing node ids + directly mapped
   tests from the last diff), then the adaptive `affected` gate when the delta
   is green; this gate is only a repair signal, the authoritative verification
   is the PR CI;
6. on failure feeds a bounded digest back to the agent in the same OpenCode
   session, up to `MAX_REPAIR_ATTEMPTS` (default 2) repair rounds.

Agent attempt timeouts are configurable: `FACTORY_INITIAL_TIMEOUT_SECONDS`
(workflow default 2700 s) and `FACTORY_REPAIR_TIMEOUT_SECONDS` (default 1200 s),
propagated to batch children; the CLI flags `--initial-timeout` and
`--repair-timeout` override them.

The branch is durable state: failures never delete it. Re-applying the
`factory` label or running the workflow with the issue number resumes from
the existing branch; if the gate is already green it opens the PR without
another agent call, unless the last non-merge commit carries
`Factory-State: wip` (interrupted attempt): in that case the agent is called
with `continue` to finish the partial work. If that branch also conflicts with
base, the `conflict` agent resolves the merge first and `continue` still runs
before a green result. `needs-info` pauses the run and
the same resume path continues after you answer. Use `workflow_dispatch` with `restart: true` to
discard the branch and start from `main`; use a human merge to resolve
`main` conflicts if the agent cannot.

Before the loop or batch step starts, the workflow pre-merges
`origin/<base>` into a resumed branch that is behind, so the run executes the
orchestrator scripts (`factory/loop.py`, `factory/batch.py`, `verify.py`, …)
from the latest base instead of the stale copy in an old branch. If the
pre-merge conflicts it is aborted and the normal conflict path takes over.

Opening the PR is idempotent: the open-PR step first reuses an open pull
request already present for the branch (for example from a previous attempt),
and otherwise runs `gh pr create` with up to three attempts (15 s then 30 s
backoff), re-checking for an open PR after each failure. Transient GitHub API
or GraphQL errors therefore do not fail an otherwise green run; if every
attempt still fails, re-applying `factory` resumes gate-first and reopens the
PR without another agent call.

Single issues follow the same `plan` → reusable `child` (`agent` + `publish`)
path as a batch of one; a single issue still opens one PR from `factory/issue-N`.
Shared dependency/CLI setup is in `.github/actions/factory-setup`; model,
timeouts and limits are in `backend/scripts/factory/config.json`; prompts are in
`backend/scripts/factory/prompts/*.md`; the code lives in `backend/scripts/factory/`.

### Batch mode (issue with sub-issues)

The `factory` label has one meaning: on an issue **without** sub-issues it
implements that issue; on an issue **with** GitHub sub-issues it runs batch
mode and treats the issue as a spec/container (the parent is never
implemented directly).

- The epic branch is `factory/epic-<N>`. Descendants are discovered
  recursively from native sub-issues and processed **one at a time** in
  blocker-respecting order (`blocked_by`). A child is done when its issue is
  closed or its integration commit (trailer `Factory-Issue: #<child>`) is on
  the epic branch.
- Each child reuses the normal factory loop (`factory/loop.py`) with the epic
  branch as base: agent, delta/affected gate, repair rounds, `needs-info`,
  conflict resolution. Its green commits are integrated into the epic branch
  automatically (no PR per child); the next child starts on top of them, so
  siblings do not conflict. Child branches are siblings of the epic branch:
  `factory/epic-<N>-issue-<M>` (git cannot store both
  `refs/heads/factory/epic-<N>` and `refs/heads/factory/epic-<N>/issue-<M>`)
  and are deleted after integration. A child whose last non-merge commit
  carries `Factory-State: wip` is not integrated into the epic branch.
- The batch workflow is split into `plan` (publishes the map and emits the
  ordered `tickets` list); `child`, a GitHub job matrix
  (`factory (148)`, `factory (149)`, …) with `max-parallel: 1`,
  `fail-fast: false`, calling the reusable `factory-child.yml` — children run
  sequentially while staying one visible job each, and a lightweight
  `--decide-child N` check skips a child before installing anything unless N
  is the next planned action. `factory-child.yml` runs a read-only `agent` job
  plus a `publish` job from main that integrates the child into the epic with
  `Factory-Issue: #N` (or pauses the parent on needs-info/failure). `finalize`
  is a read-only job that runs the final full gate on the epic branch; on an
  incomplete plan it writes status `paused` and exits 0, skipping `review` and
  `finalize_publish`, while `publish --kind epic` is a no-op for `paused` (no
  `factory-failed`, no comment). Otherwise `finalize_publish` opens the single
  PR from main.
- `needs-info`, child failure, external open blockers or the run time cap
  (`FACTORY_BATCH_MAX_MINUTES`, default 300) pause the batch with a comment
  on the spec; re-applying `factory` resumes from the epic branch and the
  paused child. The parent is state, not labels: no per-child labels are
  maintained beyond the child's own `needs-info`/`factory-failed`.
- At the start of every batch run, before the first child, the plan is
  published: a Markdown table of descendants with state (`closed` /
  `integrated` / `ready` / `resume` / `waiting`), blocker states and the
  projected order (paused children first, then ready children in sub-issue
  order), plus any waiting external blockers or dependency cycle. It is
  printed to the job log, appended to the GitHub step summary of the run and
  posted as a comment on the spec issue.
- When all descendants are done, the final `full` gate runs once on the epic
  branch and the workflow opens a single PR closing the spec and all
  descendants; normal branch cleanup applies after merge.

### Factory observability, review and quality signals

- `result.json` records `status`, setup/agent/gate durations, repair count and
  attempts, and OpenCode `tokens`/`cost_usd` only when the CLI exposes them in
  `step_finish` events (otherwise `null`, never estimated). `publish` appends a
  metrics table to `GITHUB_STEP_SUMMARY`.
- A deterministic, non-blocking check reports removed assertions, new
  `skip`/`xfail` markers and deleted test files in the PR body (signal only).
- The PR body labels the agent verification as
  `Verification (agent job, non verificata da publish)` and states that the
  authoritative check is the PR CI.
- Green runs get a read-only review in a fresh job (`factory-review.md` agent
  profile derived from `authglow-review.md`, issue + diff inputs, no write
  token); `publish` attaches its report to the PR body.
- CodeGraph can be disabled with the repository variable
  `FACTORY_CODEGRAPH_ENABLED=false` (preflight/index, warmup, sync, guard plugin
  and affected-test union). Do not remove CodeGraph: use the variable to compare
  runs with and without it first.

### Factory GitHub App token

The final PR must be opened by a GitHub App rather than the workflow's
`GITHUB_TOKEN`: pull requests created with `GITHUB_TOKEN` trigger
`action_required` workflow runs that wait for manual approval. The workflow
uses `actions/create-github-app-token` when the repository variable
`FACTORY_APP_CLIENT_ID` is set, requesting `contents: read`,
`issues: write` and `pull-requests: write` for the `AuthGlow Software Factory`
App installation on this repository; the private key is stored in the
`FACTORY_APP_PRIVATE_KEY` secret. The branch push still uses the checkout
`GITHUB_TOKEN` (so the `push` workflow is not duplicated) and the App token
is used only for PR/issue operations in the open-PR step. If the variable is
missing, the step falls back to `github.token` and the PR checks require
manual approval. Rotate the App private key in GitHub App settings and update
the secret if it is ever exposed.

### Factory credential isolation

The orchestrator and the agent run with separate environments:

- `factory/loop.py` spawns OpenCode (main attempts and CodeGraph warmup) with an explicit
  allowlist (`build_agent_env`): basic OS/PATH/TMP/XDG variables, `OPENCODE_API_KEY`, and
  names listed in `FACTORY_AGENT_ENV_ALLOWLIST` (for example
  `AUTHGLOW_TEST_DATABASE_URL`). GitHub/App/OIDC tokens, `FACTORY_GIT_TOKEN` and
  `GIT_CONFIG_*` are never inherited by the agent.
- `actions/checkout` uses `persist-credentials: false`; remote git operations get a
  non-persistent auth header from `FACTORY_GIT_TOKEN` (`git_auth_env`, passed via
  `GIT_CONFIG_*` in the git subprocess environment), never written to `.git/config`.
- Steps receive tokens only when needed: `GH_TOKEN` for `gh` CLI steps,
  `FACTORY_GIT_TOKEN` for remote git operations, and `OPENCODE_API_KEY` from the OpenCode
  sign-in step output only for the loop/batch steps. Verification and other helper
  subprocesses use `build_command_env` (no GitHub tokens or runtime auth key).
- `backend/tests/unit/test_factory_credentials.py` covers the allowlist, warmup env, git
  auth env, workflow token scoping/checkout setting, and a fake agent that probes shell,
  Python, curl and `.git/config` for leaked credentials.

Limit: this is application-level credential isolation for the normal unattended factory
flow. It does not protect a runner from a deliberately malicious same-user agent (for
example, inspecting parent process internals); that would require stronger sandboxing or
user separation.

### Protected gate scripts

The denylist lives in one file (`backend/scripts/factory/policy.py`). The factory
refuses to run the gate on, and the publish job refuses to push, a branch that modifies:

- `backend/scripts/verify.py`, `affected_tests.py`, `check_docs.py`,
  `factory_result_check.py`, `factory/**`, `codegraph_warmup.py`, `export_factory_kit.py`
- `.github/**`, `.opencode/**`, `opencode.json`

Changes to the gate or factory itself go through normal human review on `main` first.
Denylist diffs use `git diff --no-renames -z`, so renames cannot hide a protected
path and non-ASCII paths are matched without git quoting.

Note on CI triggers: `test.yml` only runs for paths matching `backend/**`, `frontend/**`,
`Dockerfile`, `.dockerignore`, `app.json` and `.github/workflows/test.yml`. A PR that
changes only documentation, `.github/workflows/factory*.yml`, `.opencode/**` or
`opencode.json` does not trigger the Test Suite workflow; the factory gate inside the agent
job is only a repair signal and the publish job treats it as untrusted.

## Adding a new test lane

Update the manifest in `backend/scripts/verify.py` and the mapping tests in
`backend/tests/unit/test_affected_tests.py` / `test_verify_script.py`; every
directory under `backend/tests/` must stay classified by the meta-test.
