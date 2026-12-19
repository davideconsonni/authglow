# React reference

Applies to React web apps (React Router, Vite/CRA, component libraries). Read with
`javascript.md` and `../contract.md`.

## Entrypoints and surfaces

- App bootstrap (`main.tsx`, `index.tsx`), route declarations (`<Route path=...>`,
  `createBrowserRouter`, route objects, lazy routes), pages/screens and modals.
- Detect surfaces from route tables and navigation calls, not only from filenames.
- API calls live in hooks/services/fetch wrappers; verify the backend endpoint separately.

## Tracing method

- Use CodeGraph (`explore`, `node`, `callers`, `callees`, `impact`, `affected`) to follow call paths and pick targeted tests; verify each cited location in source.

- Follow route -> component tree -> hooks/state/context -> effects (queries/mutations) ->
  API client -> cache/store updates -> navigation and rendering.
- Check route guards, auth providers, error/loading boundaries and suspense fallbacks.
- Trace form input, client validation, submission, error mapping and optimistic updates.
- Distinguish shared hooks/services from component-local state; note stale-closure or
  effect-triggered side effects.

## Failure-path prompts

- Form validation, disabled states, controlled inputs and rejected promises.
- Auth redirects/guards, expired tokens, logout on 401 and forbidden screens.
- Loading/error boundaries, retries, query cancellation and timeouts.
- Mutation failures, cache rollback, duplicate submits and optimistic update conflicts.
- Effects scheduled on mount/route change, cleanup and concurrent renders.

## Sensitive operations

Check protected UI actions for permission checks, mutation side effects, cache
invalidation, analytics/notifications and whether the backend enforces the same rule.

## Locators and block profile

- Profile: `javascript` (`.tsx`, `.jsx`, `.ts`, `.js`, brace blocks).
- `<Route path=...>` and route-object `path:` entries are candidates; resolve the
  component and its hooks before writing behavior evidence.

## Runtime probes

- Targeted component/unit test (Vitest/Jest Testing Library) or build/typecheck is not
  behavior proof; prefer a targeted test or minimal rendered interaction. Record command
  and result.

## Pitfalls

- Context providers and route layouts change effective permissions and data scope.
- Memoization/caching can hide refetch behavior.
- Class components, legacy lifecycle methods and custom wrappers need explicit tracing.
