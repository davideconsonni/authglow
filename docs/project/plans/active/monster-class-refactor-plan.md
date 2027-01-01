---
type: plan
status: active
ids: MC-NNN
---

# Monster Classes Refactor - Piano di handoff multi-sessione (2027-01-02)

> **Status**: piano creato, 0/19 task core completati (MC-20/MC-21 opzionali, bloccati da decisione).
> **Origine**: analisi CodeGraph del 2027-01-02 su `.codegraph/codegraph.db` (indice v1.6.2, 1014 file, 1538 classi). Metriche: span `end_line - start_line + 1` dei nodi `kind='class'` (backend) e `kind='function'` (frontend).
> **Scope**: ridurre le classi/componenti "monster" del backend (`authglow/services/`, `repositories/file/keystore.py`) e i due componenti frontend piu grandi, **senza cambiare comportamento**, estraendo collaboratori dietro le facciate esistenti.
> **Fuori scope ora**: `Settings` (833 LOC ma 22 validator Pydantic coesi: e grande, non disordinato), repository CRUD generici (`FileUserRepository`, `PostgresUserRepository`, `FileRefreshTokenRepository`, `BaseFileRepository`), `JWTService` e script factory (vedi decisioni D1/D2), duplicati in `docs/internals/factory/reference/`.

## Come usare questo file (sessioni successive)

1. Leggi **Stato sessioni** in fondo e la wave corrente. Prendi il primo task `[ ]` non bloccato da una decisione (o quello indicato dall'utente).
2. Un task = un commit piccolo e verificabile (`refactor(scope): ...`). Prima di modificare, leggi **Files** e **Change**; non allargare lo scope senza aggiornare il piano.
3. **Nessun cambio di comportamento**: spostamento di codice e estrazione di collaboratori. Se emerge un bug, apri un task separato (non nasconderlo nel refactor).
4. Mantieni le **facade pubbliche**: nomi di classi, metodi, firme e path di import esistenti restano invariati. I nuovi moduli sono interni; i metodi vecchi delegano ai nuovi componenti.
5. Verifica durante il task: test mirati + lint/format sui file toccati. Prima di dichiarare chiuso il task esegui lo stesso gate della CI in modalita affected (vedi sotto). A chiusura wave (o prima della PR) esegui il gate `full` (timeout 300000). Non lanciare mai `pytest` o `npm test` nudi.
6. Quando chiudi un task: spunta `[ ]` -> `[x]`, aggiungi SHA commit e nota; aggiungi una riga in **Stato sessioni**. Se emerge un nuovo problema, crea un nuovo `MC-NNN` in coda.
7. Dopo spostamenti di codice consistenti, verifica l'indice con `codegraph status` (l'auto-sync impiega ~1s) e rimisura le LOC con la query in **Metriche**.

## Cross-cutting rules

- Workdir backend: `backend/`. Test mirati: `python -m pytest <files> -q --tb=line`. Non modificare `backend/tests/conftest.py`; per nuovi test iniettare `settings=test_settings` nei costruttori di servizi/repository.
- Workdir frontend: `frontend/`. Test mirati: `npm test -- src/<file>.test.tsx` oppure `npx vitest related --run <changed files>`. Typecheck/lint: `npm run lint` (e il gate affected per il build/typecheck).
- Gate condiviso (dalla root repo, prima di chiudere ogni task):
  `python backend/scripts/verify.py --mode affected --base origin/main`
  Chiusura wave / PR: `python backend/scripts/verify.py --mode full`.
- Lint/type backend sui file toccati: `ruff check <files>`, `ruff format --check <files>`, `mypy <files>`.
- Windows/PowerShell: non pipe-are l'output di pytest in `Select-String`/`tail`; lancialo diretto o in background.
- Se un test white-box accede a interni privati spostati (attributi `_cache`, `_resolver`, path helper, ecc.), aggiorna **solo** quel test nello stesso commit, senza cambiare l'asserzione di comportamento.
- Non modificare file protetti del gate (`verify.py`, `affected_tests.py`, `check_docs.py`, `factory_result_check.py`, `factory_loop.py`).

## Stato verificato (2027-01-02, baseline)

### Backend - classi per LOC (span CodeGraph)

