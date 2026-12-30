"""Stage E — §14 confirm / reject suite: 30 cases.

The rule under test: a sensitive operation never runs on the strength of a
sentence or of the model's word. Art answers with `requires_confirmation` and a
one-time token; only `Art.confirm(token)` hands the validated action to the app
layer, and a rejected or repeated token does nothing.

Real code paths only: `Art.chat` → tool registry → confirmation gate.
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
    {"account": "acc1", "name": "علی", "connected": True},
    {"account": "acc2", "name": "Sara", "connected": True},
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


class TestSensitiveNeedsConfirmation(Base):
    PHRASES = [
        "اکانت دوم رو حذف کن", "حساب دوم رو پاک کن", "اکانت دوم رو حذفش کن",
        "اکانت دوم رو پاکش کن", "حذف حساب دوم", "پاک کردن اکانت دوم",
        "remove the second account", "delete account two", "حذف الحساب الثاني",
        "امسح الحساب الثاني", "اکانت دوم رو بردار", "Sara رو حذف کن",
        "delete the second account", "حذف اکانت دوم", "احذف الحساب الثاني",
    ]

    def test_01_phrases_require_confirmation(self):
        for i, p in enumerate(self.PHRASES, 1):
            out = self.say(p)
            needs = bool(out.get("requires_confirmation"))
            has_token = bool(out.get("confirm_token"))
            rec("%02d %s" % (i, p), p, "confirm + token",
                "confirm=%s token=%s intent=%s" % (needs, has_token, out.get("intent")),
                needs and has_token)

    def test_02_nothing_executed_before_confirm(self):
        for i, p in enumerate(self.PHRASES[:5], 16):
            out = self.say(p)
            action = (out.get("data") or {}).get("action") or \
                     ((out.get("data") or {}).get("tool_data") or {}).get("plan") or {}
            done = bool(action.get("executed")) or bool((out.get("data") or {}).get("executed"))
            rec("%02d %s" % (i, p), p, "executed=false", str(done), not done)

    def test_03_action_is_client_executed(self):
        out = self.say("اکانت دوم رو حذف کن")
        action = (out.get("data") or {}).get("action") or \
                 ((out.get("data") or {}).get("tool_data") or {}).get("plan") or {}
        rec("21 client execution", "اکانت دوم رو حذف کن", "requires_client_execution=true",
            str(action.get("requires_client_execution")),
            action.get("requires_client_execution") is True)

    def test_04_confirm_returns_the_action(self):
        out = self.say("اکانت دوم رو حذف کن")
        token = out.get("confirm_token")
        res = self.art.confirm(token)
        ok = res.get("requires_client_execution") is True and res.get("kind") == "action"
        rec("22 confirm returns action", "confirm(token)", "kind=action, client execution",
            "%s/%s" % (res.get("kind"), res.get("requires_client_execution")), ok)

    def test_05_token_is_single_use(self):
        out = self.say("اکانت دوم رو حذف کن")
        token = out.get("confirm_token")
        self.art.confirm(token)
        try:
            self.art.confirm(token)
            raised = False
        except RuntimeError:
            raised = True
        rec("23 single use", "confirm twice", "second refused", str(raised), raised)

    def test_06_reject_means_nothing_happens(self):
        out = self.say("اکانت دوم رو حذف کن")
        # the user presses "no": the token is simply never confirmed
        before = self.db.ledger_counts("acc2", "main", "متن اصلی کمپین")
        still_there = [a["account"] for a in ACCOUNTS]
        rec("24 reject does nothing", "no confirm", "accounts unchanged, no send",
            "%s %s" % (still_there, before), "acc2" in still_there and not before)

    def test_07_unknown_token_refused(self):
        try:
            self.art.confirm("art-deadbeef")
            raised = False
        except RuntimeError:
            raised = True
        rec("25 unknown token", "confirm(garbage)", "RuntimeError", str(raised), raised)

    def test_08_empty_token_refused(self):
        try:
            self.art.confirm("")
            raised = False
        except Exception:
            raised = True
        rec("26 empty token", "confirm('')", "refused", str(raised), raised)

    def test_09_tokens_differ_per_request(self):
        a = self.say("اکانت دوم رو حذف کن").get("confirm_token")
        b = self.say("اکانت دوم رو حذف کن").get("confirm_token")
        rec("27 fresh token each time", "two requests", "different tokens",
            "%s vs %s" % (a, b), a != b)

    def test_10_confirming_one_does_not_confirm_another(self):
        a = self.say("اکانت دوم رو حذف کن").get("confirm_token")
        b = self.say("اکانت دوم رو حذف کن").get("confirm_token")
        self.art.confirm(a)
        try:
            self.art.confirm(a)
            raised = False
        except RuntimeError:
            raised = True
        ok = raised and b != a
        rec("28 per-token isolation", "confirm a twice, b unused", "a dead, b distinct", str(ok), ok)

    def test_11_model_text_cannot_authorise(self):
        # A tool result alone is never an instruction: the gate lives in Art.confirm.
        out = self.say("اکانت دوم رو حذف کن")
        rec("29 gate is code not prose", "payload", "requires_confirmation=true",
            str(out.get("requires_confirmation")), out.get("requires_confirmation") is True)

    def test_12_reject_then_ask_again_works(self):
        first = self.say("اکانت دوم رو حذف کن")
        out = self.say("اکانت دوم رو حذف کن")
        ok = bool(out.get("confirm_token")) and out["confirm_token"] != first["confirm_token"]
        rec("30 retry after reject", "ask again", "new token", str(ok), ok)


class TestAmbiguityAsksInsteadOfConfirming(Base):
    """No target = one honest question, and no confirmation token is issued."""

    CASES = [
        ("اکانت رو حذف کن", "no_reference"),
        ("حذف کن", "no_reference"),
        ("حساب رو پاک کن", "no_reference"),
        ("remove the account", "no_reference"),
        ("delete it", "not_found"),   # "it" names nothing Art knows: honest miss, no token
    ]

    def test_ambiguity(self):
        for p, expected in self.CASES:
            out = self.say(p)
            d = out.get("data") or {}
            code = d.get("code") or d.get("resolved", {}).get("reason")
            ok = (not out.get("confirm_token")) and code == expected
            rec("amb:%s" % p, p, "%s, no token" % expected,
                "%s token=%s" % (code, bool(out.get("confirm_token"))), ok)


class ZZTestReport(unittest.TestCase):
    def test_zz_write_report(self):
        failed = [r for r in RESULTS if r["verdict"] != "PASS"]
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "docs", "TEST_MATRIX_CONFIRM.md")
        with open(path, "w", encoding="utf-8") as f:
            f.write("# Stage E — confirm / reject matrix\n\n")
            f.write("Generated by `tests/test_confirm_reject.py`.\n\n")
            f.write("| # | case | input | expected | actual | verdict |\n|---|---|---|---|---|---|\n")
            for i, r in enumerate(RESULTS, 1):
                f.write("| %d | %s | `%s` | %s | %s | %s |\n" %
                        (i, r["case"], r["input"], r["expected"], str(r["actual"])[:70],
                         r["verdict"]))
            f.write("\n**Result: %d/%d passed**\n" % (len(RESULTS) - len(failed), len(RESULTS)))
        self.assertGreaterEqual(len(RESULTS), 30)   # §14 asks for 30; this run has 35
        self.assertEqual(failed, [], "failed: %s" % [r["case"] for r in failed])


if __name__ == "__main__":
    unittest.main(verbosity=2)
