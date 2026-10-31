from core_system.models import SystemSetting

ISU_EMAIL_GUARD_KEY = "isu_email_guard_enabled"
MEMBERSHIP_ALLOW_DUPLICATE_EMAIL_KEY = "membership_allow_duplicate_email"

_TRUTHY = {"true", "1", "yes", "on"}


def is_isu_email_guard_enabled() -> bool:
    try:
        from django.core.cache import cache
        hit = cache.get("caufa_isu_guard")
        if isinstance(hit, bool):
            return hit
    except Exception:
        cache = None
    row = SystemSetting.objects.filter(setting_key=ISU_EMAIL_GUARD_KEY).first()
    val = True if row is None else (row.setting_value or "").strip().lower() in _TRUTHY
    try:
        cache.set("caufa_isu_guard", val, 60)
    except Exception:
        pass
    return val


def set_isu_email_guard_enabled(enabled: bool) -> None:
    SystemSetting.objects.update_or_create(
        setting_key=ISU_EMAIL_GUARD_KEY,
        defaults={"setting_value": "true" if enabled else "false"},
    )
    try:
        from django.core.cache import cache
        cache.delete("caufa_isu_guard")
    except Exception:
        pass


def is_membership_duplicate_email_allowed() -> bool:
    """Whether member enrollment may reuse an email already present on another
    member / officer account (controlled by the Superadmin toggle)."""
    try:
        from django.core.cache import cache as _c2
        hit2 = _c2.get("caufa_dup_email_allowed")
        if isinstance(hit2, bool):
            return hit2
    except Exception:
        _c2 = None
    row = SystemSetting.objects.filter(
        setting_key=MEMBERSHIP_ALLOW_DUPLICATE_EMAIL_KEY
    ).first()
    val = False if row is None else (row.setting_value or "").strip().lower() in _TRUTHY
    try:
        _c2.set("caufa_dup_email_allowed", val, 60)
    except Exception:
        pass
    return val


def set_membership_duplicate_email_allowed(enabled: bool) -> None:
    SystemSetting.objects.update_or_create(
        setting_key=MEMBERSHIP_ALLOW_DUPLICATE_EMAIL_KEY,
        defaults={"setting_value": "true" if enabled else "false"},
    )
    try:
        from django.core.cache import cache
        cache.delete("caufa_dup_email_allowed")
    except Exception:
        pass


def isu_email_guard_context(request):
    return {
        "isu_email_guard_enabled": is_isu_email_guard_enabled(),
        "membership_allow_duplicate_email": is_membership_duplicate_email_allowed(),
    }
