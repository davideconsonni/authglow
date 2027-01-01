# PostgreSQL Schema Conventions (PG-10)

Conventions for the `postgres` repository backend: table/column types, naming,
indices, constraints and migrations. Established in PG-10; every entity task
(PG-12…PG-23) adds its own tables in a dedicated Alembic revision.

## Shared definitions

Implemented in `backend/authglow/repositories/postgres/models.py`:

| Helper | SQLAlchemy / PostgreSQL | Contract |
|---|---|---|
| `Base` | `DeclarativeBase` with `MetaData(naming_convention=...)` | All ORM models and Alembic `target_metadata` |
| `NAMING_CONVENTION` | `pk_`, `uq_`, `ix_`, `fk_`, `ck_` patterns | Deterministic constraint/index names (reproducible migrations, predictable downgrade) |
| `UtcDateTime` | `TIMESTAMP WITH TIME ZONE` | Every timestamp column; values are UTC-aware, never naive |
| `JsonDocument` | `JSONB` | Structured / free-form JSON fields (policies, metadata, lists of objects) |
| `TimestampMixin` | `created_at`, `updated_at` (`UtcDateTime`, `now()` server default, `onupdate`) | Records that keep creation/modification times |

Naming convention patterns:

- primary key: `pk_<table>`
- unique constraint: `uq_<table>_<columns>`
- foreign key: `fk_<table>_<columns>_<referred_table>`
- index: `ix_<table>_<columns>`
- check constraint: `ck_<table>_<constraint_name>` (always give `CheckConstraint` an explicit name)

## Tables and columns

- Table names: plural `snake_case` (`users`, `refresh_tokens`); column names:
  `snake_case`.
- **Identifiers are preserved as strings.** AuthGlow IDs mix `uuid4` strings,
  `secrets.token_urlsafe()` tokens and prefixed IDs (`wh_…`, `dlv_…`), so
  columns use `VARCHAR`/`TEXT` (typically `String(64)` for UUIDs/opaque tokens)
  rather than a native UUID cast. Values must round-trip the Pydantic model
  exactly.
- **Timestamps**: always `UtcDateTime` (`TIMESTAMPTZ`), stored in UTC.
  Python writes `utcnow()` values from the models; DB `now()` is the fallback
  default. Never use naive `TIMESTAMP` columns.
- **Structured JSON**: `JsonDocument` (`JSONB`), e.g. claim-policy documents,
  webhook payloads, model `address`/metadata fields. Do not store JSON as
  `TEXT`; JSONB enables containment/operator queries.
- **Booleans / integers / text**: native PostgreSQL types (`BOOLEAN`,
  `INTEGER`/`BIGINT`, `TEXT`). Enum-like fields use `TEXT` with an explicit
  named `CHECK` constraint (easier to evolve than native `ENUM`).
- **PII (D3)**: `email`, `first_name`, `last_name`, `phone`, `avatar_url` are
  stored encrypted (AES-256-GCM random nonce via `authglow.core.pii`, `TEXT`
  columns). `users.email_lookup` is `CHAR(64)`/`VARCHAR(64) UNIQUE NOT NULL`
  holding `authglow.core.crypto.email_lookup_key(secret_key, email)`; never put
  a `UNIQUE` constraint on the encrypted email ciphertext. Lookups/unicity go
  through `email_lookup`.

## Indices and lookups

Every lookup used by a repository protocol must be backed by an index or a
unique constraint in the same migration that creates the table:

- unique keys: emails (`users.email_lookup`), external identities
  (`(provider_id, external_id)`), role/permission names, token `jti`/lookup
  columns, `key_prefix`, webhook ids;
- query filters and ordering used by `list` methods: e.g. `(user_id, timestamp)`
  for audit tables, `(family_id)` / `(user_id)` for refresh tokens, expiry
  columns for `cleanup_expired` sweeps;
- partial indexes are allowed for sparse active-row lookups when a protocol
  only queries live rows (document the predicate in the migration).

## Constraints

