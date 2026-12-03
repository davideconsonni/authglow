# Architecture Map — AuthGlow

> Generato 2026-11-15 · `git 6088dd0` · CodeGraph schema 11
> 704 file · 14.490 nodi · 36.674 archi · copertura 698/700 file di codice (99,7%)
> Fatti: `architecture_map.py` (base: sql) · Narrazione: modello (base: inferita)
> Modifiche manuali: vanno dentro `<!-- manual:start --> ... <!-- manual:end -->`

<!-- manual:start -->
<!-- Spazio riservato a note scritte a mano che devono sopravvivere alla rigenerazione. -->
<!-- manual:end -->

## 1. In 60 secondi *(inferito)*

AuthGlow è un **CIAM self-hostable**: un Authorization Server OAuth2/OIDC completo
(authorization code + PKCE, PAR, device grant, DPoP, introspezione, revoca,
registrazione dinamica client, federation verso IdP esterni) con un **identity
management** integrato (utenti, RBAC, MFA TOTP, passkey WebAuthn, API key,
sessioni, consenso, webhook) e una **SPA amministrativa** che parla con lo stesso
processo. Il deployment di riferimento è un **singolo container**: FastAPI serve
le API su `/api` e `/oauth2`, i documenti `.well-known`, e la build statica della
SPA con fallback client-side (`backend/main.py:343`). Non esiste un database:
la persistenza è **file-based su fsspec**, cioé un albero di documenti JSON su
filesystem locale, S3, GCS o Azure Blob, mediato da 36 Protocol e 33
implementazioni `File*`.

Chi lo chiama: browser degli utenti finali, operatori/admin tramite la dashboard,
client OAuth2 di terze parti sugli endpoint di protocollo, e `checktool` — un
verificatore black-box separato che esercita un'istanza viva via HTTP.

```mermaid
flowchart LR
    USER["Utente finale (browser)"]
    OPS["Operatore / admin"]
    SPA["SPA React 19<br/>frontend/src"]
    API["FastAPI<br/>backend/main.py"]
    SVC["Servizi di dominio<br/>authglow/services"]
    REPO["Repository<br/>authglow/repositories"]
    STORE[("fsspec store<br/>file / s3 / gcs / abfs")]
    EXT["IdP esterni, email, SMS, webhook"]
    CHK["checktool<br/>verifica black-box"]

    USER --> SPA
    OPS --> SPA
    SPA --> API
    API --> SVC
    SVC --> REPO
    REPO --> STORE
    SVC --> EXT
    CHK --> API
```

## 2. Container e componenti *(computato + inferito)*

Quattro contenitori logici in due processi: la SPA viene compilata e servita
**dallo stesso FastAPI** (`frontend_dist_dir`), quindi in produzione c'è un solo
processo. L'unica cosa che rompe questa simmetria è `checktool/`, distribuzione
Python autonoma con proprio `pyproject.toml`.

```mermaid
flowchart TB
    subgraph TRANSPORT["Trasporto"]
        MW["7 middleware<br/>request_id, csrf, https, body_size, headers, cors, rate limit"]
        ROUTERS["23 router FastAPI<br/>authglow/api"]
    end

    subgraph DOMAIN["Dominio"]
        SVC["40+ servizi<br/>authglow/services"]
        POLICY["Claim policy, RBAC,<br/>ACR, DPoP, PKCE"]
    end

    subgraph PERSIST["Persistenza"]
        PROTO["36 Protocol<br/>repositories/protocols.py"]
        FILEREPO["BaseFileRepository<br/>33 implementazioni File*"]
        STORE[("fsspec: file / s3 / gcs / abfs")]
    end

    subgraph UI["Frontend"]
        APP["App.tsx<br/>ProtectedRoute, GuestRoute, SetupGuard"]
        PAGES["37 pagine, 75 componenti"]
        STORES["Zustand + TanStack Query"]
    end

    APP --> PAGES
    PAGES --> STORES
    STORES -->|"fetch /api e /oauth2"| MW
    MW --> ROUTERS
    ROUTERS --> SVC
    SVC --> POLICY
    SVC --> PROTO
    PROTO --> FILEREPO
    FILEREPO --> STORE
```

