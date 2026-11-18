"""Demo-mode email backend: routes ALL outbound mail to a single inbox.

Subclasses ``FallbackSMTPBackend`` and rewrites every recipient (to / cc /
bcc) to the demo recipient when the ``email_demo_mode`` SystemSetting is
``on``. Safe to leave installed: when demo mode is off it behaves exactly
like the wrapped backend, and when the normal ``manage.py`` entry point is
used the demo backend is never loaded at all.

No existing files are modified. Activate with::

    python manage.py email_demo_mode --on --recipient frederick@example.com
    python manage_demo.py runserver

Deactivate with::

    python manage.py email_demo_mode --off
    python manage.py runserver
"""

import logging

from django.core.mail.message import EmailMessage, EmailMultiAlternatives

from core_system.email_backends import FallbackSMTPBackend

logger = logging.getLogger(__name__)

DEMO_MODE_KEY = "email_demo_mode"
DEMO_RECIPIENT_KEY = "email_demo_recipient"

_TRUTHY = {"true", "1", "yes", "on"}


def _demo_settings():
    """Return (enabled: bool, recipient: str | None) from SystemSetting."""
    from core_system.models import SystemSetting

    try:
        mode_row = SystemSetting.objects.filter(
            setting_key=DEMO_MODE_KEY
        ).first()
        rec_row = SystemSetting.objects.filter(
            setting_key=DEMO_RECIPIENT_KEY
        ).first()
    except Exception:
        return False, None

    enabled = bool(
        mode_row
        and str(mode_row.setting_value or "").strip().lower() in _TRUTHY
    )
    recipient = (rec_row.setting_value or "").strip() if rec_row else None
    return enabled, recipient


def _rewrite_recipients(message, recipient):
    """Rewrite to/cc/bcc on a single EmailMessage in place."""
    if recipient:
        message.to = [recipient]
        message.cc = []
        message.bcc = []
    return message


class DemoEmailBackend(FallbackSMTPBackend):
    """SMTP backend that force-routes all mail to one demo inbox when enabled."""

    def send_messages(self, email_messages):
        if not email_messages:
            return 0

        enabled, recipient = _demo_settings()
        if enabled and recipient:
            rewritten = []
            for message in email_messages:
                if isinstance(message, (EmailMessage, EmailMultiAlternatives)):
                    _rewrite_recipients(message, recipient)
                    rewritten.append(message)
                else:
                    rewritten.append(message)
            logger.warning(
                "DEMO EMAIL MODE ON — rerouting %d message(s) to %s",
                len(rewritten),
                recipient,
            )
            email_messages = rewritten

        return super().send_messages(email_messages)
