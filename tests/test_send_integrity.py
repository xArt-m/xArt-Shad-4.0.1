"""The mandatory send-integrity tests (executive order, §8).

Twelve checks, each one running against the real SQLite tables and the real
delivery engine — no UI mock, no counter that was not derived from a row:

 1  main text survives closing and reopening the app
 2  verify text is stored and restored independently
 3  changing one campaign's text leaves another campaign untouched
 4  a successful main send is never repeated
 5  the verify text goes only to contacts whose main was really delivered
 6  rerunning a campaign never duplicates a send
 7  killing the app mid-send leaves the row unknown (never "sent")
 8  losing the connection records unknown and blocks a blind resend
 9  pressing run twice creates one operation, not two
10  «به‌روزرسانی وضعیت ارسال» matches the real records (and sends nothing)
11  the send history survives a text change
12  the saved text is the text the engine actually transmits
"""
import os
import sys
import tempfile
import threading
import unittest
import uuid

sys.path.insert(0, "python")
from xart import bridge as br
from xart import delivery as D
from xart import store
from xart.db import ShadDB

MAIN = "سلام {name}\nمتن اصلی کمپین آزمایشی است؛ لطفاً تأیید کنید."
MAIN2 = "سلام {name}\nنسخهٔ دوم متن اصلی؛ لطفاً تأیید کنید."
VERIFY = "سلام {name}\nبرای ثبت، کلمهٔ «تایید» را بفرستید."


def guid(i):
    return str(uuid.UUID(int=i))


