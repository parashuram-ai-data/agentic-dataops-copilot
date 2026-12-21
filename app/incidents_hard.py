"""Harder, ambiguous incidents (Phase 4).

The clean set is separable by design, so 50/50 there is only a sanity
baseline. This set adds the messiness of real incidents:

- a secondary defect's metrics bleeding into the primary incident
  (e.g. a null spike that also has elevated duplicates),
- diluted primary signals (borderline rates instead of extremes),
- generic log lines with the class keyword removed.

Ground truth stays on LabelledIncident, invisible to agents. Accuracy
here is expected to be below 100% — that gap is the honest number an
LLM provider must improve on to justify its cost.
"""

from __future__ import annotations

import random

from app.incidents import generate_incidents
from app.schemas import IncidentType, LabelledIncident

_SECONDARY = {
    IncidentType.SCHEMA_DRIFT: IncidentType.LATE_DATA,
    IncidentType.NULL_SPIKE: IncidentType.DUPLICATE_KEYS,
    IncidentType.DUPLICATE_KEYS: IncidentType.NULL_SPIKE,
    IncidentType.TYPE_FORMAT_CHANGE: IncidentType.NULL_SPIKE,
    IncidentType.LATE_DATA: IncidentType.NULL_SPIKE,
}


def _dilute_and_bleed(labelled: LabelledIncident, rng: random.Random) -> LabelledIncident:
    incident = labelled.incident.model_copy(deep=True)
    metrics = incident.metrics
    kind = labelled.ground_truth_type

    # Dilute the primary signal toward borderline.
    if kind is IncidentType.NULL_SPIKE:
        metrics.null_rate = round(rng.uniform(0.08, 0.25), 4)
    elif kind is IncidentType.DUPLICATE_KEYS:
        metrics.duplicate_key_rate = round(rng.uniform(0.015, 0.07), 4)
    elif kind is IncidentType.TYPE_FORMAT_CHANGE:
        metrics.parse_error_rate = round(rng.uniform(0.04, 0.15), 4)
    elif kind is IncidentType.LATE_DATA:
        metrics.freshness_lag_hours = round(rng.uniform(2.5, 6.0), 2)
        metrics.row_count = int(metrics.expected_row_count * rng.uniform(0.4, 0.7))

    # Bleed a secondary defect's signal in.
    secondary = _SECONDARY[kind]
    if secondary is IncidentType.NULL_SPIKE:
        metrics.null_rate = max(metrics.null_rate, round(rng.uniform(0.03, 0.13), 4))
    elif secondary is IncidentType.DUPLICATE_KEYS:
        metrics.duplicate_key_rate = max(
            metrics.duplicate_key_rate, round(rng.uniform(0.01, 0.045), 4)
        )
    elif secondary is IncidentType.LATE_DATA:
        metrics.freshness_lag_hours = max(
            metrics.freshness_lag_hours, round(rng.uniform(2.0, 5.5), 2)
        )

    # Replace logs with generic failure context (no class keywords),
    # as in real incidents where the error message is unhelpful.
    incident.logs = [
        f"ERROR pipeline={incident.pipeline_name} run failed table={incident.table_name}",
        "WARN  data quality checks reported anomalies; batch quarantined",
    ]
    incident.incident_id = incident.incident_id.replace("INC-", "HARD-")
    return LabelledIncident(
        incident=incident,
        ground_truth_type=labelled.ground_truth_type,
        ground_truth_root_cause=labelled.ground_truth_root_cause,
        expected_fix_class=labelled.expected_fix_class,
    )


def generate_hard_incidents(seed: int = 7, per_class: int = 5) -> list[LabelledIncident]:
    rng = random.Random(seed)
    clean = generate_incidents(count_per_class=per_class, seed=seed)
    return [_dilute_and_bleed(item, rng) for item in clean]
