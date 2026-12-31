"""The AI dashboard shows real state, and unnamed data says "not checked" (§5).

Every number must come from a table or from the model manager. These checks call
the same bridge method the dashboard calls.
"""

import os
import sys
import tempfile
import unittest
import uuid

sys.path.insert(0, "python")

from xart import bridge, delivery as D, store   # noqa: E402


def guid(i):
    return str(uuid.UUID(int=i))


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.init(self.tmp.name)
        bridge._state["data"] = self.tmp.name
        bridge._state["db"] = None
        bridge._state["art"] = None
        self.db = bridge._get_db()
        for i in range(1, 21):
            self.db.upsert_contact("acc1", guid(i), "person %d" % i, "+9891%09d" % i)

    def tearDown(self):
        try:
            bridge._get_db().close()
        except Exception:
            pass
        bridge._state["db"] = None
        bridge._state["art"] = None
        bridge._state["data"] = None
        self.tmp.cleanup()

    def campaign(self, name="camp", main="متن اصلی", verify="متن تایید"):
        c = D.create_campaign(self.db, "acc1", name, main, verify)
        D.sync(self.db, c["id"])
        return c["id"]

    def send(self, cid, n, kind="main"):
        for row in D.queue(self.db, cid, kind)[:n]:
            D.claim(self.db, cid, kind, row["guid"], "op")
            D.finish(self.db, cid, kind, row["guid"], "sent", "srv")


class Dashboard(Base):
    def test_numbers_come_from_the_table(self):
        cid = self.campaign()
        self.send(cid, 6)
        d = bridge.m_art_dashboard({})
        self.assertEqual(d["totals"]["main_sent"], 6)
        self.assertEqual(d["totals"]["main_remaining"], 14)
        self.assertEqual(d["contacts"]["total"], 20)

    def test_confirmations_are_counted(self):
        cid = self.campaign()
        self.send(cid, 8)
        for row in D.queue(self.db, cid, "verify")[:3]:
            D.claim(self.db, cid, "verify", row["guid"], "op")
            D.finish(self.db, cid, "verify", row["guid"], "sent", "srv")
        d = bridge.m_art_dashboard({})
        self.assertEqual(d["totals"]["verify_sent"], 3)
        self.assertEqual(d["totals"]["verify_awaiting"], 5)

    def test_unknown_and_failed_are_separate(self):
        cid = self.campaign()
        rows = D.queue(self.db, cid, "main")
        D.claim(self.db, cid, "main", rows[0]["guid"], "op")
        D.finish(self.db, cid, "main", rows[0]["guid"], "unknown", reason="timeout")
        D.claim(self.db, cid, "main", rows[1]["guid"], "op")
        D.finish(self.db, cid, "main", rows[1]["guid"], "failed", reason="x")
        d = bridge.m_art_dashboard({})
        self.assertEqual(d["totals"]["main_unknown"], 1)
        self.assertEqual(d["totals"]["main_failed"], 1)
        self.assertEqual(d["totals"]["main_sent"], 0)

    def test_nothing_is_invented_without_a_campaign(self):
        d = bridge.m_art_dashboard({})
        self.assertEqual(d["campaigns"], [])
        self.assertEqual(d["data_source"], "no_campaign")
        self.assertEqual(d["totals"]["main_sent"], 0)
        self.assertEqual(d["last_refresh"], 0)

    def test_texts_are_reported(self):
        self.campaign(main="سلام دوستان", verify="تایید کنید")
        d = bridge.m_art_dashboard({})
        self.assertIn("سلام", d["texts"]["main"])
        self.assertIn("تایید", d["texts"]["verify"])

    def test_refresh_time_is_stored(self):
        cid = self.campaign()
        D.refresh(self.db, cid)
        d = bridge.m_art_dashboard({})
        self.assertGreater(d["last_refresh"], 0)

    def test_model_is_reported_without_claiming_it_is_loaded(self):
        d = bridge.m_art_dashboard({})
        self.assertIn("model", d)
        if not d["model"]["present"]:
            self.assertFalse(d["model"]["active"])

    def test_two_campaigns_are_summed_but_kept_separate(self):
        a = self.campaign("a", "متن الف", "تایید الف")
        b = self.campaign("b", "متن ب", "تایید ب")
        self.send(a, 4)
        self.send(b, 3)
        d = bridge.m_art_dashboard({})
        self.assertEqual(len(d["campaigns"]), 2)
        self.assertEqual(d["totals"]["main_sent"], 7)

    def test_accounts_block_exists_even_without_sessions(self):
        d = bridge.m_art_dashboard({})
        self.assertIn("total", d["accounts"])
        self.assertEqual(d["accounts"]["total"], 0)


class ProfileName(Base):
    def test_name_roundtrip(self):
        self.assertEqual(bridge.m_profile_name({"name": "ابوالفضل"})["name"], "ابوالفضل")
        self.assertEqual(bridge.m_profile_name({})["name"], "ابوالفضل")

    def test_name_is_trimmed_and_capped(self):
        bridge.m_profile_name({"name": "  " + "x" * 80 + "  "})
        self.assertEqual(len(bridge.m_profile_name({})["name"]), 40)

    def test_control_characters_are_refused(self):
        with self.assertRaises(ValueError):
            bridge.m_profile_name({"name": "bad\x00name"})

    def test_name_survives_reopen(self):
        bridge.m_profile_name({"name": "مریم"})
        store.init(self.tmp.name)          # fresh load of the same data dir
        self.assertEqual(bridge.m_profile_name({})["name"], "مریم")

    def test_dashboard_carries_the_name(self):
        bridge.m_profile_name({"name": "سارا"})
        self.assertEqual(bridge.m_art_dashboard({})["user"]["name"], "سارا")


if __name__ == "__main__":
    unittest.main(verbosity=2)
