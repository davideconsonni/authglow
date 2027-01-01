# AuthGlow — Supported Flows

This directory documents every authentication/authorization flow
supported by AuthGlow: **how** it is implemented, the **standard** it
follows, and — where applicable — the **custom differences** from that
standard.

> **Language note (AGENTS.md):** the repo uses English for code and
> documentation. Files in this directory are written in English.

Each file uses the same structure:

| Section            | Content |
|--------------------|---------|
| **Standard**       | The reference RFC / specification. |
| **Actors**         | A Mermaid sequence diagram showing the parties involved. |
| **How we support it** | Endpoints involved, request/response sequence, parameters. |
| **Conformance**    | What is standard, what is stricter, what is custom. |
| **Endpoints**      | Endpoint table (method + path). |

## Flow index

| Flow | File | Standard | Main difference from the standard |
|------|------|----------|------------------------------------|
| Authorization Code + PKCE | [`authorization-code-pkce.md`](authorization-code-pkce.md) | RFC 6749 §4.1, RFC 7636, RFC 8707 | PKCE **S256 mandatory for ALL clients**; opt-in resource binding (`resource` → canonical single URI `aud`, `typ=at+jwt`, Bearer-only, 15-min default/RS lifetime, per-resource consent) |
| Pushed Authorization Requests (PAR) | [`par.md`](par.md) | RFC 9126 | `request_uri` only, single-use and bound to the pushing client; `require_par` opt-in; optional canonical `resource` binding persisted at push time |
| Client Credentials | [`client-credentials.md`](client-credentials.md) | RFC 6749 §4.4 | Scopes strictly validated; supports `client_assertion` (RFC 7523); opt-in resource-bound M2M requires an active explicit grant; all `client_credentials` tokens carry reserved `client_id` and cannot call AuthGlow `/api/*` |
| Refresh Token Rotation | [`refresh-token-rotation.md`](refresh-token-rotation.md) | RFC 6749 §6, OAuth BCP | Automatic rotation + **reuse detection** (family revocation); bound refresh preserves resource binding and re-runs live policy before rotation (`invalid_grant` unconsumed) |
| Device Authorization Grant | [`device-authorization.md`](device-authorization.md) | RFC 8628 | Approval endpoints require an authenticated user session; optional resource binding (`resource` persisted, bound `dpop_bound` rejected) |
| Dynamic Client Registration (DCR) + CIMD | [`dcr.md`](dcr.md) | RFC 7591, RFC 7592, MCP 2026-07-28 CIMD | Public-only anonymous DCR (`none` default, no secret), mandatory PKCE S256, opt-in CIMD URL clients with SSRF protections and permanent URI namespace guard |
| First-party browser login | [`first-party-browser-login.md`](first-party-browser-login.md) | RFC 6749 §4.1, RFC 7636, OIDC Core | Dashboard public client with PKCE and httpOnly session cookies |
| Revocation / Introspection | [`revocation-introspection.md`](revocation-introspection.md) | RFC 7009, RFC 7662 | Conformant; access-token revocation via JTI blacklist; bound introspection all-or-nothing live policy (no partial scope, omits email/username) |
| OIDC UserInfo | [`oidc-userinfo.md`](oidc-userinfo.md) | OIDC Core §5.1 | Supports the `claims` request parameter (§5.5); rejects resource-bound `at+jwt`/`application/at+jwt` tokens and Resource Server audiences |
| OIDC RP-Initiated Logout | [`oidc-logout.md`](oidc-logout.md) | OIDC RP-Initiated Logout 1.0 | `id_token_hint` required for redirect; front-channel via iframe |

## Cross-cutting mechanisms

| Mechanism | File | Standard |
|-----------|------|----------|
| Client authentication methods | [`client-auth-methods.md`](client-auth-methods.md) | RFC 7591 §2, RFC 7523 |
| DPoP (sender-constrained tokens) | [`dpop.md`](dpop.md) | RFC 9449 |
| MCP resource-bound authorization | [MCP product guide](../guides/mcp/README.md) | MCP Authorization 2026-07-28, RFC 8707, RFC 9068, RFC 9728 |

## Common conventions (apply to every flow)

- **UTC on every timestamp** — no naive datetimes anywhere.
- **Token storage**: JWT access token (`ACCESS_TOKEN_EXPIRE_MINUTES`, default
  30 minutes for legacy tokens; resource-bound tokens use the Resource Server
  `access_token_lifetime` when set, otherwise 15 minutes; ID tokens are OIDC
  format with `typ=JWT`), rotating refresh token (bcrypt hash plus HMAC-SHA256
  lookup, issued only with `offline_access`; bound tokens preserve their
  resource binding), short-lived authorization code (default 10 minutes).
- **Resource-bound tokens (opt-in)**: sending `resource` selects bound mode;
  access tokens carry `typ=at+jwt`, `aud` equal to the canonical Resource
  Server URI, resource-only `scope`, no `cnf` (Bearer-only; bound flows reject
  DPoP), and per-resource consent. Legacy tokens without `resource` keep the
  existing contracts.
- **Rate limiting** per IP on every flow endpoint (`slowapi` in-memory storage).
- **Audit logging** (structlog) on every consent/revoke/token event.
- Time-based expiry everywhere; sessions are short-lived records persisted
  with an expiry (`repositories/file/session.py`), never long-lived
  credentials beyond the httpOnly cookies.

---

> Primary reference: [`docs/product/reference/features.md`](../reference/features.md) — the complete
> endpoint + feature catalog.
