from collections import Counter

from app.incidents import generate_incidents
from app.schemas import IncidentType


def test_generates_50_labelled_incidents_balanced_by_class():
    incidents = generate_incidents()
    assert len(incidents) == 50
    counts = Counter(i.ground_truth_type for i in incidents)
    assert set(counts) == {
        IncidentType.SCHEMA_DRIFT,
        IncidentType.NULL_SPIKE,
        IncidentType.DUPLICATE_KEYS,
        IncidentType.TYPE_FORMAT_CHANGE,
        IncidentType.LATE_DATA,
    }
    assert all(v == 10 for v in counts.values())


def test_generation_is_deterministic():
    a = generate_incidents(seed=7)
    b = generate_incidents(seed=7)
    assert [i.incident.incident_id for i in a] == [i.incident.incident_id for i in b]
    assert [i.ground_truth_type for i in a] == [i.ground_truth_type for i in b]


def test_agent_input_never_contains_ground_truth():
    for labelled in generate_incidents():
        dumped = labelled.incident.model_dump()
        assert "ground_truth_type" not in dumped
        assert "ground_truth_root_cause" not in dumped
