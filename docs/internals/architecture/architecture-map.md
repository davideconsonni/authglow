# Architecture Map — AuthGlow

> Generato 2026-12-07 · `git 8b229ce` · CodeGraph schema 11
> 780 file · 15.613 nodi · 39.574 archi · copertura 761/763 file di codice (99,7%)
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
SPA con fallback client-side (`backend/main.py:341`). Non esiste un database:
la persistenza è **file-based su fsspec**, cioè un albero di documenti JSON su
filesystem locale, S3, GCS o Azure Blob, mediato da 36 Protocol e 36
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
        MW["8 middleware<br/>request_id, cors, csrf, https, body_size, headers, rate limit, proxy"]
        ROUTERS["23 router montati<br/>authglow/api (43 moduli)"]
    end

    subgraph DOMAIN["Dominio"]
        SVC["68 servizi<br/>authglow/services"]
        POLICY["Claim policy, RBAC,<br/>ACR, DPoP, PKCE"]
    end

    subgraph PERSIST["Persistenza"]
        PROTO["36 Protocol<br/>repositories/protocols/"]
        FILEREPO["BaseFileRepository<br/>36 implementazioni File*"]
        STORE[("fsspec: file / s3 / gcs / abfs")]
    end

    subgraph UI["Frontend"]
        APP["App.tsx<br/>ProtectedRoute, GuestRoute, SetupGuard"]
        PAGES["71 pagine, 74 componenti"]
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

**Ordine di avvio** (`backend/main.py:110-198`, l'unico entry point backend con
rilevanza architetturale):

1. `lifespan` allarga il `ThreadPoolExecutor` di default a `min(32, cpu*4)` prima
   di qualunque `asyncio.to_thread` (`main.py:111-118`) — le decifrature PII
   sull'endpoint token non devono accodarsi.
2. `token_blacklist().startup_hydrate()` e task periodico di pulizia su disco
   (`main.py:120-132`).
3. `RateLimitConfigService` e `SettingsOverrideService` riapplicano la
   configurazione amministrativa persistita prima di servire richieste
   (`main.py:152-158`); un refresher la riconverge su ogni replica ogni
   `admin_config_refresh_seconds` (`_admin_config_refresher`, `main.py:182`).
4. `RBACService.initialize_defaults()` (`main.py:171`) — **deve precedere** la
   creazione di qualunque utente, perché il ruolo "Authglow Administrator" deve
   esistere.
5. `ensure_first_party_client()` crea il client OAuth2 della dashboard
   (`main.py:176`).
6. Solo se `demo_mode`: seed dell'utente demo e password in chiaro su
   `app.state.demo_password`, esposta da `GET /api/meta` (`main.py:195-198`).

L'ordine è un contratto implicito: i punti 4→5→6 dipendono l'uno dall'altro ma
sono espressi come chiamate sequenziali in un'unica funzione, non come passi
dichiarati.

**Catena middleware effettiva** (dal più esterno, `main.py:241-271`):
`RequestID` → `CORS` → `CSRF` → `HTTPS enforcement` → `MaxBodySize` →
`SecurityHeaders` → `SlowAPI` → `ProxyHeaders`. L'ordine non è arbitrario:
`RequestID` è outermost perché il contextvar deve esistere prima di ogni log;
`CORS` sta **fuori** dal gate CSRF perché altrimenti i 403 e i 429 arriverebbero
al browser senza header CORS e verrebbero mascherati come errori di rete.

## 3. Livelli e responsabilità *(computato)*

