# MCP authorization acceptance evidence

Recorded: 2027-01-01. This file records the end-to-end acceptance run for the
MCP authorization workstream against the specification in
[`docs/project/plans/active/mcp-authorization-plan.md`](../../../project/plans/active/mcp-authorization-plan.md)
(§8, §11, §12 and §13).

Implementation baseline commits on the branch: `00600fb`, `c64c486`,
`141bbd8`, `6836ec9`, `ac9ad77`, `c2eeaad`, `e13082b`, `b52add9`, `aa3fc45`,
`e14899e`, `943a7d7`, `728c7da`, `6ab628d`, `6ea1490`, `52d5a11`.

## Commands executed and results

| Command | Result |
|---|---|
| `python3 examples/mcp-fastmcp-authglow/acceptance_matrix.py` | exit 0, **105 PASS / 0 FAIL** |
| `cd examples/mcp-fastmcp-authglow && python3 -m pytest test_token_validation.py -q` | **20 passed** |
| Selected backend suite (18 files: CIMD, DCR, discovery, resource-bound flow, grants/introspection, DPoP, OIDC/UserInfo, token client auth, client API, device flow, offline access, internal API gate) | **343 passed** |
| Targeted frontend MCP-related Vitest selection (13 files: verifyJwt, ConsentScreen resource, OAuth authorize resource/flows, AdminResourceServers, AdminConsents resource, AdminOAuthClients, ResourceServerPicker, JwtDecoder, playground resource flows) | **77 passed** |
| Targeted frontend verification selection (9 files: verifyJwt, JwtDecoder, ResourceServerPicker, ConsentScreen resource, OAuthAuthorizePage resource, AuthorizationCode/ClientCredentials/Introspection/OidcDiscovery playground flows) | **50 passed** |
| `cd frontend && npm run typecheck` | exit 0 |
| `cd frontend && npm run lint` | exit 0 |
| `cd frontend && npm run build` | exit 0 (`✓ built`) |
| `opencode --version` | `2.6.7` |
| Real OpenCode Runs A and B (below) | both exited 0, `mcp connected tools=1`, `ping -> pong` |

The scripted matrix starts throwaway loopback AuthGlow and FastMCP servers,
uses real process boundaries and HTTP requests, and writes one PASS/FAIL line
per check. The latest run summary was:

```text
Scenario summary: Scenario A client_id=f3f72c58-7b9e-43a7-95d1-618c9f71da12;
Scenario B CIMD client_id=https://opencode.ai/oauth/opencode/client.json;
bound resource A=http://127.0.0.1:59875/mcp;
bound resource B=http://127.0.0.1:46907/mcp;
checks=105 failures=0
```

## Legacy smoke (recorded first in the matrix)

The matrix runs these checks before starting bound scenarios:

- Ordinary OIDC authorization code flow without `resource` logs in and issues
  a legacy token (`typ=JWT`, `aud=client_id`); `/oauth2/userinfo` returns 200
  with `sub == user id`.
- Legacy `client_credentials` M2M token works externally (signature/issuer/aud
  check succeeds) and carries the reserved `client_id` claim; the same token is
  rejected with 401 by AuthGlow's `/api/*` gate.
- Legacy access-token revocation ownership: foreign client revoke returns 200
  no-op and the token still works; owner revoke blacklists it (subsequent
  `/oauth2/userinfo` is 401).
- Legacy DPoP behavior is unchanged: `tests/unit/test_dpop.py`,
  `tests/integration/test_token_endpoint_dpop.py` and
  `tests/integration/test_userinfo_dpop.py` pass in the backend selection.
- Internal API boundary: `tests/integration/test_internal_api_token_gate.py`
  and the acceptance matrix checks confirm internal session tokens still work
  while bound and legacy `client_credentials` tokens get 401.
- Tombstone/namespace reuse: Resource URI is immutable (409
  `resource_uri_immutable`), deletion leaves a permanent tombstone, and the
  tombstoned URI cannot be recreated (409) or used as a client ID on admin
  creation (409) or CIMD resolution (rejected before fetch).

## Scenario A — CIMD disabled, DCR fallback