**Ordine di avvio** (`backend/main.py:109-225`, uno solo dei quattro entry point
con rilevanza architetturale):

1. `lifespan` allarga il `ThreadPoolExecutor` di default a `min(32, cpu*4)` prima
   di qualunque `asyncio.to_thread` — le decifrature PII sull'endpoint token non
   devono accodarsi.
2. `token_blacklist().startup_hydrate()` + task di pulizia periodica su disco.
3. `RateLimitConfigService` e `SettingsOverrideService`: la configurazione
   amministrativa persistita viene **riapplicata prima di servire richieste**,
   poi un refresher (`_admin_config_refresher`, `main.py:67`) la riconverge su
   ogni replica ogni `admin_config_refresh_seconds`.
4. `RBACService.initialize_defaults()` — **deve precedere** la creazione di
   qualunque utente, perché il ruolo "Authglow Administrator" deve esistere.
5. `ensure_first_party_client()` crea il client OAuth2 della dashboard.
6. Solo se `demo_mode`: seed dell'utente demo e password in chiaro su
   `app.state.demo_password`, esposta da `GET /api/meta` (sandbox intenzionale).

L'ordine è un contratto implicito: i punti 4→5→6 dipendono l'uno dall'altro ma
sono espressi come chiamate sequenziali in un'unica funzione, non come passi
dichiarati.

**Catena middleware effettiva** (dal più esterno, `main.py:245-275`):
`RequestID` → `CORS` → `CSRF` → `HTTPS enforcement` → `MaxBodySize` →
`SecurityHeaders` → `SlowAPI` → `ProxyHeaders`. L'ordine non è arbitrario:
`RequestID` è outermost perché il contextvar deve esistere prima di ogni log;
`CORS` sta **fuori** dal gate CSRF perché altrimenti i 403 e i 429 arriverebbero
al browser senza header CORS e verrebbero mascherati come errori di rete.

## 3. Livelli e responsabilità *(computato)*

| Livello | File | Simboli | Responsabilità | Ci sta | Non ci sta |
|---|---|---|---|---|---|
| `backend/authglow/services` | 57 | 1158 | Logica di dominio, coordinamento cross-entity via `named_lock()` | Orchestrazione, transizioni di stato, audit | Query HTTP, serializzazione di risposta |
| `frontend/src/components` | 75 | 1094 | UI riusabile (`ui/`, `shared/`, `admin/`, `auth/`) | Presentazione, composizione | Fetch diretti (passa da `hooks/`) |
| `frontend/src/pages` | 37 | 1068 | Componenti di rotta | Composizione di pagina, orchestrazione locale | Stato globale |
| `backend/authglow/api` | 26 | 938 | Contratto HTTP: validazione, DI, mappatura errori | Parsing, dependency, status code | Regole di business |
| `backend/authglow/repositories` | 41 | 934 | Persistenza: Protocol + implementazioni | Serializzazione, I/O atomico | Regole di dominio |
| `backend/authglow/models` | 29 | 439 | Pydantic: request/response/dominio | Schemi, validazione, tipi | Comportamento |
| `backend/authglow/core` | 17 | 311 | Config, crypto, cache, rate limit, executor, I/O async | Primitive trasversali | Conoscenza del dominio |
| `checktool/checktool` + `groups` | 36 | 393 | Verificatore E2E black-box | Scenari, client HTTP, report | Runtime dell'app |
| `frontend/src/stores` | 3 | 114 | Stato client (Zustand) | Stato di sessione/UI | Cache server |
| `frontend/src/lib` | 9 | 95 | `api.ts`, `constants.ts`, `utils.ts` | Trasporto e costanti | Logica di pagina |
| `backend/authglow/middleware` | 7 | 67 | Pre/post processing della richiesta | Header, limiti, correlazione | Business logic |
| `backend/scripts` | 7 | 102 | Tooling (test affetti, migrazioni dati) | Operatività | Codice di produzione |

## 4. Flussi critici *(catena computata + cornice inferita)*

### 4.1 Login e autorizzazione OAuth2 (authorization code + PKCE)