| Livello | File | Simboli | Responsabilità | Ci sta | Non ci sta |
|---|---|---|---|---|---|
| `frontend/src/pages` | 71 | 1427 | Componenti di rotta | Composizione di pagina, orchestrazione locale | Stato globale |
| `backend/authglow/services` | 68 | 1354 | Logica di dominio, coordinamento cross-entity via `named_lock()` | Orchestrazione, transizioni di stato, audit | Query HTTP, serializzazione di risposta |
| `backend/authglow/api` | 43 | 1236 | Contratto HTTP: validazione, DI, mappatura errori | Parsing, dependency, status code | Regole di business |
| `frontend/src/components` | 74 | 1016 | UI riusabile (`ui/`, `shared/`, `admin/`, `auth/`) | Presentazione, composizione | Fetch diretti (passa da `hooks/`) |
| `backend/authglow/repositories` | 47 | 971 | Persistenza: package Protocol + implementazioni `file/` | Serializzazione, I/O atomico | Regole di dominio |
| `backend/authglow/models` | 29 | 448 | Pydantic: request/response/dominio | Schemi, validazione, tipi | Comportamento |
| `backend/authglow/core` | 19 | 328 | Config, crypto, cache, rate limit, executor, I/O async | Primitive trasversali | Conoscenza del dominio |
| `checktool/checktool` + `groups` | 36 | 393 | Verificatore E2E black-box | Scenari, client HTTP, report | Runtime dell'app |
| `frontend/src/types` | 4 | 144 | Contratti di dominio condivisi scritti a mano | Tipi riusabili | Logica runtime |
| `frontend/src/stores` | 3 | 114 | Stato client (Zustand) | Stato di sessione/UI | Cache server |
| `backend/scripts` | 7 | 102 | Tooling (test affetti, migrazioni dati) | Operatività | Codice di produzione |
| `frontend/src/lib` | 10 | 97 | `api.ts`, `constants.ts`, `utils.ts`, `queryKeys.ts` | Trasporto e costanti | Logica di pagina |
| `backend/authglow/middleware` | 8 | 66 | Pre/post processing della richiesta | Header, limiti, correlazione | Business logic |
| `frontend/src/hooks` | 6 | 59 | Hook TanStack Query e di sessione | Fetch e cache server | Markup |

## 4. Flussi critici *(catena computata + cornice inferita)*

### 4.1 Login e autorizzazione OAuth2 (authorization code + PKCE)

Entry: `authorize_post` (`backend/authglow/api/oauth_authorize.py:60`), montato
su `POST /api/oauth2/authorize` da `api/auth.py`. Dopo il cleanup del 2026-12 il
file `api/auth.py` è un aggregatore di 84 righe; l'handler vive nel modulo
dedicato e delega a `prepare_authorize_request`
(`api/oauth_authorize_request.py:56`), `authenticate_authorize_request`
(`services/oauth/authorize_auth.py:290`) e `resolve_authorization`
(`services/oauth/authorize_flow.py:238`).

Il punto non ovvio: **il login non è un endpoint separato**. La SPA invia
`email` + `password` allo stesso endpoint che emette il codice di
autorizzazione, e il server decide se serve MFA, consenso o redirect immediato.
È una scelta che accorcia il flusso ma accoppia autenticazione primaria e
protocollo OAuth2 nello stesso handler.

```mermaid
sequenceDiagram
    autonumber
    participant B as Browser SPA
    participant A as api oauth_authorize
    participant R as oauth_authorize_request
    participant AU as oauth authorize_auth
    participant F as oauth authorize_flow
    participant O as OAuth2Service
    participant P as PushedAuthorization

    B->>A: POST /api/oauth2/authorize (email, password, client_id, PKCE)
    A->>R: prepare_authorize_request
    R->>P: resolve_pushed_request se arriva request_uri
    R-->>A: AuthorizeContext (state, PKCE, scope)
    A->>AU: authenticate_authorize_request
    alt MFA attivo
        AU-->>A: MfaRequired(session_token)
        A-->>B: 200 mfa_required
    else credenziali valide
        A->>F: resolve_authorization
        F->>O: has_client_consent, create_authorization_code
        A-->>B: 302 redirect_uri con code, state e iss
    end
```

Catena verificata: `authorize_post` → `prepare_authorize_request`
(`_validate_state`, `_first_party_oauth_client`, `_apply_id_token_hint`,
`_parse_prompts`, `_parse_claims`, `process_scopes`, `verify_redirect_uri`), →
`authenticate_authorize_request` (`authenticate_with_password`,
`ensure_can_authenticate`, `expire_stale_session`), → `resolve_authorization`
(`resolve_pushed_request`, `validate_pkce`, `has_client_consent`,
`build_authorization_result`, `create_authorization_code` in
`services/oauth2.py:123`).

### 4.2 Scambio del codice: `POST /oauth2/token`

Entry: `token_endpoint` (`backend/authglow/api/oauth_token.py:65`). Il grant è
delegato a `services/oauth/grants/` (`authorization_code.py`,
`client_credentials.py`, `refresh_token.py`, `device_code.py`); il flusso
contiene tutta la superficie di sicurezza del prodotto.

