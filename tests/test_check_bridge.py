"""Bridge wiring of the per-account check and the detection engine (mandate §13, §20).

The check must be reachable from the app — not only from a test — and it must say
honestly when the client cannot provide the server history.
"""
import json
import os
import sys
import tempfile
import unittest
import uuid

sys.path.insert(0, "python")
from xart import bridge as br
from xart import check, delivery as D, store

MAIN = "سلام {name}\nاین پیام اصلی کمپین است. لطفاً تایید کنید."
VERIFY = "سلام {name}\nممنون که پیام ما را دیدید. برای نهایی شدن، کلمه «تایید» را بفرستید."


def guid(i):
    return str(uuid.UUID(int=i))


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.init(self.tmp.name)
        store.save_msg(MAIN)
        br._state["data"] = self.tmp.name
        br._state["db"] = None
        br._state["art"] = None
        self.db = br._get_db()
        D.init(self.db)
        self.camp = D.create_campaign(self.db, "acc1", "campaign", MAIN, VERIFY)
        self.cid = self.camp["id"]
        for i in range(1, 31):
            self.db.upsert_contact("acc1", guid(i), "person %d" % i, "+9891%08d" % i)
        D.sync(self.db, self.cid)
        for i in range(1, 21):
            D.claim(self.db, self.cid, "main", guid(i))
            D.finish(self.db, self.cid, "main", guid(i), "sent", server_message_id="7%04d" % i)
        self._saved = {"_has_session": br._has_session}
        br._has_session = lambda acc: False

    def tearDown(self):
        for k, v in self._saved.items():
            setattr(br, k, v)
        try:
            br._get_db().close()
        except Exception:
            pass
        br._state["db"] = None
        br._state["art"] = None
        br._state["data"] = None
        self.tmp.cleanup()


class TestBridgeCheck(Base):
    def test_check_runs_from_the_bridge_and_saves_a_report(self):
        r = br.m_account_check({"account": "acc1"})
        self.assertEqual(len(r["steps"]), 15)
        self.assertEqual(r["stats"]["total"], 30)
        self.assertEqual(r["stats"]["main_delivered"], 20)
        self.assertEqual(r["stats"]["main_remaining"], 10)
        self.assertEqual(r["account"], "acc1")

    def test_server_history_is_declared_missing_not_faked(self):
        r = br.m_account_check({"account": "acc1"})
        self.assertIn("server_history", r["needs_check"])
        self.assertEqual(r["source"], "local_db")
        self.assertFalse(r["history_checked"])

    def test_the_saved_report_is_readable(self):
        br.m_account_check({"account": "acc1"})
        out = br.m_account_check_last({"account": "acc1"})
        self.assertEqual(out["report"]["campaign_id"], self.cid)

    def test_a_group_opens_its_real_contacts(self):
        br.m_account_check({"account": "acc1"})
        out = br.m_account_check_contacts({"account": "acc1", "group": "main_delivered"})
        self.assertEqual(out["total"], 20)
        self.assertTrue(all(i["guid"] for i in out["items"]))
        self.assertTrue(all(i["name"].startswith("person") for i in out["items"]))

    def test_the_non_receiver_group_is_the_real_remainder(self):
        br.m_account_check({"account": "acc1"})
        out = br.m_account_check_contacts({"account": "acc1", "group": "non_receivers"})
        self.assertEqual(out["total"], 10)

    def test_bad_account_name_is_refused(self):
        with self.assertRaises(ValueError):
            br.m_account_check({"account": "../x"})

    def test_no_report_yet_is_an_honest_empty_answer(self):
        out = br.m_account_check_contacts({"account": "acc1", "group": "confirmed"})
        self.assertEqual(out["total"], 0)
        self.assertEqual(out["reason"], "no_report")


if __name__ == "__main__":
    unittest.main(verbosity=2)
