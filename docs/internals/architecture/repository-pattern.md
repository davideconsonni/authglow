# Repository Pattern

This document describes the repository layer architecture in AuthGlow, how services interact with storage, and guidelines for adding or extending storage backends.

## Architecture Overview

AuthGlow separates business logic from persistence using the **Repository Pattern**:

- **Services depend on Protocols, not concrete implementations.** Every service constructor takes optional repository arguments and falls back to a factory function in `authglow/repositories/dependencies.py`.
- **Cross-entity atomicity lives in services**, not repositories. Multi-entity operations (e.g., `create_user` spanning `User`, `EmailIndex`, and `FederatedIdentity`) run inside an explicit Unit of Work (`@transactional` / `unit_of_work`); on Postgres one shared `AsyncSession` commits or rolls back the whole flow, while the file backend is pass-through.
- **Backend-agnostic contracts.** All repository interfaces are defined in the `authglow/repositories/protocols/` package (one module per domain) as runtime-checkable `typing.Protocol` classes.

```
Service Layer (services/<module>.py)
  ├── Depends on Protocol contracts
  ├── Coordinates cross-entity transactions (@transactional Unit of Work)
  └── Injects repos via factory: get_<entity>_repository(settings=self.settings)
        │
        ▼
Repository Factories (repositories/dependencies.py)
  ├── _REGISTRY + register_backend() selector
  └── Dispatches based on Settings.repository_backend (default: "file")
        │
        ▼
Concrete Implementation (repositories/file/<entity>.py)
  ├── Subclasses BaseFileRepository
  ├── Implements <Entity>Repository protocol
  └── Pydantic serialization, PII encryption, atomic writes
```

## Protocol Contracts

All storage operations are governed by 36 Protocol contracts defined in the `authglow/repositories/protocols/` package. Each Protocol specifies async methods:

- `get(id: str) -> Optional[Entity]`
- `create(entity: Entity) -> Entity`
- `update(entity: Entity) -> Entity`
- `delete(id: str) -> bool`
- Specialized domain queries (e.g., `get_by_email`, `list_by_client_id`)

Exceptions are defined in `authglow/repositories/exceptions.py`:
- `EntityNotFoundError`
- `EntityAlreadyExistsError`

## Implementation Hierarchy

```
BaseFileRepository (authglow/repositories/file/base.py)
  ├── Shared fsspec + AsyncFileSystem handling
  ├── Atomic file operations (_write_json_atomic, _read_json, _glob, _delete)
  ├── Path resolution helpers (_path, _ensure_parent)
  └── Settings resolution with lru_cache bypass

File<Entity>Repository (BaseFileRepository, <Entity>Repository)
  ├── Pydantic round-trip (model_dump / model_validate)
  ├── Backend-specific concerns (PII encryption, HMAC keys, CAS)
  └── Implements the Protocol contract

FileKeyStoreRepository (authglow/repositories/file/keystore.py)
  ├── Rooted at settings.keys_dir
  ├── Versioned atomic writes for keyring.json (_write_json_versioned)
  └── for_keys_dir() for the legacy sync bootstrap helper
```

The application startup bootstrap is explicit (`main.lifespan` →
`core/keyring_bootstrap.bootstrap_keyring`) and talks to the keystore
only through `KeyStoreRepository`; `Settings` performs no keyring I/O.
The keyring repository is always file/fsspec-backed, independent of
`repository_backend` (PG-01 / D1).

## Unit of Work (transactions)

Multi-repository flows run inside `authglow.repositories.uow.unit_of_work`
(via the `@transactional` decorator or the `async with` context manager).
The active `UnitOfWork` is stored in a `ContextVar`
(`current_unit_of_work()`); nested service calls join the outer
transaction instead of committing independently.

- **File backend**: `NullUnitOfWork` (pass-through; no cross-file
  rollback — same behaviour as before).
- **Postgres backend** (PG-12): `PostgresUnitOfWork` is registered as the
  `postgres` UoW builder (`repositories/postgres/uow.py`). The outermost
  `@transactional` opens one shared `AsyncSession`, commits on success or
  rolls back on error and closes it. Postgres repositories obtain the shared
  session through `repositories/postgres/base.py:session_scope()`; outside a
  UoW each repository method opens its own short-lived transactional session.

Closed list of compound flows marked `@transactional`: `UserService`
create/update_email/delete, `UserProfileService.delete_account`
(including GDPR PII purge), `RefreshTokenService` create/rotate/revoke
(family + revoke_user_tokens), `handle_authorization_code` (code
redemption + token issuance). See the module docstring in
`authglow/repositories/uow.py` as the source of truth.

