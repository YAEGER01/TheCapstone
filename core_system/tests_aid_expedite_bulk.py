"""Tests for the bulk unfiled-aid expedite flow (Phase 3)."""

import json

from django.test import TestCase

from core_system.models import Notification, OfficerUser
from core_system.tests_aid_expedite import _login, _make_officer


class AidExpediteBulkTests(TestCase):
    """Bulk notify for unfiled aids: per-item validation, dedupe, limits,
    and role guards."""

    def setUp(self):
        self.auditor = _make_officer("expb_auditor", "Auditor")
        self.treasurer = _make_officer("expb_treasurer", "Treasurer")
        self.president = _make_officer("expb_president", "President")

    def _bulk(self, items):
        return self.client.post(
            "/api/auditor/unfiled-aids/notify-bulk/",
            data=json.dumps({"items": items}),
            content_type="application/json",
        )

    def _notify_single(self, item_id=77):
        return self.client.post(
            "/api/auditor/unfiled-aids/notify/",
            data=json.dumps({
                "kind": "item", "item_id": item_id,
                "recipient": "Juan Dela Cruz", "aid_label": "Medical Aid",
                "case_suffix": "Set-aside · Jan 2026",
                "collected": 5000, "set_aside": 1200,
            }),
            content_type="application/json",
        )

    def _expedite_exists(self, officer, item_id, kind="item"):
        return Notification.objects.filter(
            recipient_type="officer", recipient_id=officer.user_id_PK,
            notification_type="AID_FILE_EXPEDITE",
            receipt_number="AID-EXPEDITE-%s-%d" % (kind.upper(), item_id),
            is_read=False,
        ).exists()

    def test_two_valid_items_notify_all_target_roles(self):
        _login(self.client, self.auditor)
        res = self._bulk([
            {"kind": "item", "item_id": 101, "recipient": "Ana Perez", "aid_label": "Medical Aid",
             "case_suffix": "Jan 2026", "collected": 1000, "set_aside": 500},
            {"kind": "post", "item_id": 202, "recipient": "Ben Reyes", "aid_label": "Death Aid",
             "case_suffix": "Feb 2026", "collected": 2000, "set_aside": 800},
        ])
        self.assertEqual(res.status_code, 200, res.content)
        data = res.json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["sent"], 2)
        self.assertEqual(data["skipped"], 0)
        self.assertEqual(data["failed"], 0)
        self.assertEqual(len(data["results"]), 2)
        # Each item fans out to Treasurer, President, Auditor.
        for o in (self.auditor, self.treasurer, self.president):
            self.assertTrue(self._expedite_exists(o, 101))
            self.assertTrue(self._expedite_exists(o, 202, kind="post"))

    def test_duplicate_item_in_batch_is_skipped(self):
        _login(self.client, self.auditor)
        res = self._bulk([
            {"kind": "item", "item_id": 301, "recipient": "Ana Perez", "aid_label": "Medical Aid",
             "collected": 1000, "set_aside": 500},
            {"kind": "item", "item_id": 301, "recipient": "Ana Perez", "aid_label": "Medical Aid",
             "collected": 1000, "set_aside": 500},
        ])
        self.assertEqual(res.status_code, 200, res.content)
        data = res.json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["sent"], 1)
        self.assertEqual(data["skipped"], 1)
        self.assertEqual(data["failed"], 0)
        dup = [r for r in data["results"] if r["ref_id"] == 301 and r["skipped"]]
        self.assertEqual(len(dup), 1)
        self.assertEqual(dup[0]["reason"], "Duplicate item in batch.")
        # Only one set of notices created.
        for o in (self.auditor, self.treasurer, self.president):
            self.assertEqual(
                Notification.objects.filter(
                    recipient_id=o.user_id_PK, notification_type="AID_FILE_EXPEDITE",
                    receipt_number="AID-EXPEDITE-ITEM-301",
                ).count(), 1)

    def test_already_unread_item_is_skipped_without_failing_batch(self):
        _login(self.client, self.auditor)
        # Prime an unread expedite for item 401 via the single-item endpoint.
        self.assertEqual(self._notify_single(401).status_code, 200)
        res = self._bulk([
            {"kind": "item", "item_id": 401, "recipient": "Ana Perez", "aid_label": "Medical Aid",
             "collected": 1000, "set_aside": 500},
            {"kind": "item", "item_id": 402, "recipient": "Ben Reyes", "aid_label": "Death Aid",
             "collected": 2000, "set_aside": 800},
        ])
        self.assertEqual(res.status_code, 200, res.content)
        data = res.json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["sent"], 1)  # only 402
        self.assertEqual(data["skipped"], 1)  # 401 already expedited
        self.assertEqual(data["failed"], 0)
        skipped = [r for r in data["results"] if r["skipped"]]
        self.assertEqual(len(skipped), 1)
        self.assertEqual(skipped[0]["ref_id"], 401)
        self.assertIn("already", skipped[0]["reason"].lower())
        # 402 still notified all roles.
        for o in (self.auditor, self.treasurer, self.president):
            self.assertTrue(self._expedite_exists(o, 402))

    def test_invalid_item_does_not_block_valid_items(self):
        _login(self.client, self.auditor)
        res = self._bulk([
            {"kind": "item", "item_id": 0, "recipient": "Bad", "aid_label": "X",
             "collected": 1, "set_aside": 1},  # invalid ref id
            {"kind": "item", "item_id": 501, "recipient": "Good", "aid_label": "Medical Aid",
             "collected": 1000, "set_aside": 500},
        ])
        self.assertEqual(res.status_code, 200, res.content)
        data = res.json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["sent"], 1)
        self.assertEqual(data["skipped"], 0)
        self.assertEqual(data["failed"], 1)
        failed = [r for r in data["results"] if not r["skipped"] and r["error"]]
        self.assertEqual(len(failed), 1)
        self.assertEqual(failed[0]["ref_id"], 0)
        # Valid item still notified.
        for o in (self.auditor, self.treasurer, self.president):
            self.assertTrue(self._expedite_exists(o, 501))

    def test_batch_size_limit_enforced(self):
        _login(self.client, self.auditor)
        items = [{"kind": "item", "item_id": 600 + i, "recipient": "P%d" % i,
                  "aid_label": "Medical Aid", "collected": 100, "set_aside": 50}
                 for i in range(101)]
        res = self._bulk(items)
        self.assertEqual(res.status_code, 400, res.content)
        self.assertFalse(res.json()["ok"])

    def test_treasurer_cannot_call_bulk_notify(self):
        _login(self.client, self.treasurer)
        res = self._bulk([
            {"kind": "item", "item_id": 701, "recipient": "Ana Perez", "aid_label": "Medical Aid",
             "collected": 1000, "set_aside": 500},
        ])
        self.assertIn(res.status_code, (403, 302), res.content)

    def test_president_can_call_bulk_notify(self):
        _login(self.client, self.president)
        res = self._bulk([
            {"kind": "item", "item_id": 801, "recipient": "Ana Perez", "aid_label": "Medical Aid",
             "collected": 1000, "set_aside": 500},
        ])
        self.assertEqual(res.status_code, 200, res.content)
        self.assertTrue(res.json()["ok"])
        for o in (self.auditor, self.treasurer, self.president):
            self.assertTrue(self._expedite_exists(o, 801))
