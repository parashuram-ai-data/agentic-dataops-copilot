"""Customer deployment shell (FDE Phase A): config, RBAC, audit, replay, ROI."""

from app.customer.audit import AuditEvent, AuditLog
from app.customer.config import (
    CustomerConfig,
    Permission,
    Role,
    load_customer_config,
    reference_customer_config,
)
from app.customer.replay import ReplayScenario, build_replay_scenarios
from app.customer.service import CustomerDeploymentService, ReplayRecord, RoiDashboard

__all__ = [
    "AuditEvent",
    "AuditLog",
    "CustomerConfig",
    "CustomerDeploymentService",
    "Permission",
    "ReplayRecord",
    "ReplayScenario",
    "RoiDashboard",
    "Role",
    "build_replay_scenarios",
    "load_customer_config",
    "reference_customer_config",
]
