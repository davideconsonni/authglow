from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from llama_index.core.embeddings import MockEmbedding

from kb.config import Settings
from kb.store import Store


def make_settings(root: Path) -> Settings:
    return Settings(
        root=root,
        index_dir=root / ".kb",
        embed_provider="mock",
        embed_model="mock",
        embed_batch_size=8,
        chunk_size=120,
        chunk_overlap=20,
    )


def seed(root: Path) -> None:
    docs = root / "docs" / "internals"
    docs.mkdir(parents=True)
    (root / "AGENTS.md").write_text("# Agents\n\nRoot guidance.\n", encoding="utf-8")
    (docs / "architecture.md").write_text(
        "# Architecture\n\n" + "\n\n".join("Detail paragraph " * 20 for _ in range(4)),
        encoding="utf-8",
    )


def build_store(root: Path) -> Store:
    settings = make_settings(root)
    return Store(settings=settings, embed_model=MockEmbedding(embed_dim=8))


def test_incremental_ingest_lifecycle(tmp_path: Path) -> None:
    seed(tmp_path)
    store = build_store(tmp_path)

    first = store.ingest(show_progress=False)
    assert first.added == ["AGENTS.md", "docs/internals/architecture.md"]
    assert first.updated == [] and first.removed == []
    assert first.chunks == len(store.load_nodes()) > 0
    assert first.embedded_chunks == first.chunks

    second = store.ingest(show_progress=False)
    assert second.unchanged == 2
    assert second.embedded_chunks == 0
    assert second.added == [] and second.updated == []

    architecture = tmp_path / "docs" / "internals" / "architecture.md"
    architecture.write_text(
        architecture.read_text(encoding="utf-8") + "\n\n## New section\n\nNew body.\n",
        encoding="utf-8",
    )
    third = store.ingest(show_progress=False)
    assert third.updated == ["docs/internals/architecture.md"]
    assert third.embedded_chunks > 0
    assert any(
        node.metadata.get("heading_path", "").endswith("New section") for node in store.load_nodes()
    )

    architecture.unlink()
    fourth = store.ingest(show_progress=False)
    assert fourth.removed == ["docs/internals/architecture.md"]
    assert all(
        node.metadata["path"] != "docs/internals/architecture.md" for node in store.load_nodes()
    )


def test_metadata_and_stats(tmp_path: Path) -> None:
    seed(tmp_path)
    store = build_store(tmp_path)
    store.ingest(show_progress=False)

    nodes = store.load_nodes()
    sample = nodes[0]
    assert sample.embedding is not None
    assert len(sample.embedding) == 8
    assert sample.metadata["path"] in {"AGENTS.md", "docs/internals/architecture.md"}
    assert int(sample.metadata["line_start"]) >= 1
    assert int(sample.metadata["line_end"]) >= int(sample.metadata["line_start"])

    stats = store.stats()
    assert stats["files"] == 2
    assert stats["chunks"] == len(nodes)
    assert stats["model"] == "mock:mock"
    assert set(stats["scopes"]) == {"root", "internals"}


def test_model_change_forces_rebuild(tmp_path: Path) -> None:
    seed(tmp_path)
    build_store(tmp_path).ingest(show_progress=False)

    settings = make_settings(tmp_path)
    settings = replace(settings, embed_model="other")
    report = Store(settings=settings, embed_model=MockEmbedding(embed_dim=16)).ingest(
        show_progress=False
    )
    assert report.unchanged == 0
    assert report.embedded_chunks == report.chunks
    assert Store(settings=settings, embed_model=MockEmbedding(embed_dim=16)).stats()["model"] == (
        "mock:other"
    )
