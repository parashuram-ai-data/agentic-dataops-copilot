"""Observability (Phase 4): OpenTelemetry tracing, optional at runtime.

Set OTEL_EXPORTER_OTLP_ENDPOINT (and install the `observability` extra)
to export spans to any OTLP collector (Jaeger, Grafana Tempo, Azure
Monitor). Without it, tracing is a no-op and the agent trace in the
result remains the audit record. Every run also gets a trace_id and
latency/cost fields so evals can report p50/p95 and cost per incident.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from contextlib import contextmanager

_tracer = None


def _get_tracer():
    global _tracer
    if _tracer is not None:
        return _tracer
    if not os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT"):
        _tracer = False
        return _tracer
    try:
        from opentelemetry import trace
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import (
            OTLPSpanExporter,
        )
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        provider = TracerProvider(
            resource=Resource.create({"service.name": "agentic-dataops-copilot"})
        )
        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
        trace.set_tracer_provider(provider)
        _tracer = trace.get_tracer("agentic-dataops-copilot")
    except ImportError:
        _tracer = False
    return _tracer


def new_trace_id() -> str:
    return uuid.uuid4().hex


@contextmanager
def span(name: str, **attributes) -> Iterator[None]:
    tracer = _get_tracer()
    if not tracer:
        yield
        return
    with tracer.start_as_current_span(name) as current:
        for key, value in attributes.items():
            current.set_attribute(key, str(value))
        yield
