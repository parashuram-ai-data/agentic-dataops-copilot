# Runbook: Schema Drift
Symptoms: "cannot resolve column", schema mismatch, zero rows written.
Checks: diff upstream schema vs contract; find renamed/dropped columns.
Fix: update schema mapping, add schema-contract validation, backfill.
