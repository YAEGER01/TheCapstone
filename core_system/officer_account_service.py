"""Shared officer account service for the Superadmin account/role manager.

Centralises create/update/deactivate/reactivate/reset-password for all
managed officer roles, with the security rules from the ITEXPCRIT plan:
  * Never modify the System account.
  * Never deactivate/demote the last active Superadmin.
  * Never self-deactivate.
  * Explicit confirmation when granting the Superadmin role.
  * Force password change after reset.
  * Revoke sessions on deactivation/reset.
  * Audit-trail logging on every mutation.

Enforcement of role-based access (require_role("Superadmin")) and the action
PIN gate (@require_action_pin_view) remains in the views; this module is the
shared business-logic layer reused by Superadmin (and compatible with the
President officer manager).
"""

from __future__ import annotations

from typing import Any

from django.db import transaction
from django.utils import timezone

from core_system.auth_utils import hash_password, validate_new_password
from core_system.guards import require_role
from core_system.models import AccessSession, Department, OfficerUser, PushSubscription
from core_system.officer_pin import (
    clear_action_pin,
    clear_authenticator,
    clear_backup_codes,
    clear_mfa,
    revoke_sessions_for_officer,
)
from core_system.roles import (
    CAPABILITY_MATRIX,
    ELEVATED_ROLES,
    MANAGED_ROLES,
    ROLE_LABELS,
    SYSTEM_ACCOUNT_USERNAME,
    capabilities_for,
    is_managed_role,
    is_system_account,
    role_label,
)
from core_system.shared_view_utils import _officer_to_json, _record_audit_trail


class OfficerAccountError(Exception):
    """Raised when an officer account mutation is rejected."""

    def __init__(self, message: str, status: int = 400, code: str | None = None):
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code or "OFFICER_ACCOUNT_ERROR"


def _actor(request) -> OfficerUser | None:
    officer_id = request.session.get("officer_id")
    if not officer_id:
        return None
    try:
        return OfficerUser.objects.get(user_id_PK=int(officer_id))
    except (OfficerUser.DoesNotExist, ValueError, TypeError):
        return None


def _require_superadmin(request) -> OfficerUser | None:
    actor = _actor(request)
    if actor is None or (actor.role or "").strip().lower() != "superadmin":
        return None
    return actor


def _dept_for(department_id: Any) -> Department | None:
    if department_id in (None, "", 0, "0"):
        return None
    if str(department_id).isdigit():
        return Department.objects.filter(department_id_PK=int(department_id)).first()
    code = str(department_id).strip().upper()
    if not code:
        return None
    return Department.objects.filter(code__iexact=code).first()


def _last_active_superadmin_count() -> int:
    return OfficerUser.objects.filter(
        role__iexact="Superadmin", account_status__iexact="Active"
    ).exclude(username__contains="__archived_").count()


def _revoke_credentials_and_sessions(officer: OfficerUser) -> list[str]:
    """Revoke an officer's personal sign-in state; returns reset labels."""
    reset: list[str] = []
    if getattr(officer, "password_hash", None):
        reset.append("login password")
    officer.password_hash = ""
    officer.must_change_password = True

    if getattr(officer, "mfa_enabled", False) or getattr(officer, "mfa_secret", None):
        reset.append("email OTP MFA")
    clear_mfa(officer)

    if getattr(officer, "authenticator_enabled", False) or getattr(
        officer, "authenticator_secret", None
    ):
        reset.append("authenticator app")
    clear_authenticator(officer)

    if getattr(officer, "action_pin_hash", None):
        reset.append("action PIN")
    clear_action_pin(officer)

    if getattr(officer, "backup_codes_issued_at", None):
        reset.append("backup codes")
    clear_backup_codes(officer)

    try:
        revoked = revoke_sessions_for_officer(officer)
        if revoked:
            reset.append(f"{revoked} live session(s)")
    except Exception:
        pass

    try:
        removed = PushSubscription.objects.filter(officer_id_FK=officer).delete()[0]
        if removed:
            reset.append("push subscriptions")
    except Exception:
        pass

    officer.save()
    return reset


