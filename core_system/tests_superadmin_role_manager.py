from django.test import TestCase, override_settings
from django.urls import reverse

from core_system.auth_utils import create_access_session, hash_password, hash_pin
from core_system.models import Department, OfficerUser, GlobalAuditTrail

LIST_URL = "/api/superadmin/officers/"
CREATE_URL = "/api/superadmin/officers/create/"
UPDATE_URL = "/api/superadmin/officers/update/"
DEACTIVATE_URL = "/api/superadmin/officers/deactivate/"
REACTIVATE_URL = "/api/superadmin/officers/reactivate/"
RESET_URL = "/api/superadmin/officers/reset-password/"
MATRIX_URL = "/api/superadmin/role-matrix/"
DEPTS_URL = "/api/superadmin/departments/"

PASSWORD = "Str0ng!Passw0rd"


class SuperadminRoleManagerTests(TestCase):
    def _make_officer(self, **kwargs):
        username = kwargs.get("username", "sa_officer")
        defaults = dict(
            full_name="SA Officer",
            username=username,
            password_hash=hash_password(PASSWORD),
            action_pin_hash=hash_pin("1234"),
            role="Superadmin",
            account_status="Active",
            mfa_enabled=False,
            email=kwargs.get("email") or f"{username}@isu.edu.ph",
        )
        defaults.update(kwargs)
        return OfficerUser.objects.create(**defaults)

    def _login(self, officer, role="Superadmin"):
        session, token = create_access_session(
            officer=officer, ip_address="127.0.0.1", device_info="tests",
        )
        session.trusted_device = True
        session.save()
        s = self.client.session
        s["access_token"] = token
        s["officer_id"] = officer.user_id_PK
        s["role"] = role
        s.save()

    def _post_json(self, url, payload, officer=None, pin="1234"):
        if officer is not None:
            self._login(officer)
        return self.client.post(
            url,
            data=__import__("json").dumps(payload),
            content_type="application/json",
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
            HTTP_X_ACTION_PIN=pin,
        )

    def test_superadmin_can_list_officers(self):
        sa = self._make_officer(username="sa_list", role="Superadmin")
        pres = self._make_officer(username="pres_list", role="President")
        self._login(sa)
        resp = self.client.get(LIST_URL, HTTP_X_REQUESTED_WITH="XMLHttpRequest")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["ok"])
        usernames = [o["username"] for o in data["officers"]]
        self.assertIn("sa_list", usernames)
        self.assertIn("pres_list", usernames)

    def test_superadmin_can_create_officer(self):
        sa = self._make_officer(username="sa_create")
        self._login(sa)
        resp = self._post_json(CREATE_URL, {
            "full_name": "New Officer",
            "username": "new_officer",
            "password": "NewStr0ng!Pass",
            "email": "new@isu.edu.ph",
            "role": "Secretary",
            "account_status": "Active",
        }, officer=sa, pin="1234")
        self.assertEqual(resp.status_code, 200, resp.content)
        data = resp.json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["officer"]["username"], "new_officer")
        self.assertEqual(data["officer"]["role"], "Secretary")
        self.assertTrue(OfficerUser.objects.filter(username="new_officer").exists())

    def test_create_duplicate_username_rejected(self):
        sa = self._make_officer(username="sa_dup")
        OfficerUser.objects.create(
            full_name="Existing", username="existing", password_hash=hash_password(PASSWORD),
            role="Treasurer", account_status="Active", email="existing@isu.edu.ph",
        )
        self._login(sa)
        resp = self._post_json(CREATE_URL, {
            "full_name": "Dup", "username": "existing", "password": "NewStr0ng!Pass",
            "role": "Auditor",
        }, officer=sa, pin="1234")
        self.assertEqual(resp.status_code, 409, resp.content)
        self.assertFalse(resp.json()["ok"])

    def test_superadmin_can_update_role_and_status(self):
        sa = self._make_officer(username="sa_update")
        target = self._make_officer(username="tgt_update", role="Secretary", account_status="Active")
        self._login(sa)
        resp = self._post_json(UPDATE_URL, {
            "officer_id": target.user_id_PK,
            "full_name": target.full_name,
            "username": target.username,
            "role": "Treasurer",
            "account_status": "Active",
            "email": target.email or "",
            "confirm_elevated_role": True,
        }, officer=sa, pin="1234")
        self.assertEqual(resp.status_code, 200, resp.content)
        target.refresh_from_db()
        self.assertEqual(target.role, "Treasurer")

    def test_president_cannot_access_superadmin_endpoints(self):
        sa = self._make_officer(username="sa_pres_block")
        pres = self._make_officer(username="pres_block", role="President")
        self._login(pres, role="President")
        resp = self.client.get(LIST_URL, HTTP_X_REQUESTED_WITH="XMLHttpRequest")
        self.assertEqual(resp.status_code, 403)

    def test_last_active_superadmin_cannot_be_deactivated(self):
        sa = self._make_officer(username="sa_last", role="Superadmin", account_status="Active")
        # Ensure sa is the ONLY active superadmin.
        OfficerUser.objects.filter(role__iexact="Superadmin", account_status__iexact="Active").exclude(pk=sa.pk).delete()
        self._login(sa)
        resp = self._post_json(DEACTIVATE_URL, {"officer_id": sa.user_id_PK}, officer=sa, pin="1234")
        self.assertEqual(resp.status_code, 403, resp.content)
        self.assertIn("Superadmin", resp.json()["error"])
        sa.refresh_from_db()
        self.assertEqual(sa.account_status, "Active")

    def test_self_deactivation_blocked(self):
        sa = self._make_officer(username="sa_self")
        other = self._make_officer(username="other_sa", role="Superadmin", account_status="Active")
        self._login(sa)
        resp = self._post_json(DEACTIVATE_URL, {"officer_id": sa.user_id_PK}, officer=sa, pin="1234")
        self.assertEqual(resp.status_code, 403, resp.content)
        self.assertIn("own account", resp.json()["error"])

    def test_system_account_protected(self):
        sa = self._make_officer(username="sa_sys")
        system, _ = OfficerUser.objects.get_or_create(
            username="system",
            defaults=dict(
                full_name="System", password_hash=hash_password(PASSWORD),
                action_pin_hash=hash_pin("1234"), role="System",
                account_status="Inactive", email="",
            ),
        )
        self._login(sa)
        resp = self._post_json(UPDATE_URL, {
            "officer_id": system.user_id_PK, "full_name": "Hacked", "username": "system",
            "role": "Superadmin", "account_status": "Active",
        }, officer=sa, pin="1234")
        self.assertEqual(resp.status_code, 403, resp.content)
        self.assertIn("System account", resp.json()["error"])

    def test_deactivate_and_reactivate(self):
        sa = self._make_officer(username="sa_dr", role="Superadmin")
        other = self._make_officer(username="other_dr", role="Superadmin", account_status="Active")
        target = self._make_officer(username="tgt_dr", role="Secretary", account_status="Active")
        self._login(sa)
        resp = self._post_json(DEACTIVATE_URL, {"officer_id": target.user_id_PK}, officer=sa, pin="1234")
        self.assertEqual(resp.status_code, 200, resp.content)
        target.refresh_from_db()
        self.assertEqual(target.account_status, "Inactive")

        resp = self._post_json(REACTIVATE_URL, {"officer_id": target.user_id_PK}, officer=sa, pin="1234")
        self.assertEqual(resp.status_code, 200, resp.content)
        target.refresh_from_db()
        self.assertEqual(target.account_status, "Active")

    def test_reset_password(self):
        sa = self._make_officer(username="sa_rp")
        target = self._make_officer(username="tgt_rp", role="Secretary", account_status="Active")
        self._login(sa)
        resp = self._post_json(RESET_URL, {
            "officer_id": target.user_id_PK, "new_password": "ResetStr0ng!Pass",
        }, officer=sa, pin="1234")
        self.assertEqual(resp.status_code, 200, resp.content)
        target.refresh_from_db()
        self.assertTrue(target.must_change_password)

    def test_actions_are_audit_logged(self):
        sa = self._make_officer(username="sa_audit", role="Superadmin")
        target = self._make_officer(username="tgt_audit", role="Secretary", account_status="Active")
        before = GlobalAuditTrail.objects.count()
        self._login(sa)
        self._post_json(UPDATE_URL, {
            "officer_id": target.user_id_PK, "full_name": target.full_name, "username": target.username,
            "role": "Treasurer", "account_status": "Active", "email": target.email or "",
            "confirm_elevated_role": True,
        }, officer=sa, pin="1234")
        after = GlobalAuditTrail.objects.count()
        self.assertGreater(after, before)
        audit = GlobalAuditTrail.objects.filter(table_name="officer_user", action="UPDATED").order_by("-trail_id").first()
        self.assertIsNotNone(audit)
        self.assertEqual(audit.record_id, target.user_id_PK)

    def test_role_matrix_endpoint(self):
        sa = self._make_officer(username="sa_matrix", role="Superadmin")
        self._login(sa)
        resp = self.client.get(MATRIX_URL, HTTP_X_REQUESTED_WITH="XMLHttpRequest")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["ok"])
        self.assertIn("Superadmin", data["roles"])
        self.assertIn("Manage officer accounts & roles", data["roles"]["Superadmin"]["capabilities"])

    def test_departments_endpoint(self):
        Department.objects.get_or_create(name="College of Arts", code="CA-TEST", defaults={"is_active": True})
        sa = self._make_officer(username="sa_depts", role="Superadmin")
        self._login(sa)
        resp = self.client.get(DEPTS_URL, HTTP_X_REQUESTED_WITH="XMLHttpRequest")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["ok"])
        self.assertTrue(any(d["code"] == "CA-TEST" for d in data["departments"]))
