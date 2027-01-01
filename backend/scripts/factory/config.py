"""Single configuration file for factory model, timeouts and limits."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

CONFIG_PATH = Path(__file__).with_name("config.json")


@dataclass(frozen=True)
class FactoryConfig:
    agent: str
    model: str
    max_repairs: int
    initial_timeout_seconds: int
    repair_timeout_seconds: int
    gate_timeout_seconds: int
    review_timeout_seconds: int
    batch_max_minutes: int
    job_timeouts_minutes: dict[str, int]

    def timeout_for(self, kind: str) -> int:
        if kind == "repair":
            return self.repair_timeout_seconds
        return self.initial_timeout_seconds


def load_config(path: Path = CONFIG_PATH) -> FactoryConfig:
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return FactoryConfig(
        agent=str(data["agent"]),
        model=str(data["model"]),
        max_repairs=int(data["max_repairs"]),
        initial_timeout_seconds=int(data["initial_timeout_seconds"]),
        repair_timeout_seconds=int(data["repair_timeout_seconds"]),
        gate_timeout_seconds=int(data["gate_timeout_seconds"]),
        review_timeout_seconds=int(data.get("review_timeout_seconds", 600)),
        batch_max_minutes=int(data["batch_max_minutes"]),
        job_timeouts_minutes={
            str(key): int(value)
            for key, value in dict(data.get("job_timeouts_minutes") or {}).items()
        },
    )


CONFIG = load_config()
