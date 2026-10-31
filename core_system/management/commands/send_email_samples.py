from __future__ import annotations

import time
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_email
from django.core.exceptions import ValidationError
from django.template import Context, Engine
from django.utils import timezone

from core_system.constants.policy_constants import (
    get_membership_fee_amount,
    get_monthly_dues_amount,
)
from core_system.email_killswitch import is_email_sending_enabled
from core_system.models import DEATH_AID_CONTRIBUTION_MAPPING, MEDICAL_AID_CONTRIBUTION_AMOUNT
from core_system.services.email_service import send_html_email

DEFAULT_RECIPIENT = "fredcantcorner@gmail.com"
DEFAULT_SUBJECT_PREFIX = "[SAMPLE] "


def _money(value) -> str:
    return f"{float(value):,.2f}"


def _base_context() -> dict:
    base_url = (getattr(settings, "BASE_URL", "") or "http://localhost:8000").rstrip("/")
    now = timezone.localtime(timezone.now())
    return {
        "member_name": "Juan Dela Cruz",
        "recipient_name": "Juan Dela Cruz",
        "full_name": "Juan Dela Cruz",
        "email": "juan.delacruz@example.com",
        "username": "juan.delacruz",
        "date_joined": "October 27, 2026",
        "department": "College of Computing and Information Sciences",
        "position": "Instructor I",
        "membership_type": "Regular Member",
        "membership_category": "Regular Member",
        "monthly_dues_amount": get_monthly_dues_amount(),
        "membership_fee_amount": get_membership_fee_amount(),
        "generated_password": "ISUCauFA_261027",
        "old_member": False,
        "login_url": f"{base_url}/login/",
        "officer_contact": "treasurer@isucaufa-fms.online",
        "aid_type": "Medical Aid",
        "aid_label": "Medical Aid",
        "beneficiary_name": "Maria Santos",
        "custom_message": "Please coordinate with the Treasurer's Office if you need assistance.",
        "expected_amount": "250.00",
        "paid_amount": "50.00",
        "outstanding_amount": "200.00",
        "target_month": "October 2026",
        "auditor_name": "Auditor Ana Reyes",
        "requesting_member_name": "Maria Santos",
        "requesting_member": "Maria Santos",
        "contribution_amount": "250.00",
        "deduction_amount": "1,250.00",
        "deduction_type": "Medical Aid Contribution",
        "amount": "1,250.00",
        "approval_date": "October 27, 2026",
        "completion_date": "October 27, 2026",
        "release_date": "October 27, 2026",
        "submission_date": "October 27, 2026",
        "update_date": "October 27, 2026",
        "issue_date": "October 27, 2026",
        "event_date": "October 20, 2026",
        "posted_date": "October 27, 2026",
        "expiry_date": "November 15, 2026",
        "response_date": "October 27, 2026",
        "request_date": "October 27, 2026",
        "changed_at": now,
        "released_at": "October 27, 2026 10:30 AM",
        "when": now.strftime("%b %d, %Y %I:%M %p"),
        "status": "Approved",
        "action": "Approved",
        "actor": "Auditor",
        "remarks": "All supporting documents verified.",
        "next_step": "Awaiting President approval.",
        "claim_id": "MED-2026-0042",
        "certificate_number": "CERT-2026-0042",
        "event_title": "Annual General Assembly 2026",
        "event_venue": "ISUCauFA, Inc. Campus",
        "announcement_title": "Schedule of Monthly Dues Collection",
        "announcement_category": "Finance",
        "announcement_description": "Monthly dues for October 2026 may be settled at the Treasurer's Office.",
        "message": "This is a sample notification from ISUCauFA, Inc.",
        "notification_heading": "General Notification",
        "notification_type": "Notice",
        "receipt_number": "OR-2026-0042",
        "action_url": f"{base_url}/member/",
        "sender_name": "Treasurer Maria Santos",
        "sender_role": "Treasurer",
        "item_label": "Monthly Dues Payment",
        "details": "October 2026 monthly dues — ₱100.00",
        "is_rejected": False,
        "month_label": "October 2026",
        "days_overdue": 15,
        "standard_assessment": 350.00,
        "actual_deducted": 250.00,
        "outstanding_balance": 100.00,
        "total_required": 350.00,
        "payment_status": "partial",
        "breakdown": [],
        "prior_outstanding": 50.00,
        "prior_collected": 0.00,
        "prior_month_label": "September 2026",
        "prior_remaining": 50.00,
        "outstanding": "250.00",
        "changes": [],
        "password_changed": True,
        "security_reset": ["password", "MFA secret", "sessions"],
        "target_name": "Maria Santos",
        "target_role": "Treasurer",
        "target_username": "treasurer.maria",
        "president_name": "President Carlo Reyes",
        "old_name": "Maria Santos",
        "new_name": "Ana Dela Cruz",
        "total_collected": "12,500.00",
        "paid_count": 48,
        "total_count": 50,
        "skipped_count": 2,
        "released_by": "Treasurer Maria Santos",
        "aid_recipient": "Maria Santos",
        "case_suffix": "MED-2026-0042",
        "collected": "12,500.00",
        "set_aside": "3,000.00",
        "what_changed": "network and IP address",
        "from_net": "192.168.1.*",
        "to_net": "10.0.0.*",
        "device": "Chrome on Windows",
        "ip_address": "203.177.0.1",
        "otp_code": "482913",
        "expiry_minutes": 5,
        "new_status": "Under Review",
        "next_stage": "Auditor Review",
        "reason": "Please provide a clearer copy of your supporting document.",
        "employee_id": "ISU-2026-0142",
        "include_employee_id": True,
        "medical_aid_contribution": MEDICAL_AID_CONTRIBUTION_AMOUNT,
        "death_aid_table": [
            ["Member (the member themselves)", DEATH_AID_CONTRIBUTION_MAPPING["member"]],
            ["Spouse (Husband / Wife)", DEATH_AID_CONTRIBUTION_MAPPING["spouse"]],
            ["Parent / Child", DEATH_AID_CONTRIBUTION_MAPPING["parent"]],
            ["Brother / Sister (Sibling)", DEATH_AID_CONTRIBUTION_MAPPING["sibling"]],
        ],
        "action_label": "updated",
        "excluded": False,
        "month_covered": "October 2026",
        "treasurer_name": "Treasurer Maria Santos",
    }


