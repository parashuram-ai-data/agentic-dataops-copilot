# Runbook: Type / Format Change
Symptoms: parse/cast errors spike, e.g. date format changed upstream.
Checks: sample raw values before/after, column type in source schema.
Fix: parser accepts both formats during transition, reprocess quarantined rows.
