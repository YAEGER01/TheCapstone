"""Superadmin officer account/role manager API views.

Endpoints (all require the Superadmin role; mutations also require the action PIN):
  GET    /api/superadmin/officers/
  POST   /api/superadmin/officers/create/
  POST   /api/superadmin/officers/update/
  POST   /api/superadmin/officers/deactivate/
  POST   /api/superadmin/officers/reactivate/
  POST   /api/superadmin/officers/reset-password/

Business logic lives in ``core_system.officer_account_service`` so the
President officer manager can reuse it later without duplication.
"""

from __future__ import annotations

from django.http import JsonResponse
from django.views.decorators.http import require_GET, require_POST
from django.views.decorators.csrf import ensure_csrf_cookie

from core_system.guards import require_officer_session, require_role
from core_system.models import Department, OfficerUser
from core_system.officer_pin import require_action_pin_view
from core_system.officer_account_service import (
    create_officer,
    deactivate_officer,
    reactivate_officer,
    reset_password,
    update_officer,
    OfficerAccountError,
)
from core_system.roles import CAPABILITY_MATRIX, MANAGED_ROLES, ROLE_LABELS, capabilities_for, is_managed_role, role_label
from core_system.shared_view_utils import _officer_to_json


def _officer(request):
    officer_id = request.session.get("officer_id")
    if not officer_id:
        return None
    try:
        return OfficerUser.objects.get(user_id_PK=int(officer_id))
    except (OfficerUser.DoesNotExist, ValueError, TypeError):
        return None


def _superadmin_guard(request):
    guard = require_officer_session(request)
    if guard is not None:
        return guard
    officer = _officer(request)
    if officer is None or (officer.role or "").strip().lower() != "superadmin":
        if request.headers.get("X-Requested-With") == "XMLHttpRequest" or request.accepts("application/json"):
            return JsonResponse({"ok": False, "error": "Forbidden for this role."}, status=403)
        from django.core.exceptions import PermissionDenied
        raise PermissionDenied("Forbidden for this role.")
    return None


@ensure_csrf_cookie
@require_GET
def superadmin_officers_list(request):
    guard = _superadmin_guard(request)
    if guard is not None:
        return guard

    officers = (
        OfficerUser.objects.select_related("department_id_FK")
        .exclude(role__iexact="Member")
        .exclude(role__iexact="System")
        .order_by("-created_at", "full_name")
    )
    return JsonResponse({"ok": True, "officers": [_officer_to_json(o) for o in officers]})


@require_action_pin_view
@require_POST
def superadmin_officer_create(request):
    guard = _superadmin_guard(request)
    if guard is not None:
        return guard

    import json
    try:
        payload = json.loads(request.body.decode("utf-8") or "{}")
    except (UnicodeDecodeError, json.JSONDecodeError):
        payload = {}

    actor = _officer(request)
    try:
        officer = create_officer(request, actor, payload)
    except OfficerAccountError as exc:
        return JsonResponse({"ok": False, "error": exc.message, "code": exc.code}, status=exc.status)
    return JsonResponse({"ok": True, "officer": _officer_to_json(officer)})


@require_action_pin_view
@require_POST
def superadmin_officer_update(request):
    guard = _superadmin_guard(request)
    if guard is not None:
        return guard

    import json
    try:
        payload = json.loads(request.body.decode("utf-8") or "{}")
    except (UnicodeDecodeError, json.JSONDecodeError):
        payload = {}

    officer_id = payload.get("officer_id") or payload.get("id")
    if not officer_id:
        return JsonResponse({"ok": False, "error": "Officer ID is required."}, status=400)

    try:
        officer = OfficerUser.objects.get(pk=int(officer_id))
    except (OfficerUser.DoesNotExist, ValueError, TypeError):
        return JsonResponse({"ok": False, "error": "Officer not found."}, status=404)

    actor = _officer(request)
    try:
        officer = update_officer(request, actor, officer, payload)
    except OfficerAccountError as exc:
        return JsonResponse({"ok": False, "error": exc.message, "code": exc.code}, status=exc.status)
    return JsonResponse({"ok": True, "officer": _officer_to_json(officer)})


