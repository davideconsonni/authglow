# Generic stack reference

Use for any language or framework not covered by a dedicated reference, and as a reminder
of the universal method. `../contract.md` remains authoritative.

## Entrypoints and surfaces

- Use `inventory.json` modules, manifests, shebang entrypoints and pack candidates as
  leads only. For an unknown stack, find entrypoints by reading build files, executable
  scripts, top-level functions named `main`/`start`/`run`, and deployment config.
- If manifests are missing, modules fall back to top-level source directories. Identify
  the real build boundary from imports, package files and CI/deployment files.

## Tracing method

- Use CodeGraph (`explore`, `node`, `callers`, `callees`, `impact`, `affected`) to follow call paths and pick targeted tests; verify each cited location in source.

- Start from a user-visible capability or external trigger: HTTP/GraphQL/RPC route, CLI
  command, job, event consumer, migration or startup hook.
- Follow the call chain through handlers, domain logic, persistence, external calls and
  observers. Record preconditions, state transitions, side effects and limits.
- Mark indirect reasoning `[inferred]`; never infer runtime behavior without execution.

## Failure-path prompts

- Input: parser, schema validation, type checks, encoding, size limits, defaults.
- Auth: authentication, authorization, tenant/ownership checks and ordering.
- Dependencies: errors, retries, fallbacks, circuit breakers, missing configuration.
- Timeouts: client/server deadlines, cancellation, retry windows, backoff.
- Partial work: multi-step writes, transactions, compensation, orphan recovery.
- Concurrency: locks, optimistic versions, uniqueness constraints, races.
- Side effects: queues, emails, webhooks, files, callbacks and their failures.

## Sensitive operations

Check every create/update/delete/revoke/rotate operation for permission source, audit
event, cache/index invalidation, notification, async continuation and rate limit.

## Locators and block profile

- Prefer `lines` (`START-END`) or `file` when no profile fits; they work for any text.
- A project can add `.retrace/profiles/<id>.json` with `block` set to `indent`, `brace`,
  `end_keyword` or `line` plus `definition_patterns`; it overrides a shipped profile by
  `id` or adds a new extension mapping.
- Without a specific profile, the generic line profile resolves a unique definition or
  token line; ambiguous symbols require an explicit line range.

## Runtime probes

- Prefer the project's own targeted test or a minimal CLI/HTTP invocation. Record the
  exact command and observed output. Do not invent a result.

## Pitfalls

- Generated, vendored and minified files are not behavior evidence.
- Build metadata is not runtime behavior; inspect the executed path.
- A frontend call and backend endpoint are linked only after verifying both locations.