def _sample(key: str, subject: str, template: str, **context) -> dict:
    return {
        "key": key,
        "subject": subject,
        "template": f"emails/{template}",
        "context": {**_base_context(), **context},
    }


def _samples() -> list[dict]:
    deduction_breakdown = [
        {
            "purpose": "Monthly Dues — October 2026",
            "recipient": "",
            "required": 100.00,
            "applied": 100.00,
            "remaining": 0.00,
        },
        {
            "purpose": "Medical Aid Contribution",
            "recipient": "Maria Santos",
            "required": 250.00,
            "applied": 150.00,
            "remaining": 100.00,
        },
    ]
    reminder_breakdown = [
        {
            "purpose": "Monthly Dues — October 2026",
            "recipient": "",
            "required": 100.00,
            "applied": 100.00,
            "remaining": 0.00,
        },
        {
            "purpose": "Medical Aid Contribution",
            "recipient": "Maria Santos",
            "required": 250.00,
            "applied": 150.00,
            "remaining": 100.00,
        },
        {
            "purpose": "Carried-over balance from September 2026",
            "recipient": "",
            "required": 50.00,
            "applied": 0.00,
            "remaining": 50.00,
        },
    ]
    outstanding_breakdown = [
        {
            "purpose": "Monthly Dues — October 2026",
            "recipient": "",
            "required": Decimal("100.00"),
            "applied": Decimal("100.00"),
            "remaining": Decimal("0.00"),
        },
        {
            "purpose": "Medical Aid Contribution",
            "recipient": "Maria Santos",
            "required": Decimal("250.00"),
            "applied": Decimal("100.00"),
            "remaining": Decimal("150.00"),
        },
        {
            "purpose": "Carried-over balance from September 2026",
            "recipient": "",
            "required": Decimal("50.00"),
            "applied": Decimal("0.00"),
            "remaining": Decimal("50.00"),
        },
    ]
    return [
        _sample(
            "member-added",
            "Welcome to ISUCauFA, Inc. – Membership Registration Confirmed",
            "member_added.html",
        ),
        _sample(
            "welcome-member",
            "Welcome to ISUCauFA, Inc. – Membership Details",
            "welcome_member.html",
        ),
        _sample(
            "registration-received",
            "Registration Received – ISUCauFA, Inc. Membership",
            "registration_received.html",
        ),
        _sample(
            "registration-status-update",
            "Registration Update – ISUCauFA, Inc.",
            "registration_status_update.html",
        ),
        _sample(
            "registration-returned",
            "Registration Returned for Revision – ISUCauFA, Inc.",
            "registration_returned.html",
        ),
        _sample(
            "registration-rejected",
            "Registration Status – ISUCauFA, Inc.",
            "registration_rejected.html",
        ),
        _sample(
            "create-member-received",
            "Member Profile Submitted – ISUCauFA, Inc.",
            "create_member_received.html",
        ),
        _sample(
            "create-member-status-update",
            "Membership Profile Update – ISUCauFA, Inc.",
            "create_member_status_update.html",
        ),
        _sample(
            "create-member-returned",
            "Membership Profile Returned for Revision – ISUCauFA, Inc.",
            "create_member_returned.html",
        ),
        _sample(
            "create-member-rejected",
            "Membership Profile Status – ISUCauFA, Inc.",
            "create_member_rejected.html",
        ),
        _sample(
            "create-member-approved",
            "Membership Approved – ISUCauFA, Inc.",
            "create_member_approved.html",
        ),
        _sample(
            "aid-processing",
            "Notice of Aid Processing",
            "aid_processing_notice.html",
            excluded=True,
        ),
        _sample(
            "aid-bulk-contribution",
            "Notice of Active Member Contribution",
            "aid_bulk_contribution_notice.html",
        ),
        _sample(
            "aid-contribution-reminder",
            "ISUCauFA, Inc. — Friendly Reminder: Outstanding Medical Aid Contribution (₱200.00)",
            "aid_contribution_reminder.html",
        ),
        _sample(
            "aid-file-expedite",
            "Urgent: Aid Filing Request",
            "aid_file_expedite.html",
        ),
        _sample(
            "aid-released",
            "Aid Release Notice",
            "aid_released.html",
            payout_amount="5,000.00",
        ),
        _sample(
            "announcement",
            "New Announcement: Schedule of Monthly Dues Collection",
            "announcement_notification.html",
        ),
        _sample(
            "attendance-completed",
            "Your Certificate of Attendance - Annual General Assembly 2026",
            "attendance_completed.html",
        ),
        _sample(
            "certificate-notification",
            "Your Certificate of Attendance - Annual General Assembly 2026",
            "certificate_notification.html",
        ),
        _sample(
            "claim-approved-legacy",
            "Claim Approved – ISUCauFA, Inc.",
            "claim_approved.html",
        ),
        _sample(
            "claim-approved-returned",
            "Claim Status Update – ISUCauFA, Inc.",
            "claim_approved_returned.html",
        ),
        _sample(
            "claim-completed",
            "Claim Completed – ISUCauFA, Inc.",
            "claim_completed.html",
        ),
        _sample(
            "claim-submitted",
            "Claim Submitted – ISUCauFA, Inc.",
            "claim_submitted.html",
        ),
        _sample(
            "claim-update",
            "Claim Update – ISUCauFA, Inc.",
            "claim_update.html",
            status="Verified - Sent to President",
        ),
        _sample(
            "contribution-recorded",
            "ISUCauFA, Inc.: Contribution Recorded",
            "contribution_recorded.html",
        ),
        _sample(
            "contribution-thank-you",
            "Thank You for Your Medical Aid Contribution – ISUCauFA, Inc.",
            "contribution_thank_you.html",
        ),
        _sample(
            "dues-reminder",
            "Monthly Dues Reminder - October 2026",
            "dues_reminder.html",
            month_label="September 2026",
            message=(
                "Our records show that your monthly dues for September 2026 remain unpaid. "
                "Please settle your balance at the Treasurer's Office."
            ),
        ),
        _sample(
            "email-change-otp",
            "CAUFA Email Change Verification",
            "email_change_otp.html",
        ),
        _sample(
            "exemption-request",
            "ISUCauFA, Inc.: Monthly Dues Exemption Request",
            "exemption_request.html",
        ),
        _sample(
            "exemption-response",
            "ISUCauFA, Inc.: Monthly Dues Exemption Response",
            "exemption_response.html",
            remarks="Your exemption request has been approved.",
        ),
        _sample(
            "finance-item-returned",
            "Returned for Revision – ISUCauFA, Inc.",
            "finance_item_returned.html",
        ),
        _sample(
            "generic-notification",
            "ISUCauFA, Inc.: General Notification",
            "generic_notification.html",
        ),
        _sample(
            "member-deduction-notice",
            "Account Deduction Notice - Medical Aid Contribution",
            "member_deduction_notice.html",
        ),
        _sample(
            "membership-approved",
            "ISUCauFA, Inc.: Membership Approved",
            "membership_approved.html",
        ),
        _sample(
            "mfa-challenge",
            "CAUFA MFA Verification Code",
            "mfa_challenge.html",
        ),
        _sample(
            "midterm-turnover",
            "Mid-term officer change: Treasurer (Ana Dela Cruz)",
            "midterm_turnover_notice.html",
        ),
        _sample(
            "monthly-deduction-notice",
            "ISUCauFA, Inc. — Partial Deduction Notice (October 2026)",
            "monthly_deduction_notice.html",
            actual_deducted=250.00,
            outstanding_balance=100.00,
            total_required=350.00,
            breakdown=deduction_breakdown,
        ),
        _sample(
            "monthly-deduction-reminder",
            "ISUCauFA, Inc. - Friendly Reminder: Outstanding Balance for October 2026",
            "monthly_deduction_reminder.html",
            actual_deducted=250.00,
            outstanding_balance=150.00,
            prior_outstanding=50.00,
            prior_collected=0.00,
            prior_remaining=50.00,
            breakdown=reminder_breakdown,
            custom_message="Please settle the remaining balance with the Treasurer's Office.",
            auditor_name="Auditor Ana Reyes",
        ),
        _sample(
            "monthly-deduction-update",
            "ISUCauFA, Inc.: Monthly Deduction Update",
            "monthly_deduction_update.html",
            message="Your October 2026 monthly deduction has been updated.",
            receipt_number="OR-2026-0042",
        ),
        _sample(
            "monthly-dues-approved",
            "ISUCauFA, Inc.: Payment Approved",
            "monthly_dues_approved.html",
            amount="100.00",
            month_covered="October 2026",
        ),
        _sample(
            "officer-account-action",
            "President updated officer account (Treasurer — Maria Santos)",
            "officer_account_action.html",
            changes=[
                {"label": "Email", "old": "maria.old@example.com", "new": "maria.santos@example.com"},
                {"label": "Role", "old": "Auditor", "new": "Treasurer"},
            ],
        ),
        _sample(
            "outstanding-reminder",
            "ISUCauFA, Inc.: Outstanding Reminder",
            "outstanding_reminder.html",
            outstanding=Decimal("250.00"),
            prior_outstanding=Decimal("50.00"),
            prior_collected=Decimal("0.00"),
            prior_remaining=Decimal("50.00"),
            breakdown=outstanding_breakdown,
            total_required=Decimal("400.00"),
            actual_deducted=Decimal("150.00"),
            outstanding_balance=Decimal("250.00"),
        ),
        _sample(
            "payment-reminder",
            "ISUCauFA, Inc.: Payment Reminder",
            "payment_reminder.html",
            payment_type="Medical Aid Contribution",
            amount="250.00",
            target_month="October 2026",
        ),
        _sample(
            "release-notification",
            "Release Completed — Medical Aid for Juan Dela Cruz",
            "release_notification.html",
        ),
        _sample(
            "zt-network-change",
            "CAUFA Security Check: Did You Change Networks?",
            "zt_network_change.html",
        ),
        _sample(
            "zt-new-login",
            "CAUFA Security Alert: New Sign-In to Your Account",
            "zt_new_login.html",
        ),
        _sample(
            "zt-security-notice",
            "ISUCauFA, Inc.: Quick Security Notice",
            "zt_security_notice.html",
            message="We noticed a sign-in from a new device. If this was you, no action is needed.",
        ),
    ]


