"""Wipe all FINANCIAL transaction tables, preserving reference data.

EXEMPT (never touched):
  - Officer accounts: officer_user, officer_profile, access_session
  - Members & relatives: member, claimant, member_registration_request
  - Categories & ranks: category, announcement_category, event_type,
    position_rank, position_category, department
  - Everything else (CMS content, logs, settings, certificates, …)

WIPED (money-movement records + their attachments/workflow rows):
  monthly_dues, member_ledger, membership_fee,
  medical_aid, death_aid,
  contribution, aid_tracking_post, aid_set_asides,
  fund_transaction,
  payroll_batch, payroll_deduction,
  monthly_assessments, monthly_assessment_documents, assessment_items,
  member_assessments, member_catchup_dues, member_assessment_allocations,
  workflow_logs,
  salary_deduction_exemption,
  transaction_verification, transaction_archive,
  audit_findings_report, organization_fund_report,
  financial_document_archive, supporting_proof

Optional follow-ups:
  --refill-membership-fees
      After the wipe, record one Paid membership fee for every member that
      has no fee row and book the matching FundTransaction inflow. This
      mirrors the Treasurer's direct-entry behavior: the fee is already
      recorded when the member is enrolled, so it is not left
      Pending/Unpaid and no approval-queue row is created.
  --clear-financial-fingerprints
      Delete UploadFingerprint rows for the financial tables that were just
      wiped, so the same slip/proof images can be uploaded again later.
      Non-financial document fingerprints are preserved.

Usage:
    python manage.py clean_transactions --dry-run   # preview counts only
    python manage.py clean_transactions --yes       # wipe without prompting
    python manage.py clean_transactions             # prompts for YES

    # Wipe, clear financial fingerprints, and restore Paid membership fees:
    python manage.py clean_transactions --yes \
        --clear-financial-fingerprints --refill-membership-fees
"""
from django.core.management.base import BaseCommand
from django.db import connection, transaction
from django.db.models import Q
from django.utils import timezone

# Explicit wipe list: ONLY financial transaction tables. Anything not listed
# here is preserved, no matter what.
WIPE_TABLES = [
    # Dues / ledger / fees
    "monthly_dues",
    "member_ledger",
    "membership_fee",
    # Aid claims (claimant relatives are EXEMPT and untouched)
    "medical_aid",
    "death_aid",
    # Aid collection / contributions / set-asides
    "contribution",
    "aid_tracking_post",
    "aid_set_asides",
    # Fund movement
    "fund_transaction",
    # Payroll
    "payroll_batch",
    "payroll_deduction",
    # Monthly assessment workflow
    "monthly_assessments",
    "monthly_assessment_documents",
    "assessment_items",
    "member_assessments",
    "member_catchup_dues",
    "member_assessment_allocations",
    "workflow_logs",
    # Exemptions / verifications / archives
    "salary_deduction_exemption",
    "transaction_verification",
    "transaction_archive",
    # Financial reports & supporting attachments
    "audit_findings_report",
    "organization_fund_report",
    "financial_document_archive",
    "supporting_proof",
]

# Fingerprint source values / stored-path prefixes that belong to the financial
# upload tables above. Document and bylaws fingerprints are deliberately kept.
FINANCIAL_FINGERPRINT_SOURCES = {
    "supporting_proof",
    "financial_document_archive",
    "transaction_verification",
    "monthly_assessment_document",
}
FINANCIAL_FINGERPRINT_PREFIXES = (
    "secure_uploads/assessment_documents/",
    "secure_uploads/supporting_proofs/",
    "secure_uploads/other_transactions/",
    "secure_uploads/evidence/",
    "supporting_proofs/",
)


