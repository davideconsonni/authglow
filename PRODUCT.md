# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

Two primary audiences of equal priority:

- **End users of client applications** — people signing in, registering, completing MFA or passkey steps, approving OAuth consent, verifying a device, and managing their own profile, security settings, sessions, and personal API keys.
- **Self-hosting operators and developers** — people installing and running AuthGlow next to their own apps. They use the admin console to manage users, OAuth clients, sessions, consents, API keys, RBAC roles and permissions, signing keys (JWK), password resets, federation providers, rate limits, webhooks, and settings, and use the OAuth Playground to exercise flows.

Both audiences use the same web application; neither is secondary.

## Product Purpose

AuthGlow is a self-hosted authentication and OAuth 2.0 / OpenID Connect platform: a ready-made login UI, a standards-based OAuth2/OIDC server, and an admin console for user and client management. It exists so developers can add sign-up, login, password reset, MFA, "Sign in with Google", passkeys, and OAuth2 tokens without building identity themselves.

Success means a developer can run AuthGlow next to their app with minimal operations overhead (file-based storage by default, no database to manage) and get both a trustworthy end-user auth experience and a capable admin console.

## Positioning

A self-hosted identity server with a complete built-in UI for both end users and operators, standards-based (OAuth 2.0 / OIDC) and file-first (no database to manage). Aimed at side projects, small-team apps, internal tools, and homelab setups; explicitly not targeting multi-region scale, complex enterprise provisioning such as SCIM, or a managed SLA — a hosted provider serves those better.

## Operating Context

- Deployed via Docker (single container: API + React SPA, or backend-only with separately hosted SPA) or self-hosted next to the developer's application.
- A public demo instance in demo mode lets visitors log in with the demo admin account and explore the admin dashboard, OAuth Playground, and security settings; data resets on restart.
- Operators configure OAuth clients in the admin console, copy integration snippets, and test flows in the Playground.
- Configuration is environment-variable driven; technical documentation and protocol flow references live in `docs/`.

## Capabilities and Constraints

- Frontend: React 19 + TypeScript + Vite SPA, Tailwind CSS, Zustand + TanStack Query, shadcn/ui-style primitives in `frontend/src/components/ui/`.
- Backend: Python 3.13 / FastAPI.
- Capabilities visible in the UI include: login, registration, password reset, email verification, MFA, passkeys, OAuth authorization and consent, device authorization verification, profile, security, sessions, API keys, and the admin surfaces listed under Users.
- OAuth2/OIDC capabilities include Authorization Code + PKCE, client credentials, refresh token rotation, introspection, revocation, logout, device grant, PAR, DPoP, and federation.
- UI language: English only (no i18n layer established).
- Target environments: desktop and mobile web browsers.
- RBAC-governed admin gating exists; terminology follows the existing product vocabulary (e.g. OAuth clients, consent, JWK keys, federation).
- The existing `DESIGN.md` ("AuthGlow Enterprise Design System v1.0") is the incumbent visual system, but the user has confirmed it is open to revision rather than a binding constraint.
- No formal product analytics or user-research data exists; decisions are grounded in the repository and documentation.

## Brand Commitments

- Product name: AuthGlow.
- Existing visual identity is documented in `DESIGN.md` as "Enterprise Design System v1.0" (Enterprise Trust, Cyber Security, Modern SaaS, AI-Native, Premium). It reflects the current look and must not be treated as immutable: visual direction may be revised.

## Evidence on Hand

- Real screenshots in `images/` (e.g. `images/01-sign-in.png`, `images/02-dashboard.png`, `images/07-playground.png`, `images/06-oauth-clients.png`, `images/10-api-keys.png`, `images/14-register.png`).
- Product documentation in `docs/product/` (flows, getting-started, guides, reference).
- `README.md` (positioning, quick start, demo instance notes), `ARCHITECTURE.md`, `DESIGN.md`.
- Working frontend in `frontend/src/` with existing pages and component tests.
- No testimonials, customer case studies, press coverage, or pricing data — none should be fabricated.

## Product Principles

1. **Two audiences, equal care.** End-user auth flows and the operator admin console are both first-class surfaces; improvements must not favor one at the expense of the other.
2. **Trustworthy by clarity.** Security-relevant moments (credentials, consent, secrets, destructive actions, session and key management) must be unambiguous and easy to verify.
3. **Low-ceremony self-hosting.** The product should feel quick to deploy, configure, and test (snippets, Playground, sensible defaults) for small teams and homelab operators.
4. **Standards-first interoperability.** OAuth2/OIDC correctness and clear interaction with standard flows take precedence over custom invention.
5. **Accessible by default.** Usable by people with different abilities and devices, to the WCAG 2.1 AA standard.

## Accessibility & Inclusion

- Required standard: **WCAG 2.1 AA**.
