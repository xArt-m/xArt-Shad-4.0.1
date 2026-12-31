import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, "python")
from xart import bridge, limits
from xart.db import ShadDB


class TestLimitsEngine(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = ShadDB(os.path.join(self.tmp.name, "l.db"))

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def test_parse_official_wait_units(self):
        self.assertEqual(limits.parse_wait("Retry after 30 seconds"), (30, True))
        self.assertEqual(limits.parse_wait("try again in 5 minutes"), (300, True))
        self.assertEqual(limits.parse_wait("wait 2 hours"), (7200, True))
        self.assertEqual(limits.parse_wait("۳۰ ثانیه دیگر"), (30, True))
        self.assertEqual(limits.parse_wait("حاول بعد 45 ثانية"), (45, True))
        self.assertEqual(limits.parse_wait("no duration here"), (0, False))

    def test_classification_separates_network_and_auth(self):
        net = limits.classify_error("Connection timed out while sending")
        self.assertEqual(net["kind"], "network")
        self.assertFalse(net["restricted"])

        auth = limits.classify_error("Session expired, unauthorized")
        self.assertEqual(auth["kind"], "auth")
        self.assertFalse(auth["restricted"])

        res = limits.classify_error("Too many requests: retry after 120 seconds")
        self.assertEqual(res["kind"], "restriction")
        self.assertTrue(res["restricted"])
        self.assertTrue(res["official"])
        self.assertEqual(res["retry_after_s"], 120)

        fa = limits.classify_error("محدودیت ارسال: تلاش مجدد پس از 60 ثانیه")
        self.assertEqual(fa["kind"], "restriction")
        self.assertEqual(fa["retry_after_s"], 60)
        self.assertTrue(fa["official"])

    def test_restriction_blocks_capacity_and_persists(self):
        info = limits.record_error(self.db, "acc1", "Flood limit: try again in 10 minutes")
        self.assertEqual(info["kind"], "restriction")
        cap = limits.capacity(self.db, "acc1", requested=50)
        self.assertTrue(cap["blocked"])
        self.assertTrue(cap["known"])
        self.assertEqual(cap["allowed"], 0)
        self.assertGreater(cap["wait_remaining_s"], 500)
        # other accounts are NOT used to bypass: their own capacity stays independent
        self.assertFalse(limits.capacity(self.db, "acc2", requested=50)["blocked"])

    def test_unknown_duration_is_reported_unknown_not_guessed(self):
        limits.record_error(self.db, "acc1", "Temporarily blocked")
        cap = limits.capacity(self.db, "acc1", requested=10)
        self.assertTrue(cap["blocked"])
        self.assertFalse(cap["known"])
        self.assertEqual(cap["wait_remaining_s"], 0)
        for lang in ("en", "fa", "ar"):
            self.assertIn("UNKNOWN" if lang == "en" else ("نامشخص" if lang == "fa" else "غير معروف"),
                          limits.explain(cap["limit"], lang))

    def test_expired_limit_does_not_block(self):
        self.db.record_limit("acc1", "send", "rate limit", retry_after_s=1,
                             official=True, now=1000)
        self.assertIsNone(self.db.active_limit("acc1", now=1010))
        self.assertFalse(limits.capacity(self.db, "acc1", requested=5)["blocked"])

    def test_explanations_are_trilingual_and_never_promise_bypass(self):
        info = limits.classify_error("Too many requests, retry after 300 seconds")
        for lang in ("en", "fa", "ar"):
            text = limits.explain(info, lang)
            self.assertTrue(text)
            self.assertNotIn("bypass", text.lower())
            self.assertNotIn("other account", text.lower())

    def test_audit_log_records_and_rejects_secrets_shape(self):
        self.db.add_audit("campaign_preview", "account=acc1 eligible=12", "acc1")
        rows = self.db.get_audit(10)
        self.assertEqual(rows[0]["action"], "campaign_preview")
        self.assertEqual(rows[0]["account"], "acc1")


class TestJobBlockedByLimit(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        bridge._state["ready"] = False
        bridge._state["db"] = None
        bridge._state["art"] = None
        # A previous suite may have left a running job behind; this suite needs a
        # clean slot to prove that a restricted account cannot start one.
        bridge._job = None
        bridge.init(os.path.join(self.tmp.name, "h"), os.path.join(self.tmp.name, "d"))

    def tearDown(self):
        db = bridge._state.get("db")
        if db is not None:
            db.close()
        bridge._state["db"] = None
        bridge._state["art"] = None
        bridge._state["ready"] = False
        self.tmp.cleanup()

    def test_job_start_refuses_restricted_account(self):
        db = bridge._get_db()
        db.upsert_contact("acc1", "u1", display_name="Ali")
        limits.record_error(db, "acc1", "Too many requests, retry after 600 seconds")
        token = "t1"
        bridge._prepared[token] = [{"acc": "acc1", "kind": "main",
                                    "items": [("u1", "hello")], "done_file": "x.txt"}]
        r = json.loads(bridge.call("job_start", json.dumps({"token": token})))
        self.assertFalse(r["ok"])
        self.assertIn("محدودیت", r["error"])
        self.assertIsNone(bridge._job)
        # token was consumed: a blocked attempt cannot silently retry
        self.assertNotIn(token, bridge._prepared)

    def test_limits_status_bridge_shape(self):
        db = bridge._get_db()
        db.record_limit("acc1", "send", "rate limit", retry_after_s=60, official=True)
        r = json.loads(bridge.call("limits_status", json.dumps({"lang": "en"})))
        self.assertTrue(r["ok"])
        row = [x for x in r["data"]["accounts"] if x["account"] == "acc1"][0]
        self.assertTrue(row["blocked"])
        self.assertIn("Wait", row["explanation"])

    def test_audit_bridge_rejects_secrets(self):
        bad = json.loads(bridge.call("audit_add", json.dumps({"action": "login_otp_code"})))
        self.assertFalse(bad["ok"])
        ok = json.loads(bridge.call("audit_add", json.dumps({"action": "login_started", "detail": "phone masked"})))
        self.assertTrue(ok["ok"])
        got = json.loads(bridge.call("audit_log", "{}"))
        self.assertEqual(got["data"]["entries"][0]["action"], "login_started")


if __name__ == "__main__":
    unittest.main(verbosity=2)
