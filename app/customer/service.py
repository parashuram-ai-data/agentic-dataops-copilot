"""Customer deployment service: RBAC + replay + audit + ROI (FDE Phase A).

This is the shell an FDE installs into a customer environment. It wraps the
existing agent graph with the controls a customer asks for first:

- who may view, run and approve (RBAC from the customer config),
- a replayable incident catalogue for demos and drills,
- an append-only audit trail of every action,
- an executive ROI dashboard whose assumptions are printed next to the
  numbers, so estimates are never dressed up as measured revenue.
"""

from __future__ import annotations

import statistics
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel, Field

from app.customer.audit import AuditEvent, AuditLog
from app.customer.config import (
    CustomerConfig,
    Permission,
    reference_customer_config,
)
from app.customer.replay import ReplayScenario, build_replay_scenarios
from app.graph import resume_graph, run_graph
from app.schemas import ApprovalStatus, DiagnosisResult


class ReplayRecord(BaseModel):
    scenario_id: str
    thread_id: str
    incident_id: str
    started_by: str
    started_at: datetime
    # Agent diagnosis runtime captured before the human decision, so ROI
    # latency never includes human approval wait.
    diagnosis_ms: float
    result: DiagnosisResult
    decided_by: str | None = None
    decided_at: datetime | None = None


class RoiDashboard(BaseModel):
    customer_id: str
    incidents_handled: int
    awaiting_approval: int
    approved: int
    rejected: int
    acceptance_rate: float | None
    median_diagnosis_ms: float | None
    estimated_triage_minutes_saved_per_incident: float
    estimated_hours_saved_per_month: float
    estimated_cost_saved_per_month_usd: float
    llm_cost_per_incident_usd: float
    audit_events: int
    audit_chain_valid: bool
    assumptions: dict
    success_targets: dict[str, float] = Field(default_factory=dict)
    measurement_note: str


