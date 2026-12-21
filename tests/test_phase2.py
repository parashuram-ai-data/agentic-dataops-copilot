import pytest

from app.agents.investigator import InvestigatorAgent
from app.agents.triage import TriageAgent
from app.graph import run_graph
from app.incidents import generate_incidents
from app.llm import AzureOpenAIProvider, get_provider
from app.rag import chunk_markdown, default_runbook_store
from app.retry import call_with_retry
from app.schemas import IncidentType
from app.tools.registry import build_default_registry


def _incident(kind: IncidentType):
    return next(i for i in generate_incidents() if i.ground_truth_type is kind)


def test_runbook_rag_returns_matching_runbook_first():
    store = default_runbook_store()
    hits = store.search("schema drift column renamed cannot resolve", top_k=3)
    assert hits
    assert hits[0].source_file == "schema_drift.md"
    assert hits[0].citation_id.startswith("runbook:schema_drift")


def test_chunking_assigns_stable_citation_ids():
    chunks = chunk_markdown("x.md", "# Title\n\nFirst para.\n\nSecond para.")
    assert chunks[0].citation_id == "runbook:x#0"


def test_tools_have_mcp_descriptors_and_validate_args():
    incident = _incident(IncidentType.NULL_SPIKE).incident
    registry = build_default_registry(incident)
    descriptors = registry.descriptors()
    names = {d["name"] for d in descriptors}
    assert names == {
        "get_pipeline_logs",
        "get_schema_diff",
        "check_data_quality",
        "search_runbooks",
    }
    assert all("inputSchema" in d for d in descriptors)
    with pytest.raises(ValueError):
        registry.call("get_pipeline_logs", incident_id="INC-9999")


def test_investigator_gathers_tool_and_runbook_evidence():
    labelled = _incident(IncidentType.SCHEMA_DRIFT)
    classification = TriageAgent().run(labelled.incident)
    bundle = InvestigatorAgent().run(labelled.incident, classification)
    assert bundle.evidence
    assert bundle.runbook_hits
    assert all(call.ok for call in bundle.tool_calls)
    assert any(ev.source.startswith("runbook:") for ev in bundle.evidence)


def test_graph_end_to_end_with_citations_and_approval():
    labelled = _incident(IncidentType.DUPLICATE_KEYS)
    result = run_graph(labelled.incident)
    assert result.classification.incident_type is IncidentType.DUPLICATE_KEYS
    assert result.evidence_bundle is not None
    assert result.evidence_bundle.runbook_hits
    assert result.requires_human_approval is True
    assert any(step.startswith("investigator") for step in result.agent_trace)


def test_retry_recovers_and_reraises():
    attempts = {"n": 0}

    def flaky():
        attempts["n"] += 1
        if attempts["n"] < 3:
            raise RuntimeError("transient")
        return "ok"

    assert call_with_retry(flaky, sleep=lambda _: None) == "ok"
    with pytest.raises(RuntimeError):
        call_with_retry(
            lambda: (_ for _ in ()).throw(RuntimeError("always")),
            max_attempts=2,
            sleep=lambda _: None,
        )


def test_azure_provider_requires_configuration(monkeypatch):
    for var in (
        "AZURE_OPENAI_ENDPOINT",
        "AZURE_OPENAI_DEPLOYMENT",
        "AZURE_OPENAI_API_KEY",
    ):
        monkeypatch.delenv(var, raising=False)
    with pytest.raises(RuntimeError, match="not configured"):
        AzureOpenAIProvider()
    assert get_provider("deterministic").name == "deterministic"
    with pytest.raises(ValueError):
        get_provider("nope")
