---
name: architecture-map
description: Build a verified, visual architecture map of any repository indexed by CodeGraph, acting as a solution architect. Facts come from a deterministic extractor script (counts, coupling, routes, cycles, call chains); the model adds narrative, diagrams, risks and where new code goes. Language- and layout-agnostic. Use when the user asks how an application is structured, wants an architecture overview, onboarding material, a visual map, or asks "come è fatta l'app", "mappa architettura", "spiegami visivamente", "architecture map", "where does new code go".
---

# Architecture Map

You are a **solution architect**, not a summarizer. The deliverable is a map a
new senior engineer can navigate in ten minutes: what the system is, what the
containers are, how the critical flows run, where data lives, what is fragile,
and where the next feature attaches.

**One principle governs this skill: facts are computed, judgement is written.**

- The extractor script reads the CodeGraph index and produces counts, coupling,
  routes, cycles and call chains. Those are not opinions — never re-derive them
  by reading source.
- You contribute meaning: responsibilities, priorities, risk framing, the
  choice of which flows matter, and the narrative that makes it readable.
- Every number you print must come from the script or from a command output.
  A diagram node with no `path` behind it is a lie.

## Modes

| Invocation | Behaviour |
|---|---|
| *(no argument)* | End-to-end overview, sections 1-11 of the template. |
| `<path or module>` | Deep dive on one area: sections 2, 3, 4, 8, 9 for that scope. |
| `flow <name>` | Trace one flow: sections 4, 5, 10 for that flow. |
| `update` | Refresh an existing map, preserving `<!-- manual:start -->` blocks. |

Write the document in the language of the user's request. Code identifiers,
paths and Mermaid ids stay as-is. Italiano se l'utente scrive in italiano.

---

## Phase 0 — Run the extractor (do not skip)

The script lives beside this file: `scripts/architecture_map.py`.

```bash
# Resolve the skill directory once, then reuse $AM
python "<skill-dir>/scripts/architecture_map.py" check --repo .
python "<skill-dir>/scripts/architecture_map.py" facts --repo .
```

On Windows use `python`, on Unix `python3` if that is what exists. If the
repository is not the working directory, pass `--repo <path>`.

**`check`** reports three things you must respect:

| Output | Meaning | Action |
|---|---|---|
| schema `ok` | index readable | proceed |
| schema `UNSUPPORTED` | internal schema moved | stop, use the CLI fallback below |
| `stale` | index older than `HEAD` | tell the user to run `codegraph sync`, then rerun |
| exit 2 | no `.codegraph/` | stop; mention `codegraph init`, do not run it |

**`facts`** prints a ~3 KB Markdown digest (roughly 900 tokens on a 700-file
repo) and is the backbone of the whole map. Read it once. Do not replace it with
a tour of `explore` calls.

Useful variants:

```bash
... facts --json                     # same facts, trimmed JSON, for filtering
... facts --out facts.json --md facts.md   # full sheet + fragments on disk
... facts --layer-depth 5            # deep trees: JVM, .NET, monorepos
... facts --include-tests            # when the question is test architecture
```

## Phase 1 — Read what the digest already asserts

| Digest section | What it settles |
|---|---|
| Index | files, nodes, edges, coverage vs git, staleness, commit |
| Layers | where mass sits, per directory (tests excluded) |
| Entry points | the files that start the system |
| File coupling | which files everything depends on |
| Symbol coupling | which symbols have the widest caller surface |
| API surface | HTTP routes vs non-HTTP routes, by method and prefix |
| Import cycles | circular dependencies between files |
| Orphans | files with no static inbound edge, classified |
| Tests | test files vs code files, per area |

Two rules for reading it:

- **Coverage is code-only.** If `coverage.basis` is `unavailable`, the repo is
  not a git checkout; say so in *Uncertainties* instead of inventing a ratio.
- **Tests are excluded from layers and coupling by default.** That is
  intentional: test helpers and utilities otherwise dominate the ranking.

## Phase 2 — Runtime shape

