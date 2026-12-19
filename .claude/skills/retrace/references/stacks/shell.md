# Shell reference

Applies to POSIX shell, Bash, Zsh and shell-based automation. Contract rules stay in
`../contract.md`.

## Entrypoints and surfaces

- Shebang scripts, executable files, function definitions, CLI argument parsing
  (`getopts`, manual `case`), cron/systemd/CI invocations and sourced libraries.
- The generic pack records shebangs as entrypoint candidates; the shell pack records
  function definitions. Check executable bits and callers.

## Tracing method

- Use CodeGraph (`explore`, `node`, `callers`, `callees`, `impact`, `affected`) to follow call paths and pick targeted tests; verify each cited location in source.

- Follow script invocation -> argument/env parsing -> function calls -> external
  commands/pipes -> filesystem/process/network effects -> exit codes and traps.
- Trace variable expansion, quoting, `set -e`/`pipefail`, subshells and `trap` cleanup.
- Identify sourced files and environment files; do not assume they are loaded.

## Failure-path prompts

- Missing/invalid arguments, unset variables, word splitting and quoting bugs.
- Permission checks (`chmod`, `sudo`, file ownership) and credential exposure.
- Command failures, missing binaries, partial pipelines and pipefail behavior.
- Timeouts (`timeout`), retries, locks (`flock`) and signal handling.
- Partial writes, temp files, cleanup traps and rollback/restore logic.
- Concurrency on shared files/state and duplicate cron runs.

## Sensitive operations

Inspect destructive commands (`rm`, `mv`, `chmod`, `chown`), credential handling,
logging, remote calls, notifications and retry/rate-limit logic.

## Locators and block profile

- Profile: `shell` (`.sh`, `.bash`, `.zsh`, `.ksh`), line-based symbol resolution for
  function definitions; use explicit `lines` for larger command blocks.
- Shebang and function surfaces are candidates; verify invocation path and arguments.

## Runtime probes

- Targeted `shellcheck`/Bats test or minimal script invocation with temporary files;
  record exact command, exit code and observed output.

## Pitfalls

- `set -e` exceptions in conditions/subshells change failure propagation.
- Quoting, locale and shell dialect differences alter behavior.
- Cron/service environments differ from interactive shells (PATH, env, cwd).