| LOC | Membri | Classe | File | Suite di riferimento |
|---:|---:|---|---|---|
| 845 | 30 | `CIMDResolver` | `backend/authglow/services/cimd.py:893-1737` | `tests/unit/test_cimd.py`, `tests/integration/test_cimd_flows.py` |
| 833 | 22 | `Settings` (fuori scope) | `backend/authglow/core/config.py:115-947` | `tests/unit/test_config.py`, `test_admin_settings.py` |
| 674 | 19 | `JWTService` (opzionale, D1) | `backend/authglow/services/jwt.py:110-783` | 26 file di test (vedi `codegraph affected`) |
| 609 | 32 | `FileKeyStoreRepository` | `backend/authglow/repositories/file/keystore.py:130-738` | `tests/unit/repositories/file/test_keystore*.py`, `tests/unit/test_keyring_bootstrap.py`, `tests/unit/test_jwt_key_rotation.py` |
| 562 | 31 | `ResourceServerService` | `backend/authglow/services/resource_server.py:46-607` | `tests/unit/test_resource_server_api.py`, `tests/contracts/test_resource_contracts.py`, `tests/integration/test_resource_*.py` |
| 509 | 19 | `APIKeyService` | `backend/authglow/services/api_key.py:98-606` | `tests/unit/test_api_key.py`, `test_api_key_api.py`, `tests/integration/test_api_key_*.py` |
| 491 | 12 | `UserProfileService` | `backend/authglow/services/user_profile.py:46-536` | `tests/unit/test_user_profile.py`, `test_user_profile_api.py`, `test_user_pii_contract.py` |
| 464 | 23 | `UserService` | `backend/authglow/services/user.py:60-523` | `tests/unit/test_user_service_rehash.py`, `test_user_profile.py`, `tests/integration/test_auth_api.py` |
| 435 | 13 | `ClaimPolicyService` | `backend/authglow/services/claim_policy.py:173-607` | `tests/unit/test_claim_policy.py`, `test_claim_resolvers.py`, `tests/integration/test_oauth_client_claim_policy.py`, `test_rbac_jwt_injection.py` |
| 403 | 14 | `RefreshTokenService` | `backend/authglow/services/refresh_token.py:40-442` | `tests/unit/test_refresh_token.py`, `tests/unit/repositories/file/test_refresh_token.py`, `tests/integration/test_resource_bound_flow.py` |

Il file `backend/authglow/services/cimd.py` è 1794 LOC totali (la classe è 845, il resto sono parser/validator di modulo); `config.py`/`cimd.py` sono i due file più grandi del backend insieme a `api/oidc.py` (1452) e `api/admin_users.py` (1289), non toccati da questo piano.

### Frontend - componenti/funzioni per LOC

| LOC | Simbolo | File | Test esistente |
|---:|---|---|---|
| 626 | `ClaimPolicyEditor` | `frontend/src/components/admin/ClaimPolicyEditor.tsx:129-754` | **nessuno** (da creare in MC-01) |
| 585 | `ResourceServerForm` | `frontend/src/pages/admin/AdminResourceServersPage.tsx:714-1298` | `AdminResourceServersPage.test.tsx` |
| 391 | `AdminApiKeysPage` | `frontend/src/pages/admin/AdminApiKeysPage.tsx` | `AdminApiKeysPage.test.tsx` (backlog) |
| 363 | `AdminFederationPage` | `frontend/src/pages/admin/AdminFederationPage.tsx` | `AdminFederationPage.test.tsx` (backlog) |

### Metriche (rimisura dopo ogni task)

```bash
python -c '
import sqlite3
c = sqlite3.connect(".codegraph/codegraph.db")
rows = c.execute("""
  select name, file_path, (end_line - start_line + 1) as loc,
    (select count(*) from edges e join nodes m on m.id = e.target
      where e.source = c.id and e.kind = "contains"
        and m.kind in ("method", "function", "property")) as members
  from nodes c
  where c.kind = "class" and c.file_path like "backend/authglow/%"
  order by loc desc limit 20
""").fetchall()
for r in rows:
    print(f"{r[2]:5d} LOC | {r[3]:3d} members | {r[0]} ({r[1]})")
'
```

Per il frontend, stessa query con `kind in ("function","component")` e `file_path like "frontend/src/%"`.

## Decisioni

| ID | Decisione | Proposta | Blocca |
|----|-----------|----------|--------|
| D1 | Refactor `JWTService` (674 LOC, 26 file di test) in questo piano o in un piano separato? | **Proposta: rimandare** a un piano dedicato dopo la chiusura di MC-01..MC-19; alto blast radius e nessun dolore operativo immediato | MC-20 |
| D2 | Script factory (`BatchRunner` 801, `Publisher` 588, `FactoryLoop` 451) e copie in `docs/internals/factory/reference/`: allineare/deduplicare o lasciare fuori scope? | **Proposta: fuori scope** (non sono runtime AuthGlow; le copie reference sono snapshot documentali) | MC-21 |
| D3 | Repository CRUD grandi (`FileUserRepository` 420, `PostgresUserRepository` 399, `FileRefreshTokenRepository` 380, `BaseFileRepository` 371): giro successivo? | **Proposta: backlog** dopo questo piano; prima servono seam condivisi con i protocolli | - |

Se l'utente non indica diversamente, MC-01..MC-19 procedono con le proposte sopra; le decisioni bloccano solo i task opzionali indicati.

## Riepilogo task

