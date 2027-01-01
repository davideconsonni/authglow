# DPoP — Sender-Constrained Tokens (RFC 9449)

Proof-of-possession binding: the access token is bound to the client's
public key, so the token is only usable by the holder of the key.

---

## Standard

- **Demonstrating Proof of Possession (DPoP)** — RFC 9449
- **Proof-of-Possession Key Semantics** — RFC 7800 (`cnf` claim)
- FAPI 2.0 §5.2.2

---

## Actors

```mermaid
sequenceDiagram
    autonumber
    participant C as Client
    participant T as AuthGlow Token Endpoint
    participant U as AuthGlow UserInfo
    participant R as Resource Server

    C->>T: POST /oauth2/token (+ DPoP: proof JWT)
    T->>T: verify proof (htm, htu, iat, jti) + client auth
    T-->>C: access_token (token_type=DPoP, cnf={jkt})
    C->>U: GET /oauth2/userinfo (+ DPoP: proof with ath)
    U-->>C: 200 user claims
    C->>R: GET /resource (Authorization: DPoP access_token)
    R-->>C: 200 resource
```

---

## How we support it

DPoP is **opt-in per client** via the `dpop_bound` flag (default `False`).
Enable it via the admin UI toggle or via DCR (`"dpop_bound": true`, OA-503).
High-risk clients (financial, health, admin tooling) SHOULD opt in: without a
valid proof the token endpoint answers `400 missing_dpop_proof`, so enable it
only once the client signs ES256 proofs. The default-on flip for new
confidential clients is deferred to the FAPI profile decision (OA-505).
When enabled:

1. The client presents a **DPoP proof JWT** in the `DPoP:` header on every
   request to the token endpoint and to UserInfo.
2. The access token is issued with `cnf={"jkt":"<thumbprint>"}` and
   `token_type=DPoP` (instead of `Bearer`).
3. UserInfo requires a proof with `ath` bound to the token.

### DPoP exclusion for resource-bound flows (v1)

Resource-bound (MCP) flows are **Bearer-only** in v1: they issue no `cnf`
claim and `token_type=Bearer`. A bound authorize/PAR/device/token/refresh
request from a client with `dpop_bound=true`, or carrying a `DPoP` proof
header, is rejected with `invalid_request` **before** consuming the code or
device code and before rotating the refresh token (no silent downgrade to
Bearer). Bound token responses and bound introspection use
`token_type=Bearer`. Legacy **non-bound** DPoP behavior described above is
unchanged.

Offline resource servers validating bound tokens must reject tokens carrying
`cnf` (an offline Bearer verifier cannot enforce the DPoP proof; AuthGlow does
not issue `cnf` on bound tokens). DPoP-bound clients must use a legacy flow
(without `resource`) or disable DPoP for bound/MCP use. Future DPoP support for
MCP requires a verifier that validates `htu`/`htm`/`ath`, `cnf.jkt` matching
and replay plus negative tests before AuthGlow may issue `cnf`-bound tokens for
resources.

### DPoP proof JWT required claims

| Claim | Meaning |
|-------|---------|
| `htm` | HTTP method (`POST`, `GET`, …) |
| `htu` | The token endpoint URL (target) |
| `iat` | Short-lived: max **120 s** |
| `jti` | Single-use, replay-protected via a server-side cache |
| `jwk` | In the proof header — the client's public key |

Algorithm: **`ES256` only** (to satisfy FAPI 2.0).

---

## Conformance

| Aspect | Status |
|--------|--------|
| RFC 9449 | **Conformant** (ES256). |
| `cnf` + `jkt` (RFC 7800) | Issued on legacy DPoP-bound access tokens. |
| `token_type` | `DPoP` instead of `Bearer` for legacy DPoP-bound flows. |
| Opt-in | **Custom**: not mandatory — enabled per client (`dpop_bound`), not by default. |
| Resource-bound flows (v1) | **Excluded**: bound/MCP flows are Bearer-only, never carry `cnf`, and reject `dpop_bound=true` clients or a `DPoP` proof header with `invalid_request` before code/refresh consumption (no silent downgrade). Offline bound verifiers reject `cnf`. Legacy non-bound DPoP is unchanged. |
| `iat` window | Max 120 s, replay cache. |

---

## Endpoints

| Method | Path | Standard | Note |
|--------|------|----------|------|
| POST | `/oauth2/token` | RFC 9449 | Requires a DPoP proof for bound clients |
| GET | `/oauth2/userinfo` | RFC 9449 | Requires a proof with fresh `ath` |

---

> **Custom vs standard**: fully conformant with RFC 9449, but **opt-in** per
> client (not mandatory by default) — which differs from FAPI 2.0's mandatory
> deployment. Legacy DPoP-bound access tokens always carry `cnf` +
> `token_type=DPoP`; resource-bound MCP tokens are Bearer-only with no `cnf`
> and bound flows reject DPoP clients/proofs with `invalid_request` (v1).