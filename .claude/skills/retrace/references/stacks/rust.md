# Rust reference

Applies to Rust services, CLIs, libraries and workers. Contract rules stay in
`../contract.md`.

## Entrypoints and surfaces

- Attribute route macros (`#[get]`, actix/axum route calls), `main` functions, clap
  command declarations/subcommands, background tasks and consumers.
- Inspect `Cargo.toml` workspace members, features and binaries to locate modules.

## Tracing method

- Use CodeGraph (`explore`, `node`, `callers`, `callees`, `impact`, `affected`) to follow call paths and pick targeted tests; verify each cited location in source.

- Follow entrypoint -> extractors/middleware -> handler -> service -> repository/client
  -> response and error conversion.
- Trace ownership/borrowing, async tasks, `spawn`, channels, cancellation and drop
  guards; check error enums and `IntoResponse`/error mappings.
- Trace database transactions, ORM/query builder callbacks and retry layers.

## Failure-path prompts

- Deserialization/extractor rejection, validation and error response mapping.
- Auth middleware/extractors, claims/token validation and tenant checks.
- Timeouts, cancellation, retry crates, connection pool errors.
- Transaction rollback, partial writes, unique constraints and race conditions.
- Backpressure, duplicate messages and async task failures.

## Sensitive operations

Inspect permission checks, audit logging, cache invalidation, notifications, task
spawning and rate limiting on each mutation.

## Locators and block profile

- Profile: `rust` (`.rs`), brace blocks; attribute prefixes (`#[...]`) included.
- Route macros/registrations are pack candidates; verify full route and handler.

## Runtime probes

- Targeted `cargo test name` or minimal binary invocation; record command and observed
  result.

## Pitfalls

- Feature flags and workspace crates change compiled behavior.
- Macros generate code invisible to plain source search; cite macro invocation and
  explain generated behavior `[inferred]` when needed.
- Trait implementations can dispatch behavior far from the call site.