Entry: `POST /api/oauth2/authorize` → `authorize_post`
(`backend/authglow/api/auth.py:764`, 13 route in un file di 2.971 righe).

Il punto non ovvio: **il login non è un endpoint separato**. La SPA invia
`email` + `password` allo stesso endpoint che emette il codice di
autorizzazione, e il server decide se serve MFA, consenso o redirect
immediato. È una scelta che accorcia il flusso ma accoppia autenticazione
primaria e protocollo OAuth2 nello stesso handler.

```mermaid
sequenceDiagram
    autonumber
    participant B as Browser SPA
    participant A as api auth.py authorize_post
    participant O as OAuth2Service
    participant S as SessionService
    participant C as OAuth2ConsentService
    participant P as PushedAuthorization
    participant H as LoginHistoryService
    participant J as JWTService

    B->>A: POST /api/oauth2/authorize (email, password, client_id, PKCE)
    A->>A: _validate_state e _first_party_oauth_client
    A->>P: consume_request se arriva un request_uri
    A->>A: verifica password e stato utente
    A->>H: record_login
    A->>C: check_consent
    alt MFA attivo
        A->>S: create_mfa_session
        A-->>B: redirect verso la pagina MFA
    else consenso mancante
        A->>S: create_consent_session
        A-->>B: redirect verso la pagina di consenso
    else gia autorizzato
        A->>O: create_authorization_code
        A-->>B: 302 redirect_uri con code, state e iss
    end
```

Catena verificata: `authorize_post` → `_validate_state`, `_first_party_oauth_client`,
`_suspension_detail`, `_oauth_error_redirect`, `_build_oauth_redirect`
(`auth.py`), → `consume_request` (`services/par.py`), `record_login`
(`services/login_history.py`), `check_consent` (`services/oauth_consent.py`),
`create_mfa_session` / `create_consent_session` (`services/session.py`),
`create_authorization_code`, `process_scopes`, `verify_redirect_uri`
(`services/oauth2.py`), `decode_token` / `decode_id_token` (`services/jwt.py`).

### 4.2 Scambio del codice: `POST /oauth2/token`

Entry: `token_endpoint` (`backend/authglow/api/auth.py:1395`). Il `flow --depth 3`
restituisce **101 nodi su 30 file**: è il flusso più profondo del sistema e
contiene tutta la superficie di sicurezza del prodotto.

```mermaid
sequenceDiagram
    autonumber
    participant C as Client OAuth2
    participant T as api auth.py token_endpoint
    participant O as OAuth2Service
    participant D as ClaimPolicyService
    participant J as JWTService
    participant R as RefreshTokenService
    participant AU as AuditService

    C->>T: grant_type=authorization_code con code e code_verifier
    T->>T: _extract_basic_auth e _authenticate_client_at_token_endpoint
    T->>O: verify_client, verify_grant_type, process_scopes
    T->>T: verify_dpop_proof se il token e DPoP bound
    T->>O: get_authorization_code e mark_code_as_used
    T->>D: build_claims, RBAC e resolver custom
    T->>J: create_access_token e create_id_token
    T->>R: create_refresh_token con famiglia e rotazione
    T->>AU: log_event TokenIssuedMetadata
    T-->>C: access_token, id_token, refresh_token
```

Punti di attacco reali, tutti verificati nel grafo: autenticazione client in tre
varianti (Basic, `client_secret_post`, JWT assertion via
`services/client_jwt_auth.py`), DPoP (`services/dpop.py`), claim policy
(`services/claim_policy.py`), emissione JWT (`services/jwt.py`), rotazione e
revoca di famiglia (`services/refresh_token.py`), revoca in blacklist
(`services/auth/token_blacklist.py`), audit con masking PII
(`services/audit.py`), e cookie di sessione (`_set_auth_cookies`).

### 4.3 Routing protetto nel frontend