Scripted matrix (`CIMD_ENABLED=false`, `DCR_ENABLED=true`):

- Discovery advertises no enabled CIMD (`client_id_metadata_document_supported`
  false/hidden); OIDC and RFC 8414 documents are served and identical, with
  issuer, JWKS and endpoint URLs derived from configured issuer.
- Discovery path-prefix run (`/tenant`) serves OIDC + RFC 8414 at the RFC
  path-insertion URLs; wrong well-known variants return 404; spoofed
  Host/`X-Forwarded-*` headers do not change issuer/endpoints.
- DCR with omitted auth method registers a public client
  (`token_endpoint_auth_method=none`, no `client_secret`); explicit confidential
  DCR is rejected 400.
- Authorize + PKCE S256 + consent resource card shows the resource name,
  canonical URI and `mcp:tools`; the callback carries `code`, `state` and RFC
  9207 `iss`.
- Bound token response/introspection contract: Bearer, `typ=at+jwt`,
  `aud=<resource URI>`, `client_id`/`azp` = requesting client, resource-only
  scope (`mcp:tools`, no `openid`/`offline_access`), no `cnf`; ID token keeps
  `typ=JWT`, `aud=client_id`, `azp=client_id`.
- Resource Server `access_token_lifetime=1200` overrides the default 15-minute
  bound lifetime; consent is persisted per `(user, client, resource)` with
  `resource_uri` snapshot.
- Live introspection with linked confidential client returns `active:true` and
  minimal claims (no `email`/`username`); missing caller credentials 401;
  authenticated non-linked caller gets `active:false`.
- Refresh rotation preserves resource binding and rotates the refresh token;
  mismatched `resource` returns `invalid_target`.
- FastMCP PRM (`resource`, `authorization_servers`, scopes without
  `offline_access`), 401 challenge, 403 `insufficient_scope`, initialize,
  tools/list and `ping -> pong` all pass.
- MCP Inspector CLI (`npx -y @modelcontextprotocol/inspector --cli
  --server-url ... --transport http --header Authorization... --method
  tools/call --tool-name ping`) returns `pong`.
- Negative tokens: ID token (`typ=JWT`), tampered signature and token for
  another Resource Server are rejected 401; bound DPoP-bound client in bound
  mode returns `invalid_request`; bound token is rejected by `/oauth2/userinfo`
  (401) and by `/api/users/me` (401).
- `tests/integration/test_oidc_api.py` (including the new parametrized check)
  confirms `/oauth2/userinfo` rejects both `typ=at+jwt` and
  `typ=application/at+jwt`.

## Scenario B — CIMD enabled, real CIMD

Scripted matrix (`CIMD_ENABLED=true`, allowlist `opencode.ai`):

- Discovery advertises `client_id_metadata_document_supported: true` in both
  OIDC and RFC 8414 documents.
- A real `client_id=https://opencode.ai/oauth/opencode/client.json` completes
  the bound flow with PKCE, consent, token claims, introspection and FastMCP
  `ping -> pong`; the resolver fetches the real `opencode.ai` metadata
  document, constructs an ephemeral client (absent from repository client
  list), and no `/oauth2/register` call is made for that flow.
- DCR fallback remains available while CIMD is enabled.
- A CIMD `client_id` equal to a tombstoned Resource URI is rejected before
  fetch; wrong-audience server B token is rejected by server A (401).

### OpenCode real-client runs (v2.6.7)

OpenCode was run as a real MCP client for both scenarios using
`opencode mcp auth authglow-example` and `opencode run` for the MCP tool call.
The local harness runs AuthGlow backend + FastMCP server; login/consent was
driven through the same backend endpoints (`POST /api/oauth2/authorize` and
`POST /oauth2/consent`) that the SPA calls, then the callback was delivered to
OpenCode's real loopback callback listener. OpenCode performed its own
discovery, client identity selection, authorization URL creation, PKCE S256,
code exchange, token handling, MCP initialize and tool call.

Run A — CIMD disabled → DCR fallback:

- Authorize URL: `client_id=ed5682e0-7100-49e5-bdd7-16dcfa224057`,
  `code_challenge_method=S256`, `resource=http://127.0.0.1:51835/mcp`,
  `scope=mcp:tools offline_access`.