- Foreign keys are explicit in the migration with a deliberate `ondelete`
  policy: `CASCADE` for child rows owned by the parent (preferences, federated
  identities, consents, MFA/passkey rows), otherwise `RESTRICT`/`SET NULL`.
- Unique constraints are declared explicitly (not only via an index) when the
  protocol guarantees uniqueness; conflict errors map to
  `EntityAlreadyExistsError`.
- Optimistic concurrency (`ConcurrentWriteError`): tables whose protocol
  exposes CAS/versioning get a `version` integer column updated with
  `UPDATE … WHERE version = :expected`.

## Implemented tables

### PG-12 — Identity (`0002_identity_tables`)

- **`users`**: full `User` Pydantic model round-trip. PII columns
  (`email`, `first_name`, `last_name`, `phone`, `avatar_url`) store AES-GCM
  ciphertext (`Text`); `email_lookup VARCHAR(64) UNIQUE NOT NULL` stores
  `email_lookup_key(secret_key, email.lower())`. Lookup/search:
  `get_by_email`/`exists_by_email` query `email_lookup`; the free-text
  `search` filter (substring on encrypted email/first/last name) is applied
  server-side after decrypting rows that already match the SQL filters, while
  all other filters, pagination, ordering (`created_at`, `id`) and totals run
  in SQL. Stats use a single aggregate query (`total`, `active`, `inactive`,
  `mfa`, `new_today`, `new_week`, `new_month`). Indexes:
  `uq_users_email_lookup`, `ix_users_created_at`, `ix_users_last_login`,
  GIN `ix_users_scopes` for JSONB containment filter.
- **`email_index`**: HMAC (`email_lookup`) primary key -> `user_id`, index on
  `user_id`. `PostgresUserRepository` keeps it in sync on create/update/delete
  (self-contained like File, PG-07); `PostgresEmailIndexRepository` also
  supports direct `lookup`/`insert`/`remove`/`all` (upsert on conflict).
- **`federated_identities`**: composite primary key
  `(provider_id, external_id)` -> `user_id`, index on `user_id`. `link` is
  idempotent for the same user and raises `EntityAlreadyExistsError` for a
  different user (unique/PK conflict mapped); `unlink` is a no-op if absent.
  The mapping is intentionally independent of `users` (no FK) per protocol
  contract, which allows linking an identity without requiring the user row in
  the same repository test.

### PG-13 — RBAC (`0003_rbac_tables`)

- **`permissions`**: `permission_id` PK, unique `name`
  (`uq_permissions_name`), description, resource, action, UTC `created_at`;
  `list` sorted by name.
- **`roles`**: `role_id` PK, unique `name` (`uq_roles_name`), description,
  `permissions JSONB NOT NULL DEFAULT '[]'`, `is_system`, UTC
  `created_at`/`updated_at`; `list` sorted by name. System-role delete guard
  stays in `RBACService` (not the repository).
- **`user_roles`**: `assignment_id` PK, `user_id`, `role_id`, `assigned_by`,
  UTC `assigned_at`, UTC nullable `expires_at`; unique
  `(user_id, role_id)` (`uq_user_roles_user_id_role_id`); indexes on
  `user_id`, `role_id`, `expires_at`. `list_for_user`, `find_assignment` and
  the service-facing `list_all` auto-delete expired assignments on read
  (`expires_at < utcnow()`), so callers only see active rows and the service
  expiry semantics match the File backend. `assign` upserts by
  `assignment_id` and maps a duplicate `(user_id, role_id)` to
  `EntityAlreadyExistsError`. No FK to `users`/`roles`: the standalone RBAC
  protocol contracts exercise assignments without requiring the referenced
  rows.

### PG-14 — Preferences, federation providers, claim policies (`0004_pg14_tables`)

- **`user_preferences`**: primary key `user_id` (one document per user;
  `preferences_id` stored as a column), all `UserPreferences` fields with
  defaults, UTC `created_at`/`updated_at`; `save` upserts by `user_id`.