```mermaid
sequenceDiagram
    autonumber
    participant C as Client OAuth2
    participant T as api oauth_token
    participant G as oauth grants
    participant O as OAuth2Service
    participant D as ClaimPolicyService
    participant J as JWTService
    participant R as RefreshTokenService
    participant AU as AuditService

    C->>T: grant_type=authorization_code con code e code_verifier
    T->>T: _extract_basic_auth e client authentication
    T->>G: dispatch del grant
    G->>O: verify_client, verify_grant_type, process_scopes
    G->>O: get_authorization_code e mark_code_as_used
    G->>D: build_claims, RBAC e resolver custom
    G->>J: create_access_token e create_id_token
    G->>R: create_refresh_token con famiglia e rotazione
    G->>AU: log_event TokenIssuedMetadata
    T-->>C: access_token, id_token, refresh_token
```

Punti di attacco reali, tutti verificati nel grafo: autenticazione client in tre
varianti (`_extract_basic_auth` in `api/oauth_helpers.py:84`, `client_secret_post`,
JWT assertion via `services/client_jwt_auth.py`), DPoP
(`extract_dpop_proof`, `services/dpop.py:91`), claim policy
(`services/claim_policy.py`), emissione JWT (`services/jwt.py:341` e `:550`),
rotazione e revoca di famiglia (`services/refresh_token.py`), revoca in blacklist
(`services/auth/token_blacklist.py`), audit con masking PII
(`services/audit.py:161`), e cookie di sessione (`_set_auth_cookies` in
`api/oauth_helpers.py:53`).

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
| `User` | entità di dominio | `backend/authglow/models/user.py:15` | 101 file chiamanti: è il tipo più diffuso del backend |
| `OAuth2Client` | entità di dominio | `backend/authglow/models/oauth_client.py` | 38 file chiamanti; secret, redirect URI, grant ammessi, chiavi JWT |
| `RefreshToken` | record persistito | `backend/authglow/models/refresh_token.py:12` | rotazione con revoca dell'intera famiglia |
| `Token` / `TokenData` | DTO di risposta | `backend/authglow/models/token.py:13` e `:30` | contratto pubblico dell'endpoint token |
| `ClaimRule` / `ClientClaimPolicy` | politica | `backend/authglow/models/claim_policy.py:222` e `:318` | claim namespaced OIDC §5.1.2 + resolver registrabili |
| `LoginHistoryEntry` | record di audit | `backend/authglow/services/login_history.py` | mascherato in uscita (`to_masked_dict`) |
| `AuditLogEntry` | record write-only | `backend/authglow/models/admin.py:143` | schema validato per tipo di evento (`audit_metadata.py`) |

**Topologia di storage.** Interfaccia: package
`backend/authglow/repositories/protocols/` (8 moduli, 1.357 righe, 86 file
chiamanti). Implementazione base: `backend/authglow/repositories/file/base.py:71`
(`BaseFileRepository`), 36 sottoclassi. Selezione: `Settings.storage_backend` per
il filesystem fsspec (`file`, `s3`, `gcs`, `abfs`) e
`Settings.repository_backend` per il repository — ma quest'ultimo è tipizzato
`Literal["file"]` (`core/config.py:262`) e nel registry `_REGISTRY`
(`repositories/dependencies.py:77`) esiste un solo backend registrato.
Migrazioni: non ce ne sono; ci sono però bootstrap idempotenti (keyring RSA
cifrato, ruoli di default, client first-party, utente demo).

Nessuna cache di lettura centralizzata: `Settings.cache_backend` vale `memory`
o `redis`, e la coerenza fra repliche è ottenuta per **polling su file**
(keyring ogni `jwt_keyring_refresh_seconds=60`, configurazione admin ogni
`admin_config_refresh_seconds`).

## 6. Superficie API *(computato)*

**177 route HTTP**, **2 route non-HTTP**, 29 route definite dai test escluse.

| Prefisso | Route | Area |
|---|---|---|
| `/api/admin` | 70 | Amministrazione: utenti, sessioni, consensi, key, reset, audit, settings, rate limit, webhook |
| `/api/rbac` | 13 | Ruoli, permessi, assegnazioni |
| `/api/oauth-clients` | 11 | CRUD client OAuth2 dalla dashboard |
| `/api/profile` | 10 | Profilo, preferenze, cambio email |
| `/api/keys` | 9 | API key dell'utente |
| `/api/federation` | 9 | IdP esterni e login federato |
| `/api/mfa` | 9 | TOTP, backup code, trusted device |
| `/api/oauth2` | 8 | Endpoint usati dalla SPA per autorizzazione, consenso e device |
| `/api/passkey` | 6 | WebAuthn |
| `/oauth2/register` | 4 | Dynamic Client Registration |
| `/api/tokens` | 3 | Refresh token dell'utente |
| altri (`/oauth2/*`, `.well-known`, setup, demo, health) | 25 | Protocollo, discovery, bootstrap, SPA fallback |

