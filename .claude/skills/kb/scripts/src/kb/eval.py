"""Retrieval evaluation against a small, hand-written question set."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

from kb.search import SearchEngine


@dataclass
class QuestionResult:
    id: str
    question: str
    expected: list[str]
    best_rank: int | None
    top_paths: list[str]

    @property
    def found(self) -> bool:
        return self.best_rank is not None

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "question": self.question,
            "expected": self.expected,
            "best_rank": self.best_rank,
            "found": self.found,
            "top_paths": self.top_paths,
        }


def load_questions(path: Path) -> list[dict]:
    payload = yaml.safe_load(path.read_text(encoding="utf-8")) or []
    if not isinstance(payload, list):
        raise ValueError(f"Evaluation file must contain a list of questions: {path}")
    questions: list[dict] = []
    for index, item in enumerate(payload):
        if not isinstance(item, dict) or "question" not in item:
            raise ValueError(f"Invalid evaluation entry at index {index} in {path}")
        expected = item.get("expect") or []
        if isinstance(expected, str):
            expected = [expected]
        questions.append(
            {
                "id": str(item.get("id") or f"q{index + 1}"),
                "question": str(item["question"]),
                "expect": [str(value).replace("\\", "/") for value in expected],
            }
        )
    return questions


def run_eval(engine: SearchEngine, path: Path, k: int = 5) -> dict:
    questions = load_questions(path)
    results: list[QuestionResult] = []
    for item in questions:
        hits = engine.search(item["question"], limit=k)
        paths = [hit["path"] for hit in hits]
        best_rank: int | None = None
        for position, hit_path in enumerate(paths, start=1):
            if any(
                hit_path == expected or hit_path.endswith(expected) for expected in item["expect"]
            ):
                best_rank = position
                break
        results.append(
            QuestionResult(
                id=item["id"],
                question=item["question"],
                expected=item["expect"],
                best_rank=best_rank,
                top_paths=paths,
            )
        )

    found = sum(1 for result in results if result.found)
    total = len(results) or 1
    return {
        "k": k,
        "total": len(results),
        "found": found,
        "recall": round(found / total, 3),
        "results": [result.as_dict() for result in results],
    }
