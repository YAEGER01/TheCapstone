"""Global kill switch for Cloudflare Turnstile (all logins).

Single SystemSetting row (``turnstile_enabled``) gates whether the login page
renders and validates the Turnstile widget:

- ON (default): Turnstile renders and validates normally (when site/secret
  keys are configured and the host is not localhost/private LAN).
- OFF: Turnstile is bypassed entirely — the login page omits the widget and
  the server skips token validation. The offline proof-of-work bot check
  (``core_system/offline_botcheck.py``) remains available as the bot
  protection, so the system is never left completely open to automated login
  scraping.

Fail-open: when the table/row is missing, callers behave exactly as before
(the Django-settings-based logic in ``core_system/turnstile.py``) until a
Superadmin explicitly flips the switch OFF.
"""

TURNSTILE_ENABLED_KEY = "turnstile_enabled"

_TRUTHY = {"true", "1", "yes", "on"}
_FALSY = {"false", "0", "no", "off"}


def _read_raw_setting() -> str | None:
    from core_system.models import SystemSetting

    row = SystemSetting.objects.filter(setting_key=TURNSTILE_ENABLED_KEY).first()
    if row is None:
        return None
    return (row.setting_value or "").strip().lower()


def is_turnstile_enabled_via_setting() -> bool | None:
    """None when the Superadmin has not explicitly overridden (use settings),
    True when explicitly ON, False when explicitly OFF."""
    try:
        raw = _read_raw_setting()
    except Exception:
        return None
    if raw is None or raw == "":
        return None
    if raw in _FALSY:
        return False
    if raw in _TRUTHY:
        return True
    return None


def set_turnstile_enabled(enabled: bool) -> None:
    from core_system.models import SystemSetting

    SystemSetting.objects.update_or_create(
        setting_key=TURNSTILE_ENABLED_KEY,
        defaults={"setting_value": "true" if enabled else "false"},
    )
