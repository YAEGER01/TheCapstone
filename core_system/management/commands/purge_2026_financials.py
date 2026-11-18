"""Remove 2026 financial activity while preserving members and membership fees."""

from datetime import date

from django.core.management.base import BaseCommand
from django.db import transaction

from core_system.models import (
    AidSetAside,
    AidTrackingPost,
    AssessmentItem,
    Contribution,
    DeathAid,
    FinancialDocumentArchive,
    FundTransaction,
    MemberAssessment,
    MemberAssessmentAllocation,
    MemberCatchupDue,
    MedicalAid,
    MonthlyAssessment,
    MonthlyAssessmentDocument,
    MonthlyDues,
    PayrollBatch,
    PayrollDeduction,
    SalaryDeductionExemption,
    SupportingProof,
    TransactionArchive,
    TransactionVerification,
)


class Command(BaseCommand):
    help = "Delete 2026 financial activity through today, preserving members and membership fees."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="Report counts without deleting.")
        parser.add_argument("--yes", action="store_true", help="Skip the confirmation prompt.")

    def handle(self, *args, **options):
        start = date(2026, 1, 1)
        end = date.today()
        if end.year != 2026:
            raise RuntimeError("This command is only for the 2026 cleanup window.")

        dues = MonthlyDues.objects.filter(
            month_covered__gte="2026-01",
            month_covered__lte=end.strftime("%Y-%m"),
        )
        medical = MedicalAid.objects.filter(request_date__range=(start, end))
        death = DeathAid.objects.filter(claim_date__range=(start, end))
        assessments = MonthlyAssessment.objects.filter(month__range=(start, end))
        assessment_ids = assessments.values("assessment_id_PK")
        member_assessments = MemberAssessment.objects.filter(assessment_id_FK__in=assessment_ids)
        member_assessment_ids = member_assessments.values("member_assessment_id_PK")
        aid_ids = list(medical.values_list("medical_aid_id_PK", flat=True))
        death_ids = list(death.values_list("death_aid_id_PK", flat=True))
        dues_ids = list(dues.values_list("dues_id_PK", flat=True))
        assessment_ids_list = list(assessments.values_list("assessment_id_PK", flat=True))
        member_assessment_ids_list = list(
            member_assessments.values_list("member_assessment_id_PK", flat=True)
        )
        payroll = PayrollBatch.objects.filter(payroll_period__gte="2026-01", payroll_period__lte=end.strftime("%Y-%m"))

        targets = {
            "monthly_dues": dues,
            "medical_aid": medical,
            "death_aid": death,
            "monthly_assessments": assessments,
            "member_assessments": member_assessments,
            "assessment_items": AssessmentItem.objects.filter(assessment_id_FK__in=assessment_ids),
            "assessment_documents": MonthlyAssessmentDocument.objects.filter(assessment_id_FK__in=assessment_ids),
            "assessment_allocations": MemberAssessmentAllocation.objects.filter(
                member_assessment_id_FK__in=member_assessment_ids
            ),
            "aid_set_asides": AidSetAside.objects.filter(
                member_assessment_id_FK__in=member_assessment_ids
            ),
            "member_catchup_dues": MemberCatchupDue.objects.filter(month__range=(start, end)),
            "payroll_batches": payroll,
            "payroll_deductions": PayrollDeduction.objects.filter(batch_id_FK__in=payroll),
            "salary_deduction_exemptions": SalaryDeductionExemption.objects.filter(
                month_covered__gte="2026-01", month_covered__lte=end.strftime("%Y-%m")
            ),
            "fund_transactions": FundTransaction.objects.filter(
                source_type__in=("monthly_dues", "aid_setaside_medical", "aid_setaside_death"),
                source_id__in=member_assessment_ids_list,
            )
            | FundTransaction.objects.filter(
                source_type="monthly_dues", source_id__in=dues_ids
            )
            | FundTransaction.objects.filter(
                source_type__in=("medical_aid", "death_aid"),
                source_id__in=aid_ids + death_ids,
            )
            | FundTransaction.objects.filter(
                recorded_at__date__range=(start, end),
                source_type="other_transaction",
            ),
            "transaction_archives": TransactionArchive.objects.filter(
                transaction_type__in=("medical_aid", "death_aid"),
                record_id__in=aid_ids + death_ids,
            ),
            "transaction_verifications": TransactionVerification.objects.filter(
                table_name__in=("monthly_dues", "medical_aid", "death_aid"),
                record_id__in=dues_ids + aid_ids + death_ids,
            ),
            "financial_documents": FinancialDocumentArchive.objects.filter(
                related_module__in=("monthly_dues", "medical_aid", "death_aid"),
                related_record_id__in=dues_ids + aid_ids + death_ids,
            ),
            "supporting_proofs": SupportingProof.objects.filter(uploaded_at__date__range=(start, end)),
            "aid_tracking_posts": AidTrackingPost.objects.filter(created_at__date__range=(start, end)),
        }

        self.stdout.write(f"2026 cleanup window: {start} through {end}")
        self.stdout.write("PRESERVED: Member rows, MembershipFee rows, and membership_fee ledger rows")
        total = 0
        for name, queryset in targets.items():
            count = queryset.count()
            total += count
            self.stdout.write(f"  {name}: {count}")
        self.stdout.write(f"TOTAL rows selected: {total}")

        if options["dry_run"]:
            self.stdout.write(self.style.WARNING("Dry run; nothing deleted."))
            return
        if not options["yes"] and input("Type YES to permanently delete these rows: ").strip() != "YES":
            self.stdout.write(self.style.WARNING("Aborted; nothing deleted."))
            return

        with transaction.atomic():
            for name, queryset in targets.items():
                deleted, _ = queryset.delete()
                self.stdout.write(f"[DELETED] {name}: {deleted}")

        self.stdout.write(self.style.SUCCESS("2026 financial activity removed; members and membership fees preserved."))