Metodi: `POST` 78, `GET` 67, `DELETE` 18, `PATCH` 7, `PUT` 7.

Due letture che contano: **il 40% della superficie (70/177) è amministrativa**, e
la superficie admin è distribuita su più moduli — `admin_users.py` 25 route,
`webhooks.py` 8, `admin_settings.py` 6, `password_reset.py` 5, `federation.py` 5,
`admin_sessions.py` 5, `admin_keys.py` 4, `api_key.py` 4, `claim_policy.py` 4,
`admin_consents.py` 2, `admin_device.py` 2, `admin_stats.py` 1. `api/admin.py` è
un aggregatore, non un monolite.

## 7. Concern trasversali *(inferito, localizzato per comando)*

| Concern | Implementazione | Hook point | Evidenza |
|---|---|---|---|
| Autenticazione | JWT firmato RSA + `token_blacklist`, cookie `HttpOnly` | `services/jwt.py:341` `create_access_token`, `services/jwt.py:550` `create_id_token` | `flow token_endpoint` |
| Autorizzazione | RBAC a permessi con `require_permission(...)` come dependency | `core/permissions.py:158` `require_permission` → `core/permissions.py:48` `PermissionChecker`; dati in `services/rbac.py:36` | `flow require_permission` |
| Configurazione | `pydantic-settings` `Settings` singleton `lru_cache`d, con override runtime persistito | `core/config.py:190` `Settings`, `core/config.py:888` `get_settings`; override in `services/settings_override.py` + `services/rate_limit_config.py:180` | 88 file usano `Settings`, 75 `get_settings` |
| Logging e audit | `structlog` JSON namespace `authglow.audit`, write-only, schemi per evento, masking PII | `services/audit.py:161` `log_event`; `core/pii.py:64` `mask_ip`; correlazione in `middleware/request_id.py:79` (outermost) | 40 file dipendono da `services/audit.py` |
| Error mapping | Due handler registrati all'avvio: envelope OAuth2 (`{"error", "error_description"}`) e handler globale | `api/oauth_errors.py:48` `OAuth2Error` + `register_oauth2_error_handler` (`:92`) | `main.py:238-239` |
| Rate limiting | SlowAPI con config persistita e override per rotta | `core/rate_limit.py:10` `limiter`, `SlowAPIMiddleware` (`main.py:243`), `services/rate_limit_config.py:180` `bind_app` | `main.py:243` |
| I/O bloccante | `asyncio.to_thread` per fsspec/PII, pool CPU separato per bcrypt | `core/executors.py:48` `run_cpu_bound`, `core/executors.py:37` `bcrypt_executor`; `main.py:117` executor di default | catena di `token_endpoint` |
| Concorrenza applicativa | `named_lock()` per coordinare operazioni cross-entity | `core/concurrency.py:173` `named_lock` | 30 file chiamanti |
| Contratti di storage | 36 `typing.Protocol` in 8 moduli, 36 implementazioni `File*` | `repositories/protocols/__init__.py`, `repositories/file/base.py:71` | 86 file chiamanti del package |

## 8. Lettura dell'architetto *(ranking computato + giudizio inferito)*

### Accoppiamento

Il ranking qui sotto è per **file chiamanti distinti**, test esclusi. Le utility
condivise dominano, ed è normale — vanno lette come "quanto costa cambiare",
non come "quanto è rischioso".

