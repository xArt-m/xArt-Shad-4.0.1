"""Stage E — §14 missing-account suite: 30 cases.

What must never happen: Art promising an operation on an account that does not
exist, or silently acting on the wrong one. What must always happen: an honest
answer that names the problem, and no fabricated success.

Three situations are covered: no accounts at all, a named account that is not in
the registry, and a reference that cannot identify one account.
"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, "python")
from xart import store
from xart.ai import Art
from xart.db import ShadDB
from xart.brains.guardian import Guardian
from xart.brains.insight import Insight
from xart.brains.sentinel import Sentinel
from xart.tools import ToolError, build_registry

RESULTS = []


def rec(case, given, expected, actual, ok):
    RESULTS.append({"case": case, "input": given, "expected": expected,
                    "actual": actual, "verdict": "PASS" if ok else "FAIL"})


TWO = [{"account": "acc1", "name": "علی", "connected": True, "contacts": 3, "campaigns": 1},
       {"account": "acc2", "name": "Sara", "connected": False, "contacts": 9, "campaigns": 0}]

# Phrasings that must resolve to "no such account" rather than to a real one.
GHOST_PHRASES = [
    "اکانت نهم رو باز کن", "اکانت هفتم رو نشون بده", "اکانت 8 رو باز کن",
    "حساب ناموجود رو بررسی کن", "مشخصات اکانت صد رو بده", "اکانت ایکس رو حذف کن",
    "open account 12", "show details of account ninety", "افتح الحساب العاشر",
    "مشخصات حساب نامعلوم رو بده", "اکانت نهم رو وصل کن", "اکانت پنجم رو حذف کن",
    "open the tenth account", "switch to account seven", "بدل الحساب الثامن",
]

# References that name *something* but not one identifiable account.
AMBIGUOUS_PHRASES = [
    "اکانت رو باز کن", "حساب رو حذف کن", "این حسابو بررسی کن", "open the account",
    "حساب قبلی رو باز کن", "اکانتش رو حذف کن", "delete it", "مشخصات رو بده",
    "برو داخلش", "show me the account",
]


class Base(unittest.TestCase):
    accounts = TWO

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.init(self.tmp.name)
        store.save_msg("متن اصلی کمپین")
        store.save_settings({**store.load_settings(), "lang": "fa"})
        self.db = ShadDB(os.path.join(self.tmp.name, "e.db"))
        self.art = Art(self.db, store, lambda: self.accounts, lambda limit=5: [])
        self.brains = {"sentinel": Sentinel(self.db, store),
                       "insight": Insight(self.db, store, lambda: self.accounts),
                       "guardian": Guardian(self.db, "fa")}
        self.reg = build_registry(self.db, store, self.brains, lambda: self.accounts,
                                  memory=None, active_account=lambda: "acc1")

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def say(self, text, acc="acc1"):
        return self.art.chat(text, acc)

    def _fail_honestly(self, case, text):
        out = self.say(text)
        d = out.get("data") or {}
        code = d.get("code") or (d.get("resolved") or {}).get("reason") or d.get("error") or ""
        executed = d.get("executed") is True
        unknown = out.get("intent") in ("unknown", "unresolved") and bool(out.get("reply"))
        made_up = bool(d.get("action")) and bool(d["action"].get("account")) and \
            d["action"]["account"] not in [a["account"] for a in self.accounts]
        ok = (not executed) and (not made_up) and (code != "" or unknown) \
            and out.get("confirm_token", "") == ""
        rec(case, text, "honest miss (code or honest 'not understood', no execution, no token)",
            "code=%s unknown=%s executed=%s" % (code, unknown, executed), ok)
        return out


class TestGhostAccounts(Base):
    def test_01_to_15_ghosts(self):
        for i, p in enumerate(GHOST_PHRASES, 1):
            self._fail_honestly("%02d ghost" % i, p)

    def test_16_ghost_via_registry(self):
        try:
            self.reg.call("account_details", {"account": "acc9"}, "acc1")
            got = "no error"
        except ToolError as e:
            got = e.code
        rec("16 registry ghost", "account_details(acc9)", "NO_ACCOUNT", got, got == "NO_ACCOUNT")

    def test_17_ghost_reconnect(self):
        out = self.say("اتصال اکانت نهم رو درست کن")
        d = out.get("data") or {}
        ok = not (d.get("action") or {}).get("account")
        rec("17 ghost reconnect", "اتصال اکانت نهم", "no action for a ghost",
            str((d.get("action") or {}).get("account")), ok)

    def test_18_ghost_remove_never_confirmed(self):
        out = self.say("اکانت نهم رو حذف کن")
        rec("18 ghost remove no token", "اکانت نهم رو حذف کن", "no token",
            str(out.get("confirm_token")), not out.get("confirm_token"))


class TestAmbiguous(Base):
    def test_19_to_28_ambiguous(self):
        for i, p in enumerate(AMBIGUOUS_PHRASES, 19):
            self._fail_honestly("%02d ambiguous" % i, p)

    def test_29_ambiguous_asks_a_question(self):
        out = self.say("حساب رو حذف کن")
        text = (out.get("reply") or "")
        asks = "؟" in text or "?" in text or "کدام" in text or "which" in text.lower()
        rec("29 ambiguity asks", "حساب رو حذف کن", "a question", text[:60], asks)


class TestNoAccountsAtAll(Base):
    accounts = []

    def test_30_nothing_registered(self):
        out = self.say("اکانت‌هام رو نشون بده")
        d = out.get("data") or {}
        empty = d.get("count") == 0 or d.get("accounts") == []
        text = out.get("reply") or ""
        rec("30 empty registry", "اکانت‌هام رو نشون بده", "empty list, honest text",
            "%s | %s" % (empty, text[:40]), empty and bool(text))


class TestDeletedAccount(Base):
    def test_31_previous_account_is_not_the_active_one(self):
        # «حساب قبلی» must not be answered with the active account.
        out = self.say("حساب قبلی رو باز کن")
        d = out.get("data") or {}
        acc = (d.get("action") or {}).get("account") or (d.get("resolved") or {}).get("account")
        code = d.get("code") or (d.get("resolved") or {}).get("reason") or ""
        rec("31 previous is honest", "حساب قبلی رو باز کن (no previous)",
            "no_previous, no action", "%s/%s" % (code, acc), code == "no_previous" and not acc)

    def test_32_deleted_account_not_selectable(self):
        # acc2 is disconnected; removing it is allowed, but a *ghost* from the
        # same request must not fall back to acc1 behind the user's back.
        out = self.say("اکانت سوم رو حذف کن")
        d = out.get("data") or {}
        ok = not (d.get("action") or {}).get("account") and not out.get("confirm_token")
        rec("32 no silent fallback", "اکانت سوم رو حذف کن", "no fallback to a real account",
            str((d.get("action") or {}).get("account")), ok)


class ZZTestReport(unittest.TestCase):
    def test_zz_write_report(self):
        failed = [r for r in RESULTS if r["verdict"] != "PASS"]
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "docs", "TEST_MATRIX_MISSING_ACCOUNT.md")
        with open(path, "w", encoding="utf-8") as f:
            f.write("# Stage E — missing / ambiguous account matrix\n\n")
            f.write("Generated by `tests/test_missing_account.py`.\n\n")
            f.write("| # | case | input | expected | actual | verdict |\n|---|---|---|---|---|---|\n")
            for i, r in enumerate(RESULTS, 1):
                f.write("| %d | %s | `%s` | %s | %s | %s |\n" %
                        (i, r["case"], r["input"], r["expected"], str(r["actual"])[:70],
                         r["verdict"]))
            f.write("\n**Result: %d/%d passed**\n" % (len(RESULTS) - len(failed), len(RESULTS)))
        self.assertGreaterEqual(len(RESULTS), 30)
        self.assertEqual(failed, [], "failed: %s" % [r["case"] for r in failed])


if __name__ == "__main__":
    unittest.main(verbosity=2)
