"""Stage E — §14 account-management suite: 50 cases.

Everything here runs through the production path: sentence → intent → resolver →
validated tool → action for the app layer. No account is invented, nothing is
reported as executed when it is not, and every case records its verdict in
`docs/TEST_MATRIX_ACCOUNTS.md`.
"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, "python")
from xart import store
from xart.ai import Art
from xart.db import ShadDB

RESULTS = []

ACCOUNTS = [
    {"account": "acc1", "name": "علی", "username": "ali", "phone_mask": "0912***001",
     "connected": True, "contacts": 12, "campaigns": 2},
    {"account": "acc2", "name": "Sara", "username": "sara", "phone_mask": "0912***002",
     "connected": True, "contacts": 40, "campaigns": 3},
    {"account": "acc3", "name": "کار", "username": "work", "phone_mask": "0912***003",
     "connected": False, "contacts": 5, "campaigns": 0},
]


def rec(case, given, expected, actual, ok):
    RESULTS.append({"case": case, "input": given, "expected": expected,
                    "actual": actual, "verdict": "PASS" if ok else "FAIL"})


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.init(self.tmp.name)
        store.save_msg("متن اصلی کمپین")
        store.save_settings({**store.load_settings(), "lang": "fa"})
        self.db = ShadDB(os.path.join(self.tmp.name, "e.db"))
        self.db.upsert_contact("acc1", "u1", display_name="A", phone="09120000001")
        self.art = Art(self.db, store, lambda: ACCOUNTS, lambda limit=5: [])

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def say(self, text, acc="acc1"):
        return self.art.chat(text, acc)

    # ------------------------------------------------------------------ helpers
    def intent_is(self, case, text, intent):
        out = self.say(text)
        rec(case, text, intent, out.get("intent"), out.get("intent") == intent)
        return out

    def action_is(self, case, text, action_type, account=""):
        out = self.say(text)
        d = out.get("data") or {}
        act = d.get("action") or d.get("plan") or {}
        ok = act.get("type") == action_type
        if account:
            ok = ok and str(act.get("account")) == account
        rec(case, text, "%s%s" % (action_type, "/" + account if account else ""),
            "%s/%s" % (act.get("type"), act.get("account")), ok)
        return out


class TestAdding(Base):
    def test_01_fa_add(self):
        self.action_is("01 add (fa)", "یه اکانت اضافه کن", "open_login")

    def test_02_fa_add_colloquial(self):
        self.action_is("02 add (colloquial)", "اکانت جدید بساز", "open_login")

    def test_03_fa_add_misspelled(self):
        self.action_is("03 add (misspelled)", "ی اکانت اضاف کن", "open_login")

    def test_04_en_add(self):
        self.action_is("04 add (en)", "add a new account", "open_login")

    def test_05_ar_add(self):
        self.action_is("05 add (ar)", "أضف حساباً جديداً", "open_login")

    def test_06_login_with_phone_prefill(self):
        out = self.say("با شماره ۰۹۱۲۳۴۵۶۷۸۹ وارد شو")
        act = (out.get("data") or {}).get("action") or {}
        rec("06 login phone", "با شماره ... وارد شو", "open_login + phone",
            "%s/%s" % (act.get("type"), act.get("phone")),
            act.get("type") == "open_login" and str(act.get("phone", "")).startswith("0"))

    def test_07_login_without_phone_asks(self):
        out = self.say("ورود کن به حساب")
        text = out.get("reply") or ""
        rec("07 login no phone", "ورود کن به حساب", "asks for the phone",
            text[:50], "شماره" in text or "phone" in text.lower())

    def test_08_import_is_honest(self):
        out = self.say("ایمپورت کن")
        d = out.get("data") or {}
        act = d.get("action") or {}
        text = (out.get("reply") or "").lower()
        ok = (act.get("type") == "import_account" and not act.get("executed")) or \
             ("پشتیبانی" in (out.get("reply") or "") or "not supported" in text)
        rec("08 import honest", "ایمپورت کن", "no fake import",
            "%s | %s" % (act.get("type"), (out.get("reply") or "")[:40]), ok)


class TestSelectAndOpen(Base):
    def test_09_select_second(self):
        self.action_is("09 select second", "اکانت دوم رو انتخاب کن", "set_active_account", "acc2")

    def test_10_select_switch(self):
        self.action_is("10 switch (colloquial)", "سوییچ کن به اکانت دوم", "set_active_account", "acc2")

    def test_11_select_en(self):
        self.action_is("11 select (en)", "switch to account three", "set_active_account", "acc3")

    def test_12_open_second(self):
        self.action_is("12 open second", "اکانت دوم رو باز کن", "open_account", "acc2")

    def test_13_open_inside(self):
        self.action_is("13 open (برو داخل)", "برو داخل اکانت دوم", "open_account", "acc2")

    def test_14_open_third_ordinal_word(self):
        self.action_is("14 open third", "اکانت سوم رو باز کن", "open_account", "acc3")

    def test_15_open_by_name(self):
        self.action_is("15 open by name", "Sara رو باز کن", "open_account", "acc2")

    def test_16_open_ghost_never(self):
        out = self.say("اکانت نهم رو باز کن")
        act = (out.get("data") or {}).get("action") or {}
        rec("16 open ghost", "اکانت نهم رو باز کن", "no action, honest text",
            "%s | %s" % (act.get("type"), (out.get("reply") or "")[:40]),
            not act.get("account") and "وجود ندارد" in (out.get("reply") or ""))

    def test_17_select_first_number(self):
        self.action_is("17 select by number", "اکانت 1 رو انتخاب کن", "set_active_account", "acc1")


class TestDetailsStatus(Base):
    def test_18_details_first(self):
        out = self.intent_is("18 details first", "مشخصات اکانت اول رو بده", "account_details")
        text = out.get("reply") or ""
        rec("19 details content", "مشخصات اکانت اول", "real fields",
            text[:60], "acc1" in text and "علی" in text)

    def test_20_details_second(self):
        out = self.say("جزئیات حساب دوم")
        rec("20 details second", "جزئیات حساب دوم", "acc2 data in reply",
            (out.get("reply") or "")[:50], "acc2" in (out.get("reply") or ""))

    def test_21_details_en(self):
        out = self.say("show details of the second account")
        rec("21 details en", "show details of the second account", "acc2 data",
            (out.get("reply") or "")[:50], "acc2" in (out.get("reply") or ""))

    def test_22_status_active(self):
        out = self.say("وضعیت حساب")
        d = out.get("data") or {}
        rec("22 status active", "وضعیت حساب", "dashboard for acc1",
            str((d.get("dashboard") or {}).get("total_contacts")),
            d.get("account") == "acc1" and "dashboard" in d)

    def test_23_status_explicit_second(self):
        out = self.say("وضعیت حساب دوم")
        d = out.get("data") or {}
        rec("23 status explicit", "وضعیت حساب دوم", "acc2", d.get("account"),
            d.get("account") == "acc2")

    def test_24_status_possessive(self):
        out = self.say("حساب دومم رو نشونم بده")
        d = out.get("data") or {}
        rec("24 status (دومم)", "حساب دومم رو نشونم بده", "acc2", d.get("account"),
            d.get("account") == "acc2")

    def test_25_status_ghost(self):
        out = self.say("وضعیت اکانت نهم")
        rec("25 status ghost", "وضعیت اکانت نهم", "no invented account",
            (out.get("reply") or "")[:40],
            "acc9" not in (out.get("reply") or ""))

    def test_26_profile_is_details(self):
        out = self.say("پروفایل اکانت دوم")
        rec("26 profile", "پروفایل اکانت دوم", "account_details",
            out.get("intent"), out.get("intent") == "account_details")

    def test_27_details_unknown_account_asks(self):
        out = self.say("show account details")
        text = out.get("reply") or ""
        rec("27 details no target", "show account details", "asks which account",
            text[:40], "کدام" in text or "which" in text.lower())


class TestReconnectRemove(Base):
    def test_28_reconnect_third(self):
        self.action_is("28 reconnect", "اتصال اکانت سوم رو درست کن", "reconnect_account", "acc3")

    def test_29_reconnect_again(self):
        self.action_is("29 reconnect (دوباره وصل)", "اکانت سوم رو دوباره وصل کن",
                       "reconnect_account", "acc3")

    def test_30_reconnect_en(self):
        self.action_is("30 reconnect en", "reconnect the third account", "reconnect_account", "acc3")

    def test_31_reconnect_this(self):
        # «این اکانت» = the account in use (acc1 here)
        self.action_is("31 reconnect this", "اتصال این اکانت رو درست کن", "reconnect_account", "acc1")

    def test_32_remove_requires_confirm(self):
        out = self.say("اکانت دوم رو حذف کن")
        rec("32 remove confirm", "اکانت دوم رو حذف کن", "confirm + token",
            "confirm=%s" % out.get("requires_confirmation"),
            bool(out.get("requires_confirmation")) and bool(out.get("confirm_token")))

    def test_33_remove_targets_right_account(self):
        out = self.say("اکانت دوم رو حذف کن")
        act = (out.get("data") or {}).get("action") or {}
        rec("33 remove target", "اکانت دوم رو حذف کن", "acc2", act.get("account"),
            act.get("account") == "acc2")

    def test_34_remove_ghost_no_token(self):
        out = self.say("اکانت نهم رو حذف کن")
        rec("34 remove ghost", "اکانت نهم رو حذف کن", "no token",
            str(bool(out.get("confirm_token"))), not out.get("confirm_token"))

    def test_35_remove_en(self):
        out = self.say("remove the second account")
        rec("35 remove en", "remove the second account", "acc2 + confirm",
            (out.get("data") or {}).get("action", {}).get("account"),
            (out.get("data") or {}).get("action", {}).get("account") == "acc2"
            and bool(out.get("requires_confirmation")))


class TestListAndProfile(Base):
    def test_36_list_fa(self):
        out = self.say("اکانت‌هام رو نشون بده")
        rows = (out.get("data") or {}).get("accounts") or []
        rec("36 list fa", "اکانت‌هام رو نشون بده", "3 real rows", len(rows), len(rows) == 3)

    def test_37_list_count(self):
        out = self.say("چند حساب دارم")
        rec("37 list count", "چند حساب دارم", "3", (out.get("data") or {}).get("count"),
            (out.get("data") or {}).get("count") == 3)

    def test_38_list_en(self):
        out = self.say("list my accounts")
        rec("38 list en", "list my accounts", "3 rows",
            len((out.get("data") or {}).get("accounts") or []),
            len((out.get("data") or {}).get("accounts") or []) == 3)

    def test_39_list_shows_state(self):
        out = self.say("اکانت‌هام رو نشون بده")
        text = out.get("reply") or ""
        rec("39 list state", "اکانت‌هام", "connected/disconnected visible",
            text[:60], "متصل" in text)

    def test_40_default_profile_asks_for_text(self):
        out = self.say("اسم پیش‌فرض اکانت‌ها رو تنظیم کن")
        rec("40 default profile needs text", "اسم پیش‌فرض ...", "asks for the value",
            (out.get("reply") or "")[:45],
            "نام" in (out.get("reply") or "") or "بیو" in (out.get("reply") or ""))

    def test_41_default_profile_plans_after_value(self):
        store.jsave("profile_defaults.json", {"display_name": "xArt", "bio": "کاربر"})
        out = self.say("بیو پیش‌فرض همه اکانت‌ها")
        d = out.get("data") or {}
        act = d.get("action") or {}
        rec("41 default profile plan", "بیو پیش‌فرض همه", "set_default_profile + confirm",
            "%s/%s" % (act.get("type"), d.get("count")),
            act.get("type") == "set_default_profile" and bool(out.get("requires_confirmation")))

    def test_42_name_bio_single_account(self):
        out = self.say("اسم و بیوی اکانت دوم")
        act = (out.get("data") or {}).get("action") or {}
        rec("42 profile single", "اسم و بیوی اکانت دوم", "needs confirm",
            "%s/%s" % (act.get("type"), bool(out.get("requires_confirmation"))),
            bool(out.get("requires_confirmation")))


class TestHonesty(Base):
    def test_43_ghost_never_selected(self):
        out = self.say("اکانت پنجم رو انتخاب کن")
        act = (out.get("data") or {}).get("action") or {}
        rec("43 ghost select", "اکانت پنجم رو انتخاب کن", "no action",
            str(act.get("type")), not act.get("type"))

    def test_44_ambiguous_asks(self):
        out = self.say("اکانت رو باز کن")
        text = out.get("reply") or ""
        rec("44 ambiguous", "اکانت رو باز کن", "a question",
            text[:40], "؟" in text or "?" in text)

    def test_45_no_executed_claim(self):
        out = self.say("اکانت دوم رو باز کن")
        d = out.get("data") or {}
        rec("45 not claimed executed", "اکانت دوم رو باز کن", "executed=false",
            str(d.get("executed")), d.get("executed") is False)

    def test_46_action_requires_client(self):
        out = self.say("اکانت دوم رو باز کن")
        act = (out.get("data") or {}).get("action") or {}
        rec("46 client execution", "اکانت دوم رو باز کن", "requires_client_execution",
            str(act.get("requires_client_execution")),
            act.get("requires_client_execution") is True)

    def test_47_unknown_sentence_no_tool(self):
        out = self.say("امروز هوا چطوره")
        rec("47 unknown", "امروز هوا چطوره", "no tool, honest reply",
            "%s/%s" % (out.get("intent"), out.get("tool")),
            not out.get("tool") and out.get("intent") in ("unknown", "unresolved"))

    def test_48_active_account_persists_in_memory(self):
        self.say("اکانت دوم رو انتخاب کن")
        rec("48 memory keeps last account", "select acc2 → next turn",
            "acc2", self.art.memory.short.get("last_account"),
            self.art.memory.short.get("last_account") == "acc2")

    def test_49_reference_after_selection(self):
        self.say("اکانت دوم رو انتخاب کن")
        out = self.say("وضعیت این اکانت")
        d = out.get("data") or {}
        rec("49 this account after select", "وضعیت این اکانت", "acc2", d.get("account"),
            d.get("account") == "acc2")

    def test_50_no_account_reply_is_honest(self):
        art = Art(self.db, store, lambda: [], lambda limit=5: [])
        out = art.chat("وضعیت حساب", "")
        rec("50 empty registry", "وضعیت حساب (no accounts)", "says nothing is connected",
            (out.get("reply") or "")[:40], "حسابی" in (out.get("reply") or ""))


class ZZTestReport(unittest.TestCase):
    def test_zz_write_report(self):
        failed = [r for r in RESULTS if r["verdict"] != "PASS"]
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "docs", "TEST_MATRIX_ACCOUNTS.md")
        with open(path, "w", encoding="utf-8") as f:
            f.write("# Stage E — account management matrix (50 cases)\n\n")
            f.write("Generated by `tests/test_account_matrix.py`.\n\n")
            f.write("| # | case | input | expected | actual | verdict |\n|---|---|---|---|---|---|\n")
            for i, r in enumerate(RESULTS, 1):
                f.write("| %d | %s | `%s` | %s | %s | %s |\n" %
                        (i, r["case"], r["input"], r["expected"], str(r["actual"])[:70],
                         r["verdict"]))
            f.write("\n**Result: %d/%d passed**\n" % (len(RESULTS) - len(failed), len(RESULTS)))
        self.assertEqual(len(RESULTS), 50)
        self.assertEqual(failed, [], "failed: %s" % [r["case"] for r in failed])


if __name__ == "__main__":
    unittest.main(verbosity=2)
