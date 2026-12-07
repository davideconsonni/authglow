"""Hybrid retrieval (vector + BM25) over the persisted node store."""

from __future__ import annotations

import re
from dataclasses import dataclass

from llama_index.core import VectorStoreIndex
from llama_index.core.embeddings import BaseEmbedding
from llama_index.core.llms import MockLLM
from llama_index.core.retrievers import QueryFusionRetriever, VectorIndexRetriever
from llama_index.core.retrievers.fusion_retriever import FUSION_MODES
from llama_index.core.schema import TextNode
from llama_index.retrievers.bm25 import BM25Retriever

from kb.config import Settings, parse_scopes
from kb.loader import Section, parse_markdown, read_markdown
from kb.store import Store, manifest_signature

MAX_SNIPPET_CHARS = 1600
MIN_CONFIDENT_SIMILARITY = 0.35


@dataclass
class SearchEngine:
    settings: Settings
    embed_model: BaseEmbedding

    def __post_init__(self) -> None:
        self._nodes: list[TextNode] = []
        self._signature: tuple[int, int] | None = None
        self._retrievers: dict[tuple[tuple[str, ...], int], QueryFusionRetriever] = {}
        self._vector_retrievers: dict[tuple[tuple[str, ...], int], VectorIndexRetriever] = {}

    def _ensure_fresh(self) -> None:
        signature = manifest_signature(self.settings.nodes_path)
        if signature == self._signature:
            return
        store = Store(self.settings, self.embed_model)
        self._nodes = store.load_nodes()
        self._signature = signature
        self._retrievers.clear()
        self._vector_retrievers.clear()

    def _retriever(self, scopes: tuple[str, ...], limit: int) -> QueryFusionRetriever:
        key = (scopes, limit)
        cached = self._retrievers.get(key)
        if cached is not None:
            return cached

        nodes = [node for node in self._nodes if node.metadata.get("scope") in scopes]
        if not nodes:
            raise RuntimeError(
                f"No indexed chunks for scope(s): {', '.join(scopes)}. Run `kb ingest` first."
            )

        index = VectorStoreIndex(nodes, embed_model=self.embed_model, show_progress=False)
        vector_retriever = VectorIndexRetriever(
            index=index, similarity_top_k=self.settings.vector_top_k
        )
        bm25_retriever = BM25Retriever.from_defaults(
            nodes=nodes, similarity_top_k=self.settings.bm25_top_k
        )
        fusion = QueryFusionRetriever(
            retrievers=[vector_retriever, bm25_retriever],
            llm=MockLLM(),
            similarity_top_k=limit,
            mode=FUSION_MODES.RECIPROCAL_RANK,
            num_queries=1,
            use_async=False,
            verbose=False,
        )
        self._retrievers[key] = fusion
        self._vector_retrievers[key] = vector_retriever
        return fusion

    def search(
        self,
        query: str,
        *,
        scopes: list[str] | None = None,
        limit: int | None = None,
        path_prefix: str | None = None,
    ) -> list[dict]:
        query = query.strip()
        if not query:
            raise ValueError("Query must not be empty.")

        self._ensure_fresh()
        resolved_scopes = parse_scopes(scopes)
        resolved_limit = max(1, min(limit or self.settings.result_k, 25))
        fusion_limit = max(resolved_limit * 3, self.settings.result_k)
        retriever = self._retriever(resolved_scopes, fusion_limit)
        results = retriever.retrieve(query)

        vector_retriever = self._vector_retrievers[(resolved_scopes, fusion_limit)]
        similarities = {
            node_with_score.node.node_id: float(node_with_score.score or 0.0)
            for node_with_score in vector_retriever.retrieve(query)
        }

        seen: set[str] = set()
        items: list[dict] = []
        per_path: dict[str, int] = {}
        for node_with_score in results:
            node = node_with_score.node
            if node.node_id in seen:
                continue
            seen.add(node.node_id)
            metadata = node.metadata
            path = str(metadata.get("path", ""))
            if path_prefix and not path.startswith(path_prefix):
                continue
            if per_path.get(path, 0) >= self.settings.max_chunks_per_path:
                continue
            per_path[path] = per_path.get(path, 0) + 1
            items.append(
                {
                    "path": path,
                    "heading": metadata.get("heading_path", ""),
                    "line_start": int(metadata.get("line_start", 0)),
                    "line_end": int(metadata.get("line_end", 0)),
                    "scope": metadata.get("scope", ""),
                    "score": round(float(node_with_score.score or 0.0), 5),
                    "similarity": round(similarities.get(node.node_id, 0.0), 4),
                    "text": _snippet(node.text),
                }
            )
            if len(items) >= resolved_limit:
                break
        return items

    def read_section(self, path: str, heading: str | None = None, max_chars: int = 12000) -> dict:
        return read_section(self.settings, path, heading=heading, max_chars=max_chars)

    def stats(self) -> dict:
        return Store(self.settings, self.embed_model).stats()


def read_section(
    settings: Settings, path: str, heading: str | None = None, max_chars: int = 12000
) -> dict:
    resolved = settings.resolve_knowledge_path(path)
    text = read_markdown(resolved)
    metadata, sections = parse_markdown(text)

    if heading:
        section = _match_section(sections, heading)
        if section is None:
            available = [item.heading_path for item in sections if item.heading_path][:20]
            raise ValueError(
                f"Section '{heading}' not found in {path}. "
                f"Available sections: {'; '.join(available)}"
            )
        body = section.text
        line_start = section.start_line
        line_end = section.end_line
        heading_path = section.heading_path
    else:
        body = text
        line_start = 1
        line_end = max(1, text.count("\n") + 1)
        heading_path = ""

    truncated = len(body) > max_chars
    return {
        "path": path.replace("\\", "/").lstrip("/"),
        "heading": heading_path,
        "line_start": line_start,
        "line_end": line_end,
        "frontmatter": metadata or {},
        "truncated": truncated,
        "text": body[:max_chars],
    }


def _snippet(text: str) -> str:
    if len(text) <= MAX_SNIPPET_CHARS:
        return text
    return text[:MAX_SNIPPET_CHARS].rstrip() + "\n[...]"


def _normalize_heading(value: str) -> str:
    value = value.replace("\\", "/").strip().lower()
    value = re.sub(r"\s*/\s*", " / ", value)
    value = re.sub(r"\s+", " ", value)
    return value


def _match_section(sections: list[Section], heading: str) -> Section | None:
    target = _normalize_heading(heading)
    exact = [s for s in sections if _normalize_heading(s.heading_path) == target]
    if exact:
        return max(exact, key=lambda section: len(section.text))
    suffix = [
        s
        for s in sections
        if s.heading_path and _normalize_heading(s.heading_path).endswith(target)
    ]
    if suffix:
        return max(suffix, key=lambda section: len(section.text))
    contains = [s for s in sections if target and target in _normalize_heading(s.heading_path)]
    if contains:
        return max(contains, key=lambda section: len(section.text))
    return None
