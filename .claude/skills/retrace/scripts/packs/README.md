# Declarative packs

`inventory.py` has no framework or route patterns. Detection lives in JSON packs in this
directory, plus optional project packs in `<root>/.retrace/packs/*.json` or paths passed
with `--extra-pack` (repeatable). Run `inventory.py --list-packs` to inspect loaded packs.

Minimal surface pack:

```json
{
  "schema": 1,
  "id": "my-stack",
  "description": "What this pack detects",
  "when": {"extensions": [".my"], "manifests": ["my-project.toml"]},
  "manifests": ["my-project.toml"],
  "surfaces": [
    {
      "kind": "route",
      "extensions": [".my"],
      "path_regex": "optional regex matched against the relative path",
      "match": "rg-compatible regex matched against each line",
      "extract": [
        {"regex": "route\\('([^']+)'\\)", "template": "{0} {1}", "upper": [0]}
      ],
      "fallback": "line",
      "next_line_extract": {"regex": "def\\s+(\\w+)", "within": 5}
    }
  ],
  "file_surfaces": [
    {
      "kind": "migration",
      "path_regex": "(?:^|/)db/migrate/.+\\.my$",
      "value": "{stem}"
    }
  ]
}
```

- `kind` is a free surface label such as `route`, `job`, `cli`, `entrypoint`, `migration`.
- `extensions`: `["*"]` matches every file; otherwise suffix match is case-insensitive.
- `extract` rules run in order against the matched line; each uses its first capture group
  unless `template` references `{0}`, `{1}`, ... `upper` lists group indexes to uppercase.
- `fallback`: `line` records the trimmed matched line when no extract rule matches; `none`
  skips the match. `next_line_extract` searches following lines within `within` and overrides
  the value with its capture group, useful for decorated handlers.
- `path_regex` on a surface limits matches to matching files. `file_surfaces` apply directly
  to relative paths; `value` may use capture groups plus `{path}`, `{name}` and `{stem}`.
- `when` only describes which modules a pack applies to in inventory summaries. `manifests`
  entries starting with a dot are suffix matches (for example `.csproj`).

Packs are hints: the agent verifies candidate surfaces in source and cites resolved evidence.
