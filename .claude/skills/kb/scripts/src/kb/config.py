"""Configuration, scope classification and source discovery for the knowledge base."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

KNOWLEDGE_FILES: tuple[str, ...] = ("AGENTS.md", "ARCHITECTURE.md")

# Historic or bulky material is indexed but excluded from search by default.
DEFAULT_EXCLUDED_SCOPES: frozenset[str] = frozenset({"project-archive", "project-vapt"})

ALL_SCOPES: tuple[str, ...] = (
    "root",
    "docs",
    "product",
    "internals",
    "project",
    "project-active",
    "project-analysis",
    "project-archive",
    "project-vapt",
)

EXCLUDED_DIR_NAMES: frozenset[str] = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        ".venv",
        "venv",
        "__pycache__",
        "node_modules",
        ".kb",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
    }
)

DEFAULT_EMBED_MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"


def scope_for(rel_path: str) -> str:
    """Map a repository-relative path to a coarse knowledge scope."""
    rel = rel_path.replace("\\", "/")
    if rel in KNOWLEDGE_FILES:
        return "root"
    parts = rel.split("/")
    if len(parts) < 2 or parts[0] != "docs":
        return "root"
    area = parts[1]
    if area == "product":
        return "product"
    if area == "internals":
        return "internals"
    if area == "project":
        if len(parts) >= 3 and parts[2] == "plans":
            if len(parts) >= 4 and parts[3] == "archive":
                return "project-archive"
            return "project-active"
        if len(parts) >= 3 and parts[2] == "vapt":
            return "project-vapt"
        if len(parts) >= 3 and parts[2] == "analysis":
            return "project-analysis"
        return "project"
    if len(parts) == 2:
        return "docs"
    return "docs"


def _find_root(start: Path) -> Path:
    for candidate in (start, *start.parents):
        if (candidate / "AGENTS.md").is_file() and (candidate / "docs").is_dir():
            return candidate
    raise RuntimeError(
        "Cannot locate the repository root: expected AGENTS.md and docs/ in a parent directory. "
        "Set KB_ROOT to override."
    )


@dataclass(frozen=True)
class Source:
    """A markdown file that belongs to the knowledge base."""

    rel: str
    path: Path
    scope: str

    @property
    def title(self) -> str:
        return Path(self.rel).stem.replace("-", " ").replace("_", " ")


@dataclass(frozen=True)
class Settings:
    """Runtime configuration for ingestion and retrieval."""

    root: Path
    index_dir: Path
    embed_provider: str = "fastembed"
    embed_model: str = DEFAULT_EMBED_MODEL
    embed_batch_size: int = 32
    chunk_size: int = 512
    chunk_overlap: int = 64
    vector_top_k: int = 20
    bm25_top_k: int = 20
    result_k: int = 8
    max_chunks_per_path: int = 2

    @classmethod
    def load(cls, root: Path | None = None) -> Settings:
        env_root = os.environ.get("KB_ROOT")
        resolved_root = Path(env_root).expanduser().resolve() if env_root else None
        if root is not None:
            resolved_root = root.expanduser().resolve()
        if resolved_root is None:
            resolved_root = _find_root(Path.cwd().resolve())

        env_index = os.environ.get("KB_INDEX_DIR")
        index_dir = Path(env_index).expanduser().resolve() if env_index else resolved_root / ".kb"

        return cls(
            root=resolved_root,
            index_dir=index_dir,
            embed_provider=os.environ.get("KB_EMBED_PROVIDER", "fastembed"),
            embed_model=os.environ.get("KB_EMBED_MODEL", DEFAULT_EMBED_MODEL),
            embed_batch_size=int(os.environ.get("KB_EMBED_BATCH_SIZE", "32")),
            chunk_size=int(os.environ.get("KB_CHUNK_SIZE", "512")),
            chunk_overlap=int(os.environ.get("KB_CHUNK_OVERLAP", "64")),
        )

    @property
    def model_signature(self) -> str:
        return f"{self.embed_provider}:{self.embed_model}"

    @property
    def model_dir(self) -> Path:
        override = os.environ.get("KB_MODEL_DIR")
        if override:
            return Path(override).expanduser().resolve()
        return self.index_dir / "models"

    @property
    def nodes_path(self) -> Path:
        return self.index_dir / "nodes.jsonl"

    @property
    def manifest_path(self) -> Path:
        return self.index_dir / "manifest.json"

    @property
    def eval_path(self) -> Path:
        return Path(__file__).resolve().parents[2] / "evals" / "questions.yaml"

    def sources(self) -> list[Source]:
        found: list[Source] = []
        for name in KNOWLEDGE_FILES:
            path = self.root / name
            if path.is_file():
                found.append(Source(rel=name, path=path, scope="root"))

        docs = self.root / "docs"
        if docs.is_dir():
            for path in docs.rglob("*.md"):
                if not path.is_file():
                    continue
                rel = path.relative_to(self.root).as_posix()
                if self._is_excluded(path):
                    continue
                found.append(Source(rel=rel, path=path, scope=scope_for(rel)))

        found.sort(key=lambda source: source.rel)
        return found

    def _is_excluded(self, path: Path) -> bool:
        try:
            parts = path.relative_to(self.root).parts
        except ValueError:
            return True
        return any(part in EXCLUDED_DIR_NAMES or part.startswith(".") for part in parts)

    def is_knowledge_path(self, rel_path: str) -> bool:
        rel = rel_path.replace("\\", "/").lstrip("/")
        if rel in KNOWLEDGE_FILES:
            return True
        if not rel.startswith("docs/"):
            return False
        candidate = (self.root / rel).resolve()
        docs_root = (self.root / "docs").resolve()
        return candidate.is_relative_to(docs_root) and candidate.suffix == ".md"

    def resolve_knowledge_path(self, rel_path: str) -> Path:
        rel = rel_path.replace("\\", "/").lstrip("/")
        if not self.is_knowledge_path(rel):
            raise ValueError(f"Not a knowledge base path: {rel_path}")
        candidate = (self.root / rel).resolve()
        if not candidate.is_file():
            raise ValueError(f"Knowledge file not found: {rel_path}")
        return candidate

    def default_scopes(self) -> tuple[str, ...]:
        return tuple(scope for scope in ALL_SCOPES if scope not in DEFAULT_EXCLUDED_SCOPES)


def parse_scopes(values: list[str] | None, include_excluded: bool = False) -> tuple[str, ...]:
    """Resolve CLI/tool scope arguments into a validated scope tuple."""
    if values:
        unknown = [value for value in values if value not in ALL_SCOPES]
        if unknown:
            raise ValueError(
                f"Unknown scope(s): {', '.join(unknown)}. Valid scopes: {', '.join(ALL_SCOPES)}"
            )
        return tuple(dict.fromkeys(values))
    if include_excluded:
        return ALL_SCOPES
    return tuple(scope for scope in ALL_SCOPES if scope not in DEFAULT_EXCLUDED_SCOPES)
