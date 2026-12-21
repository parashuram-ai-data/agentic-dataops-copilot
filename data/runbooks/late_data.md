# Runbook: Late Data
Symptoms: freshness SLA breached, partition missing or partial, low row count.
Checks: upstream delivery status, revised ETA, downstream consumers at risk.
Fix: hold/mark stale, backfill on arrival, review freshness SLA and alerting.
