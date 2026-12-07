# AuthGlow Knowledge Base

Local [LlamaIndex](https://docs.llamaindex.ai/) knowledge base over the repository
documentation. It indexes `docs/**/*.md`, `AGENTS.md` and `ARCHITECTURE.md`, and exposes
hybrid retrieval (vector + BM25) through a CLI. This directory is the engine of the
self-contained `kb` skill: `../../SKILL.md` holds the agent instructions, everything else
lives here.

All commands below run from the repository root.

## How it works

- **Chunking** — markdown is split by heading into contiguous sections; oversized sections
  are split further with overlap. Every chunk keeps `path`, `heading_path` and exact
  `line_start`/`line_end`, so answers can cite the source.
- **Embeddings** — FastEmbed (ONNX) with a multilingual model, so Italian questions can
  match English documentation. No API key, no `torch`, offline after the first download.
- **Store** — `nodes.jsonl` (text, metadata, embedding) plus `manifest.json` (per-file
  SHA-256). Re-ingestion only re-embeds changed files.
- **Retrieval** — vector index + BM25 over the same nodes, fused with reciprocal rank
  fusion. Historic material (`docs/project/plans/archive`, `docs/project/vapt`) is indexed
  but excluded from search by default.

## Setup

```powershell
uv sync --python 3.12 --project .claude/skills/kb/scripts
uv run --project .claude/skills/kb/scripts kb ingest
uv run --project .claude/skills/kb/scripts kb stats
uv run --project .claude/skills/kb/scripts kb eval
```

The first `ingest` downloads the embedding model into `<repo>/.kb/models` (a few hundred
MB, one time). The index itself lives in `<repo>/.kb/` and is gitignored.

## CLI

```powershell
uv run --project .claude/skills/kb/scripts kb ingest            # incremental
uv run --project .claude/skills/kb/scripts kb ingest --full     # rebuild everything
uv run --project .claude/skills/kb/scripts kb search "come funziona il device flow"
uv run --project .claude/skills/kb/scripts kb search "rbac permissions" --scope internals --json
uv run --project .claude/skills/kb/scripts kb read docs/product/flows/dpop.md --heading "DPoP"
uv run --project .claude/skills/kb/scripts kb stats
uv run --project .claude/skills/kb/scripts kb eval --k 5
```

Measured on this repository (55 files, 1350 chunks):

| Operation | Time |
|---|---|
| First ingest (model download excluded) | ~25 s |
| Incremental no-op ingest | ~2 s end to end (0.2 s of work) |
| Warm search | 30-60 ms |
| `kb eval` (10 questions, recall@5) | 10/10 |
| Index size | 6.6 MB |

The first search in a fresh process takes ~2 s because the vector index is built from the
persisted nodes. Long-lived clients (MCP server) pay it only once.

Useful environment variables:

| Variable | Default | Purpose |
|---|---|---|
| `KB_ROOT` | auto-detected | Repository root containing `AGENTS.md` and `docs/` |
| `KB_INDEX_DIR` | `<root>/.kb` | Index location |
| `KB_MODEL_DIR` | `<root>/.kb/models` | Embedding model cache |
| `KB_EMBED_PROVIDER` | `fastembed` | `fastembed` or `openai` |
| `KB_EMBED_MODEL` | `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` | Embedding model |
| `KB_CHUNK_SIZE` / `KB_CHUNK_OVERLAP` | `512` / `64` | Chunking budget in tokens |

### Choosing the embedding model

| Model | Size | Notes |
|---|---|---|
| `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` | 384 dim | Default. Fast CPU ingest, Italian queries supported. |
| `sentence-transformers/paraphrase-multilingual-mpnet-base-v2` | 768 dim | Better Italian recall, ~5 min ingest on CPU. |
| `BAAI/bge-small-en-v1.5` | 384 dim | Best English-only option, fails on Italian queries. |
| `intfloat/multilingual-e5-large` | 1024 dim | Highest quality, ~2.2 GB model, slow on CPU. |

The corpus is English, so Italian questions are best served by searching with English
keywords; the `kb` skill instructs the agent to do so when the first query is weak.

### Switching embedding provider

For English-only queries `BAAI/bge-small-en-v1.5` is stronger and smaller. To use OpenAI:

```powershell
uv sync --extra openai --project .claude/skills/kb/scripts
$env:KB_EMBED_PROVIDER = "openai"
$env:KB_EMBED_MODEL = "text-embedding-3-small"
uv run --project .claude/skills/kb/scripts kb ingest --full   # full rebuild required
```

## Confidence

Search output includes a `low_confidence` signal derived from the best vector similarity
(the CLI prints a `low confidence` line when the best similarity is below 0.35). When it
fires, the index probably has no real coverage, and the skill instructs the agent to say
so instead of forcing an answer. Results are capped at two chunks per document so a single
long file cannot crowd out the rest of the ranking.

## Maintenance

- The index is disposable: delete `.kb/nodes.jsonl` and `manifest.json` (or run
  `kb ingest --full`) to rebuild.
- If a file was removed, the next incremental ingest drops its chunks.
- Changing the embedding model invalidates previous vectors; the manifest detects this and
  forces a full rebuild.
- `kb eval` must stay at recall ≥ 0.8 on `evals/questions.yaml`; a drop usually means
  chunking or scope regressions.
