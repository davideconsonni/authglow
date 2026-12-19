# Vue reference

Applies to Vue 3/Vue 2 apps (Vue Router, Pinia/Vuex, Vite). Read with `javascript.md`
and `../contract.md`.

## Entrypoints and surfaces

- Router files (`createRouter`, route arrays with `path`, `component`, `beforeEnter`),
  app bootstrap (`main.ts`), layouts, pages and components.
- API calls in composables/services/stores; check `package.json` dependencies to confirm
  framework and store libraries.

## Tracing method

- Use CodeGraph (`explore`, `node`, `callers`, `callees`, `impact`, `affected`) to follow call paths and pick targeted tests; verify each cited location in source.

- Follow route -> route guards -> component setup/options -> props/emit/state ->
  composables/stores -> API client -> navigation and rendering.
- Check lifecycle hooks, watchers and computed dependencies; template directives
  (`v-if`, `v-for`, `v-model`) affect observable behavior.
- Trace Pinia/Vuex actions and mutations, persist plugins and error handling.

## Failure-path prompts

- Form/input validation and submit guards.
- Route guards, token expiry, role checks and redirects.
- API errors, retries, loading/error UI and optimistic state.
- Watcher loops, race conditions in async setup and component teardown.
- Store rollback, duplicate actions and navigation failures.

## Sensitive operations

Check permission checks in guards/components and backend enforcement; trace audit,
cache/store invalidation and notification side effects.

## Locators and block profile

- Profile: `javascript` (`.vue`, `.ts`, `.js`; brace blocks; `.vue` blocks are heuristic).
- Route arrays are pack candidates; verify component, guard and store paths manually.

## Runtime probes

- Targeted Vitest/component spec or minimal app interaction; build/typecheck is not
  behavior proof. Record command and observed result.

## Pitfalls

- `<script setup>` macros, auto-imports and reactivity unwrapping change behavior.
- Global guards/plugins and route meta fields compose across files.
- Nuxt conventions differ; inspect generated routes and server handlers explicitly.
