"""FastAPI service (Phase 3).

    uvicorn app.api:app --reload

Flow: POST /diagnose pauses at human approval and returns a thread_id;
POST /approve/{thread_id} resumes the same LangGraph thread with the
decision. Nothing is applied automatically.
"""

from __future__ import annotations

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from app.graph import resume_graph, run_graph
from app.incidents import generate_incidents
from app.llm import get_provider
from app.rag import default_runbook_store
from app.schemas import DiagnosisResult, RunbookHit
from app.tools.registry import build_default_registry

app = FastAPI(title="Agentic DataOps Copilot", version="0.4.0")


class DiagnoseRequest(BaseModel):
    incident_id: str | None = None
    seed: int = 42
    provider: str = "deterministic"


class ApproveRequest(BaseModel):
    approved: bool


class SearchRequest(BaseModel):
    query: str
    top_k: int = Field(default=3, ge=1, le=10)


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "version": "0.4.0"}


@app.post("/diagnose", response_model=DiagnosisResult)
def diagnose(request: DiagnoseRequest) -> DiagnosisResult:
    incidents = generate_incidents(seed=request.seed)
    labelled = next(
        (i for i in incidents if i.incident.incident_id == request.incident_id),
        incidents[0],
    )
    try:
        provider = get_provider(request.provider)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return run_graph(labelled.incident, provider=provider)


@app.post("/approve/{thread_id}", response_model=DiagnosisResult)
def approve(thread_id: str, request: ApproveRequest) -> DiagnosisResult:
    try:
        return resume_graph(thread_id, approved=request.approved)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/tools")
def tools() -> list[dict]:
    incident = generate_incidents(seed=42)[0].incident
    return build_default_registry(incident).descriptors()


@app.post("/search-runbooks", response_model=list[RunbookHit])
def search_runbooks(request: SearchRequest) -> list[RunbookHit]:
    return default_runbook_store().search(request.query, top_k=request.top_k)
