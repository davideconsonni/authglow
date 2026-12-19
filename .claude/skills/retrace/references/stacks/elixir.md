# Elixir reference

Applies to Elixir/Phoenix apps, libraries, Mix tasks and OTP services. Contract rules
stay in `../contract.md`.

## Entrypoints and surfaces

- Phoenix routes (`get`, `post`, `live`), controllers, LiveView modules, contexts,
  Oban workers, Mix tasks, GenServers/Supervisors, migrations and channels.
- Inspect `mix.exs` dependencies/application supervision tree for started processes.

## Tracing method

- Use CodeGraph (`explore`, `node`, `callers`, `callees`, `impact`, `affected`) to follow call paths and pick targeted tests; verify each cited location in source.

- Follow endpoint/router pipeline (plugs) -> controller/LiveView -> context -> Ecto
  Repo/transaction -> changeset/events/jobs -> response or socket update.
- Trace message passing between processes, supervisors/restarts, Oban queues/retries
  and PubSub broadcasts.
- Check Ecto changesets, `Multi`, constraints, preloads and transaction boundaries.

## Failure-path prompts

- Changeset validation, cast/params errors and 400/422 responses.
- Plugs/authentication (Guardian/Pow), LiveView mount authorization and tenant scope.
- Ecto constraint errors, transaction rollback and partial Multi steps.
- Oban retries, duplicate jobs, timeouts and process crashes/restarts.
- PubSub ordering, socket disconnects and broadcast failures.

## Sensitive operations

Inspect authorization plugs, audit events, cache/ETS invalidation, PubSub/notifications,
job enqueueing and rate limits on each mutation.

## Locators and block profile

- Profile: `elixir` (`.ex`, `.exs`), `end_keyword` blocks with `#` comments and
  one-line `, do:` definitions.
- Routes/Oban/Mix patterns are candidates; cite exact module/function lines.

## Runtime probes

- Targeted `mix test path:line` or `mix run`/`mix <task>` invocation; record command and
  observed result.

## Pitfalls

- Plug pipelines and router scopes determine middleware order and authorization.
- Processes and async messages make effects indirect; mark inference clearly.
- LiveView connected vs disconnected mount behaves differently.
