# Conformance

> **Not officially certified by the OpenID Foundation.** AuthGlow has been
> self-tested against the OpenID Foundation conformance suite. Official
> certification requires a separate submission through
> [certification.openid.net](https://certification.openid.net).

## OpenID Connect Core Basic OP (self-test)

| | |
|---|---|
| **Specification profile** | OpenID Connect Core 1.0 - Basic OP |
| **Test plan** | `oidcc-basic-certification-test-plan` (35 modules) |
| **Suite** | OpenID Foundation Conformance Suite v5.3.6, self-hosted (dev mode) |
| **Tested revision** | `196434e` (`fix/oidc-conformance`) |
| **Date** | 2026-12-30 |
| **Result** | **30 PASSED, 4 REVIEW, 1 SKIPPED, 0 WARNING, 0 FAILED** |

`REVIEW` and `SKIPPED` are accepted outcomes for this profile; there are no
failed or interrupted modules.

### Configuration used for the run

The conformance stack ran locally in podman with issuer
`http://authglow:8080`. To let the test plan exercise the protocol without
changing production defaults, the conformance-only deployment used:

- `ENFORCE_PKCE=false` and `require_pkce=false` on the registered test clients
  (the Basic OP plan intentionally omits PKCE in some tests)
- `OAUTH2_STATE_MIN_LENGTH=10` (the suite sends 10-character `state` values)
- `DEMO_MODE=true` with the seeded demo admin profile
- `CORS_ALLOWED_ORIGINS=http://authglow:8080`

Production defaults are unchanged: PKCE enforcement is on and
`OAUTH2_STATE_MIN_LENGTH` defaults to 16.

### Module results

| Module | Result |
|---|---|
| `oidcc-server` | PASSED |
| `oidcc-response-type-missing` | PASSED |
| `oidcc-userinfo-get` | PASSED |
| `oidcc-userinfo-post-header` | PASSED |
| `oidcc-userinfo-post-body` | PASSED |
| `oidcc-ensure-request-without-nonce-succeeds-for-code-flow` | PASSED |
| `oidcc-scope-profile` | PASSED |
| `oidcc-scope-email` | PASSED |
| `oidcc-scope-address` | PASSED |
| `oidcc-scope-phone` | PASSED |
| `oidcc-scope-all` | PASSED |
| `oidcc-alternate-happy-flow` | PASSED |
| `oidcc-display-page` | PASSED |
| `oidcc-display-popup` | PASSED |
| `oidcc-prompt-login` | REVIEW |
| `oidcc-prompt-none-not-logged-in` | PASSED |
| `oidcc-prompt-none-logged-in` | PASSED |
| `oidcc-max-age-1` | REVIEW |
| `oidcc-max-age-10000` | PASSED |
| `oidcc-ensure-request-with-unknown-parameter-succeeds` | PASSED |
| `oidcc-id-token-hint` | PASSED |
| `oidcc-login-hint` | PASSED |
| `oidcc-ui-locales` | PASSED |
| `oidcc-claims-locales` | PASSED |
| `oidcc-ensure-request-with-acr-values-succeeds` | PASSED |
| `oidcc-codereuse` | PASSED |
| `oidcc-codereuse-30seconds` | PASSED |
| `oidcc-ensure-registered-redirect-uri` | REVIEW |
| `oidcc-ensure-post-request-succeeds` | PASSED |
| `oidcc-server-client-secret-post` | PASSED |
| `oidcc-unsigned-request-object-supported-correctly-or-rejected-as-unsupported` | SKIPPED |
| `oidcc-claims-essential` | PASSED |
| `oidcc-ensure-request-object-with-redirect-uri` | REVIEW |
| `oidcc-refresh-token` | PASSED |
| `oidcc-ensure-request-with-valid-pkce-succeeds` | PASSED |

### Notes on non-PASSED modules

**REVIEW** - the automated checks passed; the official certification UI would
require manual screenshot evidence for these four modules:

- `oidcc-prompt-login`: the server asks the user to log in a second time when
  `prompt=login` is sent.
- `oidcc-max-age-1`: the server asks the user to log in again when `max_age`
  has elapsed.
- `oidcc-ensure-registered-redirect-uri`: the invalid `redirect_uri` error page
  is shown.
- `oidcc-ensure-request-object-with-redirect-uri`: the invalid `redirect_uri`
  error page is shown for a request object.

**SKIPPED** - AuthGlow does not implement JAR (request objects by value) and
advertises `request_parameter_supported: false` and
`request_uri_parameter_supported: false` in discovery. A `request=` parameter
is rejected with `request_not_supported` as allowed by OIDC Core 1.0
section 3.1.2.6. PAR (RFC 9126) is supported instead.

### Reproducing the run

The local stack, client registration, Playwright login automation and runner are
kept in [`.claude/skills/oidf-conformance/`](.claude/skills/oidf-conformance/SKILL.md).
These results are a self-test only and are not submitted to the OpenID
Foundation.
