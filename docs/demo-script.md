# 3-minute demo script

**Setup (before recording):** `pip install -e ".[ui]"`, terminal + browser ready.

1. **The problem (20s).** "Data pipelines fail at 2am — schema drift, null
   spikes, duplicate keys. On-call engineers grep logs and guess. This
   copilot diagnoses the failure, proposes a fix, validates it in a
   sandbox, and waits for human approval."

2. **Diagnose (60s).** Run `dataops-copilot demo --graph`. Walk the agent
   trace: triage classifies, investigator calls four typed tools and
   retrieves the runbook with citations, root-cause explains with evidence.

3. **Validated fix (40s).** Show the proposed SQL patch and the sandbox
   validation checks passing. Point out the guardrails: "A generated
   `DROP TABLE` would be blocked before it ever executes."

4. **Human approval (30s).** Show the run paused at
   `awaiting_approval`, then the Streamlit UI: approve the patch and watch
   the same LangGraph thread resume. "Nothing auto-applies. Ever."

5. **Evals (30s).** Run `python -m evals.run_evals`. "Clean set is a sanity
   baseline; the harder ambiguous set is the honest number. These gates run
   in CI, so a regression fails the build. An LLM provider has to beat the
   deterministic baseline here to justify its cost."
