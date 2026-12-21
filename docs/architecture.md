# Architecture

```mermaid
flowchart TD
    A[Pipeline failure<br/>ADF / Databricks] --> B[Triage agent<br/>classify + severity]
    B --> C[Investigator agent<br/>typed tools + runbook RAG]
    C --> D[Root-cause agent<br/>evidence-cited report]
    D -->|confidence < 0.6<br/>max 2 loops| C
    D -->|confidence ok| E[Fix Generator<br/>read-only SQL patch]
    E --> F{SQL guardrails<br/>destructive?}
    F -->|blocked| X[Escalate to human]
    F -->|ok| G[Validator<br/>DuckDB sandbox + DQ checks]
    G --> H{Human approval<br/>LangGraph interrupt}
    H -->|approved| I[Incident report<br/>decision recorded]
    H -->|rejected| X

    C -.-> T1[get_pipeline_logs]
    C -.-> T2[get_schema_diff]
    C -.-> T3[check_data_quality]
    C -.-> T4[search_runbooks<br/>pgvector / in-memory]
    D -.-> L[LLM provider<br/>deterministic baseline<br/>or Azure OpenAI]
```

## Design decisions

- **Contracts first (Pydantic).** Agents exchange typed models, never free
  text. Ground truth lives on `LabelledIncident`, which agents never see —
  so evals cannot leak the answer.
- **Deterministic baseline + provider abstraction.** The whole system runs
  offline with no API keys. An LLM provider must beat the baseline on the
  eval suite to justify its cost and latency.
- **Tools are typed and incident-bound.** Every tool call validates its
  arguments and is recorded; MCP-compatible descriptors are generated from
  the same registry. Production handlers swap synthetic data for
  ADF/Databricks/schema-registry calls behind identical contracts.
- **Guardrails before execution.** Generated SQL must be a single read-only
  SELECT/WITH; destructive statements are blocked before the sandbox.
- **Sandbox validation.** The patch executes against a synthetic table
  exhibiting the defect; contract columns, nulls, and key uniqueness are
  checked before a human ever sees it.
- **Human approval is a real interrupt.** The LangGraph run pauses with a
  checkpointer and resumes the same thread on approve/reject. Nothing
  auto-applies — approval records the decision for the incident report.
- **Evals gate CI.** Classification, fix-class match, runbook retrieval,
  and patch validation are measured on clean and harder ambiguous sets;
  CI fails below the quality gates.
- **Observability.** Optional OpenTelemetry export (OTLP) plus a per-run
  trace id, latency, and full agent trace in every result.