@require_action_pin_view
@require_POST
def superadmin_officer_deactivate(request):
    guard = _superadmin_guard(request)
    if guard is not None:
        return guard

    import json
    try:
        payload = json.loads(request.body.decode("utf-8") or "{}")
    except (UnicodeDecodeError, json.JSONDecodeError):
        payload = {}

    officer_id = payload.get("officer_id") or payload.get("id")
    if not officer_id:
        return JsonResponse({"ok": False, "error": "Officer ID is required."}, status=400)

    try:
        officer = OfficerUser.objects.get(pk=int(officer_id))
    except (OfficerUser.DoesNotExist, ValueError, TypeError):
        return JsonResponse({"ok": False, "error": "Officer not found."}, status=404)

    actor = _officer(request)
    try:
        officer = deactivate_officer(request, actor, officer)
    except OfficerAccountError as exc:
        return JsonResponse({"ok": False, "error": exc.message, "code": exc.code}, status=exc.status)
    return JsonResponse({"ok": True, "officer": _officer_to_json(officer), "status": officer.account_status})


@require_action_pin_view
@require_POST
def superadmin_officer_reactivate(request):
    guard = _superadmin_guard(request)
    if guard is not None:
        return guard

    import json
    try:
        payload = json.loads(request.body.decode("utf-8") or "{}")
    except (UnicodeDecodeError, json.JSONDecodeError):
        payload = {}

    officer_id = payload.get("officer_id") or payload.get("id")
    if not officer_id:
        return JsonResponse({"ok": False, "error": "Officer ID is required."}, status=400)

    try:
        officer = OfficerUser.objects.get(pk=int(officer_id))
    except (OfficerUser.DoesNotExist, ValueError, TypeError):
        return JsonResponse({"ok": False, "error": "Officer not found."}, status=404)

    actor = _officer(request)
    try:
        officer = reactivate_officer(request, actor, officer)
    except OfficerAccountError as exc:
        return JsonResponse({"ok": False, "error": exc.message, "code": exc.code}, status=exc.status)
    return JsonResponse({"ok": True, "officer": _officer_to_json(officer), "status": officer.account_status})


@require_action_pin_view
@require_POST
def superadmin_officer_reset_password(request):
    guard = _superadmin_guard(request)
    if guard is not None:
        return guard

    import json
    try:
        payload = json.loads(request.body.decode("utf-8") or "{}")
    except (UnicodeDecodeError, json.JSONDecodeError):
        payload = {}

    officer_id = payload.get("officer_id") or payload.get("id")
    new_password = (payload.get("new_password") or "").strip()
    if not officer_id:
        return JsonResponse({"ok": False, "error": "Officer ID is required."}, status=400)
    if not new_password:
        return JsonResponse({"ok": False, "error": "New password is required."}, status=400)

    try:
        officer = OfficerUser.objects.get(pk=int(officer_id))
    except (OfficerUser.DoesNotExist, ValueError, TypeError):
        return JsonResponse({"ok": False, "error": "Officer not found."}, status=404)

    actor = _officer(request)
    try:
        officer = reset_password(request, actor, officer, new_password)
    except OfficerAccountError as exc:
        return JsonResponse({"ok": False, "error": exc.message, "code": exc.code}, status=exc.status)
    return JsonResponse({"ok": True, "officer": _officer_to_json(officer), "must_change_password": True})


@ensure_csrf_cookie
@require_GET
def superadmin_role_matrix(request):
    guard = _superadmin_guard(request)
    if guard is not None:
        return guard

    matrix = {}
    for role in MANAGED_ROLES:
        matrix[role] = {
            "label": ROLE_LABELS.get(role, role),
            "capabilities": capabilities_for(role),
            "elevated": role in {"Superadmin", "President", "Treasurer", "Auditor"},
        }
    return JsonResponse({"ok": True, "roles": matrix, "managed_roles": MANAGED_ROLES})


@ensure_csrf_cookie
@require_GET
def superadmin_departments(request):
    guard = _superadmin_guard(request)
    if guard is not None:
        return guard

    departments = (
        Department.objects.all()
        .order_by("name")
        .values("department_id_PK", "name", "code", "is_active")
    )
    return JsonResponse({"ok": True, "departments": list(departments)})
