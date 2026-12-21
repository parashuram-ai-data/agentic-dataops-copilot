# Demo

![Demo](assets/demo.svg)

Everything below is real captured output from this repo (deterministic
provider, fully offline, synthetic data only).

## 1. Full agent flow — diagnose, validate, approve

```bash
pip install -e ".[dev]"
dataops-copilot demo --graph --approve
```

```text
Incident INC-0011: pipeline=databricks_payments_etl table=gold.payments_daily

Agent trace:
  - triage: null_spike severity=high confidence=1.00
  - investigator(loop=0): tool_calls=4/4 evidence=7 runbook_hits=3
  - root_cause[deterministic]: fix_class=null_handling_and_source_contract confidence=1.00
  - fix_generator: null_handling_and_source_contract guardrails=ok
  - validator: PASSED checks=6/6 rows 20->8
  - human_approval: approved

Classification: null_spike (severity=high, confidence=1.00)
Root cause: Upstream source started emitting nulls for a required field, breaching the data-quality threshold.

Evidence:
  [log] 2026-12-21T02:00:00Z WARN  data quality check: null_rate(customer_id) above threshold
  [log] 2026-12-21T02:00:00Z ERROR DQ gate failed: required field customer_id has excessive nulls
  [log] 2026-12-21T02:00:00Z ERROR pipeline=databricks_payments_etl quarantined batch table=gold.payments_daily
  [metrics] rows=50000/50000 null_rate=59.49% dup_rate=0.19% parse_error_rate=0.26% freshness_lag=0.61h
  [runbook:runbook:null_spike#0] # Runbook: Null Spike
  [runbook:runbook:type_format_change#0] # Runbook: Type / Format Change
  [runbook:runbook:schema_drift#0] # Runbook: Schema Drift

Runbook citations:
  [runbook:null_spike#0] score=0.490
  [runbook:type_format_change#0] score=0.102
  [runbook:schema_drift#0] score=0.097

Recommended fix class: null_handling_and_source_contract
Next steps:
  - Identify which upstream field started emitting nulls
  - Agree a null-handling rule (reject, default, or quarantine)
  - Add a source data contract with null-rate SLA

Proposed patch (null_handling_and_source_contract):
  SELECT id, customer_id, amount, status, event_ts, updated_at FROM source_data WHERE customer_id IS NOT NULL
  Quarantine rows with null customer_id instead of failing the load; agree a null-rate SLA contract with the source owner.

Sandbox validation: PASSED (rows 20 -> 8)
  [ok ] guardrails: read-only SELECT, no forbidden SQL
  [ok ] patch_executes: returned 8 rows
  [ok ] contract_columns: all contract columns present
  [ok ] non_empty_output: 8 rows after patch
  [ok ] no_null_customer_id: 0 null customer_id rows
  [ok ] unique_primary_key: 0 duplicate ids

Approval status: approved (diagnosed in 346.0 ms)
```

Without `--approve`, the run **pauses at human approval**
(`approval_status: awaiting_approval`) and resumes the same LangGraph
thread when a human decides — via `--approve`/`--reject`, the FastAPI
`/approve/{thread_id}` endpoint, or the Streamlit UI buttons.

## 2. API flow

```bash
uvicorn app.api:app --reload
curl -X POST localhost:8000/diagnose -H 'Content-Type: application/json' -d '{}'
# -> approval_status: awaiting_approval, thread_id, patch, validation
curl -X POST localhost:8000/approve/<thread_id> \
  -H 'Content-Type: application/json' -d '{"approved": true}'
```

A full sample response is in
[`examples/sample-diagnosis.json`](../examples/sample-diagnosis.json).

## 3. Streamlit UI

```bash
pip install -e ".[ui]"
streamlit run ui/streamlit_app.py
```

Pick an incident, click **Diagnose**, watch the agent timeline, evidence,
patch SQL and sandbox checks, then Approve or Reject.

## 4. Evals with quality gates

```bash
python -m evals.run_evals
```

```text
clean: n=50 accuracy=100.00% fix_match=100.00% runbook_top1=100.00% patch_validation=100.00% p50=51.47ms p95=72.62ms
hard: n=25 accuracy=76.00% fix_match=76.00% runbook_top1=80.00% patch_validation=88.00% p50=51.67ms p95=65.66ms
  miss {'incident_id': 'HARD-0014', 'expected': 'duplicate_keys', 'predicted': 'unknown', 'confidence': 0.0}
  miss {'incident_id': 'HARD-0023', 'expected': 'late_data', 'predicted': 'null_spike', 'confidence': 1.0}
  miss {'incident_id': 'HARD-0017', 'expected': 'type_format_change', 'predicted': 'null_spike', 'confidence': 0.6}
  miss {'incident_id': 'HARD-0025', 'expected': 'late_data', 'predicted': 'unknown', 'confidence': 0.0}
  miss {'incident_id': 'HARD-0007', 'expected': 'null_spike', 'predicted': 'unknown', 'confidence': 0.0}
  miss {'incident_id': 'HARD-0021', 'expected': 'late_data', 'predicted': 'null_spike', 'confidence': 0.5}
[ok ] clean_classification_accuracy: 100.00% (gate 95%)
[ok ] clean_patch_validation_rate: 100.00% (gate 95%)
[ok ] clean_runbook_top1_rate: 100.00% (gate 90%)
[ok ] hard_classification_accuracy: 76.00% (gate 50%)
```

The clean set is a sanity baseline; the harder ambiguous set is the honest
number. Both are gated in CI. See [architecture](architecture.md) and the
[3-minute demo script](demo-script.md).
