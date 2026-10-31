import json
from datetime import date
from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone

from core_system.auth_utils import (
    create_access_session,
    hash_pin,
    verify_officer_password,
)
from core_system.models import (
    AccessSession,
    GlobalAuditTrail,
    Member,
    MemberLedger,
    OfficerUser,
    PushSubscription,
)


def _create_zt_verified_session(officer):
    session, token = create_access_session(
        officer=officer,
        ip_address="127.0.0.1",
        device_info="tests",
    )
    session.trusted_device = True
    session.device_info = ""
    policy = session.session_policy or {}
    policy["zt_verified_at"] = timezone.now().isoformat()
    session.session_policy = policy
    session.save()
    return session, token


class OfficerTurnoverTests(TestCase):
    def setUp(self):
        self.old = OfficerUser.objects.create(
            full_name="Old President",
            username="old_president",
            password_hash="unused",
            role="President",
            email="old.president@example.com",
            account_status="Active",
            term_start=date(2025, 1, 1),
            term_end=date(2025, 12, 31),
            action_pin_hash=hash_pin("5793"),
            mfa_enabled=True,
            mfa_secret="old-mfa-secret",
        )
        self.old_pk = self.old.user_id_PK
        self.session, self.token = _create_zt_verified_session(self.old)

        session = self.client.session
        session["access_token"] = self.token
        session["officer_id"] = self.old.user_id_PK
        session["role"] = self.old.role
        session.save()

        self.member = Member.objects.create(
            full_name="Old President",
            employee_id="EMP-OLD-PRES",
            employment_status="Active",
            membership_status="Permanent",
            date_joined=timezone.localdate(),
            email="old.president@example.com",
            officer_user_id_FK=self.old,
        )
        self.member_pk = self.member.member_id_PK

        self.ledger = MemberLedger.objects.create(
            member_id_FK=self.member,
            transaction_type="monthly_dues",
            amount=Decimal("100.00"),
            direction="credit",
            balance_after=Decimal("100.00"),
            recorded_by_user_id_FK=self.old,
        )
        self.ledger_pk = self.ledger.ledger_id_PK

        self.push = PushSubscription.objects.create(
            officer_id_FK=self.old,
            endpoint="https://push.example/old-president",
            p256dh_key="test-p256dh",
            auth_key="test-auth",
        )

    def _post_update(self, payload):
        with patch(
            "core_system.president_views._notify_peer_officers_officer_account_action"
        ), patch(
            "core_system.president_views._notify_members_midterm_turnover",
            return_value=0,
        ):
            return self.client.post(
                f"/api/president/officers/{self.old_pk}/update/",
                data=json.dumps(payload),
                content_type="application/json",
            )

    def test_turnover_creates_new_account_and_keeps_history_on_old_row(self):
        response = self._post_update({
            "full_name": "New President",
            "username": "new_president",
            "email": "new.president@example.com",
            "role": "President",
            "account_status": "Active",
            "term_start": "2026-01-01",
            "term_end": "2026-12-31",
            "password": "TestPass123!",
            "action_pin": "5793",
        })

        self.assertEqual(response.status_code, 200, response.content)
        data = response.json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["replaced_officer_id"], self.old_pk)

        new = OfficerUser.objects.get(username="new_president")
        self.assertNotEqual(new.user_id_PK, self.old_pk)
        self.assertEqual(new.full_name, "New President")
        self.assertEqual(new.role, "President")
        self.assertEqual(new.account_status, "Active")
        self.assertEqual(new.term_start, date(2026, 1, 1))
        self.assertEqual(new.term_end, date(2026, 12, 31))
        self.assertTrue(new.must_change_password)
        self.assertEqual(data["officer"]["id"], new.user_id_PK)

        old = OfficerUser.objects.get(pk=self.old_pk)
        self.assertEqual(old.full_name, "Old President")
        self.assertEqual(old.username, "old_president")
        self.assertEqual(old.email, "old.president@example.com")
        self.assertEqual(old.role, "President")
        self.assertEqual(old.account_status, "Inactive")
        self.assertEqual(old.term_start, date(2025, 1, 1))
        self.assertEqual(old.term_end, date(2025, 12, 31))
        self.assertIsNone(old.action_pin_hash)
        self.assertEqual(old.password_hash, "")
        self.assertFalse(old.mfa_enabled)
        self.assertIsNone(old.mfa_secret)

        ledger = MemberLedger.objects.get(pk=self.ledger_pk)
        self.assertEqual(ledger.recorded_by_user_id_FK_id, self.old_pk)
        self.assertEqual(ledger.recorded_by_user_id_FK.full_name, "Old President")

        member = Member.objects.get(pk=self.member_pk)
        self.assertEqual(member.officer_user_id_FK_id, self.old_pk)

        session = AccessSession.objects.get(token_id=self.token)
        self.assertIsNotNone(session.revoked_at)
        self.assertFalse(
            PushSubscription.objects.filter(officer_id_FK_id=self.old_pk).exists()
        )

        self.assertTrue(
            GlobalAuditTrail.objects.filter(
                record_id=self.old_pk,
                action="UPDATED",
                notes__contains="Turnover",
            ).exists()
        )
        self.assertTrue(
            GlobalAuditTrail.objects.filter(
                record_id=new.user_id_PK,
                action="CREATED",
                notes__contains="Turnover",
            ).exists()
        )

    def test_same_person_new_term_keeps_member_link_but_not_history(self):
        response = self._post_update({
            "full_name": "Old President",
            "username": "old_president",
            "email": "old.president@example.com",
            "role": "President",
            "account_status": "Active",
            "term_start": "2026-01-01",
            "term_end": "2026-12-31",
            "password": "TestPass123!",
            "action_pin": "5793",
        })

        self.assertEqual(response.status_code, 200, response.content)
        data = response.json()
        self.assertTrue(data["ok"])

        new = OfficerUser.objects.get(username="old_president")
        self.assertNotEqual(new.user_id_PK, self.old_pk)
        self.assertEqual(new.email, "old.president@example.com")
        self.assertEqual(new.term_start, date(2026, 1, 1))

        old = OfficerUser.objects.get(pk=self.old_pk)
        self.assertEqual(old.full_name, "Old President")
        self.assertEqual(old.account_status, "Inactive")
        self.assertTrue(old.username.startswith("old_president__archived_"))
        self.assertIn(".archived-", old.email or "")
        self.assertEqual(old.term_start, date(2025, 1, 1))
        self.assertEqual(old.term_end, date(2025, 12, 31))

        member = Member.objects.get(pk=self.member_pk)
        self.assertEqual(member.officer_user_id_FK_id, new.user_id_PK)

        ledger = MemberLedger.objects.get(pk=self.ledger_pk)
        self.assertEqual(ledger.recorded_by_user_id_FK_id, self.old_pk)

        session = AccessSession.objects.get(token_id=self.token)
        self.assertIsNotNone(session.revoked_at)

    def test_typo_name_fix_updates_same_row(self):
        response = self._post_update({
            "full_name": "Old Presiden",
            "username": "old_president",
            "email": "old.president@example.com",
            "role": "President",
            "account_status": "Active",
            "term_start": "2025-01-01",
            "term_end": "2025-12-31",
            "action_pin": "5793",
        })

        self.assertEqual(response.status_code, 200, response.content)
        self.assertTrue(response.json()["ok"])
        self.assertFalse(
            OfficerUser.objects.filter(username__contains="__archived_").exists()
        )

        old = OfficerUser.objects.get(pk=self.old_pk)
        self.assertEqual(old.full_name, "Old Presiden")
        self.assertEqual(old.username, "old_president")
        self.assertEqual(old.account_status, "Active")
        self.assertEqual(old.password_hash, "unused")
        self.assertTrue(old.mfa_enabled)

        member = Member.objects.get(pk=self.member_pk)
        self.assertEqual(member.officer_user_id_FK_id, self.old_pk)

        session = AccessSession.objects.get(token_id=self.token)
        self.assertIsNone(session.revoked_at)
        self.assertTrue(
            PushSubscription.objects.filter(officer_id_FK_id=self.old_pk).exists()
        )

    def test_superadmin_account_card_prefers_active_president_over_archived_row(self):
        from core_system.views import _ensure_default_superadmin_accounts

        self.old.username = "president"
        self.old.save(update_fields=["username"])

        response = self._post_update({
            "full_name": "New President",
            "username": "new_president",
            "email": "new.president@example.com",
            "role": "President",
            "account_status": "Active",
            "term_start": "2026-01-01",
            "term_end": "2026-12-31",
            "password": "TestPass123!",
            "action_pin": "5793",
        })
        self.assertEqual(response.status_code, 200, response.content)
        new = OfficerUser.objects.get(username="new_president")

        old = OfficerUser.objects.get(pk=self.old_pk)
        self.assertEqual(old.username, "president")
        self.assertEqual(old.account_status, "Inactive")

        _, president, _ = _ensure_default_superadmin_accounts()
        self.assertEqual(president.user_id_PK, new.user_id_PK)
        self.assertEqual(president.account_status, "Active")

    def test_superadmin_panel_blocks_president_identity_rewrite(self):
        from django.test import RequestFactory

        from core_system.views import _handle_superadmin_account_form

        request = RequestFactory().post("/superadmin/", {
            "account_full_name": "New President",
            "account_username": self.old.username,
            "account_email": self.old.email,
            "account_status": "Active",
        })
        account, feedback = _handle_superadmin_account_form(
            request, self.old, "President"
        )
        self.assertFalse(feedback["ok"])
        account.refresh_from_db()
        self.assertEqual(account.full_name, "Old President")

    def test_superadmin_panel_still_allows_president_password_reset(self):
        from django.test import RequestFactory

        from core_system.views import _handle_superadmin_account_form

        request = RequestFactory().post("/superadmin/", {
            "account_full_name": self.old.full_name,
            "account_username": self.old.username,
            "account_password": "NewPass123!",
            "account_email": self.old.email,
            "account_status": "Active",
        })
        account, feedback = _handle_superadmin_account_form(
            request, self.old, "President"
        )
        self.assertTrue(feedback["ok"], feedback)
        self.assertTrue(
            verify_officer_password(officer=account, password_input="NewPass123!")
        )
