# Swift reference

Applies to Swift apps, packages, CLIs and server frameworks (Vapor, Hummingbird).
Contract rules stay in `../contract.md`.

## Entrypoints and surfaces

- `@main`, `@UIApplicationMain`, `func main`, Vapor route registrations (`app.get(...)`),
  SwiftUI app/scene entrypoints, CLI commands and background tasks.
- Inspect `Package.swift` targets and dependencies to locate modules and executables.

## Tracing method

- Use CodeGraph (`explore`, `node`, `callers`, `callees`, `impact`, `affected`) to follow call paths and pick targeted tests; verify each cited location in source.

- Follow entrypoint/scene -> route or view -> view model/service -> data layer/network
  client -> state updates and error handling.
- Trace async/await tasks, actors, task groups and cancellation; check delegate/data
  source callbacks and Combine pipelines.
- For Vapor inspect middleware, content decoding, authentication and error middleware.

## Failure-path prompts

- Decoding/validation, optionals and thrown errors.
- Auth middleware/guards, token expiry and permission checks.
- Network errors, timeouts, retries and offline state.
- Persistence/Core Data/transaction failures, partial writes and migrations.
- Task cancellation, race conditions, duplicate submissions and background refresh.

## Sensitive operations

Inspect authorization, audit logging, cache invalidation, notifications, background
tasks and rate limits on each mutation.

## Locators and block profile

- Profile: `swift` (`.swift`), brace blocks; attribute prefixes (`@`) included.
- Route registrations and entrypoint attributes are pack candidates.

## Runtime probes

- Targeted `swift test --filter ...` or minimal executable invocation; record command
  and observed result.

## Pitfalls

- Property wrappers, result builders and macros hide behavior.
- Actor isolation and MainActor hops affect ordering and races.
- Conditional compilation (`#if`) and package traits select different code.
