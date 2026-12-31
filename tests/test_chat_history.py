"""Conversation history survives leaving the app (mandate §5.7, §5.8).

The chat is only usable if the previous conversation comes back with its context,
so history lives in SQLite and is read through the same bridge methods the app
calls.
"""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, "python")

from xart import bridge, delivery as D, store   # noqa: E402
from xart.db import ShadDB                      # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "chat.db")
        self.db = ShadDB(self.path)
        D.init(self.db)

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()


class EngineLevel(Base):
    def test_new_session_roundtrip(self):
        s = D.chat_new_session(self.db, account="acc1")
        D.chat_append(self.db, s["id"], "user", "حساب دوم رو باز کن")
        D.chat_append(self.db, s["id"], "art", "انجام شد", {"intent": "select_account"})
        msgs = D.chat_messages(self.db, s["id"])
        self.assertEqual([m["role"] for m in msgs], ["user", "art"])
        self.assertEqual(msgs[1]["meta"]["intent"], "select_account")

    def test_history_survives_reopen(self):
        s = D.chat_new_session(self.db)
        D.chat_append(self.db, s["id"], "user", "خوبی؟")
        self.db.close()
        self.db = ShadDB(self.path)
        msgs = D.chat_messages(self.db, s["id"])
        self.assertEqual(len(msgs), 1)
        self.assertEqual(msgs[0]["body"], "خوبی؟")

    def test_title_comes_from_the_first_user_line(self):
        s = D.chat_new_session(self.db)
        D.chat_append(self.db, s["id"], "art", "سلام")
        D.chat_append(self.db, s["id"], "user", "آمار کمپین رو بده")
        rows = D.chat_sessions(self.db)
        self.assertEqual(rows[0]["title"], "آمار کمپین رو بده")
        self.assertEqual(rows[0]["messages"], 2)

    def test_clear_keeps_the_session(self):
        s = D.chat_new_session(self.db)
        D.chat_append(self.db, s["id"], "user", "یک")
        self.assertEqual(D.chat_clear(self.db, s["id"])["deleted"], 1)
        self.assertEqual(D.chat_messages(self.db, s["id"]), [])
        self.assertEqual(len(D.chat_sessions(self.db)), 1)

    def test_delete_removes_the_session(self):
        s = D.chat_new_session(self.db)
        D.chat_append(self.db, s["id"], "user", "یک")
        D.chat_delete(self.db, s["id"])
        self.assertEqual(D.chat_sessions(self.db), [])

    def test_unknown_session_is_refused(self):
        with self.assertRaises(ValueError):
            D.chat_append(self.db, "nope", "user", "x")

    def test_bad_role_is_refused(self):
        s = D.chat_new_session(self.db)
        with self.assertRaises(ValueError):
            D.chat_append(self.db, s["id"], "system", "x")

    def test_sessions_are_newest_first(self):
        a = D.chat_new_session(self.db)
        b = D.chat_new_session(self.db)
        D.chat_append(self.db, a["id"], "user", "قدیمی")
        D.chat_append(self.db, b["id"], "user", "جدید")
        self.assertEqual(D.chat_sessions(self.db)[0]["id"], b["id"])

    def test_order_is_stable(self):
        s = D.chat_new_session(self.db)
        for i in range(20):
            D.chat_append(self.db, s["id"], "user" if i % 2 == 0 else "art", "m%d" % i)
        bodies = [m["body"] for m in D.chat_messages(self.db, s["id"])]
        self.assertEqual(bodies, ["m%d" % i for i in range(20)])


class BridgeLevel(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.init(self.tmp.name)
        bridge._state["data"] = self.tmp.name
        bridge._state["db"] = None

    def tearDown(self):
        try:
            bridge._get_db().close()
        except Exception:
            pass
        bridge._state["db"] = None
        bridge._state["data"] = None
        self.tmp.cleanup()

    def test_bridge_roundtrip(self):
        s = bridge.m_chat_new({"account": "acc1"})
        bridge.m_chat_append({"session_id": s["id"], "role": "user", "body": "سلام"})
        bridge.m_chat_append({"session_id": s["id"], "role": "art", "body": "سلام!",
                              "meta": {"steps": ["خواندن"]}})
        got = bridge.m_chat_list({"session_id": s["id"]})["messages"]
        self.assertEqual(got[1]["meta"]["steps"], ["خواندن"])
        self.assertEqual(bridge.m_chat_sessions({})["sessions"][0]["id"], s["id"])

    def test_bridge_requires_session(self):
        with self.assertRaises(ValueError):
            bridge.m_chat_list({})


if __name__ == "__main__":
    unittest.main(verbosity=2)
