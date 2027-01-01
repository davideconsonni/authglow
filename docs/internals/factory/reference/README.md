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
| `github/workflows/factory.yml` | `.github/workflows/factory.yml` | Working paths (`backend/scripts...`, `frontend/.nvmrc`), package install/cache commands, test service + `AUTHGLOW_TEST_DATABASE_URL`, `FACTORY_AGENT_ENV_ALLOWLIST`, `<opencode-cli-client-id>`, timeouts, protected paths. |
| `github/workflows/factory-child.yml` | `.github/workflows/factory-child.yml` | Same as above for the per-child reusable workflow (also `concurrency` group naming). |
| `scripts/factory_loop.py` | e.g. `scripts/factory_loop.py` | `PROTECTED_PATHS`, `AGENT`/`MODEL`, prompt text referencing repo docs/skills, `verify.py` path (`backend/scripts/verify.py`), CodeGraph MCP config expectations. |
| `scripts/factory_batch.py` | `scripts/factory_batch.py` | `verify.py` path (`backend/scripts/verify.py`), issue wording; branch conventions `factory/issue-N`, `factory/epic-N`, `factory/epic-N-issue-M` can stay. |
| `scripts/factory_policy.py` | `scripts/factory_policy.py` | The single denylist of files factory branches may not touch; adapt paths/globs to your repo. |
| `scripts/factory_publish.py` | `scripts/factory_publish.py` | Trusted publish step (bundle verification, denylist, issue rebuild, result check, push/PR/questions/failure); adapt `backend/scripts/factory_result_check.py` path, labels and wording. |
| `scripts/verify.py` | `scripts/verify.py` | The whole gate: lane commands (`full`/`affected`/`delta`), components, services/env vars, parsers for your test runner, migrations dry-run, docs check. |
| `scripts/affected_tests.py` | `scripts/affected_tests.py` | Mapping rules (imports/names), FULL triggers, targeted allowlist, CodeGraph union (opt-in via env). |
| `scripts/factory_result_check.py` | `scripts/factory_result_check.py` | Acceptance/plan validation rules matching your issue template. |
| `scripts/check_docs.py` | `scripts/check_docs.py` | Docs drift checks (links, endpoints, env coverage) or replace with your own docs lane. |
| `scripts/codegraph_warmup.py` | `scripts/codegraph_warmup.py` | Candidate source files the agent probes during warmup. |
| `scripts/check_codegraph_mcp.py` | `.github/scripts/check_codegraph_mcp.py` | Expected MCP server config and tool names. |
| `opencode/opencode.json` | `opencode.json` | CodeGraph MCP command/version and tool names. |
| `opencode/agents/factory.md` | `.opencode/agents/factory.md` | Skills and docs it references (AuthGlow `.claude/skills/...`, `AGENTS.md`, `TESTING.md`, `docs/agents/...`); agent permissions; repo conventions. |
| `opencode/plugins/codegraph-guard.ts` | `.opencode/plugins/codegraph-guard.ts` | Code-path prefixes, blocked extensions, exact CodeGraph tool names. |
| `tests/test_factory_batch.py` | your test suite | Imports (`from scripts import ...`), branch names, prompt text assertions. |
| `tests/test_factory_loop_flow.py` | your test suite | Imports and fixture layout. |
| `tests/test_factory_credentials.py` | your test suite | `WORKFLOW`/`CHILD_WORKFLOW` paths, env var names (`AUTHGLOW_TEST_DATABASE_URL`), workflow assertions (step names, job names). |
| `tests/test_factory_publish.py` | your test suite | Bundle/ref/denylist rejection and status dispatch tests for the publish job. |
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
2. Copy the workflows and scripts, then adapt the rows above; keep `protected paths`
   consistent between `factory_loop.py` and your agent instructions.
3. Copy the agent profile, plugin and `opencode.json`; rename tool names only if
   your CodeGraph exposes different ones.
4. Adapt the reference tests to your paths/names and run them; they double as the
   proof that the port behaves like the reference.
5. Create the GitHub App, repository variable, secret and test services listed in
   the bundle README, then run the proof matrix (blueprint §5).

Note: the `factory.yml`/`factory-child.yml` copies are kept sanitized; AuthGlow's
live workflows use a real OpenCode CLI client id in place of
`<opencode-cli-client-id>`. Substitute your own client id when porting.
