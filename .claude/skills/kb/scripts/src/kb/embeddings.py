"""Embedding model factory.

FastEmbed (ONNX) is the default: no API key, no torch, fully offline after the
first model download. Set ``KB_EMBED_PROVIDER=openai`` to switch.
"""

from __future__ import annotations

from llama_index.core.embeddings import BaseEmbedding

from kb.config import Settings


def build_embed_model(settings: Settings) -> BaseEmbedding:
    provider = settings.embed_provider.lower()
    if provider == "fastembed":
        from llama_index.embeddings.fastembed import FastEmbedEmbedding

        settings.model_dir.mkdir(parents=True, exist_ok=True)
        return FastEmbedEmbedding(
            model_name=settings.embed_model,
            cache_dir=str(settings.model_dir),
            embed_batch_size=settings.embed_batch_size,
        )
    if provider == "openai":
        try:
            from llama_index.embeddings.openai import OpenAIEmbedding
        except ImportError as exc:  # pragma: no cover - optional dependency
            raise RuntimeError(
                "OpenAI embeddings require the optional dependency: "
                "uv sync --extra openai (and OPENAI_API_KEY)."
            ) from exc
        return OpenAIEmbedding(
            model=settings.embed_model,
            embed_batch_size=settings.embed_batch_size,
        )
    raise RuntimeError(
        f"Unsupported embedding provider '{settings.embed_provider}'. Use 'fastembed' or 'openai'."
    )