class SendIntegrity(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        store.init(self.root)
        store.save_msg(MAIN)
        br._state["data"] = self.root
        br._state["db"] = None
        self.db = br._get_db()
        D.init(self.db)
        self.cid = D.create_campaign(self.db, "acc1", "camp", MAIN, VERIFY)["id"]
        for i in range(1, 101):
            self.db.upsert_contact("acc1", guid(i), "person %d" % i, "+9891%08d" % i)
        D.sync(self.db, self.cid)

    def tearDown(self):
        try:
            br._get_db().close()
        except Exception:
            pass
        br._state["db"] = None
        br._state["data"] = None
        self.tmp.cleanup()

    # -- real helpers ---------------------------------------------------
    def send(self, kind, g, result="sent", server_id=""):
        ok, row, why = D.claim(self.db, self.cid, kind, g)
        if not ok:
            return False
        D.finish(self.db, self.cid, kind, g, result,
                 server_message_id=server_id or ("srv-" + g[-4:]))
        return True

    def main_sent(self):
        return self.db.conn.execute(
            "SELECT COUNT(*) c FROM contact_deliveries WHERE campaign_id=? AND kind='main'"
            " AND state IN ('sent','confirmed')", (self.cid,)).fetchone()["c"]

    def history(self):
        return self.db.conn.execute(
            "SELECT COUNT(*) c FROM message_history WHERE campaign_id=?", (self.cid,)).fetchone()["c"]

    # ------------------------------------------------------------- 1 & 2
    def test_01_main_text_survives_reopen(self):
        br.m_text_save({"campaign_id": self.cid, "kind": "main", "body": MAIN2,
                        "dry_run": False, "confirm": True})
        path = self.db.path
        self.db.close()
        br._state["db"] = None
        again = ShadDB(path)
        try:
            self.assertEqual(D.text_for(again, self.cid, "main")["body"], MAIN2)
        finally:
            again.close()
            br._state["db"] = self.db

    def test_02_verify_text_is_independent_across_reopen(self):
        br.m_text_save({"campaign_id": self.cid, "kind": "verify", "body": "متن تأیید تازه",
                        "dry_run": False, "confirm": True})
        path = self.db.path
        self.db.close()
        br._state["db"] = None
        again = ShadDB(path)
        try:
            self.assertEqual(D.text_for(again, self.cid, "verify")["body"], "متن تأیید تازه")
            self.assertEqual(D.text_for(again, self.cid, "main")["body"], MAIN)
        finally:
            again.close()
            br._state["db"] = self.db

    def test_03_other_campaign_is_untouched(self):
        other = D.create_campaign(self.db, "acc1", "second", "متن کمپین دوم", "تأیید دوم")
        before = D.text_for(self.db, other["id"], "main")["body"]
        before_ver = D.text_for(self.db, other["id"], "verify")["body"]
        br.m_text_save({"campaign_id": self.cid, "kind": "main", "body": MAIN2,
                        "dry_run": False, "confirm": True})
        br.m_text_save({"campaign_id": self.cid, "kind": "verify", "body": "تأیید این کمپین",
                        "dry_run": False, "confirm": True})
        self.assertEqual(D.text_for(self.db, other["id"], "main")["body"], before)
        self.assertEqual(D.text_for(self.db, other["id"], "verify")["body"], before_ver)
        self.assertNotEqual(self.cid, other["id"])

    # ------------------------------------------------------------- 4 & 5
    def test_04_a_successful_main_send_is_never_repeated(self):
        self.assertTrue(self.send("main", guid(1)))
        ok, row, why = D.claim(self.db, self.cid, "main", guid(1))
        self.assertFalse(ok)
        self.assertEqual(why, "state_sent")
        self.assertNotIn(guid(1), {r["guid"] for r in D.queue(self.db, self.cid, "main")})
        # an edit must not reopen it either
        br.m_text_save({"campaign_id": self.cid, "kind": "main", "body": MAIN2,
                        "dry_run": False, "confirm": True})
        ok, _, _ = D.claim(self.db, self.cid, "main", guid(1))
        self.assertFalse(ok)
        self.assertNotIn(guid(1), {r["guid"] for r in D.queue(self.db, self.cid, "main")})

    def test_05_verify_only_after_a_proven_main(self):
        ok, row, why = D.claim(self.db, self.cid, "verify", guid(50))
        self.assertFalse(ok)
        self.assertEqual(why, "main_not_delivered")
        self.assertTrue(self.send("main", guid(50)))
        ok, row, why = D.claim(self.db, self.cid, "verify", guid(50))
        self.assertTrue(ok, why)
        D.finish(self.db, self.cid, "verify", guid(50), "sent", server_message_id="v50")
        # a second verify is refused
        ok, _, why = D.claim(self.db, self.cid, "verify", guid(50))
        self.assertFalse(ok)
        self.assertEqual(why, "state_sent")

    # --------------------------------------------------------------- 6
    def test_06_rerun_never_duplicates(self):
        sent = set()
        for i in range(1, 61):
            self.assertTrue(self.send("main", guid(i)))
            sent.add(guid(i))
        queue2 = {r["guid"] for r in D.queue(self.db, self.cid, "main")}
        self.assertEqual(len(queue2), 40)
        self.assertFalse(queue2 & sent)
        for g in list(queue2)[:10]:
            self.assertTrue(self.send("main", g))
        self.assertEqual(self.main_sent(), 70)
        self.assertEqual(self.history(), 70)
        again = {r["guid"] for r in D.queue(self.db, self.cid, "main")}
        self.assertEqual(len(again), 30)

    # ------------------------------------------------------------- 7 & 8
    def test_07_interrupted_operation_is_unknown_not_sent(self):
        ok, row, _ = D.claim(self.db, self.cid, "main", guid(5))
        self.assertTrue(ok)
        self.assertEqual(row["state"], "sending")
        # the app dies here: no finish() is ever called
        recovered = D.recover(self.db)
        self.assertEqual(len(recovered), 1)
        state = self.db.conn.execute(
            "SELECT state, reason FROM contact_deliveries WHERE campaign_id=? AND guid=? AND kind='main'",
            (self.cid, guid(5))).fetchone()
        self.assertEqual(state["state"], "unknown")
        self.assertEqual(state["reason"], "operation_interrupted")
        # unknown is never retried automatically and never counted as sent
        self.assertNotIn(guid(5), {r["guid"] for r in D.queue(self.db, self.cid, "main")})
        self.assertNotIn(guid(5), {r["guid"] for r in D.queue(self.db, self.cid, "main", include_failed=True)})
        ok, _, why = D.claim(self.db, self.cid, "main", guid(5))
        self.assertFalse(ok)
        self.assertEqual(why, "state_unknown")
        self.assertIn(guid(5), {r["guid"] for r in D.review_list(self.db, self.cid)})

    def test_08_network_loss_blocks_a_blind_resend(self):
        ok, _, _ = D.claim(self.db, self.cid, "main", guid(6))
        self.assertTrue(ok)
        D.finish(self.db, self.cid, "main", guid(6), "unknown", reason="network_timeout")
        row = self.db.conn.execute(
            "SELECT state FROM contact_deliveries WHERE campaign_id=? AND guid=? AND kind='main'",
            (self.cid, guid(6))).fetchone()
        self.assertEqual(row["state"], "unknown")
        ok, _, why = D.claim(self.db, self.cid, "main", guid(6))
        self.assertFalse(ok)
        self.assertEqual(why, "state_unknown")
        self.assertNotIn(guid(6), {r["guid"] for r in D.queue(self.db, self.cid, "main")})

    # --------------------------------------------------------------- 9
    def test_09_two_runs_create_one_operation(self):
        results = []
        barrier = threading.Barrier(2)

        def attempt():
            barrier.wait()
            results.append(D.claim(self.db, self.cid, "main", guid(9)))

        threads = [threading.Thread(target=attempt) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sum(1 for ok, _, _ in results if ok), 1)
        row = self.db.conn.execute(
            "SELECT attempts FROM contact_deliveries WHERE campaign_id=? AND guid=? AND kind='main'",
            (self.cid, guid(9))).fetchone()
        self.assertEqual(row["attempts"], 1)

    # -------------------------------------------------------------- 10
    def test_10_status_button_matches_the_real_records(self):
        for i in range(1, 61):
            self.send("main", guid(i))
        for i in range(1, 21):
            self.send("verify", guid(i))
        before_main = self.main_sent()
        rep = br.m_status_refresh({"campaign_id": self.cid})
        self.assertEqual(rep["main"]["sent"], 60)
        self.assertEqual(rep["main"]["not_sent"], 40)
        self.assertEqual(rep["main"]["unknown"], 0)
        self.assertEqual(rep["verify"]["sent"], 20)
        self.assertEqual(rep["verify"]["awaiting"], 40)
        self.assertEqual(rep["verify"]["not_allowed"], 40)
        # the button itself never sends anything
        self.assertEqual(self.main_sent(), before_main)
        # and it is stored with a timestamp
        self.assertGreater(rep["checked_at"], 0)
        self.assertGreater(rep["report_id"], 0)
        stored = self.db.conn.execute(
            "SELECT COUNT(*) c FROM campaign_refreshes WHERE campaign_id=?", (self.cid,)).fetchone()["c"]
        self.assertGreaterEqual(stored, 1)

    # -------------------------------------------------------------- 11
    def test_11_history_survives_a_text_change(self):
        for i in range(1, 21):
            self.send("main", guid(i))
        self.assertEqual(self.history(), 20)
        br.m_text_save({"campaign_id": self.cid, "kind": "main", "body": MAIN2,
                        "dry_run": False, "confirm": True})
        self.assertEqual(self.history(), 20)
        old_bodies = {r["body"] for r in self.db.conn.execute(
            "SELECT body FROM message_history WHERE campaign_id=?", (self.cid,)).fetchall()}
        self.assertEqual(old_bodies, {MAIN})
        self.assertEqual(len(D.versions(self.db, self.cid, "main")), 2)

    # -------------------------------------------------------------- 12
    def test_12_saved_text_is_what_the_engine_transmits(self):
        br.m_text_save({"campaign_id": self.cid, "kind": "main", "body": MAIN2,
                        "dry_run": False, "confirm": True})
        ok, row, _ = D.claim(self.db, self.cid, "main", guid(77))
        self.assertTrue(ok)
        self.assertEqual(row["text_id"], D.text_for(self.db, self.cid, "main")["id"])
        D.finish(self.db, self.cid, "main", guid(77), "sent", server_message_id="srv-77")
        saved = self.db.conn.execute(
            "SELECT body, text_id, text_version FROM message_history WHERE campaign_id=? AND guid=?",
            (self.cid, guid(77))).fetchone()
        self.assertEqual(saved["body"], MAIN2)
        self.assertEqual(saved["text_version"], 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
