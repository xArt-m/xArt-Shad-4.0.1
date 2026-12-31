"""The fifteen-step per-account check (mandate §13) and its report (§15).

These are the user's own scenarios, run against the real engine:

  * 100 contacts, 60 with a proven main delivery, 40 without
  * of the 60 receivers, 20 confirm by a reply and 40 stay awaiting
  * the 40 non-receivers never appear in the verify group
  * a service history can prove a delivery the local table did not know about
  * an ambiguous reply ("باشه" with no link) confirms nobody
  * the report is saved, and its totals always add up
"""
import os
import sys
import tempfile
import unittest
import uuid

sys.path.insert(0, "python")
from xart import check, delivery as D, store
from xart.db import ShadDB

MAIN = "سلام {name}\nاین پیام اصلی کمپین است. لطفاً تایید کنید."
VERIFY = "سلام {name}\nممنون که پیام ما را دیدید. برای نهایی شدن، کلمه «تایید» را بفرستید."


def guid(i):
    return str(uuid.UUID(int=i))


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.init(self.tmp.name)
        store.save_msg(MAIN)
        self.db = ShadDB(os.path.join(self.tmp.name, "c.db"))
        D.init(self.db)
        check.init(self.db)
        self.camp = D.create_campaign(self.db, "acc1", "campaign", MAIN, VERIFY)
        self.cid = self.camp["id"]
        for i in range(1, 101):
            self.db.upsert_contact("acc1", guid(i), "person %d" % i, "+9891%08d" % i)
        D.sync(self.db, self.cid)

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def send(self, i, state="sent"):
        D.claim(self.db, self.cid, "main", guid(i))
        D.finish(self.db, self.cid, "main", guid(i), state,
                 server_message_id="9%04d" % i if state == "sent" else "",
                 reason="" if state == "sent" else "test")

    def deliver(self, n=60, confirmed=0):
        for i in range(1, n + 1):
            self.send(i)
        for i in range(1, confirmed + 1):
            D.confirm(self.db, self.cid, guid(i))


class TestFifteenSteps(Base):
    def test_the_report_has_all_fifteen_numbered_steps(self):
        r = check.run(self.db, "acc1", self.cid)
        self.assertEqual([s["n"] for s in r["steps"]], list(range(1, 16)))
        self.assertEqual([s["key"] for s in r["steps"]],
                         ["contacts", "unique_ids", "reachability", "campaign", "main_text",
                          "verify_text", "main_history", "verify_history", "main_delivered",
                          "non_receivers", "awaiting_confirmation", "confirmed", "unknown",
                          "stats", "report"])

    def test_step_one_counts_the_real_contacts(self):
        r = check.run(self.db, "acc1", self.cid)
        self.assertEqual(r["steps"][0]["value"], 100)
        self.assertEqual(r["stats"]["total"], 100)

    def test_texts_are_reported_from_the_campaign(self):
        r = check.run(self.db, "acc1", self.cid)
        self.assertEqual(r["texts"]["main"], MAIN)
        self.assertEqual(r["texts"]["verify"], VERIFY)
        self.assertTrue(r["steps"][4]["value"])
        self.assertTrue(r["steps"][5]["value"])

    def test_without_a_campaign_nothing_is_faked(self):
        self.db.conn.execute("UPDATE campaigns SET account='other'")
        self.db.conn.commit()
        r = check.run(self.db, "acc1")
        self.assertIsNone(r["campaign_id"])
        self.assertEqual(r["steps"][3]["value"], 0)
        self.assertEqual(r["stats"]["main_delivered"], 0)

    def test_the_report_is_saved_and_can_be_read_back(self):
        check.run(self.db, "acc1", self.cid)
        saved = check.last_report(self.db, "acc1")
        self.assertIsNotNone(saved)
        self.assertEqual(saved["campaign_id"], self.cid)
        self.assertEqual(saved["stats"]["total"], 100)


class TestScenarioSixtyForty(Base):
    """Mandate §22.1 and §22.2 in one account."""

    def setUp(self):
        super().setUp()
        self.deliver(60, confirmed=20)

    def test_sixty_delivered_and_forty_remaining(self):
        r = check.run(self.db, "acc1", self.cid)
        s = r["stats"]
        self.assertEqual(s["main_delivered"], 60)
        self.assertEqual(s["main_remaining"], 40)
        self.assertEqual(s["main_delivered"] + s["main_remaining"], s["total"])

    def test_twenty_confirmed_and_forty_awaiting(self):
        r = check.run(self.db, "acc1", self.cid)
        s = r["stats"]
        self.assertEqual(s["confirmed"], 20)
        self.assertEqual(s["awaiting_confirmation"], 40)

    def test_non_receivers_are_never_in_the_verify_group(self):
        r = check.run(self.db, "acc1", self.cid)
        receivers = set(r["groups"]["main_delivered"])
        awaiting = set(r["groups"]["awaiting_confirmation"])
        self.assertTrue(awaiting <= receivers)
        non = set(r["groups"]["non_receivers"])
        self.assertFalse(awaiting & non)

    def test_the_queue_never_repeats_a_delivered_main(self):
        queued = D.queue(self.db, self.cid, "main", include_failed=True)
        ids = {row["guid"] for row in queued}
        self.assertEqual(len(ids), 40)
        self.assertFalse(ids & {guid(i) for i in range(1, 61)})


