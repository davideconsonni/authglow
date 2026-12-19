# CodeGraph reference

CodeGraph is a required prerequisite for retrace. Scripts fail when the CLI is
missing and auto-run `codegraph init` only when the CLI exists but the project
has no initialized index. Stale or incomplete indexes stop the run until the
user runs `codegraph sync` or `codegraph index`. Never edit `.codegraph/` and
never run mutating commands during analysis.

## Commands for tracing

Use CodeGraph through the MCP tools when available (`codegraph_explore`,
`codegraph_node`, etc.) or the CLI (`codegraph <command> ...`). All commands
are read-only except `init`, which the scripts may call automatically.

| Goal | CLI command | Use in retrace |
|---|---|---|
| Find symbols/source + call paths | `codegraph explore "<topic>" --max-files N` | Entry point discovery, flow tracing, blast radius before writing a capability |
| One symbol + callers/callees | `codegraph node "<symbol>" -f <path>` | Trace a handler/service and its direct neighbors |
| Callers of a symbol | `codegraph callers "<symbol>" -j` | Upstream triggers and entry points |
| Callees of a symbol | `codegraph callees "<symbol>" -j` | Downstream effects and side effects |
| Change impact | `codegraph impact "<symbol>" -j -d 2` | Identify shared rules and cross-capability effects |
| Affected tests | `codegraph affected <file> -j` | Pick targeted runtime probes/tests |
| Symbol search | `codegraph query "<search>" -j -k <kind>` | Verify exact file/startLine/endLine for evidence |
| File structure | `codegraph files -j --filter <dir>` | Locate modules/components/routes when inventory candidates are insufficient |

## Integration rules

- `inventory.py` merges CodeGraph route nodes with pack candidates and reports
  `tools.codegraph` (version, index state, languages, counts, `auto_initialized`,
  `routes_added`).
- `resolve_locator` resolves `symbol` and `route` through CodeGraph first:
  exact `name`/`qualifiedName` + file path, using `startLine`/`endLine`.
  `route` declarations are expanded to the enclosing handler block through the
  language profile when available.
- If CodeGraph has no exact node, declarative profiles/generic lines remain the
  fallback for locating source lines; if CodeGraph returns ambiguous matches,
  cite an explicit `lines` range instead of guessing.
- CodeGraph output is a navigation aid, not evidence by itself: the validator
  still checks the real source file, line range and fingerprint.

## Interpreting results

- `query -j` returns `{node, score}` entries; match on exact name/qualified name
  and `filePath`, never on fuzzy score alone.
- Route nodes name declarations (`POST /api/...`); their `startLine` may be the
  decorator/registration line, so expand to the handler block before citing.
- `explore`/`node` show current on-disk source; re-read only files CodeGraph did
  not include. Treat truncated previews as incomplete.
- `affected` lists test candidates; run the targeted test to record a real
  runtime probe, never claim a test passed from the graph alone.
- Index freshness is checked before every workflow step; if a command reports
  "not initialized" or stale data, stop and tell the user which CodeGraph
  command to run.
