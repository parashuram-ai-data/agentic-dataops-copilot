# Complete Architecture — How Everything Works

![Complete architecture](assets/complete-architecture-v2.svg)

This document explains the whole system end to end: what triggers it,
how data flows through every agent, what each component reads and
writes, where state lives, how approval works, and how quality is
measured. For the layering view (domain → application → infrastructure
→ interface), see [clean-architecture.md](clean-architecture.md).

---

## 1. System context

```mermaid
flowchart LR
    subgraph Sources
        ADF[Azure Data Factory<br/>pipelines]
        DBX[Databricks<br/>jobs]
        DQ[Data-quality<br/>checks]
        SCH[Schema registry]
        RB[Runbooks<br/>markdown]
    end
    subgraph Copilot[Agentic DataOps Copilot]
        API[FastAPI]
        CLI[CLI]
        UI[Streamlit UI]
        GRAPH[LangGraph<br/>agent workflow]
    end
    ENG[On-call engineer]
    LLM[Azure OpenAI<br/>optional]
    OBS[OpenTelemetry<br/>collector]

    ADF --> GRAPH
    DBX --> GRAPH
    DQ --> GRAPH
    SCH --> GRAPH
    RB --> GRAPH
    ENG --> UI
    ENG --> CLI
    UI --> GRAPH
    CLI --> GRAPH
    API --> GRAPH
    GRAPH -.-> LLM
    GRAPH -.-> OBS
    GRAPH --> ENG
```

Today the sources are **synthetic** (`app/incidents.py` generates 50
labelled incidents, `app/incidents_hard.py` 25 harder ones) so the whole
system runs offline with no credentials. Each synthetic source sits
behind the same contract its production counterpart will use.

## 2. End-to-end data flow (one incident)

```mermaid
sequenceDiagram
    participant E as Engineer / API client
    participant G as LangGraph workflow
    participant T as Triage
    participant I as Investigator
    participant Tools as Typed tools + RAG
    participant R as Root-cause (+LLM)
    participant F as Fix Generator
    participant V as Validator (DuckDB)
    participant H as Human approver

    E->>G: IncidentInput (logs, schema before/after, DQ metrics)
    G->>T: classify
    T-->>G: IncidentClassification (type, severity, confidence, signals)
    G->>I: investigate
    I->>Tools: get_pipeline_logs / get_schema_diff / check_data_quality / search_runbooks
    Tools-->>I: evidence + runbook hits with citation ids
    I-->>G: EvidenceBundle (evidence, runbook_hits, tool_calls)
    G->>R: synthesize root cause
    R-->>G: RootCauseReport (root cause, evidence, fix class, confidence)
    alt confidence < 0.6 and loops < 2
        G->>I: broaden search (error-log query, top-5 runbooks)
        I-->>G: richer EvidenceBundle
        G->>R: re-synthesize
    end
    G->>F: propose patch
    F-->>G: PatchProposal (SQL, explanation, guardrail result)
    G->>V: validate in sandbox
    V-->>G: ValidationResult (6 checks, rows before/after)
    G->>H: interrupt — run pauses, thread checkpointed
    H-->>G: approve / reject (same thread resumes)
    G-->>E: DiagnosisResult (trace, patch, validation, approval status)
```

### Step by step, with the exact data at each hop

| # | Component | Reads | Writes | Key logic |
|---|---|---|---|---|
| 1 | Entry (CLI/API/UI) | incident id / request | `IncidentInput` | logs, `schema_before`, `schema_after`, DQ metrics. **Ground truth is never included.** |
| 2 | Triage agent | `IncidentInput` | `IncidentClassification` | Scores 5 classes from 3 signal families: log keywords, DQ metric thresholds, schema diff. Confidence = winning score / total. |
| 3 | Investigator agent | incident + classification | `EvidenceBundle` | Calls 4 typed tools (arguments validated, every call recorded), retrieves runbook chunks with stable citation ids like `runbook:null_spike#0`. |
| 4 | Root-cause agent | incident + classification + bundle | `RootCauseReport` | Deterministic baseline, or Azure OpenAI structured output into the same schema. Guardrails replace empty/invalid fields with the fallback. |
| 5 | Router | report confidence | next node | `< 0.6` → broaden investigation (max 2 loops); else proceed to fix. |
| 6 | Fix Generator | incident + report | `PatchProposal` | Read-only SQL per failure class; **guardrails block** DROP/TRUNCATE/unfiltered DELETE/multi-statement before anything executes. |
| 7 | Validator | patch + incident class | `ValidationResult` | Seeds a DuckDB sandbox table exhibiting the defect, executes the patch, checks: guardrails, executes, contract columns, non-empty, no null `customer_id`, unique primary key. |
| 8 | Approval node | patch + validation | `ApprovalStatus` | Real LangGraph `interrupt()` with checkpointer. Run pauses; approve/reject resumes the **same thread**. |
| 9 | Result | full state | `DiagnosisResult` | Classification, report, evidence bundle, patch, validation, approval status, agent trace, provider, latency, thread id. |

## 3. Agent workflow state machine

```mermaid
stateDiagram-v2
    [*] --> triage
    triage --> investigator
    investigator --> root_cause
    root_cause --> investigator: confidence < 0.6 (broaden, max 2)
    root_cause --> fix_generator: confidence ok
    fix_generator --> validator
    validator --> approval
    approval --> [*]: approved / rejected
```

State (`CopilotState`) is explicit and typed: `incident`,
`classification`, `bundle`, `report`, `patch`, `validation`,
`approval_status`, `trace`, `loops`. Every node appends to the trace,
so any run is fully auditable after the fact.

## 4. Data contracts (the domain core)

All inter-agent data is Pydantic (`app/schemas.py`) — no free text
between agents:

