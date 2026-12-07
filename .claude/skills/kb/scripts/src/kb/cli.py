"""Command line interface for the AuthGlow knowledge base."""

from __future__ import annotations

import argparse
import json
import sys

from kb.config import ALL_SCOPES, Settings
from kb.embeddings import build_embed_model
from kb.eval import run_eval
from kb.search import MIN_CONFIDENT_SIMILARITY, SearchEngine, read_section
from kb.store import Store


def _configure_stdout() -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):  # pragma: no cover - non standard streams
        pass


def _engine(settings: Settings) -> SearchEngine:
    return SearchEngine(settings=settings, embed_model=build_embed_model(settings))


def _cmd_ingest(args: argparse.Namespace) -> int:
    settings = Settings.load()
    store = Store(settings=settings)
    report = store.ingest(full=args.full, show_progress=not args.quiet)
    if args.json:
        print(json.dumps(report.as_dict(), ensure_ascii=False, indent=2))
        return 0
    print(f"Index: {settings.index_dir}")
    print(f"Model: {settings.model_signature}")
    print(
        f"Added: {len(report.added)}  Updated: {len(report.updated)}  "
        f"Removed: {len(report.removed)}  Unchanged: {report.unchanged}"
    )
    for path in report.added:
        print(f"  + {path}")
    for path in report.updated:
        print(f"  ~ {path}")
    for path in report.removed:
        print(f"  - {path}")
    print(f"Chunks: {report.chunks} (embedded {report.embedded_chunks}) in {report.seconds:.1f}s")
    return 0


def _cmd_search(args: argparse.Namespace) -> int:
    settings = Settings.load()
    engine = _engine(settings)
    query = " ".join(args.query)
    hits = engine.search(
        query,
        scopes=args.scope,
        limit=args.limit,
        path_prefix=args.path_prefix,
    )
    if args.json:
        print(json.dumps(hits, ensure_ascii=False, indent=2))
        return 0
    if not hits:
        print("No results.")
        return 0
    for position, hit in enumerate(hits, start=1):
        heading = hit["heading"] or "(document)"
        print(
            f"{position}. {hit['path']}:{hit['line_start']}-{hit['line_end']} "
            f"[{hit['scope']}] {heading} "
            f"(rrf {hit['score']}, sim {hit['similarity']})"
        )
        print(_indent(hit["text"], 4))
        print()
    best = max(hit["similarity"] for hit in hits)
    if best < MIN_CONFIDENT_SIMILARITY:
        print(
            f"low confidence: best similarity {best:.2f} < {MIN_CONFIDENT_SIMILARITY}. "
            "The documentation may not cover this topic."
        )
    return 0


def _cmd_read(args: argparse.Namespace) -> int:
    settings = Settings.load()
    section = read_section(settings, args.path, heading=args.heading, max_chars=args.max_chars)
    if args.json:
        print(json.dumps(section, ensure_ascii=False, indent=2))
        return 0
    heading = section["heading"] or "(document)"
    print(f"{section['path']}:{section['line_start']}-{section['line_end']} {heading}")
    if section["truncated"]:
        print(f"[truncated at {args.max_chars} chars]")
    print()
    print(section["text"])
    return 0


def _cmd_stats(args: argparse.Namespace) -> int:
    settings = Settings.load()
    stats = Store(settings=settings).stats()
    if args.json:
        print(json.dumps(stats, ensure_ascii=False, indent=2))
        return 0
    print(f"Root: {stats['root']}")
    print(f"Index: {stats['index_dir']} ({stats['index_mb']} MB)")
    print(f"Model: {stats['model']}")
    print(f"Generated: {stats['generated_at']}")
    print(f"Files: {stats['files']}  Chunks: {stats['chunks']}")
    if stats["scopes"]:
        print("Chunks by scope:")
        for scope, count in stats["scopes"].items():
            print(f"  {scope:<18} {count}")
    return 0


def _cmd_eval(args: argparse.Namespace) -> int:
    settings = Settings.load()
    engine = _engine(settings)
    report = run_eval(engine, settings.eval_path, k=args.k)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0
    for result in report["results"]:
        status = f"rank {result['best_rank']}" if result["found"] else "MISS"
        print(f"[{result['id']}] {status}: {result['question']}")
        if not result["found"]:
            for path in result["top_paths"]:
                print(f"    - {path}")
    print()
    print(f"Recall@{report['k']}: {report['found']}/{report['total']} ({report['recall']:.0%})")
    return 0 if report["recall"] >= args.min_recall else 1


def _indent(text: str, spaces: int) -> str:
    prefix = " " * spaces
    return "\n".join(prefix + line for line in text.splitlines())


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="kb",
        description="Local LlamaIndex knowledge base for the AuthGlow documentation.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    ingest = subparsers.add_parser("ingest", help="Build or refresh the index.")
    ingest.add_argument("--full", action="store_true", help="Re-embed every file.")
    ingest.add_argument("--json", action="store_true", help="Machine readable output.")
    ingest.add_argument("--quiet", action="store_true", help="Hide progress bars.")
    ingest.set_defaults(func=_cmd_ingest)

    search = subparsers.add_parser("search", help="Hybrid search over the index.")
    search.add_argument("query", nargs="+", help="Natural language query.")
    search.add_argument(
        "--scope",
        action="append",
        choices=list(ALL_SCOPES),
        help="Restrict to a scope (repeatable). Defaults to every scope except archive/vapt.",
    )
    search.add_argument("--limit", type=int, default=8, help="Number of results.")
    search.add_argument("--path-prefix", default=None, help="Only paths starting with this prefix.")
    search.add_argument("--json", action="store_true", help="Machine readable output.")
    search.set_defaults(func=_cmd_search)

    stats = subparsers.add_parser("stats", help="Show index status.")
    stats.add_argument("--json", action="store_true", help="Machine readable output.")
    stats.set_defaults(func=_cmd_stats)

    read = subparsers.add_parser("read", help="Read a file or a heading section.")
    read.add_argument("path", help="Knowledge base path, e.g. docs/product/flows/dpop.md")
    read.add_argument("--heading", default=None, help="Heading title or heading path.")
    read.add_argument("--max-chars", type=int, default=12000, help="Output limit.")
    read.add_argument("--json", action="store_true", help="Machine readable output.")
    read.set_defaults(func=_cmd_read)

    evaluate = subparsers.add_parser("eval", help="Run the retrieval evaluation set.")
    evaluate.add_argument("--k", type=int, default=5, help="Cutoff for the hit rate.")
    evaluate.add_argument("--min-recall", type=float, default=0.8, help="Failure threshold.")
    evaluate.add_argument("--json", action="store_true", help="Machine readable output.")
    evaluate.set_defaults(func=_cmd_eval)

    return parser


def main(argv: list[str] | None = None) -> int:
    _configure_stdout()
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except (ValueError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