class Command(BaseCommand):
    help = (
        "Delete ALL financial transactions (dues, aids, contributions, "
        "payroll, assessments, fund ledger). Preserves officer accounts, "
        "members & relatives, categories & ranks."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Show per-table row counts without deleting anything.",
        )
        parser.add_argument(
            "--yes",
            action="store_true",
            help="Skip the interactive YES confirmation.",
        )
        parser.add_argument(
            "--refill-membership-fees",
            action="store_true",
            help=(
                "After wiping, create one Paid membership-fee record for every "
                "member that has none and book its FundTransaction inflow "
                "(direct-entry baseline, no approval queue)."
            ),
        )
        parser.add_argument(
            "--clear-financial-fingerprints",
            action="store_true",
            help=(
                "Delete UploadFingerprint rows for the wiped financial uploads "
                "so the same images can be reused. Non-financial fingerprints stay."
            ),
        )

    def _financial_fingerprints(self):
        from core_system.models import UploadFingerprint

        query = Q(source__in=FINANCIAL_FINGERPRINT_SOURCES)
        for prefix in FINANCIAL_FINGERPRINT_PREFIXES:
            query |= Q(stored_path__startswith=prefix)
        return UploadFingerprint.objects.filter(query)

    def _refill_membership_fees(self, *, dry_run=False):
        from core_system.constants.policy_constants import get_membership_fee_amount
        from core_system.models import (
            FundTransaction,
            Member,
            MembershipFee,
            OfficerUser,
        )

        members = Member.objects.exclude(
            member_id_PK__in=MembershipFee.objects.values("member_id_FK")
        ).order_by("member_id_PK")
        count = members.count()

        if dry_run:
            self.stdout.write(
                f"  membership_fee (refill): {count} Paid record(s) and "
                f"{count} FundTransaction inflow(s) would be created"
            )
            return

        if not count:
            self.stdout.write("  membership_fee (refill): every member already has a fee record")
            return

        system_officer, _ = OfficerUser.objects.get_or_create(
            username="system_backfill",
            defaults={
                "full_name": "System Backfill",
                "password_hash": "",
                "role": "System",
                "account_status": "Inactive",
            },
        )
        today = timezone.localdate()
        stamp = today.strftime("%Y%m%d")
        amount = str(get_membership_fee_amount())
        created = 0
        with transaction.atomic():
            for member in members.iterator():
                fee = MembershipFee.objects.create(
                    member_id_FK=member,
                    # Receipt is unique per member, so the backfill stays idempotent.
                    receipt_number=f"SYS-BACKFILL-{member.member_id_PK}-{stamp}",
                    amount=amount,
                    payment_method="Unknown",
                    payment_status="Paid",
                    payment_date=member.date_joined or today,
                    recorded_by_user_id_FK=system_officer,
                )
                # Direct enrollment books the fee into the fund immediately.
                # Without this row the fee is "Paid" but the Fund Overview is 0.
                FundTransaction.objects.create(
                    direction="inflow",
                    amount=amount,
                    source_type="membership_fee",
                    source_id=fee.fee_id_PK,
                    description=f"{member.full_name} (Membership Fee)",
                    reference_number=fee.receipt_number,
                    recorded_by_user_id_FK=system_officer,
                )
                created += 1
        self.stdout.write(
            f"  membership_fee (refill): {created} Paid record(s) and "
            f"{created} FundTransaction inflow(s) created"
        )

    def _existing_tables(self):
        with connection.cursor() as cursor:
            cursor.execute("SHOW TABLES;")
            return {row[0].lower() for row in cursor.fetchall()}

    def _counts(self, tables):
        counts = {}
        with connection.cursor() as cursor:
            for table in tables:
                cursor.execute(f"SELECT COUNT(*) FROM `{table}`;")
                counts[table] = cursor.fetchone()[0]
        return counts

    def handle(self, *args, **options):
        dry_run = options["dry_run"]
        existing = self._existing_tables()
        targets = [t for t in WIPE_TABLES if t in existing]
        missing = [t for t in WIPE_TABLES if t not in existing]

        counts = self._counts(targets) if targets else {}
        total = sum(counts.values())

        self.stdout.write("---- CLEAN TRANSACTIONS (financial only) ----")
        for table in targets:
            self.stdout.write(f"  {table}: {counts[table]} rows")
        for table in missing:
            self.stdout.write(f"  {table}: table not found, skipped")
        self.stdout.write(f"TOTAL rows to delete: {total}")
        self.stdout.write(
            "EXEMPT (preserved): officer accounts, members & relatives, "
            "categories & ranks, and all other tables."
        )
        financial_fingerprints = 0
        if options["clear_financial_fingerprints"]:
            financial_fingerprints = self._financial_fingerprints().count()
            self.stdout.write(
                f"  upload_fingerprints (financial only): {financial_fingerprints} rows to delete"
            )
        if options["refill_membership_fees"]:
            self._refill_membership_fees(dry_run=True)

        if dry_run:
            self.stdout.write(self.style.WARNING("Dry run — nothing deleted."))
            return

        if not options["yes"]:
            confirm = input('Type YES to permanently delete the rows above: ').strip()
            if confirm != "YES":
                self.stdout.write(self.style.WARNING("Aborted — nothing deleted."))
                return

        with connection.cursor() as cursor:
            cursor.execute("SET FOREIGN_KEY_CHECKS = 0;")
            try:
                for table in targets:
                    # TRUNCATE also resets AUTO_INCREMENT so IDs restart at 1.
                    cursor.execute(f"TRUNCATE TABLE `{table}`;")
                    self.stdout.write(f"[WIPED] {table} ({counts[table]} rows)")
            finally:
                cursor.execute("SET FOREIGN_KEY_CHECKS = 1;")

        if options["clear_financial_fingerprints"]:
            deleted, _ = self._financial_fingerprints().delete()
            self.stdout.write(
                f"[WIPED] upload_fingerprints (financial only) ({deleted} rows)"
            )
        if options["refill_membership_fees"]:
            self._refill_membership_fees()

        self.stdout.write(self.style.SUCCESS(
            f"\nDone. {total} transaction rows deleted; "
            "officers, members/relatives, categories/ranks preserved."
        ))
