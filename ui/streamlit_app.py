"""Streamlit UI: agent timeline (Phase 3) + executive ROI (FDE Phase A).

    pip install -e ".[ui]"
    streamlit run ui/streamlit_app.py
"""

from __future__ import annotations

import streamlit as st

from app.customer.service import CustomerDeploymentService
from app.graph import resume_graph, run_graph
from app.incidents import generate_incidents
from app.schemas import ApprovalStatus

st.set_page_config(page_title="Agentic DataOps Copilot", layout="wide")
st.title("Agentic DataOps Copilot")
st.caption("Multi-agent pipeline incident diagnosis — validated fix, human approval.")

incidents = generate_incidents(seed=42)
labels = {
    f"{i.incident.incident_id} · {i.incident.pipeline_name} · {i.incident.table_name}": i
    for i in incidents
}
choice = st.selectbox("Incident", list(labels))
labelled = labels[choice]

if st.button("Diagnose", type="primary"):
    st.session_state["result"] = run_graph(labelled.incident)

result = st.session_state.get("result")
if result is not None:
    st.subheader("Agent timeline")
    for step in result.agent_trace:
        st.write(f"- `{step}`")

    col1, col2 = st.columns(2)
    with col1:
        st.subheader("Diagnosis")
        st.metric(
            "Classification",
            result.classification.incident_type.value,
            f"confidence {result.classification.confidence:.2f}",
        )
        st.write(result.report.root_cause)
        st.subheader("Evidence")
        for ev in result.report.evidence:
            st.write(f"- **[{ev.source}]** {ev.detail}")
    with col2:
        st.subheader("Proposed patch")
        if result.patch:
            st.code(result.patch.sql, language="sql")
            st.write(result.patch.explanation)
        if result.validation:
            st.subheader(
                "Sandbox validation: "
                + ("PASSED ✅" if result.validation.passed else "FAILED ❌")
            )
            for check in result.validation.checks:
                icon = "✅" if check.passed else "❌"
                st.write(f"{icon} **{check.name}** — {check.detail}")

    if result.approval_status is ApprovalStatus.AWAITING and result.thread_id:
        st.warning("Run paused at human approval. Nothing has been applied.")
        approve_col, reject_col = st.columns(2)
        if approve_col.button("Approve patch"):
            st.session_state["result"] = resume_graph(result.thread_id, approved=True)
            st.rerun()
        if reject_col.button("Reject patch"):
            st.session_state["result"] = resume_graph(result.thread_id, approved=False)
            st.rerun()
    elif result.approval_status is ApprovalStatus.APPROVED:
        st.success("Patch approved by human. (Recorded for the incident report.)")
    elif result.approval_status is ApprovalStatus.REJECTED:
        st.error("Patch rejected by human. Nothing applied.")

# -- Executive ROI dashboard (FDE Phase A) --------------------------------
st.divider()
st.header("Customer deployment — executive ROI")
st.caption(
    "Reference customer (simulated). Roles come from the customer config: "
    "viewer sees ROI, approver runs replays and decides, admin sees audit."
)

if "customer_service" not in st.session_state:
    st.session_state["customer_service"] = CustomerDeploymentService(
        audit_path="data/audit/ui-audit.jsonl"
    )
service: CustomerDeploymentService = st.session_state["customer_service"]

user_labels = {
    f"{u.display_name} ({u.user_id} · {u.role.value})": u.user_id
    for u in service.config.users
}
acting_label = st.selectbox("Acting user", list(user_labels))
acting_user = user_labels[acting_label]

scenario_labels = {
    f"{s['title']}": s["scenario_id"] for s in service.list_scenarios(acting_user)
}
scenario_label = st.selectbox("Replay scenario", list(scenario_labels))

if st.button("Run replay and approve as acting user"):
    try:
        record = service.start_replay(scenario_labels[scenario_label], acting_user)
        service.decide(record.thread_id, acting_user, approved=True)
        st.success(f"Replay approved: {record.scenario_id} ({record.incident_id})")
    except PermissionError as exc:
        st.error(f"Denied by RBAC: {exc}")

roi = service.roi_dashboard(acting_user)
roi_cols = st.columns(4)
roi_cols[0].metric("Incidents handled", roi.incidents_handled)
roi_cols[1].metric(
    "Acceptance rate",
    "—" if roi.acceptance_rate is None else f"{roi.acceptance_rate:.0%}",
)
roi_cols[2].metric("Est. hours saved / month", roi.estimated_hours_saved_per_month)
roi_cols[3].metric(
    "Est. cost saved / month", f"${roi.estimated_cost_saved_per_month_usd:,.0f}"
)
st.write(
    f"Median diagnosis: {roi.median_diagnosis_ms} ms · "
    f"LLM cost/incident: ${roi.llm_cost_per_incident_usd:.2f} · "
    f"Audit events: {roi.audit_events} · Chain valid: {roi.audit_chain_valid}"
)
st.caption(f"Assumptions: {roi.assumptions}. {roi.measurement_note}")
