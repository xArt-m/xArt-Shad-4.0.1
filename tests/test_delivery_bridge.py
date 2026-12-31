"""The delivery engine through the real bridge (what the app actually calls).

These checks call the same `m_delivery_*` functions the Flutter dispatcher calls,
against a real SQLite database in a temp directory: the "update with AI" button,
the preview, the stats page groups and the reply classifier.
"""

import os
import sys
import tempfile
import unittest
import uuid

sys.path.insert(0, "python")

from xart import bridge, store   # noqa: E402


def guid(i):
    return str(uuid.UUID(int=i))


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.init(self.tmp.name)
        bridge._state["data"] = self.tmp.name
        bridge._state["db"] = None
        bridge._prepared.clear()
        db = bridge._get_db()
        for i in range(1, 41):
            db.upsert_contact("acc1", guid(i), "person %d" % i, "+9891%09d" % i)
        self.db = db
        self.c = bridge.m_delivery_create({"account": "acc1", "name": "camp",
                                           "main": "متن اصلی", "verify": "متن تایید"})
        self.cid = self.c["campaign_id"]

    def tearDown(self):
        try:
            bridge._get_db().close()
        except Exception:
            pass
        bridge._state["db"] = None
        bridge._state["data"] = None
        self.tmp.cleanup()

    def send(self, n, kind="main", result="sent"):
        from xart import delivery as D
        q = D.queue(self.db, self.cid, kind)
        for row in q[:n]:
            ok, _, why = D.claim(self.db, self.cid, kind, row["guid"], "op")
            self.assertTrue(ok, why)
            D.finish(self.db, self.cid, kind, row["guid"], result, "srv-%s" % row["guid"][:6])


class CreateAndStats(Base):
    def test_create_returns_live_stats(self):
        self.assertEqual(self.c["stats"]["total_contacts"], 40)

    def test_stats_show_engine_blocks(self):
        st = bridge.m_delivery_stats({"campaign_id": self.cid})
        self.assertEqual(st["main_block"]["total"], 40)
        self.assertEqual(st["main_block"]["remaining"], 40)

    def test_list_returns_campaign_numbers(self):
        lst = bridge.m_delivery_list({})
        self.assertEqual(len(lst["campaigns"]), 1)
        self.assertEqual(lst["campaigns"][0]["id"], self.cid)


class AiRefreshButton(Base):
    def test_refresh_returns_a_report_id(self):
        r = bridge.m_delivery_refresh({"campaign_id": self.cid})
        self.assertTrue(r["report_id"])

    def test_refresh_reflects_real_sends(self):
        self.send(25)
        r = bridge.m_delivery_refresh({"campaign_id": self.cid})
        self.assertEqual(r["main"]["sent"], 25)
        self.assertEqual(r["main"]["remaining"], 15)

    def test_refresh_without_campaign_covers_all(self):
        r = bridge.m_delivery_refresh({})
        self.assertEqual(r["count"], 1)

    def test_refresh_is_not_a_display_of_old_numbers(self):
        # History written by another code path must appear after the refresh.
        self.db.record_send_result("acc1", guid(30), "main", "متن اصلی", "sent", "srv-y",
                                   campaign_id=self.cid)
        r = bridge.m_delivery_refresh({"campaign_id": self.cid})
        self.assertEqual(r["main"]["sent"], 1)


class PreviewAndStart(Base):
    def test_preview_matches_the_queue(self):
        self.send(30)
        p = bridge.m_delivery_preview({"campaign_id": self.cid, "kind": "main"})
        self.assertEqual(p["queue"], 10)
        self.assertEqual(p["total_owed"], 10)

    def test_preview_returns_a_token_and_sample(self):
        p = bridge.m_delivery_preview({"campaign_id": self.cid, "kind": "main"})
        self.assertIn(p["token"], bridge._prepared)
        self.assertEqual(len(p["sample"]), 5)
        self.assertTrue(p["text"])

    def test_preview_never_includes_delivered_people(self):
        self.send(39)
        p = bridge.m_delivery_preview({"campaign_id": self.cid, "kind": "main"})
        self.assertEqual(p["queue"], 1)
        self.assertEqual(p["already"]["sent"], 39)

    def test_start_refuses_an_unknown_token(self):
        with self.assertRaises(RuntimeError):
            bridge.m_delivery_start({"token": "nope"})

    def test_start_recovers_interrupted_attempts_first(self):
        from xart import delivery as D
        q = D.queue(self.db, self.cid, "main")
        D.claim(self.db, self.cid, "main", q[0]["guid"], "op")
        p = bridge.m_delivery_preview({"campaign_id": self.cid, "kind": "main"})
        # The interrupted person is not part of the preview queue at all.
        self.assertEqual(p["queue"], 39)
        self.assertEqual(len(D.review_list(self.db, self.cid)), 1)


