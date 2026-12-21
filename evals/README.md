# Evals

Phase 1: `dataops-copilot eval-baseline` measures deterministic triage
accuracy on the 50-incident labelled set, per class.

Phase 4 expands this to: root-cause accuracy, fix validity in the sandbox,
citation grounding rate, guardrail tests (destructive SQL blocked, no
auto-apply), and cost/latency per incident — all run in CI.

Rule: only measured numbers are ever reported on the resume or README.