- **`federation_providers`**: `id` PK, config columns, JSONB `scopes`
  (`[]`), `auth_levels`, `visible_contexts` (`["dashboard", "oauth2"]`),
  `claims_mapping` (`{}`), `rate_limit_per_minute`, UTC timestamps,
  `created_by`; index `ix_federation_providers_enabled`. `create` sets
  `created_at`/`updated_at` to `utcnow()`; `update` applies non-None fields
  and refreshes `updated_at`; `list` orders by `created_at`/`id` and supports
  `enabled_only`.
- **`client_claim_policies`** (`client_id` PK) and
  **`api_key_claim_policies`** (`api_key_id` PK): `policy_id`, JSONB `rules`
  (enums stored as strings via `model_dump(mode="json")`), `schema_version`,
  UTC timestamps. One row per owner; `save` upserts/overwrites the prior
  policy; `delete` returns whether a row existed.

### PG-15 — Admin runtime config singletons (`0005_pg15_tables`)

- **`rate_limit_config`**: singleton row `id = 1` with `enabled`, JSONB
  `overrides` (`{}`), UTC `updated_at`; `save` upserts the row (full replace),
  `load` returns `None` when absent.
- **`settings_overrides`**: singleton row `id = 1` with JSONB `overrides`
  (`{}`) and UTC `updated_at`; `save` upserts the mapping (full replace),
  `load` returns `None` when absent. Both are single-row JSONB documents so
  every worker's periodic refresh sees the latest admin change with one read.

### PG-16 — OAuth2 clients, consents, device auth, PAR (`0006_pg16_tables`)

- **`oauth2_clients`**: `client_id` PK, full `OAuth2Client` model (JSONB
  arrays for redirect/scopes/grants, JSONB `branding`/`public_jwk`, secret
  columns, lifetimes, auth method, logout URIs, `version` counter), indexes on
  `is_active` and `created_at`; `list` ordered by `client_id`, supports
  `active_only` and pagination.
- **`oauth2_consents`**: unique `(user_id, client_id)`, `consent_id`, JSONB
  `scopes`, UTC timestamps; `create` upserts by user+client;
  `get_for_user_client` returns `None` for revoked/expired and auto-deletes
  expired rows; `cleanup_expired(cutoff)` removes naturally expired consents
  and revoked ones older than `cutoff`; indexes on `(user_id, granted_at)` and
  `granted_at`.
- **`device_authorizations`**: `device_code` PK, unique `user_code`, status,
  timestamps, interval/scope/verification URI; `get_by_*` reports expired rows
  as `status="expired"`; `delete_expired` removes by `expires_at`; `list_all`
  orders by `created_at` desc and filters status; indexes on `expires_at` and
  `status`.
- **`pushed_authorization_requests`**: `request_id` PK, request params,
  `used`, UTC timestamps, index on `expires_at`; `get_by_request_id` returns
  `None` for used/expired (deleting expired); `mark_used` is an atomic
  `UPDATE ... WHERE used = false AND expires_at > now()` returning rowcount.

### PG-17 — Authorization codes and refresh tokens (`0007_pg17_tables`)

- **`authorization_codes`**: `code` PK, OAuth params, PKCE fields, JSONB
  `amr`/`requested_claims`, `issued_access_token_jti`, UTC timestamps,
  `used`; indexes on `expires_at` and `(user_id, client_id)`. `mark_used` is
  an atomic `UPDATE ... WHERE used = false AND expires_at > now()`;
  `get_by_code` hides used codes unless `include_used=True` and auto-deletes
  expired ones; `set_access_token_jti` records the bound access token.
- **`refresh_tokens`**: `token_id` PK, unique `token_lookup`, hashed token
  only, JSONB `scopes`, family fields (`parent_token_id`, `replaced_by`),
  revocation fields, UTC timestamps, IPs; indexes on `user_id`, `client_id`,
  `expires_at`, and `(used, revoked, expires_at)` for active lookups.
  `list_active`/`list_all` filter `revoked=false AND used=false AND
  expires_at>now()` in SQL; `revoke_user_tokens` is one UPDATE returning only
  newly-revoked rows; `cleanup_expired` deletes by `expires_at`.

### PG-18 — MFA sessions, backup codes, trusted devices, passkeys (`0008_pg18_tables`)

