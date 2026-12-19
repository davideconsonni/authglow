"""Explicit keyring bootstrap (PG-01).

The JWT keyring is a **file/fsspec** dependency independent of
``Settings.repository_backend`` (decision D1). Startup calls
:func:`bootstrap_keyring` from the FastAPI lifespan; ``Settings`` no
longer touches the keyring during instantiation, so selecting a future
repository backend cannot break the keystore.

``get_or_generate_keyring`` is the legacy synchronous helper (used by
tests and tooling): it resolves the repository directly from
``keys_dir`` and runs the async bootstrap with the same loop-preserving
fallback as before.
"""

import asyncio
import contextlib
from typing import TYPE_CHECKING, Any, Coroutine

if TYPE_CHECKING:
    from authglow.core.config import Settings


async def bootstrap_keyring(settings: "Settings") -> None:
    """Ensure the keyring exists and auto-rotate it when due.

    Uses the public :class:`KeyStoreRepository` protocol only, so the
    keystore stays decoupled from the selected repository backend.
    """
    from authglow.repositories.dependencies import get_keystore_repository

    repository = get_keystore_repository(settings=settings)
    await repository.bootstrap_if_missing(secret_key=settings.secret_key)
    if getattr(settings, "jwt_auto_rotate", True):
        await repository.auto_rotate_if_needed(
            secret_key=settings.secret_key,
            rotation_days=settings.jwt_key_rotation_days,
        )


def bootstrap_keyring_sync(settings: "Settings") -> None:
    """Synchronous facade of :func:`bootstrap_keyring` for fixtures.

    Preserves the calling thread's current event loop (if any) around
    ``asyncio.run`` and falls back to a worker thread when a loop is
    already running, matching the historical ``Settings`` bootstrap
    behaviour.
    """
    _run_sync(bootstrap_keyring(settings))


def get_or_generate_keyring(
    keys_dir: str,
    secret_key: str,
    rotation_days: int = 90,
    auto_rotate: bool = True,
    key_size: int = 2048,
) -> None:
    """Ensure the RSA keyring exists in *keys_dir* (legacy sync API).

    Kept for tests and external callers; application startup uses
    :func:`bootstrap_keyring`.
    """
    from authglow.repositories.file.keystore import (
        FileKeyStoreRepository,
    )

    repo = FileKeyStoreRepository.for_keys_dir(
        keys_dir=keys_dir, secret_key=secret_key, key_size=key_size
    )

    async def _run() -> None:
        await repo.bootstrap_if_missing(secret_key=secret_key, key_size=key_size)
        if auto_rotate:
            await repo.auto_rotate_if_needed(
                secret_key=secret_key,
                rotation_days=rotation_days,
                key_size=key_size,
            )

    _run_sync(_run())


def _run_sync(coro: Coroutine[Any, Any, None]) -> None:
    """Run *coro* safely from sync code, preserving the current loop."""
    # Save the calling thread's current event loop (if any) and restore
    # it after ``asyncio.run`` returns. Without this, callers that
    # already had a loop set (e.g. the conftest event-loop fixture)
    # would silently lose it after bootstrap, breaking subsequent
    # ``asyncio.get_event_loop()`` calls in the same thread.
    try:
        previous_loop = asyncio.get_event_loop()
    except RuntimeError:
        previous_loop = None

    try:
        asyncio.run(coro)
    except RuntimeError:
        # Python 3.13: asyncio.run() raises when there is already a
        # running loop (e.g. uvicorn's spawn process). Run in a new
        # thread with its own event loop so bootstrap still completes.
        import concurrent.futures

        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            pool.submit(asyncio.run, coro).result()
    finally:
        if previous_loop is not None:
            with contextlib.suppress(RuntimeError):
                asyncio.set_event_loop(previous_loop)
