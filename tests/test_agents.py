from app.agents.triage import TriageAgent
from app.incidents import generate_incidents
from app.pipeline import DiagnosisPipeline
from app.schemas import IncidentType


def test_triage_baseline_accuracy_on_labelled_set():
    incidents = generate_incidents(seed=42)
    agent = TriageAgent()
    correct = sum(
        agent.run(i.incident).incident_type is i.ground_truth_type for i in incidents
    )
    # The deterministic baseline should be strong on synthetic data; the
    # Phase 2 LLM agent is measured against this number.
    assert correct / len(incidents) >= 0.90


def test_pipeline_produces_evidence_cited_report_requiring_approval():
    labelled = next(
        i for i in generate_incidents() if i.ground_truth_type is IncidentType.SCHEMA_DRIFT
    )
    result = DiagnosisPipeline().run(labelled.incident)
    assert result.classification.incident_type is IncidentType.SCHEMA_DRIFT
    assert result.report.evidence, "report must cite evidence"
    assert any(ev.source == "schema_diff" for ev in result.report.evidence)
    assert result.requires_human_approval is True
    assert result.agent_trace