- OpenCode log: `mcp oauth client registration selected ... registration=dcr`;
  `mcp oauth authorization completed ... hasRefreshToken=true expiresIn=600`;
  `mcp connected server=authglow-example tools=1`.
- `opencode run` called the MCP tool via `tools["authglow-example"].ping(...)`
  and received `{"result":"pong"}`.

Run B — CIMD enabled → actual CIMD:

- Authorize URL:
  `client_id=https%3A%2F%2Fopencode.ai%2Foauth%2Fopencode%2Fclient.json`,
  `code_challenge_method=S256`, `resource=http://127.0.0.1:34925/mcp`,
  `scope=mcp:tools offline_access`.
- OpenCode log: `mcp oauth client registration selected ... registration=cimd`;
  `mcp oauth authorization completed ... hasRefreshToken=true expiresIn=600`;
  `mcp connected server=authglow-example tools=1`.
- AuthGlow log for this run showed **no** `/oauth2/register` request (grep count
  0), consistent with the scripted Scenario B checks.
- `opencode run` called `tools["authglow-example"].ping({message:
  "opencode-cimd-live"})` and received `{"result":"pong"}`.
- **Pinned-version CIMD result:** OpenCode 2.6.7 supported CIMD here, so no
  OpenCode CIMD gap is recorded; the real CIMD path was exercised end to end,
  not only via scripted client.

## §3.8 revocation and live-policy matrix

Every row below is exercised by the acceptance matrix with three observations
where applicable: bound introspection `{"active":false}` with no partial
`scope`, bound refresh `invalid_grant` without rotation/consumption (except
where noted), and offline JWT still accepted until `exp` (documented no
`grant_id` cascade v1):

- access token revoked via RFC 7009: introspection `active:false`, refresh
  still works (only access token revoked), offline token until `exp`;
- refresh revoked: introspection `active:false`, refresh `invalid_grant`,
  offline token until `exp`, RFC 7009 returns 200 (bound introspection reports
  `refresh_revoked`);
- consent revoked / consent reduced: introspection `active:false`, refresh
  `invalid_grant`, offline residual, new authorization requires fresh consent;
- scope removed from Resource Server: introspection `active:false`, refresh
  `invalid_grant`, new authorization for removed scope -> `invalid_scope`;
- grant revoked tombstone under `any_client`: new authorization
  `invalid_target` with no `any_client` fallback, introspection `active:false`,
  refresh `invalid_grant` with token unconsumed, explicit admin regrant
  restores authorization/token issuance;
- grant narrowed while active: introspection `active:false`, refresh
  `invalid_grant`, wider new authorization rejected;
- `client_access_policy=disabled`: user-delegated introspection
  `active:false`, refresh `invalid_grant`, new authorization `invalid_target`;
  valid active M2M grant still introspects `active:true` and mints
  `client_credentials`;
- Resource Server `is_active=false`: blocks M2M issuance and introspection too,
  plus user-delegated flows; resource disabled/deleted/tombstoned gives
  introspection `active:false`, refresh `invalid_grant`, new authorization
  `invalid_target`/`invalid_scope` as applicable and offline residual;
- OAuth client disabled and user disabled: introspection `active:false`,
  refresh `invalid_grant`, offline residual; new authorization denied;
- bound introspection minimal-claim response: `active`, `scope`, `client_id`,
  `token_type=Bearer`, `exp`, `iat`, `sub`, `aud`, `iss`, `jti`, no
  `email`/`username`.

## Playground Verify with JWKS

The frontend `verifyBoundTokenWithJwks` tests (run in the targeted Vitest
selection) cover:

- valid `at+jwt` bound token accepted with exact `iss`/`aud`/`exp` and no
  `cnf`; `application/at+jwt` accepted case-insensitively;
- `typ=JWT` with valid signature rejected; missing/other `typ` rejected;
  token carrying `cnf` rejected;
- audience mismatch / missing selected resource, issuer mismatch, expiry,
  tampered signature, unknown `kid`, non-RS256 alg and malformed token
  rejected.

