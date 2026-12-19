# Dart/Flutter reference

Applies to Dart packages, Flutter apps and Dart server/CLI code. Contract rules stay in
`../contract.md`.

## Entrypoints and surfaces

- `main()` entrypoints, Flutter app/widget entrypoints, navigation routes, named routes,
  `onGenerateRoute`, router packages, common server route registrations, isolates and
  platform channels.
- Inspect `pubspec.yaml` dependencies/assets and platform folders for plugin behavior.

## Tracing method

- Use CodeGraph (`explore`, `node`, `callers`, `callees`, `impact`, `affected`) to follow call paths and pick targeted tests; verify each cited location in source.

- Follow entrypoint/widget -> state management (setState/Bloc/Riverpod/Provider) ->
  service/repository -> HTTP/storage/platform plugin -> UI/navigation effect.
- Trace lifecycle (`initState`, dispose), streams/futures, error builders and retry
  logic; check platform-specific implementations.

## Failure-path prompts

- Form validation, parsing, null safety and async errors.
- Auth guards, token storage/expiry and permission denied handling.
- Network errors, timeouts, retries and offline caching.
- State mutation failure, optimistic UI, duplicate submits and lifecycle races.
- Platform channel failures, notifications and background isolate issues.

## Sensitive operations

Inspect permission checks, secure storage, audit/analytics, cache invalidation,
notifications and background work for each mutation; verify server enforcement too.

## Locators and block profile

- Profile: `dart` (`.dart`), brace blocks with annotation prefix support.
- Route registrations/entrypoints are pack candidates; Flutter navigation often
  bypasses string routes, so search widget constructors and router configuration.

## Runtime probes

- Targeted `flutter test path` / `dart test path` or minimal CLI invocation; record
  command and observed result.

## Pitfalls

- Widget rebuilds, lifecycle and stream subscriptions can trigger repeated effects.
- Platform plugins behave differently across Android/iOS/web/desktop.
- Code generation (freezed/json_serializable) hides model/validation behavior; cite
  generated source only as support, not primary behavior.
