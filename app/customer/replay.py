"""Replayable customer incident scenarios (FDE Phase A).

Replay mode lets any reviewer run the full customer workflow with no cloud
keys and no bill: recorded incident fixtures are fed through the same agent
graph used live. Each scenario carries the business story from the discovery
brief so a demo starts from customer impact, not from a log line.

Ground-truth labels are never exposed here; scenarios carry only the
``IncidentInput`` an agent is allowed to see.
"""

from __future__ import annotations

from pydantic import BaseModel

from app.incidents import generate_incidents
from app.schemas import IncidentInput, IncidentType

_SCENARIO_COPY: dict[IncidentType, tuple[str, str, str]] = {
    IncidentType.SCHEMA_DRIFT: (
        "schema_drift",
        "Nightly sales pipeline fails after upstream column rename",
        "The 9 am sales dashboard will be stale for the business meeting.",
    ),
    IncidentType.NULL_SPIKE: (
        "null_spike",
        "Customer feed starts emitting nulls for a required field",
        "Silent wrong numbers in customer reporting if bad data loads.",
    ),
    IncidentType.DUPLICATE_KEYS: (
        "duplicate_keys",
        "Replayed upstream batch double-delivers order rows",
        "Revenue is double-counted until duplicates are removed.",
    ),
    IncidentType.TYPE_FORMAT_CHANGE: (
        "type_format_change",
        "Upstream changes the event timestamp format",
        "Parsing fails for most rows; payments reporting stops.",
    ),
    IncidentType.LATE_DATA: (
        "late_data",
        "Inventory snapshot arrives hours late",
        "Stock dashboards show yesterday's position as if it were current.",
    ),
}


class ReplayScenario(BaseModel):
    scenario_id: str
    title: str
    business_impact: str
    incident: IncidentInput

    def summary(self) -> dict:
        return {
            "scenario_id": self.scenario_id,
            "title": self.title,
            "business_impact": self.business_impact,
            "incident_id": self.incident.incident_id,
            "pipeline_name": self.incident.pipeline_name,
            "table_name": self.incident.table_name,
        }


def build_replay_scenarios(seed: int = 42) -> list[ReplayScenario]:
    """One replayable scenario per failure class, deterministic by seed."""
    scenarios: list[ReplayScenario] = []
    seen: set[IncidentType] = set()
    for labelled in generate_incidents(seed=seed):
        kind = labelled.ground_truth_type
        if kind in seen or kind not in _SCENARIO_COPY:
            continue
        seen.add(kind)
        scenario_id, title, impact = _SCENARIO_COPY[kind]
        incident = labelled.incident
        if kind is IncidentType.SCHEMA_DRIFT:
            # The headline discovery-brief story: nightly sales reporting.
            incident = incident.model_copy(
                update={
                    "pipeline_name": "adf_sales_daily",
                    "table_name": "gold.sales_daily",
                }
            )
        scenarios.append(
            ReplayScenario(
                scenario_id=scenario_id,
                title=title,
                business_impact=impact,
                incident=incident,
            )
        )
    order = {copy[0]: index for index, copy in enumerate(_SCENARIO_COPY.values())}
    return sorted(scenarios, key=lambda s: order[s.scenario_id])