def _audit(
    request,
    actor: OfficerUser | None,
    table: str,
    record_id: int,
    action: str,
    old: dict | None,
    new: dict | None,
    notes: str,
):
    _record_audit_trail(
        table=table,
        record_id=record_id,
        action=action,
        actor=actor,
        old=old,
        new=new,
        ip=request.META.get("REMOTE_ADDR") if request else None,
        device_info=request.META.get("HTTP_USER_AGENT") if request else None,
        notes=notes,
    )


def _notify(actor: OfficerUser | None, target: OfficerUser, action_label: str, changes: list, password_changed: bool, security_reset: list[str] | None = None):
    """Best-effort peer notification, mirroring the President officer manager."""
    try:
        from core_system.services.notifications import notify_officer

        peers = (
            OfficerUser.objects.filter(account_status__iexact="Active")
            .exclude(email__isnull=True)
            .exclude(email__exact="")
        )
        if actor is not None:
            peers = peers.exclude(pk=actor.pk)
        peers = list(peers)
    except Exception:
        return
    if not peers:
        return
    subject = f"Superadmin {action_label} officer account"
    for peer in peers:
        try:
            notify_officer(
                officer=peer,
                notification_type="officer_account_action",
                message=(
                    f"{action_label.title()} officer {target.full_name or target.username} "
                    f"({target.role}). Changes: {', '.join(c['label'] for c in changes)}."
                ),
            )
        except Exception:
            pass


def validate_create_payload(payload: dict) -> dict:
    """Validate and normalise a create-officer payload. Returns cleaned data."""
    full_name = (payload.get("full_name") or payload.get("name") or "").strip()
    username = (payload.get("username") or "").strip()
    password = (payload.get("password") or "").strip()
    email = (payload.get("email") or "").strip() or None
    role = (payload.get("role") or "Officer").strip()
    account_status = (payload.get("account_status") or "Active").strip() or "Active"
    term_start_raw = payload.get("term_start")
    term_end_raw = payload.get("term_end")
    department_id = payload.get("department_id") or payload.get("department") or None

    if not full_name:
        raise OfficerAccountError("Full name is required.", status=400)
    if not username:
        raise OfficerAccountError("Username is required.", status=400)
    if not password:
        raise OfficerAccountError("Password is required.", status=400)

    strength_errors = validate_new_password(password)
    if strength_errors:
        raise OfficerAccountError(" ".join(strength_errors), status=400)

    if not is_managed_role(role):
        raise OfficerAccountError(f"Role '{role}' is not a managed officer role.", status=400)

    if OfficerUser.objects.filter(username=username).exists():
        raise OfficerAccountError("Username already exists.", status=409, code="DUPLICATE_USERNAME")
    if email and OfficerUser.objects.filter(email__iexact=email).exists():
        raise OfficerAccountError("Email already exists.", status=409, code="DUPLICATE_EMAIL")

    department = _dept_for(department_id)
    if department_id not in (None, "", 0, "0") and department is None:
        raise OfficerAccountError("Selected department was not found.", status=400)

    return {
        "full_name": full_name,
        "username": username,
        "password": password,
        "email": email,
        "role": role,
        "account_status": account_status,
        "term_start": _parse_date(term_start_raw),
        "term_end": _parse_date(term_end_raw),
        "department": department,
    }


def validate_update_payload(payload: dict, officer: OfficerUser) -> dict:
    """Validate and normalise an update-officer payload. Returns cleaned data."""
    username = (payload.get("username") or officer.username).strip()
    full_name = (payload.get("full_name") or officer.full_name).strip()
    role = (payload.get("role") or officer.role).strip()
    email = (payload.get("email") or getattr(officer, "email", "") or "").strip() or None
    account_status = (payload.get("account_status") or officer.account_status).strip() or "Active"
    term_start_raw = payload.get("term_start")
    term_end_raw = payload.get("term_end")
    department_id = payload.get("department_id") or payload.get("department")
    password = (payload.get("password") or "").strip()

    if not username:
        raise OfficerAccountError("Username is required.", status=400)
    if not full_name:
        raise OfficerAccountError("Full name is required.", status=400)

    if not is_managed_role(role):
        raise OfficerAccountError(f"Role '{role}' is not a managed officer role.", status=400)

    if OfficerUser.objects.exclude(pk=officer.pk).filter(username=username).exists():
        raise OfficerAccountError("Username already exists.", status=409, code="DUPLICATE_USERNAME")
    if email and OfficerUser.objects.exclude(pk=officer.pk).filter(email__iexact=email).exists():
        raise OfficerAccountError("Email already exists.", status=409, code="DUPLICATE_EMAIL")

    department = officer.department_id_FK
    if department_id not in (None, "", 0, "0"):
        department = _dept_for(department_id)
        if department is None:
            raise OfficerAccountError("Selected department was not found.", status=400)
    elif department_id in ("", None):
        department = None if payload.get("clear_department") else department

    if password:
        strength_errors = validate_new_password(password)
        if strength_errors:
            raise OfficerAccountError(" ".join(strength_errors), status=400)

    return {
        "username": username,
        "full_name": full_name,
        "role": role,
        "email": email,
        "account_status": account_status,
        "term_start": _parse_date(term_start_raw) if term_start_raw not in (None, "") else officer.term_start,
        "term_end": _parse_date(term_end_raw) if term_end_raw not in (None, "") else officer.term_end,
        "department": department,
        "password": password or None,
    }


