# Stack references

Rules, evidence, failure categories, requirements and validation are defined once in
[`../contract.md`](../contract.md) and do not depend on language or framework. Files in
this directory only add specific inspection hints.

## Selection

1. Run `inventory.py` and read `modules[].packs`, `modules[].frameworks` and
   `modules[].references` for the modules in scope.
2. Always read [`generic.md`](generic.md), then each file listed in `references` for the
   scoped modules. The inventory already includes `generic.md`.
3. For a stack with no dedicated file, stay on `generic.md`: the universal `file` and
   `lines` evidence kinds and the generic line locator work for any text file.
4. Treat every pack surface as a candidate; verify it in source before citing it.

## Reference index

| Id | File | Scope |
|---|---|---|
| `generic` | [`generic.md`](generic.md) | Any language, unknown stacks, local packs/profiles |
| `python` | [`python.md`](python.md) | Python scripts, web and task frameworks |
| `javascript` | [`javascript.md`](javascript.md) | JavaScript/TypeScript modules, routes, CLIs, workers |
| `node` | [`node.md`](node.md) | Node.js server frameworks and npm workspaces |
| `react` | [`react.md`](react.md) | React components, routing, state and API calls |
| `angular` | [`angular.md`](angular.md) | Angular routes, guards, services, interceptors and templates |
| `next` | [`nextjs.md`](nextjs.md) | Next.js App/Pages routes, server actions and API handlers |
| `vue` | [`vue.md`](vue.md) | Vue components, router, stores and API calls |
| `java` | [`java-kotlin.md`](java-kotlin.md) | Java and Kotlin services, annotations, Spring/JAX-RS |
| `go` | [`go.md`](go.md) | Go handlers, services, CLI and background jobs |
| `ruby` | [`ruby.md`](ruby.md) | Ruby/Rails controllers, routes, models, jobs |
| `php` | [`php.md`](php.md) | PHP/Laravel/Symfony routes, controllers, commands |
| `dotnet` | [`dotnet.md`](dotnet.md) | C#/ASP.NET controllers, minimal APIs, hosted services |
| `rust` | [`rust.md`](rust.md) | Rust handlers, services, CLI and async tasks |
| `c` | [`c-cpp.md`](c-cpp.md) | C/C++ programs, libraries and build targets |
| `swift` | [`swift.md`](swift.md) | Swift apps, Vapor routes and package entrypoints |
| `elixir` | [`elixir.md`](elixir.md) | Elixir/Phoenix routes, contexts, workers, migrations |
| `dart` | [`dart-flutter.md`](dart-flutter.md) | Dart/Flutter apps, navigation and services |
| `shell` | [`shell.md`](shell.md) | Shell scripts, functions and scheduled jobs |

## Adding a language or framework

- Add or extend a declarative pack in `<skill>/scripts/packs/` or
  `<root>/.retrace/packs/*.json`; set `reference` to a file in this directory.
- Add or override locator behavior in `<skill>/scripts/profiles/` or
  `<root>/.retrace/profiles/*.json` (same schema as shipped profiles).
- Keep this file structure: entrypoints, tracing method, failure prompts, sensitive
  operations, locators, runtime probes, pitfalls. Never restate contract rules.
- Add a fixture test for the new pack and a reference-existence check.
