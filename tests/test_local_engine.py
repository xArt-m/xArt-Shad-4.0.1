"""Local engine tests: offline guarantee, three languages, real tool data,
verification, memory hygiene and the honest GGUF status."""
import os
import socket
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, "python")
from xart import store
from xart.ai import Art
from xart.db import ShadDB
from xart.local_engine import LocalEngine
from xart.local_engine.memory import LayeredMemory
from xart.local_engine.nlu import NLU

MAIN = "متن اصلی کمپین تست"


class EngineBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.init(self.tmp.name)
        store.save_msg(MAIN)
        store.save_settings({**store.load_settings(), "lang": "fa"})
        self.db = ShadDB(os.path.join(self.tmp.name, "eng.db"))
        for i in range(6):
            self.db.upsert_contact("acc1", "u%d" % i, display_name="C%d" % i,
                                   phone="" if i == 5 else ("0912000000%d" % i))
        self.db.record_send_result("acc1", "u0", "main", MAIN, "sent", "s0")
        self.db.record_send_result("acc1", "u1", "main", MAIN, "unknown", error="Timeout")
        self.db.record_send_result("acc1", "u2", "main", MAIN, "failed", error="Flood")
        self.art = Art(self.db, store,
                       lambda: [{"account": "acc1", "name": "Main", "connected": True},
                                {"account": "acc2", "name": "Second", "connected": False}],
                       lambda limit=5: [])
        self.engine = self.art.engine

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()


class TestOfflineGuarantee(EngineBase):
    def test_works_with_every_socket_blocked(self):
        def blocked(*a, **k):
            raise OSError("network disabled for this test")

        with mock.patch.object(socket.socket, "connect", blocked), \
                mock.patch.object(socket, "create_connection", blocked), \
                mock.patch.object(socket, "getaddrinfo", blocked):
            for q in ("وضعیت ارسال ها", "اسکن کن", "چندتا نامشخص داریم", "گزارش کلی بده",
                      "چرا اکانت محدود شده", "with a few sends blocked"):
                r = self.engine.chat(q, "acc1")
                self.assertTrue(r["reply"])
                self.assertTrue(r["offline"])
        self.assertFalse(self.engine.status()["network_required"])

    def test_no_cloud_api_is_configured_anywhere(self):
        st = self.engine.status()
        self.assertTrue(st["offline"])
        self.assertIn("nlu", st["layers"])
        self.assertEqual(st["engine"], "xart_local_engine")

    def test_llm_status_is_truthful_when_absent(self):
        llm = self.engine.status()["llm"]
        if not llm["present"]:
            self.assertFalse(llm["active"])
            self.assertEqual(llm["reason"], "no_model_file")
            self.assertEqual(llm["model_dir"].split(os.sep)[-1], "models")

    def test_answer_reports_llm_used_false_without_model(self):
        r = self.engine.chat("سلام", "acc1")
        self.assertFalse(r["llm_used"])


class TestTrilingual(EngineBase):
    def test_same_facts_in_three_languages(self):
        out = {}
        for lang, q in (("fa", "وضعیت ارسال ها چطوره"),
                        ("en", "show delivery status"),
                        ("ar", "حالة الإرسال")):
            r = self.engine.chat(q, "acc1")
            self.assertEqual(r["intent"], "main_stats", (lang, r["intent"]))
            self.assertEqual(r["lang"], lang)
            out[lang] = r["reply"]
        for lang, text in out.items():
            self.assertIn("1", text)
            self.assertIn("source" if lang == "en" else ("منبع" if lang == "fa" else "المصدر"), text)

    def test_persian_and_arabic_digits(self):
        nlu = NLU()
        r = self.engine.chat("حساب ۱ رو اسکن کن", "acc1")
        self.assertEqual(r["intent"], "scan_account")
        self.assertEqual(nlu.detect_lang("مرحبا كيف حالك"), "ar")
        self.assertEqual(nlu.detect_lang("سلام چطوری"), "fa")
        self.assertEqual(nlu.detect_lang("hello there"), "en")

    def test_greeting_and_help_are_not_canned_data_answers(self):
        for lang, q, marker in (("fa", "سلام", "Art"), ("en", "hello", "Art"), ("ar", "مرحبا", "Art")):
            store.save_settings({**store.load_settings(), "lang": lang})
            r = self.engine.chat(q, "acc1")
            self.assertIn(marker, r["reply"])


