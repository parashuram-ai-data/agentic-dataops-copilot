from app.incidents_hard import generate_hard_incidents
from app.llm import DeterministicProvider
from app.observability import new_trace_id, span
from evals.run_evals import GATES, evaluate


def test_hard_incidents_are_labelled_and_ambiguous():
    hard = generate_hard_incidents()
    assert len(hard) == 25
    assert all(i.incident.incident_id.startswith("HARD-") for i in hard)
    # Agents receive IncidentInput only; ground truth is separate.
    assert not hasattr(hard[0].incident, "ground_truth_type")


def test_eval_suite_reports_metrics_and_gates():
    report = evaluate(generate_hard_incidents(per_class=1), DeterministicProvider())
    assert report["n"] == 5
    for key in (
        "classification_accuracy",
        "fix_class_match_rate",
        "runbook_top1_rate",
        "patch_validation_rate",
        "latency_p50_ms",
        "latency_p95_ms",
    ):
        assert key in report
    assert set(GATES) == {
        "clean_classification_accuracy",
        "clean_patch_validation_rate",
        "clean_runbook_top1_rate",
        "hard_classification_accuracy",
    }


def test_observability_noop_without_endpoint(monkeypatch):
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
    assert len(new_trace_id()) == 32
    with span("test", incident_id="INC-0001"):
        pass
