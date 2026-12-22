# Agentic DataOps Copilot

**A multi-agent AI system that diagnoses failed data pipelines, proposes a
validated SQL fix with cited evidence, and waits for human approval before
applying anything.**

[![CI](https://github.com/parashuram-ai-data/agentic-dataops-copilot/actions/workflows/ci.yml/badge.svg)](https://github.com/parashuram-ai-data/agentic-dataops-copilot/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.11%2B-blue)
![LangGraph](https://img.shields.io/badge/LangGraph-multi--agent-purple)
![FastAPI](https://img.shields.io/badge/FastAPI-service-teal)
![Evals](https://img.shields.io/badge/evals-CI%20quality%20gates-green)

> **For recruiters — 30-second summary:** I am a Senior Azure Data Engineer
> working in Generative AI (Azure Databricks, PySpark, ADF, Azure OpenAI,
> RAG, LLMs). This project is where those two worlds meet: five cooperating agents built on
> LangGraph, typed tool calling, runbook RAG with citations, SQL
> guardrails, sandbox validation, a human-in-the-loop approval interrupt,
> and an eval suite with CI quality gates. It runs fully offline at zero
> LLM cost, diagnoses 50/50 clean synthetic incidents correctly and 76%
> of deliberately ambiguous ones, in ~45 ms each — measured, reproducible,
> and honest about its limits. Azure OpenAI is integrated behind the same
> interface and must beat that baseline to justify its cost.

## The problem

When a production data pipeline fails at 3 a.m. — schema drift, a null
spike, duplicate keys, a date-format change, late-arriving data — an
engineer manually reads logs, diffs schemas, checks data-quality metrics,
searches runbooks, writes a fix, and hopes it works. This copilot
automates the investigation and the fix proposal, but **never the
decision**: a human approves or rejects every patch.

## What it does

1. **Triage** classifies the failure type and severity.
2. **Investigator** calls typed tools (pipeline logs, schema diff,
   data-quality metrics) and retrieves runbook chunks via RAG — every
   tool call recorded, every claim citable.
3. **Root-cause** agent produces an evidence-cited report. Low confidence
   loops back for a broader investigation (max 2 rounds).
4. **Fix generator** proposes a read-only SQL patch.
5. **Guardrails + validator** block destructive SQL, then execute the
   patch in a DuckDB sandbox seeded with the defect and run data-quality
   checks (contract columns, nulls, key uniqueness).
6. **Human approval** — the workflow genuinely pauses (LangGraph
   interrupt + checkpointer) until a person approves or rejects.

## Customer deployment edition (FDE Phase A)

The same graph, wrapped in the shell a Forward Deployed Engineer installs
into a customer environment — scoped in a
[discovery brief](docs/discovery-brief.md) written before code:

- **Per-customer config, not code forks** — users, roles, pipelines in
  scope, allowlisted actions, ROI assumptions and success targets in
  `config/reference-customer.json` (a simulated reference customer,
  honestly labelled; no real client is claimed).
- **RBAC** — viewer (VP: scenarios + ROI), approver (on-call engineer:
  run replay, approve/reject), admin (platform lead: audit + config).
  Roles are derived from config, never from the request.
- **Replay mode** — five recorded customer scenarios (starting with the
  nightly sales pipeline failing after an upstream column rename) run
  through the real approval interrupt with no cloud keys.
- **Append-only audit trail** — every agent and human action hash-chained;
  editing history breaks the chain and is detected.
- **Executive ROI dashboard** — acceptance rate, measured diagnosis time,
  $0 LLM cost on the deterministic provider, and estimated triage/cost
  savings with the assumptions printed beside them (42 min/incident,
  14 h/month, $840/month estimated — labelled as estimates, not revenue).

Try it: `dataops-copilot customer-demo` ·
Details: [docs/customer-deployment.md](docs/customer-deployment.md).

## Demo

![Demo](docs/assets/demo.svg)

Real captured output — full agent flow, API approve flow, Streamlit UI
steps, eval report: [docs/demo.md](docs/demo.md).

## Complete architecture

![Complete architecture](docs/assets/complete-architecture-v2.svg)

End-to-end data flow, sequence diagram, agent state machine, data
contracts, tools & RAG, LLM layer, three safety gates, entry points,
observability, eval loop, production deployment view and failure modes:
[docs/complete-architecture.md](docs/complete-architecture.md).
Layering view: [docs/clean-architecture.md](docs/clean-architecture.md).

## Measured results — what was achieved

| Set | n | Classification | Fix match | Runbook top-1 | Patch validation | p50 latency |
|---|---|---|---|---|---|---|
| Clean synthetic | 50 | **100%** (50/50) | **100%** | **100%** | **100%** | ~45 ms |
| Harder ambiguous | 25 | **76%** (19/25) | **76%** | **80%** | **88%** | ~48 ms |

**How to read this:** the clean set (10 incidents per failure class, clear
signals) proves the pipeline works end to end — a sanity baseline, not a
production claim. The harder set dilutes the primary signal, bleeds in a
secondary defect's metrics, and removes class keywords from logs; 76%
there is the honest number, and three misses are `unknown` at zero
confidence — the system declines to guess rather than misdiagnosing.
Patch validation means the generated SQL actually executed in a sandbox
seeded with the defect and passed guardrail, contract, null and
uniqueness checks. Quality gates run in CI, so a regression fails the
build. Full explanation, metric definitions, limitations and reproduction
steps: [docs/results.md](docs/results.md).
Reproduce: `python -m evals.run_evals`.

## Skills this project demonstrates

| Area | Evidence in this repo |
|---|---|
| Agent orchestration | LangGraph state machine, confidence loop, human-approval interrupt with pause/resume (`app/graph.py`) |
| Tool calling | Typed, MCP-compatible tool registry with Pydantic-validated arguments (`app/tools/registry.py`) |
| RAG | Runbook chunking, stable citation ids, cosine retrieval; Azure OpenAI embeddings + pgvector behind the same interface (`app/rag.py`) |
| Structured outputs | Pydantic contracts for every agent; Azure OpenAI provider must return schema-valid reports (`app/schemas.py`, `app/llm.py`) |
| Guardrails & safety | Destructive-SQL blocking, sandbox validation, mandatory human approval (`app/guardrails.py`, `app/agents/validator.py`) |
| Evals | Labelled datasets, accuracy/retrieval/validation/latency metrics, CI quality gates (`evals/run_evals.py`) |
| APIs & UI | FastAPI service (diagnose/approve/tools/search), Streamlit UI with agent timeline (`app/api.py`, `ui/`) |
| Forward deployed delivery | Discovery brief, per-customer config, RBAC, replay scenarios, hash-chained audit log, ROI dashboard with printed assumptions (`app/customer/`, `docs/discovery-brief.md`) |
| Engineering practice | 26 tests, ruff, GitHub Actions CI, retries with backoff, optional OpenTelemetry tracing |
| Data engineering | Failure classes and fixes drawn from real Azure Databricks / ADF / PySpark pipeline work; synthetic data only |

## Tech stack

Python 3.11+ · LangGraph · Pydantic · FastAPI · DuckDB · Streamlit ·
Azure OpenAI (optional) · pgvector (optional) · OpenTelemetry (optional) ·
pytest · ruff · GitHub Actions

Everything runs **fully offline by default** — no API keys, $0 per
incident. The deterministic provider is the measured baseline; the LLM
provider must beat it on the same eval suite to justify its cost.

## Quickstart

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

dataops-copilot demo --graph --approve   # full flow incl. validated patch
dataops-copilot demo --graph             # pauses at human approval
dataops-copilot customer-demo            # FDE Phase A: replay + RBAC + audit + ROI
python -m evals.run_evals                # measured results + quality gates
uvicorn app.api:app --reload             # FastAPI: /diagnose, /customer/*
streamlit run ui/streamlit_app.py        # UI (pip install -e ".[ui]")
pytest -q                                # 26 tests
```

Azure OpenAI (optional): `pip install -e ".[llm]"`, set the values from
`.env.example`, then `dataops-copilot demo --graph --provider azure_openai`.

**Docker:**

```bash
docker build -t agentic-dataops-copilot .
docker run -p 8000:8000 agentic-dataops-copilot        # FastAPI on :8000
docker run --rm agentic-dataops-copilot dataops-copilot demo --graph --approve
```

## Key design decisions

- **Contracts first.** Every agent input/output is a Pydantic model.
  Agents see only `IncidentInput`; ground-truth labels live on
  `LabelledIncident`, visible only to the eval harness — agents cannot
  read the answer, so accuracy cannot leak.
- **Deterministic baseline before LLM.** If a $0 rule-based provider
  already scores 76% on ambiguous incidents, an LLM has to *earn* its
  cost and latency on the same suite. This is how production AI should
  be justified.
- **Safety in layers.** Guardrails reject destructive SQL → sandbox
  proves the patch on defect-seeded data → human approves. No single
  layer is trusted alone, and nothing auto-applies.
- **Evidence or it didn't happen.** Root-cause reports cite log lines,
  schema diffs, metrics and runbook chunks (`runbook:schema_drift#0`);
  every tool call is recorded in the evidence bundle.
- **Provider-agnostic.** Agents depend on an `LLMProvider` protocol, not
  a vendor SDK; embedders and vector stores sit behind interfaces with
  offline defaults and production adapters (Azure OpenAI, pgvector).

## Project structure

```
app/
  schemas.py         # Pydantic contracts
  incidents.py       # 50 clean synthetic labelled incidents
  incidents_hard.py  # 25 harder ambiguous incidents
  agents/            # triage, investigator, root_cause, fix_generator, validator
  guardrails.py      # destructive-SQL blocking
  graph.py           # LangGraph workflow: confidence loop + approval interrupt
  tools/registry.py  # typed tools, MCP-compatible descriptors
  rag.py             # chunking, embedders, vector stores (memory / pgvector)
  llm.py             # provider protocol: deterministic + Azure OpenAI
  api.py             # FastAPI service (core + /customer/*)
  customer/          # FDE Phase A: config, RBAC, audit, replay, ROI service
  observability.py   # optional OpenTelemetry tracing
  cli.py             # demo / customer-demo / search-runbooks / tools / eval-baseline
config/              # per-customer deployment config (reference customer)
data/runbooks/       # incident runbooks (RAG corpus)
evals/run_evals.py   # eval suite with CI quality gates
ui/streamlit_app.py  # Streamlit UI with agent timeline + approval + ROI
docs/                # discovery brief, customer deployment, architecture, results
tests/               # 26 tests
```

## Build history

Built in four phases, each published and verified: **Phase 1** scaffold
(contracts, dataset, triage/root-cause, CLI, CI) → **Phase 2** LangGraph,
tools, RAG, LLM layer → **Phase 3** fix generator, guardrails, sandbox
validator, approval interrupt, FastAPI, Streamlit → **Phase 4** eval
suite with quality gates, harder dataset, observability, architecture
and results documentation. **FDE Phase A** then added the customer
deployment shell: discovery brief, per-customer config, RBAC, replay
scenarios, hash-chained audit log and executive ROI dashboard.

**Roadmap:** FDE Phase B real integrations (ADF/Databricks, Jira/Slack,
GitHub via MCP) · Phase C 300-case evals + safety set + Azure OpenAI
comparison · Phase D one-command deployment kit, runbook and onboarding
playbook · persistent checkpointer · hosted demo.

## About the author

**Parashuram G** — Senior Azure Data Engineer working in Generative AI
(Azure Databricks, PySpark, ADF, Azure OpenAI, RAG, LLMs), focused on
Agentic AI engineering.
Portfolio: [parashuram-ai-data.github.io](https://parashuram-ai-data.github.io/) ·
LinkedIn: [linkedin.com/in/parashuram-g-30b465451](https://www.linkedin.com/in/parashuram-g-30b465451)

*Synthetic data only — no employer or production data is used anywhere in
this project.*
