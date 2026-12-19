```retrace-meta
{"slug":"sign-in","title":"Sign in","actor":"Registered user","modules":["backend","frontend"],"surfaces":["POST /api/v1/login/access-token","UI route /login","localStorage access_token session"]}
```
# Sign in

## Rebuild brief

A registered user signs in with an email address and password from the login screen. The client rejects an invalid email or a password shorter than eight characters before sending a request. The server verifies the credentials against the stored account, rejects unknown credentials and inactive accounts, and returns a bearer access token for the account. A token is a signed bearer credential with the account identifier as subject and an expiry of eight days by default.

When a stored password hash is upgraded during verification, the upgraded hash is committed before the access token is returned. Repeated successful sign-ins issue independent tokens; there is no server-side token store. Protected operations validate the bearer token, reject invalid or expired tokens, and reject missing or inactive accounts. On success the client stores the access token in browser local storage and navigates to the home screen; an already signed-in visitor is redirected away from the login screen.

## Evidence

| ID | Supports | Module | Path | Kind | Locator |
|---|---|---|---|---|---|
| E-01 | R1, R2, R4, failure paths | backend | app/api/routes/login.py | route | POST /login/access-token |
| E-02 | R4, sensitive operation, failure paths | backend | app/crud.py | symbol | authenticate |
| E-03 | R1, failure paths | backend | app/core/security.py | symbol | create_access_token |
| E-04 | R3, failure paths | backend | app/api/deps.py | symbol | get_current_user |
| E-05 | R5, sensitive operation | frontend | src/hooks/useAuth.ts | symbol | useAuth |
| E-06 | R5, failure paths | frontend | src/routes/login.tsx | symbol | formSchema |
| E-07 | R2, failure paths | backend | tests/api/routes/test_login.py | symbol | test_get_access_token_incorrect_password |
| E-08 | R1 | backend | app/core/config.py | symbol | ACCESS_TOKEN_EXPIRE_MINUTES |

## Rules

| ID | Rule | Evidence |
|---|---|---|
| R1 | Valid credentials of an active account return a signed access token expiring after the configured number of minutes (default 8 days). | E-01, E-03, E-08 |
| R2 | Unknown credentials return HTTP 400 with "Incorrect email or password"; an inactive account returns HTTP 400 with "Inactive user"; neither returns a token. | E-01, E-07 |
| R3 | Protected endpoints decode the bearer token, reject invalid or expired credentials with HTTP 403, reject a missing account with 404, and reject an inactive account with 400. | E-04 |
| R4 | When password verification produces an upgraded hash, the account hash is updated and committed before the token is returned. | E-02 |
| R5 | The login form requires an email address and a password of at least 8 characters, stores the returned access token in local storage and navigates home; an already signed-in visitor is redirected home. | E-05, E-06 |

## Failure paths

| Category | Outcome | Evidence |
|---|---|---|
| Input validation and invalid input | Verified — the client rejects non-email usernames and passwords shorter than 8 characters; the server requires both form fields. | E-06, E-01 |
| Authentication and authorization denied | Verified — bad credentials and inactive accounts return HTTP 400 without a token; invalid or expired bearer tokens return HTTP 403. | E-01, E-04, E-07 |
| Application errors and dependency unavailability | Verified — account lookup and password verification run synchronously inside the request; an unhandled database error propagates as a server error rather than a domain response. | E-01, E-02 |
| Timeouts | Unknown — no explicit timeout or retry window is configured in the traced login path or settings; dependency driver defaults are not investigated. | [F-02] |
| Partially completed operations | Verified — a password-hash upgrade commits before token creation; failure to create the token leaves the upgraded hash persisted while no token is returned. | E-01, E-02 |
| Retries and duplicate requests | Verified — every successful request issues a fresh stateless token; no server-side token is stored or revoked on repeat. | E-01, E-03 |
| Concurrency and simultaneous updates | Unknown — simultaneous logins can both verify the same old hash and commit hash upgrades without a visible lock or compare-and-swap. | [F-01] |
| Failed side effects and asynchronous callbacks | Not applicable — the traced sign-in path sends no notifications and schedules no asynchronous work. | — |
| Rollback and state consistency | Verified — the hash upgrade commits inside account verification before the route returns; there is no compensating rollback if token creation fails. | E-02, E-01 |

## Sensitive operations

| Operation | Permission | State | Audit | Cache/index | Notifications | Async continuation | Rate limits | Evidence |
|---|---|---|---|---|---|---|---|
| Upgrade stored password hash during sign-in | Account owner supplying current credentials; endpoint is unauthenticated | Rewrites the account's stored hash and commits when verification reports an upgrade | No dedicated audit event in traced code | None | None | None | None in traced path | E-02, E-03 |

## Requirements

| ID | Type | Status | Rules | Requirement | Criteria | Basis |
|---|---|---|---|---|---|---|
| FR-01 | FR | observed | R1, R4 | A user with valid active credentials receives a signed bearer access token and the stored hash may be upgraded before issuance. | AC-01 | Verified implementation and route test evidence E-01, E-02, E-03, E-07 |
| FR-02 | FR | observed | R2, R3 | Unknown credentials, inactive accounts and invalid bearer tokens are rejected without a session token. | AC-02 | Verified implementation and negative route test E-01, E-04, E-07 |
| FR-03 | FR | observed | R5 | The login screen validates email and minimum password length, stores the token in browser local storage and redirects signed-in users home. | AC-03 | Verified client form and auth hook E-05, E-06 |
| NFR-01 | NFR | observed | R1 | Issued access tokens expire after the configured lifetime, 8 days by default. | AC-04 | Verified token creation and settings E-03, E-08 |

## Acceptance criteria

| ID | Requirement | Criterion |
|---|---|---|
| AC-01 | FR-01 | Submitting the credentials of an active account returns HTTP 200 with a non-empty bearer access token whose subject identifies that account. |
| AC-02 | FR-02 | Submitting an unknown password returns HTTP 400 without an access token; presenting an invalid bearer token to a protected endpoint returns HTTP 403. |
| AC-03 | FR-03 | Entering a password shorter than 8 characters shows a validation error without a request; a successful login stores the access token in local storage and navigates to the home screen. |
| AC-04 | NFR-01 | Decoding a newly issued token shows an expiry equal to issuance time plus the configured lifetime (8 days by default). |

```retrace-flow
{"nodes":[{"id":"form","label":"Login form validates input"},{"id":"auth","label":"POST login access token"},{"id":"verify","label":"Verify account and password"},{"id":"rehash","label":"Commit hash upgrade if needed"},{"id":"token","label":"Issue token with 8 day expiry"},{"id":"store","label":"Store token and open home"}],"edges":[{"from":"form","to":"auth"},{"from":"auth","to":"verify"},{"from":"verify","to":"rehash"},{"from":"rehash","to":"token"},{"from":"token","to":"store"}]}
```
