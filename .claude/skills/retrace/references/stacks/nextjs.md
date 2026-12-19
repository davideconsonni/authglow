# Next.js reference

Applies to Next.js apps (App Router and Pages Router). Read with `react.md`,
`javascript.md` and `../contract.md`.

## Entrypoints and surfaces

- File routes: `app/**/page.tsx`, `route.ts`, `layout.tsx`, dynamic segments,
  `pages/**`, `pages/api/**`, middleware and server actions.
- Pack file surfaces list `app/route` and `pages/api` candidates; enumerate `page`,
  `layout`, `loading`, `error`, `not-found` and parallel/intercepting routes manually.

## Tracing method

- Use CodeGraph (`explore`, `node`, `callers`, `callees`, `impact`, `affected`) to follow call paths and pick targeted tests; verify each cited location in source.

- Follow URL -> layout/page/route handler -> server/client boundary -> data fetching
  (`fetch`, server actions, loaders) -> auth/session helpers -> rendering/caching.
- Check server vs client components: hooks/events only run client-side, secrets only
  server-side; verify where validation and authorization actually run.
- Trace caching/revalidation directives, cookies/headers, redirects and streaming.
- Link client API calls to route handlers or external services only after verifying both.

## Failure-path prompts

- Request/route param parsing, schema validation and error boundaries.
- Middleware auth, session expiry, CSRF/server-action checks and authorization.
- Data fetch failures, timeouts, retries, cache revalidation failures.
- Mutation revalidation, optimistic updates, partial failures and redirect behavior.
- Streaming/suspense errors, layout errors and fallback rendering.

## Sensitive operations

Check server actions/route handlers for permission checks, audit, cache invalidation,
notifications and external calls; never assume client checks enforce security.

## Locators and block profile

- Profile: `javascript` (`.ts`, `.tsx`, `.js`, `.jsx`, brace blocks).
- File surfaces from the `javascript` pack list route files; cite handler function or
  explicit lines for the route behavior.

## Runtime probes

- Targeted Vitest/Jest/Playwright spec or direct route handler invocation; `next build`
  is build verification, not behavior proof. Record command and result.

## Pitfalls

- Server/client component boundaries and caching directives change behavior.
- Middleware matchers and route group layouts alter applicable guards.
- Dynamic route params and search params are parsed differently per page.
