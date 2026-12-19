# Declarative locator profiles

`scripts/lib/locators.py` contains no language or extension tables. `symbol` and
`route` locators resolve through CodeGraph first (required prerequisite); when
CodeGraph has no exact node they fall back to JSON profiles in this directory,
plus optional project profiles in `<root>/.retrace/profiles/*.json` (a project
profile with the same `id` overrides the shipped one). `test`/`migration`
locators use the profiles directly. Unknown extensions fall back to
`generic.json`, a line-based profile, and `file`/`lines` locators always work for
any text.

Minimal profile:

```json
{
  "schema": 1,
  "id": "my-language",
  "description": "What this profile resolves",
  "extensions": [".my"],
  "block": "line",
  "definition_patterns": ["^\\s*func\\s+{token}\\b"],
  "annotation_prefixes": ["@"],
  "comment_prefixes": ["#"]
}
```

- `block`: `indent` (Python-style indentation), `brace` (balanced `{}`),
  `end_keyword` (start line plus `block_openers`/`block_closers` patterns until
  depth returns to zero) or `line` (single matched line).
- `definition_patterns`: regexes per definition with `{token}` replaced by the
  escaped symbol name. If none match, the locator falls back to a whole-word token
  search; an ambiguous symbol asks for an explicit line range.
- `annotation_prefixes`: decorator/attribute lines included with the enclosing block
  (for example `@`, `[`, `#[`).
- `comment_prefixes`: comments skipped for indentation/end-keyword boundaries.
- `one_line_patterns`: optional regexes for complete single-line definitions (for
  example Elixir `, do:`).
- `block_openers` / `block_closers`: regex lists used by `end_keyword`.

Add or change profiles here or in the target repository; rerun `inventory.py` and
the workspace validator after changes.