| ID | Wave | Area | Task | Dipende |
|----|------|------|------|---------|
| MC-01 | 0 | Frontend test | Caratterizzazione `ClaimPolicyEditor` | - |
| MC-02 | 1 | CIMD | Estrarre fetch/DNS/TLS in `cimd_fetch.py` | - |
| MC-03 | 1 | CIMD | Estrarre cache/stale/metadata e spezzare `resolve_metadata` | MC-02 |
| MC-04 | 1 | CIMD | Estrarre parser/validator documento in `cimd_document.py` | MC-02, MC-03 |
| MC-05 | 2 | Keystore | Estrarre layout/PEM I/O in `keystore_io.py` | - |
| MC-06 | 2 | Keystore | Estrarre bootstrap/migrazione/auto-rotazione | MC-05 |
| MC-07 | 3 | ResourceServer | Estrarre gestione client introspection | - |
| MC-08 | 3 | ResourceServer | Estrarre gestione grant | MC-07 |
| MC-09 | 3 | APIKey | Estrarre lockout/tracking uso | - |
| MC-10 | 3 | APIKey | Estrarre pipeline di validazione | MC-09 |
| MC-11 | 3 | ClaimPolicy | Estrarre risoluzione claim | - |
| MC-12 | 3 | RefreshToken | Estrarre rotazione/revoca famiglia | - |
| MC-13 | 3 | User | Estrarre sicurezza login/lockout | - |
| MC-14 | 3 | UserProfile | Estrarre flussi account (password/email/delete) | MC-13 |
| MC-15 | 4 | Frontend | Hook `useClaimPolicyEditor` | MC-01 |
| MC-16 | 4 | Frontend | Sotto-componenti `ClaimPolicyEditor` | MC-15 |
| MC-17 | 4 | Frontend | Estrarre `ResourceServerForm` in file proprio | - |
| MC-18 | 4 | Frontend | Hook `useResourceServerForm` | MC-17 |
| MC-19 | 4 | Frontend | Sotto-componenti `ResourceServerForm` | MC-18 |
| MC-20 | 5 | JWT (opt) | Decomposizione `JWTService` | D1 |
| MC-21 | 5 | Factory (opt) | Deduplica script factory | D2 |

---

## Wave 0 - Safety net

### [ ] MC-01 - Caratterizzazione `ClaimPolicyEditor` prima del refactor
- **Goal**: coprire il comportamento attuale del componente (oggi nessun test) prima di spostare any state/handler.
- **Files**: nuovo `frontend/src/components/admin/ClaimPolicyEditor.test.tsx` (nessuna modifica al componente).
- **Change**
  1. Test con policy mockata via `useApiQuery`/`api`: caricamento regole nel draft.
  2. Flussi: apri form add, aggiungi regola; modifica regola; elimina regola.
  3. Validazione form: `claim_name` vuoto/riservato/invalido (`validateFieldName`), `include_in` vuoto, `source_config` mancante per il picker attivo, valore statico mancante.
  4. Salvataggio (`PUT` + refetch), errore di salvataggio mostrato, revert, delete-all (`DELETE` + conferma), apply template.
  5. Chiusura con dirty state: conferma richiesta; chiusura pulita immediata; `beforeunload` registrato solo se dirty.
- **Tests**: `cd frontend && npm test -- src/components/admin/ClaimPolicyEditor.test.tsx`; `npm run lint`.
- **Done when**: i test passano sul componente invariato e coprono i rami principali di `submitForm`, `handleSave`, `handleRevert`, `handleDeleteAll`, `applyTemplate`, `requestClose`.
- **Risk**: basso; test=new file, zero modifiche di produzione.

---

## Wave 1 - CIMDResolver (`services/cimd.py`)

Baseline: classe 845 LOC / 30 membri. Obiettivo finale: `CIMDResolver` <= ~350 LOC, nessun metodo > ~120 LOC, `services/cimd.py` solo facade/glue con re-export dei simboli pubblici.

### [ ] MC-02 - Estrarre il fetch HTTP/DNS/TLS in `CIMDFetcher`
- **Goal**: togliere da `CIMDResolver` tutta la parte transport (circa 300 LOC, incluso `_perform_fetch` da 270 righe).
- **Files**: `backend/authglow/services/cimd.py`, nuovo `backend/authglow/services/cimd_fetch.py`; eventuali ritocchi a `backend/tests/unit/test_cimd.py` per accessi a interni privati.
- **Change**
  1. Nuovo `CIMDFetcher` con dipendenze iniettate: `settings`, `transport`, `http_client`, `dns_resolver`, `clock`, `pin_connections`.
  2. Sposta in `CIMDFetcher`: `_normalize_dns_result`, `_resolve_host_addresses`, `_should_pin`, `_build_target_url`, `_tls_context`, `_perform_fetch`, `_decode_json`, piu lo stato per-host di failure/backoff (`_host_failures`, `_backoff_active`, `_record_host_failure`, `_clear_host_failure`).
  3. Spezza `_perform_fetch` in 2-3 helper privati (preparazione richiesta/pin, invio+limite bytes, decodifica/mappatura errori), mantenendo identici timeout, limiti di risposta, gestione DNS/SSRF e messaggi d'errore.
  4. `CIMDResolver.__init__` conserva gli stessi parametri keyword e costruisce `self._fetcher`; `CIMDResolver` delega. Nessun import esterno cambia.
- **Tests**: `cd backend && python -m pytest tests/unit/test_cimd.py tests/integration/test_cimd_flows.py -q --tb=line`.
- **Done when**: suite CIMD verde senza modifiche di comportamento; `CIMDResolver` perde ~300 LOC; `CIMDFetcher` ha metodi sotto ~100 LOC; `ruff check`/`format` e gate affected verdi.
- **Risk**: medio; la suite unit copre SSRF, pinning, timeout, stale/304 e backoff.

