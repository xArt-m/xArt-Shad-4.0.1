import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, "python")
from xart import bridge
from xart.db import ShadDB, content_hash


class TestAudienceFilters(unittest.TestCase):
    MAIN = "متن اصلی کمپین تست"
    VERIFY = "شماره شما {phone} است"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = ShadDB(os.path.join(self.tmp.name, "f.db"))
        # a: main sent + verify sent   b: main sent only   c: nothing   d: no phone
        for guid, phone in (("a", "09120000001"), ("b", "09120000002"), ("c", "09120000003"), ("d", "")):
            self.db.upsert_contact("acc1", guid, display_name=guid.upper(), phone=phone)
        self.db.record_send_result("acc1", "a", "main", self.MAIN, "sent", "m1")
        self.db.record_send_result("acc1", "b", "main", self.MAIN, "sent", "m2")
        self.db.record_send_result("acc1", "a", "verify", self.VERIFY, "sent", "v1")

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def f(self, mode):
        kept, removed, missing = self.db.audience_filter(
            "acc1", mode, ["a", "b", "c", "d"], self.MAIN, self.VERIFY)
        return kept, removed, missing

    def test_main_not_sent(self):
        # Audience separation: a contact without a private chat ("d") cannot be a
        # main recipient, so it belongs to the no-PV audience only, never to
        # "not sent". Kept = contacts with a phone and no record for this text.
        kept, removed, _ = self.f("main_not_sent")
        self.assertEqual(sorted(kept), ["c"])
        self.assertEqual(removed, 3)

    def test_main_not_sent_excludes_unknown_and_failed(self):
        self.db.upsert_contact("acc1", "e", display_name="E", phone="09120000004")
        self.db.upsert_contact("acc1", "f", display_name="F", phone="09120000005")
        self.db.record_send_result("acc1", "e", "main", self.MAIN, "unknown", error="Timeout")
        self.db.record_send_result("acc1", "f", "main", self.MAIN, "failed", error="Flood")
        kept, _, _ = self.db.audience_filter(
            "acc1", "main_not_sent", ["a", "b", "c", "d", "e", "f"], self.MAIN, self.VERIFY)
        self.assertEqual(kept, ["c"])
        retry, _, _ = self.db.audience_filter(
            "acc1", "main_failed_retry", ["a", "b", "c", "d", "e", "f"], self.MAIN, self.VERIFY)
        self.assertEqual(retry, ["f"])

    def test_no_pv_is_phone_based(self):
        kept, removed, missing = self.f("no_pv")
        self.assertEqual(kept, ["d"])
        self.assertEqual(removed, 3)
        self.assertEqual(missing, ["d"])

    def test_main_sent_without_verify(self):
        kept, removed, _ = self.f("main_sent_no_verify")
        self.assertEqual(kept, ["b"])
        self.assertEqual(removed, 3)

    def test_verify_not_sent(self):
        kept, removed, missing = self.f("verify_not_sent")
        self.assertEqual(sorted(kept), ["b", "c", "d"])
        self.assertEqual(removed, 1)
        self.assertEqual(missing, ["d"])

    def test_filters_do_not_overlap_semantically(self):
        main_missing = set(self.f("main_not_sent")[0])
        main_only = set(self.f("main_sent_no_verify")[0])
        self.assertEqual(main_missing & main_only, set())

    def test_bad_filter_rejected(self):
        with self.assertRaises(ValueError):
            self.f("delete_everything")

    def test_normalized_hash_matches_across_forms(self):
        # ZWNJ / Arabic-Yeh differences must not create a second "sent" state.
        a = content_hash("متن اصلی کمپین تست")
        b = content_hash("متن اصلي كمپين تست")
        c = content_hash("متن\u200cاصلی کمپین تست")
        self.assertEqual(a, b)
        self.assertEqual(a, c)


class TestFilterThroughBridge(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        bridge._state["ready"] = False
        bridge._state["db"] = None
        bridge._state["art"] = None
        bridge.init(os.path.join(self.tmp.name, "h"), os.path.join(self.tmp.name, "d"))
        store = bridge.store
        store.jsave("contacts_acc1.json", {"users": [
            {"guid": "u1", "first_name": "Ali", "last_name": "", "phone": "09120000001",
             "username": "ali", "last_online": 100, "deleted": False},
            {"guid": "u2", "first_name": "Sara", "last_name": "", "phone": "09120000002",
             "username": "sara", "last_online": 200, "deleted": False},
            {"guid": "u3", "first_name": "NoPV", "last_name": "", "phone": "",
             "username": "nopv", "last_online": 300, "deleted": False},
        ]})
        store.save_msg("سلام به همه")
        db = bridge._get_db()
        db.upsert_contact("acc1", "u1", display_name="Ali", phone="09120000001")
        db.upsert_contact("acc1", "u2", display_name="Sara", phone="09120000002")
        db.upsert_contact("acc1", "u3", display_name="NoPV", phone="")
        db.record_send_result("acc1", "u1", "main", "سلام به همه", "sent", "x1")

    def tearDown(self):
        db = bridge._state.get("db")
        if db is not None:
            db.close()
        bridge._state["db"] = None
        bridge._state["art"] = None
        bridge._state["ready"] = False
        self.tmp.cleanup()

    def test_job_prepare_applies_filter_and_audits(self):
        r = json.loads(bridge.call("job_prepare", json.dumps({
            "kind": "announce", "accounts": ["acc1"], "limit": 0,
            "audience": [], "filter": "main_not_sent", "order": "newest"})))
        self.assertTrue(r["ok"], r.get("error"))
        # u1 already received the main text, u3 has no private chat: only u2 remains.
        self.assertEqual(r["data"]["total"], 1)
        info = r["data"]["infos"][0]
        self.assertEqual(info["filter"], "main_not_sent")
        self.assertEqual(info["filter_removed"], 2)
        audit = json.loads(bridge.call("audit_log", "{}"))["data"]["entries"]
        self.assertTrue(any(e["action"] == "audience_filter" for e in audit))

    def test_order_override_is_real(self):
        bridge.store.jsave("contacts_acc1.json", {"users": [
            {"guid": "u1", "first_name": "Ali", "last_name": "", "phone": "09120000009",
             "username": "a", "last_online": 100, "deleted": False},
            {"guid": "u2", "first_name": "Sara", "last_name": "", "phone": "09120000008",
             "username": "s", "last_online": 900, "deleted": False},
        ]})
        new = json.loads(bridge.call("job_prepare", json.dumps({
            "kind": "announce", "accounts": ["acc1"], "limit": 0, "filter": "all", "order": "newest"})))
        old = json.loads(bridge.call("job_prepare", json.dumps({
            "kind": "announce", "accounts": ["acc1"], "limit": 0, "filter": "all", "order": "oldest"})))
        self.assertEqual(new["data"]["sample"][0]["name"], "Sara")
        self.assertEqual(old["data"]["sample"][0]["name"], "Ali")


if __name__ == "__main__":
    unittest.main(verbosity=2)
