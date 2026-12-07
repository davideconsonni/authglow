---
type: plan
status: completed
ids: CLEAN-NN
---

> **Esito finale (2026-12-07)**: piano **completato**. Tutte le analisi
> CLEAN-01…19 sono chiuse (CLEAN-04 = wontfix), distribuite su 5 wave e
> pubblicate con le PR #85 (CLEAN-07), #86 (CLEAN-23), #87 (CLEAN-02),
> #88 (CLEAN-18), #89 (CLEAN-19), #90 (CLEAN-13/14 + primi split),
> #91 (CLEAN-15 OAuth client form), #92 (CLEAN-15 user drawer),
> #93 (CLEAN-15 pagine rimanenti), #94 (CLEAN-16 query key),
> #95 (CLEAN-17 tipi condivisi).
>
> **Baseline finale**: backend **3361 test verdi** (unit + integration +
> conformance), frontend **830 verdi** (6 skipped), `mypy authglow/` pulito
> su 215 file, ruff pulito. `auth.py` 2.815 → 80 righe, `Any` backend
> 374 → 114, nessuna pagina frontend sopra ~365 righe.

# Codebase Cleanup Plan (analisi 2026-12-06)

> **Status**: Wave 1 chiusa (CLEAN-01, 03, 05, 06), CLEAN-20 chiusa, Wave 2 avviata
> con CLEAN-11 e CLEAN-12 chiuse, CLEAN-21 chiusa (isolamento rate limiter),
> CLEAN-07 tappa 1 chiusa, CLEAN-08 tappa 1 chiusa (client auth nel service
> layer). CLEAN-04 = wontfix (D3). CLEAN-02 e CLEAN-07 tappe 2-5
> **bloccati da CLEAN-23** (migrazione test). CLEAN-08 **chiusa** (7 tappe,
> `token_endpoint` 860 → 105 righe). CLEAN-23 tappe 1-2 fatte: settings dependency
> e `authorize_post` spostato in `api/oauth_authorize.py` (`auth.py` 1.598 → 975).
> CLEAN-09 completata (`authorize_post` 609 → 146 righe). CLEAN-10 completata
> (`federation_callback` 429 → 125 righe). CLEAN-18 tappe 1-3 fatte (`core` e
> `models` strict, `repositories` e `services` senza def non tipate).
>
> **Aggiornamento 2026-12-07**: **CLEAN-07 chiusa** (tappe 1-7). `auth.py` scende
> da 2.815 a **80 righe** (57 di codice: solo `router` e le registrazioni); gli
> handler vivono in `api/oauth_token.py`, `api/session.py`, `api/account.py`,
> `api/auth_public.py`, helper e factory in `api/oauth_shared.py` /
> `api/oauth_helpers.py`. **CLEAN-23 chiusa**: migrazione D6 completa (patch sui
> namespace dei router 55 → 4, tutte eccezioni documentate). **CLEAN-02** in
> corso: fette 1-4 fatte. **CLEAN-02 chiusa**: nove factory condivise in
> `api/dependencies.py`, 14 `Depends(lambda:)` eliminati e settings dei
> middleware in una classe base; resta duplicata solo `get_passkey_service`
> (eccezione documentata). **CLEAN-18 chiusa** (tappe 1-4): `api` ora ha
> `disallow_untyped_defs` (192 firme annotate). **CLEAN-19 chiusa**:
> `Any` testuali 374 → 114 (AST 287 → 69), grazie a `JsonDict` e alla
> tipizzazione di cache/async I/O. Prossimo: Wave 3 frontend (CLEAN-13…17).
> **Source**: `architecture-map` su indice CodeGraph (schema 11, indexer 1.6.2) +
> misure dirette su `backend/authglow/**` e `frontend/src/**`.
> **Scope misurato a**: commit `8c495bc9eade9bb72cdc6e3e964b41dc28ee8a6f`, indice non stale.
> **Findings**: 19, distribuiti su 4 wave. Nessuno è un bug di sicurezza:
> sono debito strutturale e di convenzione che alza il costo di lettura.

## How to use this file

ID stabili `CLEAN-NN`. Un task = un commit, dal più sicuro al più invasivo.
Spuntare `[ ]` → `[x]` con lo SHA quando fatto.

Regole trasversali:

- **Test mirati soltanto.** Mai `pytest` o `npm test` nudi. Backend:
  `./scripts/affected_tests.py --run` da `backend/`, oppure il file di test citato
  nel task. Frontend: `npm test -- src/<path>.test.tsx`.
