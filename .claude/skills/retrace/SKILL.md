---
name: retrace
description: Derive a rebuild-ready capability map from source code. Use when documenting an app's behavior, tracing one feature, or preparing a rebuild handoff.
---

# Retrace

Reconstruct what an application does from source evidence, then generate a shareable capability map and a technology-neutral rebuild document. Workspace rules live in `references/contract.md`; page skeletons in `references/templates.md`; optional document reconciliation in `references/with-docs.md`.

Defaults: `feature` scope, output `docs/retrace` under the target root, output language of the request. `quick` covers one capability, `full` covers all surfaces; see the contract for level semantics. The core is language-agnostic; declarative packs detect stacks per module and unknown stacks fall back to manifest/file/`lines` evidence. The skill directory is the directory containing this file; run `python -B <skill-dir>/scripts/<script>`.

## 1. Open or resume the run

If `<out>/progress.json` exists, read it and the state summary instead of rebuilding context. Otherwise create the inventory and workspace:

```bash
python -B <skill-dir>/scripts/inventory.py <root> --out <out>
python -B <skill-dir>/scripts/retrace.py init-workspace --out <out> --root <root> --mode feature --scope "<scope>" --queue "<slug>"
```

On an existing workspace, run `retrace.py plan-update <out> --root <root> --enqueue`; then claim one capability with `retrace.py progress <out> claim`. Read `contract.md` before writing and `templates.md` before authoring a page.

**Done when:** `progress.json` has one claimed capability, its scope is fixed, and existing ids/findings are loaded.

## 2. Produce one capability batch

For a feature larger than one small package, delegate the claimed capability to a fresh subagent. Give it the rooted scope, queried inventory slice (`inventory.py --inventory <out>/inventory.json --query ...`), reserved ids (`retrace.py ids ...`), the two reference files, and the evidence commands. It writes only `capabilities/<slug>.md` and a receipt JSON.

Do small isolated capabilities directly with the same template. In both cases:

1. Query only the surfaces needed; trace entry to observable effect, failures, sensitive operations and runtime probes as required by `contract.md`.
2. Write the page from `templates.md`; write the receipt from the skeleton.
3. Check and commit the batch:

```bash
python -B <skill-dir>/scripts/retrace.py receipt-check <receipt.json>
python -B <skill-dir>/scripts/validate_workspace.py <out> --root <root> --capability <slug>
python -B <skill-dir>/scripts/retrace.py init-state <out> --root <root> --capability <slug>
python -B <skill-dir>/scripts/retrace.py progress <out> done <slug>
```

On failure, run `progress <out> fail <slug> --reason "..."` only when the capability is blocked; otherwise fix and repeat. The orchestrator reads receipts and script digests, never full capability pages.

**Done when:** receipt passes, the capability validator is green, `init-state` succeeded, and progress is advanced.

## 3. Repeat until the queue is empty

Reclaim the next queued capability after each completed batch. If context was reset, restart at step 1.

**Done when:** `queue` and `in_progress` are empty, and every blocked item has a recorded reason.

## 4. Close the workspace

```bash
python -B <skill-dir>/scripts/retrace.py render <out> --root <root>
python -B <skill-dir>/scripts/validate_workspace.py <out> --root <root>
```

Run the semantic gate in `contract.md`. Fix blocking findings, rerender, and revalidate. Report workspace path, mode/coverage, freshness, requirement counts, open findings, and the `map.html` path.

**Done when:** full validation exits 0, no blocking semantic finding remains, and `map.html` contains the capability map with diagrams.
