# PHP reference

Applies to PHP apps (Laravel, Symfony, plain PHP) and CLIs. Contract rules stay in
`../contract.md`.

## Entrypoints and surfaces

- Laravel routes (`Route::get/post/...`), Artisan commands, Symfony console commands,
  controllers, middleware, jobs/queues, events/listeners and scheduled tasks.
- File migrations in `database/migrations` and framework bootstrap/config files.
- For plain PHP inspect public front controllers, routers and `index.php`.

## Tracing method

- Use CodeGraph (`explore`, `node`, `callers`, `callees`, `impact`, `affected`) to follow call paths and pick targeted tests; verify each cited location in source.

- Follow route -> middleware -> controller/action -> form request/validator -> service/
  model/repository -> events/jobs -> response.
- Check service container bindings/providers, facades, gates/policies and middleware
  order; they determine effective implementation and permissions.
- Trace Eloquent/Doctrine model events, transactions, observers and queued jobs.

## Failure-path prompts

- Validation errors, mass assignment and malformed requests.
- Auth middleware, gates/policies, CSRF, session expiry and tenant scoping.
- Exceptions, transaction rollback, failed queued jobs and retries.
- Timeouts in HTTP clients/queues, duplicate jobs and idempotency.
- File uploads, side effects and callback failures.

## Sensitive operations

Check policies/gates, audit/activity logging, cache invalidation, notifications, queued
continuations and rate limits on each state change.

## Locators and block profile

- Profile: `php` (`.php`), brace blocks with attribute prefix support.
- Routes and Artisan commands are pack candidates; verify controller/command target.

## Runtime probes

- Targeted PHPUnit/Pest (`vendor/bin/phpunit --filter ...`) or `php artisan` command.
  Record command and observed result.

## Pitfalls

- Service providers, facades and middleware aliases alter runtime wiring.
- Model observers/events fire at different transaction stages.
- Framework helpers and magic properties hide queries and side effects.
