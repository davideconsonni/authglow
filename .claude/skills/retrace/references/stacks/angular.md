# Angular reference

Applies to Angular apps and workspaces (`angular.json`, standalone or NgModule apps).
Read with `javascript.md` and `../contract.md`.

## Entrypoints and surfaces

- `app.routes.ts`, `*.routes.ts`, `RouterModule.forRoot/forChild` route arrays, lazy
  `loadComponent`/`loadChildren`, `<router-outlet>` layouts and route redirects.
- Components, templates, directives, pipes and services; API calls in services or HTTP
  interceptors. Check `angular.json` projects and `main.ts`/`app.config.ts` bootstrap.

## Tracing method

- Use CodeGraph (`explore`, `node`, `callers`, `callees`, `impact`, `affected`) to follow call paths and pick targeted tests; verify each cited location in source.

- Follow route -> route guards/resolvers -> component -> template events/forms ->
  service -> HttpClient/interceptor -> state/store -> navigation and UI state.
- Inspect dependency injection providers and scopes; a service implementation may vary
  by module or injection token.
- Trace reactive forms/validators, RxJS operators (switchMap, catchError, retry, share),
  subscriptions and teardown behavior.
- Interceptors alter headers, auth tokens and error handling globally; check them before
  judging request/response behavior.

## Failure-path prompts

- Form validation, async validators, dirty/touched state and submit disabling.
- `CanActivate`/`CanLoad`/`CanMatch` guards, role checks, expired sessions and redirects.
- HTTP error handlers, interceptors, retry strategies and offline handling.
- Component teardown, unsubscribed observables, race conditions in switchMap.
- Mutation failure, optimistic state, duplicate submits and navigation side effects.

## Sensitive operations

Inspect guard checks on both route and action, audit calls, store/cache updates,
notifications and whether backend authorizes the same operation.

## Locators and block profile

- Profile: `javascript` (`.ts`, `.html` is line/file evidence; `.ts` brace blocks).
- Route arrays (`path: '...'`) are pack candidates; verify component and guards before
  citing behavior. Templates are separate evidence when behavior depends on markup.

## Runtime probes

- Targeted Karma/Jest/Vitest spec or `ng test` filtered to a spec; `ng build` is not
  behavior proof. Record command and observed result.

## Pitfalls

- Standalone vs NgModule providers change active services.
- Route composition and inheritance hide guards or parent data resolvers.
- RxJS operator order determines cancellation and error behavior.
