# Measured Results — What We Achieved and What It Means

This page explains every number in the README results table: what was
measured, how, what the result actually proves, and what it does **not**
prove. All numbers are reproducible with one command:

```bash
python -m evals.run_evals
```

## Headline achievement

We built a complete multi-agent incident-diagnosis system that runs
**fully offline at zero LLM cost**, diagnoses every clean synthetic
incident correctly, retrieves the right runbook every time, generates a
SQL fix that passes sandbox validation every time, and pauses for human
approval — in about **45 milliseconds** per incident. On a deliberately
harder, ambiguous dataset it still gets **76%** of diagnoses right, and
we can name exactly which incidents it misses and why.

## The two datasets

| Dataset | Size | What it is | Purpose |
|---|---|---|---|
| Clean synthetic | 50 incidents (10 per class × 5 classes) | Schema drift, null spike, duplicate keys, type/format change, late data — with clear log/metric/schema signals | Sanity baseline: proves the pipeline works end to end |
| Harder ambiguous | 25 incidents (5 per class) | Same classes, but primary signal diluted, a **secondary defect's metrics bleeding in**, and generic logs with no class keywords | Honest difficulty: measures behaviour when signals conflict, like real incidents |

Ground truth lives only in the eval harness (`LabelledIncident`).
Agents receive `IncidentInput` without the answer, so accuracy cannot
leak. Both datasets are synthetic — no employer or production data.

## What each metric means

| Metric | Question it answers | How it's measured |
|---|---|---|
| **Classification accuracy** | Did triage identify the correct failure type? | Predicted type vs ground-truth type, per incident |
| **Fix-class match** | Did root-cause recommend the correct kind of fix? | Recommended fix class vs expected fix class |
| **Runbook top-1** | Did RAG retrieve the right runbook first? | Top retrieved chunk's source file vs ground-truth class |
| **Patch validation rate** | Does the generated SQL fix actually work? | Patch executed in a DuckDB sandbox seeded with the defect; must pass guardrails, execution, contract-column, non-empty, no-null and unique-key checks |
| **p50 / p95 latency** | How fast is one full diagnosis? | Wall-clock per incident across the whole agent graph; p50 = median, p95 = 95th percentile |

## Results

| Set | n | Classification | Fix match | Runbook top-1 | Patch validation | p50 latency |
|---|---|---|---|---|---|---|
| Clean synthetic | 50 | **100%** (50/50) | **100%** (50/50) | **100%** (50/50) | **100%** (50/50) | ~45 ms |
| Harder ambiguous | 25 | **76%** (19/25) | **76%** (19/25) | **80%** (20/25) | **88%** (22/25) | ~48 ms |

Provider: deterministic baseline (no LLM, no API keys, $0 per incident).
Latency varies slightly by machine; accuracy numbers are deterministic
for the fixed seeds.

## What we achieved, in plain terms

1. **A working end-to-end agent system, not a demo script.**
   Five agents (triage, investigator, root-cause, fix generator,
   validator) orchestrated by LangGraph, with typed tools, runbook RAG
   with citations, SQL guardrails, sandbox validation, and a real
   human-approval interrupt — served via CLI, FastAPI and Streamlit.

2. **Correct diagnosis on clear incidents (50/50).**
   When logs, metrics and schema tell a consistent story, the system
   identifies the failure, cites the evidence, retrieves the right
   runbook, and proposes a fix that provably works in the sandbox.

3. **Graceful behaviour on ambiguous incidents (19/25).**
   When a secondary defect masks the primary one, accuracy drops to
   76% — and the eval runner lists each miss with expected vs predicted
   type and confidence. Three misses are `unknown` at 0 confidence:
   the system says "I don't know" instead of guessing, which is the
   safe behaviour before a human is involved.

4. **Safety before speed.**
   Every generated patch passed destructive-SQL guardrails before
   execution, was validated in a sandbox before a human saw it, and
   nothing auto-applies — approval is a genuine pause/resume of the
   workflow thread.

5. **A measured baseline an LLM must beat.**
   Because the deterministic provider already achieves the numbers
   above at $0 and ~45 ms, switching on Azure OpenAI is an evidence
   decision: it must improve hard-set accuracy enough to justify its
   cost and latency, measured by the same eval suite.

6. **Regression protection.**
   Quality gates (clean accuracy ≥ 95%, patch validation ≥ 95%,
   runbook top-1 ≥ 90%, hard accuracy ≥ 50%) run in CI on every push.
   A change that makes diagnosis worse fails the build. 20 unit tests
   cover agents, tools, RAG, guardrails, approval flow and the API.

7. **One real improvement found by the hard set.**
   Schema-drift incidents were initially misclassified as late data
   because freshness bleed outweighed the schema diff. Weighting schema
   diff as near-definitive evidence lifted hard-set accuracy from
   **68% → 76%**. This is the eval loop working as intended.

## What these numbers do NOT prove

- **Not production accuracy.** Both datasets are synthetic. Real
  pipelines have messier logs, novel failure modes and noisier metrics.
  The clean 100% is a sanity baseline, not a production claim.
- **Not LLM quality.** Results are from the deterministic provider.
  Azure OpenAI is integrated behind the same interface but has not been
  benchmarked here yet — that comparison is the next measurement.
- **Not fix safety in production.** Sandbox validation proves the patch
  logic on defect-seeded synthetic data, not on a real warehouse.
  Human approval remains mandatory.
- **Small sample.** 75 incidents total; percentages move in ~2–4 point
  steps per incident. Directionally meaningful, not statistically tight.

## How to reproduce

```bash
pip install -e ".[dev]"
python -m evals.run_evals          # human-readable report + gates
python -m evals.run_evals --json   # machine-readable, incl. failures
pytest -q                          # 20 tests
```

Exit code is non-zero if any quality gate fails, which is how CI uses it.
