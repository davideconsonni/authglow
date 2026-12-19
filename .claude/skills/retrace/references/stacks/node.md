# Node.js server reference

Applies to server-side JavaScript/TypeScript (Express, Fastify, NestJS, Koa, Hono,
custom HTTP servers, workers). Contract rules stay in `../contract.md`.

## Entrypoints and surfaces

- HTTP route registration (`app.get`, `fastify.route`, controller decorators), GraphQL/
  RPC handlers, CLI commands, queue consumers, cron workers and npm scripts.
- Check `package.json` `main`/`bin`/`scripts`, framework bootstrap files, middleware
  registration and plugin registration order.

## Tracing method

- Use CodeGraph (`explore`, `node`, `callers`, `callees`, `impact`, `affected`) to follow call paths and pick targeted tests; verify each cited location in source.

- Follow request -> middleware/guards/interceptors -> controller/handler -> service ->
  repository/ORM/driver -> response/error mapper.
- Trace validation and serialization schemas explicitly; they often transform input and
  strip or rename fields.
- For NestJS inspect module providers, dependency injection tokens, guards, pipes,
  interceptors and exception filters.

## Failure-path prompts

- Body/query/params validation, content types and size limits.
- Auth middleware vs route-level guards; unauthenticated and forbidden responses.
- Database errors, connection pool exhaustion, dependency timeouts and circuit breakers.
- Transaction boundaries, ORM hooks/callbacks, partial writes and retries.
- Duplicate requests, idempotency, locks and race conditions in job consumers.

## Sensitive operations

Inspect audit middleware/events, cache invalidation, email/queue dispatch, webhook
delivery, file writes and rate-limit configuration for each mutation.

## Locators and block profile

- Profile: `javascript` (brace blocks). Symbol/route locators resolve the enclosing
  function/handler; ambiguous names require `lines`.
- `package.json` scripts/bins are indexed as CLI/entrypoint candidates; verify the
  actual script target.

## Runtime probes

- Targeted test command from `package.json`, `node`/`tsx` minimal invocation or HTTP
  request against a started app. Record command and observed result.

## Pitfalls

- Middleware order is behavior; global error handlers can mask domain errors.
- Environment-based config and initialization hooks may change defaults.
- Compiled `dist/`, bundled output and generated clients are not authoritative.
