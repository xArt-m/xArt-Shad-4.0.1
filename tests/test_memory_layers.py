"""Stage E — §14 "memory & reference" suite: 50 cases.

Two things are checked here, both against real code:

  * the memory layers behave (trust levels, expiry, corrections, deletions,
    credential refusal, unfinished operations, no redundant questions);
  * a reference in a sentence («اکانت قبلی», «همون حساب», «این اکانت») resolves
    to the same account that memory says was used — so the user never has to
    repeat themselves.

Every case records input / expected / actual / verdict in `RESULTS`, and
`TestReport` writes the table to `docs/TEST_MATRIX_MEMORY.md` so the report is
generated from the run, not typed by hand.
"""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, "python")
from xart import store
from xart.accounts import resolve
from xart.memory import ArtMemory, SecretRejected, looks_secret

RESULTS = []

ACCOUNTS = [
    {"account": "acc1", "name": "علی", "connected": True, "contacts": 12},
    {"account": "acc2", "name": "Sara", "connected": True, "contacts": 40},
    {"account": "acc3", "name": "کار", "connected": False, "contacts": 5},
]


def rec(case, given, expected, actual, ok):
    RESULTS.append({"case": case, "input": given, "expected": expected,
                    "actual": actual, "verdict": "PASS" if ok else "FAIL"})



class Ctx:
    """The orchestrator context `resolve()` reads (last tool, last list)."""

    def __init__(self, last_tool=None, last_list=None):
        self._c = {"last_tool": last_tool or {}, "last_list": last_list or []}

    def context(self):
        return self._c


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.init(self.tmp.name)
        self.clock = [1000]
        self.mem = ArtMemory(store, now=lambda: self.clock[0])

    def tearDown(self):
        self.tmp.cleanup()

    def advance(self, s):
        self.clock[0] += s


class TestLayersAndTrust(Base):
    def test_01_preference_roundtrip(self):
        self.mem.put("preference", "msg_suffix", "کوتاه")
        got = self.mem.get("preference", "msg_suffix")
        rec("01 preference roundtrip", "put(msg_suffix)", "value=کوتاه",
            got["value"], got["value"] == "کوتاه")

    def test_02_probable_is_labelled(self):
        e = self.mem.put("preference", "tone", "formal")
        rec("02 probable trust", "put(default)", "confidence=probable",
            e["confidence"], e["confidence"] == "probable")

    def test_03_definite_beats_probable(self):
        self.mem.put("preference", "tone", "formal", confidence="definite", source="user")
        e = self.mem.put("preference", "tone", "casual", confidence="probable", source="guess")
        rec("03 no downgrade", "probable over definite", "value=formal",
            e["value"], e["value"] == "formal")

    def test_04_probable_can_be_replaced_by_definite(self):
        self.mem.put("preference", "tone", "casual")
        self.mem.put("preference", "tone", "formal", confidence="definite", source="user")
        got = self.mem.get("preference", "tone")
        rec("04 upgrade allowed", "definite over probable", "confidence=definite",
            got["confidence"], got["confidence"] == "definite")

    def test_05_every_entry_has_date_and_source(self):
        e = self.mem.put("app", "settings_page", "page 4")
        ok = e["created"] == 1000 and e["source"] == "user"
        rec("05 provenance", "put(app, settings_page)", "created+source present",
            "created=%s source=%s" % (e["created"], e["source"]), ok)

    def test_06_supersede_is_recorded(self):
        self.mem.put("preference", "sign", "old")
        r = self.mem.correct("امضا: old", "امضا: new", layer="preference", key="sign")
        rec("06 correction supersedes", "correct(sign)", "entry.supersedes=was:sign",
            r["entry"]["supersedes"], r["entry"]["supersedes"] == "was:sign")

    def test_07_correction_is_definite_and_kept(self):
        self.mem.correct("پیام طولانی", "پیام کوتاه", layer="preference", key="len")
        got = self.mem.get("preference", "len")
        rec("07 correction trust", "get(preference.len)", "definite/پیام کوتاه",
            "%s/%s" % (got["confidence"], got["value"]),
            got["confidence"] == "definite" and got["value"] == "پیام کوتاه")

    def test_08_corrections_listed_separately(self):
        self.mem.correct("a", "b", key="k1")
        rows = self.mem.corrections()
        rec("08 corrections layer", "corrections()", "1 row", len(rows), len(rows) == 1)

    def test_09_last_correction_wins_for_same_key(self):
        self.mem.correct("x", "one", key="k")
        self.mem.correct("x", "two", key="k")
        got = self.mem.get("preference", "k")
        rec("09 latest correction", "two corrections", "two", got["value"], got["value"] == "two")


