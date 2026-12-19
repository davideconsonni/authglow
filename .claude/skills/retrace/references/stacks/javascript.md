# JavaScript/TypeScript reference

Base reference for JS/TS repositories; read `node.md`, `react.md`, `angular.md`,
`nextjs.md` or `vue.md` when detected. Contract rules stay in `../contract.md`.

## Entrypoints and surfaces

- Server route declarations (`app.get('/x')`, routers, framework decorators), CLI
  commands (commander/yargs/oclif), workers/queues/cron and `package.json` scripts/bins.
- Angular route arrays, React `<Route>`/route objects, Next file routes and Vue router
  files are candidate surfaces; verify each against the component or handler.
- Entry files may be `main.ts`, `index.js`, `server.ts`, framework config or workspace
  scripts.

## Tracing method

- Use CodeGraph (`explore`, `node`, `callers`, `callees`, `impact`, `affected`) to follow call paths and pick targeted tests; verify each cited location in source.

- Follow import graph from entry/module bootstrap -> router/controller -> service ->
  data layer/external client. Check middleware, interceptors, validation and error
  handlers in order.
- For TypeScript, inspect compiled config only as support; source behavior wins.
- Distinguish browser code from server code; do not link frontend calls to backend
  endpoints without verifying both sides.

## Failure-path prompts

- Schema/validation libraries, coercion, null/undefined paths and rejected promises.
- Auth middleware, guards, token refresh, CSRF/cookies.
- Timeouts, `AbortController`, retry/backoff, rate limits and unhandled rejections.
- Transactions, partial multi-step writes, idempotency keys and optimistic updates.
- Race conditions in shared state, event emitters and websocket handlers.

## Sensitive operations

Trace authorization checks, audit logging, cache/store invalidation, notifications,
background jobs and file/network side effects for every state-changing path.

## Locators and block profile

- Profile: `javascript` (`.js`, `.jsx`, `.ts`, `.tsx`, `.mjs`, `.cjs`, `.vue`, `.svelte`),
  brace blocks; decorators/annotations are included.
- `*.routes.ts`, `app.routes.ts`, `<Route path=...>` and server route calls are pack
  patterns; verify route-to-component/handler mapping manually.

## Runtime probes

- `npm/pnpm/yarn test -- <path>`, targeted `vitest`, `node`/`tsx` script or minimal HTTP
  call. Record exact command and result.

## Pitfalls

- Bundler aliases, generated clients, transpilation and tree-shaking hide real paths.
- Dynamic imports, lazy routes and dependency injection defer behavior.
- Angular and React route tables can be composed across files.