### [ ] MC-03 - Estrarre cache/metadata e spezzare `resolve_metadata`
- **Goal**: separare lo stato di cache/stale-grace/metadata-change dalla orchestrazione; ridurre `resolve_metadata` (190 LOC) a fasi leggibili.
- **Files**: `backend/authglow/services/cimd.py`, nuovo `backend/authglow/services/cimd_cache.py`.
- **Change**
  1. Nuovo `CIMDResolutionCache` che incapsula `_cache`, `_known_metadata`, `_known_security_fields`, `_locks`, `_effective_ttl`, `_stale_grace`, `_within_stale_grace`, `_resolution_from_entry`, `_changed_fields`, `_refresh_entry_from_304`, `clear_cache` e l'accesso per chiave (get/put/lock).
  2. `CIMDResolver.resolve_metadata` diventa orchestrazione in 3 fasi: lookup cache -> fetch+validate documento (via `CIMDFetcher`) -> aggiornamento cache/risoluzione; estrai helper privati per ciascuna fase.
  3. Mantieni identiche precedenze (`fetch_document` iniettato vs `transport`/HTTP client), semantica stale-if-error, invalidazione su metadata/security fields cambiati, e `CIMDResolution` restituita.
  4. `CIMDResolver` conserva l'API pubblica (`resolve`, `resolve_client`, `resolve_client_id`, `resolve_ephemeral_client`, `validate_url`, `assert_client_id_allowed`, `clear_cache`).
- **Tests**: `cd backend && python -m pytest tests/unit/test_cimd.py tests/integration/test_cimd_flows.py -q --tb=line`.
- **Done when**: suite CIMD verde; `CIMDResolver` <= ~350 LOC e nessun metodo oltre ~120 LOC; gate affected verde.
- **Risk**: medio; copertura forte su cache TTL/stale/304 in `TestCaching` e `TestMetadataChangeInvalidation`.

### [ ] MC-04 - Estrarre parser/validator documento in `cimd_document.py`
- **Goal**: ridurre `services/cimd.py` a resolver + glue, spostando i ~890 LOC di funzioni pure di modulo.
- **Files**: `backend/authglow/services/cimd.py`, nuovo `backend/authglow/services/cimd_document.py`.
- **Change**
  1. Sposta in `cimd_document.py` tipi/eccezioni e funzioni pure: `CIMDResolutionError`, `ParsedCIMDURL`, `ValidatedCIMDDocument`, `CIMDResolution`, helper URL/IP/porta/path, `parse_cimd_client_id_url`, `validate_cimd_client_id_url`, `validate_cimd_redirect_uri`, `validate_cimd_informative_uri`, `_validate_public_jwks`, `_validate_document_fields`, `validate_cimd_document`, `build_cimd_oauth_client`, `redirect_uri_matches`, `_parse_cache_control`, `_cimd_protected_identifiers`, helper vari.
  2. `services/cimd.py` importa e **ri-esporta** tutti i nomi pubblici usati oggi, cosi `from authglow.services.cimd import ...` continua a funzionare senza toccare callers/tests.
  3. Non introdurre un package `services/cimd/` in questo giro: restano moduli sibling (`cimd.py`, `cimd_fetch.py`, `cimd_cache.py`, `cimd_document.py`).
- **Tests**: `cd backend && python -m pytest tests/unit/test_cimd.py tests/integration/test_cimd_flows.py tests/unit/test_oauth2.py -q --tb=line`.
- **Done when**: nessun import esterno modificato; `services/cimd.py` <= ~450 LOC; suite CIMD e OAuth2 verde; gate affected verde.
- **Risk**: basso/medio; puro spostamento con re-export.

---

## Wave 2 - FileKeyStoreRepository (`repositories/file/keystore.py`)

Baseline: 609 LOC / 32 membri. Obiettivo finale: <= ~350 LOC e <= ~20 membri; protocollo `KeyStoreRepository` invariato.

### [ ] MC-05 - Estrarre layout file/PEM I/O in `keystore_io.py`
- **Goal**: togliere dal repository la conoscenza di path e lettura/scrittura PEM.
- **Files**: `backend/authglow/repositories/file/keystore.py`, nuovo `backend/authglow/repositories/file/keystore_io.py`.
- **Change**
  1. Nuovo componente `KeyStoreIO` (o `KeyStoreLayout` + `KeyStorePemStore`) con: `_resolve_root_dir`-equivalenti/path helper (`_kid_dir`, `_keyring_path`, legacy/kid paths), `_read_kid_pems`, `_write_kid_pems`, `_write_active_copies`, `read_public_key` e letture PEM collegate.
  2. Costruito con l'accesso fsspec/`AsyncFileSystem` del repository (o con callbacks `read_bytes`/`write_bytes`/`exists`); `FileKeyStoreRepository` delega.
  3. **Non** spostare `_load_keyring`/`_save_keyring` (CAS versionato e `ConcurrentWriteError` restano nel repository/BaseFileRepository) ne `_ensure_loaded`/`_reload_keyring`.
- **Tests**: `cd backend && python -m pytest tests/unit/repositories/file/test_keystore.py tests/unit/repositories/file/test_keystore_shared_backend.py tests/unit/test_keyring_bootstrap.py tests/unit/test_jwt_key_rotation.py -q --tb=line`.
- **Done when**: suite keystore/bootstrap/rotation verde; layout PEM esterno al repository; gate affected verde.
- **Risk**: basso/medio; test coprono round-trip, legacy e shared backend.

