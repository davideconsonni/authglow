# Architecture Map — {{PROJECT}}

> Generated {{DATE}} · `git {{SHA}}` · CodeGraph schema {{SCHEMA}}
> {{FILES}} files · {{NODES}} nodes · {{EDGES}} edges · coverage {{INDEXED}}/{{TRACKED}} code files
> Facts: `architecture_map.py` (basis: sql) · Narrative: model (basis: inferred)
> Manual edits: keep them inside `<!-- manual:start --> ... <!-- manual:end -->`

<!-- manual:start -->
<!-- Space reserved for hand-written context that must survive regeneration. -->
<!-- manual:end -->

## 1. In 60 seconds *(inferred)*

{{ONE_PARAGRAPH: what the system does, who calls it, what it stores, what it
talks to. Every structural noun here must reappear with a path later.}}

```mermaid
flowchart LR
    USER["End user / browser"]
    ADMIN["Operator"]
    API["{{API container}}"]
    WORKER["{{Worker / scheduler}}"]
    DB[("{{Primary store}}")]
    EXT["{{External provider}}"]

    USER --> API
    ADMIN --> API
    API --> DB
    API --> EXT
    WORKER --> DB
```

## 2. Containers and components *(computed + inferred)*

```mermaid
flowchart TB
    subgraph TRANSPORT["Transport"]
        ROUTES["{{router files}}"]
        MIDDLEWARE["{{middleware chain}}"]
    end

    subgraph DOMAIN["Domain"]
        SVC["{{service layer}}"]
        POLICY["{{policy / rules}}"]
    end

    subgraph PERSIST["Persistence"]
        REPO["{{repositories}}"]
        STORE[("{{storage}}")]
    end

    ROUTES --> MIDDLEWARE --> SVC
    SVC --> POLICY
    SVC --> REPO --> STORE
```

**Startup order.** Entry points from the digest, in execution order:
`{{entry1}}` → `{{wiring}}` → `{{servers}}`.

## 3. Layers and responsibilities *(computed)*

Copy the `Layers` table from the digest, then replace the folder name with a
responsibility. Add the two judgement columns.

| Layer | Files | Symbols | Responsibility | Belongs here | Does not belong here |
|---|---|---|---|---|---|
| `{{path}}` | {{n}} | {{n}} | {{...}} | {{...}} | {{...}} |

## 4. Critical flows *(computed chain + inferred framing)*

### 4.1 {{Flow name}}

Entry: `{{METHOD /path}}` at `{{path:line}}`. Chain produced by
`architecture_map.py flow <symbol> --depth 3 --mermaid`.

```mermaid
sequenceDiagram
    autonumber
    participant C as Client
    participant T as Transport
    participant S as Service
    participant P as Persistence

    C->>T: {{request}}
    T->>S: {{symbol}}
    S->>P: {{symbol}}
    P-->>S: {{result}}
    S-->>T: {{result}}
    T-->>C: {{response}}
```

Chain: `{{entry}}` → `{{middle}}` → `{{terminal}}`, each with `path:line`.

## 5. Data and contracts *(inferred)*

Relationships are **not** in the graph: model classes carry no foreign keys.
State what you inferred them from.

```mermaid
erDiagram
    {{ENTITY_A}} ||--o{ {{ENTITY_B}} : "owns"
    {{ENTITY_B}} ||--o{ {{ENTITY_C}} : "references"
```

| Concept | Type | Location | Notes |
|---|---|---|---|
| {{Entity}} | {{domain / DTO / record}} | `{{path:line}}` | {{...}} |

Storage topology: {{interface, implementations, default, migrations}}.

## 6. API surface *(computed)*

The digest separates **HTTP routes** from **non-HTTP routes** (UI routes, mounts,
framework registrations). Keep them apart: only the first is an external
contract.

| Prefix | Routes | Area |
|---|---|---|
| `{{/prefix}}` | {{n}} | {{area}} |

Non-HTTP routes: {{n}} — {{what they are}}.

## 7. Cross-cutting concerns *(inferred, located by command)*

| Concern | Implementation | Hook point | Evidence |
|---|---|---|---|
| Authentication | {{...}} | `{{path:line}}` | {{command}} |
| Authorization | {{...}} | `{{path:line}}` | {{command}} |
| Configuration | {{...}} | `{{path:line}}` | {{command}} |
| Logging | {{...}} | `{{path:line}}` | {{command}} |
| Error mapping | {{...}} | `{{path:line}}` | {{command}} |

## 8. Architect's read *(computed ranking + inferred judgement)*

### Coupling

| Symbol / file | Distinct caller files | Why it matters |
|---|---|---|
| `{{name}}` | {{n}} | {{risk or acceptable}} |

Discount utilities, generated code and test helpers explicitly.

### Import cycles

{{n}} components from `cycles`. {{If any: what each one means.}}

### Risks, ranked

| # | Risk | Impact | Evidence | Mitigation |
|---|---|---|---|---|
| 1 | {{...}} | {{high/med/low}} | `{{path:line}}`, {{n}} callers | {{...}} |

## 9. Where new code goes *(inferred)*

| If you are adding… | Put it in | Pattern to follow | Do not |
|---|---|---|---|
| An endpoint | `{{path}}` | {{...}} | {{...}} |
| A domain operation | `{{path}}` | {{...}} | {{...}} |
| A storage adapter | `{{path}}` | {{...}} | {{...}} |
| A UI page | `{{path}}` | {{...}} | {{...}} |
| A background job | `{{path}}` | {{...}} | {{...}} |
| A permission | `{{path}}` | {{...}} | {{...}} |

## 10. Navigation index *(inferred)*

| I need… | Go to |
|---|---|
| {{...}} | `{{path}}` |

## 11. Uncertainties *(required)*

- Index coverage: {{indexed/tracked}} code files; missing: {{list or none}}.
- Index staleness: {{indexed commit vs HEAD}}.
- {{Dynamic behaviour the graph cannot see: plugin registries, runtime config,
  conventions not recognised by the extractor.}}
- {{Relations drawn by inference rather than by edge.}}