`ProtectedRoute` (`frontend/src/App.tsx:92`) non si fida dello stato persistito:
dopo l'idratazione di Zustand fa **sempre** un roundtrip `/api/users/me` e
considera la risposta come verità. In parallelo ascolta tre segnali di
scadenza (evento `auth:session-expired`, `BroadcastChannel('authglow-auth')`,
eventi `storage`) più `focus`/`visibilitychange` come revalidation. Il costo è un
roundtrip per mount; il beneficio è che una sessione scaduta non produce un
flash di contenuto protetto.

```mermaid
flowchart LR
    NAV["Navigazione"] --> SG["SetupGuard<br/>GET /api/setup/check"]
    SG --> HYD{"Store idratato?"}
    HYD -->|"no"| LOAD["LoadingState"]
    HYD -->|"si"| PROBE["fetchCurrentUser<br/>GET /api/users/me"]
    PROBE -->|"200"| SHELL["AppShell e pagina"]
    PROBE -->|"401"| LOGIN["redirect /auth/login"]
```

## 5. Dati e contratti *(inferito)*

Il grafo **non contiene relazioni fra entità**: le classi Pydantic non portano
chiavi esterne. Lo schema sotto è inferito dai campi (`user_id`, `client_id`,
`family_id`, `role_id`) e dai servizi che li usano; non è un vincolo applicato
dal codice.

```mermaid
erDiagram
    USER ||--o{ REFRESH_TOKEN : "possiede"
    USER ||--o{ SESSION : "apre"
    USER ||--o{ API_KEY : "emette"
    USER ||--o{ OAUTH2_CONSENT : "concede"
    USER ||--o{ USER_ROLE : "ha"
    ROLE ||--o{ USER_ROLE : "assegna"
    OAUTH2_CLIENT ||--o{ AUTHORIZATION_CODE : "emette"
    OAUTH2_CLIENT ||--o{ OAUTH2_CONSENT : "richiede"
    OAUTH2_CLIENT ||--o{ CLAIM_POLICY : "configura"
    REFRESH_TOKEN ||--o{ REFRESH_TOKEN : "famiglia ruotata"
    USER ||--o{ FEDERATED_IDENTITY : "collega"
```

| Concetto | Tipo | Posizione | Note |
|---|---|---|---|
| `User` | entità di dominio | `backend/authglow/models/user.py:14` | 87 file chiamanti: è il tipo più diffuso del backend |
| `OAuth2Client` | entità di dominio | `backend/authglow/models/oauth_client.py` | 33 file chiamanti; secret, redirect URI, grant ammessi, chiavi JWT |
| `RefreshToken` | record persistito | `backend/authglow/models/refresh_token.py:12` | rotazione con revoca dell'intera famiglia |
| `Token` / `TokenData` | DTO di risposta | `backend/authglow/models/token.py:12` | contratto pubblico dell'endpoint token |
| `ClaimRule` / `ClaimPolicy` | politica | `backend/authglow/models/claim_policy.py:222` | claim namespaced OIDC §5.1.2 + resolver registrabili |
| `LoginHistoryEntry` | record di audit | `backend/authglow/services/login_history.py` | mascherato in uscita (`to_masked_dict`) |
| `AuditLogEntry` | record write-only | `backend/authglow/models/admin.py:142` | schema validato per tipo di evento (`audit_metadata.py:631`) |

**Topologia di storage.** Interfaccia: `backend/authglow/repositories/protocols.py`
(1.329 righe, 85 file chiamanti). Implementazione base:
`backend/authglow/repositories/file/base.py:72` (`BaseFileRepository`), 33
sottoclassi. Selezione: `Settings.storage_backend` per il filesystem fsspec
(`file`, `s3`, `gcs`, `abfs`) e `Settings.repository_backend` per il repository —
ma quest'ultimo è tipizzato `Literal["file"]` (`core/config.py:264`) e nel
registry `_FILE_BACKEND` (`repositories/dependencies.py:150`) esiste un solo
backend registrato. Migrazioni: non ce ne sono; ci sono però bootstrap
idempotenti (keyring RSA cifrato, ruoli di default, client first-party, utente
demo).

Nessuna cache di lettura centralizzata: `Settings.cache_backend` vale `memory`
o `redis`, e la coerenza fra repliche è ottenuta per **polling su file**
(keyring ogni `jwt_keyring_refresh_seconds=60`, configurazione admin ogni
`admin_config_refresh_seconds`).

