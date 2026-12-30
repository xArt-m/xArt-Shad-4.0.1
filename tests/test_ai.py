import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, "python")
from xart import bridge
from xart.ai import Art, detect_language, parse_intent


class TestArtAI(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = os.path.join(self.tmp.name, "home")
        self.data = os.path.join(self.tmp.name, "data")
        os.makedirs(self.home, exist_ok=True)
        os.makedirs(self.data, exist_ok=True)
        bridge._state["ready"] = False
        bridge._state["db"] = None
        bridge._state["art"] = None
        bridge.init(self.home, self.data)
        db = bridge._get_db()
        db.upsert_contact("acc1", "u1", display_name="Ali", phone="09120000001")
        db.upsert_contact("acc1", "u2", display_name="Sara", phone="09120000002")
        db.record_send_result("acc1", "u1", "main", "Hello Campaign", "sent", server_message_id="m1")

    def tearDown(self):
        d = bridge._state.get("db")
        if d is not None:
            d.close()
        bridge._state["db"] = None
        bridge._state["art"] = None
        bridge._state["ready"] = False
        self.tmp.cleanup()

    def test_language_detection(self):
        self.assertEqual(detect_language("سلام وضعیت حساب رو بررسی کن"), "fa")
        self.assertEqual(detect_language("check account status please"), "en")
        self.assertEqual(detect_language("كيف حال الحساب"), "ar")

    def test_intent_parsing(self):
        self.assertEqual(parse_intent("وضعیت حساب اول رو بررسی کن")[0], "account_status")
        self.assertEqual(parse_intent("آمار متن اصلی رو بده")[0], "main_stats")
        self.assertEqual(parse_intent("متن تأیید رو بررسی کن")[0], "verify_stats")
        self.assertEqual(parse_intent("خطاهای امروز رو بده")[0], "errors_today")
        self.assertEqual(parse_intent("عملیات رو متوقف کن")[0], "stop_job")
        self.assertEqual(parse_intent("account status please")[0], "account_status")

    def test_chat_account_status_real_data(self):
        r = json.loads(bridge.call("ai_chat", json.dumps({"text": "وضعیت حساب رو بررسی کن", "account": "acc1"})))
        self.assertTrue(r["ok"])
        d = r["data"]
        self.assertEqual(d["intent"], "account_status")
        self.assertEqual(d["lang"], "fa")
        self.assertEqual(d["data"]["dashboard"]["total_contacts"], 2)
        self.assertEqual(d["data"]["dashboard"]["main_sent"], 1)
        self.assertTrue(d["reports"])
        self.assertIn("request_id", d["reports"][0])

    def test_chat_main_stats_english(self):
        r = json.loads(bridge.call("ai_chat", json.dumps({"text": "main message stats", "account": "acc1"})))
        self.assertTrue(r["ok"])
        self.assertEqual(r["data"]["lang"], "en")
        self.assertEqual(r["data"]["intent"], "main_stats")

    def test_prepare_campaign_requires_confirmation(self):
        r = json.loads(bridge.call("ai_chat", json.dumps({"text": "برای مخاطبین واجد شرایط کمپین جدید بساز", "account": "acc1"})))
        self.assertTrue(r["ok"])
        d = r["data"]
        self.assertTrue(d["requires_confirmation"])
        self.assertTrue(d["confirm_token"])
        self.assertIn("plan", d["data"])
        # Confirm token must be usable exactly once
        c1 = json.loads(bridge.call("ai_confirm", json.dumps({"token": d["confirm_token"]})))
        self.assertTrue(c1["ok"])
        c2 = json.loads(bridge.call("ai_confirm", json.dumps({"token": d["confirm_token"]})))
        self.assertFalse(c2["ok"])

    def test_memory_no_secrets(self):
        ok = json.loads(bridge.call("ai_memory_set", json.dumps({"key": "display_name", "value": "Reza"})))
        self.assertTrue(ok["ok"])
        bad = json.loads(bridge.call("ai_memory_set", json.dumps({"key": "password", "value": "1234"})))
        self.assertFalse(bad["ok"])
        got = json.loads(bridge.call("ai_memory_get", "{}"))
        self.assertEqual(got["data"]["long"]["display_name"], "Reza")
        self.assertNotIn("password", got["data"]["long"])

    def test_set_name_intent(self):
        r = json.loads(bridge.call("ai_chat", json.dumps({"text": "اسم من سارا است"})))
        self.assertTrue(r["ok"])
        self.assertEqual(r["data"]["intent"], "set_name")
        got = json.loads(bridge.call("ai_memory_get", "{}"))
        self.assertEqual(got["data"]["long"]["display_name"], "سارا است")

    def test_unknown_intent_no_fake_data(self):
        r = json.loads(bridge.call("ai_chat", json.dumps({"text": "xyzzy blorp"})))
        self.assertTrue(r["ok"])
        self.assertEqual(r["data"]["intent"], "unknown")
        self.assertEqual(r["data"]["reports"], [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
