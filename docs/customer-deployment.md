# Customer Deployment Shell — FDE Phase A

Phase A wraps the existing agent graph in the controls a customer asks for
first: per-customer config, role-based access, replayable incidents, an
append-only audit trail, and an executive ROI dashboard.

## Try it

```bash
dataops-copilot customer-demo                      # schema-drift sales scenario
dataops-copilot customer-demo --scenario null_spike --reject
dataops-copilot customer-demo --user vp.data       # viewer: correctly denied
```

API equivalent:

```bash
uvicorn app.api:app --reload
curl -H "X-User-Id: vp.data" localhost:8000/customer/scenarios
curl -X POST -H "X-User-Id: oncall.engineer" localhost:8000/customer/replay/schema_drift
curl -X POST -H "X-User-Id: oncall.engineer" -H "Content-Type: application/json" \
  -d '{"approved": true}' localhost:8000/customer/approve/<thread_id>
curl -H "X-User-Id: vp.data" localhost:8000/customer/roi
curl -H "X-User-Id: platform.admin" localhost:8000/customer/audit
```

## How it works

- **Config, not code forks.** `config/reference-customer.json` names users
  and roles, pipelines in scope, allowlisted actions, ROI assumptions and
  success targets. A new customer is a new config file
  (`CUSTOMER_CONFIG_PATH` env var for the API, `--config` for the CLI).
- **RBAC.** viewer = scenarios + ROI dashboard; approver = viewer + start
  replay + approve/reject; admin = approver + audit trail + config. The
  role is derived from config, never from the request. Production replaces
  the `X-User-Id` header with customer SSO/OIDC identity.
- **Replay mode.** Five recorded scenarios (one per failure class) run
  through the same LangGraph workflow used live, pausing at the real
  human-approval interrupt. No cloud keys, no bill, fully demoable inside a
  customer network.
- **Audit trail.** Every action (`replay_started`, `diagnosis_completed`,
  `approval_requested`, `approval_decided`) is appended to a hash-chained
  JSONL log (`AUDIT_LOG_PATH`, default `data/audit/customer-audit.jsonl`).
  Editing or deleting a past event breaks the chain; `verify()` detects it.
  There is no update or delete API.
- **ROI dashboard.** Incidents handled, awaiting/approved/rejected,
  acceptance rate, median measured diagnosis time, LLM cost per incident
  ($0 on the deterministic provider), audit event count and chain validity,
  plus estimated triage/cost savings with the assumptions printed beside
  them. Estimates are labelled as estimates.

## What Phase A deliberately does not do

No live Azure/Jira/Slack/GitHub calls yet (Phase B), no 300-case eval set
yet (Phase C), no deployment kit yet (Phase D). Phase A proves the customer
shell those phases plug into.
