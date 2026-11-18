"""Toggle demo-email mode on / off without editing any existing files.

Examples::

    # Enable demo mode: all mail -> Frederick's inbox
    python manage.py email_demo_mode --on --recipient frederick@example.com

    # Disable demo mode: mail goes to real recipients again
    python manage.py email_demo_mode --off

    # Check current state
    python manage.py email_demo_mode --status
"""

from django.core.management.base import BaseCommand

from core_system.email_demo_backend import (
    DEMO_MODE_KEY,
    DEMO_RECIPIENT_KEY,
)

_TRUTHY = {"true", "1", "yes", "on"}


class Command(BaseCommand):
    help = "Enable/disable demo email mode (routes all mail to one inbox)."

    def add_arguments(self, parser):
        group = parser.add_mutually_exclusive_group(required=True)
        group.add_argument(
            "--on",
            action="store_true",
            help="Enable demo mode.",
        )
        group.add_argument(
            "--off",
            action="store_true",
            help="Disable demo mode.",
        )
        group.add_argument(
            "--status",
            action="store_true",
            help="Show current demo-mode state.",
        )
        parser.add_argument(
            "--recipient",
            type=str,
            default="frederick.madayag@example.com",
            help="Email address all mail is rerouted to in demo mode.",
        )

    def handle(self, *args, **options):
        from core_system.models import SystemSetting

        if options["status"]:
            mode = SystemSetting.objects.filter(
                setting_key=DEMO_MODE_KEY
            ).first()
            recipient = SystemSetting.objects.filter(
                setting_key=DEMO_RECIPIENT_KEY
            ).first()
            enabled = bool(
                mode
                and str(mode.setting_value or "").strip().lower() in _TRUTHY
            )
            addr = recipient.setting_value if recipient else "(not set)"
            self.stdout.write(
                f"Demo email mode: {'ON' if enabled else 'OFF'}\n"
                f"Demo recipient: {addr}"
            )
            return

        if options["on"]:
            SystemSetting.objects.update_or_create(
                setting_key=DEMO_MODE_KEY,
                defaults={"setting_value": "on"},
            )
            SystemSetting.objects.update_or_create(
                setting_key=DEMO_RECIPIENT_KEY,
                defaults={"setting_value": options["recipient"]},
            )
            self.stdout.write(
                self.style.SUCCESS(
                    f"Demo email mode ON — all mail routed to "
                    f"{options['recipient']}\n"
                    f"Run: python manage_demo.py runserver"
                )
            )
            return

        if options["off"]:
            SystemSetting.objects.update_or_create(
                setting_key=DEMO_MODE_KEY,
                defaults={"setting_value": "off"},
            )
            self.stdout.write(
                self.style.SUCCESS(
                    "Demo email mode OFF — mail goes to real recipients\n"
                    f"Run: python manage.py runserver"
                )
            )
            return
