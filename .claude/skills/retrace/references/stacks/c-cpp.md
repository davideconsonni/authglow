# C/C++ reference

Applies to C/C++ programs, libraries, embedded targets and native modules. Contract
rules stay in `../contract.md`.

## Entrypoints and surfaces

- `main` functions, exported library symbols, constructors/init hooks, plugin entry
  points, signal handlers and build targets from `CMakeLists.txt`, `Makefile` or
  `meson.build`.
- Identify binaries/libraries and configuration from the build system; check preprocessor
  macros for compiled variants.

## Tracing method

- Use CodeGraph (`explore`, `node`, `callers`, `callees`, `impact`, `affected`) to follow call paths and pick targeted tests; verify each cited location in source.

- Follow entrypoint/caller -> dispatch table/callback -> function chain -> data
  structures -> I/O, memory and external libraries -> return/error codes.
- Track ownership, lifetimes, allocation/free pairs, buffer boundaries and error
  propagation (`errno`, return codes, exceptions in C++).
- Inspect compile-time configuration (`#ifdef`), feature flags and linked libraries.

## Failure-path prompts

- Input parsing, bounds/length checks, null pointers and integer overflow.
- Authentication/authorization checks and privileged operations.
- Allocation failures, I/O errors, dependency/library failures.
- Blocking calls, timeouts, cancellation and signal interruption.
- Partial writes, rollback/cleanup, leaks, double free and concurrency races.

## Sensitive operations

Trace permission checks, logging/audit, cache invalidation, notifications, async work
and rate limits; inspect privileged file/network/syscall operations.

## Locators and block profile

- Profile: `c` (`.c`, `.h`, `.cc`, `.cpp`, `.cxx`, `.hpp`, `.hh`, `.hxx`), brace blocks.
- Macros may hide definitions; use explicit `lines` for macro-generated code and cite
  the macro definition separately.

## Runtime probes

- Targeted CTest/unit test, minimal binary invocation or debugger-assisted check; record
  exact command and result.

## Pitfalls

- Preprocessor branches can select different code than the editor shows.
- Pointer aliasing, undefined behavior and compiler flags change behavior.
- Static libraries/plugins may contain duplicate symbol names; disambiguate with lines.
