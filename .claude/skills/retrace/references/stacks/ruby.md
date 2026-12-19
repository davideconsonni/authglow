# Ruby reference

Applies to Ruby/Rails apps, gems, scripts and workers. Contract rules stay in
`../contract.md`.

## Entrypoints and surfaces

- Rails `config/routes.rb` route lines, controllers, jobs (`ApplicationJob`,
  `Sidekiq::Job`), Rake tasks, scripts and `OptionParser`/`Thor` CLIs.
- Indirect entries: middleware, `before_action`, concerns, callbacks, observers,
  ActiveJob adapters and scheduled tasks.

## Tracing method

- Use CodeGraph (`explore`, `node`, `callers`, `callees`, `impact`, `affected`) to follow call paths and pick targeted tests; verify each cited location in source.

- Follow route -> controller filters -> action -> service/model -> callbacks/transactions
  -> jobs/mailers -> response/render/redirect.
- Check strong parameters, validations, scopes, callbacks and `after_commit` hooks.
- Trace Active Record transactions, locking, dirty state and association loading.
- For plain Ruby follow `require` graph and module mixins.

## Failure-path prompts

- Strong parameters, model validations, 422/400 rendering.
- Authentication/authorization (Devise, Pundit/CanCan), CSRF and before_action order.
- Exceptions/rescue, transaction rollback and callback failures.
- Job retries, uniqueness, duplicate webhooks and partial writes.
- Concurrency, locking and callback side effects.

## Sensitive operations

Inspect authorization checks, audit gems/events, cache invalidation, mailer/job
dispatch, file uploads and rate limits on each mutation.

## Locators and block profile

- Profile: `ruby` (`.rb`, `.rake`), `end_keyword` blocks with `#` comments.
- `symbol` resolves methods/classes/modules including `self.method`; ambiguous names
  require `lines`.

## Runtime probes

- Targeted RSpec/Minitest (`bundle exec rspec path:line`, `bin/rails test path:line`)
  or `rails runner`/minimal script. Record command and observed result.

## Pitfalls

- Active Record callbacks and `after_commit` vs `after_save` timing change effects.
- Concerns, prepend/include order and monkeypatches alter method resolution.
- Route `resources`/namespaces expand to multiple endpoints; trace the actual action.
