# retrace

Derive a rebuild-ready capability map from source code. The skill reads code as
evidence, traces one feature or a whole application, and turns the result into a
shareable offline HTML map plus a technology-neutral rebuild document.

**Install:** copy this folder into your agent's skills directory, for example
`cp -r retrace ~/.claude/skills/retrace`.

**Run:** ask your agent `Use retrace on this repo for the feature "<feature>"` (or invoke
`/retrace` where your host exposes skills as commands). Default scope is `feature`;
`quick` covers one capability and `full` queues every surface. The first run writes
`docs/retrace/map.html`, readable in any browser with no network access.

Hard requirements: Python 3.10+ (script runtime) and the **CodeGraph CLI with an
initialized index for the target repository**. Scripts stop when CodeGraph is missing or
its index is stale/incomplete; if the CLI exists but the project is not indexed yet,
they run `codegraph init -y` automatically. They never run `index`/`sync`/`uninit` or
modify `.codegraph/` themselves. Ripgrep, tree-sitter and Git are optional; Mermaid CLI
tooling is not required.

## CodeGraph integration

CodeGraph is the primary engine for symbols, routes, call paths and affected tests:

- `inventory.py` merges CodeGraph route nodes with pack candidates and reports
  `tools.codegraph` status (version, index state, languages, counts, `routes_added`).
- `resolve_locator` resolves `symbol` and `route` through CodeGraph exact nodes first,
  using `startLine`/`endLine`, then expands route declarations to the handler block;
  declarative profiles/generic lines are the fallback when CodeGraph has no exact node.
- The agent uses `codegraph explore`, `node`, `callers`, `callees`, `impact`,
  `affected` and `query` as described in [`references/codegraph.md`](references/codegraph.md).
- Evidence validation always verifies the real source file, line range and fingerprint,
  so graph results are navigation hints, never proof by themselves.

## Language-independent core

The method, contract, evidence verification, validator, state, progress and map renderer
know no programming language. Repositories are split into modules from manifests at any
depth, so a Java backend plus a React or Angular frontend is treated as modules of one
repo; one capability can cite evidence across both. The workflow is identical for every
stack; the same contract, failure paths, requirements and validation apply everywhere.

Surface and framework detection lives in declarative JSON packs in
[`scripts/packs/`](scripts/packs/), currently covering Python, JavaScript/TypeScript with
React/Angular/Next/Vue detection, Java/Kotlin, Go, Ruby, PHP, .NET, Rust, C/C++, Swift,
Elixir, Dart/Flutter and shell. Add or override detection with
`<root>/.retrace/packs/*.json` without touching the core; see
[`scripts/packs/README.md`](scripts/packs/README.md). Locator block resolution is
declarative too: profiles in [`scripts/profiles/`](scripts/profiles/) support `indent`,
`brace`, `end_keyword` and `line` blocks and can be extended with
`<root>/.retrace/profiles/*.json`. For an unknown stack the generic line profile and the
universal `lines` (`START-END`) or `file` locator work for any text file; the validator
checks the real file and fingerprint.

Language and framework specifics live in one reference per stack under
[`references/stacks/`](references/stacks/); the inventory lists the relevant references
per module (`references`, alongside `packs` and `frameworks`), and `generic.md` covers any
unlisted stack. Pack results are candidates, not proof. A frontend API call and a backend
endpoint are linked only after the agent verifies both source locations.

## What you get

- `docs/retrace/map.html` — self-contained capability map with inline SVG flow diagrams
- `docs/retrace/capabilities/<slug>.md` — authoritative behavior, rules, evidence,
  failure paths, sensitive operations, requirements and acceptance criteria
- `docs/retrace/functional-document.md` — generated technology-neutral rebuild baseline
- `docs/retrace/progress.json` — resumable queue (`queue`, `in_progress`, `done`, `blocked`)
- `docs/retrace/.retrace-state.json` — content and excerpt fingerprints for incremental runs
- `docs/retrace/inventory.json` — compact surface inventory: routes, entrypoints, jobs,
  migrations, CLI