| Simbolo / file | File chiamanti | Lettura |
|---|---|---|
| `utcnow` (`core/datetime.py`) | 122 | Accettabile: una sola funzione, semantica banale. Il costo è che non esiste un tipo "datetime UTC" che il type checker possa far rispettare |
| `User` (`models/user.py`) | 101 | Accettabile ma pesante: il modello di dominio è anche il DTO di risposta. Un campo obbligatorio nuovo tocca 101 file |
| `Settings` (`core/config.py`) | 88 | **Da sorvegliare**: ~700 righe di configurazione con default che cambiano il comportamento di sicurezza (PKCE, demo mode, CORS, cookie, TTL) |
| `api` (`frontend/src/lib/api.ts`) | 81 | Accettabile: è il punto unico del trasporto, per scelta |
| `get_settings` (`core/config.py`) | 75 | Accettabile, con un caveat operativo: essendo `lru_cache`d, i test devono iniettare `settings=` nei costruttori, altrimenti lo stato contamina i worker |
| `hash_password` (`services/password.py`) | 45 | Sano: confine unico per bcrypt, off-load su pool dedicato |
| `OAuth2Client` (`models/oauth_client.py`) | 38 | Sano: entità centrale del prodotto |
| `ROUTES` (`frontend/src/lib/constants.ts`) | 38 | Accettabile: le rotte client sono tipizzate in un solo posto |
| `_path` (`repositories/file/base.py`) | 38 | Sano: la mappatura entità→percorso è isolata nella base class |

### Cicli di import

**Nessuno** fra i file del repository. Su 780 file e 39.574 archi è un risultato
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
| 1 | La superficie amministrativa è il 40% delle route e vive in 12 moduli | Medio | 70/177 route sotto `/api/admin`; `admin_users.py` ne dichiara 25 da solo | Tenere i moduli per risorsa e rifiutare nuove route in `api/admin.py` (aggregatore) o in `api/auth.py` (aggregatore) |
| 2 | `User` è insieme modello di dominio e DTO di risposta | Medio | 101 file chiamanti, 245 archi | Estrarre un DTO di risposta prima di aggiungere campi obbligatori; i tipi frontend sono già separati in `frontend/src/types/` |
| 3 | `Settings` concentra ~700 righe e 88 file chiamanti, con default security-sensitive | Medio | `core/config.py:190-888`; 151 campi | Ogni nuovo flag va documentato in `.env.example` e coperto da un test di default sicuro |
| 4 | Il "pluggable repository backend" documentato non è attivo | Medio | `Settings.repository_backend: Literal["file"]` (`core/config.py:262`), un solo backend in `_REGISTRY` (`repositories/dependencies.py:77`) | Non introdurre un secondo backend senza prima rendere generica la selezione; il costo ricade su 36 classi + 36 Protocol |
| 5 | `repository_backend` e `storage_backend` sono due assi ortogonali con nomi simili | Basso-medio | `core/config.py:262-270` | Documentarlo in `.env.example`; considerare un nome distintivo per lo storage fsspec |
| 6 | Startup stateful e ordinato: RBAC → client first-party → demo | Basso-medio | `main.py:160-198` | Esplicitare i passi come lista dichiarativa testabile |
| 7 | Coerenza multi-replica affidata a polling su file (keyring 60 s, config admin N s) | Basso | `main.py:182`, `jwt_keyring_refresh_seconds` | Accettabile per il target self-hosted; da dichiarare nei limiti di deployment |

### Divergenze con la documentazione esistente

| Documento | Afferma | Il codice dice | Verdetto |
|---|---|---|---|
| `ARCHITECTURE.md` (principi §1) | «Storage backends are selected via `Settings.repository_backend`» | Il setting esiste ma accetta solo `"file"`; i backend multipli (`s3`/`gcs`/`abfs`) riguardano `storage_backend`, cioè fsspec | Il principio vale per `storage_backend`; per `repository_backend` è **aspirazionale**. Da allineare |
| `ARCHITECTURE.md` (directory map) | `api/` = «FastAPI routers (HTTP layer)» | Vero: dopo il cleanup del 2026-12 `api/auth.py` e `api/admin.py` sono aggregatori, e ogni dominio ha il proprio modulo | Allineato |
| `AGENTS.md` | Comandi di test per singolo file e `affected_tests.py` | Coerente: 207 file di test backend, 92 frontend, 12 E2E | Allineato |

## 9. Dove va il codice nuovo *(inferito)*

