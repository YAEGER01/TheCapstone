"""Purge financial activity for a covered period while preserving members and fees.

Scope
-----
Rows are selected by the *covered period* (assessment month, dues month,
payroll period, aid claim date), not by the date the row happened to be typed
into the system. This matters for historical imports where January dues may
have been recorded in October.

Preserved by design
-------------------
* ``Member`` rows
* ``MembershipFee`` rows and their ``membership_fee`` fund/ledger postings
* ``GlobalAuditTrail`` (the audit chain is intentionally left intact)

Usage
-----
    python manage.py purge_financial_period --start 2026-01-01 --end 2026-02-28 --dry-run
    python manage.py purge_financial_period --start 2026-01-01 --end 2026-02-28 --yes
"""

from __future__ import annotations

import json
from datetime import date, datetime, time
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.contrib.contenttypes.models import ContentType
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone

from core_system.ledger_utils import NON_BALANCE_TRANSACTION_TYPES
from core_system.models import (
    AidSetAside,
    AidTrackingPost,
    AssessmentItem,
    AssessmentWorkflowLog,
    Claimant,
    Contribution,
    DeathAid,
    FinancialDocumentArchive,
    FundTransaction,
    GlobalAuditTrail,
    MedicalAid,
    Member,
    MemberAssessment,
    MemberAssessmentAllocation,
    MemberCatchupDue,
    MemberLedger,
    MembershipFee,
    MonthlyAssessment,
    MonthlyAssessmentDocument,
    MonthlyDues,
    PayrollBatch,
    PayrollDeduction,
    RevisionLog,
    SalaryDeductionExemption,
    SupportingProof,
    TransactionArchive,
    TransactionVerification,
)


def _parse_date(value: str) -> date:
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError as exc:
        raise CommandError(f"Invalid date {value!r}; use YYYY-MM-DD.") from exc


def _month_keys(start: date, end: date) -> list[str]:
    keys: list[str] = []
    year, month = start.year, start.month
    while (year, month) <= (end.year, end.month):
        keys.append(f"{year:04d}-{month:02d}")
        month += 1
        if month > 12:
            month = 1
            year += 1
    return keys


def _month_labels(start: date, end: date) -> list[str]:
    labels: list[str] = []
    year, month = start.year, start.month
    while (year, month) <= (end.year, end.month):
        labels.append(date(year, month, 1).strftime("%B %Y"))
        month += 1
        if month > 12:
            month = 1
            year += 1
    return labels


