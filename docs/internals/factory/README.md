# Software Factory — portable bundle

This directory is a self-contained bundle you can zip and hand to a coding agent
working in **your** repository:

| Path | What it is |
|---|---|
| [`software-factory-blueprint.md`](software-factory-blueprint.md) | The spec: what the factory does, contracts, phases 0–10, proof matrix, templates. |
| [`reference/README.md`](reference/README.md) | Map of the reference implementation and the adaptations your repo needs. |
| `reference/` | The working AuthGlow implementation (workflows, orchestrator scripts, gate, CodeGraph config/guard, agent profile, unit tests) as a reference to read and adapt. |

`reference/` is **not** a drop-in template: paths, commands, test services, env
var names and prompt references are AuthGlow-specific and are listed in
`reference/README.md`. The blueprint is the source of truth for the invariants.

## For the human

1. Zip this whole folder and give it to the coding agent that works on your
   repository (or attach it to an agent session that can read the repo).
2. Paste the prompt below.
3. Complete the human-only prerequisites the agent lists (GitHub App, secrets,
   repository variables, test services) before the first real factory run.
4. Run the proof matrix (blueprint §5) before trusting unattended runs.

Prerequisites the agent will ask you for (see blueprint §2.1 and §2.8): admin/write
access to the repository, a GitHub App installed on the repo with `contents: read`,
`issues: write`, `pull-requests: write` (repository variable
`FACTORY_APP_CLIENT_ID`, secret `FACTORY_APP_PRIVATE_KEY`), an OpenCode CLI client id
for the GitHub OIDC token exchange, and the test database/services your test command
needs.

## Prompt for the coding agent

```text
Read the factory bundle you were given: first software-factory-blueprint.md
completely, then reference/README.md and every file under reference/.
You are bootstrapping a software factory for THIS repository.

1. Execute Phase 0 of the blueprint for this repo: inventory the stack, test lanes
   and commands, services, docs/migrations checks, protected paths, agent profile,
   CodeGraph setup. Show me the filled configuration and the human-only
   prerequisites, and wait for my confirmation before writing code.
2. Implement the phases in order, using reference/ as the working reference
   implementation and adapting every file per reference/README.md. Do not copy
   AuthGlow paths, commands, env names, IDs or secrets verbatim; never commit
   secrets (the reference uses placeholders such as <opencode-cli-client-id>).
3. Verify each phase with targeted checks, then run the proof matrix
   (blueprint §5) and report results and remaining limitations.

Hard rules: never fake a green gate, never weaken tests, never force-push the
default branch, keep changes focused and follow this repository's conventions.
```
