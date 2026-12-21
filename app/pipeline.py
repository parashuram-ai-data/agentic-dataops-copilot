"""Diagnosis pipeline: Triage -> Root Cause (Phase 1).

Phase 2 replaces this linear runner with a LangGraph state machine adding
the Investigator (tools + RAG), Fix Generator, Validator, and a
human-approval interrupt. The agent contracts in ``app.schemas`` stay the
same, which is the point of defining them first.
"""

from __future__ import annotations

import time

from app.agents.root_cause import RootCauseAgent
from app.agents.triage import TriageAgent
from app.schemas import DiagnosisResult, IncidentInput


class DiagnosisPipeline:
    def __init__(
        self,
        triage: TriageAgent | None = None,
        root_cause: RootCauseAgent | None = None,
    ) -> None:
        self.triage = triage or TriageAgent()
        self.root_cause = root_cause or RootCauseAgent()

    def run(self, incident: IncidentInput) -> DiagnosisResult:
        start = time.perf_counter()
        trace: list[str] = []

        classification = self.triage.run(incident)
        trace.append(
            f"triage: {classification.incident_type.value} "
            f"severity={classification.severity.value} "
            f"confidence={classification.confidence:.2f}"
        )

        report = self.root_cause.run(incident, classification)
        trace.append(
            f"root_cause: fix_class={report.recommended_fix_class} "
            f"evidence_items={len(report.evidence)}"
        )
        trace.append("human_approval: required before any fix is applied")

        return DiagnosisResult(
            incident_id=incident.incident_id,
            classification=classification,
            report=report,
            agent_trace=trace,
            duration_ms=round((time.perf_counter() - start) * 1000, 2),
            requires_human_approval=True,
        )
