# architecture_map.py

Deterministic fact extractor for repositories indexed by CodeGraph. It reads
`.codegraph/codegraph.db` **read-only** and produces the structural facts that
the `architecture-map` skill would otherwise rediscover with dozens of CLI
calls.

- Standard library only (Python 3.11+), no dependencies.
- Never writes to the index, the repository, or the network.
- Same input, same output: all orderings are explicit, timestamps are opt-in.

## Why

The CodeGraph CLI answers questions; it does not export the graph. Twelve
`explore` calls cost roughly 75k tokens and still sample. One SQL pass costs
zero tokens and is exhaustive. The split is deliberate:

| Deterministic (this script) | Judgement (the model) |
|---|---|
| Counts, layers, coupling, routes, cycles, orphans | Narrative, responsibilities, priorities |
| Call chains from a chosen symbol | Which flows matter |
| Directory dependency edges | Whether a coupling is a problem |
| Test surface | Risk framing |

## Quick start

```bash
python architecture_map.py check                 # schema + freshness guard
python architecture_map.py facts                 # Markdown digest (~3.5 KB)
python architecture_map.py facts --json          # same facts as trimmed JSON
python architecture_map.py facts --out facts.json --md facts.md
```

`facts` prints a compact Markdown digest to stdout (about 900 tokens on a
700-file repo). Use `--json` when you need to filter, `--out` when you need the
complete fact sheet on disk.

## Commands

| Command | Output | Notes |
|---|---|---|
| `check` | health report | exit 3 on unsupported schema |
| `facts` | Markdown digest / JSON | the main artifact |
| `routes` | route inventory | separates backend HTTP from SPA routes |
| `gods` | coupling ranking | file-level and symbol-level, tests excluded |
| `cycles` | import SCCs | Tarjan over file→file `imports` edges |
| `flow <symbol>` | call chain | `--depth`, `--mermaid`, `--file` to disambiguate |
| `graph` | directory coupling | `--mermaid` emits a renderable diagram |

Common flags: `--repo PATH`, `--allow-schema`, `--out FILE`.

## What it measures, and why that way

**Routes.** `nodes.kind = 'route'` mixes three things: HTTP endpoints, UI routes
(`"/dashboard"`), and routes registered inside test files. The script classifies
by **name shape** (`"POST /api/x"` vs `"/dashboard"`) and keeps test-defined
routes in a separate bucket, so the API surface is not inflated by fixtures.
Classification does not depend on any directory convention.

**God nodes.** Raw in-degree ranks shared utilities and test helpers above
architecture. This script therefore ranks:

1. files by **distinct inbound files**, excluding `contains` edges and tests;
2. symbols by **distinct caller files**, excluding same-file edges and tests.

That promotes a storage-contract module with 85 dependents over a logging helper
called 400 times from a single module.

**Cycles.** Only file→file `imports` edges. Type-checking-only imports may still
appear as cycles; treat the output as a lead, not a verdict.

**Orphans.** Files with no inbound edge at all, then classified as `test`,
`entrypoint` or `unreferenced`. A file can be genuinely used and still land here
(dynamic imports, plugin registries), so `unreferenced` means "no static
inbound edge", nothing stronger.

## JSON contract

```
meta      repo, schema_version, indexed_commit, git_head, stale, index_state, basis
index     files, nodes, edges, languages, node_kinds, edge_kinds
coverage  tracked_code_files, indexed_code_files, covered_code_files, missing[], indexed_untracked[], ratio_pct
layers    [{path, files, symbols, languages}]
coupling  {directory_edges: [{from,to,edges}], file_fanin: [{path,inbound_files,inbound_edges}]}
gods      {files: [...], symbols: [{id,kind,name,qualified_name,path,caller_files,inbound_edges}]}
routes    {http:{total,by_method,by_prefix,routes}, non_http:{total,routes}, test_defined:{total,routes}}
cycles    {edge_kind, components: [[path]], count, largest}
orphans   {total, items, reason_counts}
entrypoints [path]
tests     {test_files, code_files, by_area}
```

`meta.basis` is always `"sql"`: every number comes from the index, not from a
model's reading of source.

## Guards and failure modes

| Condition | Behaviour |
|---|---|
| No `.codegraph/codegraph.db` | exit 2, message tells the user to index |
| Schema version not in `{11}` | exit 3 unless `--allow-schema` |
| DB unreadable / locked | exit 4 with the SQLite error |
| Index older than `HEAD` | `check` and `facts.meta.stale` report it; `codegraph sync` fixes |
| Coverage below 95% of tracked code files | reported in `coverage.missing`; do not hide it |

The schema is CodeGraph's internal storage. It is stable across patch releases
but not contractual: keep `SCHEMA_SUPPORTED` current and always keep the CLI
fallback path in `SKILL.md`.

## Determinism

- All queries use explicit `ORDER BY`; Python aggregations sort before emitting.
- `meta.generated_at` appears only with `--timestamp`.
- Absolute repo paths are echoed in `meta.repo`, so two machines produce
  different bytes. Diff the facts, not the file.
