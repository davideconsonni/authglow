# Java/Kotlin reference

Applies to JVM services and libraries (Spring, JAX-RS, Ktor, CLI apps). Contract rules
stay in `../contract.md`.

## Entrypoints and surfaces

- Annotations such as `@GetMapping`, `@PostMapping`, `@RequestMapping`, `@Path`,
  `@Scheduled`, `@Cron`, `@Command`, `@RestController`, plus `main` methods.
- Indirect entries: filters, interceptors, security configuration, message listeners,
  schedulers, `@EventListener` and framework configuration classes.

## Tracing method

- Use CodeGraph (`explore`, `node`, `callers`, `callees`, `impact`, `affected`) to follow call paths and pick targeted tests; verify each cited location in source.

- Follow route/controller -> argument validation/binding -> service -> repository/ORM ->
  transaction/event -> response and exception mapper.
- Check Spring Security filter chain, method security annotations, CORS/CSRF and
  authentication providers before judging access.
- Trace transactions (`@Transactional` propagation, rollback rules), caching and async
  executors/events separately.
- For Kotlin check coroutines, suspend functions, Flow and dispatcher/context changes.

## Failure-path prompts

- Bean validation, deserialization, type coercion and 400/422 mapping.
- Authentication/authorization filters, method security and tenant checks.
- Transaction rollback, lazy loading, optimistic locks and unique constraint errors.
- Timeouts/retries in HTTP clients, async jobs and dead-letter handling.
- Partial writes, event publication before/after commit and duplicate message handling.

## Sensitive operations

Trace permission annotations, auditing/audit events, cache annotations, notifications,
async events and rate limits on each mutating operation.

## Locators and block profile

- Profile: `java` (`.java`, `.kt`, `.kts`), brace blocks with annotation/decorator prefix
  inclusion. Explicit `lines` works for generated or unusual syntax.
- `symbol` focuses on the last qualified segment; ambiguous overloads require a range.

## Runtime probes

- Targeted JUnit/Gradle/Maven test (`./gradlew test --tests ...`, `mvn -Dtest=... test`)
  or minimal invocation; record command and observed result.

## Pitfalls

- Proxies/AOP (transactions, security, caching) change effective behavior.
- Reflection, dependency injection profiles and configuration properties alter wiring.
- Checked/unchecked exceptions and global handlers can remap failures.
