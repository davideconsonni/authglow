# Templates

Shapes only. Rules live in `contract.md`. Copy the capability skeleton into `capabilities/<slug>.md`; the parser reads headings, pipe tables, fenced JSON blocks and Markdown links structurally.

## Capability page

````markdown
```retrace-meta
{"slug":"sign-in","title":"Sign in","actor":"Registered user","modules":["backend"],"surfaces":["POST /login"]}
```
# Sign in

## Rebuild brief

Technology-neutral actor outcome, triggers, pre/postconditions, states, flow, data effects, limits and integrations.

## Evidence

| ID | Supports | Module | Path | Kind | Locator |
|---|---|---|---|---|---|
| E-01 | R1, failure paths | backend | auth-service.ext | lines | 10-25 |

## Rules

| ID | Rule | Evidence |
|---|---|---|
| R1 | Valid credentials create a session. | E-01 |

## Failure paths

| Category | Outcome | Evidence |
|---|---|---|
| Input validation and invalid input | Verified — malformed input is rejected | E-01 |
| Authentication and authorization denied | Verified — bad credentials return 401 | E-01 |
| Application errors and dependency unavailability | Not applicable — no external dependency | — |
| Timeouts | Not applicable — synchronous local check | — |
| Partially completed operations | Not applicable — single write | — |
| Retries and duplicate requests | Not applicable — no retry endpoint | — |
| Concurrency and simultaneous updates | Not applicable — read only | — |
| Failed side effects and asynchronous callbacks | Not applicable — no side effects | — |
| Rollback and state consistency | Not applicable — no write | — |

## Sensitive operations

Include this section only when a sensitive state-changing operation is in scope. Use the column set in `contract.md`.

## Requirements

| ID | Type | Status | Rules | Requirement | Criteria | Basis |
|---|---|---|---|---|---|---|
| FR-01 | FR | observed | R1 | Users can sign in with valid credentials. | AC-01 | verified evidence |

## Acceptance criteria

| ID | Requirement | Criterion |
|---|---|---|
| AC-01 | FR-01 | Submitting valid credentials returns a successful session. |

```retrace-flow
{"nodes":[{"id":"entry","label":"Submit credentials"},{"id":"check","label":"Verify password"},{"id":"out","label":"Issue session"}],"edges":[{"from":"entry","to":"check"},{"from":"check","to":"out"}]}
```
````

Evidence locators can be language-neutral directly: use kind `lines` with locator `10-25`, or kind `file` for a whole file, when no profile fits the stack. Reserve ids with `retrace.py ids <out> reserve --kind FR|NFR|INV|AC|F --count N` and `--kind R --capability <slug> --count N`. For a clear failure category use `Unknown — [F-01]` and define `### F-01` in `findings.md`.

## Batch receipt

The subagent returns this as `receipt.json`; keys and limits are fixed in `contract.md` and `scripts/lib/receipt.py`.

```json
{
  "schema": 1,
  "capability": "sign-in",
  "page": "capabilities/sign-in.md",
  "evidence_count": 4,
  "requirement_ids": ["FR-01"],
  "finding_ids": ["F-01"],
  "glossary_terms": ["session"],
  "cross_cutting": ["credentials are never logged"],
  "gaps": []
}
```

## Finding

```markdown
### F-01

Resolution needed: product decision | investigation.

Search scope: modules, dependencies, tests and configuration checked.

Impact: capability or requirement affected.
```