### [ ] MC-06 - Estrarre bootstrap/migrazione/auto-rotazione in `keystore_lifecycle.py`
- **Goal**: separare la policy di ciclo di vita chiavi dalla persistenza primitiva.
- **Files**: `backend/authglow/repositories/file/keystore.py`, nuovo `backend/authglow/repositories/file/keystore_lifecycle.py`.
- **Change**
  1. Nuovo componente `KeyStoreLifecycle` (dipendenze: repository, IO; o callback di persistenza) che possiede `bootstrap_if_missing`, `_migrate_legacy`, `_generate_fresh`, `auto_rotate_if_needed`.
  2. `FileKeyStoreRepository` conserva i metodi pubblici del protocollo e delega; `rotate` e `revoke` restano nel repository come primitive di persistenza (usate da lifecycle e dai test).
  3. Mantieni identiche logiche di reload su `ConcurrentWriteError`, messaggi/log structlog, eta di rotazione e scrittura delle copie legacy.
- **Tests**: come MC-05 + `tests/unit/repositories/test_protocols.py`.
- **Done when**: suite verde; `FileKeyStoreRepository` <= ~350 LOC e <= ~20 membri; gate affected verde.
- **Risk**: medio; la semantica CAS/concorrenza e coperta da `test_keystore.py`/`test_keyring_bootstrap.py`.

---

## Wave 3 - Servizi core

### [ ] MC-07 - ResourceServerService: estrarre la gestione client introspection
- **Goal**: separare CRUD server da link/unlink/creazione client introspection.
- **Files**: `backend/authglow/services/resource_server.py`, nuovo `backend/authglow/services/resource_server_introspection.py`.
- **Change**
  1. Nuovo `ResourceServerIntrospectionService` con: `_validate_introspection_client`, `_validate_optional_introspection_client`, `list_introspection_client_candidates`, `link_introspection_client`, `unlink_introspection_client`, `create_dedicated_introspection_client`.
  2. Dipendenze esplicite: repository resource server, `OAuth2ClientStorage`/repository client, settings, helper di hashing/segreti gia usati. Nessun accesso a stato interno del servizio.
  3. Metodi omonimi di `ResourceServerService` restano come deleghe; messaggi/eccezioni invariati.
- **Tests**: `cd backend && python -m pytest tests/unit/test_resource_server_api.py tests/unit/test_resource_uri.py tests/integration/test_resource_bound_flow.py tests/integration/test_resource_grants_introspection.py -q --tb=line`.
- **Done when**: suite verde; servizio principale perde ~120 LOC; gate affected verde.
- **Risk**: medio; la creazione del client dedicato tocca storage client e deve restare atomica come oggi.

### [ ] MC-08 - ResourceServerService: estrarre la gestione grant
- **Goal**: separare CRUD server da grant review/upsert/revoke; portare il servizio <= ~300 LOC.
- **Files**: `backend/authglow/services/resource_server.py`, nuovo `backend/authglow/services/resource_server_grants.py`.
- **Change**
  1. Nuovo `ResourceServerGrantService` con: `list_grants`, `_validate_grant_payload`, `create_or_update_grant`, `upsert_grant`, `revoke_grant`, piu i controlli di esistenza server/URI necessari.
  2. `ResourceServerService` delega i metodi pubblici omonimi (compatibilita con i 4 grant OAuth che lo importano).
  3. Non spostare `canonicalize_resource_uri`/`allow_loopback_http`/`preview_resource_uri` (usati trasversalmente).
- **Tests**: `cd backend && python -m pytest tests/unit/test_resource_server_api.py tests/unit/test_consent_resource_surfaces.py tests/contracts/test_resource_contracts.py tests/integration/test_resource_bound_flow.py tests/integration/test_resource_bound_mfa_federation.py tests/integration/test_resource_grants_introspection.py -q --tb=line`.
- **Done when**: suite verde; `ResourceServerService` <= ~300 LOC; gate affected verde.
- **Risk**: medio; grant usati dai 4 grant OAuth e dai flow resource-bound.

### [ ] MC-09 - APIKeyService: estrarre lockout e tracking uso
- **Goal**: togliere dal servizio la macchina a stati di lockout/usage.
- **Files**: `backend/authglow/services/api_key.py`, nuovo `backend/authglow/services/api_key_lockout.py`.
- **Change**
  1. Nuovo `APIKeyLockoutTracker` (dipendenze: repository API key, `api_key_cache`, settings, `named_lock`) con `record_failed_validation`, `is_key_locked`, `reset_failed_validations`, `record_usage`, `track_usage`.
  2. Mantieni lo stesso locking per `api_key:{id}`, la stessa invalidazione cache e la stessa policy `api_key_max_failed_attempts` / `api_key_lockout_minutes`.
  3. `APIKeyService` delega i metodi omonimi.
- **Tests**: `cd backend && python -m pytest tests/unit/test_api_key.py tests/unit/test_api_key_api.py tests/integration/test_api_key_safeword.py -q --tb=line`.
- **Done when**: suite verde; lockout/usage fuori dal servizio; gate affected verde.
- **Risk**: basso/medio; copertura lockout/usage in `test_api_key.py`.