class CustomerDeploymentService:
    def __init__(
        self,
        config: CustomerConfig | None = None,
        audit_log: AuditLog | None = None,
        *,
        audit_path: str | Path | None = None,
        seed: int = 42,
    ) -> None:
        self.config = config or reference_customer_config()
        self.audit = audit_log or AuditLog(self.config.customer_id, path=audit_path)
        self.scenarios = {s.scenario_id: s for s in build_replay_scenarios(seed=seed)}
        self.records: dict[str, ReplayRecord] = {}

    # -- catalogue ---------------------------------------------------------
    def list_scenarios(self, user_id: str) -> list[dict]:
        self.config.require(user_id, Permission.VIEW_SCENARIOS)
        return [s.summary() for s in self.scenarios.values()]

    def view_config(self, user_id: str) -> CustomerConfig:
        self.config.require(user_id, Permission.VIEW_CONFIG)
        return self.config

    # -- replay workflow ---------------------------------------------------
    def start_replay(self, scenario_id: str, user_id: str) -> ReplayRecord:
        user = self.config.require(user_id, Permission.START_REPLAY)
        scenario: ReplayScenario | None = self.scenarios.get(scenario_id)
        if scenario is None:
            raise KeyError(f"unknown replay scenario: {scenario_id}")
        if self.config.pipeline(scenario.incident.pipeline_name) is None:
            raise PermissionError(
                f"pipeline {scenario.incident.pipeline_name} is not in scope "
                f"for customer {self.config.customer_id}"
            )
        self.audit.append(
            actor_id=user.user_id,
            actor_role=user.role.value,
            action="replay_started",
            incident_id=scenario.incident.incident_id,
            details={"scenario_id": scenario_id, "title": scenario.title},
        )
        result = run_graph(scenario.incident)
        assert result.thread_id is not None  # graph always pauses for approval
        self.audit.append(
            actor_id="copilot",
            actor_role="agent",
            action="diagnosis_completed",
            incident_id=result.incident_id,
            thread_id=result.thread_id,
            details={
                "classification": result.classification.incident_type.value,
                "severity": result.classification.severity.value,
                "confidence": result.classification.confidence,
                "fix_class": result.report.recommended_fix_class,
                "validation_passed": bool(result.validation and result.validation.passed),
                "duration_ms": result.duration_ms,
                "provider": result.provider,
            },
        )
        self.audit.append(
            actor_id="copilot",
            actor_role="agent",
            action="approval_requested",
            incident_id=result.incident_id,
            thread_id=result.thread_id,
            details={"patch_fix_class": result.patch.fix_class if result.patch else None},
        )
        record = ReplayRecord(
            scenario_id=scenario_id,
            thread_id=result.thread_id,
            incident_id=result.incident_id,
            started_by=user.user_id,
            started_at=datetime.now(UTC),
            diagnosis_ms=result.duration_ms,
            result=result,
        )
        self.records[result.thread_id] = record
        return record

    def decide(self, thread_id: str, user_id: str, *, approved: bool) -> ReplayRecord:
        user = self.config.require(user_id, Permission.APPROVE_INCIDENT)
        record = self.records.get(thread_id)
        if record is None:
            raise KeyError(f"unknown or already-decided thread: {thread_id}")
        result = resume_graph(thread_id, approved=approved)
        record.result = result
        record.decided_by = user.user_id
        record.decided_at = datetime.now(UTC)
        self.audit.append(
            actor_id=user.user_id,
            actor_role=user.role.value,
            action="approval_decided",
            incident_id=record.incident_id,
            thread_id=thread_id,
            details={"approved": approved, "scenario_id": record.scenario_id},
        )
        return record

    # -- audit + ROI -------------------------------------------------------
    def audit_trail(self, user_id: str) -> list[AuditEvent]:
        self.config.require(user_id, Permission.VIEW_AUDIT)
        return self.audit.events()

    def roi_dashboard(self, user_id: str) -> RoiDashboard:
        self.config.require(user_id, Permission.VIEW_DASHBOARD)
        records = list(self.records.values())
        approved = sum(
            1 for r in records if r.result.approval_status is ApprovalStatus.APPROVED
        )
        rejected = sum(
            1 for r in records if r.result.approval_status is ApprovalStatus.REJECTED
        )
        awaiting = sum(
            1 for r in records if r.result.approval_status is ApprovalStatus.AWAITING
        )
        decided = approved + rejected
        durations = [r.diagnosis_ms for r in records]
        median_ms = statistics.median(durations) if durations else None
        assumptions = self.config.roi_assumptions
        saved_per_incident = 0.0
        if median_ms is not None:
            # Saving is manual triage minus the human-in-the-loop copilot
            # workflow time (assumption), not minus raw agent runtime.
            saved_per_incident = max(
                0.0,
                assumptions.manual_triage_minutes - assumptions.copilot_triage_minutes,
            )
        hours_saved_month = (
            saved_per_incident * assumptions.incidents_per_month / 60
        )
        return RoiDashboard(
            customer_id=self.config.customer_id,
            incidents_handled=len(records),
            awaiting_approval=awaiting,
            approved=approved,
            rejected=rejected,
            acceptance_rate=(approved / decided) if decided else None,
            median_diagnosis_ms=median_ms,
            estimated_triage_minutes_saved_per_incident=round(saved_per_incident, 2),
            estimated_hours_saved_per_month=round(hours_saved_month, 2),
            estimated_cost_saved_per_month_usd=round(
                hours_saved_month * assumptions.engineer_hourly_cost_usd, 2
            ),
            # Phase A replay runs the deterministic provider: $0 LLM spend.
            llm_cost_per_incident_usd=0.0,
            audit_events=len(self.audit.events()),
            audit_chain_valid=self.audit.verify(),
            assumptions=assumptions.model_dump(),
            success_targets=self.config.success_targets,
            measurement_note=(
                "Diagnosis time is measured agent runtime. Triage savings and "
                "cost savings are estimates from the printed assumptions "
                "(manual triage minutes, incidents per month, hourly cost), "
                "not measured revenue. Acceptance rate counts human decisions "
                "in replay drills."
            ),
        )
