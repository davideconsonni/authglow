"""Repository Unit of Work seam (PG-02 / decision D2).

Multi-repository flows (user + email index, refresh token + indexes,
authorization code redemption, account deletion + PII purge, ...) run
inside :func:`unit_of_work`. The active unit of work lives in a
``ContextVar`` so nested service calls join the same transaction and
backend repository factories can bind their session/storage handle to
it.

The File backend has no cross-file transactions: its unit of work is a
pass-through (``NullUnitOfWork``). A SQL backend will register a real
builder (``BEGIN``/``COMMIT``/``ROLLBACK`` on a shared session) with
:func:`register_unit_of_work` without changing services.

Closed list of compound flows required to run inside this seam:

* ``UserService.create_user`` / ``update_email`` / ``delete_user``
* ``UserProfileService.delete_account`` (preferences, tokens, user,
  audit, GDPR PII purge)
* ``RefreshTokenService.create_refresh_token`` / ``validate_and_rotate`` /
  ``revoke_token`` / ``revoke_token_by_id`` / ``revoke_user_tokens``
  (family revocation included, via nested join)
* ``handle_authorization_code`` (code redemption + token issuance +
  audit)

``@transactional`` decorates async functions/methods; the settings
object is taken from the first argument (``self.settings`` or
``ctx.settings``).
"""

from __future__ import annotations

import functools
from contextlib import asynccontextmanager
from contextvars import ContextVar
from typing import Any, AsyncIterator, Awaitable, Callable, Dict, Optional, ParamSpec, TypeVar

P = ParamSpec("P")
R = TypeVar("R")


class UnitOfWork:
    """Minimal transactional unit of work; default methods are no-ops."""

    async def begin(self) -> None:
        """Start the transaction."""

    async def commit(self) -> None:
        """Commit the transaction."""

    async def rollback(self) -> None:
        """Roll back the transaction."""

    async def __aenter__(self) -> "UnitOfWork":
        await self.begin()
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        if exc_type is None:
            await self.commit()
        else:
            await self.rollback()


class NullUnitOfWork(UnitOfWork):
    """Pass-through unit of work for non-transactional backends (file)."""


_Builder = Callable[[Any], UnitOfWork]
_BUILDERS: Dict[str, _Builder] = {"file": lambda settings: NullUnitOfWork()}
_active: ContextVar[Optional[UnitOfWork]] = ContextVar("authglow_uow", default=None)


def register_unit_of_work(name: str, builder: _Builder) -> None:
    """Register the UoW builder for a ``repository_backend`` name."""
    _BUILDERS[name] = builder


def build_unit_of_work(settings: Any) -> UnitOfWork:
    """Build the configured backend's UoW (fail-fast on unknown name)."""
    backend = getattr(settings, "repository_backend", "file")
    if not isinstance(backend, str):
        backend = "file"
    try:
        builder = _BUILDERS[backend]
    except KeyError:
        raise ValueError(
            f"Unknown unit-of-work backend {backend!r}: backend is not registered. "
            f"Available backends: {sorted(_BUILDERS)}. "
            "Set REPOSITORY_BACKEND=file or register it with register_unit_of_work()."
        ) from None
    return builder(settings)


def current_unit_of_work() -> Optional[UnitOfWork]:
    """Return the unit of work active in this async context, if any.

    Backend repository factories can use this to bind their database
    session/driver handle to the enclosing transaction.
    """
    return _active.get()


@asynccontextmanager
async def unit_of_work(settings: Any = None) -> AsyncIterator[UnitOfWork]:
    """Enter the transaction boundary for multi-repository operations.

    Nested calls join the existing transaction instead of starting a
    new one (a single commit/rollback at the outermost boundary).
    """
    active = _active.get()
    if active is not None:
        yield active
        return

    if settings is None:
        from authglow.core.config import get_settings

        settings = get_settings()

    uow = build_unit_of_work(settings)
    token = _active.set(uow)
    try:
        async with uow as entered:
            yield entered
    finally:
        _active.reset(token)


def transactional(func: Callable[P, Awaitable[R]]) -> Callable[P, Awaitable[R]]:
    """Run an async service method/function inside :func:`unit_of_work`.

    Settings are resolved from the first argument's ``settings``
    attribute (services expose ``self.settings``; OAuth grant helpers
    receive a ``TokenContext`` exposing ``ctx.settings``).
    """

    @functools.wraps(func)
    async def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        settings: Any = None
        if args:
            settings = getattr(args[0], "settings", None)
        async with unit_of_work(settings):
            return await func(*args, **kwargs)

    return wrapper
