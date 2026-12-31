"""Tests for Art's app-control actions and the honest model/account reporting."""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, "python")
from xart import bridge, limits
from xart.ai import ACTION_INTENTS, Art, parse_intent


class TestActionIntents(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        bridge._state["ready"] = False
        bridge._state["db"] = None
        bridge._state["art"] = None
        bridge.init(os.path.join(self.tmp.name, "h"), os.path.join(self.tmp.name, "d"))
        bridge._get_db().upsert_contact("acc1", "u1", display_name="Ali", phone="09120000001")

    def tearDown(self):
        db = bridge._state.get("db")
        if db is not None:
            db.close()
        bridge._state["db"] = None
        bridge._state["art"] = None
        bridge._state["ready"] = False
        self.tmp.cleanup()

    def chat(self, text, account="acc1"):
        return json.loads(bridge.call("ai_chat", json.dumps({"text": text, "account": account})))["data"]

    def test_font_size_commands_are_real_bounded_actions(self):
        cases = {
            "فونت رو بزرگ کن": ("font_bigger", "1.2"),
            "فونت رو کوچک کن": ("font_smaller", "0.9"),
            "فونت پیش‌فرض": ("font_normal", "1.0"),
            "bigger font": ("font_bigger", "1.2"),
        }
        for text, (intent, value) in cases.items():
            d = self.chat(text)
            self.assertEqual(d["intent"], intent, text)
            self.assertEqual(d["data"]["action"], {"type": "set_font_scale", "value": value}, text)
            self.assertGreaterEqual(float(value), 0.85)
            self.assertLessEqual(float(value), 1.30)

    def test_settings_commands_map_to_real_actions(self):
        cases = {
            "برنامه رو تاریک کن": ("theme_dark", "set_theme", "dark"),
            "لایت کن": ("theme_light", "set_theme", "light"),
            "زبان رو فارسی کن": ("lang_fa", "set_language", "fa"),
            "switch to arabic": ("lang_ar", "set_language", "ar"),
            "اعلان‌ها رو خاموش کن": ("notif_off", "set_notifications", "off"),
            "انیمیشن‌ها رو کمتر کن": ("motion_reduce", "set_motion", "reduced"),
            "ظاهر پیش‌فرض": ("reset_theme", "reset_theme", ""),
            "بخش AI رو باز کن": ("open_ai", "open_ai", ""),
            "معرفی رو دوباره پخش کن": ("replay_intro", "open_intro", ""),
        }
        for text, (intent, atype, value) in cases.items():
            d = self.chat(text)
            self.assertEqual(d["intent"], intent, text)
            self.assertEqual(d["data"]["action"]["type"], atype, text)
            self.assertEqual(d["data"]["action"]["value"], value, text)
            self.assertTrue(d["reports"], text)
            self.assertFalse(d["requires_confirmation"], text)

    def test_every_action_intent_is_mapped(self):
        for intent in ACTION_INTENTS:
            self.assertIn(intent, [i for i, _ in __import__("xart.ai", fromlist=["_INTENTS"])._INTENTS])

    def test_account_profile_requires_confirmation_and_never_executes_itself(self):
        d = self.chat("اسم و بیوش رو پیش‌فرض کن")
        self.assertEqual(d["intent"], "account_profile")
        self.assertTrue(d["requires_confirmation"])
        token = d["confirm_token"]
        out = json.loads(bridge.call("ai_confirm", json.dumps({"token": token})))["data"]
        self.assertEqual(out["kind"], "action")
        self.assertTrue(out["requires_client_execution"])
        # the core never claims the profile was changed
        self.assertNotIn("applied", out)

    def test_account_update_is_honest_when_client_cannot_edit(self):
        # No session / no client in tests -> must report a reason, never success.
        r = json.loads(bridge.call("ai_account_update", json.dumps({
            "account": "acc1", "field": "display_name", "use_default": False, "text": "NewName"})))
        self.assertTrue(r["ok"])
        self.assertIs(r["data"]["applied"], False)
        self.assertIn("reason", r["data"])

    def test_account_update_rejects_bad_input(self):
        r = json.loads(bridge.call("ai_account_update", json.dumps({
            "account": "acc1", "field": "display_name", "text": "x" * 200})))
        self.assertFalse(r["data"]["applied"])
        self.assertEqual(r["data"]["reason"], "too_long")
        r2 = json.loads(bridge.call("ai_account_update", json.dumps({
            "account": "acc1", "field": "display_name", "text": ""})))
        self.assertEqual(r2["data"]["reason"], "no_value")

    def test_model_status_is_truthful(self):
        d = json.loads(bridge.call("ai_model_status", "{}"))["data"]
        self.assertEqual(d["engine"], "nlu_core")
        self.assertFalse(d["llm_present"])
        self.assertFalse(d["llm_active"])
        self.assertGreater(d["total_bytes"], 0)
        # A GGUF in the model dir (where the app installs it) must be detected
        # with its real size — and must still not claim to be active.
        models = os.path.join(self.tmp.name, "d", "models")
        os.makedirs(models, exist_ok=True)
        with open(os.path.join(models, "toy.gguf"), "wb") as f:
            f.write(b"GGUF" + b"\x03\x00\x00\x00" + b"\0" * 2040)
        d2 = json.loads(bridge.call("ai_model_status", "{}"))["data"]
        self.assertTrue(d2["llm_present"])
        self.assertEqual(d2["used_bytes"], 2048)
        self.assertFalse(d2["llm_active"])  # present but not loaded => still honest
        # A file outside the model dir is not a model: nothing is invented.
        with open(os.path.join(self.tmp.name, "d", "stray.gguf"), "wb") as f:
            f.write(b"\0" * 64)
        d3 = json.loads(bridge.call("ai_model_status", "{}"))["data"]
        self.assertEqual(d3["used_bytes"], 2048)

    def test_memory_never_stores_secrets_via_chat(self):
        self.chat("اسم من رضا")
        mem = json.loads(bridge.call("ai_memory_get", "{}"))["data"]["long"]
        self.assertEqual(mem.get("display_name"), "رضا")
        for k in mem:
            self.assertNotIn(k.lower(), ("password", "otp", "token", "2fa", "code"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
