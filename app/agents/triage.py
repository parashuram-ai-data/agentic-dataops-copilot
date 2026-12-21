"""Triage agent (Phase 1: deterministic baseline).

Scores each incident class from three independent signal families — log
keywords, data-quality metrics, and schema diff — then normalises to a
confidence. This baseline is what the Phase 2 LLM agent must beat in evals;
keeping a strong non-LLM baseline is deliberate, not a shortcut.
"""

from __future__ import annotations

from app.schemas import (
    IncidentClassification,
    IncidentInput,
    IncidentType,
    Severity,
)

LOG_SIGNALS: dict[IncidentType, list[str]] = {
    IncidentType.SCHEMA_DRIFT: ["cannot resolve", "schema mismatch", "not found"],
    IncidentType.NULL_SPIKE: ["null_rate", "excessive nulls", "dq gate failed"],
    IncidentType.DUPLICATE_KEYS: ["duplicate primary keys", "multiple source rows", "replay"],
    IncidentType.TYPE_FORMAT_CHANGE: ["parse failures", "does not match expected format", "cast errors"],
    IncidentType.LATE_DATA: ["freshness sla", "not yet available", "upstream late", "partial data"],
}


def schema_diff(incident: IncidentInput) -> tuple[set[str], set[str], list[str]]:
    """Return (added, removed, type-changed) column names."""
    before = {c.name: c.data_type for c in incident.schema_before}
    after = {c.name: c.data_type for c in incident.schema_after}
    added = set(after) - set(before)
    removed = set(before) - set(after)
    type_changed = [n for n in before.keys() & after.keys() if before[n] != after[n]]
    return added, removed, type_changed


class TriageAgent:
    name = "triage"

    def run(self, incident: IncidentInput) -> IncidentClassification:
        scores: dict[IncidentType, float] = {t: 0.0 for t in LOG_SIGNALS}
        signals: list[str] = []
        log_text = "\n".join(incident.logs).lower()

        for kind, keywords in LOG_SIGNALS.items():
            for kw in keywords:
                if kw in log_text:
                    scores[kind] += 2.0
                    signals.append(f"log contains '{kw}' -> {kind.value}")

        m = incident.metrics
        if m.null_rate > max(0.10, 5 * m.baseline_null_rate):
            scores[IncidentType.NULL_SPIKE] += 3.0
            signals.append(f"null_rate={m.null_rate:.2%} vs baseline {m.baseline_null_rate:.2%}")
        if m.duplicate_key_rate > 0.02:
            scores[IncidentType.DUPLICATE_KEYS] += 3.0
            signals.append(f"duplicate_key_rate={m.duplicate_key_rate:.2%}")
        if m.parse_error_rate > 0.05:
            scores[IncidentType.TYPE_FORMAT_CHANGE] += 3.0
            signals.append(f"parse_error_rate={m.parse_error_rate:.2%}")
        if m.freshness_lag_hours > 4.0:
            scores[IncidentType.LATE_DATA] += 3.0
            signals.append(f"freshness_lag={m.freshness_lag_hours}h")
        if m.expected_row_count and m.row_count < 0.5 * m.expected_row_count:
            scores[IncidentType.LATE_DATA] += 1.0
            signals.append(f"row_count {m.row_count} << expected {m.expected_row_count}")

        added, removed, type_changed = schema_diff(incident)
        if added or removed:
            # A schema diff is near-definitive evidence, so it outweighs
            # metric bleed from a secondary defect.
            scores[IncidentType.SCHEMA_DRIFT] += 5.0
            signals.append(f"schema diff added={sorted(added)} removed={sorted(removed)}")
        if type_changed:
            scores[IncidentType.TYPE_FORMAT_CHANGE] += 2.0
            signals.append(f"column type changed: {type_changed}")

        best_type = max(scores, key=lambda t: scores[t])
        total = sum(scores.values())
        if total == 0 or scores[best_type] == 0:
            return IncidentClassification(
                incident_type=IncidentType.UNKNOWN,
                severity=Severity.MEDIUM,
                confidence=0.0,
                signals=signals,
            )

        confidence = round(scores[best_type] / total, 3)
        return IncidentClassification(
            incident_type=best_type,
            severity=self._severity(incident, best_type),
            confidence=confidence,
            signals=signals,
        )

    @staticmethod
    def _severity(incident: IncidentInput, kind: IncidentType) -> Severity:
        m = incident.metrics
        if kind is IncidentType.SCHEMA_DRIFT and m.row_count == 0:
            return Severity.CRITICAL
        impact = max(m.null_rate, m.duplicate_key_rate, m.parse_error_rate)
        if impact > 0.4 or m.freshness_lag_hours > 18:
            return Severity.HIGH
        if impact > 0.1 or m.freshness_lag_hours > 6:
            return Severity.MEDIUM
        return Severity.LOW
