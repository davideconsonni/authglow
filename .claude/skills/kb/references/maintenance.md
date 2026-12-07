# Knowledge base maintenance

## Layout

```text
.claude/skills/kb/
├── SKILL.md
├── references/maintenance.md
└── scripts/                    # self-contained uv project (Python 3.12)
    ├── pyproject.toml
    ├── uv.lock
    ├── README.md
    ├── evals/questions.yaml
    ├── src/kb/                 # config, loader, store, search, cli, eval, mcp
    └── tests/
```

The index lives at `<repo>/.kb/`: `nodes.jsonl`, `manifest.json` and `models/`. It is
disposable and gitignored.

## First setup

```bash
uv sync --python 3.12 --project .claude/skills/kb/scripts
uv run --project .claude/skills/kb/scripts kb ingest
```

The first ingest downloads the embedding model into `.kb/models` (one time, a few hundred
MB). Nothing else is required.

## Ingestion

```bash
uv run --project .claude/skills/kb/scripts kb ingest          # incremental, hash based
uv run --project .claude/skills/kb/scripts kb ingest --full   # re-embed everything
```

Changing `KB_EMBED_MODEL` invalidates the vectors; the manifest detects it and forces a
full rebuild on the next ingest.

## Configuration

| Variable | Default |
|---|---|
| `KB_ROOT` | auto-detected repository root |
| `KB_INDEX_DIR` | `<repo>/.kb` |
| `KB_MODEL_DIR` | `<repo>/.kb/models` |
| `KB_EMBED_PROVIDER` | `fastembed` (or `openai`) |
| `KB_EMBED_MODEL` | `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` |
| `KB_EMBED_BATCH_SIZE` | `32` |
| `KB_CHUNK_SIZE` / `KB_CHUNK_OVERLAP` | `512` / `64` |

Embedding models supported by FastEmbed and useful here:

| Model | Size | Notes |
|---|---|---|
| `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` | 384 dim | Default. Fast CPU ingest, Italian queries supported. |
| `sentence-transformers/paraphrase-multilingual-mpnet-base-v2` | 768 dim | Better Italian recall, about 5 minutes ingest on CPU. |
| `BAAI/bge-small-en-v1.5` | 384 dim | Best English-only option, fails on Italian queries. |
| `intfloat/multilingual-e5-large` | 1024 dim | Highest quality, about 2.2 GB, slow on CPU. |

For OpenAI instead of local embeddings:

```bash
uv sync --extra openai --project .claude/skills/kb/scripts
export KB_EMBED_PROVIDER=openai
export KB_EMBED_MODEL=text-embedding-3-small
uv run --project .claude/skills/kb/scripts kb ingest --full
```

## Evaluation and tests

```bash
uv run --project .claude/skills/kb/scripts kb eval --k 5
uv run --project .claude/skills/kb/scripts pytest
uv run --project .claude/skills/kb/scripts ruff check src tests
```

`kb eval` must report recall ≥ 0.8 on `evals/questions.yaml`. When a real question is
answered badly, add it to that file with the expected path; it becomes a regression test.

## Troubleshooting

- **`No indexed chunks`**: the index is empty, run `kb ingest`.
- **Stale results after edits**: run `kb ingest`; a new process always reads the latest
  `manifest.json`.
- **Wrong language hits**: search in English; the corpus is English even when the
  question is Italian.
