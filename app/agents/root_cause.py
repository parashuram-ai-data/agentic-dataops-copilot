"""Root-cause agent (Phase 1: deterministic, evidence-cited).

Turns the triage classification into a report where every claim points at a
concrete piece of evidence (a log line, a schema diff, or a metric). In
Phase 2 an LLM reasons over the same evidence bundle; the citation
requirement stays.
"""

from __future__ import annotations

from app.agents.triage import LOG_SIGNALS, schema_diff
from app.incidents import FIX_CLASSES, ROOT_CAUSES
from app.schemas import (
    Evidence,
    EvidenceBundle,
    Hypothesis,
    IncidentClassification,
    IncidentInput,
    IncidentType,
    RootCauseReport,
)

NEXT_STEPS: dict[IncidentType, list[str]] = {
    IncidentType.SCHEMA_DRIFT: [
        "Confirm the upstream rename/drop with the source owner",
        "Update the schema mapping and add a schema-contract check",
        "Backfill the failed partition after approval",
    ],
    IncidentType.NULL_SPIKE: [
        "Identify which upstream field started emitting nulls",
        "Agree a null-handling rule (reject, default, or quarantine)",
        "Add a source data contract with null-rate SLA",
    ],
    IncidentType.DUPLICATE_KEYS: [
        "Check for a replayed upstream batch / retry without idempotency",
        "Switch the load to an idempotent upsert on the primary key",
        "Deduplicate the affected partition after approval",
    ],
    IncidentType.TYPE_FORMAT_CHANGE: [
        "Confirm the new upstream format and its start time",
        "Update the parser to accept both formats during transition",
        "Reprocess quarantined rows after approval",
    ],
    IncidentType.LATE_DATA: [
        "Check upstream delivery status and revised ETA",
        "Hold downstream consumers or mark the partition stale",
        "Backfill once the source lands; review the freshness SLA",
    ],
    IncidentType.UNKNOWN: [
        "Escalate to a human on-call engineer with the evidence bundle",
    ],
}


class RootCauseAgent:
    name = "root_cause"

    def run(
        self,
        incident: IncidentInput,
        classification: IncidentClassification,
        bundle: EvidenceBundle | None = None,
    ) -> RootCauseReport:
        kind = classification.incident_type
        # Phase 2: prefer the Investigator's tool/RAG evidence bundle.
        evidence = bundle.evidence if bundle and bundle.evidence else self._collect_evidence(
            incident, kind
        )
        hypotheses = [
            Hypothesis(
                incident_type=kind,
                explanation=ROOT_CAUSES.get(kind, "Insufficient signal to determine root cause."),
                confidence=classification.confidence,
            )
        ]
        return RootCauseReport(
            incident_type=kind,
            root_cause=ROOT_CAUSES.get(kind, "Unknown — needs human investigation."),
            confidence=classification.confidence,
            evidence=evidence,
            hypotheses=hypotheses,
            recommended_fix_class=FIX_CLASSES.get(kind, "manual_investigation"),
            next_steps=NEXT_STEPS[kind],
        )

    @staticmethod
    def _collect_evidence(incident: IncidentInput, kind: IncidentType) -> list[Evidence]:
        evidence: list[Evidence] = []
        keywords = LOG_SIGNALS.get(kind, [])
        for line in incident.logs:
            if any(kw in line.lower() for kw in keywords):
                evidence.append(Evidence(source="log", detail=line.strip()))

        added, removed, type_changed = schema_diff(incident)
        if added or removed:
            evidence.append(
                Evidence(
                    source="schema_diff",
                    detail=f"added={sorted(added)} removed={sorted(removed)}",
                )
            )
        if type_changed:
            evidence.append(
                Evidence(source="schema_diff", detail=f"type changed: {type_changed}")
            )

        m = incident.metrics
        evidence.append(
            Evidence(
                source="metrics",
                detail=(
                    f"rows={m.row_count}/{m.expected_row_count} "
                    f"null_rate={m.null_rate:.2%} dup_rate={m.duplicate_key_rate:.2%} "
                    f"parse_error_rate={m.parse_error_rate:.2%} "
                    f"freshness_lag={m.freshness_lag_hours}h"
                ),
            )
        )
        return evidence
