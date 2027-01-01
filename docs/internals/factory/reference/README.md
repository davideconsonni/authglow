# Reference implementation (AuthGlow)

Working implementation of the factory described in
[`../software-factory-blueprint.md`](../software-factory-blueprint.md), copied from
the AuthGlow repository so your coding agent can read real code next to the spec.

These files are **sanitized** copies: the OpenCode CLI client id is replaced by
`<opencode-cli-client-id>` and there are no tokens or secrets. They are exported and
kept in sync in AuthGlow (`backend/scripts/export_factory_kit.py`); editing the
copies here has no effect on AuthGlow and is not the intended workflow: copy a file
into your repo and adapt it there.

## File map

| Reference file | Copy to (your repo) | What to adapt |
|---|---|---|
| `github/workflows/factory.yml` | `.github/workflows/factory.yml` | Working paths (`backend/scripts...`, `frontend/.nvmrc`), test service + `AUTHGLOW_TEST_DATABASE_URL`, `FACTORY_AGENT_ENV_ALLOWLIST`, `<opencode-cli-client-id>`, branch names; single issues run through the same plan/child matrix path as batches. |
| `github/workflows/factory-child.yml` | `.github/workflows/factory-child.yml` | Same as above for the reusable per-item workflow (`agent` read-only + `publish` from main); input names (`mode`, `epic_branch`, `branch_exists`, `needs_info_resume`). |
| `github/actions/factory-setup/action.yml` | `.github/actions/factory-setup/action.yml` | Shared composite setup: dependency installs, OpenCode/CodeGraph CLIs, language servers, CodeGraph index. |
| `scripts/factory/loop.py` | `scripts/factory/loop.py` | State sequence of the factory loop; repo docs/skills in `prompts/*.md`, `verify.py` path, CodeGraph MCP expectations. |
| `scripts/factory/git.py` | `scripts/factory/git.py` | Git auth env, sanitized envs, protected paths helper, bundle verification and denylist enforcement. |
| `scripts/factory/agent.py` | `scripts/factory/agent.py` | Agent event parsing, prompt template rendering; prompts in `prompts/*.md`. |
| `scripts/factory/gate.py` | `scripts/factory/gate.py` | Plan/acceptance result check and adaptive gate invocation. |
| `scripts/factory/github.py` | `scripts/factory/github.py` | GitHub CLI wrapper, issue graph discovery and trusted issue context (comment filter). |
| `scripts/factory/metrics.py` | `scripts/factory/metrics.py` | `result.json` metrics (durations, repairs, OpenCode tokens/cost when exposed) and step-summary rendering. |
| `scripts/factory/test_diff.py` | `scripts/factory/test_diff.py` | Non-blocking deterministic test-diff signals (removed assertions, new skips/xfails, deleted test files). |
| `scripts/factory/review.py` | `scripts/factory/review.py` | Read-only review job helpers: prepare issue+diff, run review agent, save report. |
| `scripts/factory/batch_plan.py` | `scripts/factory/batch_plan.py` | Pure dependency graph and next-action planning. |
| `scripts/factory/batch.py` | `scripts/factory/batch.py` | Batch scheduler and single-issue-as-batch-of-one CLI modes. |
| `scripts/factory/__init__.py` | `scripts/factory/__init__.py` | Package marker. |
| `scripts/factory/config.py` | `scripts/factory/config.py` | Loads the single JSON configuration file. |
| `scripts/factory/config.json` | `scripts/factory/config.json` | Single configuration file for model, timeouts, repair/batch limits and job timeout metadata. |
| `scripts/factory/policy.py` | `scripts/factory/policy.py` | The single denylist of files factory branches may not touch; adapt paths/globs to your repo. |
| `scripts/factory/publish.py` | `scripts/factory/publish.py` | Trusted publish step (untrusted artifact handling, issue rebuild, result check, push/PR/questions/failure); adapt `backend/scripts/factory_result_check.py` path, labels and wording. |
| `scripts/factory/prompts/*.md` | `scripts/factory/prompts/` | Prompt templates; adapt repo docs/skills references. |
| `scripts/factory/prompts/completion.md` | `scripts/factory/prompts/completion.md` | Shared unattended-agent and CodeGraph constraints. |
| `scripts/factory/prompts/completion_no_codegraph.md` | `scripts/factory/prompts/completion_no_codegraph.md` | Completion prompt when CodeGraph is disabled by variable. |
| `scripts/factory/prompts/implement.md` | `scripts/factory/prompts/implement.md` | Fresh implementation prompt. |
| `scripts/factory/prompts/continue.md` | `scripts/factory/prompts/continue.md` | Resume prompt wrapper (needs-info or interrupted WIP). |
| `scripts/factory/prompts/continue_needs_info.md` | `scripts/factory/prompts/continue_needs_info.md` | Resume after needs-info answers. |
| `scripts/factory/prompts/continue_wip.md` | `scripts/factory/prompts/continue_wip.md` | Resume interrupted WIP attempt. |
| `scripts/factory/prompts/continue_both.md` | `scripts/factory/prompts/continue_both.md` | Resume with both needs-info answers and WIP. |
| `scripts/factory/prompts/conflict.md` | `scripts/factory/prompts/conflict.md` | Merge conflict resolution prompt. |
| `scripts/factory/prompts/conflict_no_codegraph.md` | `scripts/factory/prompts/conflict_no_codegraph.md` | Conflict prompt when CodeGraph is disabled. |
| `scripts/factory/prompts/repair.md` | `scripts/factory/prompts/repair.md` | Gate failure repair prompt. |
| `scripts/factory/prompts/review.md` | `scripts/factory/prompts/review.md` | Read-only review prompt. |
| `scripts/factory/errors.py` | `scripts/factory/errors.py` | Domain errors (`LoopError`, `BatchError`, `PublishError`). |
| `scripts/verify.py` | `scripts/verify.py` | The whole gate: lane commands (`full`/`affected`/`delta`), components, services/env vars, parsers for your test runner, migrations dry-run, docs check. |
| `scripts/affected_tests.py` | `scripts/affected_tests.py` | Mapping rules (imports/names), FULL triggers, targeted allowlist, CodeGraph union (opt-in via env). |
| `scripts/factory_result_check.py` | `scripts/factory_result_check.py` | Acceptance/plan validation rules matching your issue template. |
| `scripts/check_docs.py` | `scripts/check_docs.py` | Docs drift checks (links, endpoints, env coverage) or replace with your own docs lane. |
| `scripts/codegraph_warmup.py` | `scripts/codegraph_warmup.py` | Candidate source files the agent probes during warmup. |
| `scripts/check_codegraph_mcp.py` | `.github/scripts/check_codegraph_mcp.py` | Expected MCP server config and tool names. |
| `opencode/opencode.json` | `opencode.json` | CodeGraph MCP command/version and tool names. |
| `opencode/agents/factory.md` | `.opencode/agents/factory.md` | Skills and docs it references (AuthGlow `.claude/skills/...`, `AGENTS.md`, `TESTING.md`, `docs/agents/...`); agent permissions; repo conventions. |
| `opencode/agents/factory-review.md` | `.opencode/agents/factory-review.md` | Read-only unattended review profile derived from `authglow-review.md`; no shell/edit tools. |
| `opencode/plugins/codegraph-guard.ts` | `.opencode/plugins/codegraph-guard.ts` | Code-path prefixes, blocked extensions, exact CodeGraph tool names. |
| `tests/test_factory_batch.py` | your test suite | Imports (`from scripts.factory import ...`), branch names, prompt text assertions. |
| `tests/test_factory_loop_flow.py` | your test suite | Imports and fixture layout. |
| `tests/test_factory_credentials.py` | your test suite | `WORKFLOW`/`CHILD_WORKFLOW` paths, env var names (`AUTHGLOW_TEST_DATABASE_URL`), workflow assertions (step names, job names). |
| `tests/test_factory_publish.py` | your test suite | Bundle/ref/denylist rejection and status dispatch tests for the publish job. |
| `tests/test_factory_observability.py` | your test suite | Metrics/usage, test-diff signals, review helper and CodeGraph toggle tests. |
| `tests/test_factory_result_check.py` | your test suite | Issue template/acceptance rules asserted. |
| `tests/test_factory_codegraph.py` | your test suite | Config paths and tool names. |
| `tests/test_verify_script.py` | your test suite | Gate flags, workflow/agent prompt assertions. |

## What is not in the bundle

- `AGENTS.md`, `TESTING.md`, `docs/agents/*` and `.claude/skills/*`: AuthGlow's
  repo docs and skills referenced by the agent profile and prompts. Write your own
  equivalents (blueprint §2.3) and point the prompts at them.
- Application code, CI workflows other than the factory, and secrets/variables.

## Porting checklist

1. Fill Phase 0 of the blueprint (commands, lanes, services, protected paths,
   agent profile, CodeGraph candidate paths).
2. Copy the workflows, composite action and scripts, then adapt the rows above; keep
   denylist paths consistent between `scripts/factory/policy.py` and your agent
   instructions. Model, timeouts and limits live in `scripts/factory/config.json`.
3. Copy the agent profile, plugin and `opencode.json`; rename tool names only if
   your CodeGraph exposes different ones.
4. Adapt the reference tests to your paths/names and run them; they double as the
   proof that the port behaves like the reference.
5. Create the GitHub App, repository variable, secret and test services listed in
   the bundle README, then run the proof matrix (blueprint §5).

Note: the `factory.yml`/`factory-child.yml` copies are kept sanitized; AuthGlow's
live workflows use a real OpenCode CLI client id in place of
`<opencode-cli-client-id>`. Substitute your own client id when porting.
