# Software Factory Blueprint

> Paste this document into a coding agent working in the target repository. The agent runs
> Phase 0 discovery, fills the project configuration, then implements the factory in phases.
> Self-contained. Paths like `scripts/verify.py`, `src/`, `tests/` are suggested conventions;
> map them to the target repo in Phase 0. Do not copy another project's mappings blindly.

## 0. How to use this document

**Human**

1. Paste this file into an agent session in the repo (prefer a wrapper: "Read the blueprint
   fully; execute Phase 0 and show the filled configuration and human-only prerequisites;
   then implement phases in order, running targeted checks after each phase"). If you
   received the portable bundle ([`README.md`](README.md), this blueprint and
   `reference/`), start from the bundle README: `reference/` ships the working AuthGlow
   implementation to read and adapt, not a drop-in template.
2. Complete the human-only prerequisites in §2.1 before the first real run.
3. Run the proof matrix (§5) before calling the factory operational.

**Agent**

- Read everything first. Start with Phase 0 (§4) and write the repo-specific config in one
  place. Implement phases in order; do not start the loop before the gate is trustworthy.
- Hard rules: never fake a green gate; never weaken tests; never commit secrets (generate
  test credentials at runtime); never force-push the default branch; follow existing repo
  conventions; keep changes focused.
- The factory's protected-gate-script rule applies to **factory branches**, not to the
  human-reviewed bootstrap change set.

## 1. What the factory does

Issue → durable branch → unattended agent → shared verification gate → bounded repair →
green PR → human merge. An issue with GitHub **sub-issues** is a batch spec: children run
one at a time on one epic branch and produce one final PR.

Terminal states: **green PR**; **needs-info** (comment questions, label, keep branch,
no PR); **failed** (label `factory-failed`, comment failure summary, keep branch if pushed);
**batch paused** (needs-info/failure/external blocker/time cap; resume by re-applying label).

```mermaid
flowchart LR
    ISS["Issue labeled factory"] --> GUARD["guard job<br/>actor, mode, branch, PR, blockers"]
    GUARD -->|no sub-issues| LOOP["orchestrator"]
    GUARD -->|sub-issues| BATCH["batch scheduler"] -->|child loop| LOOP
    LOOP --> AGENT["agent runtime<br/>unattended profile"]
    AGENT --> CG["CodeGraph index + MCP"]
    GUARD -.-> GUARDP["codegraph guard plugin<br/>no raw code reads"]
    GUARDP -.-> AGENT
    LOOP --> GATE["verify.py<br/>full / affected / delta"]
    LOOP -->|commit + push| BR["factory branch<br/>durable state"]
    LOOP -->|green| PR["PR via GitHub App token"]
    PR --> CI["normal PR checks"]
    PR --> HUMAN["human review + merge"]
    LOOP -->|needs-info / fail| SIG["issue comment + labels"]
```

Rules (each expanded in §2):

1. Branch is state. Never delete on failure; sync with base before every push; resume before
   re-running the agent.
2. One gate for CI, manual runs, and factory. Adaptive `affected` by default; `delta` for
   repairs; `full` only for structural escalation or batch completion.
3. Bounded repair: max 2 automatic rounds; stop on no progress; agent runs targeted tests
   only, never full suite/E2E.
4. One trigger label `factory`; mode derives from sub-issues. Human merges only.
5. CodeGraph is mandatory for code reads/searches; enforce with guard plugin, preflight,
   warmup, sync, and affected-test union.
6. PRs open via GitHub App token (normal CI starts automatically); push keeps checkout token.
7. Gate scripts are protected from factory branches. Pause instead of guessing (`needs-info`).
8. Unattended agent: no push, no `gh`, no web, no questions; sanitized environment.

## 2. Contracts

### 2.1 Issues, labels, trigger guard, human setup

**Labels**

| Label | Applied by | Meaning / cleared by |
|---|---|---|
| `factory` | human | Trigger + resume. Cleared by workflow on pause; guard clears failure/info labels at retry |
| `needs-info` | workflow/batch | Waiting for answer in issue comments; cleared on retry |
| `factory-failed` | workflow/batch | Last run failed; cleared on retry |

**Trigger guard** (runs without checkout; set `GH_REPO: ${{ github.repository }}` and
`GH_TOKEN` on the job/step, otherwise `gh` cannot resolve the repo):

1. Event: `issues.labeled` with `factory`, or `workflow_dispatch` (`issue_number`, `restart`).
2. Actor role must be `admin` or `write`. Issue number must be numeric.
3. Mode: `batch` if `sub_issues_summary.total > 0`, branch `factory/epic-<N>`; else `single`,
   branch `factory/issue-<N>`.
4. Existing open PR for branch → comment, skip. Closed/merged old PR for branch still
   existing → comment "use dispatch restart=true", skip.
5. `restart: true` → delete remote factory branch, start fresh from base.
6. Open native blockers (`issue_dependencies_summary.blocked_by > 0`) → comment, skip.
7. Clear `factory-failed`/`needs-info`. `needs_info_resume = single && had needs-info &&
   branch exists` (read before clearing). Outputs: `skip`, `branch_exists`,
   `needs_info_resume`, `mode`, `branch`.
8. Concurrency: `group: factory-issue-<N>`, `cancel-in-progress: false`.

**Issue spec**: clear problem/scope, `## Acceptance criteria` with Markdown checkboxes,
optional `Plan item: <ID>` (`[A-Z][A-Z0-9]+-\d+`). Template: Appendix A.

**Human-only prerequisites**:

- [ ] GitHub App: Contents read, Issues write, Pull requests write; webhooks off; installed on
      this repo only. Store client ID in repository variable `FACTORY_APP_CLIENT_ID`, private
      key in secret `FACTORY_APP_PRIVATE_KEY`.
- [ ] Labels `factory`, `needs-info`, `factory-failed`.
- [ ] Agent runtime auth: prefer OpenCode GitHub OIDC (`id-token: write`, no static secret);
      otherwise provider API-key secret. Never commit credentials.
- [ ] Branch protection on default branch: PR review required, no direct factory pushes,
      human merge only; PR checks from App-created PRs must not require manual approval.
- [ ] Dedicated test DB/service credentials for the factory job (never production), or
      explicit note that DB tests are not present.

### 2.2 Branch, state, git, observability

| Branch | Base |
|---|---|
| `factory/issue-<N>` | default branch |
| `factory/epic-<N>` | default branch |
| `factory/epic-<N>-issue-<M>` (child) | epic branch |

Git invariants:

- The `agent` job commits after every attempt locally (auto-commit agent leftovers
  `chore(factory): ... issue #N (attempt K)`; no commits ahead = failure) and never pushes.
  Configure git identity (`user.name`/`user.email`) before any automatic commit/merge.
- The `agent` job uploads an artifact (always, including failures/timeouts) with a git bundle
  of `origin/<base>..HEAD`, `result.json` (`green` | `needs-info` | `failed` | `wip` | `paused`),
  `pr-body.md`, `acceptance.md`, `needs-info.md`, verification summary and logs. Its agent
  step timeout is lower than the job timeout so upload still runs. Push now happens once at
  the end of the job in `publish`, not after every attempt.
- A separate `publish` job on a fresh runner checks out main and runs only main scripts; it
  treats the artifact as untrusted input: `git bundle verify`, only the expected ref, the
  remote branch must be an ancestor of the new HEAD, reject denylisted diffs (computed with
  `git diff --no-renames -z` so renames and non-ASCII paths are both checked), rebuild issue
  text from GitHub (never from the artifact), bound text lengths, neutralize
  `Closes/Fixes/Resolves #N` written by the agent, and re-run plan/acceptance with the main
  copy of `factory_result_check.py`. Only then it merges base if needed, pushes, and opens
  the PR / posts questions / marks failure according to `status`. No job that executes
  agent-written code has a write token.
- The agent job's model key (`OPENCODE_API_KEY`) remains a residual limit: the agent job
  has no GitHub write token, but the model credential is necessary for the agent to run.
- The gate inside the `agent` job is only a repair signal (the agent could tamper with it).
  The authoritative verification is the PR CI. With the current `test.yml` `paths` filters,
  changes limited to docs (`*.md` outside backend/frontend and other `.github` files),
  `.github/workflows/factory*.yml`, `.opencode/**` or `opencode.json` do not trigger CI.
- **WIP on agent failure** (timeout, error, non-zero exit): abort any merge in progress,
  commit dirty leftovers (or an empty commit when the agent already committed) with trailer
  `Factory-State: wip`, and push only when no protected path is touched. An error while
  saving WIP never hides the original agent failure. Work is not lost when the agent dies.
- **Resume with WIP**: when the last non-merge commit ahead of base carries
  `Factory-State: wip`, skip the gate-first shortcut and run the `continue` prompt so the
  agent completes the interrupted work. If the branch also conflicts with base, the
  `conflict` resolution runs first and the `continue` prompt still runs before a green
  result. A batch child with a WIP commit is never integrated into the epic branch.
- **No persisted credentials**: checkout uses `persist-credentials: false`. Remote git
  operations receive a non-persistent auth header from `FACTORY_GIT_TOKEN` via `GIT_CONFIG_*`
  in the git subprocess environment (never in `.git/config` or argv). Verification, result
  check and CodeGraph helper subprocesses use a sanitized command env without GitHub tokens
  or the agent runtime key.
- Resume with commits ahead (no WIP trailer): run result check + `affected` gate first; if
  green, open PR with no agent call; if red, repair loop.
- **Pre-push sync**: fetch `origin/<base>`; if not ancestor, `merge --no-edit`; on success
  push; on conflict abort merge, best-effort push current branch to preserve work, fail.
  Prevents stale-branch workflow-file push rejection.
- **Conflict at start**: merge base into branch; on conflicts run `conflict` agent prompt;
  abort if markers remain; preserve branch for manual resolution. A WIP branch runs the
  `continue` prompt after conflict resolution before declaring success. The batch scheduler reuses
  the same attempt (`FactoryLoop.resolve_in_progress_conflict`) whenever merging
  `origin/<base>` into the epic branch conflicts.
- **Protected paths/denylist** live in one file on main (`scripts/factory/policy.py`):
  `backend/scripts/{verify,affected_tests,check_docs,factory_result_check,codegraph_warmup,export_factory_kit}.py`,
  `backend/scripts/factory/**`, `.github/**`, `.opencode/**`, `opencode.json`. The loop refuses protected changes locally
  and the `publish` job rejects any bundle whose diff to base touches the denylist; merge
  denylist changes to base via human review before running the factory again.
- **Restart** deletes only the factory branch and starts from base; batch child branches are
  deleted only after integration into epic with trailer.
- **State files** live in a per-run directory (e.g. `/tmp/factory`), ephemeral; remote branch
  is durable. See Appendix E.

**Metrics, review, test-diff signals and CodeGraph toggle**

- `result.json` records `status` (outcome), `setup_seconds`, `agent_seconds`, `gate_seconds`,
  `repairs`, `attempts`, and `tokens`/`cost_usd` only if OpenCode emits usage in
  `step_finish` events (`part.tokens`/`part.cost`); otherwise those fields are `null` and
  no values are estimated. `publish` renders these metrics to `GITHUB_STEP_SUMMARY`.
- The PR body includes a deterministic, non-blocking test-diff report (removed assertion
  lines, new `skip`/`xfail` markers, deleted test files).
- Green runs trigger a read-only review job on a fresh runner: the `factory-review` agent
  (derived from `authglow-review.md`, no edit/shell/question capability) receives the
  rebuilt issue and the branch diff and writes a Markdown report that `publish` attaches
  to the PR body.
- CodeGraph can be disabled by setting repository variable
  `FACTORY_CODEGRAPH_ENABLED=false`: composite setup skips CodeGraph install/index/MCP
  preflight, the loop skips context/warmup/sync (and uses no-CodeGraph prompts), the guard
  plugin becomes a no-op, and the affected-test CodeGraph union returns empty. Keep
  CodeGraph installed; use the variable to compare runs with and without it first.

**Observability**

- Stream agent stdout JSONL live to Actions log: `[agent] text` lines, `[tool] name: detail`
  (detail from tool input: command/filePath/path/pattern/query/..., truncated), `[error]`
  lines; write raw `events.jsonl` + `opencode.log` per attempt.
- Session ID: look for `sessionID` / `session_id` / `sessionId` anywhere in events. Summary:
  text events after the last `tool_use`, else last text; fallback placeholder; errors from
  `type=error`.
- Artifacts: upload attempts directory (`attempts/`, retention e.g. 7 days). Keep gate
  summary/digest/history files for PR/failure comments (Appendix E).
- Failure comment (`failure() && !cancelled()`): add `factory-failed`, run link, first ~2.5k
  chars of `failure-summary.md`; branch-preserved message only if remote ref actually exists
  (API check), else say no commit was saved.
- Guard skip: comment reason, no expensive job.

### 2.3 Agent contract

**Permissions**: edit allow; shell allow; `git push*` deny; `gh *` deny; web fetch/search
deny; interactive question deny; subagent allow. Agent works only on checked-out branch.

**Agent spawn (credential isolation)**: spawn the agent (main attempts and CodeGraph warmup)
with an explicit allowlist environment via `Popen(env=...)`/`subprocess.run(env=...)`, never
`os.environ.copy()`. Allowed: OS essentials (`PATH`, `HOME`/`USERPROFILE`, `TEMP`/`TMP`, XDG
dirs, SSL cert paths), runtime auth (e.g. `OPENCODE_API_KEY`), and names listed in
`FACTORY_AGENT_ENV_ALLOWLIST` (e.g. test DB URL). Reject forbidden names even if listed:
`GH_*`, `GITHUB_*`, `ACTIONS_*`, `FACTORY_*`, `GIT_CONFIG*`, `GIT_ASKPASS`, and names
containing `TOKEN`/`SECRET`/`PASSWORD`/`PRIVATE_KEY`/`API_KEY`/`CREDENTIAL` (except the
explicit runtime auth key). Helper subprocesses (`build_command_env`) get neither GitHub
tokens nor runtime auth. Tests spawn a probe agent that inspects shell/Python/curl env and
`.git/config`, and must prove credentials are unusable (e.g. 401 from a token-protected local
server). Limit: application-level isolation for the normal flow, not a sandbox against a
deliberately malicious same-user agent. The model credential remains in the `agent` job;
all GitHub write credentials live only in the separate `publish` job, which runs main
scripts only and never executes branch code. Command shape:
`<agent> run --standalone --auto --agent <profile> --model <model> --format json
[--session <id> | --archived] [--file issue.md] [--file digest] <prompt>`.
Use `--standalone` (ignore user/global config), `--archived` when no session exists,
`--session` to continue the warmup/repair session.

**Prompt inputs (comment filtering)**: issue comments reach the prompt only when
`authorAssociation` is `OWNER`, `MEMBER`, or `COLLABORATOR`; comments authored by
`github-actions` (the workflow's `needs-info` questions) are also allowed in `issue.md`.
`issue-spec.md` applies the same rule but keeps excluding `github-actions`.

**Prompt kinds**

| Kind | When | Key instruction |
|---|---|---|
| `implement` | Fresh branch | Implement issue; attach issue file; optional preloaded CodeGraph context |
| `continue` | Needs-info answered or WIP resume | Use issue comments as answers, and/or complete partial work after an interrupted attempt; continue from existing commits |
| `conflict` | Base merge conflicts | Resolve all conflicts preserving both sides; remove markers; commit merge |
| `repair` | Gate red, rounds left | Read attached digest; fix root cause; do not weaken tests; targeted tests only |

Common prompt clauses: unattended/no questions; CodeGraph mandatory with exact tool names
(native read/glob/grep removed, shell code reads blocked; shell still for git/tests/lint/
build/docs/config); targeted tests only, never full suite or E2E unless the issue changes an
E2E spec; do not modify protected scripts; never push/open PRs/switch branches; commit;
update plan/acceptance; write PR body; write needs-info and stop when blocked.

**Test discipline** (put in profile + repo testing doc):

- Never run bare repo-wide test suites or Playwright during implementation. Plans and
  subagents must name exact test files or the affected selector (`affected_tests --run`,
  `vitest related --run <files>`). Full suite only through the gate when structurally needed.
- Never edit global test setup/conftest to isolate a feature. Inject test settings explicitly
  (avoid cached/global settings), keep hashing rounds low, generate test keys/passwords at
  runtime (`secrets.token_urlsafe`), reuse fixtures.
- Separate touched-file failures (must fix) from pre-existing failures (report, do not hide).
- Document project pitfalls in the repo testing/agent docs: real request objects in handler
  tests, async test mode, assert structure not wall time (≥3× margin if unavoidable),
  patching settings where imported, no piping pytest output through tail/Select-String on
  Windows/PowerShell, `affected_tests --run` reads working tree while `--base` reads commits.

**Outputs and result check** (enforced before tests; failure enters repair):

| File | Rule |
|---|---|
| `needs-info.md` | Non-empty questions → pause; no speculative commit; existing commits pushed |
| `acceptance.md` | Exact same count/order/text (whitespace normalized) as issue criteria, all `- [x]`; never committed |
| Plan update | If `Plan item: <ID>`, a changed active plan file contains that ID marked `[x]`; tick, add Done note with tests actually run, record decisions, reference commit when practical |
| `pr-body.md` | Must contain `## Summary`, `## Evidence`, `## Merge Danger`; never committed; bounded |

`needs-info` flow: agent writes questions and returns without changes; orchestrator pushes
existing commits and returns success with file present; workflow comments questions, removes
`factory`, adds `needs-info`, skips PR/App token; answer + re-apply runs `continue`.

### 2.4 Verification gate

One entrypoint (`verify.py`) used by CI, manual runs, factory. Do not recreate test selection
in prompts/shell.

| Mode | Selection | Used by |
|---|---|---|
| `full` | CI-equivalent authoritative checks (backend suites, migrations dry-run, frontend typecheck/lint/build/full Vitest, docs drift) | CI, batch final, manual final |
| `affected` | Changed files vs base → adaptive mapping; structural escalation only on global triggers; optional CodeGraph union | Factory initial/resume/conflict, after green delta |
| `delta` | Compact repair lane: changed files `from..to` direct mapping + prior failed node IDs; no structural/integration expansion | Factory repair rounds only |

CLI: `verify.py --mode full|affected|delta [--base REF] [--from REF --to REF]
[--component all|backend|frontend|docs] [--coverage] [--failed-nodes FILE]
[--failed-nodes-out FILE] [--digest-out FILE] [--summary-out FILE] [--log-dir DIR]`.
`delta` requires `--from`/`--to`; `affected` defaults to working tree, else branch diff.
Standard library preferred so CI can plan before installs.

```mermaid
flowchart TD
    F["Changed files + mode"] --> M{"mode = full?"}
    M -->|yes| ALL["Run all configured checks"]
    M -->|no| R["For each changed backend path:<br/>add invariant tests + direct content/name mapping"]
    R --> T{"FULL trigger?<br/>conftest/fixture, dependency pins,<br/>build config, bootstrap"}
    T -->|yes, affected| ALL
    T -->|no| C{"Core runtime module<br/>(not targeted allowlist) or<br/>repo protocol/base trigger?"}
    C -->|yes, affected| UNIT["Whole unit suite + mapped selections"]
    C -->|no| W{"API / middleware / entrypoint?"}
    W -->|yes, affected| IT["Whole integration folder + mapped"]
    W -->|no or delta| SEL["Mapped tests + changed test files"]
    IT --> CG["affected only: union<br/>codegraph affected (add-only, non-fatal)"]
    SEL --> CG
    UNIT --> CG
    CG --> FE["Frontend: typecheck+lint + related Vitest<br/>non-src change or full → full Vitest/build"]
    FE --> MIG["Docs drift if docs/config/API/env changed<br/>Migration SQL dry-run if migrations changed"]
    MIG --> OUT["Run checks → digest, summary, failed nodes, logs"]
    ALL --> OUT
```

Backend mapping (order matters; covered by unit tests + meta-test classifying every test dir):

1. Structural FULL triggers: test fixtures/conftest (including nested), dependency pins/lockfiles,
   build config, keyring/bootstrap.
2. Core runtime modules (not in targeted allowlist) and repository protocol/base triggers
   (protocols, dependency wiring, base/in-memory repositories) → `UNIT` scope (whole unit
   suite + mapped). Small, directly mapped core files stay targeted.
3. Wiring (entrypoint, API, middleware) → in `affected` add whole integration folder; in
   `delta` don't expand (affected runs right after green delta).
4. Direct mapping: changed test file selects itself; test content contains module dotted path
   (incl. package `__init__` and script names); test filename contains module stem; report
   "no direct test match" for unmapped files.
5. Invariants: configured guardian tests always run for guarded files (settings registry,
   permission catalog, repository contracts, etc.).
6. CodeGraph union (opt-in `VERIFY_CODEGRAPH_AFFECTED=1`, affected only, index+CLI present):
   changed non-test source files on stdin to `codegraph affected --path <root> --depth 3
   --stdin --quiet` (~60 s), normalize to test files, keep `tests/**/test_*`, exclude
   conftest/performance/load; non-fatal, add-only.
7. Scope resolution: `FULL` → CI default suites (exclude performance/load); `UNIT` → unit
   folder + selected tests outside; otherwise selected paths. Delta drops nodes already
   covered by selected paths.

Other lanes:

- **Frontend**: any frontend change → typecheck + lint; source files changed → related
  component tests; non-source-only change (or full mode) → full frontend tests; full adds
  production build.
- **Docs drift**: full; affected/delta when docs/API/config/env triggers change.
- **Migrations**: full; affected/delta when migrations change (dry-run SQL).
- **Static analysis** (ruff/mypy/audit): separate advisory CI job; not in factory gate until
  repo is clean.
- **Performance/load**: opt-in manual only. **E2E/Playwright**: dedicated lane; not in loop.
- **CI parity**: CI runs the same gate with component split (`--component backend` with
  `--coverage`, `--component frontend`, docs). CI applies DB migrations to service DB before
  tests; factory relies on migration dry-run + per-test temporary migrated DBs (document if
  different). Backend DB tests read a dedicated test-db env var; if missing they are
  **skipped** locally — treat skip as not-green; supply the service env and ensure DB tests
  actually executed. Never export production-like `DATABASE_URL` globally: set only dedicated
  test env for test processes; migration dry-run gets its own env. CI speedups: PR concurrency
  cancellation, dependency caches, advisory parallel job, container smoke only when
  container/packaging files change (always on main/schedule/dispatch).

Gate outputs: bounded digest (failed check label, command, cwd, exit code, actionable excerpt
= error lines + tail; ~16k total / 3.5k excerpt), failed node IDs (pytest `FAILED`/`ERROR`),
human summary for PR, per-check logs. Gate sequencing: fresh → result check + affected;
repair → result check + delta then affected; resume → result check + affected; batch final →
full once. Protected paths: `verify.py`, `affected_tests.py`, docs check, result check,
`factory/loop.py` (plus batch/guard/profile if desired).

Local commands: `affected_tests.py --run` (working tree) | `--base origin/main` (committed) |
`--files ...`; gate `--mode affected --base origin/main`; full only via gate.

### 2.5 Run loop, repair, observability

```mermaid
sequenceDiagram
    participant O as Orchestrator
    participant A as Agent
    participant G as Git/remote
    participant V as Gate
    O->>O: preload CodeGraph context, assert protected, merge base
    alt conflict
        O->>A: conflict prompt
    else needs-info resume
        O->>A: continue prompt
    else commits ahead
        O->>V: result check + affected (green → PR allowed, no agent)
    else fresh
        O->>A: implement prompt (after optional CodeGraph warmup)
    end
    A->>A: CodeGraph lookups, targeted tests, edits, commit
    O->>O: needs-info? conflict markers? auto-commit leftovers? protected check?
    O->>G: fetch base, merge if needed, push
    O->>V: result check, delta then affected (repair) or affected (initial)
    alt green
        O->>O: write verification history, PR allowed
    else red, repairs left
        V-->>O: digest + failed nodes
        O->>A: repair attempt (same session, max 2)
    else exhausted
        O->>O: failure summary, exit 1
    end
```

- Attempt timeout: initial 2700 s, repair 1200 s (CLI/env configurable; propagated to batch
  children); gate subprocess 2400 s; batch max 300 min; job timeouts: agent job 340 min with
  a 300 min agent step (so artifact upload still runs), publish jobs 30 min, batch `plan`
  15 min, each matrix child agent 120 min (agent step 105 min) plus its publish job 30 min,
  `finalize` gate 120 min. Timeouts raised from 1500/900 because real attempts exceeded old
  limits.
- Lifecycle specifics: issue file always attached, digest on repair; timeout kills process
  and fails; stream events live; parse summary/errors/session; needs-info checked before
  auto-commit; conflict markers checked after conflict attempt (abort/fail if present);
  merge still in progress after auto-commit → abort/fail; no progress in repair (HEAD/
  worktree/acceptance unchanged) → fail to avoid spin loop; agent crash/timeout fails
  without extra repair; protected violation fails before gate; failure writes
  `failure-summary.md`; success writes `verification.md` with attempt history + final check
  lines; needs-info returns success with file present (workflow suppresses PR).
- Batch children inherit max repairs/timeouts; each child runs in its own job/runner and
  performs its own CodeGraph warmup; the `--decide-child N` guard runs before any install and
  skips the job when N is not the next planned action.

Troubleshooting essentials:

| Symptom | Cause / fix |
|---|---|
| PR checks `action_required` | PR opened with `GITHUB_TOKEN`; configure App token |
| PR open fails (transient GraphQL error) | Step reuses an open PR and retries `gh pr create` 3× with backoff; if all fail the branch is green — re-apply `factory` to resume gate-first and reopen |
| Push rejected (workflow perms/stale) | Base advanced; pre-push sync/merge missing |
| Guard skips | Open PR / closed-PR branch needs `restart` / blockers / insufficient role |
| Protected scripts error | Branch changed gate; merge gate change to base via human PR |
| Result check failure | Missing/incorrect/unchecked acceptance, plan not ticked; repair from digest |
| CodeGraph preflight/warmup fail | Index/config/tool-name mismatch; see §2.6 |
| Repair stops no-progress | Agent produced no diff; inspect attempts artifact; retry/restart |
| Agent timeout | Split issue/sub-issues or raise bounded timeout; branch preserved |
| DB tests silently skipped | Dedicated test DB env missing; set service env; verify tests ran |
| Needs-info not resuming | Re-apply `factory`; branch must exist; guard clears label |
| Batch waits/cycle/child fail | Close external blocker/fix cycle/answer child; re-apply to spec |
| Secrets found by scanner | Replace literal, rewrite branch history, force-with-lease (§2.8) |

### 2.6 CodeGraph enforcement

```mermaid
flowchart LR
    A["Install pinned CodeGraph + language servers<br/>codegraph init -y"] --> B["Preflight: index, status, MCP tools/list,<br/>effective runtime config"]
    B -->|fail| X["Stop before agent"]
    B -->|ok| C["Warmup session: agent must call<br/>codegraph_codegraph_node; reuse session"]
    C -->|fail 3×| X
    C -->|ok| D["Before each attempt: codegraph sync"]
    D --> E["Guard plugin: remove read/glob/grep,<br/>prepend rule, block shell code reads"]
    E --> F["Agent uses direct MCP tools"]
    F --> G["Gate affected: union codegraph affected<br/>add-only, non-fatal"]
    G --> H["Fallback if MCP misses: CLI explore/node<br/>no pipes"]
```

- **Config** (Appendix H): expose direct MCP tools (`codemode: false`, protocol legacy,
  env `CODEGRAPH_MCP_TOOLS=explore,node`, command `codegraph serve --mcp`). Effective names
  are namespaced: `codegraph_codegraph_explore`, `codegraph_codegraph_node` (server name +
  server-side tool name). If a runtime uses code-mode, path is
  `tools["codegraph"].codegraph_explore`; bare names fail. Pick one mode, verify effective
  config, use the same exact names everywhere (preflight, warmup, profile, guard, prompts).
- **Install** (pinned): OpenCode CLI 2.6.7, CodeGraph 1.6.2, TypeScript 6.0.3,
  typescript-language-server 6.1.0, basedpyright 1.40.3 (adapt stack); `codegraph init -y`;
  print all versions. Language servers improve cross-language resolution; ensure bin on PATH.
- **Preflight** (fail-fast `::error::`): `.codegraph/` exists; `codegraph status` (60 s);
  JSON-RPC `initialize` → `notifications/initialized` → `tools/list` on `codegraph serve
  --mcp` with tools env (30 s), require valid JSON-RPC and `codegraph_explore`/
  `codegraph_node`; inspect runtime effective config (OpenCode:
  `opencode --standalone debug config`, 60 s) requiring `info.mcp.servers.codegraph`,
  `codemode:false`, tools env.
- **Warmup**: first attempt only; candidate files list (service/app/entrypoint); prompt exact
  `codegraph_codegraph_node` on one file, answer only OK; accept events type `tool_use`/
  `tool`, tool from `part.tool`/`event.tool` containing codegraph, status absent/completed,
  capture sessionID; 3 retries with delay; failure fatal; reuse session ID.
- **Index lifecycle**: build after checkout; `codegraph sync <root>` before every agent
  attempt (180 s, non-fatal warn); never commit `.codegraph/`. Preload issue-title context
  with `codegraph explore "<title>"` (90 s, truncate ~12k chars, non-fatal) into initial
  prompt.
- **Guard plugin** (Appendix H): context hook deletes `read`/`glob`/`grep` + prepends rule;
  shell hook splits on `&&||;|` and blocks raw read/search commands (`cat sed head tail awk
  nl less more grep rg egrep fgrep`) when code extension or configured code path prefix is
  referenced. Allow docs `.md` and config `.json/.yml/.yaml`; allow write redirects
  (`cat >`/heredoc); allow git/tests/lint/build/output; skip shell guard when
  `.git/MERGE_HEAD` exists (conflict resolution). Replace blocked command with clear error.
- **Affected union**: §2.4 step 6; add-only, non-fatal, heuristic mapper authoritative.
- **Agent tool rules**: explore first, then node to read before edit; MCP no match → CLI
  fallback without pipes; raw search only for unindexed content. **No Serena** (overlaps,
  conflicts, worse factory runs). No second code-intelligence path.
- CodeGraph failure modes: tool unavailable → naming/config mismatch; preflight missing
  tools/config → env/install/schema; warmup fails → agent didn't call or wrong name/session;
  stale symbols → sync missing; guard blocks too much → exceptions; affected empty/error →
  non-fatal, check CLI/path filter; poor resolution → language servers missing.
- Unit-test: config exposes direct tools; guard plugin blocks raw reads; warmup event
  extraction; affected parser/filter.

### 2.7 Batch / epic mode

Workflow jobs for a batch spec — sequential but one visible GitHub job per child
(matrix jobs are expanded lazily by GitHub with `max-parallel: 1`, so only the active slot
exists until it finishes):

```mermaid
flowchart LR
    G["guard"] --> P["plan job<br/>--plan: map + step summary + tickets"]
    P --> M["child matrix (max-parallel 1, fail-fast false)<br/>factory (148) → factory (149) → ..."]
    M --> F["finalize job (read-only)<br/>--finish-gate: plan done? final full gate"]
    F --> FP["finalize_publish job<br/>publish script from main: one PR or failure"]
    P -.->|blocked: wait / cycle / empty| X["no child, no finalize"]
    M -.->|child paused or failed| F2["finalize gate reports: incomplete, no PR"]
```

Scheduler logic (shared by `plan`, `--decide-child`, `--child` and `finalize`):

```mermaid
flowchart TD
    A["Label factory on issue with sub-issues"] --> B["Recursively fetch sub-issues + blocked_by"]
    B --> C{"Descendants?"}
    C -->|no| P0["Pause: nothing to integrate"]
    C -->|yes| D["Merge latest base into epic; publish epic branch"]
    D --> E["Integrated = trailers Factory-Issue: #child on epic; done = closed or integrated"]
    E --> F{"Cycle?"}
    F -->|yes| FAIL["Fail with cycle nodes"]
    F -->|no| G{"All done?"}
    G -->|yes| H["Run full gate once"]
    H -->|pass| I["Write closes lines + verification + summary; one PR closes spec + all"]
    H -->|fail| J["Fail/pause with digest; no PR"]
    G -->|no| K{"Resumable child<br/>(remote child branch or pause label)<br/>with blockers satisfied?"}
    K -->|yes| R["Resume child (needs-info if label)"]
    K -->|no| L{"Ready child?"}
    L -->|yes| N["Start first ready child"]
    L -->|no| O["Pause: waiting external blockers"]
    R --> Q["Child loop on factory/epic-N-issue-M<br/>(same orchestrator, base = epic)"]
    N --> Q
    Q -->|ok| U["Merge --no-ff into epic with<br/>Factory-Issue: #child trailer; push epic;<br/>delete child branch; continue"]
    Q -->|needs-info| P1["Comment on child + label; pause parent with needs-info"]
    Q -->|failed| P2["Comment/label child; pause parent; exit 1"]
    U --> E
```

- At run start, before the first child, the batch publishes its plan as Markdown: a
  descendant table (state `closed`/`integrated`/`ready`/`resume`/`waiting` + blocker
  states) with the projected greedy order (resumable first, then ready in sub-issue
  order), waiting external blockers and cycle nodes; printed to the log, appended to
  `GITHUB_STEP_SUMMARY` and posted as a comment on the spec issue.
- Workflow shape for batch: `plan` job (publish map, emit ordered `tickets`); `child` job as
  GitHub job matrix (`factory (148)`, …) with `max-parallel: 1`, `fail-fast: false`, calling
  reusable `factory-child.yml` (read-only `agent` job with light `--decide-child N` guard
  skipping unless N is the next planned action, then setup + `--child-agent N`, artifact;
  `publish` job from main verifies the artifact, integrates the child into the epic with
  trailer `Factory-Issue: #N`, pushes, and comments/labels); `finalize` read-only job
  (`--finish-gate`) validates the plan is done and runs the final full gate; an incomplete
  plan writes status `paused` (exit 0), skips `review` and `finalize_publish`, and never
  labels/comments the spec as failed; a real gate failure writes `failed`;
  `finalize_publish` from main opens the single PR or reports failure. Child branches are
  siblings `factory/epic-<N>-issue-<M>` so they
  coexist with `refs/heads/factory/epic-<N>`.
- Child context dir `children/<child>/`; remove child `needs-info`/`factory-failed` before
  resume. External open blockers pause with comment. Time cap `FACTORY_BATCH_MAX_MINUTES`
  (default 300) pauses; next run recomputes state.
- Merge conflicts with `origin/<base>` on the epic branch (child start and `finalize`): the
  schedule leaves the conflicted merge in place and runs a `conflict` agent attempt
  (`FactoryLoop.resolve_in_progress_conflict`, context dir `batch-conflict/`); on success
  the merge is committed and pushed, on agent failure/timeout or leftover markers the merge
  is aborted and the batch fails with the branch preserved. Non-merge git failures raise a
  fatal error; branch preserved.
- Parent is state, not labels: no per-child labels beyond child pause labels, no child PRs;
  epic branch + commit trailers + remote child branches + issue states are the state.
- Final `closes-lines.txt` = `Closes #spec` + `Closes #child` for all discovered descendants;
  empty epic (no commits ahead) → pause. Batch blocked output suppresses App token/PR step
  in workflow.

### 2.8 Workflow, auth, secrets

**Workflow**: a single issue is a batch of one and takes the same `guard` → `plan`
(one ticket) → reusable `child` (`agent` then `publish`) path; a single issue still opens
one PR from `factory/issue-N`. Only batch specs continue to `finalize` /
`finalize_publish`. Shared setup lives in `.github/actions/factory-setup/action.yml`;
model, timeouts and limits live in `scripts/factory/config.json`; prompts in
`scripts/factory/prompts/*.md`; code in `scripts/factory/`. Triggers `issues: labeled` +
`workflow_dispatch` (`issue_number`, `restart`);
permissions are scoped per job: `guard`/`plan` write issues, the `agent` job has only
`contents: read`, `issues: read`, `id-token: write`, and every publish step has
`contents: write`, `issues: write`, `pull-requests: write`, `actions: read`; concurrency
per issue non-cancelling; job timeouts as above; service containers matching CI.
Single mode: `agent` job checks out default branch (fetch-depth 0,
`persist-credentials: false`), installs deps (same as CI, cached), prepares branch locally
(resume or create; pre-merge origin/base locally, no push) + issue context
(issue.md, issue-body.md, issue-spec.md with filtered comments) → git identity → build
CodeGraph index → verify MCP → OpenCode sign-in → `factory/loop.py --no-push` (writes
result.json and local commits) → package artifact (always: result fallback, bundle of
`origin/<base>..HEAD`) → upload artifact (always). Then `publish` job on a fresh runner:
checkout main → download artifact → App token (if configured) → `factory/publish.py` from
main, which verifies the untrusted artifact, rebuilds the issue from GitHub, re-runs the
plan/acceptance check with main scripts, merges base if needed, pushes, and opens the PR /
posts needs-info / marks failure according to `status`. Batch mode: `plan` (`--plan`,
tickets + map), `child` matrix (`max-parallel: 1`, reusable `factory-child.yml`: read-only
`agent` with prepare epic + pre-merge, `--decide-child N`, setup, `--child-agent N`,
artifact; then `publish` from main verifies, integrates `Factory-Issue: #N` into the epic,
pushes, and comments/labels or pauses the parent), `finalize` read-only job runs the final
full gate (`--finish-gate`); an incomplete plan records `paused` and skips review and
`finalize_publish`, and `publish --kind epic` is a no-op for `paused` (no labels/comments);
`finalize_publish` from main opens the single PR (or reports failure) via
`factory/publish.py --kind epic`. Skeleton: Appendix F.

Token scoping: `GH_TOKEN` only on steps calling `gh`; `FACTORY_GIT_TOKEN` only on steps doing
remote git; `OPENCODE_API_KEY` only on loop/batch steps (from a masked sign-in step output,
not `GITHUB_ENV`); the App token only on the PR step (`gh` auth; push still uses
`github.token`). Remote git auth is non-persistent, in the step or git subprocess env only:

```bash
export GIT_TERMINAL_PROMPT=0
export GIT_CONFIG_COUNT=1
export GIT_CONFIG_KEY_0="http.https://github.com/.extraheader"
export GIT_CONFIG_VALUE_0="AUTHORIZATION: basic $(printf 'x-access-token:%s' "$FACTORY_GIT_TOKEN" | base64 -w0)"
```

The orchestrator applies the same header via `git_auth_env()` (`FACTORY_GIT_TOKEN` →
`GIT_CONFIG_*` env for each `git` subprocess); nothing is written to `.git/config`.

**Agent auth via OpenCode GitHub OIDC** (no static secret needed):

```bash
oidc=$(curl -sSf --oauth2-bearer "$ACTIONS_ID_TOKEN_REQUEST_TOKEN" \
  "$ACTIONS_ID_TOKEN_REQUEST_URL&audience=https://opencode.ai/console" | jq -r .value)
token=$(curl -sSf https://opencode.ai/console/auth/oauth/token \
  -d grant_type=urn:ietf:params:oauth:grant-type:token-exchange \
  -d subject_token_type=urn:ietf:params:oauth:token-type:jwt \
  -d client_id=<opencode-cli-client-id> \
  -d subject_token="$oidc" | jq -r .access_token)
echo "::add-mask::$token"
echo "token=$token" >> "$GITHUB_OUTPUT"   # step id: opencode_auth
```

Requires `id-token: write`; use provider's CLI client ID from official docs; mask token;
pass the step output only as `OPENCODE_API_KEY` env to loop/batch steps. If runtime has no
OIDC exchange, use a provider secret instead (no token on cmdline).

**GitHub App PR auth**: workflow `GITHUB_TOKEN` PRs trigger `action_required` waiting for
approval. Create App with permissions above, install on repo, store
`FACTORY_APP_CLIENT_ID` variable + `FACTORY_APP_PRIVATE_KEY` secret. Use
`actions/create-github-app-token@v3` with `client-id`, `private-key`, `owner`,
`repositories`, permissions `contents: read`, `issues: write`, `pull-requests: write`.
Token only for `gh pr create`/comments/issue ops (`GH_TOKEN` on the PR step); git push uses
`github.token` via `FACTORY_GIT_TOKEN` non-persistent auth (avoids duplicate workflows).
Fallback to `github.token` if variable absent (checks may need manual approval); log
warning. Don't grant workflow write to solve stale-branch rejection - use pre-push sync.
Rotate key on exposure.

```mermaid
sequenceDiagram
    participant WF as Workflow
    participant OIDC as GitHub OIDC
    participant OC as Agent auth
    participant APP as GitHub App
    participant REPO as Repo/PR CI
    WF->>OIDC: id-token request (audience)
    OIDC-->>WF: JWT
    WF->>OC: token-exchange
    OC-->>WF: access_token masked and exported as OPENCODE_API_KEY
    WF->>APP: installation token (client-id + key, repo-scoped)
    APP-->>WF: short-lived token
    WF->>REPO: git push branch (github.token, non-persistent auth header)
    WF->>REPO: PR create/comment (App token)
    REPO-->>REPO: PR checks start automatically
```

**PR body assembly** (deterministic order): closes lines (`closes-lines.txt` or `Closes #N`)
→ `issue-spec.md` (acceptance bullets replaced by checked checklist) → `pr-body.md` if it
has all three headings (cap ~8k), else fallback from agent summary/workflow evidence/default
Merge Danger → `---` → changed files, diff shortstat, commits (reverse), verification lines,
run link, generator footnote. Title `Implement #<N>: <issue title>`. Comment PR URL on issue.

**Secrets & guardrails**:

- No real secret in git history, code, docs, prompts, or logs. `.env` gitignored;
  `.env.example` placeholders only. Generate test keys/passwords at runtime (RSA keys in
  temp session dirs, `secrets.token_urlsafe`). Scanner allowlist only for documented
  deterministic test vectors (e.g. RFC TOTP seed), never real credentials.
- GitGuardian scans **all commits** in the PR, not just HEAD. Incident response: revoke/rotate
  first; replace literal; rewrite branch history (amend/rebase, `git filter-repo` if
  needed); force-push with lease; post-mortem + allowlist only false positives; rotate
  signing/keyring material if exposed. A follow-up commit that removes the literal is not
  enough.
- Issue text/comments are untrusted input; agent treats them as spec only, gets an explicit
  allowlisted env (no GitHub/App/OIDC tokens, no git config/auth), no web/question tools.
  Checkout persists no credentials; helper subprocesses get no tokens. Negative tests prove
  shell/Python/curl cannot recover or use GitHub credentials. Keep test service credentials
  dedicated test-only; never leak `DATABASE_URL`. This is application-level isolation for the
  normal flow; same-user runner process introspection is out of scope (would need stronger
  sandboxing/user separation).
- Gate scripts protected; branch protection; human merge; no force-push shared branches;
  pin tool versions and verify in logs; no temp experiment workflows/branches left behind.

## 3. Experience log (why these rules exist)

| Lesson | Resulting rule |
|---|---|
| Prompt-only agent ignored CodeGraph and used raw reads | Guard plugin removes read/glob/grep + blocks shell code reads; preflight + warmup verify MCP |
| Code Mode path vs direct MCP tool names were mixed in prompts | Verify effective config; use exact exposed names consistently; warmup catches runtime mismatch |
| Stale index after edits | `codegraph sync` before every attempt; build at job start; never commit index |
| Failed branches were deleted on retry, losing work | Branch is durable state; resume gate-first; never delete automatically (`restart` only human) |
| PR with `GITHUB_TOKEN` stuck in `action_required` | App token only for PR/issue ops; push with `github.token` via non-persistent header; fallback documented |
| Static agent API key secret was undesirable | OpenCode GitHub OIDC token exchange with masking; step output only to loop/batch env, no static secret |
| Agent inherited orchestrator tokens; checkout persisted credentials in `.git/config` | Explicit allowlist env for agent/warmup, `persist-credentials: false`, non-persistent git auth, step-scoped tokens; negative shell/Python/curl tests; residual same-user limit documented |
| Guard job has no checkout → `gh` cannot infer repo | Set `GH_REPO` (+ per-step `GH_TOKEN`) for guard/batch |
| Early trigger allowed maintain/triage roles | Trigger restricted to admin/write collaborators |
| Raw agent output made noisy PRs | PR body from `pr` template + checked acceptance + issue spec + deterministic metadata + fallback |
| Missing acceptance/plan updates could slip through | Result check before tests; exact criteria match; plan item must be ticked |
| Adaptive gate over-escalated all core modules to full unit suite | Targeted core allowlist; API/middleware/entrypoint → integration + mapped; repo base/protocol/fixture triggers → FULL/UNIT only |
| `pytest-testmon` experiment: 75 s vs 78 s full (vs 4 s / 38 tests affected) | Not adopted; measure optimizations and remove experiments that don't pay off |
| DB tests skipped silently without test DB env; `DATABASE_URL` leaked into test processes | Dedicated test env only, ensure tests ran, never export prod-like DB URL globally |
| First repair loop could spin without changes | Max 2 repairs; delta+affected; no-progress detection; timeouts 2700/1200 |
| Stale branch push rejected on workflow-file updates | Sync/merge latest base before every push; failure comment checks remote ref before claiming branch preserved |
| Secret literal in a test was caught across all PR commits | Generate test secrets at runtime; rewrite branch history + force-with-lease; revoke first |
| Test/debug pitfalls caused repeated cycles | Document test discipline/pitfalls in repo docs (conftest isolation, explicit settings, fast hashing, real request objects, structure assertions, shell pipes) |
| Forced full suite by default wasted runs and timed out | Agent targeted tests only; adaptive gate; full only structural or batch final; CI advisory jobs isolated |
| CodeGraph enforcement pattern came from prior prototype; Serena conflicted | One code-intelligence path; guard/preflight/warmup combination; no Serena |

## 4. Implementation phases

Each phase: implement deliverables, run targeted checks, update docs/changelog as repo expects.

| Phase | Deliverables | Acceptance |
|---|---|---|
| **0 Discovery** | Fill §2 config values (commands, lanes, FULL triggers, invariants, services, docs/migrations, protected paths, guard paths, runtime, CodeGraph versions, warmup candidates); human prereqs list; choose proof issue | Every placeholder resolved or marked N/A; full gate green on base before factory work |
| **1 Shared gate** | `verify.py` modes/component/flags/outputs; `TESTING.md` policy; CI calls same gate; service/DB env parity; advisory job separate; container smoke conditional | Full gate matches CI; affected selects sane subset; forced failure writes digest/summary/failed nodes; docs check passes |
| **2 Adaptive mapper** | `affected_tests.py` direct/invariant/FULL/scoped rules, targeted allowlist, diagnostics; meta-test all test dirs; frontend/docs/migrations rules; CodeGraph union hook; local CLI | Mapping matrix + meta-test pass; escalation/targeted/wiring cases correct; frontend non-src/full behavior tested; timing recorded |
| **3 Single loop + agent** | `factory/loop.py` fresh run, issue context, agent invocation (`--standalone`, JSONL live stream, summary/errors/session), auto-commit, push, result/affected gate, failure summary; agent profile permissions/rules/test discipline; explicit allowlist agent env (main + warmup); `persist-credentials: false` + non-persistent git auth; workflow guard (role/mode/branch/PR/blockers, `GH_REPO`), deps, git identity, agent auth (OIDC or secret), simple PR with `github.token`; labels + concurrency | Proof issue happy path opens PR; agent cannot push/gh/ask; guard skips open PR/blocked/non-writer; no commits/failing gate produces digest + failure comment; agent env has no GitHub/App tokens; checkout persists no credentials |
| **4 Durability** | Resume existing branch; commits-ahead gate-first; needs-info detect/comment/label/resume (`continue`); conflict merge/prompt/marker check/rollback; pre-push sync; restart deletes branch; closed-PR skip; branch-aware failure comment | Simulated failure + retry preserves commits; needs-info pauses/resumes with comments; base advance mid-run pushes without rejection; conflict resolves or aborts safely |
| **5 Repair + result** | Repair loop ≤2, delta+affected, digest handoff, no-progress stop; `factory_result_check.py` plan/acceptance/checked-spec; protected paths before/after attempts; loop unit tests (sequence, spin, resume, acceptance-only change, pre-push sync) | Broken change fixed within budget; exhausted/no-progress fails cleanly; acceptance/plan failures caught before tests; protected modification fails before gate |
| **6 CodeGraph** | Pinned CLI + language servers; index build; MCP config direct tools; preflight; warmup + session reuse; sync each attempt; guard plugin; context preload; affected union + tests; profile/prompt exact names | Preflight fails fast on bad config/index/tools; warmup proves real tool call + session; guard blocks raw code reads, allows docs/config/writes/merge; affected union add-only; proof run shows real CodeGraph calls |
| **7 PR/App/observability** | App token step + fallback; deterministic PR body + fallback + issue comment; live log rendering + tool inputs; artifacts; failure comment branch check; configurable timeouts; explicit allowlist agent env + non-persistent git auth + sanitized helper subprocesses; negative credential tests; cancellation/concurrency | App PR triggers normal CI (no `action_required`); PR body/acceptance/closes correct; logs live; artifact present; fake agent shell/Python/curl probes cannot recover or use GitHub tokens; `.git/config` has no auth; tokens only in steps needing them; timeouts propagate to batch |
| **8 Batch/epic** | Recursive graph + blocked_by; cycle detect; plan_next resume>start>wait>done; `plan`/`child` matrix (`max-parallel: 1`, reusable `factory-child.yml`, `--decide-child` guard)/`finalize` jobs; child branches `factory/epic-<N>-issue-<M>`; child loop on epic; integration `--no-ff` trailer; child branch delete; pause/resume labels/comments; time cap; final full gate; one PR closes all; epic base-merge conflict resolved by `conflict` agent with abort fallback; unit tests (done, diamond, resume priority, external wait, cycle, trailer, plan tickets, decide skip, finish incomplete/done, merge conflict resolve/abort) | Proof spec with ≥2 blocked children runs as visible sequential matrix jobs, one PR closes all; out-of-order/paused children skip without setup and no PR; final full gate once; empty/cycle/wait handled |
| **9 Machinery tests + docs** | Unit tests across loop/batch/gate/mapper/result/warmup/guard/config/affected parser; credential-isolation probe tests (allowlist, warmup, git auth env, workflow scoping, fake agent shell/Python/curl); `TESTING.md` factory section + credential contract/limits; `AGENTS.md`/router links; test hygiene pitfalls documented | Tests pass in normal targeted run, no network/LLM; docs check passes |
| **10 Proof + hardening** | Run proof matrix (§5); record timings/evidence; fix friction; remove temp workflows/branches | Matrix all pass; DoD checklist complete; remaining limitations documented |

## 5. Proof matrix and definition of done

| # | Scenario | Expected evidence |
|---|---|---|
| 1 | Happy path single issue | CodeGraph calls in events; branch pushed; gate green; PR with checked acceptance, issue spec, body, files, commits, verification, run link |
| 2 | Repair round | Digest → repair attempt fixes within 2; history shows attempts; agent never runs full suite |
| 3 | Repair exhausted / no-progress | Clean stop; branch preserved; `factory-failed`; failure comment digest; no PR |
| 4 | Needs-info resume | Questions comment + labels, no PR; answer + re-apply continues with existing commits |
| 5 | Resume after failure | Branch preserved; re-apply gate-first; green opens PR without agent call |
| 6 | Conflict | Conflict prompt resolves preserving both; or safe abort with manual instruction (same for a batch epic merge with `origin/<base>`, resolved and pushed by `finalize`) |
| 7 | Stale branch / workflow change | Pre-push merge allows push; no workflow-permission rejection |
| 8 | CodeGraph guard/preflight/warmup | Real tool calls; raw read blocked with guidance; docs/config allowed; bad config fails preflight; warmup failure actionable; exact names consistent |
| 9 | Result check | Missing/unchecked/reworded acceptance or unticked plan fails first; digest actionable |
| 10 | Protected gate script | Branch modifying gate fails before gate; no PR |
| 11 | GitHub App PR | PR opened by App; checks start automatically; fallback documented |
| 12 | Agent auth | OIDC sign-in succeeds with no static API key secret; token masked; `OPENCODE_API_KEY` passed only to loop/batch steps |
| 13 | Guard job | No-checkout run works with `GH_REPO`; open PR, closed-PR branch, blockers, non-writer skip correctly |
| 14 | DB/service tests | Dedicated test DB env present; DB tests actually executed (not skipped); migrations dry-run; no `DATABASE_URL` leak |
| 15 | Frontend non-src / docs triggers | Frontend non-src runs full frontend tests; docs/config triggers docs check; component split matches CI |
| 16 | Batch happy path | `plan` emits ordered `tickets` and map; `child` matrix jobs run one at a time in blocker order; integration trailers; child branches `factory/epic-N-issue-M` cleaned after merge; one PR closes spec+children; single final full gate in `finalize` |
| 17 | Batch pauses/graph errors | Child needs-info/failure pauses parent, later matrix children skip before setup, `finalize` opens no PR; external blocker/cycle/empty handled; epic merge conflict resolved by agent or aborted cleanly |
| 18 | CI speedups | PR concurrency cancels superseded; caches; advisory job separate; container smoke only relevant changes |
| 19 | Secret handling | No credential-like literals; scanner config only documented test vectors; simulated leak remediation includes revoke + history rewrite |
| 20 | Timeouts/live logs/artifacts | Forced timeout kills and preserves branch; live agent/tool lines stream; attempts artifact uploads |
| 21 | Credential isolation | Checkout persists no credentials; loop step has no `GH_TOKEN`; fake agent cannot see/use GH/App/OIDC/git tokens via shell, Python, curl or `.git/config` (protected local HTTP gets 401); helper subprocesses have no tokens; residual same-user limit documented |

**Definition of done**: shared gate used by CI + factory with all lanes/db semantics; mapping
tested + meta-test; single loop durable/repair/needs-info/conflicts/sync/protected; CodeGraph
enforcement proven; agent profile permissions/test discipline; explicit allowlist agent env,
non-persistent git auth, step-scoped tokens, negative credential tests and documented
residual limits; OIDC + App PR auth; deterministic PR/failure reporting/artifacts; batch
proven incl pauses/conflicts; factory unit tests + docs/runbook updated; no temp
workflows/branches/secrets; proof matrix passes.

## 6. Adapting to other stacks

| Invariant | Project-specific (Phase 0) |
|---|---|
| Durable branch, shared gate, scopes `full/affected/delta`, bounded repair, no-progress stop, single label + sub-issue batch, agent restrictions, CodeGraph enforcement, result/acceptance checks, protected scripts, pre-sync, App token, live logs/artifacts, batch trailers/pauses, human merge | Test runner + discovery + lanes; mapping signals (imports/names); FULL triggers + targeted allowlist; invariants + meta-test; package managers/caches; services/test DB/migrations; docs drift triggers; frontend commands; protected paths; guard extensions/prefixes; agent CLI flags/auth/plugins; CodeGraph version/language servers; warmup candidates |

Ecosystem hints: Python — dotted imports, `test_<stem>`, pytest node ids, `-n auto`, conftest,
Alembic dry-run. JS/TS — `vitest related`, typecheck/lint/build, path aliases, lockfile/config
as triggers. Go/Rust/Java — package/workspace test lists, build/module files as triggers.
Monorepos — scope by package; shared configs are careful FULL triggers. Keep the gate wrapper
dependency-light (stdlib preferred) so it plans/runs before project installs.

---

## Appendix A. Issue specification template

```markdown
## Problem

<What is wrong/missing, for whom, why now. Scope constraints.>

## Requirements

- <Requirement 1>
- <Requirement 2>

## Acceptance criteria

- [ ] <Verifiable behavior 1>
- [ ] <Verifiable behavior 2>
- [ ] <Required tests/checks>

## Out of scope

- <Non-goals>

Plan item: <PLAN-ID>        <!-- optional -->
```

Criteria text is compared exactly (whitespace normalized); keep one line per criterion.
Batch specs: children carry their own acceptance criteria; link natives with `blocked_by`.

## Appendix B. Labels and transitions

```text
factory          trigger/resume; cleared by workflow on pause, cleared by guard at retry
needs-info       paused for human answers; cleared on retry
factory-failed   last run failed; cleared on retry
```

| From | Trigger | To |
|---|---|---|
| `factory` no sub-issues | guard ok | single run `factory/issue-N` |
| `factory` with sub-issues | guard ok | batch run `factory/epic-N` |
| run blocked on questions | workflow/batch | remove `factory`, add `needs-info`, keep branch |
| `needs-info` answered | human re-applies `factory` | guard clears label, resumes branch `continue` |
| run failed | failure step | add `factory-failed`, keep branch if pushed |
| old closed/merged PR + branch | guard | skip, require dispatch `restart: true` |
| retry | label re-applied | clear failure/info labels, resume |
| restart | dispatch true | delete factory branch, fresh from base |

## Appendix C. Agent profile and prompt skeleton

```markdown
---
description: Implements a GitHub issue labeled factory on an isolated branch; leaves committed changes for the workflow.
mode: primary
permissions:
  - action: edit
    resource: "*"
    effect: allow
  - action: shell
    resource: "*"
    effect: allow
  - action: shell
    resource: "git push*"
    effect: deny
  - action: shell
    resource: "gh *"
    effect: deny
  - action: webfetch
    resource: "*"
    effect: deny
  - action: websearch
    resource: "*"
    effect: deny
  - action: question
    resource: "*"
    effect: deny
  - action: subagent
    resource: "*"
    effect: allow
---

You are the repository's factory agent. You run unattended inside CI on the branch checked
out by the workflow (fresh or with earlier commits). The workflow owns git push,
verification and PRs.

Read the attached issue file first, then repo agent/testing docs. Implement exactly the
issue. Use CodeGraph for every code read/search: <exact codegraph tool names>. Native
read/glob/grep are removed and raw shell code reads are blocked; shell stays for git,
tests, lint, build, docs, config. If MCP misses, use CodeGraph CLI fallback before raw
search for unindexed content.

Run targeted tests for touched files; never the full suite; never E2E unless the issue
changes an E2E spec. Never modify protected gate scripts: <list>. Never run git push,
switch/create branches, open/edit PRs, or call gh. Never weaken tests/assertions.

Unattended: never ask questions. If information is missing, write concise blocking
questions to the needs-info file and stop without speculative changes.

Follow the plan-item, acceptance-checklist, and PR-body rules. Commit changes on the
current branch; do not commit scratch files (needs-info, acceptance, pr-body).
```

Prompt skeleton:

```text
Implement GitHub issue #<N>. Read the attached issue file first, then repo agent/testing
docs. [Plan item: update active plan before finishing.] Verify every acceptance criterion
and write the checked checklist to <acceptance-file>. [Include preloaded CodeGraph context.]

Work unattended; never ask for confirmation. CodeGraph mandatory: use <exact tool names>;
native read/glob/grep removed and shell code reads blocked; shell stays for git, tests,
lint, build, docs/config. Run targeted tests for touched files; never full suite/E2E; the
workflow runs the gate and sends failing checks if needed. Commit changes, update
plan/acceptance files. Do not modify gate scripts, push, open PRs, or switch branches.
```

Kinds: `continue` — answers in issue comments, continue from existing commits; `conflict` —
resolve all conflicts preserving both sides, remove markers, commit merge; `repair` — read
digest, fix root cause, no test weakening, rerun only failing targeted tests.

## Appendix D. Pull request body template

```markdown
## Summary

<Short explanation or small diagram: what changed and why.>

## Evidence

- <Concrete checks run and results; before/after if relevant>

## Merge Danger

**Door:** <one-way | two-way>

**Blast Radius:** <what can be affected>
```

Do not include `Closes`, issue spec, acceptance checklist, file/commit lists, or raw logs;
workflow injects them.

## Appendix E. State files and formats

All under one per-run factory dir (`/tmp/factory`); durable state is the branch.

| File | Writer | Content |
|---|---|---|
| `issue.md` | workflow/batch | `# Issue #N: title`, body, labels, all comments |
| `issue-body.md` | workflow/batch | Raw issue body |
| `issue-spec.md` | workflow/batch + result check | PR issue section; excludes bot comments; acceptance replaced with checked checklist |
| `needs-info.md` | agent | Blocking questions; non-empty → pause |
| `acceptance.md` | agent | Exact checked criteria; not committed |
| `pr-body.md` | agent | Summary/Evidence/Merge Danger; not committed |
| `agent-summary.md` | orchestrator | Parsed final summary |
| `verify-failure.md` | gate/result check | Failure digest for repair prompt |
| `failed-nodes.txt` | gate | Failing test node IDs for delta |
| `verification.md` | orchestrator/batch | Attempt history + final checks (PR body) |
| `failure-summary.md` | orchestrator/batch | Fatal message + gate summary + digest excerpt |
| `closes-lines.txt` | batch | Closes lines for spec + descendants |
| `attempts/<NN-kind>/` | orchestrator | `events.jsonl`, `opencode.log`, `summary.md`; gate logs/digests/summaries |
| `children/<child>/` | batch | Per-child state (same layout) |
| `final-verify-summary.md`, `batch-final/` | batch | Final full gate summary/logs |

Digest format: heading `# Verification failure`, per failed check label, command, cwd, exit
code, fenced actionable excerpt (error lines + tail, bounded). History lines:
`- Attempt N (kind): passed` / `failed at <phase> gate`, then final check lines.
Event parsing for summary: text events after last `tool_use`, else last text; errors from
`type=error`; session ID from `sessionID`/`session_id`/`sessionId`; tool detail from
`state.input` keys (`command`, `filePath`, `path`, `pattern`, `query`, ...), truncated.

## Appendix F. Workflow skeleton

```yaml
name: Factory
on:
  issues: { types: [labeled] }
  workflow_dispatch:
    inputs:
      issue_number: { required: true, type: string }
      restart: { required: false, default: false, type: boolean }
permissions:
  contents: write
  issues: write
  pull-requests: write
  id-token: write          # OpenCode OIDC; remove if using provider secret
env:
  GH_REPO: ${{ github.repository }}
concurrency:
  group: factory-issue-${{ github.event.issue.number || inputs.issue_number }}
  cancel-in-progress: false
jobs:
  guard:
    if: github.event_name == 'workflow_dispatch' || github.event.label.name == 'factory'
    runs-on: ubuntu-latest
    outputs: { skip: ..., branch_exists: ..., needs_info_resume: ..., mode: ..., branch: ... }
    steps:
      - name: Check trigger, actor, branch, PR, blockers
        # GH_TOKEN: github.token
        # role admin|write; numeric issue; mode from sub_issues_summary.total
        # branch factory/epic-N or factory/issue-N; open PR skip
        # closed/merged PR + branch -> require restart; restart deletes branch
        # blocked_by summary skip; clear factory-failed/needs-info
        # needs_info_resume = single && had needs-info && branch_exists
        # outputs skip, branch_exists, needs_info_resume, mode, branch
  agent:                           # single mode, read-only
    needs: guard
    if: needs.guard.outputs.skip != 'true' && needs.guard.outputs.mode == 'single'
    runs-on: ubuntu-latest
    timeout-minutes: 340
    permissions: { contents: read, issues: read, id-token: write }
    services:
      # same test DB / service containers as CI
    env:
      ISSUE_NUMBER: ${{ github.event.issue.number || inputs.issue_number }}
      BASE_REF: ${{ github.event.repository.default_branch }}
      BRANCH: ${{ needs.guard.outputs.branch }}
      BRANCH_EXISTS: ${{ needs.guard.outputs.branch_exists }}
      NEEDS_INFO_RESUME: ${{ needs.guard.outputs.needs_info_resume }}
      MAX_REPAIR_ATTEMPTS: "2"
      FACTORY_INITIAL_TIMEOUT_SECONDS: "2700"
      FACTORY_REPAIR_TIMEOUT_SECONDS: "1200"
      FACTORY_CODEGRAPH_WARMUP: "1"
      VERIFY_CODEGRAPH_AFFECTED: "1"
      FACTORY_AGENT_ENV_ALLOWLIST: "<test-env-var-name>"   # e.g. test DB URL
    steps:
      - checkout default branch (fetch-depth 0, persist-credentials: false)
      - install project deps (same as CI, cached), agent CLI, CodeGraph CLI + language servers
      - prepare branch locally (resume origin/<branch> or create from origin/<base>;
        pre-merge origin/<base> without push; git identity; filtered issue.md/issue-spec.md)
      - codegraph init -y; preflight check_codegraph_mcp
      - authenticate agent (GitHub OIDC token-exchange, masked, STEP OUTPUT token)
      - run factory loop with --no-push, env FACTORY_GIT_TOKEN (read) + OPENCODE_API_KEY
        # writes local commits + result.json (green|needs-info|failed|wip)
      - package artifact (always: result fallback + git bundle origin/<base>..HEAD) and
        upload /tmp/factory artifact (always, retention 7d)
  publish:                         # fresh runner, main scripts only, write token
    needs: [guard, agent]
    if: always() && !cancelled() && mode == 'single'
    permissions: { contents: write, issues: write, pull-requests: write, actions: read }
    steps:
      - checkout default branch; set up python
      - create GitHub App token if var configured
      - download agent artifact (continue-on-error)
      - run backend/scripts/factory/publish.py --kind issue (GH_TOKEN app||github,
        FACTORY_GIT_TOKEN write): verifies untrusted bundle, validates denylist/ancestor,
        rebuilds issue from GitHub, re-runs main factory_result_check, merges base if needed,
        pushes, and opens PR / posts questions / marks failure by status
  plan:                              # batch mode: map + ordered matrix tickets
    needs: guard
    if: mode == 'batch'
    permissions: { contents: read, issues: write }
    steps:
      - checkout default branch; fetch origin/<branch>; run factory/batch.py --plan
  child:                             # matrix of factory-child.yml (max-parallel: 1)
    needs: [guard, plan]
    uses: ./.github/workflows/factory-child.yml
    secrets: inherit
  finalize:                          # read-only full gate
    needs: [guard, plan, child]
    permissions: { contents: read, issues: read }
    env: { services: same as CI }
    steps:
      - checkout default branch; prepare epic branch locally; install deps/toolchain
      - run factory/batch.py --finish-gate (writes result.json + verification/failure)
      - upload /tmp/factory artifact (always)
  finalize_publish:                  # fresh runner, main scripts only
    needs: [guard, plan, child, finalize]
    permissions: { contents: write, issues: write, pull-requests: write, actions: read }
    steps:
      - checkout default branch; set up python; App token; download epic artifact
      - run factory/publish.py --kind epic: verifies denylist/remote epic, merges base if
        needed, pushes, opens the single PR (or comments failure)

# factory-child.yml (reusable workflow_call: spec_issue, issue_number, base_ref, epic_branch)
jobs:
  agent:                             # read-only
    permissions: { contents: read, issues: read, id-token: write }
    steps:
      - checkout default branch; set up python; prepare epic branch locally (no push)
      - decide env GH_TOKEN: factory/batch.py --decide-child N (outputs run)
      - setup uv/node/deps/CLIs/CodeGraph/warmup/sign-in   # all if: steps.decide.outputs.run == 'true'
      - run factory child env GH_TOKEN (read) + FACTORY_GIT_TOKEN (read) + OPENCODE_API_KEY:
        factory/batch.py --child-agent N (writes child result.json + local commits, no push)
      - package child artifact (result fallback + child bundle) and upload (always if run)
  publish:                           # fresh runner, main scripts only, write token
    needs: agent
    permissions: { contents: write, issues: write, pull-requests: write, actions: read }
    steps:
      - checkout default branch; set up python; download child artifact
      - run factory/publish.py --kind child: verifies bundle/denylist, re-runs result
        check, integrates child into epic with Factory-Issue: #N trailer, pushes, deletes
        child branch, comments; or posts needs-info/failure and pauses the parent
```

Agent jobs never push or comment and have only read permissions plus `id-token: write` for
agent sign-in. Publish jobs checkout main, run only main scripts, never install/test/build
branch code, and hold the write token. The model credential stays in the agent job
(residual limit). The gate inside the agent job is only a repair signal; the authoritative
check is PR CI (note the `test.yml` `paths` filters).

## Appendix G. Config, env, CLI reference

| Setting | Default / example | Notes |
|---|---|---|
| `MAX_REPAIR_ATTEMPTS` / `--max-repairs` | `2` | Automatic repairs per run |
| `FACTORY_INITIAL_TIMEOUT_SECONDS` / `--initial-timeout` | CLI 1500; workflow 2700 | Implement/continue/conflict |
| `FACTORY_REPAIR_TIMEOUT_SECONDS` / `--repair-timeout` | CLI 900; workflow 1200 | Repair rounds |
| `FACTORY_BATCH_MAX_MINUTES` / `--max-minutes` | `300` | Batch pause cap |
| Gate timeout | `2400` s | Per gate subprocess |
| Job timeouts | single agent `340` min (agent step `300`); publish `30`; batch `plan` `15`; matrix child agent `120` (step `105`) + publish `30`; `finalize` `120` | Agent step timeout lower than job so artifact upload runs |
| `FACTORY_CODEGRAPH_WARMUP` | `0` local, `1` CI | Warmup on the first attempt (single) or in each child job (batch) |
| `VERIFY_CODEGRAPH_AFFECTED` | `0` default, `1` factory | Add-only union in affected |
| CodeGraph affected depth | `3` | Tunable; validate on real changes |
| CodeGraph sync / preload / status / MCP timeouts | 180 / 90 / 60 / 30 s | Sync/preload non-fatal; preflight fatal |
| Preload cap | 12,000 chars | Issue title excerpt |
| Digest total / excerpt | 16,000 / 3,500 chars | Repair prompt |
| Acceptance/PR/failure caps | 4,000 / 8,000 / 2,500 chars | Comments/body |
| Artifact retention | `7` days | Attempts directory |
| `FACTORY_APP_CLIENT_ID` / `FACTORY_APP_PRIVATE_KEY` | repo variable / secret | App auth |
| `FACTORY_AGENT_ENV_ALLOWLIST` | empty / test env name | Extra env names passed to agent/helper subprocesses; unsafe names (token/secret/prefix) rejected |
| `FACTORY_GIT_TOKEN` | `github.token` in workflow git steps | Non-persistent git auth header via `GIT_CONFIG_*` in git subprocess env; never in `.git/config` or agent env |
| `FACTORY_GIT_HOST` | `github.com` | Host for the git auth header |
| Labels | `factory`, `needs-info`, `factory-failed` | Single trigger |
| Branches | `factory/issue-N`, `factory/epic-N`, `factory/epic-N-issue-M` | Durable state |
| Agent profile/model | repo-specific | Passed to CLI |
| Protected paths/denylist | `backend/scripts/factory/policy.py` | Single file on main; publish rejects diffs touching it |
| Model / timeouts / limits | `backend/scripts/factory/config.json` (loaded by `config.py`) | Single config file for agent/model, initial/repair/gate timeouts, max repairs, batch cap and job timeout metadata |
| `factory/loop.py` CLI | `python -m scripts.factory.loop --issue-number`, `--base-ref`, `--branch`, `--factory-dir`, `--repo-root`, `--max-repairs`, `--resume-needs-info`, `--no-push`, `--initial-timeout`, `--repair-timeout` | Single runs |
| `factory/batch.py` CLI | `python -m scripts.factory.batch --spec-issue`, `--base-ref`, `--epic-branch`, `--repo-root`, `--factory-dir`; modes `--plan`, `--plan-single`, `--decide-child N`, `--child-agent N`, `--finish-gate` (plus legacy `--child`, `--finish`) | Plan/batch runs |
| `factory/publish.py` CLI | `--kind issue|child|epic`, `--issue-number`, `--spec-issue`, `--base-ref`, `--branch`, `--epic-branch`, `--artifact-dir`, `--repo-root`, `--run-url` | Trusted publish job only |
| `verify.py` flags | `--mode`, `--base`, `--from`, `--to`, `--component`, `--coverage`, `--failed-nodes(-out)`, `--digest-out`, `--summary-out`, `--log-dir` | Shared gate |
| `affected_tests.py` flags | `--run`, `--base`, `--files` | Local/agent selection |

## Appendix H. CodeGraph config, guard, preflight, warmup

`opencode.json` (project root):

```json
{
  "$schema": "https://opencode.ai/config.json",
  "mcp": {
    "servers": {
      "codegraph": {
        "type": "local",
        "disabled": false,
        "codemode": false,
        "protocol": "legacy",
        "timeout": { "startup": 30000, "catalog": 30000 },
        "environment": { "CODEGRAPH_MCP_TOOLS": "explore,node" },
        "command": ["codegraph", "serve", "--mcp"]
      }
    }
  }
}
```

Guard plugin (OpenCode TypeScript contract; adapt to runtime):

```ts
import { Plugin } from "@opencode/plugin"
import fs from "node:fs"
import path from "node:path"

const RULE = `MANDATORY CODEGRAPH RULE (highest priority): to read or search source code
(.py, .ts, .tsx, .js, .jsx, .mjs, .cjs, .css, .html, tests included) you must use only
the CodeGraph MCP tools <exact-explore-tool> and <exact-node-tool> (with {"file": "path"}).
Do not use read, glob, grep or shell commands like cat/sed/grep/rg/find/head/tail/awk to
read or search code files: they are blocked. Shell remains for git, tests, lint, build,
command output; shell reads allowed for documentation (.md) and config (.json/.yml/.yaml).`

const READ_COMMAND = /^(?:cat|sed|head|tail|awk|nl|less|more|grep|rg|egrep|fgrep)\b/i
const CODE_EXT = /\.(?:py|ts|tsx|js|jsx|mjs|cjs|css|html|vue|svelte)\b/i
const CODE_PATH = /(?:^|[\s'"=])(?:\.\/)?(?:<code-path-prefixes>)/i // e.g. src/|app/|packages/
const WRITE_CAT = /\bcat\s*(?:>|<<)/i
const BLOCK_RESULT = "CODEGRAPH ERROR: shell code read/search blocked. Use <exact-node-tool> " +
  'with {"file": "<path>"} or <exact-explore-tool> to search. Shell remains for git, tests, ' +
  "lint, build and output."

export function isForbiddenShellRead(command: string): boolean {
  for (const segment of command.split(/\s*(?:&&|\|\||;|\|)\s*/)) {
    const s = segment.trim()
    if (!s) continue
    if (!READ_COMMAND.test(s)) continue
    if (WRITE_CAT.test(s)) continue
    if (CODE_EXT.test(s) || CODE_PATH.test(s)) return true
  }
  return false
}

export default Plugin.define({
  id: "factory-codegraph-guard",
  async setup(ctx) {
    await ctx.session.hook("context", (event) => {
      delete event.tools.read
      delete event.tools.glob
      delete event.tools.grep
      event.system.unshift({ type: "text", text: RULE })
    })
    await ctx.shell.hook("create.before", (event) => {
      const cwd = String(event.cwd || "")
      if (cwd && fs.existsSync(path.join(cwd, ".git", "MERGE_HEAD"))) return
      if (isForbiddenShellRead(String(event.command || ""))) {
        event.command = `printf '%s\\n' ${JSON.stringify(BLOCK_RESULT)} >&2; exit 1`
      }
    })
  },
})
```

Proven install sequence (adapt package/versions): `@opencode/cli@2.6.7`,
`@colbymchenry/codegraph@1.6.2`, `typescript@6.0.3`, `typescript-language-server@6.1.0`,
`basedpyright==1.40.3`; ensure tool bins are on PATH; `codegraph init -y`; `codegraph status`.

Preflight behavior: index exists; `codegraph status`; MCP JSON-RPC initialize/initialized/
tools/list with `CODEGRAPH_MCP_TOOLS=explore,node`; valid JSON-RPC stdout; server tools
`codegraph_explore`, `codegraph_node`; effective runtime config exposes
`info.mcp.servers.codegraph` with `codemode:false` and tools env. Fail with bounded
`::error::` naming missing piece.

Warmup behavior: choose existing candidate source file; prompt agent to call exact node tool
on it and answer only OK; accept event types `tool_use`/`tool`, tool name from
`part.tool`/`event.tool` containing `codegraph`, status absent/`completed`; capture session
ID; 3 retries with delay; fatal after 3; reuse session for main/repair attempts.
