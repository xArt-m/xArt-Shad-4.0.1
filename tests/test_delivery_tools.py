"""The delivery engine through Art's tool registry.

A chat command is only real if it reaches the same rows the send loop writes.
These tests call the registered tools exactly like the orchestrator does.
"""

import os
import sys
import tempfile
import unittest
import uuid

sys.path.insert(0, "python")

from xart import store, tools                     # noqa: E402
from xart.brains import guardian, insight, sentinel  # noqa: E402
from xart.db import ShadDB                        # noqa: E402
from xart import delivery as D                    # noqa: E402


def guid(i):
    return str(uuid.UUID(int=i))


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.init(self.tmp.name)
        self.db = ShadDB(os.path.join(self.tmp.name, "t.db"))
        accounts_provider = lambda: [{"account": "acc1"}]   # noqa: E731
        brains = {"sentinel": sentinel.Sentinel(self.db, store),
                  "insight": insight.Insight(self.db, store, accounts_provider),
                  "guardian": guardian.Guardian(self.db)}
        self.reg = tools.build_registry(self.db, store, brains,
                                        accounts_provider=accounts_provider)
        for i in range(1, 31):
            self.db.upsert_contact("acc1", guid(i), "person %d" % i, "+9891%09d" % i)
        self.camp = D.create_campaign(self.db, "acc1", "camp", "متن اصلی", "تایید")
        self.cid = self.camp["id"]
        D.sync(self.db, self.cid)

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def call(self, name, args):
        """The registry wraps results: {ok, tool, permission, data}."""
        out = self.reg.call(name, args)
        self.assertTrue(out.get("ok"), out)
        return out["data"]

    def send(self, n, kind="main"):
        q = D.queue(self.db, self.cid, kind)
        for row in q[:n]:
            D.claim(self.db, self.cid, kind, row["guid"], "op")
            D.finish(self.db, self.cid, kind, row["guid"], "sent", "srv")


class DeliveryTools(Base):
    def test_tool_names_are_registered(self):
        names = set(self.reg.names())
        for need in ("refresh_campaign_stats", "get_campaign_report", "get_delivery_queue",
                     "get_delivery_groups", "get_unknown_deliveries", "resolve_unknown_delivery",
                     "confirm_recipient", "prepare_campaign_send"):
            self.assertIn(need, names)

    def test_refresh_returns_real_numbers(self):
        self.send(18)
        rep = self.call("refresh_campaign_stats", {"campaign_id": self.cid})
        self.assertEqual(rep["main"]["sent"], 18)
        self.assertEqual(rep["main"]["remaining"], 12)

    def test_report_matches_the_table(self):
        self.send(5)
        rep = self.call("get_campaign_report", {"campaign_id": self.cid})
        self.assertEqual(rep["main"]["sent"], 5)
        self.assertEqual(rep["needs_review"], 0)

    def test_queue_is_the_remainder_only(self):
        self.send(25)
        q = self.call("get_delivery_queue", {"campaign_id": self.cid, "limit": 100})
        self.assertEqual(q["count"], 5)

    def test_groups_are_separate(self):
        self.send(4)
        g = self.call("get_delivery_groups", {"campaign_id": self.cid})
        self.assertEqual(g["by_state"].get("sent"), 4)
        self.assertEqual(g["by_state"].get("pending"), 26)

    def test_unknown_deliveries_are_listed(self):
        q = D.queue(self.db, self.cid, "main")
        D.claim(self.db, self.cid, "main", q[0]["guid"], "op")
        D.finish(self.db, self.cid, "main", q[0]["guid"], "unknown", reason="timeout")
        r = self.call("get_unknown_deliveries", {"campaign_id": self.cid})
        self.assertEqual(r["count"], 1)

    def test_resolve_requires_a_real_decision(self):
        with self.assertRaises(tools.ToolError):
            self.reg.call("resolve_unknown_delivery", {"campaign_id": self.cid,
                                                       "guid": guid(1), "decision": "whatever"})

    def test_resolve_retry_requeues(self):
        q = D.queue(self.db, self.cid, "main")
        D.claim(self.db, self.cid, "main", q[0]["guid"], "op")
        D.finish(self.db, self.cid, "main", q[0]["guid"], "unknown", reason="timeout")
        r = self.call("resolve_unknown_delivery", {"campaign_id": self.cid,
                                                       "guid": q[0]["guid"], "decision": "retry"})
        self.assertTrue(r["resolved"])
        self.assertEqual(len(D.queue(self.db, self.cid, "main")), 30)

    def test_confirm_needs_a_receiver(self):
        r = self.call("confirm_recipient", {"campaign_id": self.cid, "guid": guid(1)})
        self.assertFalse(r["confirmed"])

    def test_prepare_send_counts_and_needs_confirmation(self):
        self.send(10)
        p = self.call("prepare_campaign_send", {"campaign_id": self.cid, "kind": "main"})
        self.assertEqual(p["count"], 20)
        self.assertTrue(p["requires_confirmation"])
        self.assertFalse(p["plan"]["executed"])

    def test_verify_prepare_only_includes_receivers(self):
        self.send(10)
        p = self.call("prepare_campaign_send", {"campaign_id": self.cid, "kind": "verify"})
        self.assertEqual(p["count"], 10)

    def test_unknown_campaign_is_an_error_not_a_zero(self):
        with self.assertRaises(tools.ToolError):
            self.reg.call("get_campaign_report", {"campaign_id": 9999})

    def test_missing_campaign_for_account_is_an_error(self):
        with self.assertRaises(tools.ToolError):
            self.reg.call("get_campaign_report", {"account": "acc2"})

    def test_refresh_is_audited(self):
        self.call("refresh_campaign_stats", {"campaign_id": self.cid})
        n = self.db.conn.execute(
            "SELECT COUNT(*) c FROM audit_log WHERE action='campaign_refreshed'").fetchone()["c"]
        self.assertEqual(n, 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
