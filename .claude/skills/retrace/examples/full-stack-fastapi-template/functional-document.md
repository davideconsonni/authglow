# Functional document

Technology-neutral rebuild baseline derived from capability pages.

## Status legend

Only `build` and `no-build` are binding. `observed` is reference, `proposed` is non-binding and `open` requires its linked finding.

Visible warning: 0 proposed row(s) and 0 open row(s) are not binding build scope.

## Capability narratives

### Sign in

A registered user signs in with an email address and password from the login screen. The client rejects an invalid email or a password shorter than eight characters before sending a request. The server verifies the credentials against the stored account, rejects unknown credentials and inactive accounts, and returns a bearer access token for the account. A token is a signed bearer credential with the account identifier as subject and an expiry of eight days by default.

When a stored password hash is upgraded during verification, the upgraded hash is committed before the access token is returned. Repeated successful sign-ins issue independent tokens; there is no server-side token store. Protected operations validate the bearer token, reject invalid or expired tokens, and reject missing or inactive accounts. On success the client stores the access token in browser local storage and navigates to the home screen; an already signed-in visitor is redirected away from the login screen.

## Requirement catalog

| ID | Type | Status | Capability | Rules | Requirement | Acceptance criteria | Basis |
|---|---|---|---|---|---|---|---|
| FR-01 | FR | observed | sign-in | R1, R4 | A user with valid active credentials receives a signed bearer access token and the stored hash may be upgraded before issuance. | AC-01 | Verified implementation and route test evidence E-01, E-02, E-03, E-07 |
| FR-02 | FR | observed | sign-in | R2, R3 | Unknown credentials, inactive accounts and invalid bearer tokens are rejected without a session token. | AC-02 | Verified implementation and negative route test E-01, E-04, E-07 |
| FR-03 | FR | observed | sign-in | R5 | The login screen validates email and minimum password length, stores the token in browser local storage and redirects signed-in users home. | AC-03 | Verified client form and auth hook E-05, E-06 |
| NFR-01 | NFR | observed | sign-in | R1 | Issued access tokens expire after the configured lifetime, 8 days by default. | AC-04 | Verified token creation and settings E-03, E-08 |

## Acceptance criteria

| ID | Requirement | Criterion |
|---|---|---|
| AC-01 | FR-01 | Submitting the credentials of an active account returns HTTP 200 with a non-empty bearer access token whose subject identifies that account. |
| AC-02 | FR-02 | Submitting an unknown password returns HTTP 400 without an access token; presenting an invalid bearer token to a protected endpoint returns HTTP 403. |
| AC-03 | FR-03 | Entering a password shorter than 8 characters shows a validation error without a request; a successful login stores the access token in local storage and navigates to the home screen. |
| AC-04 | NFR-01 | Decoding a newly issued token shows an expiry equal to issuance time plus the configured lifetime (8 days by default). |
