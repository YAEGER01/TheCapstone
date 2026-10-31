import json
from datetime import date
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core_system.auth_utils import create_access_session, hash_password
from core_system.constants.policy_constants import is_retired_member
from core_system.models import AssessmentItem, Member, MonthlyAssessment, OfficerUser
from core_system.officer_pin import setup_action_pin


class DuesClassificationRulesTests(TestCase):
    """Teaching pays everything; Non-Teaching pays aid only; Retired owes nothing."""

    def _login_treasurer(self):
        officer = OfficerUser.objects.create(
            full_name="Dues Treasurer",
            username="dues_treasurer",
            password_hash=hash_password("DuesPass123!"),
            role="Treasurer",
            account_status="Active",
            mfa_enabled=False,
        )
        setup_action_pin(officer=officer, pin="5793")
        session, token = create_access_session(
            officer=officer,
            ip_address="127.0.0.1",
            device_info="tests",
        )
        session.save()

        test_session = self.client.session
        test_session["access_token"] = token
        test_session["officer_id"] = officer.user_id_PK
        test_session["role"] = officer.role
        test_session.save()
        return officer

    def _make_member(self, name, email, classification, status="Permanent"):
        return Member.objects.create(
            full_name=name,
            employment_status="Active",
            membership_status=status,
            member_classification=classification,
            member_type="",
            date_joined=timezone.now().date(),
            email=email,
        )

    def _make_assessment(self, officer):
        assessment = MonthlyAssessment.objects.create(
            month=date(2026, 9, 1),
            total_amount=Decimal("150.00"),
            status=MonthlyAssessment.STATUS_PENDING_TREASURER,
            created_by_id_FK=officer,
        )
        dues = AssessmentItem.objects.create(
            assessment_id_FK=assessment,
            purpose=AssessmentItem.PURPOSE_MONTHLY_DUE,
            amount=Decimal("100.00"),
            priority_order=1,
        )
        aid = AssessmentItem.objects.create(
            assessment_id_FK=assessment,
            purpose=AssessmentItem.PURPOSE_MEDICAL_AID,
            amount=Decimal("50.00"),
            recipient="Some Member",
            priority_order=2,
        )
        return assessment, dues, aid

    def test_roster_expected_totals_follow_classification(self):
        officer = self._login_treasurer()
        assessment, dues, aid = self._make_assessment(officer)
        teaching = self._make_member("Teach Member", "teach.rules@isu.edu.ph", "Teaching")
        non_teaching = self._make_member("Staff Member", "staff.rules@isu.edu.ph", "Non-Teaching")
        retired = self._make_member("Retired Member", "retired.rules@isu.edu.ph", "Retired")

        response = self.client.get(
            reverse("treasurer_monthly_deduction_members", kwargs={"assessment_id": assessment.assessment_id_PK})
        )

        self.assertEqual(response.status_code, 200, response.content[:500])
        by_id = {m["member_id"]: m for m in response.json()["members"]}
        self.assertEqual(by_id[teaching.member_id_PK]["expected_total"], 150.0)
        self.assertTrue(by_id[teaching.member_id_PK]["dues_required"])
        # Non-Teaching is excluded from monthly dues but still owes the aid
        # fund line (50.00) in the assessment.
        self.assertEqual(by_id[non_teaching.member_id_PK]["expected_total"], 50.0)
        self.assertFalse(by_id[non_teaching.member_id_PK]["dues_required"])
        # Retired stays listed (record kept) but owes nothing.
        self.assertEqual(by_id[retired.member_id_PK]["expected_total"], 0.0)

    def test_record_rejects_any_amount_for_retired(self):
        officer = self._login_treasurer()
        assessment, dues, aid = self._make_assessment(officer)
        member = self._make_member("Retired Two", "retired2.rules@isu.edu.ph", "Retired")

        response = self.client.post(
            reverse("treasurer_record_monthly_deductions"),
            data=json.dumps({
                "assessment_id": assessment.assessment_id_PK,
                "action_pin": "5793",
                "members": [{"member_id": member.member_id_PK, "actual_deduction": "100.00"}],
            }),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 400, response.content[:500])
        self.assertIn("retired", response.json()["error"].lower())

    def test_member_profiles_include_classification(self):
        self._login_treasurer()
        self._make_member("Prof Emeritus", "prof.emeritus@isu.edu.ph", "Retired")

        response = self.client.get(reverse("treasurer_member_profiles"))

        self.assertEqual(response.status_code, 200, response.content[:500])
        rows = {m["email"]: m for m in response.json()["members"]}
        self.assertEqual(rows["prof.emeritus@isu.edu.ph"]["classification"], "Retired")

    def test_non_teaching_is_a_valid_classification(self):
        from core_system.treasurer_views import _parse_classification

        self.assertIn("Non-Teaching", dict(Member.MEMBER_CLASSIFICATION_CHOICES))
        self.assertEqual(_parse_classification("Non-Teaching"), "Non-Teaching")
        self.assertEqual(_parse_classification("bogus"), Member.CLASSIFICATION_TEACHING)

    def test_is_retired_member_covers_status_and_classification(self):
        class Fake:
            def __init__(self, status, classification):
                self.membership_status = status
                self.member_classification = classification

        self.assertTrue(is_retired_member(Fake("Retired", "Teaching")))
        self.assertTrue(is_retired_member(Fake("Permanent", "Retired")))
        self.assertFalse(is_retired_member(Fake("Permanent", "Teaching")))
        self.assertFalse(is_retired_member(Fake("Permanent", "Non-Teaching")))

    def test_partial_payment_leaves_remaining_outstanding(self):
        # A member who pays less than the assessment keeps the difference as
        # outstanding — 80 collected of a 200 assessment leaves 120 owed.
        from core_system.models import MemberAssessment

        officer = self._login_treasurer()
        assessment = MonthlyAssessment.objects.create(
            month=date(2026, 9, 1),
            total_amount=Decimal("200.00"),
            status=MonthlyAssessment.STATUS_PENDING_TREASURER,
            created_by_id_FK=officer,
        )
        dues = AssessmentItem.objects.create(
            assessment_id_FK=assessment,
            purpose=AssessmentItem.PURPOSE_MONTHLY_DUE,
            amount=Decimal("100.00"),
            priority_order=1,
        )
        aid = AssessmentItem.objects.create(
            assessment_id_FK=assessment,
            purpose=AssessmentItem.PURPOSE_MEDICAL_AID,
            amount=Decimal("100.00"),
            recipient="Some Member",
            priority_order=2,
        )
        member = self._make_member("Partial Payer", "partial.rules@isu.edu.ph", "Teaching")

        response = self.client.post(
            reverse("treasurer_record_monthly_deductions"),
            data=json.dumps({
                "assessment_id": assessment.assessment_id_PK,
                "action_pin": "5793",
                "members": [{
                    "member_id": member.member_id_PK,
                    "actual_deduction": "80.00",
                    "item_amounts": [
                        {"item_id": dues.item_id_PK, "amount": "0.00"},
                        {"item_id": aid.item_id_PK, "amount": "80.00"},
                    ],
                }],
            }),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200, response.content[:500])
        self.assertTrue(response.json()["ok"], response.json())
        ma = MemberAssessment.objects.get(assessment_id_FK=assessment, member_id_FK=member)
        self.assertEqual(float(ma.actual_deduction), 80.0)
        self.assertEqual(float(ma.outstanding_balance), 120.0)

    def test_non_teaching_record_accepts_aid_only(self):
        from core_system.models import MemberAssessment

        officer = self._login_treasurer()
        assessment, dues, aid = self._make_assessment(officer)
        member = self._make_member("Staff Payer", "staff.payer@isu.edu.ph", "Non-Teaching")

        response = self.client.post(
            reverse("treasurer_record_monthly_deductions"),
            data=json.dumps({
                "assessment_id": assessment.assessment_id_PK,
                "action_pin": "5793",
                "members": [{
                    "member_id": member.member_id_PK,
                    "actual_deduction": "50.00",
                    "item_amounts": [
                        {"item_id": dues.item_id_PK, "amount": "0.00"},
                        {"item_id": aid.item_id_PK, "amount": "50.00"},
                    ],
                }],
            }),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200, response.content[:500])
        ma = MemberAssessment.objects.get(
            assessment_id_FK=assessment, member_id_FK=member
        )
        self.assertEqual(float(ma.standard_assessment), 50.0)
        self.assertEqual(float(ma.actual_deduction), 50.0)
        self.assertEqual(float(ma.outstanding_balance), 0.0)

    def test_non_teaching_cannot_allocate_to_monthly_due(self):
        officer = self._login_treasurer()
        assessment, dues, aid = self._make_assessment(officer)
        member = self._make_member("Staff No Dues", "staff.nodues@isu.edu.ph", "Non-Teaching")

        response = self.client.post(
            reverse("treasurer_record_monthly_deductions"),
            data=json.dumps({
                "assessment_id": assessment.assessment_id_PK,
                "action_pin": "5793",
                "members": [{
                    "member_id": member.member_id_PK,
                    "actual_deduction": "100.00",
                    "item_amounts": [
                        {"item_id": dues.item_id_PK, "amount": "100.00"},
                    ],
                }],
            }),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 400, response.content[:500])
        self.assertIn("exceeds", response.json()["error"].lower())
