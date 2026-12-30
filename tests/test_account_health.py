"""Stage E — post-login verification profile and state-driven suggestions.

These tests pin the honesty rules of §3 and §9:

  * an account is never "ready" just because a session file exists;
  * every field the app could not check is reported as unknown, with a reason;
  * counts come from the database, and an unknown count is not 0;
  * suggestions follow the real state (unverified, blocked, failed, running).
"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, "python")
from xart import store
from xart.account_health import REQUIRED, suggestions, verify_account, verify_all
from xart.db import ShadDB

BODY = "متن اصلی کمپین"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.init(self.tmp.name)
        self.db = ShadDB(os.path.join(self.tmp.name, "e.db"))
        self.db.upsert_contact("acc1", "u1", display_name="A", phone="09120000001")
        self.db.upsert_contact("acc1", "u2", display_name="B", phone="09120000002")
        self.row = {"account": "acc1", "name": "علی", "username": "ali", "connected": True}

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def send(self, guid, status="sent", kind="main", error="", op="op1"):
        self.db.reserve_send("acc1", kind, BODY, guid, operation_id=op)
        self.db.record_send_result("acc1", guid, kind, BODY, status,
                                   server_message_id="srv-" + guid if status == "sent" else "",
                                   error=error)
        self.db.finalize_send("acc1", kind, BODY, guid, status,
                              server_message_id="srv-" + guid if status == "sent" else "",
                              error=error)


class TestVerificationLevel(Base):
    def test_01_no_probe_is_partial(self):
        p = verify_account(self.db, store, "acc1", probe=None, registry_row=self.row)
        self.assertEqual(p["verification"], "partial")

    def test_02_no_probe_lists_every_unknown(self):
        p = verify_account(self.db, store, "acc1", probe=None, registry_row=self.row)
        self.assertEqual(sorted(p["unknown_fields"]), sorted(REQUIRED))

    def test_03_full_probe_is_complete(self):
        probe = {"connection": True, "session": True, "send_capability": True,
                 "limit": {"blocked": False, "known": True}}
        p = verify_account(self.db, store, "acc1", probe=probe, registry_row=self.row)
        self.assertEqual(p["verification"], "complete")
        self.assertEqual(p["unknown_fields"], [])

    def test_04_error_probe_is_not_ready(self):
        probe = {"connection": False, "session": False, "send_capability": None,
                 "limit": None, "error": "session expired"}
        p = verify_account(self.db, store, "acc1", probe=probe, registry_row=self.row)
        self.assertNotEqual(p["verification"], "complete")
        self.assertEqual(p["error"], "session expired")

    def test_05_send_capability_never_assumed(self):
        probe = {"connection": True, "session": True, "limit": None}
        p = verify_account(self.db, store, "acc1", probe=probe, registry_row=self.row)
        self.assertIsNone(p["send_capability"])
        self.assertIn("send_capability", p["unknown_fields"])

    def test_06_reasons_are_named(self):
        p = verify_account(self.db, store, "acc1", probe={"connection": True},
                           registry_row=self.row)
        codes = {r for r in p["verification_reasons"]}
        self.assertIn("session_not_checked", codes)
        self.assertIn("send_capability_not_checked", codes)


class TestCounts(Base):
    def test_07_sent_count_from_ledger(self):
        self.send("u1", "sent")
        p = verify_account(self.db, store, "acc1", registry_row=self.row)
        self.assertEqual(p["verified_messages"], 1)

    def test_08_failed_count_from_ledger(self):
        self.send("u1", "failed", error="rate limited")
        p = verify_account(self.db, store, "acc1", registry_row=self.row)
        self.assertEqual(p["failed_messages"], 1)
        self.assertEqual(p["verified_messages"], 0)

    def test_09_unknown_count_separate(self):
        self.send("u1", "unknown", error="timeout")
        p = verify_account(self.db, store, "acc1", registry_row=self.row)
        self.assertEqual(p["unknown_messages"], 1)
        self.assertEqual(p["verified_messages"], 0)

    def test_10_pending_is_reserved(self):
        self.db.reserve_send("acc1", "main", BODY, "u2", operation_id="op1")
        p = verify_account(self.db, store, "acc1", registry_row=self.row)
        self.assertEqual(p["pending_messages"], 1)

    def test_11_main_and_confirmation_are_tallied_separately(self):
        self.send("u1", "sent", kind="main")
        self.send("u1", "sent", kind="verify", op="op2")
        p = verify_account(self.db, store, "acc1", registry_row=self.row)
        self.assertEqual(p["verified_messages"], 1)
        self.assertEqual(p["confirmation"].get("sent"), 1)

    def test_12_contacts_count_is_real(self):
        p = verify_account(self.db, store, "acc1", registry_row=self.row)
        self.assertEqual(p["contacts"], 2)

    def test_13_last_success_and_failure_times(self):
        self.send("u1", "sent")
        self.send("u2", "failed", error="x")
        p = verify_account(self.db, store, "acc1", registry_row=self.row)
        self.assertIsInstance(p["last_success"], int)
        self.assertIsInstance(p["last_failure"], int)

    def test_14_recorded_limit_is_surfaced(self):
        self.db.record_limit("acc1", "main", "too many requests", retry_after_s=3600,
                             official=True)
        p = verify_account(self.db, store, "acc1", registry_row=self.row)
        self.assertTrue(p["limit"]["blocked"])
        self.assertTrue(p["limit"]["known"])

    def test_15_limit_without_official_wait_stays_unknown(self):
        self.db.record_limit("acc1", "main", "restricted", retry_after_s=0, official=False)
        p = verify_account(self.db, store, "acc1", registry_row=self.row)
        self.assertTrue(p["limit"]["blocked"])
        self.assertFalse(p["limit"]["known"])

    def test_16_probe_limit_wins_over_record(self):
        self.db.record_limit("acc1", "main", "x", retry_after_s=60, official=True)
        probe = {"connection": True, "session": True, "send_capability": True,
                 "limit": {"blocked": False, "known": True}}
        p = verify_account(self.db, store, "acc1", probe=probe, registry_row=self.row)
        self.assertFalse(p["limit"]["blocked"])

    def test_17_last_operation_is_reported(self):
        self.db.start_operation("op-1", "announce", "acc1", "k", total=3)
        p = verify_account(self.db, store, "acc1", registry_row=self.row)
        self.assertEqual(p["last_operation"]["id"], "op-1")
        self.assertEqual(p["processing"], "running")

    def test_18_verify_all_counts_levels(self):
        rows = [self.row, {"account": "acc2", "name": "Sara", "connected": True}]
        out = verify_all(self.db, store, rows, probes={})
        self.assertEqual(out["count"], 2)
        self.assertEqual(out["complete"], 0)
        self.assertEqual(out["partial"], 2)

    def test_19_verify_all_with_one_probe(self):
        rows = [self.row, {"account": "acc2", "name": "Sara", "connected": True}]
        full = {"connection": True, "session": True, "send_capability": True,
                "limit": {"blocked": False, "known": True}}
        out = verify_all(self.db, store, rows, probes={"acc1": full})
        self.assertEqual(out["complete"], 1)
        self.assertEqual(out["partial"], 1)


class TestSuggestions(Base):
    def test_20_no_accounts_suggests_adding(self):
        out = suggestions(self.db, store, [], [], {})
        self.assertEqual(out[0]["id"], "add_account")

    def test_21_unverified_accounts_suggested(self):
        p = verify_account(self.db, store, "acc1", registry_row=self.row)
        out = suggestions(self.db, store, [self.row], [p], {})
        self.assertIn("verify_accounts", [o["id"] for o in out])

    def test_22_verified_accounts_not_suggested(self):
        probe = {"connection": True, "session": True, "send_capability": True,
                 "limit": {"blocked": False, "known": True}}
        p = verify_account(self.db, store, "acc1", probe=probe, registry_row=self.row)
        out = suggestions(self.db, store, [self.row], [p], {})
        self.assertNotIn("verify_accounts", [o["id"] for o in out])

    def test_23_blocked_account_suggests_limits(self):
        self.db.record_limit("acc1", "main", "x", retry_after_s=60, official=True)
        p = verify_account(self.db, store, "acc1", registry_row=self.row)
        out = suggestions(self.db, store, [self.row], [p], {})
        self.assertIn("limits", [o["id"] for o in out])

    def test_24_failures_suggest_error_analysis(self):
        self.send("u1", "failed", error="x")
        p = verify_account(self.db, store, "acc1", registry_row=self.row)
        out = suggestions(self.db, store, [self.row], [p], {})
        self.assertIn("errors", [o["id"] for o in out])

    def test_25_unknown_results_are_offered_not_retried(self):
        self.send("u1", "unknown", error="timeout")
        p = verify_account(self.db, store, "acc1", registry_row=self.row)
        out = suggestions(self.db, store, [self.row], [p], {})
        item = next(o for o in out if o["id"] == "unknown")
        self.assertIn("دوباره", item["why"])

    def test_26_running_job_suggests_management(self):
        p = verify_account(self.db, store, "acc1", registry_row=self.row)
        out = suggestions(self.db, store, [self.row], [p], {"status": "running"})
        self.assertIn("job", [o["id"] for o in out])

    def test_27_every_suggestion_explains_why(self):
        p = verify_account(self.db, store, "acc1", registry_row=self.row)
        out = suggestions(self.db, store, [self.row], [p], {"status": "finished"})
        self.assertTrue(all(o.get("why") for o in out))


if __name__ == "__main__":
    unittest.main(verbosity=2)