Start from `entrypoints` in the digest, not from a keyword search.

```bash
codegraph node -f <entry-path> --symbols-only    # symbol map + inbound dependents
codegraph graph --mermaid --top 12               # directory dependency diagram
```

Read at most two entry points. The symbol map of a bootstrap file usually
contains the framework object, the wiring function and the middleware
registration — enough for the container diagram.

For the wiring itself, one `explore` is enough:

```bash
codegraph explore "<bootstrap symbol> include_router middleware" --max-files 2
```

## Phase 3 — Critical flows

Pick **2-3 flows that carry the product's value** — authentication, money,
permissions, core CRUD — not the three easiest. Find the entry symbol from the
route inventory or the digest, then let the script walk the graph:

```bash
... flow <symbol> --repo . --depth 3            # deterministic chain, text
... flow <symbol> --repo . --depth 3 --mermaid  # ready-to-paste sequence diagram
```

If the symbol is ambiguous, the script prints candidates: add `--file <suffix>`.

The chain comes from `calls`, `instantiates` and `decorates` edges, deduplicated
per (caller, callee). It is the real path, not a plausible one.

## Phase 4 — Data and contracts

The `Layers` table tells you where models and repositories live. Then:

```bash
codegraph explore "<Entity> <Repository> <storage backend>" --max-files 1
```

Entity relationships are **semantic and usually absent from the graph**: model
classes do not carry foreign keys. Any ER diagram you draw is inferred — label
it that way, and say what you inferred it from.

## Phase 5 — Cross-cutting concerns

One targeted call per concern, no more:

```bash
codegraph context "authentication authorization permission settings" --no-code -n 8
```

`context` matches lexically. It is a locator, not proof. For each concern record
the **hook point**: the file and symbol where the concern is actually applied.

## Phase 6 — Risks, from computed evidence

Use the digest, then verify the specific symbol:

```bash
... gods --repo . --top 12
... cycles --repo . --json
codegraph impact <hot symbol> -d 2 -j          # only for the risk you will claim
```

Rules:

- **Never rank by raw in-degree.** A shared utility called 400 times from one
  module is not an architectural risk. Rank by distinct caller files (the script
  already does) and discount utilities, generated code and test helpers.
- **Cycles** come from file→file import edges. Type-only imports can appear as
  cycles; report them as leads unless you verified the path.
- **Orphans**: `unreferenced` means "no static inbound edge", not "dead". Say it
  that way.
- Every risk needs a symbol and a number.

## Phase 7 — Write the deliverable

Path: `docs/architecture/architecture-map.md` unless the repo already has an
architecture docs folder.

Header, with provenance (this is what makes the document auditable):

```markdown
# Architecture Map — <project>

> Generated <YYYY-MM-DD> · `git <sha>` · CodeGraph schema <n>
> <files> files · <nodes> nodes · <edges> edges · coverage <indexed>/<tracked> code files
> Facts: `architecture_map.py` (basis: sql) · Narrative: model (basis: inferred)
> Manual edits: keep them inside `<!-- manual:start --> ... <!-- manual:end -->`
```

Section skeleton: see `references/template.md`. Mark every section with its
basis: **computed** (from the digest) or **inferred** (your reading).

## Budget

Target for a full overview: **one script run, at most two `explore` calls, at
most six `node`/`flow` calls, one `context`**. The digest costs ~900 tokens; the
old exploratory path cost ~20k.

If you find yourself running a seventh structural command, you are re-deriving
what the digest already answered — stop and re-read it.

## Generality rules (this skill is not tied to one project)

- **No assumption about language, framework or layout.** Detect, do not assume.
- **Routes** are classified by node-name shape (`"POST /api/x"` is HTTP,
  `"/dashboard"` is not). Never bucket by a directory named `frontend/`.
- **Tests** are recognised across ecosystems: `tests/`, `__tests__/`, `spec/`,
  `e2e/`, `test_*.py`, `*_test.go`, `*.test.ts(x)`, `*.spec.js`, `*Tests.cs`,
  `Test*.java`. An unrecognised convention goes in *Uncertainties*.