The orchestrator reads script summaries and capped receipts, not full capability pages.
A second run uses Git diff plus the state manifest to reanalyze only touched capabilities.

## Real example

[`examples/full-stack-fastapi-template/`](examples/full-stack-fastapi-template/) is a
feature workspace generated from the public
[`fastapi/full-stack-fastapi-template`](https://github.com/fastapi/full-stack-fastapi-template)
repository at commit `19245037d83a87900fa78a23940a315cc98c8cc4` for the scope `sign in`.
Open [`map.html`](examples/full-stack-fastapi-template/map.html) directly in a browser.
It contains 1 capability spanning backend and frontend, 8 resolved evidence locators,
5 rules, 4 observed requirements with 4 acceptance criteria, and 2 open findings. The
full workspace validator reports `0 error(s), 0 warning(s)` against the source repository.

## Design guarantees

- **Always-loaded skill:** 502-word `SKILL.md` with explicit "Done when" steps.
- **Authoritative rules:** single `references/contract.md`; templates and optional with-docs only point to it.
- **Requirement states:** one `status` field: `observed`, `build`, `no-build`, `proposed`, `open`.
- **Fingerprints:** `retrace.py fingerprint` and `init-state` share LF-joined, no-trailing-newline canonicalization.
- **Evidence validation:** every cited file, symbol/route/test, line range and fingerprint is checked against source.
- **Finding definitions:** only a `### F-nn` heading defines a finding; every reference must resolve.
- **Failure paths:** structural nine-row table with allowed outcomes and id resolution.
- **Requirement/criterion ids:** `R#`, `FR/NFR/INV`, `AC-nn` definitions, ownership and references checked.
- **Resumability:** `progress.json` queue with claim/done/fail and one page/receipt per batch.
- **Large-run context:** capped receipt schema and script digests; inventory query slices; orchestrator reads summaries and receipts, never full pages.
- **Output:** offline `map.html` with inline SVG; no external assets.
- **Big-repo mechanical work:** `scripts/inventory.py` emits compact JSON and query slices.
- **CodeGraph required:** hard gate on CLI/index freshness, safe auto-init only when uninitialized, read-only graph queries, no index mutation from analysis.
- **Language detection:** declarative packs and framework rules per module; generic manifest/line fallback; no framework regex in the core.
- **Locator profiles:** CodeGraph-first symbol/route resolution; declarative `indent`/`brace`/`end_keyword`/`line` profiles with project overrides and universal line fallback for unknown extensions.
- **Stack references:** one uniform reference per language/framework under `references/stacks/`, selected by inventory `references`; unknown stacks use `generic.md`; CodeGraph command guide in `references/codegraph.md`.

## Checks in this package

```bash
cd .claude/skills/retrace
python -B -m pytest tests -q          # 68 deterministic tests
python -B scripts/inventory.py <repo> --out docs/retrace
```

To revalidate the example against its source, clone the pinned repository, initialize
CodeGraph there (`codegraph init`), and run
`python -B scripts/validate_workspace.py examples/full-stack-fastapi-template --root <clone>`.

The package passes 68 tests, including forged-finding, keyword-only failure-table,
invalid-id, fabricated-evidence, resume, receipt-cap, inventory, offline-map, CodeGraph
gate/auto-init/stale-index/locator/route-merge behavior, one surface fixture per shipped
pack, React/Angular/Next/Vue framework detection, Java+Angular+React polyglot module
detection, Ruby/Elixir end-keyword profiles, generic line-profile fallback, project
pack/profile extension and documentation checks. The paired agent benchmark (three
public repos, without and with the skill) lives in [`evals/`](evals/); run
`evals/run_eval.py` with an adapter to write `evals/results/latest.md`.
