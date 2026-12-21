# Clean Architecture

![Clean architecture](assets/clean-architecture.svg)

The project follows Clean Architecture: **dependencies point inward**.
Inner layers never import outer layers, so frameworks, LLM providers and
delivery mechanisms can change without touching the core logic.

## The four layers

### 1. Domain (core) — `app/schemas.py`

Pure Pydantic contracts: `IncidentInput`, `IncidentClassification`,
`Evidence`, `RootCauseReport`, `PatchProposal`, `ValidationResult`,
`ApprovalStatus`, `DiagnosisResult`.

- No imports from FastAPI, LangGraph, DuckDB or any LLM SDK.
- Ground truth (`LabelledIncident`) is a separate type agents never
  receive, so evals cannot leak the answer.
- Business rules that must never break live here as types: a patch is
  always paired with validation, approval is an explicit state machine
  (`not_requested → awaiting_approval → approved | rejected`).

### 2. Application / use cases — `app/graph.py`, `app/agents/`, `app/guardrails.py`

The incident-diagnosis use case, orchestrated as a LangGraph state machine:

```text
triage → investigator → root_cause → fix_generator → validator → approval
              ↑              │ confidence < 0.6 (max 2 loops)
              └──────────────┘
```

- Each agent is a single-responsibility class taking domain contracts in
  and returning domain contracts out.
- Guardrails (destructive-SQL blocking) are application policy, enforced
  before any infrastructure executes a patch.
- The human-approval interrupt is part of the use case, not the UI:
  CLI, API and Streamlit all pause and resume the same thread.

### 3. Infrastructure / adapters — `app/llm.py`, `app/rag.py`, `app/tools/`, DuckDB, OpenTelemetry

Everything that talks to the outside world, behind interfaces:

| Port (interface) | Adapters today | Production adapter |
|---|---|---|
| `LLMProvider` protocol | `DeterministicProvider` (offline), `AzureOpenAIProvider` | any structured-output LLM |
| Runbook store `search()` | in-memory cosine store, `PgVectorStore` | Azure AI Search / pgvector |
| Embedder | hashing embedder (offline), Azure OpenAI embedder | any embedding model |
| Typed tools registry | synthetic incident data | ADF / Databricks / schema registry / DQ service |
| Sandbox validator | DuckDB in-memory | ephemeral warehouse schema |
| Tracing | no-op offline | OpenTelemetry OTLP → Jaeger / Tempo / Azure Monitor |
| Checkpointer | LangGraph `MemorySaver` | Postgres checkpointer |

Swapping an adapter never changes layers 1–2. The deterministic provider
is the measured baseline: an LLM adapter must beat it on the eval suite
to justify its cost.

### 4. Interface / delivery — `app/api.py`, `app/cli.py`, `ui/streamlit_app.py`

- **FastAPI**: `POST /diagnose` (pauses at approval), `POST /approve/{id}`,
  `GET /tools`, `POST /search-runbooks`.
- **CLI**: `demo`, `eval-baseline`, `search-runbooks`, `tools`, `generate`.
- **Streamlit UI**: agent timeline, evidence, patch, validation, approve/reject.

All three are thin: they translate input/output and call the same
application layer. Deleting any one of them loses no logic.

## Dependency rule in practice

```text
interface ──▶ infrastructure ──▶ application ──▶ domain
     └──────────────────┴──────────────┴──────────▶ domain
```

- `app/schemas.py` imports only `pydantic` and the standard library.
- Agents import schemas and ports, never FastAPI/Streamlit.
- `app/api.py` imports the graph; the graph never imports the API.
- Evals (`evals/run_evals.py`) sit outside all layers and test the whole
  stack through the application entry point, with ground truth held
  separately — exactly like a real evaluation harness.

## Why this matters for an AI system

1. **Testability** — the full agent flow runs offline in CI with the
   deterministic adapter; 20 tests + eval gates need no API keys.
2. **Provider independence** — Azure OpenAI today, another model tomorrow,
   measured against the same baseline before switching.
3. **Safety boundaries** — guardrails and human approval are in the
   application layer, so no delivery channel can bypass them.
4. **Production path** — each synthetic adapter has a named production
   replacement behind the same contract; going live is adapter work,
   not a rewrite.