`JwtDecoder.test.tsx` and the playground flow tests exercise the Verify with
JWKS UI path. No Playwright E2E suite was run; frontend acceptance is covered
by the targeted Vitest selection plus typecheck/lint/build.

## §11.1 normative invariants

1. **URI canonicalization/registry/tombstones/namespace** — matrix checks for
   canonicalization preview, encoded slash rejection, immutable URI, permanent
   tombstone, admin/DCR/CIMD namespace collision and symmetric resource/client
   namespace; covered by backend resource-bound/namespace tests.
2. **Audience and API gate** — bound token has `aud=resource_uri`,
   `client_id`/`azp`; legacy `client_credentials` carries reserved `client_id`;
   `/api` rejects both legacy/bound client-credentials tokens; internal session
   tokens remain accepted.
3. **JOSE `typ` and ID-token isolation** — issued bound token `typ=at+jwt`, no
   `cnf`, Bearer; ID token `typ=JWT`, `aud=client_id`, `azp=client_id`;
   FastMCP wrapper rejects `typ=JWT`/missing/other/`cnf`; `/userinfo` rejects
   both `at+jwt` variants (`test_oidc_api.py` + matrix).
4. **Opt-in resource binding and mode consistency** — matrix plus
   `tests/integration/test_resource_bound_flow.py` cover authorize, PAR, device,
   consent, code, refresh, token, client_credentials, missing/multiple/invalid/
   mismatched resource and legacy/bound mode mismatch; legacy flows unchanged.
5. **Bound scopes/PKCE** — resource-only scopes, effective scope intersection,
   unknown/unauthorized `invalid_scope`, PKCE S256 enforced at authorize/PAR;
   covered by resource-bound, conformance and matrix tests.
6. **PKCE and client_credentials boundary** — S256 enforcement and API-gate
   separation verified above; `client_credentials` bound issuance requires an
   active grant with `allow_client_credentials=true`.
7. **Grant state/policy applicability** — `any_client`, restricted, revoked
   tombstone, regrant, `client_access_policy=disabled`, `is_active=false` rows
   pass in the matrix and introspection/API tests.
8. **Bound consent isolation** — per-resource consent storage/check and
   resource card checks; consent for one resource does not cover another/legacy
   (`test_nsa/consent` surfaces and matrix checks).
9. **Bound introspection minimal + all-or-nothing** — matrix and
   `test_resource_grants_introspection.py` cover required fields, omitted PII,
   no partial scope on any denial, linked-caller requirement and fail-closed
   behavior.
10. **Revocation ownership, lifetime, no `grant_id`** — owner vs foreign token
    revocation checks, legacy access-token invalidation, bound lifetime
    override/default 15 minutes, refresh rotation and all-or-nothing policies;
    offline residual documented below.
11. **Audit and resource context** — audit resource context and no-secret
    assertions in introspection/CIMD/DCR tests plus acceptance matrix checks.
12. **JWKS/discovery** — OIDC + RFC 8414 equality, path-prefix matrix, exact
    RFC paths, wrong-variant 404, Host/`X-Forwarded-*` spoofing, issuer/JWKS
    consistency; discovery tests and matrix checks pass.
13. **DCR/CIMD** — public-only DCR, confidential rejection, CIMD allowlist/
    fetch/SSRF/redirect/cache/terminal-vs-transient/namespace/no-outbound-fetch
    tests and DCR coexistence checks pass.
14. **Legacy compatibility** — legacy OIDC login, `/userinfo`, M2M external
    behavior/API rejection, legacy DPoP, refresh, existing OAuth/OIDC tests all
    pass in the selected backend suite.
15. **Bound Bearer/DPoP exclusion** — bound tokens Bearer/no `cnf`, DPoP
    clients/proofs rejected `invalid_request` before code/refresh consumption,
    legacy DPoP tests pass.
16. **Grant state semantics** — never-granted vs active vs revoked tombstone,
    no `any_client` fallback, M2M grant vs policy semantics, `is_active=false`
    all-flows block; covered by matrix and introspection tests.

## §12 review gates, traceability, lifecycle and interaction checks