- **`mfa_sessions`** / **`consent_sessions`**: `token_lookup` PK; explicit
  columns for `MFASession` (returned raw, expiry handled by the service) and
  JSONB `data` for consent sessions; indexes on MFA `expires_at`/`user_id`.
- **`backup_codes`**: `user_id` PK, JSONB `codes`, `used_count`; `use_code`
  atomically removes the hash with `codes @> [hash]` and `codes - hash` +
  `used_count + 1` in one UPDATE (returns rowcount > 0).
- **`backup_code_attempts`**: `user_id` PK, `failed_attempts`,
  `locked_until`, `last_attempt_at`; upsert on save.
- **`trusted_devices`**: `id` PK, user/fingerprint columns, `name`, UTC
  timestamps; indexes on `user_id`, `(user_id, device_fingerprint)`,
  `expires_at`; `list_for_user`/`find_trusted` filter expired rows;
  `cleanup_expired` deletes by `expires_at <= now()`.
- **`passkeys`**: composite PK `(user_id, credential_id)`, public key,
  `sign_count`, JSONB `transports`, flags, timestamps; index on
  `(user_id, created_at)`; `update` fails with `FileNotFoundError` when
  missing, like the File backend.
- **`webauthn_challenges`**: `challenge` PK, `user_id`, `expires_at`, `type`;
  index on `expires_at`; `get` auto-deletes expired challenges.

### PG-19 — API keys (`0009_pg19_tables`)

- **`api_keys`**: `key_id` PK, full `APIKey` model (JSONB `scopes` and
  `allowed_ips`, hashed key, lockout/usage/revocation fields, UTC
  timestamps); indexes on `key_prefix`, `(user_id, created_at)`, `expires_at`,
  `created_at`. `get_by_prefix` is the native candidate lookup (rotation just
  updates the prefix); `list_for_user`/`list_all` order by `created_at` desc;
  `cleanup_expired` deletes expired AND inactive keys only.

### PG-20 — Verification/reset tokens and CSRF (`0010_pg20_tables`)

- **`email_verifications`**: `code_lookup` PK, token/code/user/email,
  UTC timestamps, `used`; indexes on `expires_at`, `user_id`; `cleanup_expired`
  deletes expired rows.
- **`phone_verifications`**: `code_lookup` PK, token/code/phone/user,
  `attempts`, `used`; index on `phone` for `list_for_phone`, plus `expires_at`.
- **`password_resets`**: single row per token (`token_lookup` PK) with stored
  `code_lookup` (HMAC of `reset_code`, unique nullable) so the email-code and
  bearer-token flows hit the same row — no mirror rows; 24h grace period on
  `cleanup_expired` (deletes used or expiry+24h); `stats` computed with one
  aggregate query; lists ordered `created_at` desc.
- **`csrf_tokens`**: `session_lookup` PK, `token_hash`, epoch-float
  `expires_at`/`created_at`, index on `expires_at`; `cleanup_expired` deletes
  by `< time.time()`.

### PG-21 — JWT revocation blacklist (`0011_pg21_tables`)

- **`token_blacklist`**: `jti_hash` PK (HMAC-SHA256 pseudonym of the JTI via
  `hmac_index_filename(jti, secret_key)` — the plaintext JTI is never stored),
  `expires_at` epoch float with index for cleanup. `save` upserts by hash;
  `load_all` returns `{hmac_pseudonym: expires_at}` matching the File/service
  cache contract; `exists`/`delete` work on the pseudonym; `cleanup_expired`
  deletes `expires_at <= time.time()` and returns the count.

### PG-22 — Audit trail (`0012_pg22_tables`)

- **`login_history`**: `id` PK, `user_id`, `email`, `success`, `ip_address`,
  `user_agent`, `failure_reason`, UTC `timestamp`; indexes on
  `(user_id, timestamp)` and `timestamp`. `record` upserts by id (caller may
  supply `entry_id`/`timestamp`) and returns the same flat dict shape as File;
  `list_for_user` paginates newest-first with a `(timestamp desc, id desc)`
  tie-break and SQL total count; `cleanup_old` deletes `< cutoff` for one user;
  `delete_for_user` is the GDPR erasure hook.
