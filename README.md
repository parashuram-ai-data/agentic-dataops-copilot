# Agentic DataOps Copilot

A multi-agent system that diagnoses failed data pipelines, proposes a
validated SQL/PySpark fix with cited evidence, and waits for **human
approval** before applying anything.

Built to combine production data engineering experience with agentic AI:
agent orchestration, tool calling, RAG grounding, structured outputs,
evals, guardrails, and observability.

## Status

**Phase 1 (current):** project scaffold, Pydantic agent contracts, a
50-incident synthetic labelled dataset (5 failure classes), deterministic
Triage + Root-Cause agents, CLI demo, baseline eval, tests, CI.

Phase 1 runs **fully offline** — no API keys. The deterministic agents are
the measured baseline that the Phase 2 LLM agents must beat.

**Roadmap**
- Phase 2: Investigator agent with tools (logs/schema/runbook RAG over
  pgvector), LangGraph state machine with retries and confidence loops,
  Azure OpenAI provider (provider-agnostic layer).
- Phase 3: Fix Generator + sandbox Validator (DuckDB), human-approval
  interrupt, FastAPI service, Streamlit UI with live agent timeline.
- Phase 4: full eval suite in CI (root-cause accuracy, fix validity,
  citation grounding, guardrails, cost/latency), OpenTelemetry tracing,
  architecture diagram and demo video.

## Quickstart

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

dataops-copilot demo              # diagnose one incident end-to-end
dataops-copilot demo --json       # structured result
dataops-copilot eval-baseline     # triage accuracy on 50 labelled incidents
pytest                            # test suite
```

## How it works (Phase 1)

```
IncidentInput ──> TriageAgent ──> RootCauseAgent ──> DiagnosisResult
                  (classify +     (evidence-cited    (human approval
                   severity)       report)            always required)
```

- **Contracts first:** every agent input/output is a Pydantic model in
  `app/schemas.py`. Agents only see `IncidentInput`; ground-truth labels
  live on `LabelledIncident` and are visible only to the eval harness, so
  agents cannot cheat.
- **Evidence-cited:** every root-cause report cites log lines, schema
  diffs, and metrics.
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
    root_cause.py   # evidence-cited root-cause report
  pipeline.py       # Phase 1 runner (LangGraph in Phase 2)
  cli.py            # demo / eval-baseline / generate
data/runbooks/      # incident runbooks (RAG corpus in Phase 2)
evals/              # eval harness (expanded in Phase 4)
tests/
```

## Evals

`dataops-copilot eval-baseline` reports triage accuracy per class on the
labelled set. Only measured numbers are reported — see the eval output,
not this README, for the current figure.
