"""Contract tests for the process-wide rate limiter.

``tests/conftest.py::_reset_rate_limit`` calls ``limiter.reset()`` before every
test and the suite depends on it: without a real reset, a test that makes a
handful of requests inherits the counters of everything that ran before it in
the same process. These tests pin that contract with a private limiter, so a
slowapi upgrade that changes the semantics fails here and not as a mysterious
429 in an unrelated test.
"""

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from slowapi import Limiter
from slowapi.middleware import SlowAPIMiddleware
from slowapi.util import get_remote_address


def _app_with(limits: dict[str, str]) -> tuple[FastAPI, Limiter]:
    limiter = Limiter(key_func=get_remote_address)
    app = FastAPI()
    app.state.limiter = limiter

    def _make_endpoint(name: str):
        # slowapi keys its per-route budget on ``module.function_name``, so each
        # endpoint needs a distinct name: two closures called ``endpoint`` would
        # register their limits under the same key and each request would spend
        # the budget twice.
        def endpoint(request: Request) -> dict[str, bool]:
            return {"ok": True}

        endpoint.__name__ = name
        return endpoint

    for path, limit in limits.items():
        app.add_api_route(
            path,
            limiter.limit(limit)(_make_endpoint(path.strip("/").replace("/", "_"))),
            methods=["GET"],
        )

    app.add_middleware(SlowAPIMiddleware)
    return app, limiter


def test_reset_clears_the_budget() -> None:
    app, limiter = _app_with({"/probe": "2/minute"})
    client = TestClient(app)

    assert client.get("/probe").status_code == 200
    assert client.get("/probe").status_code == 200
    assert client.get("/probe").status_code == 429, "the limit was not enforced at all"

    limiter.reset()

    assert client.get("/probe").status_code == 200, (
        "limiter.reset() did not clear the counter: the per-test isolation "
        "fixture in tests/conftest.py cannot work with this slowapi version"
    )


def test_limits_are_not_shared_between_endpoints() -> None:
    app, _limiter = _app_with({"/a": "2/minute", "/b": "2/minute"})
    client = TestClient(app)

    assert client.get("/a").status_code == 200
    assert client.get("/b").status_code == 200
    assert client.get("/a").status_code == 200, (
        "endpoints sharing a limit string must not share a counter"
    )
    assert client.get("/a").status_code == 429


def test_global_limiter_storage_is_the_one_the_strategy_uses() -> None:
    """``limiter.reset()`` clears ``_storage``; the strategy records hits on
    the copy it captured at construction. If a test reassigns
    ``limiter._storage`` the two diverge and every later reset becomes a no-op.

    Regression for the 4 federation rate-limit tests that failed only when the
    whole suite ran in one process.
    """
    from authglow.core.rate_limit import limiter

    assert limiter._storage is limiter.limiter.storage, (
        "the limiter's storage handle is not the storage its strategy uses: "
        "limiter.reset() no longer clears anything"
    )
