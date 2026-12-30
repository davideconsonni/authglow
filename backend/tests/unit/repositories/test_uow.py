"""Unit tests for the repository Unit of Work seam (PG-02)."""

from __future__ import annotations

from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import Any, List

import pytest

from authglow.models.user import User
from authglow.repositories import uow
from authglow.repositories.uow import (
    NullUnitOfWork,
    build_unit_of_work,
    current_unit_of_work,
    register_unit_of_work,
    transactional,
    unit_of_work,
)
from authglow.services.user import UserService


class _RecordingUoW:
    def __init__(self, events: List[str]) -> None:
        self.events = events

    async def __aenter__(self) -> "_RecordingUoW":
        self.events.append("begin")
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.events.append("rollback" if exc_type is not None else "commit")


@pytest.fixture
def fake_backend():
    events: List[str] = []
    register_unit_of_work("fake-test", lambda settings: _RecordingUoW(events))
    try:
        yield SimpleNamespace(repository_backend="fake-test"), events
    finally:
        uow._BUILDERS.pop("fake-test", None)


class TestUnitOfWorkSeam:
    async def test_file_backend_is_passthrough_and_sets_context(self, test_settings):
        assert isinstance(build_unit_of_work(test_settings), NullUnitOfWork)
        assert current_unit_of_work() is None
        async with unit_of_work(test_settings) as active:
            assert isinstance(active, NullUnitOfWork)
            assert current_unit_of_work() is active
            async with unit_of_work(test_settings) as nested:
                assert nested is active
        assert current_unit_of_work() is None

    async def test_commit_on_success(self, fake_backend):
        settings, events = fake_backend
        async with unit_of_work(settings):
            events.append("body")
        assert events == ["begin", "body", "commit"]
        assert current_unit_of_work() is None

    async def test_rollback_on_error_and_propagates(self, fake_backend):
        settings, events = fake_backend
        with pytest.raises(RuntimeError):
            async with unit_of_work(settings):
                events.append("body")
                raise RuntimeError("boom")
        assert events == ["begin", "body", "rollback"]
        assert current_unit_of_work() is None

    async def test_nested_unit_of_work_joins_outer_transaction(self, fake_backend):
        settings, events = fake_backend
        async with unit_of_work(settings) as outer:
            async with unit_of_work(settings) as inner:
                assert inner is outer
                events.append("inner")
            events.append("after-inner")
        assert events == ["begin", "inner", "after-inner", "commit"]

    def test_unknown_backend_fails_fast(self):
        with pytest.raises(ValueError, match="Unknown unit-of-work backend") as excinfo:
            build_unit_of_work(SimpleNamespace(repository_backend="nope"))
        assert "not registered" in str(excinfo.value)


class TestTransactionalDecorator:
    async def test_decorated_method_runs_inside_uow(self, fake_backend):
        settings, events = fake_backend

        class _Service:
            def __init__(self) -> None:
                self.settings = settings

            @transactional
            async def do_work(self) -> int:
                events.append("body")
                assert current_unit_of_work() is not None
                return 7

            @transactional
            async def fail(self) -> None:
                events.append("body")
                raise ValueError("nope")

        svc = _Service()
        assert await svc.do_work() == 7
        assert events == ["begin", "body", "commit"]
        events.clear()
        with pytest.raises(ValueError):
            await svc.fail()
        assert events == ["begin", "body", "rollback"]

    async def test_user_service_create_user_is_transactional(self, fake_backend):
        settings, events = fake_backend

        class _UserRepo:
            async def exists_by_email(self, email: str) -> bool:
                return False

            async def create(self, user: User) -> None:
                events.append("user.create")

        class _EmailIndex:
            async def insert(self, email: str, user_id: str) -> None:
                events.append("email.insert")

        class _FedRepo:
            pass

        svc = UserService.__new__(UserService)
        svc.settings = settings
        svc._user_repo = _UserRepo()
        svc._email_index_repo = _EmailIndex()
        svc._federated_identity_repo = _FedRepo()

        @asynccontextmanager
        async def _noop_lock(name: str):
            yield

        svc._lock = lambda name: _noop_lock(name)

        user = User(id="u-uow", email="uow@example.com", hashed_password="$2b$04$x")
        await svc.create_user(user)
        assert events == ["begin", "user.create", "email.insert", "commit"]
