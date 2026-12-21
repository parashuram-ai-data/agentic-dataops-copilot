"""LangGraph state machine (Phase 3).

    triage -> investigator -> root_cause -> [confidence ok?]
                    ^                            | yes
                    +---- broaden (max 2)        v
                              fix_generator -> validator -> approval (interrupt)

The approval node is a real LangGraph ``interrupt`` with a checkpointer:
the run pauses, a human approves or rejects, and ``resume_graph`` continues
the same thread. Nothing is applied on rejection — and in this project
nothing is ever applied automatically at all; approval records the decision
for the incident report.
"""

from __future__ import annotations

import time
import uuid
from typing import TypedDict

from langgraph.checkpoint.memory import MemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from app.agents.fix_generator import FixGeneratorAgent
from app.agents.investigator import InvestigatorAgent
from app.agents.root_cause import RootCauseAgent
from app.agents.triage import TriageAgent
from app.agents.validator import ValidatorAgent
from app.llm import DeterministicProvider, LLMProvider
from app.schemas import (
    ApprovalStatus,
    DiagnosisResult,
    EvidenceBundle,
    IncidentClassification,
    IncidentInput,
    PatchProposal,
    RootCauseReport,
    ValidationResult,
)

CONFIDENCE_THRESHOLD = 0.6
MAX_INVESTIGATION_LOOPS = 2


class CopilotState(TypedDict, total=False):
    incident: IncidentInput
    classification: IncidentClassification
    bundle: EvidenceBundle
    report: RootCauseReport
    patch: PatchProposal
    validation: ValidationResult
    approval_status: ApprovalStatus
    trace: list[str]
    loops: int


def build_graph(provider: LLMProvider | None = None, checkpointer=None):
    provider = provider or DeterministicProvider()
    triage = TriageAgent()
    investigator = InvestigatorAgent()
    root_cause = RootCauseAgent()
    fix_generator = FixGeneratorAgent()
    validator = ValidatorAgent()

    def triage_node(state: CopilotState) -> CopilotState:
        classification = triage.run(state["incident"])
        return {
            "classification": classification,
            "trace": state.get("trace", [])
            + [
                (
                    f"triage: {classification.incident_type.value} "
                    f"severity={classification.severity.value} "
                    f"confidence={classification.confidence:.2f}"
                )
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
                (
                    f"investigator(loop={loops}): tool_calls={ok_calls}/"
                    f"{len(bundle.tool_calls)} evidence={len(bundle.evidence)} "
                    f"runbook_hits={len(bundle.runbook_hits)}"
                )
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
                (
                    f"root_cause[{provider.name}]: "
                    f"fix_class={report.recommended_fix_class} "
                    f"confidence={report.confidence:.2f}"
                )
            ],
        }

    def route_after_root_cause(state: CopilotState) -> str:
        confident = state["report"].confidence >= CONFIDENCE_THRESHOLD
        if confident or state.get("loops", 0) >= MAX_INVESTIGATION_LOOPS:
            return "fix_generator"
        return "broaden"

    def broaden_node(state: CopilotState) -> CopilotState:
        return {
            "loops": state.get("loops", 0) + 1,
            "trace": state["trace"] + ["router: low confidence -> broaden investigation"],
        }

    def fix_node(state: CopilotState) -> CopilotState:
        patch = fix_generator.run(state["incident"], state["report"])
        return {
            "patch": patch,
            "trace": state["trace"]
            + [f"fix_generator: {patch.fix_class} guardrails={'ok' if patch.guardrail_ok else 'BLOCKED'}"],
        }

    def validator_node(state: CopilotState) -> CopilotState:
        validation = validator.run(
            state["incident"], state["patch"], state["classification"].incident_type
        )
        passed = sum(1 for check in validation.checks if check.passed)
        return {
            "validation": validation,
            "trace": state["trace"]
            + [
                (f"validator: {'PASSED' if validation.passed else 'FAILED'} "
                f"checks={passed}/{len(validation.checks)} "
                f"rows {validation.sandbox_rows_before}->{validation.sandbox_rows_after}")
            ],
        }

    def approval_node(state: CopilotState) -> CopilotState:
        decision = interrupt(
            {
                "question": "Approve this validated patch?",
                "patch_sql": state["patch"].sql,
                "validation_passed": state["validation"].passed,
            }
        )
        approved = decision is True or (
            isinstance(decision, dict) and decision.get("approved") is True
        )
        status = ApprovalStatus.APPROVED if approved else ApprovalStatus.REJECTED
        return {
            "approval_status": status,
            "trace": state["trace"] + [f"human_approval: {status.value}"],
        }

    graph = StateGraph(CopilotState)
    graph.add_node("triage", triage_node)
    graph.add_node("investigator", investigator_node)
    graph.add_node("root_cause", root_cause_node)
    graph.add_node("broaden", broaden_node)
    graph.add_node("fix_generator", fix_node)
    graph.add_node("validator", validator_node)
    graph.add_node("approval", approval_node)
    graph.add_edge(START, "triage")
    graph.add_edge("triage", "investigator")
    graph.add_edge("investigator", "root_cause")
    graph.add_conditional_edges(
        "root_cause",
        route_after_root_cause,
        {"fix_generator": "fix_generator", "broaden": "broaden"},
    )
    graph.add_edge("broaden", "investigator")
    graph.add_edge("fix_generator", "validator")
    graph.add_edge("validator", "approval")
    graph.add_edge("approval", END)
    if checkpointer is None:
        # Explicit allowlist so checkpoint (de)serialization of our Pydantic
        # state types stays valid under strict msgpack settings.
        serde = JsonPlusSerializer(
            allowed_msgpack_modules=[
                ("app.schemas", "IncidentInput"),
                ("app.schemas", "IncidentType"),
                ("app.schemas", "Severity"),
                ("app.schemas", "IncidentClassification"),
                ("app.schemas", "EvidenceBundle"),
                ("app.schemas", "Evidence"),
                ("app.schemas", "RunbookHit"),
                ("app.schemas", "ToolCallRecord"),
                ("app.schemas", "RootCauseReport"),
                ("app.schemas", "Hypothesis"),
                ("app.schemas", "PatchProposal"),
                ("app.schemas", "ValidationResult"),
                ("app.schemas", "ValidationCheck"),
                ("app.schemas", "ApprovalStatus"),
                ("app.schemas", "Column"),
                ("app.schemas", "DataQualityMetrics"),
            ]
        )
        checkpointer = MemorySaver(serde=serde)
    return graph.compile(checkpointer=checkpointer)


