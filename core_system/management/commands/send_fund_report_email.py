from django.core.management.base import BaseCommand, CommandError

from core_system.fund_report_views import _send_fund_report_email
from core_system.models import OrganizationFundReport


class Command(BaseCommand):
    help = (
        "Email an approved fund report with its PDF attached. Use --email to "
        "restrict a resend to specific addresses; omit it to email all "
        "eligible members."
    )

    def add_arguments(self, parser):
        parser.add_argument("--report-id", type=int, required=True)
        parser.add_argument(
            "--email",
            action="append",
            dest="emails",
            default=None,
            help=(
                "Send only to this address; repeat for multiple addresses. "
                "Omit to email all eligible members."
            ),
        )

    def handle(self, *args, **options):
        report_id = options["report_id"]
        report = (
            OrganizationFundReport.objects
            .select_related("prepared_by_user_id_FK")
            .filter(pk=report_id)
            .first()
        )
        if report is None:
            raise CommandError(f"Fund report {report_id} was not found.")
        if report.report_status != "Approved":
            raise CommandError(
                f"Fund report {report_id} is {report.report_status}; only "
                "Approved reports can be emailed."
            )

        sent = _send_fund_report_email(
            report,
            recipient_emails=options.get("emails"),
        )
        if not sent:
            raise CommandError("No report emails were sent.")

        self.stdout.write(
            self.style.SUCCESS(
                f"Sent fund report {report_id} to {sent} recipient(s)."
            )
        )