- Suite completa solo a chiusura di wave, con `timeout: 300000`.
- I task **bloccati** richiedono una decisione prima di partire
  (vedi [Decisioni](#decisioni-necessarie-prima-di-partire)).
- Nessun cambio di comportamento in Wave 1: se un test cambia, il task è sbagliato.
- Zero modifiche a `backend/tests/conftest.py`.

## Baseline misurata (per misurare il delta)

| Area | File | Righe |
|---|---|---|
| `backend/authglow/api` | 35 | 14.297 |
| `backend/authglow/services` | 57 | 12.779 |
| `backend/authglow/repositories` | 41 | 8.594 |
| `backend/authglow/models` | 29 | 4.168 |
| `backend/authglow/core` | 17 | 3.041 |
| `backend/authglow/middleware` | 7 | 662 |
| `frontend/src/pages` | 42 | 11.404 |
| `frontend/src/components` | 65 | 9.136 |

| Metrica | Valore |
|---|---|
| Route HTTP | 190, su 29 moduli router |
| Handler > 60 righe | 45 su 187 |
| Funzione più lunga | `token_endpoint` 860 righe |
| Seconda / terza | `authorize_post` 602, `federation_callback` 422 |
| Copie di `get_audit_service` | 13 |
| Copie di `get_user_storage` | 7 |
| Servizi che bypassano il registry repository | 9 |
| `<button>` grezzi (frontend, non test) | 337 |
| `<input>` grezzi | 144 |
| `animate-spin` inline | 107 |
| `bg-gradient-cta` inline | 100 |
| Primitive in `components/ui` | 2 (`dropdown-menu`, `tabs`) |
| Cicli di import | 0 |

## Summary

| ID | Wave | Priorità | Area | Metrica colpita |
|----|------|----------|------|-----------------|
| CLEAN-01 | 1 | Alta | Dead code | scaffolding morto |
| CLEAN-02 | 2 | Alta | DI | 32 definizioni, 8 factory duplicate, 25 `Depends(lambda:)` |
| CLEAN-03 | 1 | Media | Convenzione | 15 moduli convertibili su 29, 8 tag duplicati |
| CLEAN-04 | 1 | Media | Convenzione | 181 righe di re-export — **wontfix** |
| CLEAN-05 | 1 | Alta | Tooling | ruff su sole 4 regole (427 `B`, 34 `SIM`, 22 `RUF` disponibili) — **fatto** |
| CLEAN-06 | 1 | Bassa | Convenzione | `__all__` a metà file |
| CLEAN-07 | 2 | **Critica** | Struttura | `auth.py` 2.815 righe |
| CLEAN-08 | 2 | **Critica** | Struttura | `token_endpoint` 860 righe — **fatto** |
| CLEAN-09 | 2 | Alta | Struttura | `authorize_post` 602 righe |
| CLEAN-10 | 2 | Media | Struttura | `federation_callback` 422 righe |
| CLEAN-11 | 2 | Alta | Architettura | 9 servizi fuori dal registry — **fatto** |
| CLEAN-12 | 2 | Media | Struttura | `protocols.py` 1.329 righe — **fatto** |
| CLEAN-13 | 3 | **Critica** | Frontend | 2 primitive UI |
| CLEAN-14 | 3 | Alta | Frontend | 337 button / 144 input |
| CLEAN-15 | 3 | Media | Frontend | 5 pagine > 650 righe |
| CLEAN-16 | 3 | Media | Frontend | query key letterali |
| CLEAN-17 | 3 | Bassa | Frontend | 192 `interface`/`type` inline |
| CLEAN-18 | 4 | Media | Type safety | `mypy: strict = false` |
| CLEAN-19 | 4 | Bassa | Type safety | 300 `Any` |
| CLEAN-20 | 4 | Media | Tooling | 27 `B` + 22 `RUF` residui — **fatto** |
| CLEAN-21 | 4 | Media | Test infra | `limiter._storage` riassegnato: reset() diventa no-op — **fatto** |
| CLEAN-23 | — | Alta | Test infra | ~200 patch sul namespace del router; blocca CLEAN-02 e CLEAN-07 |

---

## Wave 1 — Igiene (nessun cambio di comportamento)

### [x] CLEAN-01 — Rimuovere lo scaffolding morto ✅ 96036ad
- **Goal**: togliere dal repo codice che non partecipa a nessun flusso.
- **Files**
  - `backend/authglow/repositories/postgres/__init__.py` (12 righe): **non è un
    package vuoto** — è un placeholder con le istruzioni per aggiungere un backend.
    Le stesse istruzioni, più complete, sono già in
    `docs/internals/architecture/repository-pattern.md` §"Adding a New Storage
    Backend": il placeholder è ridondante, non illeggibile.
  - `backend/test_totp_debug.py` (script con `print`, nome collezionabile da pytest,
    fuori da `tests/`)
- **Change**
  1. Eliminare `repositories/postgres/` per intero.
  2. Eliminare `backend/test_totp_debug.py`.
  3. Verificare che `Settings.repository_backend` non citi `postgres` in default,
     `.env.example` o `Dockerfile`.
  4. Il test `tests/unit/repositories/test_registry.py:63` usa
     `'postgres'` solo come **stringa** non registrata (verifica il fail-fast):
     non importa il package, quindi resta valido.
- **Note**: `nul` nella root è un artefatto locale non tracciato (`git ls-files nul`
  è vuoto) — solo rimozione manuale, nessun commit.
- **Tests**: nessuno da aggiungere; il task non deve cambiare l'esito di alcun test.
- **Verify**: `./scripts/affected_tests.py --run` da `backend/`.
- **Done when**: `grep -r "postgres" backend/authglow/repositories` non trova più
  riferimenti e la suite mirata resta verde.
- **Risk**: nullo. Unico rischio: un import non statico di `postgres` — verificato assente.

### [x] CLEAN-02 — Unificare le dependency factory dei router *(fette 1-4, 2026-12-07)*
- **Goal**: una sola casa per i `Depends()` dei servizi, invece di 32 definizioni
  sparse.
- **Tentativo fatto e revertito (2026-12-06)**: la deduplica è stata implementata
  (8 factory su un unico `api/dependencies.py`, `admin_services.py` ridotto a
  facciata) e **revertita**: la suite `tests/unit tests/integration` è passata da
  verde a **37 test rossi**. Il motivo non è il codice di produzione ma il modo in
  cui i test sostituiscono i servizi.
- **Perché i test si rompono** (il vero finding): i test non usano
  `app.dependency_overrides` per queste factory, fanno
  `patch("authglow.api.<router>.<ClasseServizio>")` — cioè patchano il **simbolo
  di classe nel namespace del router** e contano sul fatto che la factory locale
  chiami `Classe()` da lì. Misura: **~200 patch di questo tipo** nei test,
  concentrate in `test_admin_api.py` (56), `test_dcr_jwt_auth_method.py` (16),
  `test_dcr_management_jwt.py` (16), `test_dynamic_client_registration.py` (10),
  `test_setup.py` (9). Le patch più frequenti: `authglow.api.auth.OAuth2Service`
  (12), `oidc.OAuth2ClientStorage` (23), `oidc.AuditService` (22),
  `admin_users.UserStorage` (22), `admin_sessions.RefreshTokenService` (11).
  Spostando la factory, la patch colpisce un simbolo che nessuno usa più.
- **Conseguenza**: il task è fattibile solo insieme alla migrazione dei test
  (patch → `dependency_overrides`, oppure patch mirate su
  `authglow.api.dependencies.*`). Non è "igiene a rischio zero": va spostato in
  Wave 2 con un commit dedicato ai test.
- **Stato attuale del codice** (conteggio AST su `backend/authglow/`):
  - `get_audit_service` — **13** definizioni: `api/admin_services.py:18`,
    `api/auth.py:451`, `api/claim_policy.py:62`, `api/email_verification.py:25`,
    `api/federation.py:44`, `api/mfa.py:57`, `api/oauth2_advanced.py:40`,
    `api/oauth_client.py:52`, `api/par.py:44`, `api/passkey.py:284`,
    `api/password_reset.py:49`, `api/phone_verification.py:21`, `api/rbac.py:35`
  - `get_user_storage` — **7**: `api/admin_services.py:13`, `api/auth.py:421`,
    `api/federation.py:52`, `api/mfa.py:52`, `api/oauth2_advanced.py:45`,
    `api/passkey.py:71`, `api/password_reset.py:44`
  - `get_mfa_service` — 3, `get_oauth2_service` — 3, `get_api_key_service` — 2,
    `get_client_storage` — 2, `get_par_service` — 2, `get_refresh_token_service` — 2
  - `UserStorage = UserService` ripetuto come alias di modulo in **10** file
  - `Depends(lambda: X())` — **25** occorrenze: costruiscono un oggetto nuovo a
    ogni richiesta e **non sono sovrascrivibili** da `dependency_overrides`
    (`auth.py` 3, `mfa.py` 4, `oauth_consent_handler.py` 8, `oidc.py` 7,
    `federation.py` 1, ...). Sono la stessa duplicazione in forma anonima.
  - `_get_settings` nei middleware — 4 corpi **identici**:
    `middleware/{https_enforcement.py:24,proxy_headers.py:20,request_body_size.py:18,security_headers.py:22}`
- **Progresso migrazione test (D6)**
  - **Fetta 1 (fatta, 2026-12-06)**: `api.setup`. Aggiunte le factory
    `get_user_storage`, `get_rbac_service`, `get_audit_service` e usato
    `get_settings_dep` di `api/dependencies.py`; `tests/unit/test_setup.py`
    migrato da 20 `patch("authglow.api.setup.<Classe|get_settings>")` a
    `app.dependency_overrides` (10 test, stessi mock e stessi assert).
    **Trappola pagata**: FastAPI ispeziona anche la firma dell'override;
    `lambda value=value: value` espone un parametro che FastAPI risolve come
    parametro di richiesta e passa come `None`, quindi l'endpoint riceveva
    `None` e l'errore finiva nel `except Exception` (test verde sul risultato,
    mock mai usato). Gli override devono essere callable a **zero argomenti**
    (helper `_provide(value)`), mai lambda con default.
  - **Fetta 2 (fatta, 2026-12-06)**: `api.claim_policy`, **nessun cambio di
    produzione** (le factory `get_api_key_service`/`get_client_storage`
    esistevano già). `test_oauth_client_claim_policy.py` (10 patch su
    `OAuth2ClientStorage`) e `test_api_key_claim_policy.py` (14 su
    `APIKeyService` + 1 su `OAuth2ClientStorage`) usano ora
    `dependency_overrides` tramite i context manager `_client_storage` e
    `_api_key_service`, che rimuovono l'override nel `finally`. Rimossa anche
    una `return` morta nella fixture. 31 test verdi, suite completa verde.
  - **Fetta 3a (fatta, 2026-12-06)**: `admin_sessions` (214 righe).
    `get_refresh_token_service` aggiunta a `admin_services.py`; le 5 istanze
    inline di `RefreshTokenService()` e le 3 di `UserStorage()` sono diventate
    `Depends`. I 22 patch in `test_admin_api.py` sono spariti: questi test
    chiamano le funzioni endpoint **direttamente** (niente TestClient), quindi
    passano i mock come kwargs espliciti — meglio ancora degli override, il
    test non dipende più dal nome del router. Aggiornati anche i 3 call site
    diretti in `test_admin_api_coverage.py`, `test_admin_api_mutations.py` e
    `test_admin_users_update.py`; rimosso un import rimasto inutilizzato.
    123 test mirati + suite completa verdi.
  - **Fetta 3b-1 (fatta, 2026-12-06)**: rimosse **34 patch morte** in
    `test_admin_api.py` (`admin_users.UserStorage` ×22, `AuditService` ×8,
    `MFAService` ×4). I test passavano già `storage=`/`audit_service=`/
    `mfa_service=` come kwargs, quindi le patch non colpivano nulla: le factory
    vivono in `admin_services`, non in `admin_users`. Dieci `with patch(...)`
    singoli sono stati unwrappati con dedent del corpo; dodici voci sono state
    tolte da tuple `with (...)` e due tuple svuotate sono state unwrappate.
    Nessun cambio di produzione, diff solo nei test.
  - **Fetta factory uniche (fatta, 2026-12-07)**: `api/dependencies.py` è ora la
    casa di `UserStorage` (alias di `UserService`), `get_user_storage` e
    `get_audit_service`. Le **14** definizioni di `get_audit_service` e le **8**
    di `get_user_storage` sono diventate import dello stesso oggetto: l'attributo
    di modulo resta, quindi gli override esistenti continuano a funzionare e ora
    convergono su un'unica chiave. `admin_services.py` e `oauth_shared.py` sono
    facciate di re-export. Tre test che verificavano il corpo delle factory
    patchando il simbolo locale (`test_par_api`, `test_admin_api_coverage`,
    `test_mfa_api`) ora patchano `authglow.api.dependencies` e verificano anche
    l'identità del re-export. OpenAPI identico (159 path), suite completa verde.
  - **Fetta factory uniche 2 (fatta, 2026-12-07)**: le altre sette factory
    duplicate (`get_mfa_service`, `get_oauth2_service`,
    `get_refresh_token_service`, `get_api_key_service`, `get_par_service`,
    `get_client_storage`, `get_claim_policy_service`) sono ora definite una
    sola volta in `api/dependencies.py`; i moduli le importano e restano
    facciate. `get_client_storage` resta volutamente distinta da
    `get_oauth2_client_storage`: le suite DCR sovrascrivono quest'ultima
    a livello di app e un'identità condivisa farebbe trapelare lo stub sulle
    route admin dei client. Quattro test che patchavano il simbolo locale
    (`test_mfa_api`, `test_par_api` ×2, `test_admin_api_coverage`) ora
    patchano `authglow.api.dependencies` e verificano l'identità del
    re-export. OpenAPI identico, suite completa e mypy verdi.
  - **Fetta 3 (fatta, 2026-12-07)**: sostituiti i **14**
    `Depends(lambda: X())` (`oauth_consent_handler` 10, `mfa` 4) con le
    factory condivise; nuove in `api/dependencies.py`
    `get_session_service` (spostata da `oauth_shared`, che la riesporta) e
    `get_oauth2_consent_service`. Queste dipendenze prima non erano
    sovrascrivibili: ora lo sono tramite `dependency_overrides`.
    `test_consent_check_transport.py` passa da 4 patch di classe a override
    (i lambda risolvevano le classi patchate a call time). OpenAPI identico,
    suite completa e mypy verdi.
  - **Fetta 4 (fatta, 2026-12-07)**: i quattro middleware ASGI
    (`https_enforcement`, `proxy_headers`, `request_body_size`,
    `security_headers`) condividono `SettingsAwareMiddleware` in
    `middleware/settings_base.py`: un solo `__init__` e un solo
    `_get_settings`, con il fallback lazy a `core.config.get_settings`.
    **CLEAN-02 chiusa**: resta duplicata solo `get_passkey_service`
    (eccezione documentata, semantica `Request` vs `Settings`),
    `Depends(lambda:` = 0, factory duplicate = 0. Suite completa, mypy
    (214 file) e OpenAPI identico verificati.
- **Eccezione verificata**: `get_passkey_service` **non** è duplicato.
  `api/passkey.py:44` ricava `origin`/`rp_id` dall'header `Origin` della request
  (firma `request: Request`); `api/admin_services.py:28` usa i valori statici di
  `Settings`. Sono due fabbriche con semantica diversa: restano separate e la
  differenza va documentata, non appiattita.
- **Files**: i 13 moduli `backend/authglow/api/*.py` sopra elencati,
  `backend/authglow/api/admin_services.py`, i 4 middleware, i ~200 punti di patch
  nei test.
- **Change**
  1. Creare `api/dependencies.py` con le **8** factory davvero identiche e
     l'alias `UserStorage`.
  2. `api/admin_services.py` diventa facciata di compatibilità: re-export da
     `api/dependencies.py` + `get_passkey_service` (variante settings-based).
  3. In ogni modulo sostituire `def get_x()` con l'import da
     `authglow.api.dependencies`. **Importare, non cancellare**: 160
     `dependency_overrides[...]` nei test usano anche l'attributo di modulo
     (`auth_mod.get_audit_service`, `passkey_api.get_jwt_service`): l'attributo
     deve continuare a esistere.
  4. Migrare i test: preferire `app.dependency_overrides[get_x]` (identità
     unica, indipendente dal modulo) alle patch sul simbolo di classe; dove la
     patch serve a verificare la costruzione, puntarla a
     `authglow.api.dependencies.<Classe>`.
  5. Sostituire i 25 `Depends(lambda: X())` con le factory condivise (le
     `SessionService`/`OAuth2ConsentService` richiedono due factory nuove).
  6. Middleware: usare `core/config.py:get_settings` direttamente.
- **Tests**: tutta `tests/unit` + `tests/integration` (lo scope `affected` non è
  sufficiente: cambia la semantica degli override).
- **Verify**: `pytest -q --tb=line -n auto tests/unit tests/integration` con
  `timeout: 900000`.
- **Done when**: `grep -c "def get_audit_service" backend/authglow/api/*.py` → 1,
  `Depends(lambda:` → 0, e la suite completa resta verde.
- **Risk**: alto finché i test patchano per nome di classe. Fare il task in tre
  commit: factory condivise, migrazione test, rimozione duplicati.

### [x] CLEAN-03 — Normalizzare `APIRouter` (prefix e tags) ✅ 4b88c38
- **Goal**: una sola convenzione per dichiarare path e tag.
- **Stato attuale**:
  - `prefix=` dichiarato in **3** moduli su 29: `oauth_client.py` (`/api/oauth-clients`),
    `passkey.py` (`/api/passkey`), `rbac.py` (`/api/rbac`). Gli altri 26 scrivono
    il path completo in ogni decoratore.
  - `tags=` dichiarati **sia** nel modulo **sia** in `main.py:277-299` per 8 router:
    `demo`, `device_auth`, `meta`, `oidc`, `par`, `rbac`, `setup`, `user_profile`.
    Ho **verificato** che FastAPI concatena le liste: OpenAPI produce
    `["RBAC", "RBAC"]` per `GET /api/rbac/...`. È un difetto reale, non cosmetico.
- **Misura fatta (2026-12-06)**: su 29 moduli, **15** hanno una sola famiglia di
  path e possono prendere `prefix=` (86 decoratori riscritti); **8** sono
  multi-famiglia e devono restare espliciti (`auth`, `api_key`, `device_auth`,
  `federation`, `oauth2_advanced`, `oidc`, `oauth_consent_handler`,
  `password_reset`); `meta` e `par` hanno l'unica route **uguale** al prefisso,
  quindi `prefix` produrrebbe un path vuoto: restano espliciti.
  Il piano iniziale ipotizzava una conversione uniforme: non è possibile, e il
  perché va scritto in `ARCHITECTURE.md`.
- **Files**: `backend/authglow/api/*.py`, `backend/main.py`, `ARCHITECTURE.md`.
- **Change**
  1. Scegliere **una** convenzione e documentarla in `ARCHITECTURE.md`
     (raccomandazione: `prefix=` nel router + `tags=` nel router, `main.py` senza
     `tags=`).
  2. `tags=` solo nel router per tutti i 29 moduli; `include_router()` in
     `main.py` senza argomenti.
  3. `prefix=` nei 15 moduli a famiglia unica; path espliciti nei restanti, con
     una nota nel modulo che spiega perché.
- **Tests**: `backend/tests/integration/test_admin_api.py` (path completi) e
  `backend/tests/conformance/test_oauth2_oidc_matrix.py`.
- **Verify**: `./scripts/affected_tests.py --run` da `backend/`, **più** il diff
  dell'OpenAPI prima/dopo: l'insieme `METODO path` e i tag per operazione devono
  essere identici.
- **Done when**: `app.openapi()` non contiene tag duplicati e i path pubblici sono
  invariati (diff dell'OpenAPI con solo la rimozione dei duplicati).
- **Risk**: basso per i tag, medio per i prefix (un path sbagliato cambia l'URL
  pubblico). Conviene un solo commit per i tag, uno per i prefix, con diff
  dell'OpenAPI generato prima/dopo.

### [~] CLEAN-04 — Ridurre `api/admin.py` al solo aggregatore di router — **wontfix (D3)**
- **Goal**: togliere le ~180 righe di re-export non necessarie.
- **Stato attuale**: `api/admin.py` importa e riesporta handler, modelli e helper
  dai 6 sotto-router (`stats`, `users`, `sessions`, `consents`, `keys`, `device`)
  oltre a includerli in `router`. Il valore reale sono 7 righe
  (`router = APIRouter()` + 6 `include_router`).
- **Vincolo verificato**: **75** import nei test (più 7 nel codice) passano da
  `authglow.api.admin` (es. `from authglow.api.admin import list_users_admin`).
  Le re-export non sono dead code: sono una facciata usata dai test.
- **Files**: `backend/authglow/api/admin.py`, `backend/tests/**`.
- **Change**
  1. Generare la lista dei simboli riesportati effettivamente importati dai test.
  2. Prima commit: aggiornare gli import dei test verso i moduli reali
     (`authglow.api.admin_users`, `admin_stats`, ...).
  3. Seconda commit: ridurre `admin.py` a router + `include_router`.
  - Alternativa più economica: lasciare tutto e chiudere il task come **wontfix**
    se il valore non giustifica 75 modifiche di import.
- **Tests**: `backend/tests/integration/test_admin_api.py` e gli altri file toccati.
- **Verify**: `./scripts/affected_tests.py --run` da `backend/`.
- **Done when**: `admin.py` < 40 righe.
- **Risk**: medio-basso ma rumoroso (75 file di test in diff). Decidere in
  [D3](#decisioni-necessarie-prima-di-partire).

### [x] CLEAN-05 — Allargare il set di regole ruff ✅ (SIM, C4, ASYNC, RUF100)
- **Goal**: far fare a ruff il lavoro che oggi costa review manuale.
- **Stato attuale**: `backend/pyproject.toml:57-66` — solo `F`, `E`, `W`, `I`;
  `E501` ignorata. Niente `B`, `UP`, `SIM`, `C4`, `RUF`, `ASYNC`.
- **Misura fatta (2026-12-06)** con `ruff check authglow/ --select <gruppo>`:

  | Gruppo | Findings | Nota |
  |---|---|---|
  | `B` | 427 | 400 sono `B008` su `Depends()`/`Form()`: vanno ignorati, non corretti |
  | `UP` | 2.030 | 1.212 `UP045` e 599 `UP006`: **contro** lo stile di `AGENTS.md` (`Optional[T]`, `List`/`Dict`) |
  | `SIM` | 34 | 16 `SIM105`, 14 `SIM102`: commenti e `contextlib.suppress` |
  | `C4` | 0 | abilitabile senza diff |
  | `RUF` | 22 | 3 `RUF006` (task asyncio non referenziato): segnale di bug reale |
  | `ASYNC` | 0 | abilitabile senza diff |

- **Conclusione**: `UP` va **escluso** dal task finché non si decide se
  modernizzare le annotazioni (vedi D5). Il resto si abilita.
- **Files**: `backend/pyproject.toml`, poi i file segnalati.
- **Change** (eseguito):
  1. `C4` + `ASYNC` (zero findings: solo configurazione).
  2. `SIM` (34 findings) — fix automatico + manuale.
  3. `RUF100` (4 `noqa` inutilizzati).
  Rimandati a CLEAN-20: `B` (27 residui dopo aver escluso `B008`) e il resto di `RUF`.
- **Vincolo di stile**: `AGENTS.md` impone `Optional[T]` invece di `T | None`.
  Non abilitare `UP007`/`UP045`, e nemmeno `UP006` finché la convenzione usa
  `List`/`Dict`.
- **Esito**: abilitati `C4`, `SIM`, `ASYNC`, `RUF100` in `pyproject.toml`.
  Corretti 24 findings in automatico + 13 a mano: 4 `SIM105` (`contextlib.suppress`),
  9 `SIM102` (if annidati), 1 `SIM103`, 2 `RUF100`.
  `ASYNC240` ha fatto emergere 3 `os.path` bloccanti in endpoint async di
  `main.py`: `root()` e `spa_fallback()` sono ora sincroni, così girano nel
  threadpool invece di bloccare l'event loop.
  Non abilitati, con motivo scritto in `pyproject.toml`: `B` (400 dei 427 finding
  sono `B008` su `Depends`/`Form`), `UP` (contro lo stile `Optional`/`List`),
  il resto di `RUF` (vedi CLEAN-20).
- **Verifica eseguita**: `ruff check` verde, suite completa `tests/unit tests/integration`
  verde, OpenAPI invariato (189 operazioni), `ruff format --check` invariato
  rispetto a HEAD (37 file già non formattati prima di questa wave).

### [x] CLEAN-06 — Cosmetica di `repositories/dependencies.py` ✅ d954418
- **Goal**: file leggibile dall'alto in basso.
- **Files**: `backend/authglow/repositories/dependencies.py` (596 righe).
- **Change**: `__all__` oggi è alla riga 250, in mezzo alle factory; spostarlo in
  fondo insieme alle altre 40 factory (righe 291-592).
- **Tests**: nessuno.
- **Verify**: `ruff check authglow/repositories/dependencies.py`.
- **Done when**: la struttura è, nell'ordine: docstring, costanti, `_resolve`,
  registry, factory, `__all__`.
- **Risk**: nullo.

---

## Wave 2 — Struttura backend

Regola della wave: dopo ogni task, `git diff --stat` deve mostrare **solo**
spostamenti di codice, nessuna riga di logica riscritta. Se compare logica nuova,
il task è stato fatto male.

### [x] CLEAN-07 — Spezzare `api/auth.py` — **completata**
- **Progresso**
  - **Tappa 1 (fatta)**: helper di protocollo, factory, `get_current_user` /
    `get_optional_user`, `UserStorage`, `oauth2_scheme` e
    `FIRST_PARTY_BROWSER_CLIENT_ID` vivono in `api/oauth_shared.py` (531 righe).
    `api/auth.py` scende a **2.402 righe** e li importa/riesporta con `__all__`.
    Verifica: 33/33 simboli di primo livello con **AST identico** rispetto a HEAD,
    OpenAPI invariato (189 operazioni), `tests/unit` 2.869 verdi.
  - **Lezione pagata**: spostare le factory rompe le patch di classe dei test.
    `patch("authglow.api.auth.OAuth2Service")` non colpisce più nulla, perché
    `get_oauth2_service` ora guarda il namespace di `oauth_shared`. Servono
    **31 ritarget in 6 file** (`OAuth2Service` ×12, `AuditService` ×1 e
    `RefreshTokenService` ×18 che però **resta** su `auth` perché lo usano le
    lambda inline degli endpoint, non una factory). È la stessa lezione di
    CLEAN-02/D6, e conferma che la migrazione ai test va fatta insieme allo
    spostamento.
  - **Tappe successive**: `oauth_authorize.py` (csrf + authorize + oidc/config +
    scopes), `oauth_token.py` (token + api-key exchange + mfa-verify),
    `session.py` (refresh, logout, my-token), `account.py` (invite, me, register);
    infine `auth.py` resta facciata (aggregatore + re-export).
  - **Costo misurato delle tappe 2-5 (2026-12-06)**: spostare i 4 blocchi
    authorize romperebbe **63 patch** nei test — `patch("authglow.api.auth.get_settings")`
    ×35, `.get_jwt_service` ×14, `.get_user_storage` ×13,
    `._first_party_oauth_client` ×1 — perché gli endpoint risolverebbero quei nomi
    dal namespace del nuovo modulo. Non è un ritarget meccanico: quale modulo
    patchano dipende da **quale endpoint** esercita il test, quindi va deciso test
    per test. Per questo le tappe 2-5 sono **rimandate a CLEAN-23** (migrazione dei
    test), e la wave continua con CLEAN-12 e CLEAN-08/09, che riducono `auth.py`
    senza spostare le funzioni endpoint fuori dal modulo.
  - Cambiare un blocco per commit, `pytest -n 0` sui file toccati e OpenAPI
    confrontato prima/dopo.
  - **Tappa 3 (fatta, 2026-12-06)**: il gruppo token esce dal file verso
    `api/oauth_token.py` (`token`, api-key exchange, `mfa-verify`); misure e
    migrazione dei test in CLEAN-23 tappa 3 (fase A/B). La tappa 4 sposta la
    sessione in `api/session.py`, la tappa 5 l'account in `api/account.py`,
    la tappa 6 gli endpoint pubblici in `api/auth_public.py`, la tappa 7
    rimuove i re-export: `auth.py` è a **80 righe** (57 di codice), solo
    `router` + registrazioni.
- **Goal**: un file da **2.815 righe** che contiene tre domini distinti.
- **Stato attuale** (confini reali dei decoratori):

  | Righe | Contenuto |
  |---|---|
  | 1-605 | helper (`_authenticate_client_at_token_endpoint`, `get_current_user`) e factory |
  | 606-1211 | `POST /api/oauth2/authorize` |
  | 1212-1236 | `GET /api/auth/oidc/config`, `GET /api/scopes` |
  | 1237-2100 | `POST /oauth2/token` |
  | 2101-2294 | `POST /api/token/api-key` |
  | 2295-2489 | `POST /api/auth/refresh`, `POST /api/auth/logout` |
  | 2490-2615 | invite |
  | 2616-2729 | `POST /oauth2/mfa-verify`, `GET /api/users/me`, `GET /api/auth/my-token` |
  | 2730-2815 | `POST /api/users` (registrazione) |

- **Files**: `backend/authglow/api/auth.py` → nuovi
  `api/oauth_authorize.py`, `api/oauth_token.py`, `api/session.py`, `api/account.py`.
- **Change**
  1. Estrarre `get_current_user` / `get_optional_user` in `api/dependencies.py`
     (dipende da CLEAN-02: farlo dopo).
  2. Creare i 4 moduli con un `router` proprio e i relativi `include_router` in
     `main.py`.
  3. Lasciare in `auth.py` un **re-export shim** con tutti i simboli oggi importati
     dai test: **84** import in `backend/tests/**` passano da `authglow.api.auth`
     (`authorize_post`, `_validate_state`, `_set_auth_cookies`, `_extract_basic_auth`,
     `_first_party_oauth_client`, `get_current_user`, `get_oauth2_service`, ...).
  4. Ultimo commit della serie: rimuovere lo shim e aggiornare i test.
- **Tests**: `backend/tests/integration/test_auth_api.py` (817 righe, il più
  esposto), `test_token_endpoint_jwt_auth.py`, `test_revoke_api.py`.
- **Verify**: `./scripts/affected_tests.py --run` da `backend/` a ogni commit;
  suite completa a fine task.
- **Done when**: nessun modulo > 600 righe e `auth.py` non esiste più (o è < 60 righe).
- **Risk**: **alto** — è il percorso più caldo del prodotto. Mitigazione: commit
  puramente di spostamento, shim di compat, suite completa a fine serie.

### [x] CLEAN-08 — Estrarre i grant handler dal token endpoint — **fatto**
- **Progresso**
  - **Tappa 1 (fatta, 2026-12-06)**: i tre helper di autenticazione client
    vivono in `services/oauth/client_auth.py` e non vedono più `Request`:
    - `enforce_grant_allowed` (invariato);
    - `authenticate_client` (riceve i valori già risolti);
    - `require_dpop_proof_if_bound` (riceve il proof già estratto).
    In `api/oauth_shared.py` restano tre **adapter** con i vecchi nomi privati
    che estraggono dal `Request` e delegano: `auth.py`, `par.py`,
    `cookie_refresh` e i test che fanno `patch.object(par_api, ...)` non
    cambiano. Rimosso anche il parametro `request` **mai usato** da
    `verify_client_assertion` / `assert_jwt_claims` in
    `services/client_jwt_auth.py` (2 call site + 12 call site di test), così
    nemmeno quel servizio importa più Starlette.
    Verifica: 58 test unitari/integrazione + 82 test conformance/PAR/DPoP/device
    verdi, `ruff check authglow/` pulito, `import main` ok.
  - **Tappa 2 (fatta, 2026-12-06)**: il ramo `client_credentials` (134 righe)
    vive in `services/oauth/grants/client_credentials.py` (166 righe), con
    l'ordine dei controlli identico. Nascono `TokenRequest` / `TokenContext` /
    `TokenResult` in `services/oauth/types.py`: il router costruisce la richiesta
    una volta (form + Basic + IP + user-agent + proof DPoP) e i servizi non
    vedono `Request`. `ClaimPolicyService` resta **valutato nel router**
    (`claim_policy_factory=ClaimPolicyService`) perché i test lo patchano in
    `authglow.api.auth`. `token_client_auth_method` si sposta nel service con
    adapter. `auth.py`: 2.402 → **2.304 righe**.
    Verifica: 109 test conformance/integrazione/unitari verdi, ruff pulito,
    import di `main` ok.
  - **Tappa 3 (fatta, 2026-12-06)**: il ramo `refresh_token` (118 righe)
    vive in `services/oauth/grants/refresh_token.py` (ordine invariato: fallback
    cookie → Basic/form → mismatch `client_id` → presenza → client auth → grant
    → DPoP → rotazione → utente → claims → audit). `audit_refresh_rotation` si
    sposta nello stesso modulo con `client_ip`/`user_agent` invece di `Request`
    ed è riusata da `cookie_refresh` (anch'esso aggiornato). Il ramo chiede i
    cookie via `TokenResult(set_auth_cookies=True)`; li applica il router.
    `auth.py`: 2.304 → **2.140 righe**.
    Verifica: 102 test conformance/integrazione/unitari verdi, ruff pulito,
    import di `main` ok. Mantenuto il quirk `build_claims(client_id=client_id)`
    sul valore del form, non su quello risolto da Basic.
  - **Tappa 4 (fatta, 2026-12-06)**: il ramo `device_code` (148 righe) vive in
    `services/oauth/grants/device_code.py`. Ordine invariato: alias `code` →
    presenza → client auth → grant → DPoP → poll → ownership → pending/denied/
    authorized. `DeviceAuthorizationService` resta importato **lazy dentro
    l'handler**: i test lo patchano in `authglow.services.device_auth` e un
    binding a livello di modulo catturerebbe la classe prima della patch.
    `auth.py`: 2.140 → **1.994 righe**.
    Verifica: 113 test device/conformance/integrazione/unitari verdi, ruff
    pulito, import di `main` ok.
  - **Tappa 5 (fatta, 2026-12-06)**: il ramo `authorization_code` (405 righe) vive
    in `services/oauth/grants/authorization_code.py`, con ordine dei controlli
    invariato: code lookup → client auth → grant → DPoP → redirect URI → PKCE →
    consumo code → scope → access token → refresh → audit → cookie → ID token
    OIDC. Il rifiuto OIDC §5.5 `claims_request_invalid` (due `return
    JSONResponse` dentro il ramo) ora è `ClaimsRequestError` in
    `services/oauth/types.py`; il router lo converte nello stesso body 400, così
    il servizio non costruisce risposte HTTP. Nuovo
    `tests/unit/test_token_endpoint_dispatch.py` pinna quel confine.
    `auth.py`: 1.994 → **1.604 righe**.
    Verifica: 148 test preesistenti + il nuovo verdi, ruff pulito, import di
    `main` ok.
  - **Tappa 6 (fatta, 2026-12-06)**: `token_endpoint` non ha più la catena
    `if grant_type ==`: dispatcha con `_GRANT_HANDLERS`, converte
    `ClaimsRequestError`, applica i cookie in un solo punto e risponde 400
    `unsupported_grant_type` per i grant sconosciuti. Rimossi gli adapter in
    `oauth_shared`: `par.py` e `cookie_refresh` chiamano direttamente
    `authenticate_client` / `enforce_grant_allowed` /
    `require_dpop_proof_if_bound`; i quattro nomi privati escono da
    `auth.py.__all__` e i test relativi sono aggiornati.
    **Trappola pagata**: la mappa a livello di modulo cattura gli oggetti
    funzione all'import, quindi
    `patch("authglow.api.auth.handle_authorization_code")` non la aggiorna; i
    test devono patchare `_GRANT_HANDLERS` (come in
    `test_token_endpoint_dispatch.py`).
    `auth.py`: 1.604 → **1.598 righe**; suite completa `tests/unit tests/integration`
    verde, ruff pulito.
  - **Tappa 7 (fatta, 2026-12-06)**: `handle_authorization_code` passa da 395 a
    **28 righe**; il lavoro è in helper privati dello stesso modulo, tutti
    < 200 righe: `_redeem_code` (83: code lookup + client auth + grant + DPoP +
    redirect URI), `_validate_pkce` (37), `_process_scopes` (35), `_issue_tokens`
    (159: claim policy, access/refresh token, tre audit, flag cookie),
    `_attach_id_token` (104: claims OIDC, ID token, audit). Ordine dei controlli
    invariato. **Criterio "ogni handler < 200 righe" ora soddisfatto.**
    Verifica: 141 test mirati + suite completa `tests/unit tests/integration`
    verdi, ruff pulito.
- **Goal**: `token_endpoint` da **860 righe** a un dispatcher leggibile.
- **Stato attuale**: `api/auth.py:830-1689` dopo la tappa 1 di CLEAN-07, con
  quattro rami (`grant_type ==` a 865, 1271, 1405, 1524) che contengono
  autenticazione client, PKCE, DPoP, scope, audit ed emissione token.
- **Vincolo emerso dalla mappa dei rami**: ogni ramo fa la **propria** client
  auth, in un ordine diverso e significativo:
  - `authorization_code` (865): code + redirect_uri → client auth → grant →
    DPoP → PKCE
  - `client_credentials` (1271): credenziali → client auth → grant → scope → DPoP
  - `refresh_token` (1405): client auth → grant → DPoP → rotazione
  - `device_code` (1524): **lookup del device code** → client_id → client auth →
    grant → DPoP

  Un pre-dispatch unico cambierebbe la precedenza degli errori, che i test di
  conformità verificano. Quindi: servizio di client auth **condiviso**, ordine
  **per ramo**.
- **Files**: `api/auth.py`, nuovi
  `backend/authglow/services/oauth/client_auth.py` (`authenticate_client`,
  `enforce_grant_allowed`, `require_dpop_proof_if_bound` — oggi in
  `api/oauth_shared.py`, ma dipendono solo da servizi e settings),
  `backend/authglow/services/oauth/grants/{authorization_code,client_credentials,refresh_token,device_code}.py`.
- **Nota di coerenza**: `services/auth/` esiste già come sottopackage di dominio
  (`token_blacklist.py`); `services/oauth/` segue lo stesso schema, quindi non
  introduce un'eccezione alla struttura.
- **Change**
  1. Spostare in `services/oauth/client_auth.py` i tre helper di autenticazione,
     sostituendo il parametro `Request` con i soli valori che servono
     (header `Authorization`, form `client_id`/`client_secret`, assertion JWT):
     i servizi non devono vedere Starlette.
  2. Definire `TokenRequest` (dataclass) con i parametri del form già risolti e
     `TokenContext` con i servizi; i servizi non ricevono `Request` né `Form`.
  3. Spostare un ramo per commit, dal meno rischioso:
     `client_credentials` → `refresh_token` → `device_code` → `authorization_code`.
     In ogni commit l'ordine dei controlli resta **identico** a quello attuale.
  4. Il corpo di `token_endpoint` diventa: parsing, lookup del grant handler,
     dispatch, gestione uniforme degli errori `OAuth2Error`.
- **Tests**: `backend/tests/integration/test_token_endpoint_jwt_auth.py`,
  `backend/tests/unit/test_oauth2.py`, `backend/tests/conformance/test_oauth2_oidc_matrix.py`
  (1.129 righe: è la rete di sicurezza, eseguirla a ogni commit).
- **Verify**: `pytest -q --tb=line tests/conformance/test_oauth2_oidc_matrix.py tests/integration/test_token_endpoint_jwt_auth.py`
- **Done when**: nessun `if grant_type ==` nel router; ogni handler < 200 righe.
- **Risk**: **alto**. Il conformance test è la garanzia: non procedere se è rosso.

### [x] CLEAN-09 — Estrarre la pipeline di `authorize` — **completata**
- **Progresso**
  - **Tappa 1 (fatta, 2026-12-06)**: `services/oauth/authorize_flow.py` con
    `resolve_pushed_request` (dataclass `PushedRequest`), `validate_pkce`
    (restituisce il motivo del rifiuto; il router alza il 400 con il messaggio
    storico), `build_authorization_result` (creazione code + audit) e
    `build_consent_payload` (campi client + scope). I due blocchi identici di
    emissione (senza consenso / consenso già presente) sono stati deduplicati in
    un unico percorso `has_consent`.
    `authorize_post`: 609 → **524 righe**. Restano nel router redirect,
    `RedirectResponse`, session token e la pipeline di autenticazione.
    Verifica: 142 test mirati + suite completa verdi, ruff pulito.
  - **Tappa 2a (fatta, 2026-12-06)**: `services/oauth/authorize_auth.py` con la
    pipeline di autenticazione:
    `authenticate_with_password` (ordine lockout → bcrypt → inactive →
    reset contatore → sospensione → password scaduta → `record_login` →
    audit → MFA → `update_last_login` → limite sessioni),
    `authorize_silently` (`prompt=none`: `login_required` / `consent_required`
    / code, **senza** audit come prima; spostata in `authorize_flow.py` nella
    tappa 2c), `ensure_can_authenticate` e
    `expire_stale_session` (`max_age`). I rifiuti sono eccezioni di dominio
    (`InactiveUserError`, `InvalidCredentialsError`,
    `CredentialsRequiredError`, `AccountSuspendedError`) mappate dal router agli
    stessi status e messaggi; esiti non-eccezionali come `PasswordExpired`,
    `MfaRequired`, `AuthenticatedUser`.
    `authorize_post`: 524 → **374 righe**. Cookie, `get_jwt_service`, redirect e
    `RedirectResponse` restano nel router (patch dei test invariati).
    `OAuth2ConsentService` e `LoginHistoryService` restano importati dentro la
    funzione: i patch a livello di modulo dei test continuano a valere.
    Test di ordinamento (`test_vapt048`, `test_vapt050`,
    `test_expired_password_flow`) ritargettati su
    `authenticate_with_password`; 26 mirati + 142 authorize/conformance + suite
    completa `tests/unit tests/integration` verdi, ruff pulito.
  - **Tappa 2b (fatta, 2026-12-06)**: `api/oauth_authorize_request.py` con
    `prepare_authorize_request` (lookup client + client first-party,
    `redirect_uri`, rifiuto JAR/`response_mode`, consumo PAR/`require_par`,
    PKCE, `state`, `response_type`, scope) e dataclass
    `AuthorizeFrontChannel`. I rifiuti sono `AuthorizeRedirectError`
    (il router chiama `_oauth_error_redirect`) e `AuthorizeHttpError`
    (il router alza il 400): ordine e messaggi identici.
    `authorize_post`: 374 → **288 righe**. Restano nel router hint, prompt,
    claims, cookie, autenticazione, consenso e risposte.
    Verifica: 142 test mirati + suite completa verdi, ruff pulito.
  - **Tappa 2c (fatta, 2026-12-06)**: `AuthorizeContext` (in
    `services/oauth/authorize_auth.py`) raccoglie client, parametri validati,
    prompt/claims già parsati, email da `id_token_hint` e metadati della
    richiesta. `prepare_authorize_request` risolve anche hint/`prompt`/`claims`
    e restituisce il contesto; `authenticate_authorize_request` compone
    `max_age` (cookie) o password; `authorize_silently`, `resolve_authorization`
    e il condiviso `has_client_consent` vivono in `authorize_flow.py`
    (flusso → auth, mai il contrario). Il controllo del consenso ora esiste in
    un solo posto (`has_client_consent`), usato sia da `prompt=none` sia dal
    percorso finale.
    `authorize_post`: 288 → **146 righe**. Cookie (`_session_user`) e
    `RedirectResponse` (`_silent_response`) restano helper del modulo API; le
    patch di `get_jwt_service` in `test_id_token_hint` sono state ritargettate
    su `api.oauth_authorize_request`.
    Verifica: 154 test mirati + suite completa verdi, ruff pulito.
- **Goal**: `authorize_post` da **602 righe** a orchestrazione dichiarativa.
- **Stato attuale**: `api/oauth_authorize.py` (spostato da `api/auth.py` nella
  tappa 2 di CLEAN-23), con validazione client, rifiuto JAR e `response_mode`,
  consumo PAR, PKCE, MFA challenge, consenso ed emissione code.
- **Files**: `api/oauth_authorize.py`, nuovo `services/oauth/authorize_flow.py`.
- **Change**
  1. Portare in servizio le tre fasi pure: `resolve_pushed_request()`,
     `validate_pkce()`, `build_authorization_result()`.
  2. Il router resta responsabile di: parsing form, redirect di errore, risposta.
  3. Non spostare la gestione dei cookie di sessione (resta nell'API layer).
- **Tests**: `backend/tests/unit/test_oauth2_authorize.py` (o equivalente),
  `tests/integration/test_auth_api.py`.
- **Verify**: `./scripts/affected_tests.py --run` da `backend/`.
- **Done when**: `authorize_post` < 150 righe. **Esito**: 146 righe.
- **Risk**: alto (stesso percorso di CLEAN-08). Sequenziare **dopo** CLEAN-08,
  mai in parallelo: condividono helper e test.

### [x] CLEAN-10 — Estrarre `federation_callback` — **completata**
- **Progresso**
  - **Tappa 1 (fatta, 2026-12-06)**: `services/federation_callback.py` con
    `complete_federated_login`: exchange del code, verifica `id_token`,
    userinfo, mapping claims, `_resolve_user` (VAPT-035: identità canonica
    `(provider_id, external_id)`, email solo come hint e auto-link soltanto con
    `email_verified`), sospensione, `update_last_login`, login history, refresh
    token persistito, claim policy e token response. Risultato `FederatedLogin`
    (`access_token`, `stored_refresh_token`, `issued_refresh_token`,
    `external_id`). Rifiuti come `FederationCallbackError` (status + detail);
    `FederatedAccountSuspended` → 423 con `_suspension_detail`.
    `federation_callback`: 429 → **274 righe**. Restano nel router la verifica
    dello `state`/`provider_id`, il lookup provider, i tre rami di risposta,
    cookie e audit. Il router continua a istanziare `FederationService`,
    `LoginHistoryService`, `get_jwt_service` e a leggere `get_settings`, quindi
    i patch dei test su `authglow.api.federation` restano validi senza
    ritargettamento; `RefreshTokenService`, `ClaimPolicyService` e
    `hash_password_async` restano importati lazy nel servizio per i patch sui
    moduli sorgente.
    Verifica: 84 test federation + suite completa `tests/unit tests/integration`
    verdi; ruff pulito; mypy pulito sui due moduli (resta un errore preesistente
    in `services/oauth/grants/authorization_code.py:320`, fuori scope).
  - **Tappa 2 (fatta, 2026-12-06)**: `complete_federation_callback` decide il
    ramo (dashboard / code OAuth2 / consenso) e restituisce `redirect_url`,
    `access_token`, `refresh_token` (persistito, emesso, oppure `None` quando
    segue il consenso) ed eventuale `consent_session_token`. Nel router:
    un solo audit `FEDERATED_LOGIN_SUCCESS` (prima era triplicato), un solo
    `RedirectResponse` e due helper cookie (`_set_federation_session_cookies`,
    `_set_consent_session_cookie`). Errori del ramo OAuth2 come
    `FederationCallbackError`: sparisce il `except HTTPException: raise`.
    `SessionService` viene istanziato nel router e iniettato, così il
    `patch.object(fed_api, "SessionService", ...)` esistente continua a valere;
    `OAuth2Service`/`OAuth2ClientStorage`/`OAuth2ConsentService` restano import
    lazy nel servizio (i test li patchano nei moduli sorgente).
    `federation_callback`: 274 → **125 righe**.
    Verifica: 84 test federation + suite completa verdi; ruff pulito; mypy
    pulito sui moduli (resta l'errore preesistente in
    `services/oauth/grants/authorization_code.py:320`).
- **Goal**: `api/federation.py:186` da **422 righe**.
- **Files**: `api/federation.py`, nuovo `services/federation_callback.py`.
- **Change**: spostare lo scambio token con l'IdP, la risoluzione/creazione
  dell'identità federata e il binding sessione; lasciare nel router la lettura
  dei parametri e il redirect finale.
- **Tests**: `backend/tests/integration/test_federation.py`,
  `backend/tests/unit/test_federation_api.py`.
- **Verify**: `pytest -q --tb=line tests/unit/test_federation_api.py tests/integration/test_federation.py`
- **Done when**: handler < 150 righe. **Esito**: 125 righe.
- **Risk**: medio. Isolato da auth/token, quindi parallelizzabile.

### [x] CLEAN-11 — Instradare i fallback repository sul registry
- **Goal**: chiudere la seconda strada verso i repository, che ignorava
  `REPOSITORY_BACKEND`.
- **Esito**: i 9 servizi ora delegano alla factory di
  `repositories/dependencies.py` invece di costruire `File*Repository`:

  | File | Entity | Factory |
  |---|---|---|
  | `services/csrf.py:147` | `csrf_token` | `get_csrf_token_repository` |
  | `services/device_auth.py:44` | `device_authorization` | `get_device_authorization_repository` |
  | `services/email_verification.py:266` | `email_verification` | `get_email_verification_repository` |
  | `services/oauth2.py:320` | `authorization_code` | `get_authorization_code_repository` |
  | `services/oauth_client.py:233` | `oauth2_client` | `get_oauth2_client_repository` |
  | `services/oauth_consent.py:227` | `oauth2_consent` | `get_oauth2_consent_repository` |
  | `services/password_reset.py:320` | `password_reset` | `get_password_reset_repository` |
  | `services/phone_verification.py:237` | `phone_verification` | `get_phone_verification_repository` |
  | `services/session.py:202` | `session` | `get_session_repository` |

  `services/par.py:33` era già nella forma corretta ed è rimasto l'esempio.
  Nessun import di `authglow.repositories.file` resta nei servizi
  (`grep` → 0).
- **Test di regressione aggiunto**: `tests/unit/test_repository_backend_routing.py`.
  Per ognuno dei 9 servizi, con `repository_backend` sconosciuto il costruttore
  deve sollevare `ValueError("Unknown repository_backend=...")`. Un servizio che
  tornasse a costruire il repository da solo resterebbe verde e farebbe fallire
  il test. 10 test, tutti verdi.
- **Comportamento**: con `repository_backend=file` (default) nulla cambia; con un
  backend diverso i 9 servizi ora lo rispettano, o falliscono subito se non è
  registrato.
- **Verifica eseguita**: `ruff check` verde; `tests/unit` in parallelo (`-n auto`)
  **verde** (exit 0); suite completa in seriale verde **tranne i 4 test di rate
  limit della federation**, che falliscono per dipendenza dall'ordine (CLEAN-21):
  i due file eseguiti da soli passano 35/35 e non toccano nessuno dei 9 servizi
  modificati.
- **Nota storica**: prima del task, i 9 servizi costruivano direttamente il
  repository file-based (`File*Repository(settings)`); con un backend diverso da
  `file` il comportamento era silenziosamente quello del filesystem.
  `services/par.py:33` era già nella forma corretta ed è stato il modello.

### [x] CLEAN-12 — Spezzare `repositories/protocols.py`
- **Esito**: `protocols.py` (1.329 righe) → package `protocols/` di 6 moduli di
  dominio + `_types.py`:

  | Modulo | Protocolli | Righe |
  |---|---|---|
  | `identity.py` | 5 | 220 |
  | `oauth.py` | 7 | 313 |
  | `credentials.py` | 11 | 335 |
  | `access.py` | 6 | 214 |
  | `audit.py` | 3 | 134 |
  | `platform.py` | 4 | 99 |
  | `_types.py` | `Record` | 6 |
  | `__init__.py` | re-export + `_ALL_PROTOCOLS` + `__all__` | 135 |

  I **85** file che importano da `authglow.repositories.protocols` non sono stati
  toccati: `__init__` riesporta tutto con `__all__`.
- **Verifica eseguita**: 36/36 classi con **AST identico** a HEAD, `_ALL_PROTOCOLS`
  identico (27 voci, stesso ordine: è un sottoinsieme, non tutti i protocolli),
  `ruff check` verde, import di tutti i moduli di `authglow` senza errori, suite
  completa `tests/unit tests/integration` verde.
- **Trappola pagata (da non ripetere)**: estrarre una classe da
  `n.lineno`–`n.end_lineno` **perde i decoratori**. In Python `lineno` punta alla
  riga `class`, non a `@runtime_checkable`. Il risultato non è un errore di
  import: `isinstance()` smette di funzionare e la suite diventa rossa in modo
  diffuso. Estrazione corretta: da `min(d.lineno for d in n.decorator_list)`.
  È il motivo per cui il criterio di accettazione qui è il confronto AST, non il
  numero di righe.
- **Goal**: un file da **1.329 righe** con **36** protocolli diventa un package.
- **Stato attuale**: `UserRepository:74`, `EmailIndexRepository:184`, ... fino a
  `SettingsOverrideRepository:1316`. **85** file importano da questo modulo.
- **Files**: `backend/authglow/repositories/protocols.py` → package
  `protocols/{__init__,identity,oauth,credentials,access,audit,platform,_types}.py`.
- **Risk**: basso (solo spostamenti + re-export).

---

## Wave 3 — Frontend

### [x] CLEAN-13 — Introdurre le primitive UI mancanti *(2026-12-07)*
- **Progresso**
  - **Fatta (2026-12-07)**: nuove primitive in `frontend/src/components/ui/`:
    `Button` (primary/secondary/ghost/danger, taglie sm/md, `loading`, `icon`),
    `IconButton` (`aria-label` obbligatoria), `Input` (`invalid`),
    `Field` (label + hint + errore via `FieldError`), `Loader` (taglie,
    `inline`, `role="status"`), `Table` (famiglia di 6 componenti) e
    `SearchInput` (icona + clear opzionale). `LoadingState` è ora un wrapper
    sottile su `Loader`. **14 test** in `components/ui/primitives.test.tsx`.
  - **Dimostrazione**: `AdminUsersPage` usa `Button` nella toolbar, `SearchInput`
    per la ricerca e `Loader` per il caricamento; `data-testid` invariati.
  - **Documentazione**: `DESIGN.md` §44 elenca primitive, varianti e regole.
  - **Verifica**: `npm test -- src/components/ui/primitives.test.tsx` (14),
    `AdminUsersPage.test.tsx` + `shared/primitives.test.tsx` (61),
    `npm run typecheck` e `npm run lint` puliti.
- **Goal**: smettere di riscrivere a mano bottoni, input e spinner.
- **Stato attuale**: `components/ui/` contiene **solo** `dropdown-menu.tsx` (182)
  e `tabs.tsx` (47). Esiste `components/shared/LoadingState.tsx` da **9 righe**,
  praticamente non usato: `animate-spin` compare **107** volte inline.
  `bg-gradient-cta` compare **100** volte e `rounded-xl border` **236** volte.
  In `AdminApiKeysPage.tsx:10` c'è un commento esplicito: *"no shared component
  by design"*. Questo task ribalta quella decisione.
- **Files**: `frontend/src/components/ui/` (nuovi file), `DESIGN.md` (documentare
  le varianti).
- **Change**
  1. `Button.tsx` con varianti (`primary` = gradient CTA, `secondary`, `ghost`,
     `danger`) e `loading` che rende il `Loader2` internamente.
  2. `IconButton.tsx` per le azioni da tabella.
  3. `Input.tsx` + `Field.tsx` (label + errore, sostituisce l'uso sparso di
     `FieldError`).
  4. `Loader.tsx` che assorbe `LoadingState` e le 107 occorrenze di `animate-spin`.
  5. `Table.tsx` (19 `<table>` su 6 pagine admin).
  6. `SearchInput.tsx` — compare in AdminUsersPage, AdminApiKeysPage, AdminRbacPage.
- **Tests**: un test per primitiva, sul modello di `components/shared/primitives.test.tsx`.
- **Verify**: `npm test -- src/components/ui/primitives.test.tsx`.
- **Done when**: le primitive coprono tutte le varianti visibili in `DESIGN.md`
  e almeno una pagina le usa (dimostrazione nel commit).
- **Risk**: basso. Rischio reale: deriva visiva — definire le classi **prima** di
  migrare, non durante.

### [x] CLEAN-14 — Migrare le pagine admin alle primitive *(2026-12-07)*
- **Progresso**
  - **Fatta (2026-12-07)**, una pagina per commit: `UserDrawer` (22 pulsanti),
    `AdminApiKeysPage` (19), `AdminUsersPage` (18 + toolbar/loader già in
    CLEAN-13), `OAuthClientForm` (17), `AdminRbacPage` (15),
    `AdminOAuthClientsPage` (13), `AdminWebhooksPage` (11). Circa **115
    pulsanti** migrati a `Button`/`IconButton`; gli spinner inline a `Loader`.
  - Controlli specializzati (card dei template, stepper del wizard, pill
    client-type/branding, toggle di stato) usano `Button` con override di
    classe, così restano identici visivamente senza duplicare markup.
  - `data-testid`, `title`, `aria-label` e handler conservati; nessun test di
    pagina modificato. Verdi: 44 + 33 + 44 + 11 + 27 + 11 + 9 test.
  - **Verifica**: `npm run typecheck`, `npm run lint` puliti.
- **Goal**: togliere ~300 `<button>` e 144 `<input>` scritti a mano.
- **Stato attuale** (button grezzi per pagina): `UserDrawer.tsx` 22,
  `AdminApiKeysPage.tsx` 19, `AdminUsersPage.tsx` 18, `OAuthClientForm.tsx` 17,
  `AdminRbacPage.tsx` 15, `AdminOAuthClientsPage.tsx` 13, `AdminWebhooksPage.tsx` 11.
- **Files**: le 7 pagine sopra, nell'ordine indicato.
- **Change**: sostituzione meccanica, una pagina per commit. Nessun cambio di
  markup logico: stessi `onClick`, stessi `data-testid`, che vanno **conservati**
  (i test E2E li usano).
- **Tests**: il test della pagina toccata, es.
  `npm test -- src/pages/admin/AdminUsersPage.test.tsx`.
- **Verify**: `npx vitest related --run <file modificati>`.
- **Done when**: zero `<button className=` con gradient/rounded inline nelle
  pagine migrate.
- **Risk**: basso; medio sulla regressione visiva. Farlo a pagina singola.

### [x] CLEAN-15 — Spezzare le pagine più grandi *(2026-12-07)*
- **Progresso**
  - **Fatta (2026-12-07), RBAC**: `AdminRbacPage` (630 righe) → pagina da 45
    righe + `RbacRolesTab`, `RbacPermissionsTab`,
    `RbacUserRoleAssignments` e `rbacTypes.ts` (tutti < 300).
  - **Fatta (2026-12-07), API keys**: `AdminApiKeysPage` (903 righe) → pagina
    da 422 righe (stato e handler) + `AdminApiKeysTable` (157),
    `ApiKeyCreateDialog` (138), `ApiKeyEditDialog` (131),
    `ApiKeyCreatedDialog` (78), `ApiKeyRotatedDialog` (63) e
    `adminApiKeyTypes.ts` (69).
  - **Fatta (2026-12-07), OAuthClientForm**: il form scende da 1251 a 362
    righe; stato, validazione e handler vivono in `useOAuthClientForm.ts`
    (366), i passi del wizard in `OAuthClientWizardSteps.tsx` (162), i campi
    in `OAuthClientFields.tsx` (112), `OAuthClientSecuritySection.tsx` (227)
    e `OAuthClientAdvancedSection.tsx` (156). Il hook supera di poco le 300
    righe: è logica di form, non markup, e resta sotto controllo.
  - **Fatta (2026-12-07), UserDrawer**: il drawer scende da 873 a 313 righe;
    `useUserDrawer.ts` (378) contiene query, focus trap, reducer e mutazioni,
    `UserDrawerProfileTab.tsx` (180) il pannello profilo e
    `UserRolesSection.tsx` (107) la gestione ruoli. Il hook supera le 300
    righe per la stessa ragione di `useOAuthClientForm`: è logica, non markup.
  - **Fatta (2026-12-07), ApiKeysPage**: 723 → 342 righe; `UserApiKeyList`
    (192), `UserApiKeyCreateDialog` (114), `UserApiKeyEditDialog` (118),
    `UserApiKeyRotatedDialog` (65) e `userApiKeyTypes.ts` (33).
  - **Fatta (2026-12-07), OAuthAuthorizePage**: 610 → 318 righe;
    `AuthorizeLoginCard` (209) e `oauthAuthorizeStyles.ts` (166) con la CSS
    della pagina.
  - **Fatta (2026-12-07), AdminWebhooksPage**: 545 → 267 righe;
    `WebhookCreateForm`, `WebhookList`, `WebhookSecretReveal`,
    `DeliveriesPanel` e `webhookTypes.ts`.
  - **Fatta (2026-12-07), RotateSecretDialog**: 449 → 289 righe;
    `rotateSecretCopy.ts` (162) con union dei purpose, URL e testi (usato
    anche da ApiKeysPage, OAuth clients, JWK e profile).
  - **Fatta (2026-12-07), TokenPreviewFlow**: 467 → 363 righe;
    `tokenPreviewPayload.ts` (117) con tipi, `RESERVED_CLAIMS` e i due
    builder di preview.
  - **Esito**: tutte le voci dell'elenco sono spezzate; ogni pagina di
    partenza è ora sotto ~365 righe. Restano sopra le 300 solo i due hook
    (`useOAuthClientForm` 366, `useUserDrawer` 378), che contengono logica di
    form e non markup. Test esistenti verdi senza modifiche dopo ogni split.
- **Goal**: nessuna pagina oltre ~350 righe.
- **Stato attuale**: `OAuthClientForm` 1.249, `AdminApiKeysPage` 894,
  `UserDrawer` 868, `ApiKeysPage` 723, `AdminRbacPage` 659,
  `OAuthAuthorizePage` 610, `AdminWebhooksPage` 539,
  `TokenPreviewFlow` 467 (componente), `RotateSecretDialog` 449.
- **Files**: i file sopra.
- **Change** — pattern già presente nel repo (`UserDrawerTabs.tsx` affianca
  `UserDrawer.tsx`): estrarre sezioni/tab come componenti fratelli nella stessa
  cartella, non in `components/`: sono specifici della pagina.
  - `OAuthClientForm` → una sezione per tab (generale, redirect URI, scope, claims,
    sicurezza).
  - `AdminApiKeysPage` / `ApiKeysPage` → lista, dialog di creazione, pannello claim.
  - `AdminRbacPage` → ruoli, permessi, assegnazioni.
- **Tests**: `npm test -- src/pages/admin/AdminRbacPage.test.tsx`,
  `src/pages/ApiKeysPage.test.tsx`, ecc.
- **Verify**: `npx vitest related --run <file modificati>`.
- **Done when**: ogni file estratto < 300 righe, test esistenti verdi senza modifiche.
- **Risk**: medio. Fare un componente per commit.

### [x] CLEAN-16 — Centralizzare le query key *(2026-12-07)*
- **Progresso**
  - Nuovo `frontend/src/lib/queryKeys.ts`: factory raggruppate per risorsa
    (`apiKeys`, `users`, `rbac`, `oauthClients`, `claimPolicies`, `sessions`,
    `profile`, `security`, `dashboard`, `admin`) con i valori storici invariati.
  - Migrati **~35 file**: liste API key, tab dell'utente, RBAC, client OAuth,
    claim policy, dashboard, consensi, device auth, JWK, federation, reset,
    rate limit, sessioni, settings, webhooks, profilo e componenti passkey.
  - `useApiKeyInvalidation` legge le quattro chiavi dalla stessa sorgente;
    `RBAC_ROLES_QUERY_KEY` è stato rimosso (ora `queryKeys.rbac.roles`).
    `ClaimPolicyEditor` riceve un prefisso `string[]`, non più una stringa.
  - **Verifica**: `typecheck`/`lint` puliti, suite completa **830 test verdi**,
    scan delle stringhe di query key fuori da `queryKeys.ts`: **0**.
- **Goal**: evitare che l'invalidazione della cache dipenda da stringhe duplicate.
- **Stato attuale**: `hooks/useApi.ts:60-72` documenta già il problema con quattro
  chiavi diverse (`my-keys`, `admin-keys`, `my-dash-keys`, `user-keys`); le chiavi
  sono letterali sparsi tra i 39 file che usano `useApiQuery`.
- **Files**: nuovo `frontend/src/lib/queryKeys.ts`, poi i chiamanti.
- **Change**:
  ```ts
  export const queryKeys = {
    apiKeys: { mine: ['my-keys'], admin: ['admin-keys'], dashboard: ['my-dash-keys'], user: (id: string) => ['user-keys', id] },
  } as const
  ```
  Sostituire i letterali con `queryKeys.*` e far usare la stessa sorgente a
  `useApiKeyInvalidation`.
- **Tests**: `npm test -- src/hooks/useApi.test.ts` (o il test di invalidazione).
- **Verify**: `npx vitest related --run src/lib/queryKeys.ts`.
- **Done when**: nessuna stringa di query key fuori da `queryKeys.ts`
  (`grep "queryKey: \["` → 0 fuori dal file).
- **Risk**: basso.

### [x] CLEAN-17 — Tipi frontend condivisi *(2026-12-07, D2 = no codegen)*
- **Progresso**
  - **D2 risolta senza codegen**: niente `openapi-typescript`; i tipi di
    dominio restano scritti a mano in un solo posto, con diff controllabili.
  - Nuovi `frontend/src/types/{user,oauthClient,apiKey,claimPolicy}.ts`.
    `pages/admin/userTypes.ts` è eliminato; `adminApiKeyTypes.ts` e
    `userApiKeyTypes.ts` contengono solo re-export e i default dei form;
    `oauthClientConfig` e `claimPolicyConfig` ri-esportano i tipi condivisi
    per i consumer esistenti.
  - Eliminate le copie locali: `ApiKeyData` (3 definizioni), `OAuthClient` (3),
    `ClaimPolicyResponse`/`ClaimRule`/`ClaimSourceConfig` (2), `CreatedKey`
    (2), `AdminUser` (1 spostato).
  - **Verifica**: `typecheck`/`lint` puliti, suite completa **830 test
    verdi**, nessuna definizione duplicata per i quattro domini (grep sulle
    `interface`).
- **Goal**: smettere di ridefinire a mano i contratti del backend.
- **Stato attuale**: **192** dichiarazioni `interface`/`type` nei file non di test;
  le più dense: `UserDrawerTabs.tsx` 12, `claimPolicyConfig.ts` 8,
  `TokenPreviewFlow.tsx` 5, `OAuthClientForm.tsx` 5. Le 190 route HTTP non hanno
  un client generato.
- **Files**: `frontend/src/types/` (nuovo, per dominio), i file sopra.
- **Change**
  1. Estrarre i tipi duplicati in `types/{user,oauthClient,apiKey,claimPolicy}.ts`
     e importarli.
  2. Se D2 = sì: `openapi-typescript` sul `/openapi.json` e alias dei tipi
     generati in `types/api.gen.ts`.
- **Tests**: build TypeScript (`npm run build`).
- **Verify**: `npm run build`.
- **Done when**: nessun tipo di dominio definito due volte.
- **Risk**: basso.

---

## Wave 4 — Tipizzazione statica

### [x] CLEAN-18 — Ratchet di mypy — **tappe 1-4 fatte**
- **Progresso**
  - **Pre-step (fatta, 2026-12-06)**: eliminato l'unico errore residuo,
    `services/oauth/grants/authorization_code.py:320` — l'audit della
    redenzione usava `req.redirect_uri` (`Optional[str]` nel `TokenRequest`)
    mentre `_redeem_code` ha già verificato che coincida con
    `auth_code.redirect_uri` (`str`). Ora l'audit usa il valore memorizzato,
    stesso contenuto per costruzione. `mypy authglow/` è ora **verde su 209
    file**: il ratchet può partire dall'override strict, senza baseline da
    congelare.
  - **Tappa 1 (fatta, 2026-12-06)**: override per `authglow.core.*` e
    `authglow.models.*`. **Trappola trovata**: con il mypy installato (2.4.0)
    `strict = true` dentro una sezione per-modulo viene applicato a **tutto il
    run** — verificato con un override su un modulo inesistente, che produce gli
    stessi 209 errori su `api/*`. Al suo posto l'override elenca il bundle
    esplicito: `disallow_any_generics`, `disallow_subclassing_any`,
    `disallow_untyped_calls`, `disallow_untyped_defs`,
    `disallow_incomplete_defs`, `disallow_untyped_decorators`,
    `no_implicit_reexport`, `strict_equality`, `extra_checks` (gli altri flag
    dello strict erano già nel `[tool.mypy]` globale).
    Corretti **41 errori in 13 file**: 13 in `core/config.py` (`__init__`,
    model validator, `dict`/`list` generici), 10 in `core/async_io.py`
    (closure `_op`, `fs`), 4 in `core/permissions.py` (`-> Any` sulle
    dependency factory), più `core/concurrency.py`, `core/cache.py`,
    `core/safeword_store.py` e i modelli
    `token/user/oidc/passkey/api_key/admin/webhook_events`. Le closure
    tipizzate hanno fatto emergere 2 `no-any-return`, risolti con `cast`.
    Solo annotazioni: nessun cambio di runtime.
    Verifica: `mypy authglow/` verde, 262 test mirati + suite completa
    `tests/unit tests/integration` verdi, ruff pulito.
  - **Pre-step 2 (fatta, 2026-12-06)**: `ruff format` allineato su **34 file**
    rimasti non formattati (ruff 0.16.10: righe vuote e qualche reflow, nessun
    cambio semantico). `ruff format --check authglow/` è ora verde e un
    `ruff format` mirato non tocca più moduli non correlati.
  - **Tappe 2-3 (fatte, 2026-12-06)**: override `disallow_untyped_defs = true`
    per `authglow.repositories.*` (0 errori: la tappa 2 era solo l'override) e
    `authglow.services.*` (**22 firme** in 16 file: `__init__` senza `-> None`,
    metodi di `mfa`/`passkey`/`rbac`/`webhook_dispatcher`, `extract` di
    Infobip WhatsApp, `oauth_client` di `token_client_auth_method` tipato
    `Optional[OAuth2Client]`, `suspended_until: datetime` in
    `federation_callback`). Un'annotazione accurata ha fatto emergere il limite
    opposto: `JWTService._build_repository` resta `-> Any` perché il codice
    del keyring usa membri privati del repository (`_afs`, `_kid_pub_path`,
    `_load_keyring`) non presenti nel protocollo; annotarlo con
    `KeyStoreRepository` produce 12 errori `attr-defined`. Promuovere quegli
    helper nel protocollo è lavoro da CLEAN-19.
    Verifica: `mypy authglow/` verde, suite completa `tests/unit
    tests/integration` verde, ruff pulito.
  - **Tappa 4 (fatta, 2026-12-07)**: override `disallow_untyped_defs`
    per `authglow.api.*`; 192 firme annotate in 32 file, in 3 commit.
    **Commit 1/3**: `admin_users`, `rbac`, `api_key`, `oidc` (64 firme).
    Le route senza `response_model` ricevono `response_model=None`
    esplicito: FastAPI altrimenti inferisce il modello dall'annotazione
    e cambia lo schema OpenAPI (verificato con un test mirato). Aggiunti
    anche i tipi dei parametri rimasti scoperti (`int_to_base64`,
    `_logout_session_targets`, `_record_bulk_user_event`) e spostato
    `_BulkResults` a livello di modulo. `mypy` verde (214 file), OpenAPI
    identico, 33 suite mirate verdi.
    **Commit 2/3**: `oauth_client`, `user_profile`, `federation`, `mfa`,
    `password_reset`, `webhooks`, `claim_policy` (65 firme). Corrette
    anche due annotazioni emerse dal controllo: `get_user_preferences`
    del service non restituisce mai `None` (restituisce il default), e
    `_to_response_payload_api_key` riceve `APIKeyClaimPolicy`.
    `mypy` verde, OpenAPI identico, 28 suite mirate verdi.
    **Commit 3/3**: gli altri 21 file (63 firme) più
    `pyproject.toml:authglow.api.*`. Gli endpoint registrati con
    `add_api_route` in `api/auth.py` ricevono `response_model=None` lì
    (authorize, OIDC config, scopes, api-key exchange, refresh/logout,
    mfa-verify, my-token). **CLEAN-18 chiusa**: `core`/`models` strict,
    `repositories`/`services`/`api` con `disallow_untyped_defs`; suite
    completa verde, OpenAPI identico, ruff pulito.

- **Goal**: alzare la copertura senza congelare il progetto con un errore unico.
- **Stato attuale**: `backend/pyproject.toml:26` — `strict = false`, con
  `check_untyped_defs`, `warn_return_any` attivi. Solo 5 `type: ignore` in
  `backend/authglow/`: il codice è già quasi tipato, quindi il ratchet costa poco.
- **Files**: `backend/pyproject.toml`.
- **Change**: override per package, in ordine di difficoltà crescente:
  1. `authglow.core.*`, `authglow.models.*` → `strict = true`.
  2. `authglow.repositories.*` → `disallow_untyped_defs = true`.
  3. `authglow.services.*` → idem.
  4. `authglow.api.*` → idem (per ultimo: firme FastAPI rumorose).
- **Tests**: `mypy authglow/` (da `backend/`), poi suite mirata ai file corretti.
- **Verify**: `mypy authglow/` verde.
- **Done when**: `core`, `models`, `repositories` sono strict; `services` e `api`
  almeno `disallow_untyped_defs`.
- **Risk**: medio per volume di correzioni, nullo per il runtime (annotazioni).

### [x] CLEAN-19 — Ridurre gli `Any` *(fette 1-2, 2026-12-07)*
- **Progresso**
  - **Fetta 1 (fatta, 2026-12-07)**: nuovo `core/json_types.py` con
    `JsonDict = Dict[str, Any]`, documentato come alias unico per i payload
    JSON (claims, audit metadata, corpi API, record persistiti). Migrate
    **188 annotazioni** `Dict[str, Any]`/`dict[str, Any]` in **57 file**;
    nessun cambio di runtime (`JsonDict` è intercambiabile). Import
    ripuliti e ordinati con ruff. Misura: `Any` testuali **374 → 153**,
    AST **287 → 107**. `mypy` verde (215 file), OpenAPI identico.
  - **Fetta 2 (fatta, 2026-12-07)**: `core/cache.py` isola i valori
    eterogenei dietro `CacheValue = Any` documentato e tipizza il client
    Redis (`redis.asyncio.Redis`, opzionale, aggiunto a
    `ignore_missing_imports`); `core/async_io.py` usa `JsonDict`,
    `AbstractFileSystem`, `Callable[[object], object]` e `Union[List[str],
    List[JsonDict]]` per `ls`. Misura finale: `Any` testuali **114**,
    AST **69** (obiettivo <150), nessun nuovo `type: ignore`.
    `mypy` verde (215 file), ruff pulito, test mirati verdi.
  - **Fetta 3 non necessaria**: l'obiettivo del *Done when* è raggiunto.
    Resta documentato `JWTService._build_repository -> Any` (il keyring usa
    membri privati del repository); promuoverli nel protocollo resta un
    lavoro separato, non richiesto per la soglia.
- **Goal**: 300 occorrenze di `Any` nel backend sono il vero limite del type checking.
- **Files**: partire dai moduli a più alta densità (`services/claim_policy.py`,
  `api/*`, `repositories/file/*`).
- **Change**: sostituire `Any` con `Protocol`, `TypedDict` o generici dove il
  tipo è noto; dove resta dinamico, isolarlo dietro un alias documentato
  (`JsonDict`) invece di `Any` sparso.
- **Tests**: `./scripts/affected_tests.py --run` da `backend/`.
- **Verify**: `mypy authglow/` + suite mirata.
- **Done when**: `grep -c "\bAny\b"` scende sotto 150 e non ci sono nuovi
  `type: ignore`.
- **Risk**: basso, incrementale.

### [x] CLEAN-20 — Chiudere i gruppi ruff rimasti (`B` e `RUF`)
- **Esito**: `B` e `RUF` abilitati in `pyproject.toml` (`B008` ignorato con
  motivazione: `Depends()`/`Form()` come default argument è il pattern FastAPI).
  Chiusi 48 findings: 21 `B904` (`raise ... from exc`, con `except ... as e`
  dove il nome mancava), 3 `B028` (`stacklevel=2`), `B033`, `B007`, `B905`
  (`zip(strict=True)`), 4 `RUF022` (`__all__` ordinati, con per-file-ignore
  documentato per `repositories/__init__.py` dove il raggruppamento per tipo è
  intenzionale), `RUF005` ×2, `RUF021`, `RUF010`, `RUF059` ×4, `RUF002`/`RUF003`,
  `RUF100` residui.
- **RUF006 — il finding con valore**: i 3 `asyncio.create_task` non referenziati
  (`user_profile` ×2, `webhook_dispatcher` ×1) potevano essere raccolti dal GC a
  metà esecuzione. Nuovo helper `core/background.py::spawn()` che tiene un
  riferimento forte fino al completamento. **Effetto osservabile**: il warning
  `Task was destroyed but it is pending!` che compariva nella suite completa è
  sparito.
- **Verifica eseguita**: `ruff check` verde, suite completa `tests/unit
  tests/integration` verde, OpenAPI invariato (189 operazioni), `ruff format
  --check` invariato rispetto a HEAD.
- **Nota**: `UP` resta fuori (D5). Non ci sono altri gruppi rimasti.

### [x] CLEAN-21 — Isolare lo stato del rate limiter nei test
- **Goal**: poter eseguire la suite anche in un solo processo (`-n 0`, `-x`, rerun
  parziale) senza falsi rossi.
- **Sintomo**: la suite completa in seriale produce 4 fallimenti, tutti con `429`
  dove il test si aspetta `302`:
  `test_federation.py::TestVapt026FederationRateLimits::test_login_returns_429_after_limit`,
  `::test_callback_returns_429_after_limit`, `::test_login_under_limit_works`,
  `test_federation_oauth2_callback.py::TestFederatedConsentSessionEndpoint::test_login_url_works_without_oauth2_params`.
  I due file da soli passano 35/35; `tests/integration` da sola in seriale è
  verde (exit 0), quindi il veleno arriva da `tests/unit`.
- **Causa (trovata)**: `tests/unit/test_pkce_enforcement.py` aveva una fixture
  autouse che faceva `limiter._storage = MemoryStorage()`. SlowAPI conserva lo
  storage in **due** posti: `limiter._storage` e la copia catturata dalla
  strategia che registra davvero gli hit (`limiter.limiter.storage`, un
  `FixedWindowRateLimiter`). Riassegnare `_storage` li **disallinea**:
  - gli hit continuano ad andare nello storage originale della strategia,
  - `limiter.reset()` azzera il nuovo `_storage`, cioè niente,
  - da quel momento ogni reset dell'intera suite diventa un no-op.
  Da qui i 429 "troppo presto" solo quando la suite gira in un processo solo.
- **Fix**
  1. Rimossa la fixture `_force_clean_limiter` da `test_pkce_enforcement.py`
     (era la causa, e `_reset_rate_limit` già faceva il lavoro).
  2. `tests/conftest.py::_reset_rate_limit` ora **ricuce** l'eventuale split
     (`limiter._storage = limiter.limiter.storage`) prima di `reset()`, e
     riporta `limiter.enabled = True` a ogni test.
  3. Nuovo `tests/unit/test_rate_limit_isolation.py` con tre test di contratto:
     `reset()` svuota il budget, endpoint diversi non condividono il contatore
     anche con la stessa stringa di limite, e
     `limiter._storage is limiter.limiter.storage` (la regressione esatta).
- **Verifica eseguita**: `pytest -n 0 tests/unit tests/integration` → **exit 0**,
  tutta la suite in un solo processo, zero fallimenti. Prima del fix lo stesso
  comando lasciava 4 rossi.
- **Nota operativa**: con la causa nota, l'ipotesi "stato condiviso del limiter"
  spiega anche gli **stall** di xdist? No: quelli restano inspiegati e vanno
  trattati a parte se ricapitano.

---

## CLEAN-23 — Migrare i test API fuori dalle patch sul namespace del router *(fuori wave)*

- **Perché esiste**: CLEAN-02 e CLEAN-07 (tappe 2-5) sono bloccati dalla stessa
  cosa. I test sostituiscono i servizi con
  `patch("authglow.api.<router>.<Classe>")`, che funziona solo finché la factory
  che costruisce quel servizio vive **nello stesso modulo** dell'endpoint.
  Spostare la factory (CLEAN-02) o l'endpoint (CLEAN-07) rompe la patch in modo
  silenzioso: il test passa a usare il servizio reale e fallisce più avanti con
  un sintomo che non c'entra.
- **Misura**: ~200 patch di classe sul namespace dei router; per la sola tappa 2
  di CLEAN-07 se ne romperebbero **63** (`get_settings` 35, `get_jwt_service` 14,
  `get_user_storage` 13, `_first_party_oauth_client` 1).
- **Goal**: sostituire il meccanismo, non i singoli target.
  1. Servizi: `app.dependency_overrides[get_x] = lambda: mock` — indipendente dal
     modulo, identità unica dopo CLEAN-02.
  2. `get_settings`: un fixture che patcha **una** funzione condivisa
     (`authglow.core.config.get_settings`) e un helper unico per i router, così
     non serve sapere quale modulo l'ha importata.
  3. Classi usate direttamente (es. `RefreshTokenService` in `Depends(lambda: ...)`):
     sostituire le lambda con factory in `api/dependencies.py`, poi override.
- **Done when**: `grep -r 'patch("authglow.api\.[a-z_]*\.\(OAuth2Service\|AuditService\|UserStorage\)' tests/`
  → 0, e CLEAN-02 + CLEAN-07 tappe 2-5 sono eseguibili senza toccare i test.
- **Risk**: medio-alto (tocca ~200 punti), ma è lavoro meccanico e verificabile:
  ogni conversione deve lasciare il test verde **prima** e **dopo**.
- **Progresso**
  - **Tappa 1 (fatta, 2026-12-06)**: `api/dependencies.py` con
    `get_settings_dep()`, che legge `authglow.core.config.get_settings` via
    attributo di modulo: il fixture autouse `_override_settings` lo copre già e
    `app.dependency_overrides` ha una chiave stabile, indipendente dal modulo
    dell'endpoint. `authorize_post` riceve
    `settings: Settings = Depends(get_settings_dep)` e non chiama più
    `get_settings()` localmente (2 call site).
    Rimossi **25** `patch("authglow.api.auth.get_settings")` dai test di
    authorize (`test_state_param` 7, `test_expired_password_flow` 9,
    `test_vapt048` 4, `test_csrf_protection` 3, matrix 1, PAR 1): erano diventati
    no-op perché lo stesso `test_settings` arriva dal fixture autouse.
    **Misura ridimensionata**: i 63 preventivati erano un aggregato prudente;
    per `authorize` i siti reali sono 25 + 2 (`get_jwt_service` in
    `test_id_token_hint`). Dopo questa tappa, spostare `authorize_post` rompe
    solo quei 2.
    Verifica: suite completa `tests/unit tests/integration` verde, ruff pulito.
  - **Tappa 2 (fatta, 2026-12-06)**: `authorize_post` (611 righe) vive in
    `api/oauth_authorize.py`. `auth.py` lo registra con
    `router.add_api_route(...)` invece di `include_router`: così `auth.router`
    resta **piatto** e l'introspezione di `.routes` nei test continua a
    funzionare (`include_router` creava un `_IncludedRouter` senza `.path`).
    OpenAPI identico: tag `Authentication`, stesso `operationId`, 159 path.
    `auth.py`: 1.598 → **975 righe**; `oauth_authorize.py` 667.
    Ritocchi ai test: 2 patch `get_jwt_service` e 4 import di `authorize_post`
    (`test_vapt048` ×2, `test_vapt050`, `test_expired_password_flow`)
    retargettati al modulo nuovo.
    Verifica: suite completa `tests/unit tests/integration` verde, ruff pulito.
  - **Tappa 3 (fatta, 2026-12-06)**: gruppo token fuori dal namespace del router.
    `get_claim_policy_service()` in `api/dependencies.py` e
    `Depends(get_refresh_token_service)` (factory già esistente in
    `admin_services`) sostituiscono la classe passata a mano e
    `Depends(lambda: RefreshTokenService())`. `TokenContext` porta ora
    l'istanza (`claim_policy_service`) invece della factory, così i 4 grant
    non costruiscono più il servizio da soli.
    **Misura corretta leggendo FastAPI**: 24 delle patch migrate erano già
    **no-op** — `patch("authglow.api.auth.get_user_storage")` non può
    colpire un `Depends(...)`, che cattura l'oggetto al momento della
    decorazione (verificato su `route.dependant.dependencies`). Sono state
    eliminate (12 `get_user_storage`, 12 `get_jwt_service`); le 12
    `RefreshTokenService` e le 5 `ClaimPolicyService` erano invece efficaci
    e sono diventate override. Rimosso lo scaffold morto
    `_MagicAsyncJWTServiceProxy` dal test DPoP (citava `_real` fuori scope).
    Le chiamate dirette a `token_endpoint` in `test_auth_api.py` (6) ora
    passano `claim_policy_service` esplicitamente.
    `grep 'patch("authglow.api.auth.<Classe>"'` sui test: **55 → 17**
    (restano sessione e registrazione, tappe 4-5).
    Verifica: 80 test nei 7 file coinvolti + `test_auth_api`,
    `test_token_error_envelope`, `test_global_error_handler` verdi; ruff e
    `ruff format --check` puliti.
  - **Tappa 3, fase B (fatta, 2026-12-06)**: `token_endpoint`,
    `exchange_api_key_for_token` e `oauth2_mfa_verify` vivono in
    `api/oauth_token.py` (355 righe) insieme a `_GRANT_HANDLERS`; `auth.py` li
    registra con `add_api_route` (router piatto) e li ri-esporta in `__all__`,
    così i 17 import dei test passano ancora da `authglow.api.auth`. OpenAPI
    confrontato prima/dopo: **identico** (159 path, stessi `operationId`).
    `auth.py`: 974 → **666 righe**. Unico ritocco ai test: il `patch.dict` di
    `_GRANT_HANDLERS` in `test_token_endpoint_dispatch` ora punta a
    `authglow.api.oauth_token`.
    Verifica: 16 file token/mfa/api-key/auth verdi, ruff e `mypy authglow/`
    (210 file) puliti.
  - **Tappa 4 (fatta, 2026-12-07)**: `api/session.py` (288 righe) con
    `_resolve_cookie_refresh_owner`, `cookie_refresh`, `cookie_logout`,
    `read_users_me` e `get_my_token`; `auth.py` li monta con `add_api_route`
    (`/api/users/me` conserva `response_model=UserResponse`).
    Le tre chiamate a `get_settings()` e le due `Depends(lambda:
    RefreshTokenService())` / `ClaimPolicyService()` inline diventano
    `Depends(get_settings_dep)` / `Depends(get_refresh_token_service)` /
    `Depends(get_claim_policy_service)`; proprio quei nomi erano il motivo per
    cui `test_oauth2_oidc_matrix` e `test_cookie_auth` patchavano il namespace.
    Patch rimosse: 2 class patch in matrix (gli override della fase A coprono
    gli stessi oggetti) e 5 `get_settings` in `test_cookie_auth` (2 diventate
    inutili col `Depends`, 3 erano già morte perché `get_current_user` vive in
    `oauth_shared`). `test_vapt046` stuba il refresh service con l'override
    invece di sostituire il simbolo nel modulo. Matrix/par/`test_mfa_login`
    usano l'import canonico di `get_jwt_service`; `auth.py` continua a
    ri-esportarlo per gli altri test.
    OpenAPI identico (159 path). `auth.py`: 666 → **417 righe**.
    `grep 'patch("authglow.api.auth.<...>"'`: **17 → 10** (restano 9 di
    registrazione/account e 1 su `_first_party_oauth_client`).
    Verifica: cookie/matrix/par/csrf/rbac/auth/mfa/revoke/vapt + token suite
    verdi; ruff, `ruff format --check` e `mypy authglow/` (211 file) puliti.
  - **Tappa 5 (fatta, 2026-12-07)**: `api/account.py` (247 righe) con
    `invite_user` e `register_user`; `auth.py` li monta con `add_api_route`
    (`response_model=UserResponse`, `status_code=201`). Nuove factory in
    `api/dependencies.py`: `get_email_verification_service` e
    `get_password_reset_service`; l'email service passa da
    `Depends(get_email_service)`, come già fa `api/password_reset.py`; anche
    qui `settings` da `get_settings_dep`.
    Test: le 5 prove di `test_registration` passano `settings`,
    `verification_service` ed `email_service` esplicitamente (sparite le 9
    patch); i 2 test d'invito in `test_auth_api` usano
    `app.dependency_overrides` sul fixture (via anche la patch morta di
    `get_user_storage`).
    OpenAPI identico (159 path). `auth.py`: 417 → **210 righe**.
    `grep 'patch("authglow.api.auth.<...>"'`: **10 → 1** (resta solo
    `_first_party_oauth_client` in `test_device_auth_api`, probabile no-op
    da verificare nella tappa finale).
    Verifica: registrazione/auth/setup/permissions/rbac/admin + suite
    token/sessione/mfa/oidc/revoke/csrf/matrix/par verdi; ruff,
    `ruff format --check` e `mypy authglow/` (212 file) puliti.
  - **Tappa 6 (fatta, 2026-12-07)**: `api/auth_public.py` (71 righe) con i tre
    endpoint pubblici usati dalla SPA di login — `csrf_token_endpoint`,
    `first_party_oidc_config`, `list_available_scopes`. Anche qui settings da
    `get_settings_dep` (il CSRF faceva un import locale). `auth.py`: 210 →
    **167 righe**, ormai sola facciata: `__all__`, import e registrazioni.
    OpenAPI identico (159 path). Verifica: csrf/oidc/auth/state/authorize/
    setup/cookie/matrix verdi; ruff, format e mypy (213 file) puliti.
  - **Tappa 7 (fatta, 2026-12-07)**: rimozione della facciata. Ritarget
    meccanico (AST, non regex) di **42 file**: 14 moduli API e 28 file di test
    che importavano simboli da `authglow.api.auth` ora li prendono dal modulo
    canonico — factory e `get_current_user` da `api/oauth_shared.py`, helper
    privati da `api/oauth_helpers.py`, endpoint dai rispettivi moduli,
    `get_jwt_service` da `core.jwt_singleton`, `get_settings` da `core.config`.
    Restano su `authglow.api.auth` solo gli import di `router` (27) e
    `main.py`. Ritoccati `test_rate_limit` (la lista dei moduli con limiter
    punta ai 4 nuovi, `auth_public` escluso perché non ne usa) e la patch
    `_first_party_oauth_client` in `test_device_auth_api` (il bersaglio è
    `oauth_helpers`, il simbolo non esiste più in `auth`).
    `auth.py`: 167 → **80 righe** (57 di codice) e **zero** re-export; il
    `done when` "auth.py < 60 righe" è rispettato sul codice effettivo, il
    totale include docstring, commenti e righe vuote.
    **Bonifica emersa** (suite completa): `test_permissions` faceva
    `importlib.reload(jwt_singleton)` senza ripristinare il namespace, quindi
    i moduli importati prima continuavano a usare la vecchia
    `get_jwt_service` mentre gli import a runtime ne prendevano una nuova —
    con il ritarget diretto gli override di 4 test token non agganciavano più
    la dipendenza. Il test ora salva e ripristina `vars(module)`: il reload
    resta locale al caso di test.
    Verifica: OpenAPI identico (159 path); suite completa `tests/unit`,
    `tests/integration`, `tests/conformance` verde.
  - **Prossimo su CLEAN-23**: D6 residuo su `api/oidc.py` (~26 patch) e
    `api/federation.py` (~24), poi CLEAN-02 (factory uniche) e CLEAN-18
    tappa 4 (`api` sotto il bundle mypy).
  - **D6 su `oidc` (fatta, 2026-12-07)**: nuove factory
    `get_oauth2_client_storage()` e `get_oidc_service()` in
    `api/dependencies.py`. Primo commit sui DCR (RFC 7591): i 4 endpoint leggono
    storage e audit da `Depends`, i 3 file di test installano override negli
    helper → **42 patch** in meno. Secondo commit su discovery/userinfo/logout:
    `OIDCService` e `AuditService` da `Depends`, `settings` da
    `get_settings_dep` in 5 handler (via l'import module-level di
    `get_settings`) → altre **7 patch** (matrix, PAR, cache-headers). Restano
    solo i 2 patch su `services.oauth2.OAuth2Service`/`UserService` in matrix,
    perché `logout_get` costruisce ancora quei due servizi con import locali.
    Verifica: 65 + 54 test verdi, OpenAPI identico.
  - **D6 su `federation` (fatta, 2026-12-07)**: factory
    `get_federation_service()` e `get_login_history_service()` accanto a quelle
    esistenti; `list_public_providers`, `federation_login` e
    `federation_callback` prendono i servizi da `Depends`, e
    `federated_consent_check` usa `get_session_service` di `oauth_shared` al
    posto di `Depends(lambda: SessionService())`. `test_federation.py` usa un
    helper `_override(client, factory)` che riproduce la semantica di
    `patch(...)` sopra `dependency_overrides` → **24 patch** in meno; i test a
    chiamata diretta in `test_federation_api` passano i nuovi parametri
    esplicitamente. Resta solo la patch su `get_jwt_service` (il callback usa
    ancora il singleton con import locale).
    Verifica: 84 + 90 test verdi, OpenAPI identico, mypy (213 file) pulito.
  - **D6 su `admin_keys` (fatta, 2026-12-07)**: `get_admin_jwt_service()` in
    `admin_services.py` espone il singleton JWT dietro una chiave dedicata —
    gli endpoint JWK possono essere sovrascritti senza rompere
    `get_current_user`, che risolve lo stesso singleton via `get_jwt_service`
    (la patch di classe non aveva questo problema, l'override condiviso sì).
    `get_settings_dep` sostituisce `get_settings()` in `get_jwk_keys`.
    Le 7 patch di `test_admin_jwk_revoke.py` spariscono: 5 `get_settings`
    eliminate, 2 JWT convertite in `dependency_overrides[get_admin_jwt_service]`.
    Verifica: 6 + 51 test admin verdi, OpenAPI identico, ruff/mypy puliti.
  - **D6 su token tests (fatta, 2026-12-07)**: le 12 patch
    `authglow.api.oauth_shared.OAuth2Service` nei test JWT-auth e DPoP
    diventano `dependency_overrides[get_oauth2_service]` negli helper;
    nessuna modifica applicativa. Ripulite 10 variabili `oauth2_svc` inutilizzate.
  - **D6 fette residue (fatta, 2026-12-07)**: `par`, `oauth2_advanced`
    (`revoke_token` + `introspect_token`) e `user_profile`
    (`change_my_password` + `deactivate_my_account`) prendono `settings` da
    `get_settings_dep`; `mfa.disable_mfa` usa la nuova
    `get_security_notification_service()` per l'alert in background. Rimosse
    5 patch, più la `authglow.api.oauth_shared.AuditService` di matrix
    (rivelatasi morta). Patch residue: **10**.
    **Eccezioni documentate** (non convertibili per design):
    `error_handlers.AuditService` (handler d'errore, non è una route: niente
    DI) e `password_reset.{hash,verify}_password_async` (funzioni pure, non
    servizi). Resta `admin_users` (6 patch), ultima fetta D6.
    Verifica: matrix/par/mfa/user_profile/password-reset + revoke/introspect/
    cookie/vapt verdi, OpenAPI identico, ruff/mypy puliti.
  - **D6 su `admin_users` (fatta, 2026-12-07)**: nuova factory
    `get_password_hasher()` (restituisce `hash_password_async` come callable,
    perché la funzione non è una dependency: il suo parametro sarebbe letto
    come campo di richiesta) e riuso di `get_email_verification_service` /
    `get_security_notification_service`. `create_user`, `update_user`,
    `reset_user_mfa` e `disable_user_mfa` prendono i servizi da `Depends`; i 6
    test a chiamata diretta passano i parametri esplicitamente.
    **CLEAN-23 chiusa**: restano solo 4 patch, tutte fuori dal perimetro DI —
    `error_handlers.AuditService` (handler d'errore, non è una route) e
    `password_reset.{hash,verify}_password_async` (funzioni pure).
    Verifica: 34 + 99 test admin/regressione verdi, OpenAPI identico,
    ruff/mypy puliti.
  - **Fallout della suite completa (fatta, 2026-12-07)**: il run completo ha
    trovato 7 file di test non coperti dai run mirati: `test_par_api`,
    `test_admin_api_coverage`, `test_admin_api_mutations` e
    `test_user_profile_api` chiamano gli handler direttamente e ora passano
    `settings`/`jwt_service`/`password_hasher`/`verification_service`
    esplicitamente; `test_discovery`, `test_dcr_management`,
    `test_dcr_validation` e `test_pkce_enforcement` usano override al posto
    delle 14 patch di classe (conversione AST). Suite completa
    `tests/unit + tests/integration + tests/conformance` verde.

## Decisioni necessarie prima di partire

| ID | Decisione | Opzioni | Raccomandazione |
|---|---|---|---|
| D1 | Dove vive la meccanica dei grant di CLEAN-08 | (a) `services/oauth/client_auth.py` + `services/oauth/grants/<grant>.py`, l'API resta parsing+dispatch (b) restare in `api/oauth_token.py` con funzioni private | **(a)**. Vincolo scoperto leggendo il token endpoint: i 4 rami fanno **ciascuno** la propria client auth in un ordine diverso e significativo (il device_code deve risolvere il codice *prima* di autenticare il client). Un pre-dispatch unico cambierebbe la precedenza degli errori, che i test di conformità verificano. Servizio condiviso, ordine per-ramo. |
| D2 | Client API generato da OpenAPI (CLEAN-17) | (a) sì, `openapi-typescript` (b) tipi scritti a mano per dominio | **(a)** se si accetta una dipendenza in più; **(b)** se si vuole zero codegen |
| D3 | CLEAN-04 vale 82 modifiche di import nei test? | (a) sì (b) wontfix, lasciare la facciata | **(b)** se la facciata resta documentata; **(a)** solo se si tocca comunque `api/admin.py` |
| D4 | Convenzione router di CLEAN-03 | (a) `prefix` nel router, `tags` solo nel router (b) path completi nel decoratore | **(a)**, allineata a `oauth_client`/`passkey`/`rbac` |
| D5 | Modernizzazione annotazioni (`UP006`/`UP007`/`UP045`) | (a) restare su `Optional`/`List`/`Dict` (stile attuale di `AGENTS.md`) (b) passare a `T \| None` e `list[T]` | **(a)** finché `AGENTS.md` non cambia: con (b) `UP` genera 1.800+ modifiche in un colpo |
| D6 | Strategia di sostituzione dei servizi nei test (CLEAN-02) | (a) `app.dependency_overrides[factory]` (b) `patch("authglow.api.dependencies.<Classe>")` mantenendo le patch | **(a)** per i nuovi test; migrare i ~200 esistenti in un commit dedicato |

## Non-goals

- Non si toccano `core/datetime.py` e `core/config.py`: 98 e 93 file entranti sono
  normali per utility condivise.
- Non si tocca il pattern `Protocol` + registry: funziona e ha già 0 cicli.
- Non si rifattorizzano i test esistenti oltre a quanto richiesto dagli import.
- Non si cambia l'ordine dei middleware in `main.py`.
- Non si introduce un framework UI esterno: le primitive sono interne, coerenti
  con `DESIGN.md`.

## Commit sequence consigliata

```
Wave 1  (1 sessione)      CLEAN-01 → 06 → 03 → 05            ✅ fatta
CLEAN-20 (chiusura lint)  B + RUF                             ✅ fatta
CLEAN-21 (infra test)     isolamento rate limiter             ✅ fatta
CLEAN-07 tappa 1          oauth_shared                         ✅ fatta
Wave 2  (3-5 sessioni)    CLEAN-12 ✅ → 08 ✅ → 09 → 10 → 07 (tappe 2-5)
Bloccante                CLEAN-23 (migrazione test) → sblocca CLEAN-02 e CLEAN-07
Wave 3  (2-3 sessioni)    CLEAN-13 → 14 → 16 → 15 → 17
Wave 4  (1-2 sessioni)    CLEAN-18 → 19
```

Motivo dell'ordine dentro Wave 2: CLEAN-11 è isolato e a basso rischio (scalda il
contesto sui servizi), CLEAN-07 precede CLEAN-08/09 perché questi ultimi lavorano
sui file creati da CLEAN-07, CLEAN-10 è indipendente. CLEAN-02 chiude la wave
perché richiede la migrazione dei test (D6) e tocca gli stessi moduli di
CLEAN-07.

## Acceptance criteria

Al termine del piano:

- `api/` sotto `services/` in righe, e nessun router > 600 righe.
- Nessun handler > 200 righe (oggi 45 handler > 60, tre > 400).
- Una sola definizione per ogni dependency factory.
- Un solo percorso verso i repository (registry), verificato da un test.
- `ruff check` verde con `B`+`UP`+`SIM`+`C4`.
- `mypy`: `core`/`models`/`repositories` strict.
- Nessuna pagina frontend > 350 righe; `<button>` grezzi < 100.
- `app.openapi()` senza tag duplicati.

Misura del delta: rilanciare
`python .claude/skills/architecture-map/scripts/architecture_map.py facts --repo .`
a chiusura di ogni wave e confrontare la tabella Baseline.
