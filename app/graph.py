"""LangGraph state machine (Phase 2).

    triage -> investigator -> root_cause -> [confidence ok?] -> end
                    ^                            |
                    +---- broaden search --------+  (max 2 loops)

State is explicit and typed; every node appends to the agent trace so a
run is fully auditable. The deterministic provider keeps the graph
runnable offline; Azure OpenAI swaps in via configuration.
"""

from __future__ import annotations

import time
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from app.agents.investigator import InvestigatorAgent
from app.agents.root_cause import RootCauseAgent
from app.agents.triage import TriageAgent
from app.llm import DeterministicProvider, LLMProvider
from app.schemas import (
    DiagnosisResult,
    EvidenceBundle,
    IncidentClassification,
    IncidentInput,
    RootCauseReport,
)

CONFIDENCE_THRESHOLD = 0.6
MAX_INVESTIGATION_LOOPS = 2


class CopilotState(TypedDict, total=False):
    incident: IncidentInput
    classification: IncidentClassification
    bundle: EvidenceBundle
    report: RootCauseReport
    trace: list[str]
    loops: int


def build_graph(provider: LLMProvider | None = None):
    provider = provider or DeterministicProvider()
    triage = TriageAgent()
    investigator = InvestigatorAgent()
    root_cause = RootCauseAgent()

    def triage_node(state: CopilotState) -> CopilotState:
        classification = triage.run(state["incident"])
        return {
            "classification": classification,
            "trace": state.get("trace", [])
            + [
                (f"triage: {classification.incident_type.value} "
                f"severity={classification.severity.value} "
                f"confidence={classification.confidence:.2f}")
            ],
            "loops": 0,
        }

    def investigator_node(state: CopilotState) -> CopilotState:
        loops = state.get("loops", 0)
        bundle = investigator.run(
            state["incident"], state["classification"], broaden=loops > 0
        )
        ok_calls = sum(1 for call in bundle.tool_calls if call.ok)
        return {
            "bundle": bundle,
            "trace": state["trace"]
            + [
                (f"investigator(loop={loops}): tool_calls={ok_calls}/"
                f"{len(bundle.tool_calls)} evidence={len(bundle.evidence)} "
                f"runbook_hits={len(bundle.runbook_hits)}")
            ],
        }

    def root_cause_node(state: CopilotState) -> CopilotState:
        fallback = root_cause.run(
            state["incident"], state["classification"], bundle=state["bundle"]
        )
        report = provider.synthesize_root_cause(
            state["incident"], state["classification"], state["bundle"], fallback
        )
        return {
            "report": report,
            "trace": state["trace"]
            + [
                (f"root_cause[{provider.name}]: fix_class={report.recommended_fix_class} "
                f"confidence={report.confidence:.2f}")
            ],
        }

    def route_after_root_cause(state: CopilotState) -> str:
        confident = state["report"].confidence >= CONFIDENCE_THRESHOLD
        if confident or state.get("loops", 0) >= MAX_INVESTIGATION_LOOPS:
            return END
        return "broaden"

    def broaden_node(state: CopilotState) -> CopilotState:
        return {
            "loops": state.get("loops", 0) + 1,
            "trace": state["trace"]
            + ["router: low confidence -> broaden investigation"],
        }

    graph = StateGraph(CopilotState)
    graph.add_node("triage", triage_node)
    graph.add_node("investigator", investigator_node)
    graph.add_node("root_cause", root_cause_node)
    graph.add_node("broaden", broaden_node)
    graph.add_edge(START, "triage")
    graph.add_edge("triage", "investigator")
    graph.add_edge("investigator", "root_cause")
    graph.add_conditional_edges(
        "root_cause", route_after_root_cause, {END: END, "broaden": "broaden"}
    )
    graph.add_edge("broaden", "investigator")
    return graph.compile()


def run_graph(
    incident: IncidentInput, provider: LLMProvider | None = None
) -> DiagnosisResult:
    provider = provider or DeterministicProvider()
    start = time.perf_counter()
    final = build_graph(provider).invoke({"incident": incident, "trace": []})
    trace = final["trace"] + ["human_approval: required before any fix is applied"]
    return DiagnosisResult(
        incident_id=incident.incident_id,
        classification=final["classification"],
        report=final["report"],
        agent_trace=trace,
        duration_ms=round((time.perf_counter() - start) * 1000, 2),
        requires_human_approval=True,
        evidence_bundle=final.get("bundle"),
        provider=provider.name,
        investigation_loops=final.get("loops", 0),
    )