# Compiled graphs keyed by thread, so an approval can resume the same run
# within this process (the API server). Production would persist the
# checkpointer (e.g. Postgres) instead of MemorySaver.
_ACTIVE: dict[str, tuple[object, str, float]] = {}


def _to_result(state: dict, provider_name: str, thread_id: str, start: float) -> DiagnosisResult:
    approval = state.get("approval_status", ApprovalStatus.AWAITING)
    trace = list(state.get("trace", []))
    if approval is ApprovalStatus.AWAITING:
        trace.append("human_approval: awaiting decision (run paused)")
    return DiagnosisResult(
        incident_id=state["incident"].incident_id,
        classification=state["classification"],
        report=state["report"],
        agent_trace=trace,
        duration_ms=round((time.perf_counter() - start) * 1000, 2),
        requires_human_approval=True,
        evidence_bundle=state.get("bundle"),
        provider=provider_name,
        investigation_loops=state.get("loops", 0),
        patch=state.get("patch"),
        validation=state.get("validation"),
        approval_status=approval,
        thread_id=thread_id,
    )


def run_graph(
    incident: IncidentInput,
    provider: LLMProvider | None = None,
    *,
    auto_decision: bool | None = None,
) -> DiagnosisResult:
    """Run until the approval interrupt (or decide immediately if given)."""
    provider = provider or DeterministicProvider()
    start = time.perf_counter()
    thread_id = uuid.uuid4().hex
    graph = build_graph(provider)
    config = {"configurable": {"thread_id": thread_id}}
    state = graph.invoke({"incident": incident, "trace": []}, config=config)
    if auto_decision is not None:
        state = graph.invoke(Command(resume={"approved": auto_decision}), config=config)
        return _to_result(state, provider.name, thread_id, start)
    _ACTIVE[thread_id] = (graph, provider.name, start)
    return _to_result(state, provider.name, thread_id, start)


def resume_graph(thread_id: str, approved: bool) -> DiagnosisResult:
    """Resume a paused run with the human's approval decision."""
    if thread_id not in _ACTIVE:
        raise KeyError(f"unknown or already-decided thread: {thread_id}")
    graph, provider_name, start = _ACTIVE.pop(thread_id)
    config = {"configurable": {"thread_id": thread_id}}
    state = graph.invoke(Command(resume={"approved": approved}), config=config)
    return _to_result(state, provider_name, thread_id, start)