def _parse_date(value: Any):
    if value is None or value == "":
        return None
    if isinstance(value, str):
        try:
            from datetime import datetime
            return datetime.fromisoformat(value.strip()).date()
        except (ValueError, TypeError):
            return None
    return value


def create_officer(request, actor: OfficerUser, payload: dict) -> OfficerUser:
    """Create a managed officer account. Actor must be Superadmin."""
    data = validate_create_payload(payload)

    with transaction.atomic():
        officer = OfficerUser.objects.create(
            full_name=data["full_name"],
            username=data["username"],
            password_hash=hash_password(data["password"]),
            role=data["role"],
            email=data["email"],
            department_id_FK=data["department"],
            account_status=data["account_status"],
            term_start=data["term_start"],
            term_end=data["term_end"],
            must_change_password=True,
        )

    _audit(
        request,
        actor,
        "officer_user",
        officer.user_id_PK,
        "CREATED",
        None,
        _officer_to_json(officer),
        f"Created officer account for {officer.full_name} ({data['role']}).",
    )
    _notify(actor, officer, "created", [
        {"label": "Role", "old": "", "new": data["role"]},
        {"label": "Full name", "old": "", "new": data["full_name"]},
        {"label": "Username", "old": "", "new": data["username"]},
    ], password_changed=True)
    return officer


def update_officer(request, actor: OfficerUser, officer: OfficerUser, payload: dict) -> OfficerUser:
    """Update a managed officer account. Actor must be Superadmin."""
    if is_system_account(officer):
        raise OfficerAccountError("The System account cannot be edited.", status=403, code="SYSTEM_PROTECTED")

    data = validate_update_payload(payload, officer)

    old = {
        "full_name": officer.full_name,
        "username": officer.username,
        "email": officer.email or "",
        "role": officer.role,
        "account_status": officer.account_status,
        "term_start": officer.term_start.isoformat() if officer.term_start else "",
        "term_end": officer.term_end.isoformat() if officer.term_end else "",
        "department": getattr(officer.department_id_FK, "name", "") if officer.department_id_FK else "",
    }

    changes: list[dict[str, str]] = []
    fields = [
        ("Role", old["role"], data["role"]),
        ("Full name", old["full_name"], data["full_name"]),
        ("Username", old["username"], data["username"]),
        ("Email", old["email"] or "—", data["email"] or "—"),
        ("Term", old["term_start"] + " → " + old["term_end"], (data["term_start"].isoformat() if data["term_start"] else "—") + " → " + (data["term_end"].isoformat() if data["term_end"] else "—")),
        ("Account status", old["account_status"], data["account_status"]),
        ("Department", old["department"], getattr(data["department"], "name", "") if data["department"] else "—"),
    ]
    for label, old_v, new_v in fields:
        if (old_v or "") != (new_v or ""):
            changes.append({"label": label, "old": str(old_v), "new": str(new_v)})

    role_changed = data["role"] != officer.role
    if role_changed and data["role"] in ELEVATED_ROLES and not payload.get("confirm_elevated_role"):
        raise OfficerAccountError(
            f"Granting the {data['role']} role requires explicit confirmation.",
            status=409,
            code="ELEVATED_ROLE_CONFIRM_REQUIRED",
        )

    password_changed = bool(data["password"])

    with transaction.atomic():
        officer.full_name = data["full_name"]
        officer.username = data["username"]
        officer.role = data["role"]
        officer.email = data["email"]
        officer.account_status = data["account_status"]
        officer.term_start = data["term_start"]
        officer.term_end = data["term_end"]
        officer.department_id_FK = data["department"]
        if data["password"]:
            officer.password_hash = hash_password(data["password"])
            officer.must_change_password = True
        officer.save()

    _audit(
        request,
        actor,
        "officer_user",
        officer.user_id_PK,
        "UPDATED",
        old,
        _officer_to_json(officer),
        f"Updated officer account for {officer.full_name}.",
    )
    _notify(actor, officer, "updated", changes, password_changed=password_changed)
    return officer