- **`admin_actions`**: `id` PK, admin/target columns, JSONB `details`, IP, UTC
  `timestamp`; indexes on `(target_user_id, timestamp)` and `timestamp`.
  Repository-generated UUID/timestamp; newest-first pagination + total;
  `delete_for_user` purges by `target_user_id`.
- **`security_events`**: `id` PK, `user_id`, `event_type`, `email`,
  `description`, IP, JSONB `metadata`, UTC `timestamp`; indexes on
  `(user_id, timestamp)` and `timestamp`; newest-first pagination, total and
  GDPR erasure by `user_id`.

### PG-23 — Webhooks and deliveries (`0013_pg23_tables`)

- **`webhooks`**: `id` PK, `url`, JSONB `events`, `secret` (AES-GCM ciphertext
  via shared `encrypt_field`/`decrypt_field`; plaintext only in the domain
  model), `active`, `insecure`, UTC timestamps; index on `created_at`.
  `create`/`update` encrypt the secret and refresh timestamps; `list` orders by
  `created_at`/`id` ascending with `active_only` filter; `delete` removes the
  endpoint and cascades its deliveries.
- **`webhook_deliveries`**: `seq` BIGSERIAL PK (append order), `id`,
  `webhook_id`, `event_type`, `attempt`, `ok`, `status_code`, `error`,
  `duration_ms`, UTC `delivered_at`; index on `(webhook_id, seq)`. `append`
  trims to `MAX_DELIVERIES_PER_ENDPOINT = 50` rows per endpoint in the same
  transaction; `list_for_webhook` returns newest-first by `seq desc` with the
  requested limit.

### MCP authorization — Resource Servers and URI registry (`0014_mcp_resource_servers`)

- **`resource_servers`**: `resource_server_id` PK, unique `resource_uri`, name,
  description, kind (`mcp_server`/`api`), `client_access_policy`
  (`restricted`/`any_client`/`disabled`), optional introspection client FK
  (`SET NULL`), consent metadata URLs, optional `access_token_lifetime`
  (300–86400), `is_active`, UTC timestamps and audit actor columns.
- **`resource_server_scopes`**: ordered child rows keyed by
  `(resource_server_id, name)` with display name and description. Removing a
  scope leaves existing tokens to live-policy checks.
- **`resource_uris`**: permanent canonical resource URI registry/tombstone
  keyed by `canonical_uri`, state `active|tombstoned`, historical
  `resource_server_id` with **no restrictive FK** (so tombstones survive
  Resource Server deletion), timestamps and tombstone actor. Rows are never
  deleted.
- **`resource_server_client_grants`**: explicit grants unique on
  `(resource_server_id, client_id)` across active and revoked rows; `status`
  (`active|revoked`), `revoked_at`, `revoked_by`, `revoked_reason`, flow flags
  and scopes. Revocation is a soft tombstone removed only with the Resource
  Server.
- Migration also widens `client_id` columns to `TEXT` for URL-shaped client
  IDs and adds nullable `resource_server_id`/`resource_uri` binding columns to
  consents and persisted flow entities (legacy rows stay `NULL`).

## Migrations

- Alembic config: `backend/alembic.ini`, async env `backend/migrations/env.py`
  (reads `DATABASE_URL` from the environment), revisions in
  `backend/migrations/versions/`.
- Revision `0001_baseline` is the empty baseline (PG-09). Each task PG-12…PG-23
  adds its tables in its own revision (with a matching `downgrade()` that
  drops only what that revision created).
- Migrations are explicit: `DATABASE_URL=... alembic upgrade head` from
  `backend/`. Startup never auto-migrates; it verifies that
  `alembic_version` matches the on-disk head and fails clearly otherwise.
- No data migration from the file backend (D5): the Postgres schema starts
  from an empty database.
- Tests: migration reproducibility (upgrade from an empty DB, idempotent
  second upgrade, downgrade/upgrade round-trip) runs against a temporary
  PostgreSQL database; per-entity behavior is covered by the contract suite
  (`tests/contracts/`) once a backend fixture exists.
