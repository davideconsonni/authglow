"""Persistent node store with incremental ingestion."""

from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from llama_index.core.embeddings import BaseEmbedding
from llama_index.core.schema import TextNode

from kb.config import Settings, Source
from kb.loader import chunk_markdown, read_markdown

MANIFEST_VERSION = 1
METADATA_KEYS = (
    "path",
    "scope",
    "title",
    "heading_path",
    "line_start",
    "line_end",
    "ordinal",
    "mtime",
    "sha256",
)


@dataclass
class IngestReport:
    added: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    unchanged: int = 0
    chunks: int = 0
    embedded_chunks: int = 0
    seconds: float = 0.0
    model: str = ""

    def as_dict(self) -> dict:
        return {
            "added": self.added,
            "updated": self.updated,
            "removed": self.removed,
            "unchanged": self.unchanged,
            "chunks": self.chunks,
            "embedded_chunks": self.embedded_chunks,
            "seconds": round(self.seconds, 1),
            "model": self.model,
        }


@dataclass
class Store:
    settings: Settings
    embed_model: BaseEmbedding | None = None

    def _get_embed_model(self) -> BaseEmbedding:
        if self.embed_model is None:
            from kb.embeddings import build_embed_model

            self.embed_model = build_embed_model(self.settings)
        return self.embed_model

    def ingest(self, full: bool = False, show_progress: bool = True) -> IngestReport:
        started = time.perf_counter()
        report = IngestReport(model=self.settings.model_signature)

        sources = self.settings.sources()
        manifest = self._read_manifest()
        same_model = manifest.get("model") == self.settings.model_signature
        previous_files: dict[str, dict] = (
            manifest.get("files", {}) if same_model and not full else {}
        )
        previous_nodes = self.load_nodes() if previous_files else []

        nodes_by_path: dict[str, list[TextNode]] = {}
        for node in previous_nodes:
            nodes_by_path.setdefault(node.metadata["path"], []).append(node)

        nodes: list[TextNode] = []
        files_manifest: dict[str, dict] = {}

        for source in sources:
            raw = source.path.read_bytes()
            digest = hashlib.sha256(raw).hexdigest()
            previous = previous_files.get(source.rel)

            if previous and previous.get("sha256") == digest:
                reused = nodes_by_path.get(source.rel)
                if reused:
                    report.unchanged += 1
                    nodes.extend(reused)
                    files_manifest[source.rel] = previous
                    continue

            if previous:
                report.updated.append(source.rel)
            else:
                report.added.append(source.rel)

            file_nodes = self._build_nodes(source=source, digest=digest)
            nodes.extend(file_nodes)
            files_manifest[source.rel] = {
                "sha256": digest,
                "mtime": int(source.path.stat().st_mtime),
                "scope": source.scope,
                "chunks": len(file_nodes),
                "title": source.title,
            }

        report.removed = sorted(set(previous_files) - set(files_manifest))

        changed = bool(report.added or report.updated or report.removed or full)
        pending = [node for node in nodes if node.embedding is None]
        if pending:
            report.embedded_chunks = len(pending)
            vectors = self._get_embed_model().get_text_embedding_batch(
                [node.text for node in pending], show_progress=show_progress
            )
            for node, vector in zip(pending, vectors, strict=True):
                node.embedding = vector

        if changed or pending:
            self._write_nodes(nodes)
            self._write_manifest(files_manifest, chunks=len(nodes))

        report.chunks = len(nodes)
        report.seconds = time.perf_counter() - started
        return report

    def load_nodes(self) -> list[TextNode]:
        path = self.settings.nodes_path
        if not path.is_file():
            return []
        nodes: list[TextNode] = []
        with path.open("r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                row = json.loads(line)
                node = TextNode(
                    id_=row["id"],
                    text=row["text"],
                    metadata=row["metadata"],
                )
                node.embedding = row.get("embedding")
                self._configure_node(node)
                nodes.append(node)
        return nodes

    def file_manifest(self) -> dict:
        return self._read_manifest()

    def stats(self) -> dict:
        manifest = self._read_manifest()
        files = manifest.get("files", {})
        scopes: dict[str, int] = {}
        for entry in files.values():
            scope = entry.get("scope", "unknown")
            scopes[scope] = scopes.get(scope, 0) + entry.get("chunks", 0)
        index_size = 0
        if self.settings.nodes_path.is_file():
            index_size = self.settings.nodes_path.stat().st_size
        return {
            "root": str(self.settings.root),
            "index_dir": str(self.settings.index_dir),
            "model": manifest.get("model"),
            "generated_at": manifest.get("generated_at"),
            "files": len(files),
            "chunks": manifest.get("chunks", 0),
            "scopes": dict(sorted(scopes.items())),
            "index_mb": round(index_size / (1024 * 1024), 2),
            "model_dir": str(self.settings.model_dir),
        }

    def _build_nodes(self, source: Source, digest: str) -> list[TextNode]:
        text = read_markdown(source.path)
        chunks = chunk_markdown(
            text,
            chunk_size=self.settings.chunk_size,
            chunk_overlap=self.settings.chunk_overlap,
        )
        mtime = int(source.path.stat().st_mtime)
        nodes: list[TextNode] = []
        for chunk in chunks:
            node_id = hashlib.sha256(
                f"{source.rel}|{chunk.heading_path}|{chunk.ordinal}".encode()
            ).hexdigest()[:24]
            metadata = {
                "path": source.rel,
                "scope": source.scope,
                "title": source.title,
                "heading_path": chunk.heading_path,
                "line_start": chunk.line_start,
                "line_end": chunk.line_end,
                "ordinal": chunk.ordinal,
                "mtime": mtime,
                "sha256": digest[:12],
            }
            prefix = f"[{source.rel}]"
            if chunk.heading_path:
                prefix = f"{prefix} {chunk.heading_path}"
            node = TextNode(
                id_=node_id,
                text=f"{prefix}\n\n{chunk.text}",
                metadata=metadata,
            )
            self._configure_node(node)
            nodes.append(node)
        return nodes

    @staticmethod
    def _configure_node(node: TextNode) -> None:
        node.excluded_embed_metadata_keys = list(METADATA_KEYS)
        node.excluded_llm_metadata_keys = list(METADATA_KEYS)

    def _read_manifest(self) -> dict:
        path = self.settings.manifest_path
        if not path.is_file():
            return {}
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return {}

    def _write_nodes(self, nodes: list[TextNode]) -> None:
        self.settings.index_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.settings.nodes_path.with_suffix(".jsonl.tmp")
        with tmp.open("w", encoding="utf-8", newline="\n") as handle:
            for node in nodes:
                embedding = node.embedding
                if embedding:
                    embedding = [round(value, 6) for value in embedding]
                row = {
                    "id": node.node_id,
                    "text": node.text,
                    "metadata": node.metadata,
                    "embedding": embedding,
                }
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")
        os.replace(tmp, self.settings.nodes_path)

    def _write_manifest(self, files: dict[str, dict], *, chunks: int) -> None:
        self.settings.index_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": MANIFEST_VERSION,
            "model": self.settings.model_signature,
            "chunk_size": self.settings.chunk_size,
            "chunk_overlap": self.settings.chunk_overlap,
            "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "files": dict(sorted(files.items())),
            "chunks": chunks,
        }
        tmp = self.settings.manifest_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, self.settings.manifest_path)


def manifest_signature(path: Path) -> tuple[int, int] | None:
    """Return (mtime_ns, size) so long-lived processes can detect a new index."""
    if not path.is_file():
        return None
    stat = path.stat()
    return stat.st_mtime_ns, stat.st_size
