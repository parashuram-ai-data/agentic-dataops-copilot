# Agentic DataOps Copilot

A multi-agent system that diagnoses failed data pipelines, proposes a
validated SQL/PySpark fix with cited evidence, and waits for **human
approval** before applying anything.

Built to combine production data engineering experience with agentic AI:
agent orchestration, tool calling, RAG grounding, structured outputs,
evals, guardrails, and observability.

## Status

**Phase 4 (current):** full eval suite with quality gates in CI, a harder
ambiguous incident set (secondary-defect bleed, diluted signals, generic
logs), OpenTelemetry observability, architecture doc and demo script.

Phase 3 delivered: Fix Generator proposing read-only SQL patches,
SQL guardrails blocking destructive statements, a Validator executing the
patch in a DuckDB sandbox with data-quality checks, a real LangGraph
human-approval interrupt (run pauses, human approves/rejects, same thread
resumes), a FastAPI service, and a Streamlit UI with live agent timeline.

Phase 2 delivered the LangGraph state machine, Investigator agent calling
typed tools (logs / schema diff / data-quality / runbook RAG), runbook
retrieval with citations, retries with backoff, a confidence loop, and a
provider-agnostic LLM layer (deterministic offline baseline; Azure OpenAI
structured outputs when configured).

Phase 1 delivered the scaffold: Pydantic agent contracts, a 50-incident
synthetic labelled dataset (5 failure classes), deterministic Triage +
Root-Cause agents, CLI, baseline eval, tests, CI.

Everything runs **fully offline** by default — no API keys. The
deterministic provider is the measured baseline the LLM provider must beat.

## Demo

![Demo](docs/assets/demo.svg)

Full captured output, API flow and UI instructions: [docs/demo.md](docs/demo.md).

## Complete Architecture

![Complete architecture](docs/assets/complete-architecture-v2.svg)

End to end: pipeline failure → triage → investigator (typed tools +
runbook RAG) → root-cause → fix generator → SQL guardrails → DuckDB
sandbox validation → human-approval interrupt → incident report.
Full data flow, sequence diagram, state machine, contracts, safety
gates, eval loop and production deployment view:
[docs/complete-architecture.md](docs/complete-architecture.md).
Layering view: [docs/clean-architecture.md](docs/clean-architecture.md).

## Measured Results — What We Achieved

A complete multi-agent diagnosis system that runs **fully offline at zero
LLM cost**, gets every clean incident right, retrieves the right runbook
every time, generates SQL fixes that pass sandbox validation, and pauses
for human approval — in ~45 ms per incident. On deliberately ambiguous
incidents it still gets 76% right and names its misses.

| Set | n | Classification | Fix match | Runbook top-1 | Patch validation | p50 latency |
|---|---|---|---|---|---|---|
| Clean synthetic | 50 | **100%** (50/50) | **100%** | **100%** | **100%** | ~45 ms |
| Harder ambiguous | 25 | **76%** (19/25) | **76%** | **80%** | **88%** | ~48 ms |

**How to read this:** the clean set (10 incidents per failure class, clear
signals) proves the pipeline works end to end — it is a sanity baseline,
not a production claim. The harder set dilutes the primary signal, bleeds
in a secondary defect's metrics, and removes class keywords from logs;
76% there is the honest number, and three misses are `unknown` at zero
confidence — the system declines to guess rather than misdiagnosing.
Patch validation means the generated SQL actually executed in a DuckDB
sandbox seeded with the defect and passed guardrail, contract, null and
uniqueness checks. Quality gates on both sets run in CI, so a regression
fails the build. An LLM provider must beat this deterministic baseline on
the same suite to justify its cost.

Full explanation — metric definitions, achievements, limitations and
reproduction steps: [docs/results.md](docs/results.md).
Reproduce: `python -m evals.run_evals`.

**Roadmap**
- Next: real ADF/Databricks tool handlers, Azure OpenAI eval comparison,
  persistent checkpointer, hosted demo.