## 6. Superficie API *(computato)*

**190 route HTTP**, **2 route non-HTTP**, 29 route definite dai test escluse.

| Prefisso | Route | Area |
|---|---|---|
| `/api/admin` | 70 | Amministrazione: utenti, sessioni, consensi, key, reset, audit, settings, rate limit, webhook |
| `/api/rbac` | 13 | Ruoli, permessi, assegnazioni |
| `/api/oauth-clients` | 11 | CRUD client OAuth2 dalla dashboard |
| `/api/oauth2` | 10 | Endpoint usati dalla SPA per il flusso di autorizzazione e device |
| `/api/profile` | 10 | Profilo, preferenze, cambio email |
| `/api/keys` | 9 | JWK / keyring |
| `/api/federation` | 9 | IdP esterni e login federato |
| `/api/mfa` | 9 | TOTP, backup code, trusted device |
| `/api/passkey` | 6 | WebAuthn |
| `/api/auth` | 5 | Refresh, logout, `/me`, token personale |
| `/oauth2/register` | 4 | Dynamic Client Registration |
| `/api/users`, `/api/tokens` | 3 + 3 | Utenti, blacklist token |
| `/oauth2/*` (token, par, revoke, introspect, userinfo, jwks, logout, consent, device) | 14 | Contratto di protocollo |
| `.well-known/openid-configuration`, `.well-known/jwks.json` | 2 | Discovery OIDC |

Metodi: `POST` 86, `GET` 72, `DELETE` 18, `PUT` 7, `PATCH` 7.

Due letture che contano: **il 37% della superficie (70/190) è amministrativa**, e
le route sono distribuite in modo molto disomogeneo — `api/admin.py` ne dichiara
39 da solo, `api/auth.py` 13, `api/api_key.py` 13, `api/rbac.py` 13. Il prefisso
`/api/admin` non coincide con un file: è sparso su `admin.py`,
`admin_settings.py`, `api_key.py`, `rbac.py`, `claim_policy.py`.

## 7. Concern trasversali *(inferito, localizzato per comando)*

| Concern | Implementazione | Hook point | Evidenza |
|---|---|---|---|
| Autenticazione | JWT firmato RSA + `token_blacklist`, cookie `HttpOnly` | `services/jwt.py:541` `create_id_token`, `services/jwt.py:328` `create_access_token` | `flow token_endpoint` |
| Autorizzazione | RBAC a permessi con `require_permission(...)` come dependency | `core/permissions.py:158` `require_permission` → `core/permissions.py:48` `PermissionChecker`; dati in `services/rbac.py:36` | `flow require_permission` |
| Configurazione | `pydantic-settings` `Settings` singleton `lru_cache`d, con override runtime persistito | `core/config.py:193` `Settings`, `core/config.py:885` `get_settings`; override in `services/settings_override.py` + `services/rate_limit_config.py` | 74 file usano `Settings`, 78 `get_settings` |
| Logging e audit | `structlog` JSON namespace `authglow.audit`, write-only, schemi per evento, masking PII | `services/audit.py:160` `log_event`; `core/pii.py:64` `mask_ip`; correlazione in `middleware/request_id.py` (outermost) | 28 file chiamano l'audit |
| Error mapping | Due handler registrati all'avvio: envelope OAuth2 (`{"error", "error_description"}`) e handler globale | `api/oauth_errors.py:46` `OAuth2Error` + `register_oauth2_error_handler` (`main.py:242`) | `main.py:239-243` |
| Rate limiting | SlowAPI con config persistita e override per rotta | `core/rate_limit.py` `limiter`, `SlowAPIMiddleware` (`main.py:247`), `services/rate_limit_config.py:bind_app` | `main.py:150-152` |
| I/O bloccante | `asyncio.to_thread` per fsspec/PII, pool CPU separato per bcrypt | `core/executors.py:48` `run_cpu_bound`, `core/executors.py:37` `bcrypt_executor`; `main.py:117` executor di default | catena di `token_endpoint` |
| Concorrenza applicativa | `named_lock()` per coordinare operazioni cross-entity | `core/concurrency.py` (30 file chiamanti) | `services/federation_provider.py:77`, `services/refresh_token.py` |

