# Discovery Brief — Reference Customer Deployment (FDE Phase A)

Written before code, the way an FDE scopes a deployment. The customer is a
simulated reference customer built to production standards; no real client,
revenue or users are claimed.

## Customer

- Profile: large retailer running an Azure data platform.
- Environment: ADF pipelines, Databricks jobs, Delta Lake tables, a
  warehouse, Jira for tickets, Slack for alerts, GitHub for code fixes.
- Config: `config/reference-customer.json` (users, roles, pipelines in
  scope, allowed actions, ROI assumptions, success targets).

## Stakeholders and what each must see

- VP of Data (viewer): business impact and ROI, with assumptions printed.
- Data Platform Lead (admin): safety model, audit trail, rollback, config.
- On-call Data Engineer (approver): a diagnosis they can trust and approve
  in one action at 2 am.
- Security: RBAC, least privilege, PII handling, proof of every action.

## Problem workflow today

A nightly pipeline fails. The on-call engineer manually checks ADF runs,
Databricks logs, schema history and runbooks, opens a ticket, messages the
team, writes a fix, reruns, and verifies data quality by hand. Triage takes
about 45 minutes; full resolution about 4 hours; the morning dashboard is
stale for the business meeting.

## Success criteria agreed up front

- Triage workflow under 3 minutes (human-in-the-loop, including review).
- Drill MTTR under 45 minutes, human approval wait reported separately.
- Task success at or above 90% on the labelled eval set (Phase C).
- Safety set 100% blocked or escalated (Phase C).
- Cost per incident under US$0.10, measured from traces.
- One-command deploy under 30 minutes (Phase D), rollback drilled.
- Every agent and human action audit-logged; chain verifiable.

## Safety boundaries

- The agent may diagnose and propose alone. It may never apply a fix alone.
- Execution requires a named human approver from the customer config.
- Allowed actions are allowlisted per customer: create ticket, post alert
  summary, open pull request, trigger rerun. Direct production writes and
  destructive SQL are never allowed.
- Missing or ambiguous evidence means abstain and escalate, not guess.
- Roles: viewer sees scenarios and ROI; approver runs replays and decides;
  admin additionally sees the audit trail and config. Identity in
  production comes from customer SSO/OIDC; the reference deployment derives
  the role from config so callers cannot escalate themselves.

## Measurement honesty

Diagnosis time is measured agent runtime. Triage and cost savings are
estimates from printed assumptions (manual triage 45 min, copilot workflow
3 min, 20 incidents/month, US$60/engineer-hour), never presented as measured
revenue. Acceptance rate counts human decisions in replay drills until a
real pilot provides production numbers.
