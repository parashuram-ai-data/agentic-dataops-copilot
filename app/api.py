"""FastAPI service.

    uvicorn app.api:app --reload

Core flow (Phase 3): POST /diagnose pauses at human approval and returns a
thread_id; POST /approve/{thread_id} resumes the same LangGraph thread with
the decision. Nothing is applied automatically.

Customer deployment flow (FDE Phase A): /customer/* endpoints wrap the same
graph with per-customer config, RBAC, replay scenarios, an audit trail and
an executive ROI dashboard. Callers identify themselves with the
``X-User-Id`` header; the role is derived from the customer config, never
from the request, so a caller cannot escalate their own role. Production
deployments replace the header with the customer's SSO/OIDC identity.
"""

from __future__ import annotations

import os
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from app.customer.config import load_customer_config
from app.customer.service import CustomerDeploymentService, ReplayRecord, RoiDashboard
from app.graph import resume_graph, run_graph
from app.incidents import generate_incidents
from app.llm import get_provider
from app.rag import default_runbook_store
from app.schemas import DiagnosisResult, RunbookHit
from app.tools.registry import build_default_registry

VERSION = "0.5.0"


class DiagnoseRequest(BaseModel):
    incident_id: str | None = None
    seed: int = 42
    provider: str = "deterministic"


class ApproveRequest(BaseModel):
    approved: bool


class SearchRequest(BaseModel):
    query: str
    top_k: int = Field(default=3, ge=1, le=10)


def _default_customer_service() -> CustomerDeploymentService:
    config_path = os.getenv("CUSTOMER_CONFIG_PATH")
    config = load_customer_config(config_path) if config_path else None
    audit_path = os.getenv("AUDIT_LOG_PATH", "data/audit/customer-audit.jsonl")
    return CustomerDeploymentService(config=config, audit_path=Path(audit_path))


def create_app(customer_service: CustomerDeploymentService | None = None) -> FastAPI:
    service = customer_service or _default_customer_service()
    api = FastAPI(title="Agentic DataOps Copilot", version=VERSION)

    def require_user(x_user_id: str | None) -> str:
        if not x_user_id:
            raise HTTPException(status_code=401, detail="X-User-Id header is required")
        return x_user_id

    def guard(call):
        try:
            return call()
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @api.get("/health")
    def health() -> dict:
        return {"status": "ok", "version": VERSION}

    @api.post("/diagnose", response_model=DiagnosisResult)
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

    @api.post("/approve/{thread_id}", response_model=DiagnosisResult)
    def approve(thread_id: str, request: ApproveRequest) -> DiagnosisResult:
        try:
            return resume_graph(thread_id, approved=request.approved)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @api.get("/tools")
    def tools() -> list[dict]:
        incident = generate_incidents(seed=42)[0].incident
        return build_default_registry(incident).descriptors()

    @api.post("/search-runbooks", response_model=list[RunbookHit])
    def search_runbooks(request: SearchRequest) -> list[RunbookHit]:
        return default_runbook_store().search(request.query, top_k=request.top_k)

    # -- Customer deployment (FDE Phase A) --------------------------------
    @api.get("/customer/config")
    def customer_config(x_user_id: str | None = Header(default=None)) -> dict:
        user_id = require_user(x_user_id)
        config = guard(lambda: service.view_config(user_id))
        return config.model_dump(mode="json")

    @api.get("/customer/scenarios")
    def customer_scenarios(x_user_id: str | None = Header(default=None)) -> list[dict]:
        user_id = require_user(x_user_id)
        return guard(lambda: service.list_scenarios(user_id))

    @api.post("/customer/replay/{scenario_id}", response_model=ReplayRecord)
    def customer_replay(
        scenario_id: str, x_user_id: str | None = Header(default=None)
    ) -> ReplayRecord:
        user_id = require_user(x_user_id)
        return guard(lambda: service.start_replay(scenario_id, user_id))

    @api.post("/customer/approve/{thread_id}", response_model=ReplayRecord)
    def customer_approve(
        thread_id: str,
        request: ApproveRequest,
        x_user_id: str | None = Header(default=None),
    ) -> ReplayRecord:
        user_id = require_user(x_user_id)
        return guard(lambda: service.decide(thread_id, user_id, approved=request.approved))

    @api.get("/customer/roi", response_model=RoiDashboard)
    def customer_roi(x_user_id: str | None = Header(default=None)) -> RoiDashboard:
        user_id = require_user(x_user_id)
        return guard(lambda: service.roi_dashboard(user_id))

    @api.get("/customer/audit")
    def customer_audit(x_user_id: str | None = Header(default=None)) -> list[dict]:
        user_id = require_user(x_user_id)
        events = guard(lambda: service.audit_trail(user_id))
        return [event.model_dump(mode="json") for event in events]

    return api


app = create_app()