class TestRealNumbers(EngineBase):
    def test_scan_answer_matches_database(self):
        r = self.engine.chat("اکانت رو اسکن کن", "acc1")
        self.assertEqual(r["intent"], "scan_account")
        self.assertIn("کل 6", r["reply"])
        counts = r["results"][0]["counts"]
        self.assertEqual(counts["main_sent"], 1)
        self.assertEqual(counts["main_unknown"], 1)
        self.assertEqual(counts["main_failed"], 1)
        self.assertEqual(counts["no_private_chat"], 1)
        self.assertEqual(sum(counts.values()), 6)

    def test_unknown_answer_is_the_real_unknown_count(self):
        r = self.engine.chat("چندتا مخاطب نامشخص داریم", "acc1")
        self.assertEqual(r["intent"], "unknown_count")
        self.assertIn("1", r["reply"])

    def test_threshold_answer_contains_no_invented_number(self):
        r = self.engine.chat("با چندتا ارسال محدود میشم", "acc1")
        self.assertEqual(r["intent"], "threshold_question")
        self.assertNotRegex(r["reply"], r"\b\d{2,}\b")

    def test_unknown_question_never_fabricates(self):
        r = self.engine.chat("قیمت دلار امروز چنده", "acc1")
        self.assertIn(r["intent"], ("unknown",))
        self.assertNotRegex(r["reply"], r"\d{3,}")

    def test_scan_of_empty_account_is_honest(self):
        r = self.engine.chat("حساب acc2 رو اسکن کن", "acc2")
        self.assertNotIn("کل 0", r["reply"])
        self.assertTrue(r["reply"])


class TestVerification(EngineBase):
    def test_scan_result_is_verified_and_steps_are_real(self):
        r = self.engine.chat("اسکن کن", "acc1")
        steps = [s["step"] for s in r["steps"]]
        self.assertIn("verified", steps)
        self.assertGreaterEqual(len(r["steps"]), 3)

    def test_broken_tool_result_is_reported_not_shown(self):
        original = self.engine.tools.call

        def fake(name, args=None, account=""):
            out = original(name, args, account)
            if name == "scan_account":
                data = dict(out["data"])
                data["counts"] = {"main_sent": 999}       # deliberately inconsistent
                out = {**out, "data": data}
            return out

        with mock.patch.object(self.engine.tools, "call", fake):
            r = self.engine.chat("اسکن کن", "acc1")
        self.assertNotIn("999", r["reply"])

    def test_sensitive_intent_needs_confirmation(self):
        plan = self.engine.planner.plan("account_profile", {"slots": {}}, "acc1")
        self.assertEqual(plan["permission"], "sensitive")
        self.assertTrue(plan["needs_confirmation"])


class TestMemoryHygiene(EngineBase):
    def test_chat_turns_are_kept_in_short_memory(self):
        self.engine.chat("سلام", "acc1")
        self.assertGreaterEqual(self.engine.memory.short_count(), 2)

    def test_credentials_never_enter_memory(self):
        mem = LayeredMemory(store)
        mem.remember_turn("user", "کد تایید من 12345 است")
        mem.remember_fact("phone", "09120000001")
        self.assertEqual(mem.short()[-1]["text"], "[redacted: credential]")
        raw = open(store.p("memory_long.json"), encoding="utf-8").read()
        self.assertNotIn("12345", raw)

    def test_memory_is_user_controllable(self):
        self.engine.memory.remember_fact("city", "Tehran")
        self.assertIn("city", self.engine.memory.facts())
        self.engine.memory.forget()
        self.assertEqual(self.engine.memory.facts(), {})
        self.engine.memory.clear_short()
        self.assertEqual(self.engine.memory.short_count(), 0)

    def test_memory_stats_expose_layers(self):
        st = self.engine.memory.stats()
        self.assertIn("short_turns", st)
        self.assertIn("long_facts", st)


if __name__ == "__main__":
    unittest.main(verbosity=2)