| Se stai aggiungendo… | Va in | Pattern da seguire | Da non fare |
|---|---|---|---|
| Un endpoint REST | `backend/authglow/api/<dominio>.py` + `app.include_router()` in `backend/main.py:275-297` | Router con `@limiter.limit(...)`, dependency per auth, `HTTPException`/`OAuth2Error` | Non aggiungere route a `api/auth.py` o `api/admin.py`: sono aggregatori |
| Un endpoint di protocollo OAuth2/OIDC | `api/oidc.py`, `par.py`, `oauth2_advanced.py`, `oauth_token.py`, `oauth_authorize.py` | Envelope di errore RFC 6749 §5.2, `iss` in ogni risposta di autorizzazione | Non rispondere con `{"detail": ...}` |
| Una regola di business | `backend/authglow/services/<dominio>.py`, una classe per file | `named_lock()` per operazioni cross-entity, audit via `log_event`, `utcnow()` da `core/datetime` | Non mettere logica nei router né nei repository |
| Una nuova entità persistita | `models/<entità>.py` + Protocol in `repositories/protocols/<area>.py` + `repositories/file/<entità>.py` + una riga nel registry `_REGISTRY` + factory `get_<entità>_repository()` | Ereditare `BaseFileRepository`, I/O JSON atomico | Non usare `os.makedirs`/`open()` diretti: bypassano fsspec e rompono S3/GCS |
| Un nuovo backend di storage | `core/config.py` (`storage_backend` + `get_storage_options`) e, se serve, `repositories/file/base.py` | Opzioni fsspec in `Settings.get_storage_options()` | Non confonderlo con `repository_backend` |
| Una pagina | `frontend/src/pages/<Nome>.tsx` + route in `App.tsx` + path in `lib/constants.ts` | `ProtectedRoute`/`GuestRoute`/`SetupGuard`, `React.lazy` per l'admin | Non mettere fetch nel componente: `hooks/use*.ts` + `useApiQuery` |
| Un nuovo permesso RBAC | `backend/authglow/models/rbac.py` (vocabolario) + `services/rbac.py` | `require_permission("<nuovo>")` come dependency | Non hardcodare il nome del ruolo admin: usare `ADMIN_ROLE_NAME` |
| Un claim custom | `services/claim_policy.py` | `register_claim_resolver("<nome>", async_fn)` + regola in `models/claim_policy.py` | Non inventare claim non namespaced fuori dallo standard (OIDC §5.1.2) |
| Un provider email/SMS | `services/email/<nome>.py` / `services/phone/<nome>.py` + `factory.py` | Subclass di `EmailProvider` / `PhoneVerificationProvider` | Non chiamare SDK direttamente dai servizi |
| Un job periodico | `lifespan` in `backend/main.py` | `asyncio.create_task`, cancel su shutdown, errori loggati e ingoiati | Non bloccare lo startup con lavoro non essenziale |
| Un test | `backend/tests/unit/test_<modulo>.py`, `backend/tests/integration/test_<flusso>.py`, `frontend/src/**/*.test.tsx` | `backend/scripts/affected_tests.py --run` dal backend | Non lanciare l'intera suite durante lo sviluppo |

## 10. Indice di navigazione *(inferito)*

| Mi serve… | Vai a |
|---|---|
| Capire l'ordine di avvio e i middleware | `backend/main.py:110-299` |
| Il contratto OAuth2/OIDC completo | `api/oauth_authorize.py`, `api/oauth_token.py`, `api/oidc.py`, `api/par.py`, `api/oauth2_advanced.py` |
| Come si emette un token | `oauth_token.py`, `services/oauth/grants/`, `services/jwt.py`, `services/refresh_token.py` |
| Come si decide un'autorizzazione | `services/oauth/authorize_auth.py`, `services/oauth/authorize_flow.py`, `core/permissions.py`, `services/rbac.py` |
| Come si compone un claim | `services/claim_policy.py`, `services/oidc_claims.py`, `docs/internals/architecture/claim-policy.md` |
| Come si persiste qualcosa | `repositories/protocols/`, `repositories/file/base.py`, `repositories/dependencies.py`, `docs/internals/architecture/repository-pattern.md` |
| Come si configura l'app | `core/config.py` (`Settings`), `.env.example` |
| Come si fa audit | `services/audit.py`, `models/audit_metadata.py`, `docs/internals/guides/audit-logging.md` |
| Il flusso di autorizzazione lato UI | `frontend/src/App.tsx:92-176`, `pages/OAuthAuthorizePage.tsx` |
| Il client HTTP e gli errori lato UI | `frontend/src/lib/api.ts` |
| Verificare un'istanza viva | `checktool/checktool/__main__.py` (pacchetto separato) |

## 11. Incertezze *(obbligatorio)*

- **Copertura indice**: 761/763 file di codice (99,7%); 12 file risultano
  indicizzati ma non tracciati da git. L'indice è allineato a `HEAD` (8b229ce),
  nessuna staleness.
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