### [ ] MC-10 - APIKeyService: estrarre la pipeline di validazione
- **Goal**: separare autenticazione chiave (lookup, verify bcrypt, IP allowlist) dal CRUD; servizio <= ~250 LOC.
- **Files**: `backend/authglow/services/api_key.py`, nuovo `backend/authglow/services/api_key_validation.py`.
- **Change**
  1. Nuovo `APIKeyAuthenticator` (dipendenze: repository, cache, lockout tracker, settings) con `validate_key`, `validate_and_track` e helper puri `_ip_allowed`, verifica hash via `run_cpu_bound`.
  2. Spezza `validate_and_track` (86 LOC) in helper: lookup/lock check, verifica candidati con controlli active/expiry/IP, aggiornamento successo atomico.
  3. Ordine dei controlli, eccezione `APIKeyLockedException`, logging `api_key_ip_blocked` e reset lockout su successo devono restare identici.
- **Tests**: come MC-09 + `tests/integration/test_api_key_claim_policy.py`.
- **Done when**: suite verde; `APIKeyService` <= ~250 LOC; gate affected verde.
- **Risk**: medio; pipeline hot path token/API-key, coperta da unit + integration.

### [ ] MC-11 - ClaimPolicyService: estrarre la risoluzione claim
- **Goal**: separare CRUD policy/template dall'evaluator che costruisce i claim (`build_claims` 122 LOC + helper).
- **Files**: `backend/authglow/services/claim_policy.py`, nuovo `backend/authglow/services/claim_resolution.py`.
- **Change**
  1. Nuovo `ClaimEvaluator` con `build_claims`, `_default_rules`, `_resolve_rbac`, `_resolve_source`; dipendenze iniettate (repo RBAC, user/preferences, settings, registry resolver custom).
  2. `ClaimPolicyService.build_claims` delega; CRUD policy (`get/save/delete`, API-key policy, template) resta nel servizio.
  3. Spezza `build_claims` in fasi: raccolta regole applicabili -> valutazione regola -> filtro target/scope -> merge con claim di default; nessun cambio di merge/reserved-key filtering.
  4. Preserva l'API pubblica dei resolver custom (`register_claim_resolver` e import path usati dai test) tramite re-export.
- **Tests**: `cd backend && python -m pytest tests/unit/test_claim_policy.py tests/unit/test_claim_resolvers.py tests/unit/repositories/file/test_claim_policy.py tests/integration/test_oauth_client_claim_policy.py tests/integration/test_rbac_jwt_injection.py tests/integration/test_api_key_claim_policy.py -q --tb=line`.
- **Done when**: suite verde; `ClaimPolicyService` <= ~250 LOC; nessun metodo del resolver oltre ~70 LOC; gate affected verde.
- **Risk**: medio/alto (11 importer, claim emessi nei token); suite ricca, spostamento prima senza riscrivere la logica.

### [ ] MC-12 - RefreshTokenService: estrarre rotazione e revoca famiglia
- **Goal**: separare creazione/lettura/listing da rotazione e revoca a cascata.
- **Files**: `backend/authglow/services/refresh_token.py`, nuovo `backend/authglow/services/refresh_token_rotation.py`.
- **Change**
  1. Nuovo componente con `validate_and_rotate`, `revoke_token`, `revoke_token_by_id`, `_revoke_token_family`, `_revoke_descendants`, `revoke_user_tokens`; dipendenze: repository refresh token, settings, lock condivisi.
  2. `RefreshTokenService` conserva i metodi pubblici come deleghe; `create_refresh_token`, `get_refresh_token*`, `list_all_tokens`, `cleanup_expired_tokens` restano nel servizio.
  3. Spezza `validate_and_rotate` (102 LOC) in helper mantenendo nello stesso ordine: controllo esistenza/scadenza/revoca, rilevamento riuso, revoca famiglia, creazione nuovo token e persistenza. Atomicita e `named_lock` invariati.
- **Tests**: `cd backend && python -m pytest tests/unit/test_refresh_token.py tests/unit/repositories/file/test_refresh_token.py tests/integration/test_resource_bound_flow.py tests/unit/test_admin_api_mutations.py -q --tb=line`.
- **Done when**: suite verde; `RefreshTokenService` <= ~200 LOC; `validate_and_rotate` scomposto in helper < ~50 LOC; gate affected verde.
- **Risk**: alto sulle rotazioni/riuso; non cambiare l'ordine delle operazioni ne le eccezioni.

### [ ] MC-13 - UserService: estrarre sicurezza login e sessioni concorrenti
- **Goal**: togliere da `UserService` contatori login, lockout account e controllo sessioni concorrenti.
- **Files**: `backend/authglow/services/user.py`, nuovo `backend/authglow/services/user_login_security.py`.
- **Change**
  1. Nuovo `UserLoginSecurity` con `update_last_login`, `record_failed_login`, `reset_failed_login_attempts`, `clear_failed_login_attempts`, `is_account_locked`, `check_and_enforce_concurrent_sessions`; dipendenze: repository utente, settings, refresh token service (per enumerare sessioni), lock.
  2. `UserService` delega i metodi omonimi e conserva CRUD/anagrafica, password (`set_password`, `verify_and_maybe_rehash_password`), federated identity, stats.
  3. Mantieni invariati soglie lockout, reset contatori, cache invalidation e semantica di `check_and_enforce_concurrent_sessions`.
- **Tests**: `cd backend && python -m pytest tests/unit/test_user_service_rehash.py tests/unit/test_user_profile.py tests/integration/test_auth_api.py tests/integration/test_mfa_api.py -q --tb=line`.
- **Done when**: suite verde; `UserService` <= ~300 LOC; gate affected verde.
- **Risk**: medio; login path ampiamente coperto ma sensibile.

