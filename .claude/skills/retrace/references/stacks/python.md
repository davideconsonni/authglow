# Python reference

Applies to Python applications, libraries, web services and scripts. Contract rules stay
in `../contract.md`.

## Entrypoints and surfaces

- Web decorators (`@app.get`, `@router.post`, `@route`, websockets), CLI frameworks
  (`argparse`, `click`, `typer`), task decorators (`@task`, `@shared_task`, Celery,
  APScheduler) and `if __name__ == "__main__"` blocks are pack candidates.
- Framework factories (`FastAPI()`, `Flask(__name__)`, Django `urls.py`),
  ASGI/WSGI callables, dependency providers and middleware are common indirect entries.

## Tracing method

- Use CodeGraph (`explore`, `node`, `callers`, `callees`, `impact`, `affected`) to follow call paths and pick targeted tests; verify each cited location in source.

- Follow decorator handler -> dependency injection/middleware -> service -> repository/
  ORM -> response schema and exception handlers.
- For Django/FastAPI/Flask read settings, middleware order, auth dependencies and global
  exception/validation handlers before judging observable behavior.
- Track background work (Celery, threads, asyncio tasks) separately from the request.

## Failure-path prompts

- Pydantic/form/model validation, coercion and 422/400 mapping.
- 401/403 from dependencies, permissions, CSRF, session/token expiry.
- ORM transaction boundaries, `flush`/`commit`, rollback and partial writes.
- Sync-in-async blocking calls, subprocess timeouts, retry decorators.
- Idempotency keys, unique constraints, race handling and retry loops.

## Sensitive operations

Check SQLAlchemy/Django model saves, audit hooks, cache invalidation, signal handlers,
email/task dispatch and password/token hashing before commit or after.

## Locators and block profile

- Profile: `python` (`.py`, `.pyi`), indentation blocks, `@` decorators included.
- `symbol` resolves `def`/`class` names and dotted names (`Class.method` becomes method);
  ambiguous definitions need explicit `lines`.

## Runtime probes

- `pytest <path>::<test>`, `python -m <module>` or a minimal FastAPI TestClient/Flask
  client call; record command and observed result.

## Pitfalls

- Decorator order and dependency overrides change effective behavior.
- Pydantic versions, async/sync drivers and lazy ORM loading alter observed effects.
- Monkeypatched settings in tests may not reflect production defaults.
