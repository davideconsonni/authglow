---
type: plan
status: active
ids: PG-NNN
---

# Postgres Repository Backend — Piano di handoff multi-sessione (2026-12-19)

> **Status**: **Piano chiuso** — Wave 0–4 completate (PG-01…PG-24); backend `postgres` operativo e documentato.
> Ultima verifica piano: 2026-12-30.
> **Origine**: PERF-010 (`perf-fix-plan.md`), audit del layer repository del 2026-12-19.
> **Scope**: implementare `REPOSITORY_BACKEND=postgres` dietro i protocolli esistenti,
> senza toccare API/servizi oltre il necessario.
> **Fuori scope ora**: nessuno sblocco pendente: si parte da PG-08/PG-09 (Wave 1).

## Come usare questo file (sessioni successive)

1. Leggi "Stato sessioni" in fondo e la wave corrente. Prendi il primo task `[ ]` non
   bloccato da una decisione aperta (o quello indicato dall'utente).
2. Un task = un commit piccolo e verificabile. Prima di modificare, leggi **Files** e
   **Change**; non allargare lo scope senza aggiornare il piano.
3. Se il task dipende da una decisione in tabella, fermati e chiedi — non indovinare.
4. Verifica solo test toccati → `pytest` mirato (o `scripts/affected_tests.py --run`).
   Suite completa solo a fine wave / `core/` / PR finale (timeout 300000).
   Lint/type: `ruff check authglow/`, `ruff format`, `mypy authglow/` (o file toccati).
   Non modificare `tests/conftest.py` per test isolati.
5. Quando chiudi un task: spunta `[ ]` → `[x]`, aggiungi SHA commit e nota; aggiungi una
   riga in "Stato sessioni". Se emerge un nuovo problema, crea un nuovo `PG-NNN` in coda.
6. Documentazione aggiornata nello stesso commit se cambia un comportamento
   (`ARCHITECTURE.md`, `deployment.md`, `.env.example`, plan tracker).

## Stato verificato (2026-12-19, pre-Wave 0)

- 35 repository file dietro 36 protocolli (~192 metodi); registry in
  `repositories/dependencies.py` (`register_backend("file", ...)`), factory con
  `settings`. Un nuovo backend si registra con `register_backend`.
- **Bloccante 1 — keystore/JWT**: `services/jwt.py:180-213` chiama interni privati di
  `FileKeyStoreRepository` (`_keyring`, `_load_keyring`, `_afs`, `_kid_priv_path`,
  `_kid_pub_path`, `_exists`, `_keyring_path`); `core/config.py:86-116` costruisce
  `FileKeyStoreRepository` in `Settings.__init__` (bootstrap/auto-rotate con `asyncio.run`).
- **Bloccante 2 — transazioni**: nessun seam di unit-of-work/sessione. I service
  coordinano più repo con `named_lock` di processo (es. `services/user.py` create/update
  email, `services/user_profile.py` delete account + purge PII, rotazione refresh token,
  redempzione codici). Niente atomicità tra worker o su crash.
- **Bloccante 3 — leak file in `UserService`**: `services/user.py:80-90` costruisce
  fsspec/`AsyncFileSystem` e `os.makedirs(storage_path)` in `__init__`;
  `:260` legge `storage_path/__timing_padding.json` direttamente; `:313`
  `count_users()` = `len(email_index_repo.all())` (con backend SQL no-op darebbe 0).
- **Bloccante 4 — protocolli sporchi**: `TokenBlacklistRepository.exists/delete` sono
  sync (`protocols/credentials.py:72-89`, hot path `services/auth/token_blacklist.py:94`);
  `RefreshTokenRepository` (`protocols/oauth.py:71-88`) e `APIKeyRepository`
  (`protocols/access.py:124-139`) espongono i metodi degli indici file chiamati dai
  service; `UserRepository.get_by_email/exists_by_email` sul file lanciano
  `NotImplementedError` (`repositories/file/user.py:176-204`).
- **Bloccante 5 — PII**: `FileUserRepository` cifra `email/first_name/last_name/phone/avatar_url`
  con AES-GCM random-nonce (`repositories/file/user.py:63,107-122`). In DB serve una colonna
  `email_lookup` HMAC unica (o equivalente) per unicità/ricerca; `UNIQUE(email)` ciphertext
  non funziona.
- **Bloccante 6 — test**: `tests/unit/repositories/test_protocols.py` è smoke happy-path.
  CAS/`ConcurrentWriteError`, `mark_used`/`use_code` atomici, cleanup, ordinamenti,
  paginazione, eccezioni e sync hot path sono verificati solo sul backend file. Molti
  test usano path/file interni.
- **Minori**: `repository_backend: Literal["file"]` da allargare; mancano dipendenze DB
  e migrazioni; `EmailProvider` resta file-based (fuori scope); `EmailIndexRepository`
  già shardato lato file, `all()` va gestito per SQL.

## Stato verificato (2026-12-30)

- **Aggiornamento**: PG-08 chiuso il 2026-12-30 (commit `66142d7`); `repository_backend`
  ora accetta `file` e `postgres`, `DATABASE_URL` è validato (`SecretStr`, richiesto con
  `postgres`). PG-09 chiuso il 2026-12-30 (commit `a30fccf`): stack SQLAlchemy
  async/asyncpg + Alembic, init/dispose nel lifespan, `/health/ready`. PG-10 chiuso
  il 2026-12-30 (commit `4febec6`): convenzioni schema in `models.py` e doc
  `postgres-schema.md`. PG-11 chiuso il 2026-12-30 (commit `9ca945c`): CI
  Postgres + fixture DB temporaneo + smoke `Settings(postgres)`. PG-12 chiuso
  il 2026-12-30 (commit `a3b2e8c`): repository Postgres `user`/`email_index`/
  `federated_identity`, migrazione `0002_identity_tables`, UoW Postgres, builder
  contract `postgres`. PG-13 chiuso il 2026-12-30 (commit `f84149b`): repository
  Postgres `permission`/`role`/`user_role`, migrazione `0003_rbac_tables`.
  PG-14 chiuso il 2026-12-30 (commit `cec5a18`): repository Postgres
  preferences/federation/claim policies, migrazione `0004_pg14_tables`.
  Le note sotto descrivono lo stato pre-PG-08.
- Layer repository invariato dal commit `92cb98d` (2026-12-19, "prepare repository layer
  for Postgres backend"): i commit successivi riguardano CI/factory, docs/OIDC, RBAC e
  release (v1.0.0/v1.0.1). Nessun task PG-08+ avviato (pre-PG-08).
- Repository: 35 repository file dietro 36 protocolli; `_FILE_BACKEND` ha 36 entità
  (incl. `keystore`); `register_backend` registra solo `file`; `uow._BUILDERS` solo `file`.
- Contract suite: `backend/tests/contracts/` = 46 test in 5 moduli, parametrizzata su
  `_BACKEND_BUILDERS` (oggi solo `file`).
- Settings: `repository_backend: Literal["file"]` (`core/config.py:183`); nessuna
  `database_url`/`postgres_dsn`; nessuna dipendenza SQLAlchemy/asyncpg/Alembic in
  `backend/requirements.in`/`requirements.txt`/`pyproject.toml`; nessuna directory
  `backend/migrations/`; `repository_backend` è già whitelisted in
  `api/admin_settings.py` (categoria storage, restart_required).
- Ambiente locale: **podman 6.2.0** disponibile; `docker` e `psql` non installati →
  Postgres di test via container podman (`podman run postgres:16`).
- CI: `.github/workflows/test.yml` ha trigger solo `schedule` (cron 04:00) e
  `workflow_dispatch` (niente push/PR); il job `backend-tests` esegue `pytest` senza
  servizi esterni. → per PG-11 va deciso il trigger (PR / main / cron).

## Decisioni richieste prima di partire

| ID | Decisione | Proposta | Blocca |
|----|-----------|----------|--------|
| D1 | Keystore: resta file/fsspec separato dal backend repo, o va anche in Postgres? | **Decisa (2026-12-19): resta file/fsspec separato**, indipendente da `repository_backend`; bootstrap esplicito all'avvio, `JWTService` usa solo il protocollo | PG-01 ✅ |
| D2 | Transazioni: unit-of-work/sessione condivisa tra repo, o operazioni composte atomiche dentro i repo? | **Decisa (2026-12-19): Unit of Work esplicito** (sessione condivisa; file = pass-through) | PG-02 ✅, Wave 2–4 |
| D3 | PII in DB: cifratura applicativa colonne PII + `email_lookup` HMAC unica? Chiavi da `secret_key`? | **Decisa (2026-12-19): sì** — `email_lookup_key(secret_key, email.lower())` in colonna `email_lookup` UNIQUE NOT NULL; PII AES-GCM random-nonce via helper condivisi | PG-06 ✅, PG-10, PG-12 |
| D4 | Stack DB e test: driver/ORM/migrazioni e CI | **Decisa (2026-12-30)**: SQLAlchemy async + asyncpg + Alembic; test locale con container podman, Postgres service in CI | PG-08, PG-09, PG-11 |
| D5 | Migrazione dati esistenti file→DB: script one-shot o convivenza? | **Decisa (2026-12-30)**: nessuna migrazione del pregresso (progetto in sviluppo) — partenza da DB vuoto; script di migrazione dati non richiesto | PG-10, PG-24 |

## Severità / riepilogo

| ID | Wave | Area | Dipende |
|----|------|------|---------|
| PG-01 | 0 | Keystore/JWT decoupling | D1 |
| PG-02 | 0 | Transazioni/UoW | D2 |
| PG-03 | 0 | UserService leak file | — |
| PG-04 | 0 | Token blacklist async | — |
| PG-05 | 0 | Pulizia protocolli (indici/email lookup) | — |
| PG-06 | 0 | PII + email_lookup helper/schema | D3 |
| PG-07 | 0 | Contract test suite riusabile | — |
| PG-08 | 1 | Settings/registry/docs plumbing | D4 |
| PG-09 | 1 | Stack DB, connessioni, migrazioni | D4 |
| PG-10 | 1 | Schema base + migrazione dati | D3, D5 |
| PG-11 | 1 | CI Postgres + contract suite wiring | PG-07, PG-09 |
| PG-12 | 2 | Users + EmailIndex + FederatedIdentity | PG-02, PG-06, PG-07 |
| PG-13 | 2 | RBAC | PG-02, PG-07 |
| PG-14 | 2 | Preferences + FederationProvider + claim policies | PG-07 |
| PG-15 | 2 | SettingsOverride + RateLimitConfig | PG-07 |
| PG-16 | 3 | OAuth2Client + Consent + DeviceAuth + PAR | PG-07 |
| PG-17 | 3 | AuthorizationCode + RefreshToken | PG-02, PG-07 |
| PG-18 | 3 | Session + MFA + Passkey | PG-02, PG-07 |
| PG-19 | 3 | APIKey + APIKeyClaimPolicy | PG-05, PG-07 |
| PG-20 | 3 | Verification/Reset/CSRF tokens | PG-07 |
| PG-21 | 3 | TokenBlacklist DB | PG-04, PG-07 |
| PG-22 | 4 | Audit (login history/admin action/security event) | PG-07 |
| PG-23 | 4 | Webhook + WebhookDelivery | PG-07 |
| PG-24 | 4 | Cutover, documentazione, baseline | tutte |

---

## Wave 0 — Unblock (pre-implementazione)

### [x] PG-01 — Decouple keystore/JWT dagli interni file
- **Depends**: D1 (decisa: file/fsspec separato).
- **Files**: `backend/authglow/services/jwt.py`, `backend/authglow/core/config.py`,
  `backend/authglow/core/keyring_bootstrap.py` (nuovo),
  `backend/authglow/repositories/protocols/oauth.py`,
  `backend/authglow/repositories/dependencies.py`, `backend/main.py`,
  `backend/tests/conftest.py`, `backend/tests/unit/test_keyring_bootstrap.py` (nuovo).
- **Change**: promuovere nel `KeyStoreRepository` i metodi che `JWTService` usa
  (`get_keyring_dict`, `get_active_kid`, `bootstrap_if_missing`,
  `auto_rotate_if_needed`; tipi `KeyPair`/`PublicKey` nel protocollo); `JWTService`
  usa solo il protocollo, niente `_afs`/`_load_keyring`. Spostare il bootstrap
  keyring da `Settings.__init__` a `core.keyring_bootstrap.bootstrap_keyring(settings)`,
  invocato esplicitamente nel lifespan (`main.py`); `get_keystore_repository` usa sempre
  il backend file/fsspec ignorando `repository_backend`. `get_or_generate_keyring`
  resta come helper sync legacy in `core.keyring_bootstrap` (re-export lazy da config)
  per test/tooling; `Settings.__init__` non fa più I/O keyring.
- **Verify**: `pytest tests/unit/test_keyring_bootstrap.py tests/unit/test_jwt_key_rotation.py
  tests/unit/repositories/file/test_keystore.py tests/unit/repositories/test_protocols.py
  tests/unit/test_main_lifespan.py`; suite completa verde (core change);
  `ruff check`/`mypy` puliti; nessun `FileKeyStoreRepository` in `core/config.py` e
  nessun accesso `_repository._*` in `services/jwt.py`.
- **Done when**: un backend non-file può essere registrato senza rompere `Settings`,
  `JWTService.new()`, rotazione/revoca e probe del singleton.
- **Fix** (working tree 2026-12-19): protocollo keystore esteso; `bootstrap_keyring()`
  in `core/keyring_bootstrap.py` + chiamata in `main.lifespan`; `get_keystore_repository`
  forza il backend file; `JWTService` legge solo via protocollo (test con proxy
  protocol-only); `Settings` non genera più il keyring (conftest bootstrappa
  `test_keys_dir`). Test aggiunti: `tests/unit/test_keyring_bootstrap.py` (5). Suite
  completa: verde.

### [x] PG-02 — Seam transazioni / Unit of Work
- **Depends**: D2 (decisa: Unit of Work esplicito con sessione condivisa).
- **Files**: `backend/authglow/repositories/protocols/`, nuovo modulo transazione/sessione,
  `backend/authglow/repositories/file/base.py`, `backend/authglow/services/user.py`,
  `backend/authglow/services/user_profile.py`, `backend/authglow/services/refresh_token.py`,
  `backend/authglow/services/oauth2.py`.
- **Change**: definire un contesto transazionale neutro (pass-through sul file) e
  l'elenco chiuso delle operazioni multi-repo da rendere atomiche: create_user,
  update_email, delete_user/delete_account + purge, creazione/rotazione/revoca refresh
  token + indici, redenzione auth code + token, revoke_user_tokens. Nessun servizio deve
  dipendere da `named_lock` per la consistenza cross-repo su DB.
- **Verify**: test unit esistenti di `UserService`, `RefreshTokenService`, `OAuth2Service`,
  `UserProfileService`; nuovo test che dimostra il rollback/atomicità del seam (façade
  fake o file con errore iniettato).
- **Done when**: ogni flusso composto ha un punto di ingresso atomico documentato e il
  backend file si comporta come oggi.
- **Fix** (2026-12-19): nuovo `repositories/uow.py` — `UnitOfWork`/`NullUnitOfWork`,
  registry `register_unit_of_work(name, builder)` (file registrato come pass-through),
  `ContextVar` `current_unit_of_work()`, context manager `unit_of_work(settings)`
  (nested join) e decoratore `@transactional` (settings da `self.settings` o
  `ctx.settings`). Flussi marcati: `UserService.create_user/update_email/delete_user`;
  `UserProfileService.delete_account` (incluso purge PII); `RefreshTokenService`
  create/validate_and_rotate/revoke_token/revoke_token_by_id/_revoke_token_family/
  _revoke_descendants/revoke_user_tokens; `handle_authorization_code` (redeem +
  emissione token). Retrocompatibilità: non usare `named_lock` per consistenza DB.
  Documentato in `docs/internals/architecture/repository-pattern.md`.
  Test: nuovo `tests/unit/repositories/test_uow.py` (7: passthrough file, commit,
  rollback su eccezione, nested join, backend sconosciuto fail-fast, decoratore,
  `UserService.create_user` transazionale); test esistenti service/oauth/user/profile
  verdi. `ruff`/`mypy` puliti.

### [x] PG-03 — Rimuovere i leak file da `UserService`
- **Files**: `backend/authglow/services/user.py`, test `test_user_service.py`,
  `test_in_memory.py`, `test_storage.py` (o equivalente).
- **Change**: togliere `fsspec`/`AsyncFileSystem`/`os.makedirs` da `__init__`; nome cache
  key neutro (senza `storage_path`); sostituire il read del file `__timing_padding.json`
  con un accesso repo-neutro (metodo del repository o padding calcolato nel repo/servizio);
  `count_users()` → `self._user_repo.count()`.
- **Verify**: `pytest tests/unit/repositories/file/test_user_service.py
  tests/unit/repositories/test_in_memory.py tests/unit/test_user_service.py`.
- **Done when**: `services/user.py` non importa `fsspec`/`async_io` e non costruisce
  path di storage; `count_users` funziona con un `EmailIndexRepository` no-op.
- **Fix** (2026-12-19): rimosso `__init__` fsspec/`AsyncFileSystem`/`os.makedirs` e
  `_get_user_path`; cache key namespace = `repository_backend` (non `storage_path`);
  timing padding = `await self._user_repo.get_by_id("__timing_padding")` (stesso path
  file di prima sul backend file, neutro su DB); `count_users()` = `await user_repo.count()`.
  Test: `test_in_memory.py` +2 (`count_users` con email index no-op, padding via repo);
  aggiornati i test file che leggevano `storage.fs`/`_get_user_path` (ora via
  `FileUserRepository._user_path`). Verifiche mirate verdi (113).

### [x] PG-04 — Token blacklist asincrona
- **Files**: `backend/authglow/repositories/protocols/credentials.py`,
  `backend/authglow/repositories/file/token_blacklist.py`,
  `backend/authglow/services/auth/token_blacklist.py`, call site di `is_revoked`
  (jwt/oauth), test blacklist.
- **Change**: rendere async `exists`/`delete` (o `exists_many`/`load` per il check
  `is_revoked`); aggiornare `TokenBlacklist.is_revoked` e i chiamanti sincroni.
  Se il hot path non può diventare async, esplicitare e isolare un bridge unico
  documentato, non lasciarlo nel protocollo.
- **Verify**: `pytest tests/unit/repositories/file/test_token_blacklist.py
  tests/unit/test_token_blacklist.py` + test chiamanti.
- **Done when**: nessun metodo sync nel protocollo blacklist; `is_revoked` continua a
  non bloccare l'event loop con I/O sync.
- **Fix** (2026-12-19): scelta async end-to-end. `TokenBlacklistRepository.exists/delete`
  ora async (file impl via `_exists`/`_delete` fsspec); `TokenBlacklist.is_revoked`
  async; `JWTService.decode_token` async (verifica crittografica resta nel sync
  `_decode_token`, il controllo revoca è awaited); aggiornati tutti i call site
  (`core/permissions.py`, api oauth/session/oidc/mfa/passkey/user_profile, grant
  services) e i mock test (`AsyncMock`). Aggiunti test coroutine per exists/delete.
  Suite completa verde; `ruff check`/`mypy authglow` puliti.

### [x] PG-05 — Pulizia protocolli: indici file e email lookup
- **Files**: `protocols/oauth.py`, `protocols/access.py`, `protocols/identity.py`,
  `repositories/file/refresh_token.py`, `repositories/file/api_key.py`,
  `repositories/file/user.py`, `services/refresh_token.py`, `services/api_key.py`,
  `services/user.py`, test relativi.
- **Change**: decidere e attuare per i metodi indice (`*_id_index`, `*_active_index`,
  `*_prefix_index`): o vengono rimossi dal protocollo e l'atomicità sta nel repo/transazione,
  o restano con contratto esplicito "no-op su backend con indici nativi" e i service non
  ne dipendono per la correttezza. Allineare `UserRepository.get_by_email/exists_by_email`:
  o implementati dal file via email index, o rimossi dal protocollo e il service usa
  sempre l'`EmailIndexRepository` (che su SQL delega a `users.email_lookup`).
- **Verify**: test `test_refresh_token.py`, `test_api_key*.py`, `test_user*.py`,
  `test_protocols.py`.
- **Done when**: nessun servizio chiama metodi il cui contratto è "solo file".
- **Fix** (2026-12-19):
  - **RefreshTokenRepository**: rimossi 6 metodi indice dal protocollo; il file repo
    mantiene `id_index`/`active_index` internamente in `create`/`update`/`delete`
    (create registra anche l'active se non usato/revocato/scaduto; update rimuove
    dall'active se usato/revocato/scaduto; delete pulisce entrambi). Service non chiama
    più metodi indice. Metodi pubblici residui sul file impl solo per test/tooling.
  - **APIKeyRepository**: rimossi `load/add/remove_to_prefix_index` dal protocollo;
    `get_by_prefix` è il lookup canonico usato dal service (validate/validate_and_track);
    file repo mantiene il prefix index in `create`/`update` (gestendo cambio prefisso in
    rotazione)/`delete`. Wrapper pubblici residui sul file impl per test/tooling.
  - **UserRepository**: implementati `get_by_email`/`exists_by_email` su
    `FileUserRepository` tramite l'`EmailIndexRepository` condiviso; `UserService`
    usa `exists_by_email` (create), `get_by_email` (update_email e get_user_by_email)
    invece di orchestrare `email_index.lookup` + `get_by_id`. Email index insert/remove
    restano manutenzione indice (no-op possibile su SQL con colonna unica).
  - Test aggiornati: `test_refresh_token.py` (lista protocollo), `test_user.py`
    (lookup via index), `test_in_memory.py`/`test_demo.py` (fake UserRepository con
    get/exists_by_email). Suite completa verde; ruff/mypy puliti.

### [x] PG-06 — PII, `email_lookup` e helper di cifratura condivisi
- **Depends**: D3 (decisa: `email_lookup` HMAC + PII cifrate random-nonce).
- **Files**: `backend/authglow/core/crypto.py`, `backend/authglow/core/pii.py`,
  `backend/authglow/repositories/file/user.py`, test crypto/user.
- **Change**: definire il contratto DB: PII cifrate come oggi (AES-GCM), colonna
  `email_lookup = HMAC(secret_key, lower(email))` unica per unicità/ricerca; esporre
  helper riusabili (hash lookup, encrypt/decrypt) fuori da `FileUserRepository`; nessuna
  logica di cifratura duplicata nel futuro repo SQL.
- **Verify**: test esistenti PII/encryption + nuovi test su lookup HMAC e round-trip.
- **Done when**: la strategia è documentata e testata; il contorno schema per PG-10/12
  è chiaro.
- **Fix** (2026-12-19): `core/crypto.py` — nuovo `email_lookup_key(secret_key, email)`
  (HMAC-SHA256 lower-case; per lower-case coincide con `hash_index_key`, che resta
  case-sensitive per il contratto File). `core/pii.py` (esteso il modulo esistente di
  masking audit) — `PII_FIELDS`, `encrypt_user_pii`, `decrypt_user_pii` condivisi;
  `FileUserRepository` usa gli helper condivisi (alias `_PII_FIELDS` mantenuto).
  Contratto schema documentato in `repository-pattern.md` (`users.email_lookup UNIQUE
  NOT NULL`; PII cifrate). Test: nuovo `tests/unit/test_user_pii_contract.py` (5:
  vettore HMAC, case-insensitive, dipendenza dal segreto, equivalenza con
  `hash_index_key`, round-trip PII senza mutazione, campi vuoti). Suite mirata verde
  (208 test); ruff/mypy puliti.

### [x] PG-07 — Contract test suite riusabile tra backend
- **Files**: `backend/tests/contracts/` (nuovo) o `tests/unit/repositories/test_protocols.py`,
  factory fixture per istanziare il backend sotto test, test file per i 36 protocolli.
- **Change**: suite parametrizzata per backend che copra: CRUD + eccezioni
  (`EntityAlreadyExistsError`, `EntityNotFoundError`), paginazione/ordinamento,
  `cleanup_expired`, `mark_used`/`use_code` atomici, `ConcurrentWriteError` dove
  previsto, no-op semantics, indicatori `stats`. Per ora gira solo su `file`; il
  backend `postgres` si aggiunge con una fixture.
- **Verify**: suite contract su file verde; `test_protocols.py` resta smoke di
  conformità `isinstance`.
- **Done when**: aggiungere un backend significa aggiungere una fixture, non duplicare
  i test di comportamento.
- **Fix** (2026-12-19): nuovo package `tests/contracts/`:
  - `conftest.py`: `ContractBackend` + fixture `backend` parametrizzata su
    `_BACKEND_BUILDERS` (oggi solo `file`); risolve i repo via `dependencies._resolve`
    con `storage_path` temporaneo per test. Aggiungere Postgres = registrare un builder.
  - `factories.py`: factory dei modelli condivise.
  - 5 moduli contract (46 test): identity (`UserRepository`, `EmailIndexRepository`,
    `FederatedIdentityRepository`, `UserPreferencesRepository`,
    `FederationProviderRepository`), oauth (`RefreshToken`, `AuthorizationCode`, PAR,
    `OAuth2Client`), access (`Permission`, `Role`, `UserRole`, `APIKey`,
    client/API-key claim policy), credentials (`EmailVerification`,
    `PhoneVerification`, `PasswordReset`, `Session`, `CSRF`, backup codes/attempts,
    `TrustedDevice`, `TokenBlacklist`), platform/audit (`Webhook`, `WebhookDelivery`,
    `RateLimitConfig`, `SettingsOverride`, `LoginHistory`, `AdminAction`,
    `SecurityEvent`).
  - Gap emersi e allineati: `FileUserRepository` ora mantiene l'email index anche in
    `create`/`update` (cambio email)/`delete` così `get_by_email`/`exists_by_email`
    sono self-contained; `FileUserRoleRepository.find_assignment` scarta (e cancella)
    le assegnazioni scadute come `list_for_user`; doc protocollo `SessionRepository`
    chiarito (expiry è responsabilità del service, non del repo); doc
    `PasswordResetRepository.cleanup_expired` chiarito (grace period).
  - Suite completa verde (contract inclusi); `ruff check`/`mypy authglow` puliti.

---

## Wave 1 — Fondamenta Postgres

### [x] PG-08 — Settings, registry, documentazione
- **Depends**: D4.
- **Files**: `backend/authglow/core/config.py`, `.env.example`,
  `backend/authglow/api/admin_settings.py`, `docs/internals/architecture/deployment.md`,
  `backend/authglow/repositories/dependencies.py`, test settings/registry.
- **Change**: `repository_backend: Literal["file", "postgres"]`, nuova `database_url`
  (o `postgres_dsn`) documentata; registrare (anche vuoto/fail-fast) il mapping
  `postgres` solo quando il backend esiste; aggiornare whitelist admin settings se
  appropriato; nessun segreto in chiaro nei log; verificare `test_registry.py`.
- **Verify**: `pytest tests/unit/repositories/test_registry.py tests/unit/test_config.py`.
- **Done when**: selezionare `postgres` dà un errore chiaro finché il backend non è
  registrato; il valore è validato e documentato.
- **Fix** (commit `66142d7`): `repository_backend: Literal["file", "postgres"]`;
  `database_url` (`SecretStr`) obbligatorio e non vuoto quando `postgres`, mai
  loggato, escluso dalla whitelist admin settings (env-only, restart required).
  `_resolve` e `uow.build_unit_of_work` riportano "backend is not registered" con
  hint (`REPOSITORY_BACKEND=file` / `register_backend`/`register_unit_of_work`).
  Aggiornati `.env.example`, `deployment.md`, `repository-pattern.md`,
  `features.md`. Test aggiunti in `test_config.py` (6: default, postgres con DSN,
  DSN mancante/vuoto, backend invalido, secret non in repr/json),
  `test_registry.py`/`test_uow.py` (messaggio "not registered"),
  `test_admin_settings.py` (`database_url` escluso). Verifiche mirate verdi (95);
  ruff/mypy sui file toccati puliti; `check_docs.py` ok.
- **Decisioni operative (2026-12-30)**: migrazione esplicita (`alembic upgrade head`
  / script), nessun auto-upgrade all'avvio; trigger CI su PR + push (main/release,
  path backend) mantenendo il cron; PG-10 = convenzioni + ambiente Alembic +
  baseline, ogni PG-12…PG-23 crea le proprie tabelle nella propria migrazione;
  PG-11 prepara servizio CI + fixture DB + smoke, il builder `postgres` entra in
  `tests/contracts/conftest.py` con PG-12.

### [x] PG-09 — Stack DB: connessioni, sessioni, migrazioni
- **Depends**: D4.
- **Files**: `backend/requirements.in`/`requirements.txt` (o `pyproject.toml`),
  nuovo `backend/authglow/repositories/postgres/` (engine/session/health),
  `backend/alembic.ini` + `backend/migrations/`, test connessione.
- **Change**: dipendenze minime (SQLAlchemy async, asyncpg, Alembic);
  engine/session lifecycle nel lifespan; comando/script di migrazione esplicito
  (deciso 2026-12-30: nessun auto-upgrade all'avvio; startup check chiaro se le
  migrazioni mancano); health/readiness check; nessuna connessione creata in
  import-time.
- **Verify**: test unit con engine/mock o container; `alembic upgrade head` dry-run in CI.
- **Done when**: `REPOSITORY_BACKEND=postgres` con DB vuoto avvia e fallisce solo se
  mancano le migrazioni, in modo esplicito e senza stack trace opache.
- **Fix** (commit `a30fccf`): dipendenze `sqlalchemy[asyncio]==2.1.10`,
  `asyncpg==0.32.0`, `alembic==1.20.1` in `requirements.in`/`requirements.txt`.
  Nuovo `repositories/postgres/`: `db.py` (engine/session lazy, `init_database`,
  `shutdown_database`, `get_engine`/`get_session_factory`, `normalize_database_url`,
  errori chiari `DatabaseUnavailableError`/`DatabaseNotMigratedError`),
  `models.py` (`Base` per Alembic), `alembic.ini` + `migrations/env.py` async +
  `migrations/versions/0001_baseline.py` (baseline vuota). `main.lifespan` inizializza
  e dismette lo stack solo con `repository_backend=postgres`; nuova readiness
  `GET /health/ready` (`SELECT 1` su Postgres, 503 se giù; `/health` resta liveness).
  Fail-fast su schema mancante/fuori head con messaggio che indica `alembic upgrade
  head` (nessun auto-upgrade). Step CI offline `alembic upgrade head --sql` in
  `test.yml`. Test: `tests/unit/repositories/test_postgres_stack.py` (18, engine
  fake + wiring lifespan/readiness), `tests/integration/test_postgres_migrations.py`
  (5, env-gated `AUTHGLOW_TEST_DATABASE_URL`, database temporaneo per test, girano
  anche con `pytest -n auto`; verificati contro podman `postgres:16`). Verifiche:
  101 test mirati verdi, ruff/format/mypy su `repositories/postgres` puliti,
  `check_docs.py` ok. Nota: con `REPOSITORY_BACKEND=postgres` l'app completa arriva
  alla risoluzione repository solo dopo PG-12 (oggi fail-fast "backend is not
  registered"); lo stack DB/init/healthcheck è completo e testato.

### [x] PG-10 — Schema base e convenzioni
- **Depends**: D3, D5.
- **Files**: `backend/migrations/versions/`, `repositories/postgres/models.py` o mapping,
  docs schema.
- **Change**: convenzioni: timestamp UTC aware, JSONB per campi strutturati, indici su
  tutte le lookup usate dai protocolli, vincoli unique/fk/cascade espliciti. PG-10 crea
  convenzioni + ambiente Alembic + migrazione baseline; ogni task PG-12…PG-23 aggiunge le
  proprie tabelle in una migrazione dedicata (nota 2026-12-30). **Nessuna migrazione di
  dati file→DB (D5 decisa il 2026-12-30: sviluppo, pregresso non rilevante).**
- **Verify**: test di migrazione su DB temporaneo (upgrade head da zero) e di idempotenza.
- **Done when**: schema e migrazioni Alembic sono riproducibili da DB vuoto e documentati.
- **Fix** (commit `4febec6`): `repositories/postgres/models.py` con `NAMING_CONVENTION`
  (`pk_`/`uq_`/`ix_`/`fk_`/`ck_`), `Base` su `MetaData(naming_convention=...)`,
  `UtcDateTime` (`DateTime(timezone=True)`), `JsonDocument` (`JSONB`), `TimestampMixin`
  (`created_at`/`updated_at` UTC-aware con `now()` server default e `onupdate`).
  Documento convenzioni `docs/internals/architecture/postgres-schema.md` (tipi, ID
  string, PII/`email_lookup`, indici per lookup/cleanup, FK/cascade espliciti, CAS
  `version`, revisione dedicata per task, nessuna migrazione dati D5), linkato da
  `repository-pattern.md`. Test: `tests/unit/repositories/test_postgres_models.py` (7:
  naming convention, tipi/DLL Postgres, mixin timestamp) + integrazione
  `test_upgrade_from_empty_is_reproducible_and_downgradable` (upgrade da DB vuoto,
  revisione registrata == head letto dai file, downgrade base, re-upgrade head).
  31 test mirati verdi (podman `postgres:16`); ruff/mypy/`check_docs.py` ok.

### [x] PG-11 — CI con Postgres e wiring contract suite
- **Depends**: PG-07, PG-09.
- **Files**: `.github/workflows/*`, `backend/tests/conftest.py` (solo fixture backend,
  senza rompere i test esistenti), contratto backend postgres.
- **Change**: servizio Postgres nel job di test; fixture database temporaneo;
  smoke migrazioni/`Settings(repository_backend="postgres")`; trigger CI = PR + push su
  `main`/`release` (path backend) mantenendo il cron (deciso 2026-12-30). Il builder
  `postgres` in `tests/contracts/conftest.py` si aggiunge in PG-12 con i primi repository
  (in PG-11 la suite contract girerebbe su repository non ancora implementati).
- **Verify**: job CI verde con `file`; suite contract postgres eseguita su container.
- **Done when**: la CI fallisce se il backend Postgres viola il contratto.
- **Fix** (commit `9ca945c`): `test.yml` ora parte su PR + push `main`/`release`
  (path `backend/**` e workflow) mantenendo cron e `workflow_dispatch`; il job
  `backend-tests` ha service `postgres:16` (healthcheck `pg_isready`), applica
  `alembic upgrade head` al DB CI e esegue pytest con `AUTHGLOW_TEST_DATABASE_URL`
  (integrazione attiva). Fixture riusabile `postgres_database_url` in
  `tests/conftest.py`: crea/droppa un database temporaneo per test (skip se env
  assente, sicura con `-n auto`), usata dai test integrazione (incluso smoke
  `Settings(repository_backend="postgres")` → migrate → `init_database` →
  healthcheck). `tests/contracts/conftest.py`: fixture `backend` async con
  builder sync/awaitable e `ContractBackend.aclose()` (cleanup) per il futuro
  builder `postgres` di PG-12; contract suite `file` invariata (46 test).
  Docs: `deployment.md` (testing Postgres locale/CI), `repository-pattern.md`.
  Verifiche locali: 82 test mirati verdi (`contracts` + integrazione + unit
  Postgres/lifespan) con podman `postgres:16`; pytest senza env salta i 7 test
  Postgres; ruff/mypy/`check_docs.py` ok; YAML workflow validato. La CI GitHub
  effettiva gira al push/PR del branch.

---

## Wave 2 — Core identity

### [x] PG-12 — Users + EmailIndex + FederatedIdentity
- **Depends**: PG-02, PG-06, PG-07, PG-10, PG-11.
- **Change**: repository utente Postgres con PII cifrate + `email_lookup` unique,
  search/filtri/paginazione/`get_stats` in SQL; `EmailIndexRepository` Postgres
  (lookup/insert/remove/all coerenti o no-op chiarito); `FederatedIdentityRepository`
  con unique composita. Test di atomicità create_user/update_email/delete_user.
- **Verify**: contract suite su postgres per i tre protocolli.
- **Fix** (commit `a3b2e8c`): migrazione `0002_identity_tables` (tabelle `users`,
  `email_index`, `federated_identities`) + mapping in `models.py`; nuovo
  `PostgresUnitOfWork` registrato come `postgres` in `dependencies.py` insieme al
  mapping dei tre repository (`_POSTGRES_BACKEND`). `postgres/base.py`
  (`session_scope`: sessione condivisa dall'UoW o sessione breve standalone),
  `postgres/user.py` (PII cifrate con helper condivisi, `email_lookup` HMAC UNIQUE,
  filtri/paginazione/ordinamento/`get_stats` in SQL; `search` applicato dopo decrypt
  sui candidati filtrati in SQL perché le PII sono cifrate random-nonce; sync
  `email_index` in create/update/delete), `postgres/email_index.py` (tabella HMAC
  con upsert), `postgres/federated_identity.py` (PK composita, `EntityAlreadyExistsError`
  su link a utente diverso). `env.py` accetta `config.attributes["database_url"]`
  per migrazioni programmatiche. Contract suite: builder `postgres` (DB temporaneo +
  upgrade head + `init_database` + cleanup) e skip per entità non ancora implementate.
  Fixture `postgres_migrated_database_url` in `tests/conftest.py`.
  Test: `tests/integration/test_postgres_identity_atomicity.py` (5: rollback
  create_user/update_email/delete_user via UoW, PII cifrate + `email_lookup` HMAC,
  duplicati → `EntityAlreadyExistsError`). Verifiche locali (podman `postgres:16`):
  218 test unit mirati verdi, contract suite 54 pass + 38 skip postgres attesi
  (8 contratti identity passano su postgres), 12 test integrazione Postgres verdi;
  ruff/mypy/`check_docs.py` ok. Doc aggiornate (`postgres-schema.md`,
  `repository-pattern.md`, `deployment.md`).

### [x] PG-13 — RBAC
- **Change**: Permission/Role/UserRole Postgres, unique su nomi/assegnazioni,
  `expires_at` UTC-aware, enum/seed system roles compatibili; cleanup scadenze
  coerente col service.
- **Fix** (commit `f84149b`): migrazione `0003_rbac_tables` (`permissions`,
  `roles`, `user_roles`) + tabelle Core in `models.py`; `postgres/rbac.py`
  (`PostgresPermissionRepository`, `PostgresRoleRepository`,
  `PostgresUserRoleRepository`) registrati nel mapping `postgres`. Unique su
  `permissions.name`, `roles.name`, `user_roles(user_id, role_id)`; indici su
  `user_id`/`role_id`/`expires_at`; `permissions` JSONB su `roles`; timestamp
  UTC-aware. Scadenze: `list_for_user`, `find_assignment` e `list_all`
  (helper service-facing per anti-lockout come File) cancellano le assegnazioni
  scadute (`expires_at < utcnow()`) alla lettura, coerente col service;
  `assign` upsert per `assignment_id` e duplicato coppia →
  `EntityAlreadyExistsError`. Test:
  `tests/integration/test_postgres_rbac.py` (3: `RBACService.initialize_defaults`
  + seed admin + assign idempotente + `list_role_holders`, auto-delete scadute,
  duplicati); contract RBAC su postgres (3 pass, 6 skip per api_key/claim policy
  non ancora implementati); `test_registry.py` aggiornato. Verifiche locali:
  15 test integrazione Postgres, 42 unit RBAC, contract access verdi; ruff/mypy/
  `check_docs.py` ok. Doc aggiornate (`postgres-schema.md`, `deployment.md`).

### [x] PG-14 — Preferences, FederationProvider, claim policies
- **Change**: UserPreferences, FederationProvider, ClientClaimPolicy e
  APIKeyClaimPolicy su Postgres (JSONB per la policy, unique sulla chiave,
  ordinamenti come da protocollo).
- **Fix** (commit `cec5a18`): migrazione `0004_pg14_tables` (`user_preferences`,
  `federation_providers`, `client_claim_policies`, `api_key_claim_policies`) +
  tabelle Core in `models.py`; repository `postgres/user_preferences.py`,
  `federation.py`, `claim_policy.py`, `api_key_claim_policy.py` registrati in
  `_POSTGRES_BACKEND`. JSONB per `rules`/`scopes`/`claims_mapping`; PK sul
  proprietario (`user_id`/`client_id`/`api_key_id`) con upsert/overwrite;
  `federation_providers` con indice su `enabled` e filtro `enabled_only`.
  Test: `tests/integration/test_postgres_preferences_federation_policies.py`
  (3: upsert preferenze, update parziale+filter provider, round-trip JSONB
  claim policy); contract identity/access su postgres: 36 pass, 4 skip
  (api_key). ruff/mypy/`check_docs.py` ok.

### [x] PG-15 — SettingsOverride e RateLimitConfig
- **Change**: documenti singole/righe JSONB, `load`/`save` atomici; refresh periodico
  del worker compatibile.
- **Fix** (commit `c03f71f`): migrazione `0005_pg15_tables` (`rate_limit_config`,
  `settings_overrides`) + repository Postgres singleton (`id=1`) con JSONB e
  upsert atomico; registrati in `_POSTGRES_BACKEND`. Contract platform per i due
  repository verdi su postgres; ruff/mypy ok.

---

## Wave 3 — OAuth2 / token / sessioni

### [x] PG-16 — OAuth2Client, Consent, DeviceAuth, PAR
- **Change**: tabelle + indici; PAR/TTL e `mark_used` atomico; consent cleanup
  (`expires_at`/`cutoff`), paginazione admin.
- **Fix** (commit `bc116fe`): migrazione `0006_pg16_tables` + `postgres/oauth.py`
  (client JSONB branding/JWK, consent upsert/cleanup, device auth expiry/filter,
  PAR `mark_used` atomico) registrati in `_POSTGRES_BACKEND`. Contract
  OAuth2Client/PAR + 3 test integrazione (client/consent/device) verdi su postgres.

### [x] PG-17 — AuthorizationCode e RefreshToken
- **Depends**: PG-02.
- **Change**: `mark_used` atomico (`UPDATE ... WHERE used = false RETURNING ...`);
  refresh rotation con lock/row version o transazione, `revoke_user_tokens` in SQL,
  cleanup; nessuna dipendenza dagli indici file esposti dal protocollo.
- **Fix** (commit `3da2597`): migrazione `0007_pg17_tables` (`authorization_codes`,
  `refresh_tokens`) + `postgres/oauth_tokens.py`; `mark_used` atomico con
  `used=false AND expires_at>now()`, `include_used`, auto-delete scaduti, JTI;
  refresh token con `token_lookup` unique, indici `user_id`/`client_id`/`expires_at`/
  active, `list_active`/`list_all` in SQL, `revoke_user_tokens` in un UPDATE con
  conteggio dei soli nuovi revocati, cleanup scaduti. Contract OAuth refresh/auth
  code verdi su postgres + 2 test integrazione (`tests/integration/test_postgres_tokens.py`).

### [x] PG-18 — Session, MFA, Passkey
- **Change**: sessioni MFA/consent con scadenza e auto-delete su lettura; backup codes
  con `use_code` atomico e counter tentativi; trusted devices; passkey e challenge con
  `update` CAS/versioning e cleanup scaduti.
- **Fix** (commit `ef12525`): migrazione `0008_pg18_tables` + `postgres/mfa.py` e
  `postgres/session.py`; `use_code` atomico JSONB, challenge auto-delete scaduti,
  trusted-device cleanup, passkey update/delete. Contract credentials verdi su
  postgres + test integrazione passkey/challenge.

### [x] PG-19 — APIKey e APIKeyClaimPolicy
- **Change**: lookup nativo per `key_prefix`, `list_for_user` ordinata, cleanup
  scadute, rotazione consistente; nessun indice file nel protocollo.
- **Fix** (commit `b6d19ff`): migrazione `0009_pg19_tables` (`api_keys`, JSONB
  scopes/allowed_ips, indice nativo su `key_prefix`) + `postgres/api_key.py`
  (`list_for_user`/`list_all` ordinati created_at desc, cleanup solo expired+inactive,
  rotazione con update in place). `api_key_claim_policy` già da PG-14. Contract
  APIKey verdi su postgres; registry test aggiornato.

### [x] PG-20 — Verification/Reset/CSRF
- **Change**: email/phone verification, password reset con primary+code lookup sulla
  stessa riga (niente mirror), CSRF con cleanup; CAS su update dove richiesto dal
  contratto (`ConcurrentWriteError` o update atomico documentato).
- **Fix** (commit `6d34fc2`): migrazione `0010_pg20_tables` (`email_verifications`,
  `phone_verifications`, `password_resets` con `code_lookup` unico sulla stessa
  riga, `csrf_tokens` epoch float) + `postgres/tokens.py`; cleanup/grace period,
  filtri active, stats aggregate, cleanup CSRF. Contract credentials verdi su
  postgres (salvo token_blacklist, PG-21).

### [x] PG-21 — TokenBlacklist DB
- **Depends**: PG-04.
- **Change**: tabella `jti` HMAC → `expires_at`, unique, indice su scadenza;
  `load_all`/save/cleanup; hot path async coerente con PG-04.
- **Fix** (commit `cb7d0ca`): migrazione `0011_pg21_tables` (`token_blacklist`:
  `jti_hash` PK, `expires_at` epoch float + indice) e
  `postgres/token_blacklist.py` (HMAC via `hmac_index_filename`, upsert,
  `load_all` con chiavi HMAC, `exists`/`delete`, cleanup scaduti); registrato in
  `_POSTGRES_BACKEND`. Contract credentials completo verde su postgres; suite
  targeted (contracts + tutte le integrazioni Postgres + unit registry/stack/models)
  verde, restano 5 skip contract per le entità Wave 4 (audit/webhook).

---

## Wave 4 — Audit, piattaforma, cutover

### [x] PG-22 — Audit (login history, admin action, security event)
- **Change**: append + paginazione con total count, cleanup retention,
  `delete_for_user` per GDPR; indici su `(user_id, timestamp)`.
- **Fix** (commit `33ca2f8`): migrazione `0012_pg22_tables` (`login_history`,
  `admin_actions`, `security_events` con indici `(user_id, timestamp)` /
  `(target_user_id, timestamp)`) + `postgres/audit.py`; record flat-dict
  compatibile col backend File, paginazione newest-first con total count in SQL,
  cleanup retention e `delete_for_user` GDPR; registrati in `_POSTGRES_BACKEND`.
  Contract platform verde su postgres (restano 2 skip webhook) + test integrazione
  audit; test registry aggiornato all'entità ancora mancante.

### [x] PG-23 — Webhook e WebhookDelivery
- **Change**: webhook CRUD e delivery cap per endpoint (query + retention), ordinamento
  newest-first coerente con il protocollo.
- **Fix** (commit `af24983`): migrazione `0013_pg23_tables` (`webhooks`,
  `webhook_deliveries` con `seq` BIGSERIAL per l'ordine di append e indice
  `(webhook_id, seq)`) + `postgres/webhook.py`; secret cifrato a riposo con
  `encrypt_field`/`decrypt_field`, `list` ordinata `created_at`/`id`,
  `delete` cascata sulle delivery, `append` trima a 50 record per endpoint,
  `list_for_webhook` newest-first con limit. Registrati in `_POSTGRES_BACKEND`;
  contract platform completo verde su postgres (zero skip) + test integrazione
  webhook; test registry verifica copertura entità eccetto keystore (D1).

### [x] PG-24 — Cutover, documentazione, baseline
- **Change**: documentare setup Postgres da zero (DB vuoto + `alembic upgrade head`),
  rollback (dump DB + backup file), `ARCHITECTURE.md`/`deployment.md`; eseguire contract
  suite completa e load test (`tests/load/run_baseline.py`) su Postgres; aggiornare
  `perf-fix-plan.md` PERF-010 e chiudere il piano. **Migrazione dati file→DB esclusa (D5).**
- **Fix** (commit `e6ef674`): `deployment.md` con setup da DB vuoto
  (`alembic upgrade head`, revisioni `0001`…`0013`), backup/ripristino
  (`pg_dump`/`pg_restore`) e rollback applicativo al backend file; aggiornati
  `ARCHITECTURE.md`, `repository-pattern.md`, `features.md`, `.env.example` e
  descrizione `Settings.repository_backend`; `tests/load/run_baseline.py` supporta
  `--repository-backend postgres` + `--database-url` (migra DB vuoto, disabilita
  rate limit in DB, avvia uvicorn in modalità postgres); `perf-fix-plan.md`
  PERF-010 chiuso.
- **Verifica** (2026-12-30): contract suite completa su `file`+`postgres`
  **92 test verdi, zero skip**; intera `tests/integration/` verde su Postgres;
  unit mirati config/registry/stack/models verdi; `check_docs.py`, `ruff`,
  `mypy` puliti. Load baseline Postgres (`--users 30 --duration 60s`, 1 worker,
  bcrypt 12, podman `postgres:16`): 786 richieste, **0 falli**, login e2e
  p50/p95/p99 1900/5200/6500 ms, refresh rotation 1400/4000/5300 ms (5.57/s),
  aggregato 1100/3300/5400 ms (13.27 req/s). Podman test container fermato,
  working tree pulito.

---

## Non-goals

- Rimuovere il backend file o riscrivere i service in chiave SQL-first.
- Implementare Postgres in questa sessione.
- Spostare il keystore in DB se D1 sceglie file/fsspec separato.
- Rifare il sistema di cache Redis (PERF-005/006) o cambiare il rate limiter.
- Storage email/file provider (`services/email/`) nel DB.
- Migrazione dei dati esistenti su file verso Postgres (D5: non richiesta, sviluppo).

## Stato sessioni

| Data | Sessione | Task chiusi | Note |
|------|----------|-------------|------|
| 2026-12-19 | audit repository | — | Piano creato; decisioni D1–D5 aperte |
| 2026-12-19 | PG-01 | PG-01 | D1 decisa: keystore resta file/fsspec separato; bootstrap esplicito in `main.lifespan`; suite completa verde |
| 2026-12-19 | PG-03 | PG-03 | `UserService` senza fsspec/path file; `count_users` usa `UserRepository.count`; padding via repo |
| 2026-12-19 | PG-04 | PG-04 | Blacklist async end-to-end: repo exists/delete, `is_revoked`, `JWTService.decode_token`; call site aggiornati |
| 2026-12-19 | PG-05 | PG-05 | Indici refresh/API key interni ai repo (rimossi dai protocolli); `UserRepository.get_by_email` reale via email index; service allineati |
| 2026-12-19 | PG-07 | PG-07 | Suite `tests/contracts/` (46 test, 5 moduli) + backend file; fix self-contained email index in `FileUserRepository`, expiry `find_assignment`, doc protocolli |
| 2026-12-19 | PG-02 | PG-02 | D2 = Unit of Work esplicito; `repositories/uow.py` (pass-through file, ContextVar, `@transactional`); flussi composti marcati; +7 test |
| 2026-12-19 | PG-06 | PG-06 | D3 = `email_lookup` HMAC + PII cifrate; `email_lookup_key`, helper PII condivisi in `core/pii.py`; contratto schema documentato |
| 2026-12-30 | verifica piano | — | Piano verificato attuale (nessun codice Postgres dal 2026-12-19); aggiunte note stato 2026-12-30, ambiente locale podman, trigger CI; PG-11 aggiornato |
| 2026-12-30 | decisioni D4/D5 | — | D4 confermata: SQLAlchemy async + asyncpg + Alembic, test locale podman, Postgres service in CI. D5 confermata: nessuna migrazione del pregresso, DB da zero; rimossi script migrazione dati da PG-10/PG-24 |
| 2026-12-30 | PG-08 | PG-08 | `66142d7`: `repository_backend` accetta `postgres`; `DATABASE_URL` (SecretStr) obbligatorio e non esposto; errore "backend is not registered" in registry/UoW; docs aggiornate; 95 test mirati verdi |
| 2026-12-30 | PG-09 | PG-09 | `a30fccf`: stack SQLAlchemy async/asyncpg, Alembic (baseline 0001), init/dispose nel lifespan con verifica schema head, `/health/ready`, dry-run SQL in CI; 18 unit + 5 integrazione (podman postgres:16) verdi |
| 2026-12-30 | PG-10 | PG-10 | `4febec6`: convenzioni schema in `models.py` (naming, `UtcDateTime`, `JsonDocument`, `TimestampMixin`) + doc `postgres-schema.md`; test unit convenzioni e integrazione upgrade/downgrade/upgrade da DB vuoto; 31 test mirati verdi |
| 2026-12-30 | PG-11 | PG-11 | `9ca945c`: trigger CI PR/push `main`/`release` (path backend) + cron; service `postgres:16`, `alembic upgrade head`, `AUTHGLOW_TEST_DATABASE_URL`; fixture `postgres_database_url`; contract fixture async con cleanup; smoke `Settings(postgres)`; 82 test mirati verdi |
| 2026-12-30 | PG-12 | PG-12 | `a3b2e8c`: repository Postgres user/email_index/federated_identity + migrazione 0002; UoW Postgres con sessione condivisa; builder contract postgres; 5 test integrazione atomicità/storage; 218 unit + contract 54 pass/38 skip + 12 integrazione verdi |
| 2026-12-30 | PG-13 | PG-13 | `f84149b`: repository Postgres permission/role/user_role + migrazione 0003; cleanup scadenze su lettura; 3 test integrazione RBAC, contract RBAC su postgres verdi, 42 unit RBAC |
| 2026-12-30 | PG-14 | PG-14 | `cec5a18`: repository Postgres preferences/federation_provider/claim_policy/api_key_claim_policy + migrazione 0004; 3 test integrazione; contract identity/access su postgres 36 pass/4 skip |
| 2026-12-30 | PG-15 | PG-15 | `c03f71f`: repository Postgres settings_override/rate_limit_config singleton JSONB + migrazione 0005; contract platform verdi su postgres |
| 2026-12-30 | PG-16 | PG-16 | `bc116fe`: repository Postgres oauth2_client/oauth2_consent/device_authorization/PAR + migrazione 0006; contract client/PAR + 3 test integrazione verdi |
| 2026-12-30 | PG-17 | PG-17 | `3da2597`: repository Postgres authorization_code/refresh_token + migrazione 0007; mark_used atomico, revoke_user_tokens SQL, cleanup; contract + 2 test integrazione verdi |
| 2026-12-30 | PG-18 | PG-18 | `ef12525`: repository Postgres session/MFA/passkey + migrazione 0008; contract credentials verdi su postgres + test integrazione passkey/challenge |
| 2026-12-30 | PG-19 | PG-19 | `b6d19ff`: repository Postgres api_key + migrazione 0009; lookup prefisso nativo, cleanup, rotazione; contract APIKey verdi su postgres |
| 2026-12-30 | PG-20 | PG-20 | `6d34fc2`: repository Postgres email/phone verification, password reset (code_lookup stessa riga), CSRF + migrazione 0010; contract verdi su postgres |
| 2026-12-30 | PG-21 | PG-21 | `cb7d0ca`: repository Postgres token_blacklist (jti HMAC, indice scadenza) + migrazione 0011; contract credentials completo verde su postgres; Wave 3 chiusa |
| 2026-12-30 | PG-22 | PG-22 | `33ca2f8`: repository Postgres audit (login_history/admin_action/security_event) + migrazione 0012; contract platform + test integrazione verdi; restano 2 skip webhook |
| 2026-12-30 | PG-23 | PG-23 | `af24983`: repository Postgres webhook/webhook_delivery (secret cifrato, cap 50, newest-first) + migrazione 0013; contract platform completo verde senza skip |
| 2026-12-30 | PG-24 | PG-24 | `e6ef674`: docs cutover/rollback (ARCHITECTURE, deployment, repository-pattern, features, .env.example), supporto Postgres in run_baseline.py, PERF-010 chiuso; contract 92 verdi zero skip, integration verdi, baseline Postgres 30u/60s 0 falli |
