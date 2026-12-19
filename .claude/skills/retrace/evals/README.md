# Evaluation protocol

This folder holds the reproducible harness for the paired evaluation. It does not
ship fabricated results: `results/latest.json` and `results/latest.md` are created
only after real runs by `run_eval.py`.

## Protocol

1. For each repository in `repos.json` (small ~50 files, medium ~1,000 files, large
   >10,000 files and multi-module), freeze the commit before analysis and define the
   expected real capabilities for the selected feature independently of the skill.
2. Run the same external adapter twice per repository: `without_skill` and `with_skill`.
   The adapter receives the repository root, the generated prompt, an output directory
   and the skill path only for the with-skill run. It invokes the chosen agent headlessly.
3. Adjudicate outputs against the frozen capability set. Count an evidence item as
   fabricated if the file, symbol/route/test or line does not exist, or if it exists but
   does not support the claim. The validator catches the first class mechanically; a
   blind reviewer checks the second class.
4. The adapter writes `<out>/result.json` with numeric fields: `capabilities_found`,
   `capabilities_expected`, `fabricated_evidence`, `seconds`, `tokens`. It may also
   include paths and notes. The harness records the pinned commit and writes the
   comparison table.
5. Acceptance for a large-repo feature run: zero fabricated evidence, resumable after a
   context reset, and a green validator. Resume is exercised by interrupting a run after
   one batch, starting a fresh agent session pointing at the same workspace, and checking
   that `progress.json` completes without repeating finished pages.

## Run

```bash
python -B evals/run_eval.py --adapter "python path/to/adapter.py"
python -B evals/run_eval.py --dry-run
```

`--dry-run` prints the exact prompts without launching an agent. An adapter contract is:
the command receives `--root --prompt --out --skill --mode`, runs the agent, and writes
`result.json` into `--out`. Keep raw transcripts outside the skill package if they contain
secrets; the published summary needs only the table and adjudication notes.

## Current status

The deterministic checks in `tests/` run in this working copy and pass. The agent
benchmark above has not been executed here; no capability-recall, token or wall-time
numbers are claimed in the README until real paired runs write `results/latest.*`.
`examples/full-stack-fastapi-template` is a real feature workspace on a public repository
used to verify the output shape and validator, not a completed paired benchmark.