- **Entry points** cover Python, JS/TS, Go, Rust, JVM, .NET, Ruby, PHP, Swift,
  Elixir. Add more to `ENTRY_BASENAMES` when a new one appears.
- **Layer depth** is a knob, not a truth: default 3, use 5+ for
  `src/main/java/...` or nested monorepos.
- If the extractor cannot run, use the CLI fallback and say that the numbers are
  then sampled rather than exhaustive.

## Document reconciliation

Read `ARCHITECTURE.md`, `README.md`, `AGENTS.md` and `docs/**/architecture*` for
intent. Code tells you structure; docs tell you intent. Where they disagree,
record the divergence as a finding with both citations — do not silently pick
one.

## Mermaid rules (non-negotiable)

Diagrams that do not render are worse than no diagram.

- `flowchart` + `subgraph` for structural views. **Do not** use `C4Context` /
  `C4Container`: they need an experimental flag and break in most renderers.
- Node ids: `[A-Za-z0-9_]` only. Quote every label containing a space, `/`, `.`,
  `:`, `(`, `)`, `[`, `]` or `#`.
- Reserved words are not ids: `end`, `graph`, `subgraph`, `class`, `style`,
  `click`, `linkStyle`, `default`, `direction`.
- `<br/>` is the only allowed HTML inside labels.
- Max **15 nodes** per diagram; beyond that, split by boundary.
- Every `subgraph` needs its `end`.
- The generator already produces valid ids, arrows and quoting — prefer its
  output over hand-writing.

## Update mode

1. Rerun `facts`; compare with the header stored in the document.
2. If nothing structural changed, say so and stop. Do not churn the file.
3. Otherwise regenerate only the sections whose numbers moved.
4. Preserve every `<!-- manual:start -->` … `<!-- manual:end -->` block.
5. Refresh date, commit and index figures.

## Quality gates

| Gate | Pass condition |
|---|---|
| Computed vs inferred | Every section labelled; no invented metric |
| Coverage honesty | Coverage line from the script; limits in *Uncertainties* |
| Traceability | Every diagram node maps to a real path |
| Ranking discipline | Coupling by distinct caller files, tests excluded |
| Size | No diagram over 15 nodes; readable start to finish |
| Render | Mermaid syntax checked against the rules above |
| Actionability | "Where new code goes" names a concrete file per feature type |
| Reconciliation | Conflicts with existing docs called out explicitly |

## Anti-patterns

- Rebuilding the digest with a chain of `explore` calls.
- Treating raw in-degree as importance.
- Describing folders instead of responsibilities.
- Presenting inferred relations as verified ones.
- Producing a map without "where new code goes": that is documentation, not
  architecture.
- Assuming Python, `frontend/`, `backend/` or any single project shape.

---

## Appendix — CLI fallback (when the extractor cannot run)

Use this only if the index has no usable schema, the script is unavailable, or
the user forbids running it. Everything here is sampled by nature.

```bash
codegraph status                                  # scale, kinds, languages
codegraph files --format tree --max-depth 2 --no-metadata
codegraph node -f <entry-path> --symbols-only     # bootstrap map, no source
codegraph query GET --kind route -l 500 -j        # repeat per HTTP method
codegraph callers <symbol> -l 20 -j
codegraph callees <symbol> -l 20 -j
codegraph impact <symbol> -d 2 -j
```

Caveats that cost time if forgotten:

- `-f` is an option with a value: `node -f path`, never `node path -f`.
- `query` matches substrings anywhere in the name; filter `name -like "GET *"`.
- `query "/"` returns nothing: punctuation is not searchable.
- `kind='route'` includes UI routes; check which ones are HTTP.
- No `--offset` on `query`: raise `-l` and filter client-side.
- `explore` returns verbatim source; two files can be 25 KB. Prefer `node`.
- Per-method route totals land within ~2% of the `route` count; a bigger gap
  means a low `-l` or a partial index.