class Command(BaseCommand):
    help = (
        "Send one sample of every non-report email template to a single address "
        "for visual review. Treasurer report-management templates are excluded."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--to",
            default=DEFAULT_RECIPIENT,
            help=f"Recipient address for all samples (default: {DEFAULT_RECIPIENT}).",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Render and validate every sample without sending email.",
        )
        parser.add_argument(
            "--only",
            action="append",
            default=None,
            help="Send only these sample keys; repeat for multiple keys.",
        )
        parser.add_argument(
            "--prefix",
            default=DEFAULT_SUBJECT_PREFIX,
            help=f"Subject prefix (default: {DEFAULT_SUBJECT_PREFIX!r}).",
        )
        parser.add_argument(
            "--delay",
            type=float,
            default=0.5,
            help="Seconds to wait between sends (default: 0.5).",
        )
        parser.add_argument(
            "--list",
            action="store_true",
            help="List available sample keys and exit.",
        )

    def handle(self, *args, **options):
        samples = _samples()
        if options["list"]:
            for sample in samples:
                self.stdout.write(f"{sample['key']}: {sample['template']}")
            return

        only = set(options["only"] or [])
        if only:
            samples = [sample for sample in samples if sample["key"] in only]
            missing = sorted(only - {sample["key"] for sample in samples})
            if missing:
                raise CommandError(f"Unknown sample key(s): {', '.join(missing)}")

        recipient = (options["to"] or "").strip()
        try:
            validate_email(recipient)
        except ValidationError as exc:
            raise CommandError(f"Invalid recipient address: {recipient}") from exc

        if not options["dry_run"] and not is_email_sending_enabled():
            raise CommandError("Email kill switch is OFF; refusing to send samples.")

        failures = self._validate_templates(samples)
        if failures:
            detail = "\n".join(f"- {key}: {error}" for key, error in failures)
            raise CommandError(f"Sample template validation failed:\n{detail}")

        if options["dry_run"]:
            for sample in samples:
                self.stdout.write(f"[DRY RUN] {sample['key']} -> {sample['template']}")
            self.stdout.write(
                self.style.SUCCESS(
                    f"Validated {len(samples)} sample(s) for {recipient}; nothing sent."
                )
            )
            return

        sent = 0
        failed = []
        for index, sample in enumerate(samples, start=1):
            subject = f"{options['prefix']}{sample['subject']}"
            ok = send_html_email(
                subject=subject,
                recipient_list=[recipient],
                html_template=sample["template"],
                context=sample["context"],
            )
            if ok:
                sent += 1
                self.stdout.write(
                    f"[{index}/{len(samples)}] sent {sample['key']} -> {sample['template']}"
                )
            else:
                failed.append(sample["key"])
                self.stdout.write(
                    self.style.ERROR(
                        f"[{index}/{len(samples)}] FAILED {sample['key']} -> {sample['template']}"
                    )
                )
            if index < len(samples) and options["delay"] > 0:
                time.sleep(options["delay"])

        if failed:
            raise CommandError(
                f"Sent {sent}/{len(samples)} sample(s); failed: {', '.join(failed)}"
            )
        self.stdout.write(
            self.style.SUCCESS(f"Sent {sent} sample email(s) to {recipient}.")
        )

    def _validate_templates(self, samples: list[dict]) -> list[tuple[str, str]]:
        template_dir = Path(settings.BASE_DIR) / "templates"
        engine = Engine(
            dirs=[str(template_dir)],
            app_dirs=True,
            string_if_invalid="<<MISSING:%s>>",
        )
        failures = []
        for sample in samples:
            try:
                rendered = engine.get_template(sample["template"]).render(Context(sample["context"]))
            except Exception as exc:
                failures.append((sample["key"], f"{type(exc).__name__}: {exc}"))
                continue
            missing = sorted(set(__import__("re").findall(r"<<MISSING:([^>]+)>>", rendered)))
            if missing:
                failures.append(
                    (sample["key"], "missing context: " + ", ".join(missing))
                )
        return failures
