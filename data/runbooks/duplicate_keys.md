# Runbook: Duplicate Keys
Symptoms: duplicate primary keys, merge conflicts, row count above expected.
Checks: replayed batch ids, retry behaviour, idempotency of the load.
Fix: idempotent upsert on primary key, deduplicate affected partition.
