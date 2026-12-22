"""Streamlit UI with live agent timeline (Phase 3).

    pip install -e ".[ui]"
    streamlit run ui/streamlit_app.py
"""

from __future__ import annotations

import streamlit as st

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