- **§12.1 gates**: normative consistency checked against MCP Authorization
  2026-07-28, RFC 8707/9068/8414/9207/9728/7662/7009/8252/9449, OIDC
  Discovery/Core and CIMD draft; internal consistency checked across guide,
  flow docs, plan and tests; security completeness maps each control to its
  enforcement point with positive/negative tests; implementation completeness
  and negative-testing gates verified by the backend suite and matrix;
  lifecycle and cross-component checks verified by the matrix and
  resource-bound/introspection/CIMD tests; residual limitations are recorded
  below.
- **§12.2 security traceability**: all rows (canonicalization/namespace, binding
  propagation, token claims/lifetime, `typ`/ID-token isolation, DPoP exclusion,
  PKCE S256, live policy, grant/policy applicability, revocation ownership,
  DCR/CIMD safety, discovery path integrity, userinfo/API boundaries, consent
  isolation) have positive and negative coverage in the selected backend tests
  and acceptance matrix.
- **§12.3 lifecycle matrix**: Resource Server create/update/disable/delete-
  tombstone, scope removal, grant create/narrow/revoke/regrant, consent
  create/reduce/revoke, OAuth client create/update/disable/delete, refresh
  token rotation/revocation/expiry, access token revocation/expiry and URI
  tombstone permanence are exercised by the matrix live-policy checks and
  lifecycle tests.
- **§12.4 reviewed scenarios**: CIMD/resource-URI and client-ID collisions,
  tombstoned URI after delete, DPoP-bound client in bound mode, valid-signature
  `typ=JWT`/missing `typ` and `cnf` rejection, scope/grant change while token
  unexpired, revoked grant under `any_client`, policy `disabled` with active
  M2M grant vs `is_active=false`, consent revocation with offline token, CIMD
  metadata change/invalidation, path-prefix discovery with spoofed headers,
  multiple distinct `resource` values and user-disable vs RBAC reduction are all
  covered by the matrix and selected backend/CIMD tests.

## §13.1–§13.14 decisions

All resolved decisions are implemented and verified as summarized above:
bound lifetime (§13.1), no token `grant_id` and offline residual (§13.2),
minimal bound introspection (§13.3), DCR default `none` (§13.4), canonical
percent-encoding rules (§13.5), permanent URI registry/tombstones (§13.6),
bound DPoP exclusion (§13.7), `typ` + FastMCP wrapper (§13.8), live-policy
semantics (§13.9), path-aware discovery (§13.10), dual CIMD/DCR acceptance
including real OpenCode CIMD (§13.11), review gates/traceability (§13.12),
grant revocation tombstones (§13.13), and `client_access_policy=disabled` vs
`is_active=false` semantics (§13.14).

## Residual known issues / limitations

- **No `grant_id` cascade in v1 (§13.2):** revoking a refresh token, consent,
  grant, scope, client, user or resource makes live introspection
  `active:false` and blocks refresh/new authorization, but an already-issued
  offline JWT remains valid until its `exp` for signature-only verifiers. Use
  the default 15-minute bound lifetime and bound introspection for immediate
  liveness; this is documented in the product guide and security notes.
- **Legacy in-flight `client_credentials` migration window:** legacy M2M tokens
  minted before the reserved `client_id` claim existed remain accepted by
  AuthGlow's `/api/*` gate until their `exp`; bound/legacy M2M tokens minted
  now are rejected by that gate.
- **Client coverage:** OpenCode 2.6.7 was verified for both DCR and CIMD; MCP
  Inspector CLI and the scripted client were also verified. Other MCP clients
  (Claude Code, Claude Desktop, VS Code, Cursor) are not verified in this
  acceptance matrix, as documented in §11.4.
- **Playground Verify UI:** verified by frontend unit/component tests
  (`verifyJwt.test.ts`, `JwtDecoder.test.tsx`, playground flows) rather than
  Playwright E2E, per repository test lanes.
- **Bound refresh-revocation introspection heuristic:** because v1 has no
  `grant_id` claim, bound access-token introspection detects a revoked refresh
  chain by `(user, client, resource)` plus `revoked_at >= token.iat`; this is
  the documented v1 association for the §3.8 refresh-revocation row.
