"""End-to-end tests for the three brains, the tool registry and the 1000-contact
scan scenario described in the directive."""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, "python")
from xart import bridge, store
from xart.ai import Art
from xart.brains import Guardian, Insight, Sentinel
from xart.db import content_hash
from xart.tools import ToolError, build_registry

MAIN = "متن اصلی کمپین آزمایشی"
VERIFY = "شماره شما {phone} است"


def make_env(tmp):
    store.init(tmp)
    from xart.db import ShadDB
    return ShadDB(os.path.join(tmp, "brains.db"))


class TestSentinelScan1000(unittest.TestCase):
    """300 sent · 200 not sent · 100 no phone · 400 unknown = 1000 contacts."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = make_env(self.tmp.name)
        store.save_msg(MAIN)
        store.write_text("verify_template.txt", VERIFY)
        self.users = []
        for i in range(1000):
            guid = "u%04d" % i
            phone = "" if 500 <= i < 600 else ("0912%07d" % i)
            self.users.append({"guid": guid, "first_name": "C%d" % i, "last_name": "",
                               "phone": phone, "username": "u%d" % i,
                               "last_online": 1000 + i, "deleted": False})
        store.jsave("contacts_acc1.json", {"users": self.users})
        for u in self.users:
            self.db.upsert_contact("acc1", u["guid"], display_name=u["first_name"], phone=u["phone"])
        # 300 delivered, 400 unknown, 200 remaining explicitly not sent (state written by scan)
        for i in range(300):
            self.db.record_send_result("acc1", "u%04d" % i, "main", MAIN, "sent", "s%d" % i)
        for i in range(600, 1000):
            self.db.record_send_result("acc1", "u%04d" % i, "main", MAIN, "unknown", error="Timeout")
        self.sentinel = Sentinel(self.db, store)

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def test_scan_classifies_every_contact_exactly_once(self):
        r = self.sentinel.scan("acc1", MAIN, VERIFY)
        c = r["counts"]
        self.assertEqual(r["total"], 1000)
        self.assertTrue(r["complete"])
        self.assertEqual(c["main_sent"], 300)
        self.assertEqual(c["main_unknown"], 400)
        self.assertEqual(c["no_private_chat"], 100)
        self.assertEqual(c["main_not_sent"], 200)
        # main dimensions partition the audience exactly once
        self.assertEqual(sum(c.values()), 1000)
        self.assertEqual(r["confirmation"]["not_sent"], 300)
        self.assertEqual(r["eligible_not_sent"], 200)

    def test_unknown_is_never_treated_as_not_sent(self):
        self.sentinel.scan("acc1", MAIN, VERIFY)
        kept, removed, _ = self.db.audience_filter(
            "acc1", "main_not_sent", ["u%04d" % i for i in range(600, 1000)], MAIN, VERIFY)
        self.assertEqual(kept, [])          # 400 unknown contacts excluded from sending
        self.assertEqual(removed, 400)

    def test_previously_delivered_are_excluded(self):
        self.sentinel.scan("acc1", MAIN, VERIFY)
        all_guids = ["u%04d" % i for i in range(1000)]
        kept, removed, missing = self.db.audience_filter("acc1", "main_not_sent", all_guids, MAIN, VERIFY)
        self.assertEqual(len(kept), 200)
        self.assertEqual(removed, 800)
        self.assertEqual(sorted(kept), ["u%04d" % i for i in range(300, 500)])
        for g in ("u0000", "u0299", "u0600", "u0999", "u0500"):
            self.assertNotIn(g, kept)

    def test_scan_persists_states_and_survives_reopen(self):
        self.sentinel.scan("acc1", MAIN, VERIFY)
        self.db.close()
        from xart.db import ShadDB
        db2 = ShadDB(os.path.join(self.tmp.name, "brains.db"))
        states = db2.counts_by_state("acc1")
        self.assertEqual(states.get("MAIN_NOT_SENT"), 200)
        self.assertEqual(states.get("MAIN_STATUS_UNKNOWN"), 400)
        self.assertEqual(states.get("NO_PRIVATE_CHAT"), 100)
        db2.close()
        self.db = ShadDB(os.path.join(self.tmp.name, "brains.db"))

    def test_scan_without_contacts_reports_reason_not_zeros(self):
        r = self.sentinel.scan("ghost", MAIN, VERIFY)
        self.assertFalse(r["complete"])
        self.assertEqual(r["reason"], "no_local_contacts")
        self.assertEqual(r["counts"], {})

    def test_verify_stage_only_for_main_delivered(self):
        self.sentinel.scan("acc1", MAIN, VERIFY)
        kept, removed, _ = self.db.audience_filter(
            "acc1", "main_sent_no_verify", ["u%04d" % i for i in range(1000)], MAIN, VERIFY)
        self.assertEqual(len(kept), 300)     # only the delivered ones, none of the unknown
        self.assertEqual(removed, 700)


class TestInsight(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = make_env(self.tmp.name)
        self.db.upsert_contact("acc1", "u1", display_name="A", phone="09120000001")
        self.db.record_send_result("acc1", "u1", "main", MAIN, "sent", "x1")
        regs = [{"account": "acc1", "name": "Main", "connected": True, "status": "ok"},
                {"account": "acc2", "name": "Second", "connected": False, "status": "expired"}]
        self.insight = Insight(self.db, store, lambda: regs, lambda limit=5: [])

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def test_numbers_match_database(self):
        r = self.insight.account_report("acc1")
        self.assertEqual(r["total_contacts"], 1)
        self.assertEqual(r["main_sent"], 1)
        self.assertEqual(r["data_source"], "local_db")
        self.assertTrue(r["known"])

    def test_unknown_account_is_reported_as_unknown_not_zero(self):
        r = self.insight.account_report("ghost")
        self.assertFalse(r["known"])
        self.assertIsNone(r["with_private_chat"])
        self.assertEqual(r["data_source"], "local_db")

    def test_summary_counts_all_accounts(self):
        s = self.insight.summary()
        self.assertEqual(s["accounts"], 2)
        self.assertEqual(s["connected"], 1)
        self.assertEqual(s["needs_login"], 1)

    def test_needs_relogin_detects_expired(self):
        rows = self.insight.needs_relogin()
        self.assertEqual([r["account"] for r in rows], ["acc2"])


class TestGuardian(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = make_env(self.tmp.name)
        self.g = Guardian(self.db, "en")

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def test_kb_is_versioned_and_sourced(self):
        st = self.g.kb_status()
        self.assertTrue(st["version"])
        self.assertGreaterEqual(st["entries"], 5)
        for e in self.g.kb["entries"]:
            self.assertTrue(e.get("source"), e["id"])
            self.assertIn(e["certainty"], ("confirmed", "documented", "uncertain"))

    def test_official_wait_is_confirmed(self):
        r = self.g.explain_error("Too many requests, retry after 120 seconds", "en")
        self.assertEqual(r["kind"], "restriction")
        self.assertEqual(r["certainty"], "confirmed")
        self.assertEqual(r["retry_after_s"], 120)

    def test_unknown_duration_stays_uncertain(self):
        r = self.g.explain_error("Temporarily blocked", "fa")
        self.assertEqual(r["kind"], "restriction")
        self.assertIn(r["certainty"], ("documented", "uncertain"))
        self.assertEqual(r["retry_after_s"], 0)

    def test_no_invented_send_threshold(self):
        r = self.g.threshold_question("en")
        self.assertFalse(r["answerable"])
        self.assertIn("does not publish", r["explanation"])

    def test_why_restricted_reads_real_errors(self):
        self.db.record_limit("acc1", "send", "flood", retry_after_s=60, official=True)
        self.db.add_audit("error_restriction", "acc1", account="acc1")
        r = self.g.why_restricted("acc1", "en")
        self.assertTrue(r["restricted"])
        self.assertTrue(r["wait_known"])

    def test_can_continue_blocks_restricted_account(self):
        self.db.record_limit("acc1", "send", "flood", retry_after_s=600, official=True)
        self.assertFalse(self.g.can_continue("acc1")["allowed"])
        self.assertTrue(self.g.can_continue("acc2")["allowed"])


class TestToolRegistry(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = make_env(self.tmp.name)
        self.db.upsert_contact("acc1", "u1", display_name="A", phone="09120000001")
        self.art = Art(self.db, store, lambda: [{"account": "acc1", "connected": True}],
                       lambda limit=5: [])
        self.art.lang = "en"

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def test_manifest_has_the_documented_tools(self):
        names = set(self.art.tools.names())
        for required in ("list_accounts", "get_account_status", "get_account_statistics",
                         "scan_account", "analyze_message_history", "get_campaign_statistics",
                         "get_recipient_status", "get_default_profile", "update_account_name",
                         "update_account_bio", "get_app_settings", "update_app_settings",
                         "get_ai_status", "get_operation_status", "cancel_operation",
                         "generate_report"):
            self.assertIn(required, names)

    def test_unknown_tool_is_an_error(self):
        with self.assertRaises(ToolError):
            self.art.tools.call("hack_the_platform", {})

    def test_sensitive_tool_returns_plan_not_side_effect(self):
        out = self.art.tools.call("update_account_name", {"account": "acc1", "text": "X"})
        self.assertTrue(out["data"]["requires_confirmation"])
        self.assertEqual(out["data"]["plan"]["type"], "set_account_name")

    def test_every_call_is_audited(self):
        self.art.tools.call("get_account_status", {"account": "acc1"})
        audit = self.db.get_audit(20)
        self.assertTrue(any(a["action"] == "tool_call" for a in audit))

    def test_tool_errors_are_structured(self):
        out = self.art.call_tool("get_account_status", {})
        self.assertFalse(out["ok"])
        self.assertEqual(out["code"], "NO_ACCOUNT")

    def test_scan_tool_is_real(self):
        store.save_msg(MAIN)
        out = self.art.call_tool("scan_account", {"account": "acc1"}, "acc1")
        self.assertTrue(out["ok"])
        self.assertEqual(out["data"]["total"], 1)


class TestBrainsThroughBridge(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        bridge._state["ready"] = False
        bridge._state["db"] = None
        bridge._state["art"] = None
        bridge.init(os.path.join(self.tmp.name, "h"), os.path.join(self.tmp.name, "d"))
        store.save_msg(MAIN)
        db = bridge._get_db()
        for i in range(10):
            db.upsert_contact("acc1", "g%d" % i, display_name="C%d" % i,
                              phone="" if i == 9 else ("0912000000%d" % i))
        for i in range(4):
            db.record_send_result("acc1", "g%d" % i, "main", MAIN, "sent", "m%d" % i)

    def tearDown(self):
        db = bridge._state.get("db")
        if db is not None:
            db.close()
        bridge._state["db"] = None
        bridge._state["art"] = None
        bridge._state["ready"] = False
        self.tmp.cleanup()

    def test_brains_endpoint(self):
        d = json.loads(bridge.call("ai_brains", "{}"))["data"]
        self.assertEqual([b["id"] for b in d["brains"]], ["sentinel", "insight", "guardian"])
        self.assertTrue(d["knowledge_base"]["version"])
        self.assertFalse(d["llm_bundled"])

    def test_scan_endpoint_and_chat_report(self):
        r = json.loads(bridge.call("ai_scan_account", json.dumps({"account": "acc1"})))
        self.assertTrue(r["ok"])
        self.assertEqual(r["data"]["data"]["counts"]["main_sent"], 4)
        chat = json.loads(bridge.call("ai_chat", json.dumps(
            {"text": "اکانت رو اسکن کن", "account": "acc1"})))["data"]
        self.assertEqual(chat["intent"], "scan_account")
        self.assertIn("اسکن", chat["reply"])

    def test_threshold_question_never_invents_a_number(self):
        chat = json.loads(bridge.call("ai_chat", json.dumps(
            {"text": "با چند ارسال محدود میشه؟", "account": "acc1"})))["data"]
        self.assertEqual(chat["intent"], "threshold_question")
        self.assertNotRegex(chat["reply"], r"\b\d{2,}\b")

    def test_tool_manifest_endpoint(self):
        d = json.loads(bridge.call("ai_tools", "{}"))["data"]
        self.assertGreaterEqual(len(d["tools"]), 16)
        self.assertTrue(all(t["permission"] in ("read", "write", "sensitive") for t in d["tools"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
