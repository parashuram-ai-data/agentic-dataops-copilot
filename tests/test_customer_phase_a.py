"""FDE Phase A: customer config, RBAC, audit chain, replay, ROI, API, CLI."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api import create_app
from app.cli import main
from app.customer.audit import AuditLog
from app.customer.config import (
    Permission,
    Role,
    load_customer_config,
    reference_customer_config,
)
from app.customer.service import CustomerDeploymentService
from app.schemas import ApprovalStatus

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_reference_config_file_matches_built_in_config():
    loaded = load_customer_config(REPO_ROOT / "config" / "reference-customer.json")
    assert loaded == reference_customer_config()
    roles = {u.user_id: u.role for u in loaded.users}
    assert roles == {
        "vp.data": Role.VIEWER,
        "oncall.engineer": Role.APPROVER,
        "platform.admin": Role.ADMIN,
    }


def test_rbac_permission_matrix():
    config = reference_customer_config()
    # Viewer: dashboards only.
    config.require("vp.data", Permission.VIEW_DASHBOARD)
    with pytest.raises(PermissionError):
        config.require("vp.data", Permission.START_REPLAY)
    with pytest.raises(PermissionError):
        config.require("vp.data", Permission.APPROVE_INCIDENT)
    with pytest.raises(PermissionError):
        config.require("vp.data", Permission.VIEW_AUDIT)
    # Approver: run and decide, but no audit trail.
    config.require("oncall.engineer", Permission.APPROVE_INCIDENT)
    with pytest.raises(PermissionError):
        config.require("oncall.engineer", Permission.VIEW_AUDIT)
    # Admin: everything. Unknown users are denied, never defaulted.
    config.require("platform.admin", Permission.VIEW_AUDIT)
    with pytest.raises(PermissionError):
        config.require("mallory", Permission.VIEW_DASHBOARD)


def test_audit_log_hash_chain_and_tamper_detection(tmp_path):
    path = tmp_path / "audit.jsonl"
    log = AuditLog("reference-retailer", path=path)
    log.append(actor_id="oncall.engineer", actor_role="approver", action="replay_started")
    log.append(actor_id="copilot", actor_role="agent", action="diagnosis_completed")
    assert log.verify() is True
    assert [e.action for e in log.events()] == ["replay_started", "diagnosis_completed"]

    # Editing a past event breaks the chain.
    lines = path.read_text(encoding="utf-8").splitlines()
    first = json.loads(lines[0])
    first["actor_id"] = "mallory"
    lines[0] = json.dumps(first)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert AuditLog("reference-retailer", path=path).verify() is False


def test_replay_flow_audit_and_roi_numbers():
    service = CustomerDeploymentService()
    scenarios = service.list_scenarios("vp.data")
    assert [s["scenario_id"] for s in scenarios] == [
        "schema_drift",
        "null_spike",
        "duplicate_keys",
        "type_format_change",
        "late_data",
    ]
    assert scenarios[0]["pipeline_name"] == "adf_sales_daily"

    with pytest.raises(PermissionError):
        service.start_replay("schema_drift", "vp.data")

    record = service.start_replay("schema_drift", "oncall.engineer")
    assert record.result.approval_status is ApprovalStatus.AWAITING
    assert record.result.classification.incident_type.value == "schema_drift"

    with pytest.raises(PermissionError):
        service.decide(record.thread_id, "vp.data", approved=True)

    record = service.decide(record.thread_id, "oncall.engineer", approved=True)
    assert record.result.approval_status is ApprovalStatus.APPROVED
    assert record.decided_by == "oncall.engineer"

    actions = [e.action for e in service.audit_trail("platform.admin")]
    assert actions == [
        "replay_started",
        "diagnosis_completed",
        "approval_requested",
        "approval_decided",
    ]

    roi = service.roi_dashboard("vp.data")
    assert roi.incidents_handled == 1
    assert roi.approved == 1 and roi.rejected == 0 and roi.awaiting_approval == 0
    assert roi.acceptance_rate == 1.0
    assert roi.median_diagnosis_ms is not None and roi.median_diagnosis_ms > 0
    # 45 manual minutes - 3 copilot workflow minutes = 42 saved per incident;
    # 42 * 20 incidents / 60 = 14 h/month; 14 * $60 = $840/month estimated.
    assert roi.estimated_triage_minutes_saved_per_incident == 42.0
    assert roi.estimated_hours_saved_per_month == 14.0
    assert roi.estimated_cost_saved_per_month_usd == 840.0
    assert roi.llm_cost_per_incident_usd == 0.0
    assert roi.audit_events == 4 and roi.audit_chain_valid is True
    assert roi.assumptions["manual_triage_minutes"] == 45.0


def test_customer_api_rbac_flow(tmp_path):
    service = CustomerDeploymentService(audit_path=tmp_path / "audit.jsonl")
    client = TestClient(create_app(service))

    assert client.get("/customer/scenarios").status_code == 401
    assert (
        client.get("/customer/scenarios", headers={"X-User-Id": "mallory"}).status_code
        == 403
    )
    viewer = {"X-User-Id": "vp.data"}
    approver = {"X-User-Id": "oncall.engineer"}
    admin = {"X-User-Id": "platform.admin"}

    assert client.get("/customer/scenarios", headers=viewer).status_code == 200
    assert client.post("/customer/replay/schema_drift", headers=viewer).status_code == 403
    assert client.get("/customer/audit", headers=approver).status_code == 403
    assert client.get("/customer/config", headers=viewer).status_code == 403

    started = client.post("/customer/replay/schema_drift", headers=approver)
    assert started.status_code == 200
    thread_id = started.json()["thread_id"]
    assert started.json()["result"]["approval_status"] == "awaiting_approval"

    decided = client.post(
        f"/customer/approve/{thread_id}", json={"approved": True}, headers=approver
    )
    assert decided.status_code == 200
    assert decided.json()["result"]["approval_status"] == "approved"

    roi = client.get("/customer/roi", headers=viewer)
    assert roi.status_code == 200
    assert roi.json()["acceptance_rate"] == 1.0
    assert roi.json()["audit_chain_valid"] is True

    audit = client.get("/customer/audit", headers=admin)
    assert audit.status_code == 200
    assert [e["action"] for e in audit.json()][-1] == "approval_decided"


def test_customer_demo_cli(tmp_path, capsys):
    audit_path = tmp_path / "cli-audit.jsonl"
    exit_code = main(
        ["customer-demo", "--scenario", "schema_drift", "--audit-log", str(audit_path)]
    )
    assert exit_code == 0
    out = capsys.readouterr().out
    assert "Nightly sales pipeline" in out
    assert "Human decision by oncall.engineer: approved" in out
    assert "chain valid: True" in out
    assert audit_path.exists()
