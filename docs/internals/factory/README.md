# Software factory

The factory turns a GitHub issue into a reviewed pull request without a human
in the loop until merge. **A single issue is a batch of one**: `guard` resolves
the target branch (`factory/issue-N` or `factory/epic-N`), `plan` emits a ticket
list (a single issue emits only itself), and the reusable `factory-child.yml`
runs a read-only `agent` job (OpenCode, local commits, repair gate) followed by
a fresh-runner `publish` job that validates the artifact from `main` and pushes
or comments. Batch specs integrate children into the epic branch and finish with
a read-only full gate and one PR.

```mermaid
flowchart LR
    I["Issue labeled factory"] --> G["guard"]
    G --> P["plan<br/>tickets: single or batch"]
    P --> C["child matrix (max-parallel 1)<br/>agent (read-only) --> publish (main scripts, write)"]
    C -->|single| PR["PR from factory/issue-N"]
    C -->|batch| F["finalize (read-only full gate) --> finalize_publish --> PR from factory/epic-N"]
    C -->|needs-info / failed| S["issue comment + labels, branch preserved"]
    C --> M["human review + merge"]
```

Invariants: the branch is durable state and is never force-pushed; at most two
repair rounds, stopping when no progress is made; the agent job has no GitHub
write token (its OpenCode model key is the documented residual limit); the
publish job treats the artifact as untrusted and rejects denylisted paths
(`scripts/factory/policy.py`); `verify.py` is the only gate for CI and factory.
Model, timeouts and limits live in `scripts/factory/config.json`; shared setup
lives in `.github/actions/factory-setup/action.yml`. Green runs get a read-only
review job whose report and deterministic test-diff signals are attached to the
PR; metrics (durations, repairs, OpenCode tokens/cost when exposed) are written
to `result.json` and the step summary. An incomplete batch plan is recorded as
`paused` (not failed): it skips review and final publish and adds no
`factory-failed` label or comment. Set `FACTORY_CODEGRAPH_ENABLED=false` to
compare runs without CodeGraph (do not remove CodeGraph).

- [`software-factory-blueprint.md`](software-factory-blueprint.md): the portable spec.
- [`reference/README.md`](reference/README.md): file map and adaptations for porting.
- `reference/`: the working AuthGlow implementation (workflows, factory package,
  prompts, gate, CodeGraph config/guard, agent profile, unit tests).