class GroupsAndContacts(Base):
    def test_contacts_filtered_by_state(self):
        self.send(5)
        r = bridge.m_delivery_contacts({"campaign_id": self.cid, "kind": "main", "state": "sent"})
        self.assertEqual(r["total"], 5)

    def test_contacts_search(self):
        r = bridge.m_delivery_contacts({"campaign_id": self.cid, "kind": "main", "query": "person 1"})
        self.assertGreaterEqual(r["total"], 1)

    def test_contacts_paging(self):
        a = bridge.m_delivery_contacts({"campaign_id": self.cid, "kind": "main", "limit": 10})
        b = bridge.m_delivery_contacts({"campaign_id": self.cid, "kind": "main", "limit": 10, "offset": 10})
        self.assertEqual(len(a["items"]), 10)
        self.assertNotEqual(a["items"][0]["guid"], b["items"][0]["guid"])


class ReviewAndConfirm(Base):
    def test_review_lists_unknown(self):
        from xart import delivery as D
        q = D.queue(self.db, self.cid, "main")
        D.claim(self.db, self.cid, "main", q[0]["guid"], "op")
        D.finish(self.db, self.cid, "main", q[0]["guid"], "unknown", reason="timeout")
        r = bridge.m_delivery_review({"campaign_id": self.cid})
        self.assertEqual(r["count"], 1)

    def test_resolve_is_audited(self):
        from xart import delivery as D
        q = D.queue(self.db, self.cid, "main")
        D.claim(self.db, self.cid, "main", q[0]["guid"], "op")
        D.finish(self.db, self.cid, "main", q[0]["guid"], "unknown", reason="timeout")
        r = bridge.m_delivery_resolve({"campaign_id": self.cid, "guid": q[0]["guid"],
                                       "kind": "main", "decision": "retry"})
        self.assertTrue(r["resolved"])
        n = self.db.conn.execute(
            "SELECT COUNT(*) c FROM audit_log WHERE action='delivery_resolve'").fetchone()["c"]
        self.assertEqual(n, 1)

    def test_confirm_only_for_a_receiver(self):
        ok = bridge.m_delivery_confirm({"campaign_id": self.cid, "guid": guid(1)})
        self.assertFalse(ok["confirmed"])
        self.assertEqual(ok["reason"], "main_not_delivered")

    def test_confirm_after_real_send(self):
        self.send(1)
        ok = bridge.m_delivery_confirm({"campaign_id": self.cid, "guid": guid(1)})
        self.assertTrue(ok["confirmed"])


class ReplyUnderstanding(Base):
    def test_confirmation_is_detected_with_evidence(self):
        r = bridge._classify_reply("بله تایید می‌کنم")
        self.assertTrue(r["confirmation"])
        self.assertGreaterEqual(r["confidence"], 0.6)

    def test_stop_request_wins(self):
        r = bridge._classify_reply("لطفا لغو کنید دیگه پیام ندید")
        self.assertTrue(r["stop"])
        self.assertFalse(r["confirmation"])

    def test_ambiguous_is_not_a_confirmation(self):
        self.assertFalse(bridge._classify_reply("هوم")["confirmation"])

    def test_question_is_not_a_confirmation(self):
        self.assertFalse(bridge._classify_reply("این چیه؟")["confirmation"])

    def test_reply_endpoint_refuses_unproven_confirmation(self):
        self.send(1)
        r = bridge.m_delivery_confirmed_from_reply({"campaign_id": self.cid, "guid": guid(1),
                                                    "reply": "سلام"})
        self.assertFalse(r["confirmed"])
        self.assertEqual(r["reason"], "not_evidence")

    def test_reply_endpoint_confirms_with_evidence(self):
        self.send(1)
        r = bridge.m_delivery_confirmed_from_reply({"campaign_id": self.cid, "guid": guid(1),
                                                    "reply": "تایید"})
        self.assertTrue(r["confirmed"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
