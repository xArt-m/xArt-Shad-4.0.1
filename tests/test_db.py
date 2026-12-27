import sys
import unittest

sys.path.insert(0, "python")
from xart.db import ShadDB, content_hash, normalize_text


class TestShadDB(unittest.TestCase):
    def setUp(self):
        self.db = ShadDB(":memory:")
        self.acc = "acc1"
        self.db.upsert_contact(self.acc, "u1", "Ali", "09120000001", "ali", 1000)
        self.db.upsert_contact(self.acc, "u2", "Sara", "", "sara", 900)
        self.db.upsert_contact(self.acc, "u3", "Reza", "09120000003", "reza", 800)

    def tearDown(self):
        self.db.close()

    def test_normalization_and_hash(self):
        self.assertEqual(normalize_text("  Hello   World\n "), "hello world")
        self.assertEqual(content_hash("Hello   World"), content_hash("hello world\n"))

    def test_permission_required(self):
        # Default does not block when user manually confirms recipients
        ok, reason = self.db.check_send_eligibility(self.acc, "u1", "main", "Hello")
        self.assertTrue(ok)
        self.assertEqual(reason, "ok")
        # Explicit opt-in flag still supported
        ok, reason = self.db.check_send_eligibility(self.acc, "u1", "main", "Hello", require_permission=True)
        self.assertFalse(ok)
        self.assertEqual(reason, "skipped_permission")
        self.db.set_permission(self.acc, "u1", True)
        ok, reason = self.db.check_send_eligibility(self.acc, "u1", "main", "Hello", require_permission=True)
        self.assertTrue(ok)
        self.assertEqual(reason, "ok")

    def test_deduplication_across_campaigns(self):
        self.db.set_permission(self.acc, "u1", True)
        state = self.db.record_send_result(self.acc, "u1", "main", "Welcome Message", "sent", server_message_id="msg-1", campaign_id=1)
        self.assertEqual(state, "MAIN_SENT")
        # Even with whitespace/case variations and a new campaign, duplicate must be blocked
        ok, reason = self.db.check_send_eligibility(self.acc, "u1", "main", "  welcome   message ")
        self.assertFalse(ok)
        self.assertEqual(reason, "skipped_duplicate")

    def test_unknown_delivery_blocks_auto_resend(self):
        self.db.set_permission(self.acc, "u1", True)
        state = self.db.record_send_result(self.acc, "u1", "main", "Check", "unknown", error="timeout")
        self.assertEqual(state, "UNKNOWN")
        ok, reason = self.db.check_send_eligibility(self.acc, "u1", "main", "Check")
        self.assertFalse(ok)
        self.assertEqual(reason, "unknown_previous_delivery")

    def test_verify_requires_prior_main_and_valid_phone(self):
        self.db.set_permission(self.acc, "u1", True)
        self.db.set_permission(self.acc, "u2", True)
        # Verify before main must be blocked
        ok, reason = self.db.check_send_eligibility(self.acc, "u1", "verify", "Is 09120000001 correct?")
        self.assertFalse(ok)
        self.assertEqual(reason, "skipped_order_main_required")
        # After main sent, u1 with phone is allowed
        self.db.record_send_result(self.acc, "u1", "main", "Main text", "sent", server_message_id="m1")
        ok, reason = self.db.check_send_eligibility(self.acc, "u1", "verify", "Is 09120000001 correct?")
        self.assertTrue(ok)
        self.assertEqual(reason, "ok")
        # u2 has no phone -> blocked even after main sent
        self.db.record_send_result(self.acc, "u2", "main", "Main text", "sent", server_message_id="m2")
        ok, reason = self.db.check_send_eligibility(self.acc, "u2", "verify", "Is your phone correct?")
        self.assertFalse(ok)
        self.assertEqual(reason, "missing_valid_phone")

    def test_batch_classify_fast_dedup(self):
        self.db.record_send_result(self.acc, "u1", "main", "Hello Team", "sent", server_message_id="m1")
        self.db.record_send_result(self.acc, "u2", "main", "Hello Team", "unknown", error="net")
        r = self.db.batch_classify_for_message(self.acc, "main", "  hello   team ", ["u1", "u2", "u3"])
        self.assertEqual(r["already_sent"], ["u1"])
        self.assertEqual(r["unknown_delivery"], ["u2"])
        self.assertEqual(r["eligible"], ["u3"])

    def test_dashboard_counts_and_scan_persistence(self):
        self.db.set_permission(self.acc, "u1", True)
        self.db.record_send_result(self.acc, "u1", "main", "Main", "sent", server_message_id="m1")
        self.db.record_send_result(self.acc, "u3", "main", "Main", "failed", error="rate limit")
        self.db.record_scan(self.acc, 3, 3, 0, 0, "completed", '{"main_sent": 1}')
        counts = self.db.get_dashboard_counts(self.acc)
        self.assertEqual(counts["total_contacts"], 3)
        self.assertEqual(counts["permitted_contacts"], 1)
        self.assertEqual(counts["main_sent"], 1)
        self.assertEqual(counts["failed_messages"], 1)
        self.assertIsNotNone(counts["last_scan"])
        self.assertEqual(counts["last_scan"]["status"], "completed")


if __name__ == "__main__":
    unittest.main(verbosity=2)
