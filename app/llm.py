"""Provider-agnostic LLM layer.

Agents depend on the ``LLMProvider`` protocol, never on a vendor SDK.
``DeterministicProvider`` runs offline (the measured baseline);
``AzureOpenAIProvider`` uses structured outputs so the model must return
data matching our Pydantic contracts — free text never enters the system.
"""

from __future__ import annotations

import os
from typing import Protocol, TypeVar

from pydantic import BaseModel

from app.incidents import FIX_CLASSES, ROOT_CAUSES
from app.retry import call_with_retry
from app.schemas import (
    EvidenceBundle,
    IncidentClassification,
    IncidentInput,
    RootCauseReport,
)

T = TypeVar("T", bound=BaseModel)


class LLMProvider(Protocol):
    name: str

    def synthesize_root_cause(
        self,
        incident: IncidentInput,
        classification: IncidentClassification,
        bundle: EvidenceBundle,
        fallback: RootCauseReport,
    ) -> RootCauseReport: ...


class DeterministicProvider:
    """Offline baseline: returns the rule-based report unchanged."""

    name = "deterministic"

    def synthesize_root_cause(
        self,
        incident: IncidentInput,
        classification: IncidentClassification,
        bundle: EvidenceBundle,
        fallback: RootCauseReport,
    ) -> RootCauseReport:
        return fallback


class AzureOpenAIProvider:
    """Azure OpenAI with structured outputs (``llm`` extra + env config)."""

    name = "azure_openai"

    def __init__(self, deployment: str | None = None) -> None:
        self.endpoint = os.getenv("AZURE_OPENAI_ENDPOINT")
        self.deployment = deployment or os.getenv("AZURE_OPENAI_DEPLOYMENT")
        self.api_version = os.getenv("AZURE_OPENAI_API_VERSION", "2024-10-21")
        missing = [
            name
            for name, value in [
                ("AZURE_OPENAI_ENDPOINT", self.endpoint),
                ("AZURE_OPENAI_DEPLOYMENT", self.deployment),
                ("AZURE_OPENAI_API_KEY", os.getenv("AZURE_OPENAI_API_KEY")),
            ]
            if not value
        ]
        if missing:
            raise RuntimeError(
                "Azure OpenAI provider is not configured; missing: "
                + ", ".join(missing)
                + ". Set them in the environment or use --provider deterministic."
            )

    def synthesize_root_cause(
        self,
        incident: IncidentInput,
        classification: IncidentClassification,
        bundle: EvidenceBundle,
        fallback: RootCauseReport,
    ) -> RootCauseReport:
        from openai import AzureOpenAI  # lazy: optional dependency

        client = AzureOpenAI(
            azure_endpoint=self.endpoint,
            api_key=os.environ["AZURE_OPENAI_API_KEY"],
            api_version=self.api_version,
        )
        evidence_text = "\n".join(
            f"- [{ev.source}] {ev.detail}" for ev in bundle.evidence
        )
        runbook_text = "\n".join(
            f"- [{hit.citation_id}] {hit.text}" for hit in bundle.runbook_hits
        )
        prompt = (
            "You are a data-platform incident analyst. Diagnose the root cause "
            "using ONLY the evidence and runbook excerpts below. Every claim in "
            "your report must be supported by cited evidence. If evidence is "
            "insufficient, say so and lower confidence.\n\n"
            f"Pipeline: {incident.pipeline_name}  Table: {incident.table_name}\n"
            f"Triage: {classification.incident_type.value} "
            f"(confidence {classification.confidence:.2f})\n\n"
            f"Evidence:\n{evidence_text}\n\nRunbooks:\n{runbook_text}"
        )

        def _call() -> RootCauseReport:
            completion = client.beta.chat.completions.parse(
                model=self.deployment,
                messages=[{"role": "user", "content": prompt}],
                response_format=RootCauseReport,
            )
            parsed = completion.choices[0].message.parsed
            if parsed is None:
                raise RuntimeError("Azure OpenAI returned no structured report")
            return parsed

        report = call_with_retry(_call, max_attempts=3)
        # Guardrail: never let the model invent a fix class or drop evidence.
        if report.recommended_fix_class not in set(FIX_CLASSES.values()):
            report.recommended_fix_class = fallback.recommended_fix_class
        if not report.evidence:
            report.evidence = fallback.evidence
        if report.root_cause.strip() == "":
            report.root_cause = ROOT_CAUSES.get(
                classification.incident_type, fallback.root_cause
            )
        return report


def get_provider(name: str) -> LLMProvider:
    if name == "deterministic":
        return DeterministicProvider()
    if name == "azure_openai":
        return AzureOpenAIProvider()
    raise ValueError(f"unknown provider: {name} (use deterministic or azure_openai)")