class TestExpiryAndDeletion(Base):
    def test_10_expired_fact_is_gone(self):
        self.mem.put("error", "limit", "wait 1h", ttl=60)
        self.advance(61)
        got = self.mem.get("error", "limit")
        rec("10 expiry on read", "ttl=60, +61s", "None", str(got), got is None)

    def test_11_unexpired_fact_survives(self):
        self.mem.put("error", "limit", "wait 1h", ttl=3600)
        self.advance(60)
        self.assertIsNotNone(self.mem.get("error", "limit"))
        rec("11 not expired", "ttl=3600, +60s", "present", "present", True)

    def test_12_expired_hidden_from_view(self):
        self.mem.put("error", "e1", "x", ttl=10)
        self.mem.put("error", "e2", "y")
        self.advance(11)
        rows = self.mem.layer("error")
        rec("12 view hides expired", "layer(error)", "1 row", len(rows), len(rows) == 1)

    def test_13_delete_one_key(self):
        self.mem.put("preference", "a", "1")
        self.mem.put("preference", "b", "2")
        self.assertTrue(self.mem.drop("preference", "a"))
        left = self.mem.layer("preference")
        rec("13 delete key", "drop(preference.a)", "b only",
            [e["key"] for e in left], [e["key"] for e in left] == ["b"])

    def test_14_delete_by_id(self):
        e = self.mem.put("app", "page", "x")
        self.assertTrue(self.mem.drop_id(e["id"]))
        rec("14 delete by id", "drop_id", "empty", len(self.mem.layer("app")),
            len(self.mem.layer("app")) == 0)

    def test_15_clear_layer(self):
        self.mem.put("error", "a", "1")
        self.mem.put("preference", "b", "2")
        self.mem.clear_layer("error")
        ok = self.mem.layer("error") == [] and len(self.mem.layer("preference")) == 1
        rec("15 clear layer", "clear_layer(error)", "error empty, preference kept", str(ok), ok)

    def test_16_wipe_everything(self):
        self.mem.put("preference", "a", "1")
        self.mem.remember_turn("user", "hi")
        self.mem.wipe()
        st = self.mem.stats()
        rec("16 wipe", "wipe()", "0 entries, 0 turns",
            "%s/%s" % (st["entries"], st["turns"]), st["entries"] == 0 and st["turns"] == 0)

    def test_17_delete_unknown_key_is_false(self):
        rec("17 delete missing", "drop(preference, nope)", "False",
            self.mem.drop("preference", "nope"), self.mem.drop("preference", "nope") is False)


