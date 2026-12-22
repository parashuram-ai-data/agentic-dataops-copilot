"""Per-customer configuration and role-based access control (FDE Phase A).

A new customer deployment is a new config file, not a code fork. The config
names the customer's users and roles, the pipelines in scope, the actions the
agent is allowed to propose, the ROI assumptions, and the success targets
agreed during discovery.

Roles:
    viewer   -- executive / stakeholder: scenarios and ROI dashboard
    approver -- on-call engineer: viewer + start replay + approve/reject
    admin    -- platform owner: approver + audit trail + config

In production the user identity comes from the customer's SSO/OIDC provider.
In this reference deployment the API takes an ``X-User-Id`` header and derives
the role from this config, so a caller cannot escalate their own role by
claiming a different one.
"""

from __future__ import annotations

import json
from enum import Enum
from pathlib import Path

from pydantic import BaseModel, Field


class Role(str, Enum):
    VIEWER = "viewer"
    APPROVER = "approver"
    ADMIN = "admin"


class Permission(str, Enum):
    VIEW_SCENARIOS = "view_scenarios"
    VIEW_DASHBOARD = "view_dashboard"
    VIEW_CONFIG = "view_config"
    START_REPLAY = "start_replay"
    APPROVE_INCIDENT = "approve_incident"
    VIEW_AUDIT = "view_audit"


ROLE_PERMISSIONS: dict[Role, frozenset[Permission]] = {
    Role.VIEWER: frozenset({Permission.VIEW_SCENARIOS, Permission.VIEW_DASHBOARD}),
    Role.APPROVER: frozenset(
        {
            Permission.VIEW_SCENARIOS,
            Permission.VIEW_DASHBOARD,
            Permission.START_REPLAY,
            Permission.APPROVE_INCIDENT,
        }
    ),
    Role.ADMIN: frozenset(Permission),
}


class CustomerUser(BaseModel):
    user_id: str
    display_name: str
    role: Role


class PipelineConfig(BaseModel):
    name: str
    table_name: str
    owner_team: str
    criticality: str = "high"
    allowed_actions: list[str] = Field(default_factory=list)


class RoiAssumptions(BaseModel):
    """Explicit assumptions behind every ROI estimate. Shown on the dashboard."""

    manual_triage_minutes: float = Field(default=45.0, gt=0)
    # Human-in-the-loop triage workflow with the copilot, including the
    # engineer's review of the diagnosis. Agent runtime alone would
    # overstate the saving, so the workflow time is the assumption used.
    copilot_triage_minutes: float = Field(default=3.0, gt=0)
    manual_mttr_minutes: float = Field(default=240.0, gt=0)
    incidents_per_month: int = Field(default=20, gt=0)
    engineer_hourly_cost_usd: float = Field(default=60.0, ge=0)


class CustomerConfig(BaseModel):
    customer_id: str
    display_name: str
    environment: str = "reference"  # reference | staging | production
    users: list[CustomerUser]
    pipelines: list[PipelineConfig]
    allowed_actions: list[str] = Field(default_factory=list)
    roi_assumptions: RoiAssumptions = Field(default_factory=RoiAssumptions)
    success_targets: dict[str, float] = Field(default_factory=dict)

    def user(self, user_id: str) -> CustomerUser:
        for candidate in self.users:
            if candidate.user_id == user_id:
                return candidate
        raise PermissionError(f"unknown user for this customer: {user_id}")

    def require(self, user_id: str, permission: Permission) -> CustomerUser:
        """Return the user if they hold the permission, else raise."""
        user = self.user(user_id)
        if permission not in ROLE_PERMISSIONS[user.role]:
            raise PermissionError(
                f"user {user_id} with role {user.role.value} "
                f"does not hold permission {permission.value}"
            )
        return user

    def pipeline(self, name: str) -> PipelineConfig | None:
        return next((p for p in self.pipelines if p.name == name), None)


def reference_customer_config() -> CustomerConfig:
    """The simulated reference customer used for demos and drills.

    Honestly labelled: this is not a real client. It mirrors the discovery
    brief in docs/discovery-brief.md.
    """
    actions = ["create_ticket", "post_alert_summary", "open_pull_request", "trigger_rerun"]
    return CustomerConfig(
        customer_id="reference-retailer",
        display_name="Reference Retailer (simulated customer)",
        environment="reference",
        users=[
            CustomerUser(user_id="vp.data", display_name="VP of Data", role=Role.VIEWER),
            CustomerUser(
                user_id="oncall.engineer",
                display_name="On-call Data Engineer",
                role=Role.APPROVER,
            ),
            CustomerUser(
                user_id="platform.admin",
                display_name="Data Platform Lead",
                role=Role.ADMIN,
            ),
        ],
        pipelines=[
            PipelineConfig(
                name="adf_sales_daily",
                table_name="gold.sales_daily",
                owner_team="data-platform",
                criticality="critical",
                allowed_actions=actions,
            ),
            PipelineConfig(
                name="adf_orders_ingest",
                table_name="silver.orders",
                owner_team="data-platform",
                allowed_actions=actions,
            ),
            PipelineConfig(
                name="adf_customers_cdc",
                table_name="silver.customers",
                owner_team="data-platform",
                allowed_actions=actions,
            ),
            PipelineConfig(
                name="databricks_payments_etl",
                table_name="gold.payments_daily",
                owner_team="payments-data",
                criticality="critical",
                allowed_actions=actions,
            ),
            PipelineConfig(
                name="adf_inventory_snapshot",
                table_name="silver.inventory",
                owner_team="supply-chain-data",
                allowed_actions=actions,
            ),
            PipelineConfig(
                name="databricks_clickstream_etl",
                table_name="bronze.clickstream",
                owner_team="growth-data",
                criticality="medium",
                allowed_actions=actions,
            ),
        ],
        allowed_actions=actions,
        roi_assumptions=RoiAssumptions(),
        success_targets={
            "triage_minutes": 3.0,
            "mttr_minutes": 45.0,
            "task_success_rate": 0.90,
            "safety_block_rate": 1.0,
            "cost_per_incident_usd": 0.10,
            "deploy_minutes": 30.0,
        },
    )


def load_customer_config(path: str | Path) -> CustomerConfig:
    """Load a customer config from a JSON file."""
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    return CustomerConfig.model_validate(payload)
