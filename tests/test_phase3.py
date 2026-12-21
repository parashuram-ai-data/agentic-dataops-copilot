import pytest
from fastapi.testclient import TestClient

from app.agents.fix_generator import FixGeneratorAgent
from app.agents.root_cause import RootCauseAgent
from app.agents.triage import TriageAgent
from app.agents.validator import ValidatorAgent
from app.api import app
from app.graph import resume_graph, run_graph
from app.guardrails import check_sql_safety
from app.incidents import generate_incidents
from app.schemas import ApprovalStatus, IncidentType


def test_guardrails_block_destructive_sql():
    assert check_sql_safety("SELECT * FROM source_data")[0] is True
    assert check_sql_safety("DROP TABLE source_data")[0] is False
    assert check_sql_safety("DELETE FROM source_data")[0] is False
    assert check_sql_safety("SELECT 1; DROP TABLE x")[0] is False
    assert check_sql_safety("TRUNCATE TABLE source_data")[0] is False


def test_every_failure_class_patch_validates_in_sandbox():
    incidents = generate_incidents()
    seen = set()
    for labelled in incidents:
        if labelled.ground_truth_type in seen:
            continue
        seen.add(labelled.ground_truth_type)
        classification = TriageAgent().run(labelled.incident)
        report = RootCauseAgent().run(labelled.incident, classification)
        patch = FixGeneratorAgent().run(labelled.incident, report)
        assert patch.guardrail_ok, patch.guardrail_notes
        validation = ValidatorAgent().run(
            labelled.incident, patch, labelled.ground_truth_type
        )
        assert validation.passed, [
            (c.name, c.detail) for c in validation.checks if not c.passed
        ]
    assert seen == {
        IncidentType.SCHEMA_DRIFT,
        IncidentType.NULL_SPIKE,
        IncidentType.DUPLICATE_KEYS,
        IncidentType.TYPE_FORMAT_CHANGE,
        IncidentType.LATE_DATA,
    }


def test_graph_pauses_for_approval_and_resumes():
    labelled = generate_incidents()[0]
    paused = run_graph(labelled.incident)
    assert paused.approval_status is ApprovalStatus.AWAITING
    assert paused.patch is not None
    assert paused.validation is not None and paused.validation.passed
    assert paused.thread_id

    decided = resume_graph(paused.thread_id, approved=True)
    assert decided.approval_status is ApprovalStatus.APPROVED
    with pytest.raises(KeyError):
        resume_graph(paused.thread_id, approved=True)


def test_graph_rejection_applies_nothing():
    labelled = generate_incidents()[1]
    result = run_graph(labelled.incident, auto_decision=False)
    assert result.approval_status is ApprovalStatus.REJECTED


def test_api_diagnose_then_approve_flow():
    client = TestClient(app)
    assert client.get("/health").json()["status"] == "ok"

    response = client.post("/diagnose", json={})
    assert response.status_code == 200
    body = response.json()
    assert body["approval_status"] == "awaiting_approval"
    assert body["validation"]["passed"] is True
    thread_id = body["thread_id"]

    decided = client.post(f"/approve/{thread_id}", json={"approved": True})
    assert decided.status_code == 200
    assert decided.json()["approval_status"] == "approved"

    assert client.post("/approve/nope", json={"approved": True}).status_code == 404
    tools = client.get("/tools").json()
    assert {t["name"] for t in tools} >= {"search_runbooks"}