```text
IncidentInput ──▶ IncidentClassification ──▶ EvidenceBundle ──▶ RootCauseReport
                                                              │
DiagnosisResult ◀── ApprovalStatus ◀── ValidationResult ◀── PatchProposal
```

- `LabelledIncident` (incident + ground truth) exists **only** in the
  eval harness. Agents receive `IncidentInput`, so accuracy numbers
  cannot leak.
- Approval is a state machine: `not_requested → awaiting_approval →
  approved | rejected`.

## 5. Tools and RAG

**Typed tool registry** (`app/tools/registry.py`) — MCP-compatible
descriptors (name, description, JSON input schema) generated from
Pydantic argument models. Tools are bound to one incident; a mismatched
incident id raises instead of silently returning wrong data.

| Tool | Returns | Production handler |
|---|---|---|
| `get_pipeline_logs` | error log lines | ADF / Databricks run logs |
| `get_schema_diff` | added / removed / type-changed columns | schema registry |
| `check_data_quality` | null/dup/parse rates, freshness, row counts | DQ service (Great Expectations etc.) |
| `search_runbooks` | cited runbook chunks | vector store over team runbooks |

**Runbook RAG** (`app/rag.py`): markdown runbooks → chunks with stable
citation ids → embeddings (offline hashing embedder, or Azure OpenAI) →
vector store (in-memory cosine, or `PgVectorStore` behind the same
`search()` interface) → top-k hits cited in the report.

## 6. LLM layer

`app/llm.py` defines an `LLMProvider` protocol with two adapters:

- **DeterministicProvider** — offline baseline, zero cost, ~45 ms p50.
  This is the number every other provider must beat.
- **AzureOpenAIProvider** — structured outputs directly into
  `RootCauseReport`, with retries (exponential backoff, `app/retry.py`)
  and output guardrails (invalid fix class / empty evidence / empty
  root cause fall back to the deterministic report).

Selection is configuration (`--provider azure_openai` / env vars in
`.env.example`), never code changes in agents.

## 7. Safety: three gates before anything could apply

1. **Guardrails** (`app/guardrails.py`) — patch must be a single
   read-only SELECT/WITH; destructive SQL is blocked.
2. **Sandbox validation** — patch must execute and pass DQ checks on
   defect-seeded data.
3. **Human approval** — run pauses; nothing auto-applies, ever.
   Approval records the decision for the incident report.

## 8. Entry points

| Channel | Flow |
|---|---|
| CLI | `dataops-copilot demo --graph [--approve\|--reject]`, `eval-baseline`, `search-runbooks`, `tools`, `generate` |
| FastAPI | `POST /diagnose` → paused + `thread_id` → `POST /approve/{thread_id}`; `GET /tools`, `POST /search-runbooks`, `GET /health` |
| Streamlit | pick incident → Diagnose → timeline/evidence/patch/checks → Approve/Reject buttons resume the thread |

All three call the same `run_graph()` / `resume_graph()` — delivery is
thin, logic lives in the application layer.

## 9. State, persistence and observability

- **Workflow state**: LangGraph checkpointer (`MemorySaver` today;
  Postgres checkpointer in production) keyed by `thread_id` — this is
  what makes pause/resume across API calls possible.
- **Audit**: every result carries the full agent trace and tool-call
  records.
- **Tracing**: optional OpenTelemetry OTLP export
  (`OTEL_EXPORTER_OTLP_ENDPOINT`); no-op offline.
- **Latency/cost**: duration measured per run; deterministic provider
  costs $0, LLM provider cost is compared in evals before adoption.

## 10. Quality loop (evals + CI)

```mermaid
flowchart LR
    CLEAN[Clean set<br/>50 incidents] --> EVAL[evals/run_evals.py]
    HARD[Hard set<br/>25 ambiguous] --> EVAL
    EVAL --> M[accuracy · fix match<br/>runbook top-1 · patch validation<br/>p50/p95 latency]
    M --> GATES{Quality gates}
    GATES -->|pass| CI[CI green]
    GATES -->|fail| BLOCK[Build blocked]
```

Measured (deterministic provider): clean set 100% across metrics;
harder set 76% classification, 80% runbook top-1, 88% patch validation,
p50 ~48 ms. Misses are listed per incident by the eval runner — the
hard set exists to expose exactly where secondary defects mask the
primary one.

## 11. Deployment view (production target)

```mermaid
flowchart TB
    subgraph Azure
        ADF2[ADF / Databricks<br/>failure events]
        APP[Copilot service<br/>FastAPI container]
        PG[(Postgres<br/>checkpointer + pgvector)]
        AOAI[Azure OpenAI]
        MON[Azure Monitor<br/>OTLP traces]
    end
    ENG2[On-call engineer<br/>UI / Teams / API]
    ADF2 -->|webhook| APP
    APP --> PG
    APP --> AOAI
    APP --> MON
    APP <--> ENG2
```

Going to production is adapter work, not a rewrite: real tool handlers,
Postgres checkpointer, hosted UI, event trigger — every contract above
stays identical.

## 12. Failure modes and handling

| Failure | Handling |
|---|---|
| Low diagnosis confidence | Broaden investigation loop (max 2), then proceed with best evidence and surface confidence |
| LLM unavailable / bad output | Retries with backoff, then deterministic fallback report |
| Destructive generated SQL | Guardrails block before sandbox; escalate |
| Patch fails sandbox checks | Validation result shows failing checks; human sees them before deciding |
| Human rejects | Nothing applied; decision recorded |
| Unknown incident type | Triage returns `unknown` with 0 confidence; no automated patch, escalate |
| Tool argument mismatch | Validation error recorded in tool-call trace, not silent wrong data |