## Quickstart

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

dataops-copilot demo --graph --approve   # full flow incl. validated patch
dataops-copilot demo --graph             # pauses at human approval
uvicorn app.api:app --reload             # FastAPI: /diagnose, /approve/{id}
streamlit run ui/streamlit_app.py        # UI (pip install -e ".[ui]")
dataops-copilot demo              # Phase 1 linear pipeline
dataops-copilot search-runbooks "schema drift column renamed"
dataops-copilot tools             # MCP-compatible tool descriptors
dataops-copilot eval-baseline     # triage accuracy on 50 labelled incidents
pytest                            # test suite
```

Azure OpenAI (optional): `pip install -e ".[llm]"`, copy `.env.example`
values into your environment, then
`dataops-copilot demo --graph --provider azure_openai`.

## How it works

```
triage ──> investigator ──> root_cause ──> [confidence >= 0.6?]
              ^   tools +        |                    | yes
              |   runbook RAG    +---- broaden        v
              +------------------  (max 2)   fix_generator ──> validator
                                                              │
                                                    approval (interrupt)
```

- **Contracts first:** every agent input/output is a Pydantic model in
  `app/schemas.py`. Agents only see `IncidentInput`; ground-truth labels
  live on `LabelledIncident` and are visible only to the eval harness, so
  agents cannot cheat.
- **Typed tools:** the Investigator calls `get_pipeline_logs`,
  `get_schema_diff`, `check_data_quality`, and `search_runbooks` through a
  registry whose descriptors are MCP-compatible (name, description, JSON
  input schema from Pydantic). Arguments are validated before execution;
  every call is recorded in the evidence bundle.
- **RAG with citations:** runbooks are chunked with stable citation ids
  (`runbook:schema_drift#0`), embedded, and retrieved by cosine similarity.
  Offline default is a deterministic hashing embedder + in-memory store;
  Azure OpenAI embeddings and a pgvector store sit behind the same
  interfaces for production.
- **Provider-agnostic LLM layer:** agents depend on a protocol, not a
  vendor SDK. The Azure OpenAI provider uses structured outputs so the
  model must return data matching the `RootCauseReport` contract, with
  guardrails against invented fix classes or dropped evidence.
- **Evidence-cited:** every root-cause report cites log lines, schema
  diffs, metrics, and runbook chunks.
- **Synthetic data only:** 50 generated incidents (schema drift, null
  spike, duplicate keys, type/format change, late data). No employer or
  production data.

## Project structure

```
app/
  schemas.py        # Pydantic contracts
  incidents.py      # synthetic labelled incident generator
  agents/
    triage.py       # classification + severity (deterministic baseline)
    investigator.py # tool calls + runbook RAG -> evidence bundle
    root_cause.py   # evidence-cited root-cause report
    fix_generator.py# read-only SQL patch proposal
    validator.py    # DuckDB sandbox execution + DQ checks
  guardrails.py     # destructive-SQL blocking
  api.py            # FastAPI service (diagnose / approve / tools / search)
  tools/registry.py # typed tools, MCP-compatible descriptors
  rag.py            # chunking, embedders, vector stores (memory / pgvector)
  llm.py            # provider protocol, deterministic + Azure OpenAI
  graph.py          # LangGraph workflow with confidence loop
  pipeline.py       # Phase 1 linear runner
  retry.py          # exponential-backoff retries
  cli.py            # demo / search-runbooks / tools / eval-baseline
data/runbooks/      # incident runbooks (RAG corpus)
ui/streamlit_app.py # Streamlit UI with agent timeline + approval
evals/              # eval harness (expanded in Phase 4)
tests/
```

## Evals

`dataops-copilot eval-baseline` reports triage accuracy per class on the
labelled set. Only measured numbers are reported — see the eval output,
not this README, for the current figure. Note the synthetic signals are
clean by design; the harder ambiguous incident set arrives with the
Phase 4 eval suite.
