"""Shared fixtures and backend builders for the contract suite.

A backend builder receives ``(base_settings, tmp_path)`` and returns a
:class:`ContractBackend` (sync or awaitable). The fixture is async so a builder
can perform async setup (e.g. create and migrate a temporary PostgreSQL
database for PG-12+) and pass a ``cleanup`` awaitable/callable that runs after
each test. Adding a backend means registering one builder in
``_BACKEND_BUILDERS``; the behavioral contracts themselves are not duplicated.
"""

from __future__ import annotations

import inspect
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, Optional, Union

import pytest


class ContractBackend:
    """Builds repositories for one backend against an isolated store."""

    name: str = ""

    def __init__(
        self,
        name: str,
        settings: Any,
        cleanup: Optional[Callable[[], Any]] = None,
    ) -> None:
        self.name = name
        self.settings = settings
        self._cleanup = cleanup

    def repo(self, entity: str) -> Any:
        """Resolve *entity*'s repository for this backend."""
        from authglow.repositories import dependencies as deps

        return deps._resolve(entity, self.settings)

    async def aclose(self) -> None:
        """Run the builder-supplied cleanup (no-op for the file backend)."""
        if self._cleanup is None:
            return
        result = self._cleanup()
        if inspect.isawaitable(result):
            await result


def _make_file_backend(base_settings, tmp_path: Path) -> ContractBackend:
    storage = tmp_path / "storage"
    settings = base_settings.model_copy(
        update={
            "storage_path": str(storage),
            "repository_backend": "file",
        }
    )
    return ContractBackend("file", settings)


_BuilderResult = Union[ContractBackend, Awaitable[ContractBackend]]
_BACKEND_BUILDERS: Dict[str, Callable[[Any, Path], _BuilderResult]] = {
    "file": _make_file_backend,
}


@pytest.fixture(params=sorted(_BACKEND_BUILDERS))
async def backend(request, test_settings, tmp_path):
    """Return an isolated ContractBackend (one per test / backend)."""
    builder = _BACKEND_BUILDERS[request.param]
    built = builder(test_settings, tmp_path)
    if inspect.isawaitable(built):
        built = await built
    try:
        yield built
    finally:
        await built.aclose()