## 8. Lettura dell'architetto *(ranking computato + giudizio inferito)*

### Accoppiamento

Il ranking qui sotto è per **file chiamanti distinti**, test esclusi. Le utility
condivise dominano, ed è normale — vanno lette come "quanto costa cambiare",
non come "quanto è rischioso".

| Simbolo / file | File chiamanti | Lettura |
|---|---|---|
| `utcnow` (`core/datetime.py`) | 121 | Accettabile: una sola funzione, semantica banale. Il costo è che non esiste un tipo "datetime UTC" che il type checker possa far rispettare |
| `User` (`models/user.py`) | 87 | Accettabile ma pesante: il modello di dominio è anche il DTO di risposta. Un campo obbligatorio nuovo tocca 87 file |
| `get_settings` (`core/config.py`) | 78 | Accettabile, con un caveat operativo: essendo `lru_cache`d, i test devono iniettare `settings=` nei costruttori, altrimenti lo stato contamina i worker |
| `Settings` (`core/config.py`) | 74 | **Da sorvegliare**: 887 righe di configurazione con default che cambiano il comportamento di sicurezza (PKCE, demo mode, CORS, cookie, TTL) |
| `api` (`frontend/src/lib/api.ts`) | 77 | Accettabile: è il punto unico del trasporto, per scelta |
| `hash_password` (`services/password.py`) | 46 | Sano: confine unico per bcrypt, off-load su pool dedicato |
| `ROUTES` (`frontend/src/lib/constants.ts`) | 38 | Accettabile: le rotte client sono tipizzate in un solo posto |
| `OAuth2Client` (`models/oauth_client.py`) | 33 | Sano: entità centrale del prodotto, 48 archi totali |
| `_path` (`repositories/file/base.py`) | 38 | Sano: la mappatura entità→percorso è isolata nella base class |

### Cicli di import

**Nessuno** fra i file del repository. Su 704 file e 36.674 archi è un risultato
che indica disciplina nel dependency direction (`api → services → repositories →
core`), non fortuna.

### File orfani

Solo **8 file**, tutti classificati come test: nessun file di produzione senza
arco entrante statico. Tradotto: non ci sono moduli raggiunti solo per import
dinamico o dimenticati, con l'eccezione nota delle scritture dinamiche
(`_file_factory` carica i repository per nome, quindi il grafo li vede come
chiamati dal registry, non dai singoli consumatori).

### Rischi, in ordine

| # | Rischio | Impatto | Evidenza | Mitigazione |
|---|---|---|---|---|
| 1 | `api/auth.py` è un file-enciclopedia: login, autorizzazione, token, MFA, refresh, logout, invito utenti, `/me` | Alto | 2.971 righe, 13 route, 101 nodi nel flusso token, 30 file coinvolti | Estrarre almeno `token_endpoint` (auth.py:1395-2256) in `api/token.py` e il login in `api/login.py`; il resto dei router dimostra che la dimensione per modulo è già ~10 route |
| 2 | `api/admin.py` concentra 39 delle 70 route amministrative | Medio-alto | 2.073 righe; `/api/admin` è il 37% della superficie totale | Spezzare per risorsa (`admin_users.py`, `admin_sessions.py`, `admin_consents.py`): oggi convivono 5 domini diversi |
| 3 | Il "pluggable repository backend" documentato non è attivo | Medio | `Settings.repository_backend: Literal["file"]` (`core/config.py:264`), un solo backend in `_REGISTRY` (`repositories/dependencies.py:150`) | Non introdurre un secondo backend senza prima rendere generica la selezione; il costo di adderlo oggi ricade su 33 classi + 36 Protocol |
| 4 | `repository_backend` e `storage_backend` sono due assi ortogonali con nomi simili | Medio | `core/config.py:262-270` (il commento stesso deve spiegare la differenza) | Documentarlo in `.env.example`; considerare un nome distintivo per lo storage fsspec |
| 5 | Pagine admin molto grandi: una singola pagina da 1.753 righe | Medio | `frontend/src/pages/admin/AdminOAuthClientsPage.tsx` 1.753, `AdminUsersPage.tsx` 1.382, `AdminApiKeysPage.tsx` 894 | Estrarre le tab in componenti (`TokenClaimsTab`/`ApiKeyClaimsTab` mostrano già la direzione giusta) |
| 6 | Startup stateful e ordinato: RBAC → client first-party → demo | Medio | `main.py:164-209`; il commento dichiara la dipendenza | Nessun test di integrazione può coprire l'ordine senza avviare l'app: esplicitare i passi come lista dichiarativa testabile |
| 7 | Coerenza multi-replica affidata a polling su file (keyring 60 s, config admin N s) | Basso-medio | `core/config.py:220`, `main.py:77` | Accettabile per il target self-hosted; da dichiarare nei limiti di deployment (una rotazione chiave non è istantanea su tutte le repliche) |