class Command(BaseCommand):
    help = (
        "Delete financial activity for a covered period (assessments, dues, aids, "
        "payroll, ledger/fund postings) while preserving members and membership fees."
    )

    def add_arguments(self, parser):
        parser.add_argument("--start", default="2026-01-01", help="First covered date (YYYY-MM-DD).")
        parser.add_argument("--end", default="2026-02-28", help="Last covered date (YYYY-MM-DD).")
        parser.add_argument("--dry-run", action="store_true", help="Report counts and IDs without deleting.")
        parser.add_argument("--yes", action="store_true", help="Skip the confirmation prompt.")
        parser.add_argument(
            "--delete-files",
            action="store_true",
            help="Also delete files attached to the selected records (back them up first).",
        )
        parser.add_argument(
            "--no-recompute-ledger",
            action="store_true",
            help="Do not recompute MemberLedger.balance_after for affected members.",
        )

    def handle(self, *args, **options):
        start = _parse_date(options["start"])
        end = _parse_date(options["end"])
        if start > end:
            raise CommandError("--start must be on or before --end.")

        month_keys = _month_keys(start, end)
        month_labels = _month_labels(start, end)
        # DateTimeField ranges need aware datetimes. MariaDB's CONVERT_TZ()
        # returns NULL when the timezone tables are not loaded, so
        # ``recorded_at__date__range`` silently matches nothing on this setup.
        start_dt = timezone.make_aware(datetime.combine(start, time.min))
        end_dt = timezone.make_aware(datetime.combine(end, time.max))

        # ------------------------------------------------------------------
        # Primary period records
        # ------------------------------------------------------------------
        assessments = MonthlyAssessment.objects.filter(month__range=(start, end))
        assessment_ids = list(assessments.values_list("assessment_id_PK", flat=True))

        member_assessments = MemberAssessment.objects.filter(
            assessment_id_FK__in=assessment_ids
        )
        member_assessment_ids = list(
            member_assessments.values_list("member_assessment_id_PK", flat=True)
        )

        dues_q = (
            Q(month_covered__in=month_keys)
            | Q(month_covered__in=month_labels)
            | Q(payment_date__range=(start, end))
        )
        monthly_dues = MonthlyDues.objects.filter(dues_q)
        dues_ids = list(monthly_dues.values_list("dues_id_PK", flat=True))

        medical = MedicalAid.objects.filter(request_date__range=(start, end))
        medical_ids = list(medical.values_list("medical_aid_id_PK", flat=True))

        death = DeathAid.objects.filter(claim_date__range=(start, end))
        death_ids = list(death.values_list("death_aid_id_PK", flat=True))

        payroll = PayrollBatch.objects.filter(
            payroll_period__in=month_keys + month_labels
        )
        payroll_ids = list(payroll.values_list("batch_id_PK", flat=True))
        payroll_deductions = PayrollDeduction.objects.filter(batch_id_FK__in=payroll_ids)

        exemptions = SalaryDeductionExemption.objects.filter(
            month_covered__in=month_keys + month_labels
        )
        catchups = MemberCatchupDue.objects.filter(month__range=(start, end))

        # ------------------------------------------------------------------
        # Dependent records
        # ------------------------------------------------------------------
        allocations = MemberAssessmentAllocation.objects.filter(
            member_assessment_id_FK__in=member_assessment_ids
        )

        # Aid tracking posts can be triggered by an aid record or by an
        # assessment item (external-aid consolidation).
        post_q = Q(pk__in=[])
        if medical_ids:
            post_q |= Q(source_type="medical_aid", source_id__in=medical_ids)
        if death_ids:
            post_q |= Q(source_type="death_aid", source_id__in=death_ids)
        if assessment_ids:
            post_q |= Q(assessment_item_id_FK__assessment_id_FK__in=assessment_ids)
        posts = AidTrackingPost.objects.filter(post_q)
        post_ids = list(posts.values_list("post_id_PK", flat=True))
        post_archive_ids = list(
            posts.exclude(archive_id_FK__isnull=True).values_list(
                "archive_id_FK_id", flat=True
            )
        )

        contributions = Contribution.objects.filter(aid_tracking_post_id_FK__in=post_ids)
        contribution_ids = list(
            contributions.values_list("contribution_id_PK", flat=True)
        )

        setasides = AidSetAside.objects.filter(
            Q(member_assessment_id_FK__in=member_assessment_ids)
            | Q(aid_tracking_post_id_FK__in=post_ids)
        )

        archive_q = Q(pk__in=[])
        if medical_ids:
            archive_q |= Q(transaction_type="medical_aid", record_id__in=medical_ids)
        if death_ids:
            archive_q |= Q(transaction_type="death_aid", record_id__in=death_ids)
        if dues_ids:
            archive_q |= Q(transaction_type="monthly_dues", record_id__in=dues_ids)
        if payroll_ids:
            archive_q |= Q(transaction_type="payroll_batch", record_id__in=payroll_ids)
        if post_archive_ids:
            archive_q |= Q(archive_id_PK__in=post_archive_ids)
        archives = TransactionArchive.objects.filter(archive_q)

        # Supporting proofs are generic FKs; match only the targeted aid rows.
        proof_q = Q(pk__in=[])
        if medical_ids:
            proof_q |= Q(
                content_type=ContentType.objects.get_for_model(MedicalAid),
                object_id__in=medical_ids,
            )
        if death_ids:
            proof_q |= Q(
                content_type=ContentType.objects.get_for_model(DeathAid),
                object_id__in=death_ids,
            )
        proofs = SupportingProof.objects.filter(proof_q)

        verifications = TransactionVerification.objects.filter(
            Q(table_name="monthly_dues", record_id__in=dues_ids)
            | Q(table_name="medical_aid", record_id__in=medical_ids)
            | Q(table_name="death_aid", record_id__in=death_ids)
            | Q(table_name="payroll_batch", record_id__in=payroll_ids)
        )

        financial_docs = FinancialDocumentArchive.objects.filter(
            Q(related_module="monthly_dues", related_record_id__in=dues_ids)
            | Q(related_module="medical_aid", related_record_id__in=medical_ids)
            | Q(related_module="death_aid", related_record_id__in=death_ids)
            | Q(related_module="payroll_batch", related_record_id__in=payroll_ids)
            | Q(related_module="contribution", related_record_id__in=contribution_ids)
        )

        revision_q = Q(pk__in=[])
        for model, ids in (
            (MedicalAid, medical_ids),
            (DeathAid, death_ids),
            (MonthlyDues, dues_ids),
            (MemberAssessment, member_assessment_ids),
            (MonthlyAssessment, assessment_ids),
            (PayrollBatch, payroll_ids),
        ):
            if ids:
                revision_q |= Q(
                    content_type=ContentType.objects.get_for_model(model),
                    object_id__in=ids,
                )
        revisions = RevisionLog.objects.filter(revision_q)

        # Fund postings. Never include membership_fee: that is the preserved
        # membership amount. Always pair source_type with source_id because
        # different source tables can share the same integer IDs.
        fund_q = Q(pk__in=[])
        if member_assessment_ids:
            fund_q |= Q(
                source_type="monthly_dues", source_id__in=member_assessment_ids
            )
            fund_q |= Q(
                source_type__in=("aid_setaside_medical", "aid_setaside_death"),
                source_id__in=member_assessment_ids,
            )
        if dues_ids:
            fund_q |= Q(source_type="monthly_dues", source_id__in=dues_ids)
        if medical_ids:
            fund_q |= Q(source_type="medical_aid", source_id__in=medical_ids)
        if death_ids:
            fund_q |= Q(source_type="death_aid", source_id__in=death_ids)
        if payroll_ids:
            fund_q |= Q(source_type="payroll_batch", source_id__in=payroll_ids)
        if contribution_ids:
            fund_q |= Q(source_type="contribution", source_id__in=contribution_ids)
        if post_ids:
            fund_q |= Q(source_type="aid_post_payment", source_id__in=post_ids)
        # Standalone cash movements are selected by the date they were recorded.
        fund_q |= Q(
            source_type="salary_deduction_remittance",
            recorded_at__range=(start_dt, end_dt),
        )
        fund_q |= Q(
            source_type__in=("other_transaction", "manual_adjustment"),
            recorded_at__range=(start_dt, end_dt),
        )
        fund_transactions = FundTransaction.objects.filter(fund_q)

        ledger_q = Q(pk__in=[])
        if member_assessment_ids:
            ledger_q |= Q(
                reference_type="MemberAssessment",
                reference_id__in=member_assessment_ids,
            )
        if dues_ids:
            ledger_q |= Q(reference_type="MonthlyDues", reference_id__in=dues_ids)
        if medical_ids:
            ledger_q |= Q(reference_type="MedicalAid", reference_id__in=medical_ids)
        if death_ids:
            ledger_q |= Q(reference_type="DeathAid", reference_id__in=death_ids)
        if contribution_ids:
            ledger_q |= Q(
                reference_type="Contribution", reference_id__in=contribution_ids
            )
        ledger_entries = MemberLedger.objects.filter(ledger_q)
        affected_member_ids = list(
            ledger_entries.values_list("member_id_FK_id", flat=True).distinct()
        )

        # Claimants are deleted only when no remaining DeathAid uses them.
        claimant_ids = list(
            death.exclude(claimant_id_FK__isnull=True).values_list(
                "claimant_id_FK_id", flat=True
            )
        )
        remaining_claimant_ids = set(
            DeathAid.objects.filter(claimant_id_FK__in=claimant_ids)
            .exclude(death_aid_id_PK__in=death_ids)
            .values_list("claimant_id_FK_id", flat=True)
        )
        claimants = Claimant.objects.filter(
            claimant_id_PK__in=[
                cid for cid in claimant_ids if cid not in remaining_claimant_ids
            ]
        )

        # ------------------------------------------------------------------
        # Files to remove (only when --delete-files is passed)
        # ------------------------------------------------------------------
        files_to_delete: set[str] = set()
        for doc in MonthlyAssessmentDocument.objects.filter(
            assessment_id_FK__in=assessment_ids
        ):
            if doc.image:
                files_to_delete.add(doc.image.name)
        for proof in proofs:
            if proof.file:
                files_to_delete.add(proof.file.name)
        for doc in financial_docs:
            if doc.file_path:
                files_to_delete.add(doc.file_path)
        for post in posts:
            if post.deduction_sheet:
                files_to_delete.add(post.deduction_sheet.name)
        for verification in verifications:
            if verification.evidence_file_path:
                files_to_delete.add(verification.evidence_file_path)

        # Deletion order matters because of RESTRICT/CASCADE relationships.
        targets = [
            ("member_assessment_allocations", allocations),
            ("aid_set_asides", setasides),
            ("member_ledger_entries", ledger_entries),
            ("fund_transactions", fund_transactions),
            ("transaction_verifications", verifications),
            ("financial_documents", financial_docs),
            ("revision_logs", revisions),
            ("supporting_proofs", proofs),
            ("contributions", contributions),
            ("aid_tracking_posts", posts),
            ("transaction_archives", archives),
            ("payroll_deductions", payroll_deductions),
            ("payroll_batches", payroll),
            ("salary_deduction_exemptions", exemptions),
            ("member_catchup_dues", catchups),
            ("monthly_dues", monthly_dues),
            ("member_assessments", member_assessments),
            ("assessment_items", AssessmentItem.objects.filter(
                assessment_id_FK__in=assessment_ids
            )),
            ("assessment_documents", MonthlyAssessmentDocument.objects.filter(
                assessment_id_FK__in=assessment_ids
            )),
            ("assessment_workflow_logs", AssessmentWorkflowLog.objects.filter(
                assessment_id_FK__in=assessment_ids
            )),
            ("monthly_assessments", assessments),
            ("medical_aid", medical),
            ("death_aid", death),
            ("claimants", claimants),
        ]

        counts = [(name, qs.count()) for name, qs in targets]
        total = sum(count for _, count in counts)

        # ------------------------------------------------------------------
        # Report
        # ------------------------------------------------------------------
        self.stdout.write(
            f"Covered period: {start} through {end} "
            f"({', '.join(month_keys)})"
        )
        self.stdout.write("")
        self.stdout.write("PRESERVED:")
        self.stdout.write(f"  members: {Member.objects.count()}")
        fee_total = MembershipFee.objects.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
        self.stdout.write(
            f"  membership_fee rows: {MembershipFee.objects.count()} "
            f"(PHP {fee_total})"
        )
        fee_fund = FundTransaction.objects.filter(source_type="membership_fee")
        fee_fund_total = fee_fund.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
        self.stdout.write(
            f"  membership_fee fund postings: {fee_fund.count()} "
            f"(PHP {fee_fund_total})"
        )
        self.stdout.write(
            f"  global audit trail rows: {GlobalAuditTrail.objects.count()}"
        )
        self.stdout.write("")
        self.stdout.write("TO DELETE:")
        for name, count in counts:
            self.stdout.write(f"  {name}: {count}")
        self.stdout.write(f"  TOTAL rows selected: {total}")

        fund_before = FundTransaction.get_balance()
        target_fund = fund_transactions.aggregate(
            inflow=Sum("amount", filter=Q(direction="inflow")),
            outflow=Sum("amount", filter=Q(direction="outflow")),
        )
        target_inflow = target_fund["inflow"] or Decimal("0.00")
        target_outflow = target_fund["outflow"] or Decimal("0.00")
        fund_after = fund_before - target_inflow + target_outflow
        self.stdout.write("")
        self.stdout.write(
            f"Fund balance: PHP {fund_before} -> PHP {fund_after} "
            f"(removing inflow {target_inflow}, outflow {target_outflow})"
        )
        if files_to_delete:
            self.stdout.write("")
            self.stdout.write(
                f"Attached files selected: {len(files_to_delete)} "
                f"({'will delete' if options['delete_files'] else 'kept'})"
            )
            for path in sorted(files_to_delete):
                self.stdout.write(f"  {path}")

        if options["dry_run"]:
            self.stdout.write("")
            self.stdout.write(self.style.WARNING("Dry run; nothing deleted."))
            return

        if not options["yes"]:
            answer = input("Type PURGE to permanently delete these rows: ").strip()
            if answer != "PURGE":
                self.stdout.write(self.style.WARNING("Aborted; nothing deleted."))
                return

        manifest_targets = {}
        for (name, qs), (_, count) in zip(targets, counts):
            if not count:
                continue
            manifest_targets[name] = {
                "count": count,
                "ids": list(qs.values_list(qs.model._meta.pk.name, flat=True)),
            }

        manifest = {
            "generated_at": timezone.now().isoformat(),
            "start": start.isoformat(),
            "end": end.isoformat(),
            "preserved": {
                "members": Member.objects.count(),
                "membership_fee_rows": MembershipFee.objects.count(),
                "membership_fee_total": str(fee_total),
                "membership_fee_fund_rows": fee_fund.count(),
                "membership_fee_fund_total": str(fee_fund_total),
            },
            "targets": manifest_targets,
        }
        manifest_dir = Path(settings.BASE_DIR) / "CAUFA-backups" / "manifests"
        manifest_dir.mkdir(parents=True, exist_ok=True)
        manifest_path = manifest_dir / f"purge_{timezone.now():%Y%m%d_%H%M%S}.json"
        manifest_path.write_text(json.dumps(manifest, indent=2, default=str), encoding="utf-8")

        deleted_counts = {}
        with transaction.atomic():
            for name, qs in targets:
                deleted, _ = qs.delete()
                deleted_counts[name] = deleted
                self.stdout.write(f"[DELETED] {name}: {deleted}")

            if not options["no_recompute_ledger"] and affected_member_ids:
                updated = self._recompute_ledger_balances(affected_member_ids)
                self.stdout.write(
                    f"[RECOMPUTED] member ledger balance_after rows: {updated}"
                )

        if options["delete_files"] and files_to_delete:
            removed, missing = self._delete_files(files_to_delete)
            self.stdout.write(
                f"[FILES] removed: {removed}, missing: {missing}"
            )

        self.stdout.write("")
        self.stdout.write(
            self.style.SUCCESS(
                "Financial activity removed. Members and membership fees were preserved."
            )
        )
        self.stdout.write(f"Manifest: {manifest_path}")

        # Warn if a later month still points at the removed months.
        later_refs = MemberAssessment.objects.filter(
            prior_month__in=month_labels
        ).count()
        if later_refs:
            self.stdout.write(
                self.style.WARNING(
                    f"{later_refs} later MemberAssessment row(s) still reference "
                    "the removed month(s) in prior_month; review carry-over balances."
                )
            )

    @staticmethod
    def _recompute_ledger_balances(member_ids: list[int]) -> int:
        entries = list(
            MemberLedger.objects.filter(member_id_FK_id__in=member_ids).order_by(
                "member_id_FK_id", "recorded_at", "ledger_id_PK"
            )
        )
        running: dict[int, Decimal] = {}
        changed = []
        for entry in entries:
            member_id = entry.member_id_FK_id
            balance = running.get(member_id, Decimal("0.00"))
            if entry.transaction_type not in NON_BALANCE_TRANSACTION_TYPES:
                if entry.direction == "credit":
                    balance += entry.amount
                else:
                    balance -= entry.amount
            running[member_id] = balance
            # Non-balance rows (membership fees) still display the running
            # balance at their point in history; they just do not change it.
            if entry.balance_after != balance:
                entry.balance_after = balance
                changed.append(entry)
        if changed:
            MemberLedger.objects.bulk_update(
                changed, ["balance_after"], batch_size=500
            )
        return len(changed)

    @staticmethod
    def _delete_files(paths: set[str]) -> tuple[int, int]:
        media_root = Path(settings.MEDIA_ROOT).resolve()
        removed = missing = 0
        for relative in paths:
            candidate = (media_root / relative).resolve()
            if media_root not in candidate.parents:
                continue
            if candidate.is_file():
                candidate.unlink()
                removed += 1
            else:
                missing += 1
        return removed, missing
