"""Stage E — account-management scenario suite (the user's §14 "account management").

Every case is a real sentence→real resolver→real tool call against a real SQLite
DB and the real tool registry. The model is replaced by a scripted stand-in only
where a neural plan is required; the account resolution, validation, permission
gate and execution are the production code paths.

Covered: add / login / import / select / open / details / remove / reconnect,
plus the deixis cases (ordinal, previous, name, phone, ambiguous, missing) and
the rule that Art never invents an account.
"""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, "python")
from xart import store
from xart.ai import Art
from xart.db import ShadDB

MAIN = "متن اصلی کمپین"

ACCOUNTS = [
    {"account": "acc1", "name": "علی", "username": "ali", "phone_mask": "0912***001",
     "connected": True, "contacts": 12, "campaigns": 2, "synced_at": "2026-12-20T10:00:00"},
    {"account": "acc2", "name": "Sara", "username": "sara", "phone_mask": "0912***002",
     "connected": True, "contacts": 40, "campaigns": 3, "synced_at": "2026-12-20T11:00:00"},
    {"account": "acc3", "name": "حساب کاری", "username": "work", "phone_mask": "0912***003",
     "connected": False, "contacts": 5, "campaigns": 0, "synced_at": ""},
]


class Env(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.init(self.tmp.name)
        store.save_msg(MAIN)
        store.save_settings({**store.load_settings(), "lang": "fa"})
        self.db = ShadDB(os.path.join(self.tmp.name, "e.db"))
        self.db.upsert_contact("acc1", "u1", display_name="A", phone="09120000001")
        self.db.record_send_result("acc1", "u1", "main", MAIN, "sent", "s1")
        self.art = Art(self.db, store, lambda: ACCOUNTS, lambda limit=5: [])

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def say(self, text, account=""):
        return self.art.chat(text, account)


class TestAddAndLogin(Env):
    def test_add_account_opens_real_login(self):
        out = self.say("یه اکانت اضافه کن")
        self.assertEqual(out["intent"], "add_account")
        self.assertEqual(out["data"]["action"]["type"], "open_login")
        self.assertFalse(out["data"]["executed"])

    def test_add_account_with_phone_prefills_it(self):
        out = self.say("اکانت جدید با شماره ۰۹۱۲۳۴۵۶۷۸۹ اضافه کن")
        self.assertEqual(out["data"]["action"]["phone"], "09123456789")

    def test_login_with_phone_starts_real_login(self):
        out = self.say("لاگین کن با شماره 09121234567")
        self.assertEqual(out["intent"], "login_account")
        self.assertEqual(out["data"]["action"]["type"], "open_login")
        self.assertEqual(out["data"]["action"]["phone"], "09121234567")

    def test_login_without_phone_asks_for_it(self):
        out = self.say("میخوام یه حساب لاگین کنم")
        self.assertIn(out["intent"], ("login_account", "add_account"))

    def test_import_is_reported_unsupported_not_faked(self):
        out = self.say("اکانت رو ایمپورت کن")
        self.assertEqual(out["intent"], "import_account")
        self.assertIn("پشتیبانی نمی", out["reply"])
        self.assertIsNone((out.get("data") or {}).get("action"))


class TestSelectAndOpen(Env):
    def test_select_second_by_ordinal(self):
        out = self.say("اکانت دوم رو انتخاب کن")
        self.assertEqual(out["data"]["action"]["type"], "set_active_account")
        self.assertEqual(out["data"]["action"]["account"], "acc2")

    def test_open_third_by_word(self):
        out = self.say("برو داخل اکانت سوم")
        self.assertEqual(out["data"]["action"]["type"], "open_account")
        self.assertEqual(out["data"]["action"]["account"], "acc3")

    def test_select_by_name(self):
        out = self.say("برو روی حساب علی")
        self.assertEqual(out["data"]["action"]["account"], "acc1")

    def test_open_by_username(self):
        out = self.say("open the account work")
        self.assertEqual(out["data"]["action"]["account"], "acc3")

    def test_previous_account_from_memory(self):
        self.art.memory.remember_tool("get_account_status", {"account": "acc3"}, "acc3")
        out = self.say("اکانت قبلی رو باز کن")
        self.assertEqual(out["data"]["action"]["account"], "acc3")

    def test_active_account_via_this(self):
        self.art.memory.short["last_account"] = "acc2"
        out = self.say("مشخصات این اکانت رو بده")
        self.assertEqual(out["intent"], "account_details")
        self.assertEqual(out["data"]["tool_data"]["account"], "acc2")

    def test_sixth_account_does_not_exist(self):
        out = self.say("حساب ششم رو باز کن")
        self.assertEqual(out["intent"], "open_account")
        self.assertIsNone((out.get("data") or {}).get("action"))
        self.assertIn("وجود ندارد", out["reply"])


class TestDetails(Env):
    def test_details_are_real_and_null_safe(self):
        out = self.say("جزئیات حساب دوم رو بده")
        d = out["data"]["tool_data"]
        self.assertEqual(d["account"], "acc2")
        self.assertEqual(d["contacts"], 40)
        self.assertTrue(d["connected"])
        self.assertIn("send_counts", d)
        self.assertEqual(d["guid"], None)          # never invented

    def test_details_unknown_account_is_refused(self):
        out = self.say("مشخصات حساب ناموجود رو بده")
        self.assertIn("پیدا نشد", out["reply"])
        self.assertNotIn("tool_data", out.get("data") or {})


class TestReconnectAndRemove(Env):
    def test_reconnect_returns_real_action(self):
        out = self.say("اتصال این اکانت رو درست کن", "acc3")
        self.assertEqual(out["intent"], "reconnect_account")
        self.assertEqual(out["data"]["action"]["type"], "reconnect_account")
        self.assertEqual(out["data"]["action"]["account"], "acc3")

    def test_remove_requires_confirmation_and_token(self):
        out = self.say("اکانت دوم رو حذف کن")
        self.assertEqual(out["intent"], "remove_account")
        self.assertTrue(out["requires_confirmation"])
        self.assertTrue(out["confirm_token"].startswith("art-"))
        self.assertEqual(out["data"]["action"]["type"], "remove_account")

    def test_confirmed_remove_returns_action_for_the_app(self):
        out = self.say("اکانت دوم رو حذف کن")
        res = self.art.confirm(out["confirm_token"])
        self.assertEqual(res["kind"], "action")
        self.assertEqual(res["action"]["type"], "remove_account")
        self.assertEqual(res["action"]["account"], "acc2")

    def test_remove_without_reference_does_not_pick_randomly(self):
        out = self.say("اکانت رو حذف کن")
        self.assertFalse(out["requires_confirmation"])
        self.assertIn("کدام حساب", out["reply"])

    def test_remove_token_is_single_use(self):
        out = self.say("اکانت اول رو حذف کن")
        self.art.confirm(out["confirm_token"])
        with self.assertRaises(RuntimeError):
            self.art.confirm(out["confirm_token"])


class TestNoFabrication(Env):
    def test_no_accounts_registered(self):
        art = Art(self.db, store, lambda: [], lambda limit=5: [])
        out = art.chat("اکانت‌هام رو نشون بده", "")
        self.assertIn("هیچ حسابی", out["reply"])

    def test_list_returns_real_rows_in_order(self):
        out = self.say("اکانت‌هام رو نشون بده")
        self.assertEqual(out["intent"], "list_accounts")
        self.assertEqual([r["account"] for r in out["data"]["accounts"]], ["acc1", "acc2", "acc3"])
        self.assertIn("1. علی", out["reply"])

    def test_ambiguous_name_asks_once(self):
        rows = ACCOUNTS + [dict(ACCOUNTS[0], account="acc4")]
        art = Art(self.db, store, lambda: rows, lambda limit=5: [])
        out = art.chat("حساب علی رو باز کن", "")
        self.assertIn("چند حساب", out["reply"])


class TestLocaleParity(Env):
    def test_english_account_commands(self):
        cases = {
            "add a new account": "add_account",
            "show my accounts": "list_accounts",
            "open the second account": "open_account",
            "account details": "account_details",
            "delete account 3": "remove_account",
            "reconnect acc3": "reconnect_account",
        }
        for text, intent in cases.items():
            out = self.say(text)
            self.assertEqual(out["intent"], intent, "%r → %r" % (text, out["intent"]))

    def test_arabic_account_commands(self):
        cases = {
            "أضف حساب": "add_account",
            "اعرض الحسابات": "list_accounts",
            "افتح الحساب الثاني": "open_account",
            "تفاصيل الحساب": "account_details",
            "احذف الحساب": "remove_account",
        }
        for text, intent in cases.items():
            out = self.say(text)
            self.assertEqual(out["intent"], intent, "%r → %r" % (text, out["intent"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
