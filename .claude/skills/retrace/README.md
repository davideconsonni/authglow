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

Python 3.10+ with the standard library is the only hard requirement (that is the script
runtime, not the analyzed stack). Ripgrep, tree-sitter, CodeGraph and Git are optional
accelerators; the skill never initializes CodeGraph or requires Mermaid CLI tooling.

## Language-independent core

The contract, evidence verification, validator, state, progress and map renderer know no
programming language. Repositories are split into modules from manifests at any depth, so
a Java backend plus a React or Angular frontend is treated as modules of one repo; one
capability can cite evidence across both.

Surface detection lives in declarative JSON packs in [`scripts/packs/`](scripts/packs/),
currently covering Python, JavaScript/TypeScript (Express, Angular and React route
declarations, Next file routes), Java/Kotlin, Go, Ruby, PHP, .NET and Rust. Add or override
detection with `<root>/.retrace/packs/*.json` without touching the core; see
[`scripts/packs/README.md`](scripts/packs/README.md). For an unknown stack the inventory
still reports modules, manifests, candidate files and entrypoints, and evidence can always
use the universal `lines` (`START-END`) or `file` locator, which the validator checks
against the real file and fingerprint.

Pack results are candidates, not proof. A frontend API call and a backend endpoint are
linked only after the agent verifies both source locations.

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

## Before / after

Measured on the migration from the previous `functional-analysis` skill to `retrace`:

| Concern | Before | After |
|---|---|---|
| Always-loaded skill | 1,944-word `SKILL.md` | 502-word `SKILL.md` with "Done when" steps |
| Authoritative rules | spread across 6 references | single `references/contract.md`; templates and optional with-docs only point to it |
| Requirement states | 5 classes × 4 confirmations | one `status` field: `observed`, `build`, `no-build`, `proposed`, `open` |
| Fingerprints | agent computed SHA-256 by hand, excerpt newline unspecified | `retrace.py fingerprint` and `init-state` share LF-joined, no-trailing-newline canonicalization |
| Evidence validation | state fingerprints only; cited source not resolved | every cited file, symbol/route/test, line range and fingerprint is checked against source |
| Finding definitions | any `F-nn` text counted as defined | only a `### F-nn` heading defines a finding; every reference must resolve |
| Failure paths | keyword presence anywhere in the page | structural nine-row table with allowed outcomes and id resolution |
| Requirement/criterion ids | not verified | `R#`, `FR/NFR/INV`, `AC-nn` definitions, ownership and references checked |
| Resumability | none | `progress.json` queue with claim/done/fail and one page/receipt per batch |
| Large-run context | orchestrator risked reading full pages | capped receipt schema and script digests; inventory query slices |
| Output | optional Mermaid/`mmdc` diagrams | offline `map.html` with inline SVG; no external assets |
| Big-repo mechanical work | agent scans tree | `scripts/inventory.py` emits compact JSON and query slices |
| Language detection | patterns baked into the inventory script | declarative packs per module; generic manifest/line fallback; no framework regex in the core |

## Checks in this package

```bash
cd .claude/skills/retrace
python -B -m pytest tests -q          # 42 deterministic tests
python -B scripts/inventory.py <repo> --out docs/retrace
```

To revalidate the example against its source, clone the pinned repository and run
`python -B scripts/validate_workspace.py examples/full-stack-fastapi-template --root <clone>`.

The current working copy passes 42 tests, including forged-finding, keyword-only
failure-table, invalid-id, fabricated-evidence, resume, receipt-cap, inventory,
offline-map, Java+Angular+React polyglot module detection, unknown-language `lines`
fallback, local pack extension and documentation checks. The paired agent benchmark
(three public repos, without and with the skill) lives in [`evals/`](evals/); it is not
claimed as measured until `evals/run_eval.py` runs with a real adapter and writes
`evals/results/latest.md`.