### Divergenze con la documentazione esistente

| Documento | Afferma | Il codice dice | Verdetto |
|---|---|---|---|
| `ARCHITECTURE.md` (principi §1) | «Storage backends are selected via `Settings.repository_backend`» | Il setting esiste ma accetta solo `"file"`; i backend multipli (`s3`/`gcs`/`abfs`) riguardano `storage_backend`, cioé fsspec | Il principio vale per `storage_backend`; per `repository_backend` è **aspirazionale**. Da allineare |
| `ARCHITECTURE.md` (directory map) | `api/` = «FastAPI routers (HTTP layer)» | Vero, ma `api/auth.py` contiene anche il login e la verifica MFA, cioé orchestrazione di dominio | Non falso, incompleto: il layer HTTP qui è più grasso del previsto |
| `AGENTS.md` | Comandi di test per singolo file e `affected_tests.py` | Coerente: 204 file di test backend, 92 frontend, 12 E2E | Allineato |

## 9. Dove va il codice nuovo *(inferito)*

| Se stai aggiungendo… | Va in | Pattern da seguire | Da non fare |
|---|---|---|---|
| Un endpoint REST | `backend/authglow/api/<dominio>.py` + `app.include_router()` in `backend/main.py:277-299` | Router con `@limiter.limit(...)`, dependency per auth, `HTTPException`/`OAuth2Error` | Non aggiungere route a `api/auth.py` o `api/admin.py`: sono già oltre le 2.000 righe |
| Un endpoint di protocollo OAuth2/OIDC | `backend/authglow/api/oidc.py`, `par.py`, `oauth2_advanced.py` | Envelope di errore RFC 6749 §5.2, `iss` in ogni risposta di autorizzazione | Non rispondere con `{"detail": ...}` |
| Una regola di business | `backend/authglow/services/<dominio>.py`, una classe per file | `named_lock()` per operazioni cross-entity, audit via `log_event`, `utcnow()` da `core/datetime` | Non mettere logica nei router né nei repository |
| Una nuova entità persistita | `models/<entità>.py` + Protocol in `repositories/protocols.py` + `repositories/file/<entità>.py` + una riga in `_FILE_BACKEND` + factory `get_<entità>_repository()` | Ereditare `BaseFileRepository`, I/O JSON atomico | Non usare `os.makedirs`/`open()` diretti: bypassano fsspec e rompono S3/GCS |
| Un nuovo backend di storage | `core/config.py` (`storage_backend` + `get_storage_options`) e, se serve, `repositories/file/base.py` | Opzioni fsspec in `Settings.get_storage_options()` | Non confonderlo con `repository_backend` |
| Una pagina | `frontend/src/pages/<Nome>.tsx` + route in `App.tsx` + path in `lib/constants.ts` | `ProtectedRoute`/`GuestRoute`/`SetupGuard`, `React.lazy` per l'admin | Non mettere fetch nel componente: `hooks/use*.ts` + `useApiQuery` |
| Un nuovo permesso RBAC | `backend/authglow/models/rbac.py` (vocabolario) + `services/rbac.py` | `require_permission("<nuovo>")` come dependency | Non hardcodare il nome del ruolo admin: usare `ADMIN_ROLE_NAME` |
| Un claim custom | `services/claim_policy.py` | `register_claim_resolver("<nome>", async_fn)` + regola in `models/claim_policy.py` | Non inventare claim non namespaced fuori dallo standard (OIDC §5.1.2) |
| Un provider email/SMS | `services/email/<nome>.py` / `services/phone/<nome>.py` + `factory.py` | Subclass di `EmailProvider` / `PhoneVerificationProvider` | Non chiamare SDK direttamente dai servizi |
| Un job periodico | `lifespan` in `backend/main.py` | `asyncio.create_task`, cancel su shutdown, errori loggati e ingoiati | Non bloccare lo startup con lavoro non essenziale |
| Un test | `backend/tests/unit/test_<modulo>.py`, `backend/tests/integration/test_<flusso>.py`, `frontend/src/**/*.test.tsx` | `./scripts/affected_tests.py --run` dal backend | Non lanciare l'intera suite durante lo sviluppo |