class TestSecrets(Base):
    def test_18_password_refused(self):
        with self.assertRaises(SecretRejected):
            self.mem.put("preference", "pw", "password: hunter2")
        rec("18 password refused", "put pw", "SecretRejected", "raised", True)

    def test_19_otp_refused(self):
        with self.assertRaises(SecretRejected):
            self.mem.put("preference", "code", "کد تایید 4821")
        rec("19 otp refused", "put code", "SecretRejected", "raised", True)

    def test_20_bare_numeric_code_refused(self):
        with self.assertRaises(SecretRejected):
            self.mem.put("preference", "x", "731942")
        rec("20 numeric code", "put 731942", "SecretRejected", "raised", True)

    def test_21_session_refused(self):
        with self.assertRaises(SecretRejected):
            self.mem.put("preference", "s", "session=abc123")
        rec("21 session refused", "put session", "SecretRejected", "raised", True)

    def test_22_nothing_written_after_refusal(self):
        try:
            self.mem.put("preference", "pw", "رمز عبور من 12")
        except SecretRejected:
            pass
        rec("22 no partial write", "stats after refusal", "0 entries",
            self.mem.stats()["entries"], self.mem.stats()["entries"] == 0)

    def test_23_turn_with_secret_is_redacted(self):
        self.mem.remember_turn("user", "کد تایید 4821 را بزن")
        t = self.mem.turns()[-1]
        rec("23 turn redaction", "remember_turn(secret)", "[redacted]", t["text"],
            t["text"] == "[redacted]")

    def test_24_detector_arabic(self):
        rec("24 arabic secret", "كلمة المرور", "True", looks_secret("كلمة المرور بتاعي"),
            looks_secret("كلمة المرور بتاعي") is True)

    def test_25_normal_text_passes(self):
        rec("25 normal text", "پیام کمپین", "False", looks_secret("پیام کمپین را کوتاه کن"),
            looks_secret("پیام کمپین را کوتاه کن") is False)


class TestOperationsAndUnfinished(Base):
    def test_26_operation_recorded(self):
        self.mem.remember_operation("op1", "bulk_send", "acc1", "done", {"ok": 5})
        last = self.mem.last_operation()
        rec("26 operation log", "remember_operation", "op1/done",
            "%s/%s" % (last.get("action"), last.get("state")),
            last["action"] == "bulk_send" and last["state"] == "done")

    def test_27_unfinished_survives_restart(self):
        self.mem.mark_unfinished("op9", "bulk_send 40%", "acc1")
        fresh = ArtMemory(store, now=lambda: self.clock[0])
        rows = fresh.unfinished()
        rec("27 unfinished after restart", "mark_unfinished → new instance", "1 row",
            len(rows), len(rows) == 1)

    def test_28_finish_removes_unfinished(self):
        self.mem.mark_unfinished("op9", "bulk_send", "acc1")
        self.mem.finish("op9")
        rec("28 finish", "finish(op9)", "0 rows", len(self.mem.unfinished()),
            len(self.mem.unfinished()) == 0)

    def test_29_known_error_with_fix(self):
        self.mem.remember_error("LIMIT_WAIT", "سرویس محدودیت داد", "یک ساعت صبر کن")
        e = self.mem.known_error("LIMIT_WAIT")
        payload = json.loads(e["value"])
        rec("29 known error", "known_error", "fix present", payload["fix"],
            payload["fix"] == "یک ساعت صبر کن")

    def test_30_unknown_error_is_none(self):
        rec("30 unknown error", "known_error(NOPE)", "None", str(self.mem.known_error("NOPE")),
            self.mem.known_error("NOPE") is None)


