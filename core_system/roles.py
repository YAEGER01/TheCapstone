"""Canonical role module for the Superadmin account/role manager.

Read-only capability matrix — informational only. Enforcement remains the
existing ``require_role(...)`` guards. No full RBAC migration is introduced.
"""

from __future__ import annotations

# Canonical managed officer roles (excluding "System" and "Member").
MANAGED_ROLES = [
    "Superadmin",
    "President",
    "Vice President",
    "Secretary",
    "Treasurer",
    "Auditor",
    "PIO",
    "Officer",
]

ROLE_LABELS = {
    "Superadmin": "Superadmin",
    "President": "President",
    "Vice President": "Vice President",
    "Secretary": "Secretary",
    "Treasurer": "Treasurer",
    "Auditor": "Auditor",
    "PIO": "Public Information Officer",
    "Officer": "Officer",
    "System": "System",
    "Member": "Member",
}

# System account is never editable.
SYSTEM_ACCOUNT_USERNAME = "system"

# Roles that may be granted only with explicit confirmation (destructive /
# elevated privilege).
ELEVATED_ROLES = {"Superadmin", "President", "Treasurer", "Auditor"}

# Read-only capability matrix (role -> set of capabilities). Informational.
CAPABILITY_MATRIX = {
    "Superadmin": {
        "Manage officer accounts & roles",
        "Manage system settings",
        "Manage backup scheduler",
        "Emergency email stop",
        "View audit trail",
    },
    "President": {
        "Manage officer accounts (own scope)",
        "Approve officer turnovers",
        "View fund reports",
        "Officer dashboard",
    },
    "Vice President": {
        "Officer dashboard",
        "Act for President when absent",
    },
    "Secretary": {
        "Record minutes",
        "Manage documents",
        "Officer dashboard",
    },
    "Treasurer": {
        "Manage monthly dues",
        "Manage fund transactions",
        "View financial reports",
    },
    "Auditor": {
        "Verify transactions",
        "Audit trail review",
        "Notify unfiled aids",
    },
    "PIO": {
        "Publish announcements",
        "Manage landing page",
    },
    "Officer": {
        "Officer dashboard",
        "View assigned tasks",
    },
}

DEPARTMENT_FIELDS = ("department_id", "department_name", "department_code")


def role_label(role: str | None) -> str:
    if not role:
        return "Officer"
    return ROLE_LABELS.get(role, role)


def is_managed_role(role: str | None) -> bool:
    return bool(role) and role in MANAGED_ROLES


def is_system_account(officer) -> bool:
    return bool(getattr(officer, "username", None)) and getattr(
        officer, "username", ""
    ).lower() == SYSTEM_ACCOUNT_USERNAME


def capabilities_for(role: str | None) -> list[str]:
    if not role:
        return []
    return sorted(CAPABILITY_MATRIX.get(role, set()))
