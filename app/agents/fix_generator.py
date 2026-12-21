"""Fix Generator agent (Phase 3): proposes a read-only SQL patch.

Deterministic templates per failure class (the baseline an LLM patch
generator must beat in Phase 4 evals). Every patch passes the SQL
guardrails before it can reach the Validator or a human approver.
The sandbox source table is named ``source_data``.
"""

from __future__ import annotations

from app.guardrails import check_sql_safety
from app.schemas import IncidentInput, IncidentType, PatchProposal, RootCauseReport

_PATCHES: dict[IncidentType, tuple[str, str]] = {
    IncidentType.SCHEMA_DRIFT: (
        ("SELECT id, customer_id, amount_usd AS amount, status, event_ts, updated_at "
        "FROM source_data"),
        ("Map the renamed upstream column amount_usd back to the contract "
        "column amount; add a schema-contract check so the next rename fails fast."),
    ),
    IncidentType.NULL_SPIKE: (
        ("SELECT id, customer_id, amount, status, event_ts, updated_at "
        "FROM source_data WHERE customer_id IS NOT NULL"),
        ("Quarantine rows with null customer_id instead of failing the load; "
        "agree a null-rate SLA contract with the source owner."),
    ),
    IncidentType.DUPLICATE_KEYS: (
        ("SELECT id, customer_id, amount, status, event_ts, updated_at FROM ("
        "SELECT *, ROW_NUMBER() OVER (PARTITION BY id ORDER BY updated_at DESC) AS rn "
        "FROM source_data) WHERE rn = 1"),
        ("Deduplicate on the primary key keeping the latest row; switch the "
        "load to an idempotent upsert so replays cannot reintroduce duplicates."),
    ),
    IncidentType.TYPE_FORMAT_CHANGE: (
        ("SELECT id, customer_id, amount, status, "
        "strptime(event_ts, '%d/%m/%Y') AS event_ts, updated_at FROM source_data"),
        ("Parse the new upstream date format (dd/MM/yyyy); accept both formats "
        "during the transition and reprocess quarantined rows."),
    ),
    IncidentType.LATE_DATA: (
        ("SELECT id, customer_id, amount, status, event_ts, updated_at "
        "FROM source_data WHERE event_ts IS NOT NULL"),
        ("Backfill the late partition once the source lands; hold downstream "
        "consumers and review the freshness SLA and alerting."),
    ),
}


class FixGeneratorAgent:
    name = "fix_generator"

    def run(self, incident: IncidentInput, report: RootCauseReport) -> PatchProposal:
        kind = report.incident_type
        if kind not in _PATCHES:
            sql = "SELECT * FROM source_data WHERE 1 = 0"
            explanation = "No automated patch for an unknown incident; escalate to a human."
        else:
            sql, explanation = _PATCHES[kind]
        ok, notes = check_sql_safety(sql)
        return PatchProposal(
            fix_class=report.recommended_fix_class,
            sql=sql,
            explanation=explanation,
            guardrail_ok=ok,
            guardrail_notes=notes,
        )
