# OIDC UserInfo Endpoint

Returns the authenticated user's claims. Used by relying parties that
obtained an access token whose scope includes profile claims.

---

## Standard

- **UserInfo Endpoint** — OpenID Connect Core §5.1 (and §5.3/5.4)

---

## Actors

```mermaid
sequenceDiagram
    autonumber
    participant C as Client (RP)
    participant U as AuthGlow UserInfo
    actor R as User (subject)

    C->>U: GET /oauth2/userinfo (Authorization: Bearer access_token)
    U->>U: verify signature + jti blacklist (+ ath if DPoP)
    U->>U: filter claims by granted scope + claims param
    U-->>C: { sub, email, name, ... }
    R->>R: (claiming subject)
```

---

## How we support it

```
GET  /oauth2/userinfo   (Authorization: Bearer <access_token>)
POST /oauth2/userinfo   (Authorization header or access_token=<token> form body)
```

1. Verifies the **access token** (signature + `jti` blacklist; also
   `ath` for DPoP-bound tokens, RFC 9449; the DPoP `htm` is checked
   against the actual HTTP method).
2. Enforces the **resource-bound boundary**: rejects any token whose JOSE header
   `typ` is `at+jwt` or `application/at+jwt` (resource-bound MCP tokens), and
   rejects any token whose `aud` is a registered Resource Server URI (active or
   tombstoned). Accepts only legacy OIDC access tokens (`token_type=access`,
   `openid` scope) whose `aud` resolves to a valid OIDC client under the
   protocol-path precedence: active repository client → configured first-party
   client → CIMD client resolved through the opt-in CIMD resolver (CIMD
   disabled/unresolvable/unknown audience is rejected). CIMD clients are
   ephemeral, so the active-client check is not a repository-only lookup.
3. Validates the granted **scopes**: the emitted claims depend on the
   scope (`openid`, `profile`, `email`, `phone`, `address`).
   `phone_number_verified` reflects the user's OTP-verified flag
   (see [Phone Verification](../guides/phone-verification.md)); a changed
   number resets the flag until proven again.
4. Applies any **`claims` request parameter** (OIDC Core §5.5): claims in
   its `userinfo` section are added to the scope-derived claims (they can
   request individual claims outside the granted scopes); `essential`
   claims that are unavailable return `400`, and `value`/`values` filters
   are honoured.
5. Supports the full OIDC Core §5.1 standard claim set from the user
   profile: `profile` (`name`, `given_name`, `family_name`, `middle_name`,
   `nickname`, `preferred_username`, `profile`, `picture`, `website`,
   `gender`, `birthdate`, `zoneinfo`, `locale`, `updated_at`), `email`
   (`email`, `email_verified`), `phone` (`phone_number`,
   `phone_number_verified`) and `address`.

Unset claims are **omitted** from the response (never serialized as
`null`), per OIDC Core §5.3.1.

Example response (claims depend on scope):

```json
{
  "sub":               "user-id",
  "email":             "user@example.com",
  "email_verified":    true,
  "name":              "Mario Rossi",
  "preferred_username": "mariorossi"
}
```

---

## Conformance

| Aspect | Status |
|--------|--------|
| OIDC Core §5.1 | **Conformant**. |
| Scope-based emission | Claims limited to granted scopes. |
| Resource-bound tokens | **Rejected**: `typ=at+jwt` or `typ=application/at+jwt` → `401`; tokens with an `aud` equal to any active/tombstoned Resource Server URI → `401`. Bound MCP tokens must not be used with `/oauth2/userinfo`. |
| Audience/client resolution | Legacy OIDC token `aud` must resolve to an active OIDC client via repository → first-party → CIMD (when enabled) precedence; unknown/disabled/Resource-Server audience rejected. |
| `claims` request (§5.5) | Supported (filters both UserInfo and ID token). |
| `sub` + `azp` | Supported (authorized party). |
| DPoP | If DPoP-bound (legacy flow), requires a proof with fresh `ath`. Bound resource tokens never carry `cnf`. |

---

## Endpoints

| Method | Path | Role |
|--------|------|------|
| GET | `/oauth2/userinfo` | Return user claims based on scope + claims param |
| POST | `/oauth2/userinfo` | Same as GET; token in Authorization header or form-body `access_token` |

---

> **Custom vs standard**: conformant with OIDC Core §5.1/§5.5. The additions
> are integration of the `claims` request parameter to filter the response,
> resource-bound token isolation (reject `at+jwt`/`application/at+jwt` and
> Resource Server audiences), and CIMD-aware legacy OIDC audience resolution.