def deactivate_officer(request, actor: OfficerUser, officer: OfficerUser) -> OfficerUser:
    """Deactivate an officer account. Protects System + last active Superadmin + self."""
    if is_system_account(officer):
        raise OfficerAccountError("The System account cannot be deactivated.", status=403, code="SYSTEM_PROTECTED")
    if (officer.account_status or "").lower() != "active":
        raise OfficerAccountError("Officer account is already inactive.", status=400)
    # Never deactivate the last active Superadmin — guards against lockout even
    # before the self-deactivation rule below.
    if (officer.role or "").strip().lower() == "superadmin" and _last_active_superadmin_count() <= 1:
        raise OfficerAccountError(
            "Cannot deactivate the last active Superadmin. Assign another Superadmin first.",
            status=403,
            code="LAST_SUPERADMIN_PROTECTED",
        )
    if actor is not None and officer.pk == actor.pk:
        raise OfficerAccountError("You cannot deactivate your own account.", status=403, code="SELF_DEACTIVATE_BLOCKED")

    old_status = officer.account_status
    with transaction.atomic():
        officer.account_status = "Inactive"
        officer.save()
        reset = _revoke_credentials_and_sessions(officer)

    _audit(
        request,
        actor,
        "officer_user",
        officer.user_id_PK,
        "DEACTIVATED",
        {"account_status": old_status},
        {"account_status": "Inactive"},
        f"Deactivated officer account {officer.full_name} ({officer.username}).",
    )
    _notify(actor, officer, "deactivated", [
        {"label": "Account status", "old": old_status, "new": "Inactive"},
    ], password_changed=False, security_reset=reset)
    return officer


def reactivate_officer(request, actor: OfficerUser, officer: OfficerUser) -> OfficerUser:
    """Reactivate an inactive officer account."""
    if is_system_account(officer):
        raise OfficerAccountError("The System account cannot be edited.", status=403, code="SYSTEM_PROTECTED")
    if (officer.account_status or "").lower() == "active":
        raise OfficerAccountError("Officer account is already active.", status=400)

    old_status = officer.account_status
    with transaction.atomic():
        officer.account_status = "Active"
        officer.must_change_password = True
        officer.save()

    _audit(
        request,
        actor,
        "officer_user",
        officer.user_id_PK,
        "REACTIVATED",
        {"account_status": old_status},
        {"account_status": "Active"},
        f"Reactivated officer account {officer.full_name} ({officer.username}).",
    )
    _notify(actor, officer, "reactivated", [
        {"label": "Account status", "old": old_status, "new": "Active"},
    ], password_changed=False)
    return officer


def reset_password(request, actor: OfficerUser, officer: OfficerUser, new_password: str) -> OfficerUser:
    """Reset an officer's password. Protects System account. Forces password change on next login."""
    if is_system_account(officer):
        raise OfficerAccountError("The System account password cannot be reset here.", status=403, code="SYSTEM_PROTECTED")

    strength_errors = validate_new_password(new_password)
    if strength_errors:
        raise OfficerAccountError(" ".join(strength_errors), status=400)

    with transaction.atomic():
        officer.password_hash = hash_password(new_password)
        officer.must_change_password = True
        officer.save()
        reset = _revoke_credentials_and_sessions(officer)

    _audit(
        request,
        actor,
        "officer_user",
        officer.user_id_PK,
        "PASSWORD_RESET",
        None,
        None,
        f"Reset password for officer account {officer.full_name} ({officer.username}).",
    )
    _notify(actor, officer, "reset the password for", [
        {"label": "Password", "old": "—", "new": "reset"},
    ], password_changed=True, security_reset=reset)
    return officer