### [ ] MC-14 - UserProfileService: estrarre i flussi account
- **Goal**: separare profilo/preferenze dai flussi di sicurezza account; ridurre i metodi lunghi (`change_email` 73 LOC, `change_password` 58, `delete_account` 58).
- **Files**: `backend/authglow/services/user_profile.py`, nuovo `backend/authglow/services/user_account_flows.py`.
- **Change**
  1. Nuovo `UserAccountFlows` con `change_password`, `change_email`, `delete_account`, `deactivate_account`, `reactivate_account`, `_revoke_user_tokens`, `_purge_user_pii`; dipendenze: `UserService`, repository/profilo preferenze, servizi di verifica/notifica gia usati.
  2. `UserProfileService` delega i metodi omonimi e conserva `get/update_user_profile`, preference get/update.
  3. Spezza `change_email` in fasi (verifica password/identita, controllo unicita, aggiornamento, side effect di revoca/notifica) senza cambiare l'ordine ne le transizioni di errore. Dipende da MC-13 per riuso pulito di `UserLoginSecurity`/revoca sessioni.
- **Tests**: `cd backend && python -m pytest tests/unit/test_user_profile.py tests/unit/test_user_profile_api.py tests/unit/test_user_pii_contract.py tests/unit/test_webhooks_b3_emissions.py -q --tb=line`.
- **Done when**: suite verde; `UserProfileService` <= ~250 LOC; metodi estratti < ~50 LOC; gate affected verde.
- **Risk**: alto (multi-servizio, PII, notifiche); spostamento prima, split interno poi, test unit/API/PII come rete.

---

## Wave 4 - Frontend

Baseline: `ClaimPolicyEditor` 626 LOC (senza test fino a MC-01), `ResourceServerForm` 585 LOC dentro `AdminResourceServersPage.tsx` (1299 LOC totali).

### [ ] MC-15 - Estrarre `useClaimPolicyEditor`
- **Goal**: togliere dal componente stato dati, mutazioni e guardie di uscita.
- **Files**: `frontend/src/components/admin/ClaimPolicyEditor.tsx`, nuovo `frontend/src/components/admin/useClaimPolicyEditor.ts`; `ClaimPolicyEditor.test.tsx` (MC-01) resta la suite di regressione.
- **Change**
  1. Hook `useClaimPolicyEditor({ queryKey, policyUrl, subjectId })` che incapsula: `useApiQuery`, `draft`/`dirty`/`saving`/`error`, sync da `policy`, `updateRule`/`addRule`/`removeRule`, `handleSave`/`handleRevert`/`handleDeleteAll`/`applyTemplate`, listener `beforeunload`.
  2. Il componente consuma l'hook e mantiene solo stato UI locale (form add/edit, conferma dirty close, modal).
  3. Tipi e chiavi esistenti invariati; nessun cambio di testi/notifiche/endpoint.
- **Tests**: `cd frontend && npm test -- src/components/admin/ClaimPolicyEditor.test.tsx`; `npm run lint`; `npx vitest related --run src/components/admin/ClaimPolicyEditor.tsx`.
- **Done when**: test MC-01 verdi senza modifiche alle asserzioni; componente <= ~450 LOC; gate affected verde.
- **Risk**: basso/medio; rete di sicurezza MC-01.

### [ ] MC-16 - Spezzare la UI di `ClaimPolicyEditor` in sotto-componenti
- **Goal**: ridurre il JSX monolitico e portare il componente <= ~250 LOC.
- **Files**: `frontend/src/components/admin/ClaimPolicyEditor.tsx`, nuovi file in `frontend/src/components/admin/` (es. `ClaimRuleFormModal.tsx`, `ClaimRuleList.tsx`).
- **Change**
  1. Estrai il form add/edit regola (campi, picker source/config, validazione `validateFieldName`, errori, submit) in `ClaimRuleFormModal.tsx` con callback tipizzate.
  2. Estrai la lista righe regole (modifica/elimina, badge/help, drag o ordinamento se presente) in `ClaimRuleList.tsx`.
  3. `ClaimPolicyEditor` resta composizione di header/lista/toolbar/footer/confirm; props pubbliche del componente invariate. Segui lo stile esistente (named export, `Props` interface, Tailwind + `cn()`).
- **Tests**: come MC-15 (`ClaimPolicyEditor.test.tsx` + related); `npm run lint`.
- **Done when**: test verdi; `ClaimPolicyEditor` <= ~250 LOC; nessun duplicate di handler tra componente e figli; gate affected verde.
- **Risk**: basso/medio; test di caratterizzazione MC-01 coprono i flussi principali.

### [ ] MC-17 - Estrarre `ResourceServerForm` in un file dedicato
- **Goal**: togliere 585 LOC da `AdminResourceServersPage.tsx` senza cambiarne il comportamento.
- **Files**: `frontend/src/pages/admin/AdminResourceServersPage.tsx`, nuovo `frontend/src/pages/admin/ResourceServerForm.tsx` (o `components/admin/resource-server/ResourceServerForm.tsx` se preferisci; scegli una sola posizione e aggiorna gli import).
- **Change**
  1. Sposta `ResourceServerForm` e gli helper solo-form (`defaultPolicyForKind`, `scopesFromServer`, `EMPTY_SCOPE`, `formatResourceServerError` se non usati altrove) nel nuovo file.
  2. `AdminResourceServersPage.tsx` importa il form; se il test o altri file importano `ResourceServerForm` dal modulo pagina, mantieni un re-export.
  3. Nessun cambio di props, testid, testi o chiamate API.
