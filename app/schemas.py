"""Pydantic contracts shared by every agent.

Design rule: agents only ever receive ``IncidentInput``. The ground-truth
label lives on ``LabelledIncident`` and is used exclusively by the eval
harness, so an agent can never "cheat" by reading the answer.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum

from pydantic import BaseModel, Field


class IncidentType(str, Enum):
    SCHEMA_DRIFT = "schema_drift"
    NULL_SPIKE = "null_spike"
    DUPLICATE_KEYS = "duplicate_keys"
    TYPE_FORMAT_CHANGE = "type_format_change"
    LATE_DATA = "late_data"
    UNKNOWN = "unknown"


class Severity(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class Column(BaseModel):
    name: str
    data_type: str
    nullable: bool = True


class DataQualityMetrics(BaseModel):
    row_count: int = Field(ge=0)
    expected_row_count: int = Field(ge=0)
    null_rate: float = Field(ge=0.0, le=1.0)
    baseline_null_rate: float = Field(ge=0.0, le=1.0)
    duplicate_key_rate: float = Field(ge=0.0, le=1.0)
    parse_error_rate: float = Field(ge=0.0, le=1.0)
    freshness_lag_hours: float = Field(ge=0.0)


class IncidentInput(BaseModel):
    """Everything an agent is allowed to see about an incident."""

    incident_id: str
    pipeline_name: str
    table_name: str
    detected_at: datetime
    logs: list[str]
    schema_before: list[Column]
    schema_after: list[Column]
    metrics: DataQualityMetrics


class LabelledIncident(BaseModel):
    """An incident plus its ground truth. Eval harness only — never agent input."""

    incident: IncidentInput
    ground_truth_type: IncidentType
    ground_truth_root_cause: str
    expected_fix_class: str


class IncidentClassification(BaseModel):
    incident_type: IncidentType
    severity: Severity
    confidence: float = Field(ge=0.0, le=1.0)
    signals: list[str] = Field(default_factory=list)


class Evidence(BaseModel):
    source: str  # e.g. "log", "schema_diff", "metrics"
    detail: str


class Hypothesis(BaseModel):
    incident_type: IncidentType
    explanation: str
    confidence: float = Field(ge=0.0, le=1.0)


class RootCauseReport(BaseModel):
    incident_type: IncidentType
    root_cause: str
    confidence: float = Field(ge=0.0, le=1.0)
    evidence: list[Evidence]
    hypotheses: list[Hypothesis]
    recommended_fix_class: str
    next_steps: list[str]


class RunbookHit(BaseModel):
    """One retrieved runbook chunk, with its citation id and score."""

    citation_id: str  # e.g. "runbook:schema_drift#0"
    source_file: str
    text: str
    score: float


class ToolCallRecord(BaseModel):
    tool_name: str
    arguments: dict
    ok: bool
    detail: str = ""


class EvidenceBundle(BaseModel):
    """Everything the Investigator gathered via tools + RAG (Phase 2)."""

    evidence: list[Evidence] = Field(default_factory=list)
    runbook_hits: list[RunbookHit] = Field(default_factory=list)
    tool_calls: list[ToolCallRecord] = Field(default_factory=list)


class PatchProposal(BaseModel):
    """A proposed fix. Never applied without validation + human approval."""

    fix_class: str
    sql: str
    explanation: str
    guardrail_ok: bool
    guardrail_notes: list[str] = Field(default_factory=list)


class ValidationCheck(BaseModel):
    name: str
    passed: bool
    detail: str


class ValidationResult(BaseModel):
    passed: bool
    checks: list[ValidationCheck]
    sandbox_rows_before: int = Field(ge=0)
    sandbox_rows_after: int = Field(ge=0)


class ApprovalStatus(str, Enum):
    NOT_REQUESTED = "not_requested"
    AWAITING = "awaiting_approval"
    APPROVED = "approved"
    REJECTED = "rejected"


class DiagnosisResult(BaseModel):
    incident_id: str
    classification: IncidentClassification
    report: RootCauseReport
    agent_trace: list[str]
    duration_ms: float = Field(ge=0.0)
    requires_human_approval: bool = True
    evidence_bundle: EvidenceBundle | None = None
    provider: str = "deterministic"
    investigation_loops: int = 0
    patch: PatchProposal | None = None
    validation: ValidationResult | None = None
    approval_status: ApprovalStatus = ApprovalStatus.NOT_REQUESTED
    thread_id: str | None = None
