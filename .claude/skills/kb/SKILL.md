---
name: kb
description: Query and maintain AuthGlow's documentation knowledge base (docs/, AGENTS.md, ARCHITECTURE.md) with local LlamaIndex hybrid search. Use for questions about architecture, conventions, OAuth2/OIDC flows, repository pattern, RBAC, claim policy, audit logging, deployment, "where is X documented", "dove è documentato", "come funziona", "architettura". Also use to refresh the index ("aggiorna l'indice", "reindicizza", "kb ingest"), check its status ("stato indice", "quanti chunk", "che modello") or evaluate retrieval. Returns snippets cited as path:line.
---

# AuthGlow knowledge base

This skill is self-contained: the Python project, evaluation set and tests live in
`scripts/` next to this file. The search index is generated at `.kb/` in the repository
root (gitignored). Python 3.12 and `uv` are required; `uv run` installs the environment on
first use. Everything runs locally through the CLI: no server or host configuration is
required.

**The user never runs these commands.** You run them with the shell tool and report the
result. If the environment or the index is missing, bootstrap it yourself (see
[references/maintenance.md](references/maintenance.md)) instead of asking the user to do
it.

## Commands

Run from the repository root. If the skill is installed globally, replace
`.claude/skills/kb` with `~/.claude/skills/kb`.

Search:

```bash
uv run --project .claude/skills/kb/scripts kb search "device authorization polling" --limit 6
```

Read a full section found in the results:

```bash
uv run --project .claude/skills/kb/scripts kb read docs/product/flows/device-authorization.md --heading "Device Authorization Grant (RFC 8628)"
```

Refresh the index after documentation changes:

```bash
uv run --project .claude/skills/kb/scripts kb ingest
```

Status and retrieval evaluation:

```bash
uv run --project .claude/skills/kb/scripts kb stats
uv run --project .claude/skills/kb/scripts kb eval --k 5
```

Every command accepts `--json`.

## Maintenance requests

The same skill handles index maintenance: run the command yourself and report the result.

| User asks | Action |
|---|---|
| "aggiorna l'indice", "reindicizza", "i risultati sono vecchi" | `kb ingest`, then report added / updated / removed and total chunks |
| "rebuild completo" or the embedding model changed | `kb ingest --full` |
| "stato dell'indice", "quanti chunk", "che modello usi" | `kb stats` |
| "la ricerca funziona?" / regression check | `kb eval --k 5` (must stay ≥ 0.8; currently 10/10) |

Do not reindex while answering a normal question. Ingest only when the user explicitly
asks, or when a document edited in this session makes the answer stale — and say that you
refreshed the index.

## Workflow

1. Search with 5-12 specific keywords. The corpus is English: if an Italian query returns
   weak results, translate it and search again.
2. Read the full section when the snippet is not enough.
3. Answer in the user's language and cite every claim as `path:line`, for example
   `docs/internals/architecture/rbac-authorization.md:42`.
4. If the CLI prints `low confidence` (best similarity below 0.35) or the hits are
   off-topic, say that the documentation does not cover the topic, then fall back to
   `rg`/`grep` plus reading the files. Never invent documentation.
5. For "how does it work" questions prefer hits under `docs/product/` and
   `docs/internals/`. `docs/project/plans/active` is task tracking, not a behavior
   reference.
6. `docs/project/plans/archive` and `docs/project/vapt` are indexed but excluded from
   search by default. Add `--scope project-archive` or `--scope project-vapt` only when
   the user explicitly asks about historical plans or past audits.

## Options

| Flag | Meaning |
|---|---|
| `--scope` | Repeatable. `root`, `docs`, `product`, `internals`, `project`, `project-active`, `project-analysis`, `project-archive`, `project-vapt` |
| `--limit` | Number of results (default 8) |
| `--path-prefix` | Restrict results to a path prefix |
| `--heading` | (`read` only) section title or full heading path |
| `--json` | Machine-readable output |

## Freshness

The index is a snapshot. After editing any documentation file run `kb ingest`
(incremental, about 2 seconds). If `kb stats` reports 0 chunks, the index does not exist:
run `kb ingest` once. The first run creates the environment and downloads the embedding
model, which can take a minute; do it silently and then answer.

Setup, embedding options and troubleshooting: [references/maintenance.md](references/maintenance.md).
