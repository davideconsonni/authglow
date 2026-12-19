"""Shared fixtures and backend builders for the contract suite."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Dict

import pytest


class ContractBackend:
    """Builds repositories for one backend against an isolated store."""

    name: str = ""

    def __init__(self, name: str, settings: Any) -> None:
        self.name = name
        self.settings = settings

    def repo(self, entity: str) -> Any:
        """Resolve *entity*'s repository for this backend."""
        from authglow.repositories import dependencies as deps

        return deps._resolve(entity, self.settings)


def _make_file_backend(base_settings, tmp_path: Path) -> ContractBackend:
    storage = tmp_path / "storage"
    settings = base_settings.model_copy(
        update={
            "storage_path": str(storage),
            "repository_backend": "file",
        }
    )
    return ContractBackend("file", settings)


_BACKEND_BUILDERS: Dict[str, Callable[[Any, Path], ContractBackend]] = {
    "file": _make_file_backend,
}


@pytest.fixture(params=sorted(_BACKEND_BUILDERS))
def backend(request, test_settings, tmp_path):
    """Return an isolated ContractBackend (one per test / backend)."""
    return _BACKEND_BUILDERS[request.param](test_settings, tmp_path)
