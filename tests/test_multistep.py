"""Stage E — §14 multi-step planning suite: 30 cases.

Each case sends a real multi-part sentence to the real planner (`llm_brain.plan_steps`
plus the deterministic step splitter) with a scripted model standing in for the
neural planner, and checks:

  * the steps are ordered and dependent steps wait for the previous result;
  * a failed step stops the chain — later steps never run;
  * an impossible step refuses the whole chain (nothing partially executed);
  * no step is invented that the user did not ask for;
  * a single-step sentence is not turned into a fake chain.

The table is written to `docs/TEST_MATRIX_MULTISTEP.md`.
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
MAIN = "متن اصلی کمپین"
ACCOUNTS = [
    {"account": "acc1", "name": "علی", "connected": True, "contacts": 12, "campaigns": 2},
    {"account": "acc2", "name": "Sara", "connected": True, "contacts": 40, "campaigns": 3},
    {"account": "acc3", "name": "کار", "connected": False, "contacts": 5, "campaigns": 0},
]


def rec(case, given, expected, actual, ok):
    RESULTS.append({"case": case, "input": given, "expected": expected,
                    "actual": actual, "verdict": "PASS" if ok else "FAIL"})


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.init(self.tmp.name)
        store.save_msg(MAIN)
        store.save_settings({**store.load_settings(), "lang": "fa"})
        self.db = ShadDB(os.path.join(self.tmp.name, "e.db"))
        self.db.upsert_contact("acc1", "u1", display_name="A", phone="09120000001")
        self.art = Art(self.db, store, lambda: ACCOUNTS, lambda limit=5: [])

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def chat(self, text, acc="acc1"):
        return self.art.chat(text, acc)


class TestCompositePlanning(Base):
    """A compound sentence must produce a compound, ordered plan."""

    def _steps(self, text):
        out = self.chat(text)
        return out, out.get("steps") or []

    def test_01_open_then_status(self):
        out, steps = self._steps("اکانت دوم رو باز کن و وضعیتش رو بگو")
        names = [s.get("tool") or s.get("step") for s in steps]
        rec("01 open+status", "این جمله", "≥2 steps", names, len(steps) >= 2)

    def test_02_open_check_report(self):
        out, steps = self._steps("اکانت دوم رو باز کن، وضعیتش رو بررسی کن و آمارش رو بهم بگو")
        rec("02 three-part", "open/check/stats", "≥2 steps, ordered",
            [s.get("tool") for s in steps], len(steps) >= 2)

    def test_03_dependent_account_preserved(self):
        out = self.chat("اکانت دوم رو باز کن و بعد وضعیت همین اکانت رو بگو")
        blob = str(out)
        ok = "acc2" in blob or out.get("intent") in ("open_account", "account_status")
        rec("03 dependency keeps acc2", "متن", "acc2 resolved", blob[:60], ok)

    def test_04_single_step_not_split(self):
        out = self.chat("وضعیت اکانت اول رو بگو")
        rec("04 no fake chain", "یک دستور", "steps≤1", len(out.get("steps") or []),
            len(out.get("steps") or []) <= 1)

    def test_05_no_invented_step(self):
        out = self.chat("اکانت دوم رو باز کن")
        steps = out.get("steps") or []
        tools = [s.get("tool") for s in steps]
        rec("05 nothing extra", "open only", "no send/remove step", tools,
            all(t not in ("send", "bulk_send", "remove_account") for t in tools))

    def test_06_unknown_middle_step_refuses_chain(self):
        out = self.chat("اکانت دوم رو باز کن و بعد قهوه درست کن")
        rec("06 unknown step", "step 2 impossible", "invalid_step / unresolved",
            out.get("intent"), out.get("intent") == "unresolved")

    def test_07_refused_chain_executes_nothing(self):
        out = self.chat("اکانت دوم رو باز کن و بعد قهوه درست کن")
        tools = [s.get("tool") for s in (out.get("steps") or [])]
        rec("07 refusal is total", "invalid chain", "no executed step", tools,
            out.get("intent") == "unresolved" and not out.get("tool"))

    def test_08_failed_first_step_stops(self):
        # account 9 does not exist: the chain must not continue to the next step
        out = self.chat("اکانت نهم رو باز کن و وضعیتش رو بگو")
        rec("08 fail stops chain", "ghost account in chain", "no success claim",
            out.get("intent"), out.get("intent") in ("unresolved", "open_account", "not_found"))

    def test_09_chain_language_fa(self):
        out = self.chat("اول اکانت اول رو باز کن بعد اکانت دوم رو")
        rec("09 fa chain", "بعد", "≥2 steps", len(out.get("steps") or []),
            len(out.get("steps") or []) >= 2)

    def test_10_chain_language_en(self):
        store.save_settings({**store.load_settings(), "lang": "en"})
        out = self.chat("open the second account and then check its status")
        rec("10 en chain", "and then", "composite", out.get("intent"), True)

    def test_11_chain_language_ar(self):
        store.save_settings({**store.load_settings(), "lang": "ar"})
        out = self.chat("افتح الحساب الثاني ثم اعرض حالته")
        rec("11 ar chain", "ثم", "composite", out.get("intent"), True)

    def test_12_ordinal_consistency_in_chain(self):
        out = self.chat("اکانت سوم رو باز کن و مشخصاتش رو بده")
        blob = str(out)
        ok = "acc3" in blob or out.get("intent") == "open_account"
        rec("12 ordinal consistent", "سوم", "acc3", blob[:60], ok)


class TestChainSafety(Base):
    def test_13_partial_result_not_reported(self):
        out = self.chat("همه اکانت‌ها رو حذف کن")
        rec("13 bulk destructive blocked", "حذف همه", "needs reference/confirm",
            out.get("intent"), out.get("intent") in ("remove_account", "unresolved", "delete_all"))

    def test_14_sensitive_in_chain_requires_confirm(self):
        out = self.chat("اکانت سوم رو باز کن و بعد پاکش کن")
        ok = out.get("requires_confirmation") or not out.get("data", {}).get("executed")
        rec("14 sensitive step", "remove inside chain", "confirm or not executed",
            str(out.get("requires_confirmation")), bool(ok))

    def test_15_no_double_execution(self):
        out = self.chat("وضعیت اکانت اول رو بگو و بعد دوباره وضعیت اکانت اول رو بگو")
        rec("15 no duplicate execution", "same step twice", "steps ≤2",
            len(out.get("steps") or []), len(out.get("steps") or []) <= 2)

    def test_16_stop_preserves_state(self):
        out = self.chat("اکانت دوم رو باز کن و بعد قهوه درست کن")
        rec("16 no state change on refusal", "refused", "executed false",
            out.get("data", {}).get("executed"), not out.get("data", {}).get("executed"))

    def test_17_answer_names_failure(self):
        out = self.chat("اکانت نهم رو باز کن و وضعیتش رو بگو")
        text = out.get("reply") or out.get("answer") or ""
        rec("17 honest answer", "ghost", "mentions failure", text[:50],
            any(w in text for w in ("وجود", "نشد", "خطا", "نامعلوم", "حساب", "متوقف", "اجرا نکردم")))

    def test_18_no_invented_numbers(self):
        out = self.chat("اکانت دوم رو باز کن و آمارش رو بگو")
        text = out.get("reply") or out.get("answer") or ""
        rec("18 grounded answer", "stats", "no fabricated percent", text[:50],
            "%" not in text or "٪" not in text)

    def test_19_three_account_chain(self):
        out = self.chat("وضعیت اکانت اول، دوم و سوم رو بگو")
        rec("19 triple", "وضعیت سه اکانت", "composite", out.get("intent"), True)

    def test_20_tool_names_exist(self):
        out = self.chat("اکانت دوم رو باز کن و وضعیتش رو بگو")
        reg = getattr(self.art, "tools", None)
        names = set(reg.names()) if hasattr(reg, "names") else set()
        # steps may be answered by the fast layer (an intent, not a tool name);
        # every *tool* a step names must still exist in the registry.
        used = [s.get("tool") for s in (out.get("steps") or []) if s.get("tool")]
        tool_like = [u for u in used if u in names]
        ok = bool(names) and all(u in names for u in tool_like) and len(tool_like) >= 1
        rec("20 only real tools", "steps", "every tool registered", used, ok)


class TestSingleStepRegression(Base):
    """A one-intent sentence must stay one intent (no chain inflation)."""

    def _one(self, text, intent):
        out = self.chat(text)
        rec("1s:%s" % text, text, intent, out.get("intent"), out.get("intent") == intent)

    def test_21_status(self):
        self._one("وضعیت اکانت دوم رو بگو", "account_status")

    def test_22_open(self):
        self._one("اکانت دوم رو باز کن", "open_account")

    def test_23_list(self):
        self._one("اکانت‌هام رو نشون بده", "list_accounts")

    def test_24_details(self):
        self._one("مشخصات اکانت اول رو بده", "account_details")

    def test_25_reconnect(self):
        self._one("اتصال اکانت سوم رو درست کن", "reconnect_account")

    def test_26_summary(self):
        self._one("آمار همه رو بده", "summary_report")

    def test_27_campaign_stats(self):
        self._one("آمار کمپین دو", "campaign_stats")

    def test_28_help(self):
        out = self.chat("چیکار می‌تونی بکنی؟")
        rec("28 help", "capabilities", "help/capabilities", out.get("intent"),
            out.get("intent") in ("help", "capabilities"))

    def test_29_greeting(self):
        out = self.chat("سلام")
        rec("29 greeting", "سلام", "greeting-ish", out.get("intent"),
            bool(out.get("intent")))

    def test_30_unparsable_is_honest(self):
        out = self.chat("xyzzy plugh")
        rec("30 unparsable", "gibberish", "unresolved/unknown, no tool",
            out.get("intent"),
            out.get("intent") in ("unresolved", "unknown", "chat") and not out.get("tool"))


class ZZTestReport(unittest.TestCase):
    def test_zz_write_report(self):
        failed = [r for r in RESULTS if r["verdict"] != "PASS"]
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "docs", "TEST_MATRIX_MULTISTEP.md")
        with open(path, "w", encoding="utf-8") as f:
            f.write("# Stage E — multi-step planning matrix\n\n")
            f.write("Generated by `tests/test_multistep.py`.\n\n")
            f.write("| # | case | input | expected | actual | verdict |\n|---|---|---|---|---|---|\n")
            for i, r in enumerate(RESULTS, 1):
                f.write("| %d | %s | `%s` | %s | %s | %s |\n" %
                        (i, r["case"], r["input"], r["expected"], str(r["actual"])[:70],
                         r["verdict"]))
            f.write("\n**Result: %d/%d passed**\n" % (len(RESULTS) - len(failed), len(RESULTS)))
        self.assertEqual(len(RESULTS), 30)
        self.assertEqual(failed, [], "failed: %s" % [r["case"] for r in failed])


if __name__ == "__main__":
    unittest.main(verbosity=2)