class TestHistoryEvidence(Base):
    def test_a_history_match_proves_a_delivery_the_table_did_not_know(self):
        D.claim(self.db, self.cid, "main", guid(7))
        # claim -> sending, then the app dies: the row stays "sending".
        history = {guid(7): [{"id": "555", "text": MAIN, "out": True}]}
        r = check.run(self.db, "acc1", self.cid, history=history)
        row = self.db.conn.execute(
            "SELECT * FROM contact_deliveries WHERE campaign_id=? AND guid=? AND kind='main'",
            (self.cid, guid(7))).fetchone()
        self.assertEqual(row["state"], "sent")
        self.assertEqual(row["server_message_id"], "555")
        self.assertTrue(r["history_checked"])
        self.assertEqual(r["needs_check"], [])

    def test_an_explicit_reply_confirms_only_a_receiver(self):
        self.send(1)
        history = {guid(1): [{"id": "1", "text": MAIN, "out": True},
                             {"id": "2", "text": VERIFY, "out": True},
                             {"id": "3", "text": "تایید", "out": False}]}
        check.run(self.db, "acc1", self.cid, history=history)
        row = self.db.conn.execute(
            "SELECT state FROM contact_deliveries WHERE campaign_id=? AND guid=? AND kind='main'",
            (self.cid, guid(1))).fetchone()
        self.assertEqual(row["state"], "confirmed")

    def test_an_ambiguous_reply_confirms_nobody(self):
        self.send(2)
        history = {guid(2): [{"id": "1", "text": MAIN, "out": True},
                             {"id": "2", "text": VERIFY, "out": True},
                             {"id": "3", "text": "باشه", "out": False}]}
        r = check.run(self.db, "acc1", self.cid, history=history)
        row = self.db.conn.execute(
            "SELECT state FROM contact_deliveries WHERE campaign_id=? AND guid=? AND kind='main'",
            (self.cid, guid(2))).fetchone()
        self.assertEqual(row["state"], "sent")
        self.assertEqual(r["stats"]["confirmed"], 0)

    def test_a_reply_from_someone_without_the_main_text_never_confirms(self):
        history = {guid(3): [{"id": "2", "text": VERIFY, "out": True},
                             {"id": "3", "text": "تایید", "out": False}]}
        r = check.run(self.db, "acc1", self.cid, history=history)
        row = self.db.conn.execute(
            "SELECT state FROM contact_deliveries WHERE campaign_id=? AND guid=? AND kind='main'",
            (self.cid, guid(3))).fetchone()
        self.assertNotEqual(row["state"], "confirmed")

    def test_every_detection_keeps_its_reason_and_confidence(self):
        history = {guid(4): [{"id": "10", "text": MAIN, "out": True},
                             {"id": "11", "text": "چی میگی؟", "out": False}]}
        check.run(self.db, "acc1", self.cid, history=history)
        rows = check.detections_for(self.db, "acc1", self.cid, guid(4))
        self.assertTrue(rows)
        for r in rows:
            self.assertIn("reason", r)
            self.assertGreaterEqual(r["confidence"], 0.0)
        self.assertTrue(any(r["decision"] == "main" and r["confidence"] == 1.0 for r in rows))

    def test_history_cannot_downgrade_a_proven_success(self):
        self.send(5)
        history = {guid(5): [{"id": "9", "text": "سلام دوست من", "out": True}]}
        check.run(self.db, "acc1", self.cid, history=history)
        row = self.db.conn.execute(
            "SELECT state FROM contact_deliveries WHERE campaign_id=? AND guid=? AND kind='main'",
            (self.cid, guid(5))).fetchone()
        self.assertEqual(row["state"], "sent")

    def test_without_history_the_report_says_the_server_was_not_checked(self):
        r = check.run(self.db, "acc1", self.cid)
        self.assertEqual(r["needs_check"], ["server_history"])
        self.assertFalse(r["history_checked"])
        self.assertEqual(r["source"], "local_db")


class TestGroupDetails(Base):
    def test_failed_and_unknown_are_separate_groups(self):
        self.send(1, "failed")
        self.send(2, "unknown")
        r = check.run(self.db, "acc1", self.cid)
        self.assertEqual(r["stats"]["failed"], 1)
        self.assertEqual(r["stats"]["unknown"], 1)
        self.assertEqual(r["groups"]["failed"], [guid(1)])
        self.assertEqual(r["groups"]["unknown"], [guid(2)])

    def test_unreachable_contacts_are_not_counted_as_delivered(self):
        self.db.conn.execute("UPDATE contact_deliveries SET reach='invalid_id' WHERE guid=?",
                             (guid(9),))
        self.db.conn.commit()
        r = check.run(self.db, "acc1", self.cid)
        self.assertGreaterEqual(r["stats"]["unreachable"], 1)
        self.assertNotIn(guid(9), r["groups"]["main_delivered"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