class TestActiveAccountAndReferences(Base):
    def test_31_active_account_roundtrip(self):
        self.mem.set_active_account("acc2", "Sara")
        rec("31 active account", "set/get", "acc2", self.mem.active_account(),
            self.mem.active_account() == "acc2")

    def test_32_active_account_survives_restart(self):
        self.mem.set_active_account("acc3")
        fresh = ArtMemory(store)
        rec("32 active persists", "new instance", "acc3", fresh.active_account(),
            fresh.active_account() == "acc3")

    def _ref(self, phrase, expect, active="acc2", prev="acc1"):
        ctx = Ctx(last_tool={"account": prev} if prev else {}, last_list=[])
        r = resolve(phrase, ACCOUNTS, memory=ctx, active=active)
        rec("ref:%s" % phrase, phrase, expect,
            "%s/%s" % (r.account, r.reason), r.account == expect)

    def test_33_this_account_uses_active(self):
        self._ref("این اکانت", "acc2")

    def test_34_that_account_uses_previous(self):
        # «همون حساب» = the account Art just used, not necessarily the active one.
        self._ref("همون حساب", "acc1")

    def test_35_previous_account(self):
        self._ref("اکانت قبلی", "acc1")

    def test_36_ordinal_second(self):
        self._ref("اکانت دوم", "acc2")

    def test_37_ordinal_first(self):
        self._ref("اکانت اول", "acc1")

    def test_38_by_name(self):
        self._ref("Sara", "acc2")

    def test_39_by_name_persian(self):
        self._ref("علی", "acc1")

    def test_40_arabic_reference(self):
        self._ref("الحساب السابق", "acc1")

    def test_41_unknown_reference_not_found(self):
        r = resolve("اکانت ناموجود", ACCOUNTS, memory=Ctx(), active="acc2")
        rec("ref:unknown", "اکانت ناموجود", "not_found", r.reason, r.reason == "not_found")

    def test_42_empty_reference_uses_active(self):
        r = resolve("", ACCOUNTS, memory=Ctx(), active="acc2")
        rec("ref:empty", "", "active", r.reason, r.reason == "active")

    def test_43_no_accounts_at_all(self):
        r = resolve("این اکانت", [], memory=Ctx(), active="")
        rec("ref:no accounts", "این اکانت ([])", "empty/not_found",
            "%s/%s" % (r.account, r.reason), r.account == "")

    def test_44_previous_when_no_previous(self):
        r = resolve("اکانت قبلی", ACCOUNTS, memory=Ctx(), active="")
        rec("ref:no previous", "اکانت قبلی (no memory, no active)", "no_previous",
            r.reason, r.reason == "no_previous")

    def test_45_out_of_range_ordinal(self):
        r = resolve("اکانت نهم", ACCOUNTS, memory=Ctx(), active="acc1")
        rec("ref:ordinal 9", "اکانت نهم", "ordinal_out_of_range",
            r.reason, r.reason == "ordinal_out_of_range")


class TestNoRedundantQuestions(Base):
    def test_46_first_ask_allowed(self):
        rec("46 first ask", "ask_once(device)", "False", self.mem.ask_once("device"),
            self.mem.ask_once("device") is False)

    def test_47_second_ask_blocked(self):
        self.mem.answered("device", "android")
        rec("47 second ask blocked", "ask_once after answer", "True",
            self.mem.ask_once("device"), self.mem.ask_once("device") is True)

    def test_48_answer_is_a_preference(self):
        self.mem.answered("model_size", "0.5b")
        got = self.mem.get("preference", "q:model_size")
        rec("48 answer stored", "get(preference.q:model_size)", "0.5b", got["value"],
            got["value"] == "0.5b")

    def test_49_questions_are_independent(self):
        self.mem.answered("device", "android")
        rec("49 independent keys", "ask_once(model_size)", "False",
            self.mem.ask_once("model_size"), self.mem.ask_once("model_size") is False)

    def test_50_stats_are_honest(self):
        self.mem.put("preference", "a", "1")
        self.mem.put("error", "b", "2")
        st = self.mem.stats()
        rec("50 stats by layer", "stats()", "2 entries / preference=1 error=1",
            "%s %s" % (st["entries"], st["by_layer"]),
            st["entries"] == 2 and st["by_layer"]["preference"] == 1 and st["by_layer"]["error"] == 1)


class ZZTestReport(unittest.TestCase):
    """Writes the real run to a markdown table (evidence, not a claim)."""

    def test_zz_write_report(self):
        self.assertEqual(len(RESULTS), 50)
        failed = [r for r in RESULTS if r["verdict"] != "PASS"]
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "docs", "TEST_MATRIX_MEMORY.md")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write("# Stage E — memory & reference matrix (%d cases)\n\n" % len(RESULTS))
            f.write("Generated by `tests/test_memory_layers.py` on every run.\n\n")
            f.write("| # | case | input | expected | actual | verdict |\n")
            f.write("|---|---|---|---|---|---|\n")
            for i, r in enumerate(RESULTS, 1):
                f.write("| %d | %s | `%s` | %s | %s | %s |\n" %
                        (i, r["case"], r["input"], r["expected"],
                         str(r["actual"])[:80], r["verdict"]))
            f.write("\n**Result: %d/%d passed**\n" % (len(RESULTS) - len(failed), len(RESULTS)))
        self.assertEqual(failed, [], "failed cases: %s" % [r["case"] for r in failed])


if __name__ == "__main__":
    unittest.main(verbosity=2)