## 10. Indice di navigazione *(inferito)*

| Mi serve… | Vai a |
|---|---|
| Capire l'ordine di avvio e i middleware | `backend/main.py:109-299` |
| Il contratto OAuth2/OIDC completo | `backend/authglow/api/auth.py`, `oidc.py`, `par.py`, `oauth2_advanced.py` |
| Come si emette un token | `services/jwt.py`, `services/oauth2.py`, `services/refresh_token.py` |
| Come si decide un'autorizzazione | `core/permissions.py`, `services/rbac.py`, `docs/internals/architecture/rbac-authorization.md` |
| Come si compone un claim | `services/claim_policy.py`, `services/oidc_claims.py`, `docs/internals/architecture/claim-policy.md` |
| Come si persiste qualcosa | `repositories/protocols.py`, `repositories/file/base.py`, `repositories/dependencies.py`, `docs/internals/architecture/repository-pattern.md` |
| Come si configura l'app | `core/config.py` (`Settings`), `.env.example` |
| Come si fa audit | `services/audit.py`, `models/audit_metadata.py`, `docs/internals/guides/audit-logging.md` |
| Il flusso di autorizzazione lato UI | `frontend/src/App.tsx:92-176`, `pages/OAuthAuthorizePage.tsx` |
| Il client HTTP e gli errori lato UI | `frontend/src/lib/api.ts` |
| Verificare un'istanza viva | `checktool/README` implicito in `checktool/pyproject.toml`, entry `checktool/checktool/__main__.py` |

## 11. Incertezze *(obbligatorio)*

- **Copertura indice**: 698/700 file di codice (99,7%); 1 file risulta indicizzato
  ma non tracciato da git. L'indice è allineato a `HEAD` (6088dd0), nessuna
  staleness.
- **Route non-HTTP (2)**: l'estrattore le separa dal contratto REST ma non ne
  espone il nome in questo digest. Non vengono conteggiate nella tabella §6; non
  sono da interpretare come endpoint pubblici.
- **Relazioni fra entità**: lo schema ER del §5 è **inferito** dai campi e dai
  servizi, non da chiavi esterne. Nessun vincolo referenziale è applicato a
  runtime: un `refresh_token` può puntare a un utente cancellato.
- **Comportamento dinamico invisibile al grafo**: `_file_factory` risolve i
  repository per nome a runtime; `register_claim_resolver` registra resolver in
  un registry; i backend email/SMS sono scelti da `Settings`. Il grafo mostra la
  chiamata al factory, non l'implementazione effettivamente selezionata.
- **Configurazione effettiva**: `SettingsOverrideService` muta il singleton
  `Settings` all'avvio. I default letti staticamente non sono i valori in uso su
  un'istanza con override amministrativi persistiti.
- **`checktool/`**: pacchetto Python separato (proprio `pyproject.toml`, proprio
  `.venv`). I suoi 393 simboli sono contati nelle metriche globali ma non fanno
  parte del runtime servito da `backend/main.py`.
- **Stime di accoppiamento**: contano file chiamanti distinti su archi statici.
  Le chiamate attraverso dependency injection di FastAPI sono attribuite alla
  funzione factory, non ai consumatori finali.
