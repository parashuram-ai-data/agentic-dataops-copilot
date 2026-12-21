# Agentic DataOps Copilot

A multi-agent system that diagnoses failed data pipelines, proposes a
validated SQL/PySpark fix with cited evidence, and waits for **human
approval** before applying anything.

Built to combine production data engineering experience with agentic AI:
agent orchestration, tool calling, RAG grounding, structured outputs,
evals, guardrails, and observability.

## Status

**Phase 2 (current):** LangGraph state machine, Investigator agent calling
typed tools (logs / schema diff / data-quality / runbook RAG), runbook
retrieval with citations, retries with backoff, a confidence loop that
broadens the investigation when confidence is low, and a provider-agnostic
LLM layer (deterministic offline baseline; Azure OpenAI structured outputs
when configured).

Phase 1 delivered the scaffold: Pydantic agent contracts, a 50-incident
synthetic labelled dataset (5 failure classes), deterministic Triage +
Root-Cause agents, CLI, baseline eval, tests, CI.

Everything runs **fully offline** by default — no API keys. The
deterministic provider is the measured baseline the LLM provider must beat.

**Roadmap**
- Phase 3: Fix Generator + sandbox Validator (DuckDB), human-approval
  interrupt, FastAPI service, Streamlit UI with live agent timeline.
- Phase 4: full eval suite in CI (root-cause accuracy, fix validity,
  citation grounding, guardrails, cost/latency), OpenTelemetry tracing,
  architecture diagram and demo video.

## Quickstart

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

dataops-copilot demo --graph      # LangGraph + tools + runbook RAG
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
triage ──> investigator ──> root_cause ──> [confidence >= 0.6?] ──> result
              ^   tools +        |                    |
              |   runbook RAG    +---- broaden -------+
              +------------------  (max 2 loops)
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
  tools/registry.py # typed tools, MCP-compatible descriptors
  rag.py            # chunking, embedders, vector stores (memory / pgvector)
  llm.py            # provider protocol, deterministic + Azure OpenAI
  graph.py          # LangGraph workflow with confidence loop
  pipeline.py       # Phase 1 linear runner
  retry.py          # exponential-backoff retries
  cli.py            # demo / search-runbooks / tools / eval-baseline
data/runbooks/      # incident runbooks (RAG corpus)
evals/              # eval harness (expanded in Phase 4)
tests/
```

## Evals

`dataops-copilot eval-baseline` reports triage accuracy per class on the
labelled set. Only measured numbers are reported — see the eval output,
not this README, for the current figure. Note the synthetic signals are
clean by design; the harder ambiguous incident set arrives with the
Phase 4 eval suite.
