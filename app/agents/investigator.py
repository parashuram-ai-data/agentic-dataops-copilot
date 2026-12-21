"""Investigator agent (Phase 2): gathers evidence via tools + runbook RAG."""

from __future__ import annotations

from app.retry import call_with_retry
from app.schemas import (
    Evidence,
    EvidenceBundle,
    IncidentClassification,
    IncidentInput,
    RunbookHit,
    ToolCallRecord,
)
from app.tools.registry import ToolRegistry, build_default_registry


class InvestigatorAgent:
    name = "investigator"

    def __init__(self, registry: ToolRegistry | None = None) -> None:
        self._registry = registry

    def run(
        self,
        incident: IncidentInput,
        classification: IncidentClassification,
        *,
        broaden: bool = False,
    ) -> EvidenceBundle:
        registry = self._registry or build_default_registry(incident)
        bundle = EvidenceBundle()

        def record(tool_name: str, arguments: dict, fn) -> object:
            try:
                result = call_with_retry(fn, max_attempts=3)
                bundle.tool_calls.append(
                    ToolCallRecord(tool_name=tool_name, arguments=arguments, ok=True)
                )
                return result
            except Exception as exc:  # noqa: BLE001 - recorded, not hidden
                bundle.tool_calls.append(
                    ToolCallRecord(
                        tool_name=tool_name,
                        arguments=arguments,
                        ok=False,
                        detail=str(exc),
                    )
                )
                return None

        logs = record(
            "get_pipeline_logs",
            {"incident_id": incident.incident_id},
            lambda: registry.call("get_pipeline_logs", incident_id=incident.incident_id),
        )
        if logs:
            for line in logs:
                if "ERROR" in line or "WARN" in line:
                    bundle.evidence.append(Evidence(source="log", detail=line.strip()))

        diff = record(
            "get_schema_diff",
            {"incident_id": incident.incident_id},
            lambda: registry.call("get_schema_diff", incident_id=incident.incident_id),
        )
        if diff and (diff["added"] or diff["removed"] or diff["type_changed"]):
            bundle.evidence.append(
                Evidence(
                    source="schema_diff",
                    detail=(
                        f"added={diff['added']} removed={diff['removed']} "
                        f"type_changed={diff['type_changed']}"
                    ),
                )
            )

        metrics = record(
            "check_data_quality",
            {"incident_id": incident.incident_id},
            lambda: registry.call("check_data_quality", incident_id=incident.incident_id),
        )
        if metrics:
            bundle.evidence.append(
                Evidence(
                    source="metrics",
                    detail=(
                        f"rows={metrics['row_count']}/{metrics['expected_row_count']} "
                        f"null_rate={metrics['null_rate']:.2%} "
                        f"dup_rate={metrics['duplicate_key_rate']:.2%} "
                        f"parse_error_rate={metrics['parse_error_rate']:.2%} "
                        f"freshness_lag={metrics['freshness_lag_hours']}h"
                    ),
                )
            )

        query = classification.incident_type.value.replace("_", " ")
        if broaden:
            # Second loop: widen the search with the raw error text.
            error_lines = [line for line in incident.logs if "ERROR" in line]
            query = f"{query} {' '.join(error_lines)} pipeline failure"
        hits = record(
            "search_runbooks",
            {"query": query, "top_k": 5 if broaden else 3},
            lambda: registry.call(
                "search_runbooks", query=query, top_k=5 if broaden else 3
            ),
        )
        if hits:
            bundle.runbook_hits = [RunbookHit(**hit) for hit in hits]
            for hit in bundle.runbook_hits:
                bundle.evidence.append(
                    Evidence(
                        source=f"runbook:{hit.citation_id}",
                        detail=hit.text.splitlines()[0][:160],
                    )
                )
        return bundle
