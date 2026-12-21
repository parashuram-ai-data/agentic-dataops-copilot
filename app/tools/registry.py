"""Tool registry: typed tools the Investigator can call.

Each tool carries an MCP-compatible descriptor (name, description, JSON
input schema derived from its Pydantic args model), so the same registry
can be exposed as an MCP server without redefining the tools.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, Field

from app.agents.triage import schema_diff
from app.rag import InMemoryVectorStore, default_runbook_store
from app.schemas import IncidentInput


class IncidentArgs(BaseModel):
    incident_id: str = Field(description="Incident to inspect")


class RunbookSearchArgs(BaseModel):
    query: str = Field(description="Natural-language search query")
    top_k: int = Field(default=3, ge=1, le=10)


@dataclass
class Tool:
    name: str
    description: str
    args_model: type[BaseModel]
    handler: Callable[..., Any]

    def descriptor(self) -> dict:
        """MCP-compatible tool descriptor."""
        return {
            "name": self.name,
            "description": self.description,
            "inputSchema": self.args_model.model_json_schema(),
        }

    def call(self, **kwargs: Any) -> Any:
        args = self.args_model(**kwargs)  # validate before executing
        return self.handler(args)


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        self._tools[tool.name] = tool

    def get(self, name: str) -> Tool:
        if name not in self._tools:
            raise KeyError(f"unknown tool: {name}")
        return self._tools[name]

    def descriptors(self) -> list[dict]:
        return [tool.descriptor() for tool in self._tools.values()]

    def call(self, name: str, **kwargs: Any) -> Any:
        return self.get(name).call(**kwargs)


def build_default_registry(
    incident: IncidentInput,
    runbook_store: InMemoryVectorStore | None = None,
) -> ToolRegistry:
    """Tools bound to one incident (Phase 2: in-memory sources).

    In production these handlers call ADF/Databricks log APIs, the schema
    registry, and the warehouse DQ tables; the tool contracts stay identical.
    """
    store = runbook_store or default_runbook_store()
    registry = ToolRegistry()

    def _check(args: IncidentArgs) -> None:
        if args.incident_id != incident.incident_id:
            raise ValueError(f"tool bound to {incident.incident_id}, got {args.incident_id}")

    def get_pipeline_logs(args: IncidentArgs) -> list[str]:
        _check(args)
        return list(incident.logs)

    def get_schema_diff(args: IncidentArgs) -> dict:
        _check(args)
        added, removed, type_changed = schema_diff(incident)
        return {
            "added": sorted(added),
            "removed": sorted(removed),
            "type_changed": type_changed,
            "schema_before": [c.model_dump() for c in incident.schema_before],
            "schema_after": [c.model_dump() for c in incident.schema_after],
        }

    def check_data_quality(args: IncidentArgs) -> dict:
        _check(args)
        return incident.metrics.model_dump()

    def search_runbooks(args: RunbookSearchArgs) -> list[dict]:
        return [hit.model_dump() for hit in store.search(args.query, top_k=args.top_k)]

    registry.register(
        Tool(
            "get_pipeline_logs",
            "Fetch pipeline run logs for an incident",
            IncidentArgs,
            get_pipeline_logs,
        )
    )
    registry.register(
        Tool(
            "get_schema_diff",
            "Diff the table schema before/after the incident",
            IncidentArgs,
            get_schema_diff,
        )
    )
    registry.register(
        Tool(
            "check_data_quality",
            "Fetch data-quality metrics (nulls, duplicates, parse errors, freshness)",
            IncidentArgs,
            check_data_quality,
        )
    )
    registry.register(
        Tool(
            "search_runbooks",
            "Search incident runbooks (RAG) and return cited chunks",
            RunbookSearchArgs,
            search_runbooks,
        )
    )
    return registry
