# .NET/C# reference

Applies to C#/ASP.NET services, libraries, consoles and hosted services. Contract rules
stay in `../contract.md`.

## Entrypoints and surfaces

- Attribute routes (`[HttpGet]`, `[Route]`), minimal API mappings (`MapGet`, `MapPost`),
  controller actions, `Main` entrypoints, `BackgroundService`/`IHostedService`, workers,
  CLI commands and scheduled jobs.

## Tracing method

- Use CodeGraph (`explore`, `node`, `callers`, `callees`, `impact`, `affected`) to follow call paths and pick targeted tests; verify each cited location in source.

- Follow middleware pipeline -> routing -> model binding/validation -> controller/
  endpoint/action -> service -> EF Core/repository -> response and problem details.
- Check authentication/authorization attributes, policies, filters and CORS order.
- Trace `DbContext` change tracking, transactions, interceptors, EF hooks and async
  cancellation tokens.
- For background services inspect hosted service lifetimes, scopes and queue consumption.

## Failure-path prompts

- Model validation, JSON binding, `ProblemDetails` and status code mapping.
- Authentication/authorization policies, roles, claims and tenant filters.
- EF transaction rollback, unique constraints, concurrency tokens and partial saves.
- HTTP client timeouts/retries/polly policies, cancellation tokens and rate limits.
- Duplicate messages, retries and idempotency.

## Sensitive operations

Inspect authorization policies, audit/event logging, cache invalidation, notifications,
background queue dispatch and rate limiting on every mutation.

## Locators and block profile

- Profile: `dotnet` (`.cs`), brace blocks; line-start attributes (`[...]`) are included.
- Attribute routes are pack candidates; match controller prefix plus action route.

## Runtime probes

- Targeted `dotnet test --filter ...` or minimal invocation; record command and observed
  result. Build success is not behavior proof.

## Pitfalls

- DI lifetimes (singleton/scoped/transient) change state and concurrency behavior.
- Filters, middleware and global exception handlers can reshape failures.
- Async voids, fire-and-forget tasks and background services escape request lifetimes.
