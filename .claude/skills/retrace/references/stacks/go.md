# Go reference

Applies to Go services, CLIs, workers and libraries. Contract rules stay in
`../contract.md`.

## Entrypoints and surfaces

- `func main`, HTTP router registrations (`HandleFunc`, `.GET/.POST`), gRPC/RPC handlers,
  Cobra commands, cron callbacks and message consumers.
- Check middleware chains, framework bootstrap, signal handling and `init()`/config
  loading for indirect entry behavior.

## Tracing method

- Use CodeGraph (`explore`, `node`, `callers`, `callees`, `impact`, `affected`) to follow call paths and pick targeted tests; verify each cited location in source.

- Follow handler -> middleware -> service/usecase -> repository/driver -> response and
  error mapping. Follow interface implementations to the concrete type.
- Trace goroutines, channels, `context.Context` cancellation/deadlines and `defer`
  cleanup, especially around writes and external calls.
- Check struct tags and validation, JSON decoding and error wrapping.

## Failure-path prompts

- Decode/validate, required fields, defaults and malformed payloads.
- Auth middleware, token parsing, permission checks and tenant isolation.
- Context cancellation/timeouts, HTTP client deadlines, retries and backoff.
- Partial writes, transaction handling, `defer` rollback, unique constraints.
- Goroutine leaks/races, duplicate delivery and idempotency.

## Sensitive operations

Inspect authorization middleware, audit calls, cache invalidation, event/queue
publication, notifications and rate-limit middleware for each mutation.

## Locators and block profile

- Profile: `go` (`.go`), brace blocks for functions/methods/types.
- Routes registered on variables/routers are pack candidates; verify the handler
  function and middleware before citing.

## Runtime probes

- `go test ./path -run TestName` or minimal `go run`/HTTP invocation; record command and
  observed result.

## Pitfalls

- Interfaces and embedding resolve behavior across files; trace the concrete method.
- `defer` order, error shadowing and context cancellation alter observable outcomes.
- Code generation (`go generate`) and build tags may select different files.