## User PII and email lookup (PG-06 / D3)

- User PII fields (`PII_FIELDS`: email, first_name, last_name, phone,
  avatar_url) stay encrypted at rest with AES-256-GCM random nonces via
  the shared `authglow.core.pii.encrypt_user_pii` / `decrypt_user_pii`
  helpers. Non-PII columns remain plaintext.
- SQL schema contract: `users.email_lookup` is `UNIQUE NOT NULL` and
  stores `authglow.core.crypto.email_lookup_key(secret_key, email)`
  (HMAC-SHA256 of the lower-cased email). It matches the existing File
  `hash_index_key` digest for lower-case emails, so migrated rows are
  compatible. Never add `UNIQUE(email)` on the encrypted column.

## Adding a New Storage Backend

To introduce a new storage backend (e.g., Postgres, MongoDB):

1. **Install dependencies**: add required drivers to `pyproject.toml`.
2. **Implement repository classes**: create `authglow/repositories/<backend>/<entity>.py` implementing `<Entity>Repository` protocols.
3. **Register the backend**: in `authglow/repositories/dependencies.py`, register the implementation mapping in `_REGISTRY` (and register its UoW builder in `repositories/uow.py`).
4. **Zero changes** to `services/` or `api/` layers.
5. **Verify with conformance tests**: add the backend fixture to `tests/contracts/conftest.py` (`_BACKEND_BUILDERS`). Builders may be sync or async and can return a `cleanup` callback/awaitable on `ContractBackend` (e.g. to drop a temporary PostgreSQL database after each test); the fixture always calls `await backend.aclose()`.

### Repository backend selection

`REPOSITORY_BACKEND` accepts `file` (default) and `postgres`; selecting an
unknown backend fails fast with a clear `ValueError` at repository resolution.
`postgres` additionally requires `DATABASE_URL`
(`postgresql://user:password@host:5432/dbname`); the value is a `SecretStr`,
never logged and excluded from the admin settings API. As of PG-23 every
entity protocol has a Postgres implementation except the JWT keystore, which
always remains file/fsspec-backed under `KEYS_DIR` (D1).

### PostgreSQL stack (PG-09…PG-24)

- `authglow/repositories/postgres/db.py`: lazy async engine/session factory
  (`init_database` / `shutdown_database`, `get_engine` / `get_session_factory`
  for repositories and the Unit of Work). No connection is created at import
  time; the engine is initialized and disposed by `main.lifespan`.
- Migrations live in `backend/alembic.ini` + `backend/migrations/` (async
  env, `DATABASE_URL` read from the environment). They are explicit:
  `alembic upgrade head` from `backend/`. Startup checks `alembic_version`
  against the Alembic head and raises `DatabaseNotMigratedError` (schema
  missing/behind) or `DatabaseUnavailableError` (cannot connect).
- Readiness probe: `GET /health/ready` runs `SELECT 1` when the Postgres
  backend is selected (`GET /health` stays the liveness probe).
- Schema conventions (UTC-aware timestamps, JSONB, naming convention, indices,
  FKs/cascades, PII lookup, per-task revisions): see
  [PostgreSQL Schema Conventions](postgres-schema.md) (PG-10); setup, backup
  and rollback procedures are in
  [Deployment](deployment.md#postgresql-repository-backend).

## LRU Cache Bypass Pattern (Critical for Test Isolation)

`BaseFileRepository.__init__` accepts an optional `settings: Optional[Settings] = None` argument.

Because `_override_settings` in `tests/conftest.py` patches `authglow.core.config.get_settings`, file repositories must not rely on the cached singleton. Every factory in `repositories/dependencies.py` accepts `settings` and passes it to the repository constructor. Services pass `self.settings` to factories:

```python
# Service initialization
def __init__(self, repository: Optional[UserRepository] = None, settings: Optional[Settings] = None):
    self.settings = settings or get_settings()
    self._repo = repository or get_user_repository(settings=self.settings)
```

Without this pattern, repositories share storage paths across test fixtures under pytest-xdist (`-n auto`), causing state leakage and false duplicate key errors.

## Testing Strategy

- **Conformance Tests (`tests/unit/repositories/test_protocols.py`)**: Parametrized suite verifying that every implementation satisfies its Protocol contract and handles non-existent entities, duplicate keys, and round-trip serialization.
- **In-Memory Smoke Tests (`tests/unit/repositories/test_in_memory.py`)**: Tests services end-to-end with pure in-memory mock repositories (`InMemoryUserRepository`, etc.) to guarantee zero file-system coupling in business logic.