- **Tests**: `cd frontend && npm test -- src/pages/admin/AdminResourceServersPage.test.tsx`; `npm run lint`; `npx vitest related --run src/pages/admin/AdminResourceServersPage.tsx`.
- **Done when**: test pagina verdi; `AdminResourceServersPage.tsx` <= ~750 LOC; `ResourceServerForm.tsx` ~600 LOC; gate affected verde.
- **Risk**: basso; spostamento meccanico con test esistente.

### [ ] MC-18 - Estrarre `useResourceServerForm`
- **Goal**: togliere dal form stati, validazione payload, submit e azioni introspection.
- **Files**: `frontend/src/pages/admin/ResourceServerForm.tsx` (o percorso scelto in MC-17), nuovo `frontend/src/pages/admin/useResourceServerForm.ts`.
- **Change**
  1. Hook che incapsula: stato campi (name, resourceUri, kind, description, policy, scopes, advanced fields, lifetime, linked/selected client), query candidati introspection, `uriPreview`, `handleKindChange`, scope add/remove/update, `handleLinkExisting`, `handleUnlink`, `createDedicatedClient`, validazione e costruzione payload in `handleSubmit` (79 LOC).
  2. Spezza `handleSubmit` in helper puri di validazione/normalizzazione (`buildResourceServerPayload` o simili) testabili; il form consuma l'hook.
  3. Mantieni inviolati endpoint, payload, messaggi errore (`formatResourceServerError`), notifiche e callback (`onSaved`, `onRefresh`, `onIntrospectionSecret`).
- **Tests**: `AdminResourceServersPage.test.tsx`; `npm run lint`; related run su `ResourceServerForm.tsx` e hook.
- **Done when**: test verdi; form <= ~350 LOC; logica di submit/validazione fuori dal JSX; gate affected verde.
- **Risk**: medio; il form copre create/edit, kind/policy, introspection e lifetime.

### [ ] MC-19 - Spezzare la UI di `ResourceServerForm`
- **Goal**: estrarre le sezioni JSX principali e portare il form <= ~250 LOC.
- **Files**: `ResourceServerForm.tsx`, nuovi `ResourceServerIntrospectionSection.tsx`, `ResourceServerScopesEditor.tsx`, eventuale `ResourceServerMetadataFields.tsx` in `frontend/src/pages/admin/`.
- **Change**
  1. Sezione client introspection (select candidati, link/unlink, crea dedicato, secret display) in un componente con props/hook condiviso.
  2. Editor scope (righe nome/display/descrizione, add/remove) in un componente controllato.
  3. Campi metadati avanzati (logo/documentation/policy/tos URI, lifetime) in un componente; il form resta composizione e submit.
- **Tests**: come MC-18; `npm run lint`.
- **Done when**: test verdi; `ResourceServerForm` <= ~250 LOC; nessuna regressione su testid/label; gate affected verde.
- **Risk**: basso/medio; test di pagina coprono i flussi.

---

## Wave 5 - Opzionale (bloccata da decisioni)

### [ ] MC-20 - (D1) Decomposizione `JWTService`
- **Goal**: separare gestione keyring/snapshot dal encode/decode token.
- **Files**: `backend/authglow/services/jwt.py`, nuovi moduli da decidere in sede (es. `jwt_keyring.py`, `jwt_tokens.py`).
- **Change**: da definire in un piano dedicato: `JWTService` e 674 LOC con 26 file di test e 19 importer; serve prima un inventario dei callers e dei test white-box.
- **Tests**: suite JWT completa + conformance + integration OAuth/OIDC; gate full.
- **Done when**: definito solo dopo D1=yes.
- **Risk**: alto (firma token, keyring, sicurezza).

### [ ] MC-21 - (D2) Deduplica script factory
- **Goal**: decidere se `backend/scripts/factory/*` e `docs/internals/factory/reference/scripts/factory/*` devono restare copie o essere generati/condivisi.
- **Files**: `backend/scripts/factory/batch.py`, `publish.py`, `loop.py`, `agent.py`, copie in `docs/internals/factory/reference/scripts/factory/`.
- **Change**: da definire dopo D2; se si tocca, aggiornare entrambi o eliminare la copia reference con nota in docs.
- **Tests**: test script factory esistenti (vedi `backend/tests` / verify) + `check_docs.py`.
- **Done when**: definito solo dopo D2=yes.
- **Risk**: basso per runtime AuthGlow, medio per la documentazione/factory.

---

## Stato sessioni

| Data | Task chiusi | Commit | Note |
|------|-------------|--------|------|
| 2027-01-02 | Piano creato (0/21) | - | Baseline CodeGraph: CIMDResolver 845 LOC, FileKeyStoreRepository 609, ResourceServerService 562, APIKeyService 509, UserProfileService 491, UserService 464, ClaimPolicyService 435, RefreshTokenService 403; ClaimPolicyEditor 626, ResourceServerForm 585 |
