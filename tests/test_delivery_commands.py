"""Prepared chat commands must execute real tools (mandate §3, §4, §6).

Each case runs the exact sentence the chat sends and checks the answer against
the database: the numbers in the reply are the rows in the table, and when there
is nothing to report the answer says so instead of inventing a number.
"""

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
        for i in range(1, 31):
            self.db.upsert_contact("acc1", guid(i), "person %d" % i, "+9891%09d" % i)
        self.camp = D.create_campaign(self.db, "acc1", "camp", "متن اصلی", "متن تایید")
        self.cid = self.camp["id"]
        D.sync(self.db, self.cid)

    def tearDown(self):
        try:
            bridge._get_db().close()
        except Exception:
            pass
        bridge._state["db"] = None
        bridge._state["art"] = None
        bridge._state["data"] = None
        self.tmp.cleanup()

    def send(self, n, kind="main"):
        for row in D.queue(self.db, self.cid, kind)[:n]:
            D.claim(self.db, self.cid, kind, row["guid"], "op")
            D.finish(self.db, self.cid, kind, row["guid"], "sent", "srv")

    def ask(self, text):
        return bridge.m_ai_chat({"text": text, "account": "acc1"})


class PersianCommands(Base):
    def test_refresh_reports_real_numbers(self):
        self.send(18)
        r = self.ask("بروزرسانی آمار با AI")
        self.assertEqual(r["intent"], "refresh_stats")
        self.assertIn("18", r["reply"])
        self.assertIn("12", r["reply"])

    def test_main_check_lists_the_real_split(self):
        self.send(7)
        r = self.ask("بررسی وضعیت اصلی")
        self.assertIn("7", r["reply"])
        self.assertIn("23", r["reply"])

    def test_remaining_is_the_queue(self):
        self.send(25)
        r = self.ask("مخاطبان باقی‌مانده")
        self.assertIn("5", r["reply"])

    def test_prepare_reports_eligible_and_asks_for_confirmation(self):
        self.send(10)
        r = self.ask("آماده‌سازی ارسال")
        self.assertEqual(r["intent"], "prepare_send")
        self.assertIn("20", r["reply"])
        self.assertTrue(r.get("requires_confirmation"))

    def test_report_includes_failures_and_unknowns(self):
        rows = D.queue(self.db, self.cid, "main")
        D.claim(self.db, self.cid, "main", rows[0]["guid"], "op")
        D.finish(self.db, self.cid, "main", rows[0]["guid"], "failed", reason="x")
        D.claim(self.db, self.cid, "main", rows[1]["guid"], "op")
        D.finish(self.db, self.cid, "main", rows[1]["guid"], "unknown", reason="timeout")
        r = self.ask("گزارش کمپین")
        self.assertIn("1", r["reply"])

    def test_verify_question_reports_awaiting(self):
        self.send(12)
        r = self.ask("متن تأیید")
        self.assertIn("12", r["reply"])

    def test_no_campaign_is_said_not_invented(self):
        self.db.conn.execute("DELETE FROM contact_deliveries")
        self.db.conn.execute("DELETE FROM campaign_texts")
        self.db.conn.execute("DELETE FROM campaigns")
        self.db.conn.commit()
        r = self.ask("گزارش کمپین")
        self.assertFalse(r["reply"].strip() == "")
        self.assertTrue("کمپین" in r["reply"])


class EnglishCommands(Base):
    def test_english_refresh(self):
        self.send(3)
        r = bridge.m_ai_chat({"text": "update stats with AI", "account": "acc1"})
        self.assertEqual(r["intent"], "refresh_stats")
        self.assertIn("3", r["reply"])

    def test_english_remaining(self):
        self.send(29)
        r = bridge.m_ai_chat({"text": "who is remaining", "account": "acc1"})
        self.assertIn("1", r["reply"])


class Conversational(Base):
    """Greetings must stay conversation — no tool, no account mutation."""

    def test_greeting_is_not_a_command(self):
        for text in ("خوبی؟", "چطوری", "کی هستی؟", "چه کارهایی بلدی؟"):
            r = self.ask(text)
            self.assertNotIn(r["intent"], {"refresh_stats", "prepare_send", "delivery_remaining"})
            self.assertTrue(r["reply"].strip())

    def test_greeting_is_short(self):
        r = self.ask("خوبی؟")
        self.assertLess(len(r["reply"]), 220)


if __name__ == "__main__":
    unittest.main(verbosity=2)


class TestAccountCheckCommand(Base):
    """«بررسی کامل حساب» must run the fifteen-step check, not describe it."""

    def test_full_check_runs_the_tool_and_reports_real_numbers(self):
        self.send(18)
        r = self.ask("بررسی کامل حساب")
        self.assertEqual(r["intent"], "account_check")
        data = r["data"]["tool_data"]
        self.assertEqual(data["stats"]["main_delivered"], 18)
        self.assertEqual(data["stats"]["main_remaining"], 12)
        self.assertIn("۱۸".replace("۱۸", "18"), r["reply"])

    def test_the_tool_data_carries_all_fifteen_steps(self):
        r = self.ask("full account check")
        steps = r["data"]["tool_data"]["steps"]
        self.assertEqual([x["n"] for x in steps], list(range(1, 16)))

    def test_without_a_server_history_the_reply_says_so(self):
        r = self.ask("بررسی کامل حساب")
        self.assertIn("server_history", r["data"]["tool_data"]["needs_check"])
        self.assertIn("سابقه سرویس", r["reply"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
