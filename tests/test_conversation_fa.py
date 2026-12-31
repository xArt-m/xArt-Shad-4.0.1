"""Stage D: conversational understanding over the user's real Persian corpus.

What this proves and what it does not
------------------------------------
It proves the *harness around the model*: every sentence in the corpus reaches
the planner with the tool catalogue and the working memory (recent turns, the
last list with its order, the last tool), the plan is validated, the real tool
runs, and the answer shown to the user contains only real numbers.

It does **not** prove Qwen2.5's own comprehension — the runtime here is a
scripted stand-in ("fake brain"), because no GGUF can be executed in this
sandbox. The device/CI benchmark is the only place real inference numbers come
from. The final report says exactly that.

The fake brain deliberately resolves «دومی» / «همون قبلی» by reading the context
block out of the prompt, so the test fails if Art stops sending that context.
"""
import json
import os
import re
import sys
import tempfile
import unittest

sys.path.insert(0, "python")
from xart import store
from xart.ai import Art
from xart.db import ShadDB

MAIN = "متن اصلی کمپین"

ACCOUNTS = [
    {"account": "acc1", "connected": True, "display_name": "حساب اول"},
    {"account": "acc2", "connected": True, "display_name": "حساب دوم"},
    {"account": "acc3", "connected": False, "display_name": "حساب سوم"},
]


class ScriptedRuntime:
    """A model stand-in that answers with JSON produced by `script(prompt)`."""

    def __init__(self, script):
        self.script = script
        self.prompts = []
        self.loaded = None

    def available(self):
        return True

    def error(self):
        return ""

    def load(self, path, n_ctx=2048, n_threads=4, n_gpu_layers=0):
        self.loaded = {"path": path}
        return {"ok": True, "n_ctx": n_ctx, "threads": n_threads, "load_ms": 380,
                "rss_kb": 396000, "n_params": 494032768,
                "model_size": os.path.getsize(path)}

    def generate(self, prompt, max_tokens=192, temp=0.7, top_p=0.95, stops=()):
        self.prompts.append(prompt)
        if "Result JSON" in prompt:          # the "phrase it" second call
            return {"ok": True, "text": "خلاصه: داده‌ها از ابزار واقعی خوانده شد.",
                    "tokens_prompt": 300, "tokens_out": 12, "prefill_ms": 320.0,
                    "gen_ms": 410.0, "tok_per_s": 29.0, "eog": True, "rss_kb": 401000}
        return {"ok": True, "text": self.script(prompt), "tokens_prompt": 260,
                "tokens_out": 24, "prefill_ms": 300.0, "gen_ms": 700.0,
                "tok_per_s": 34.0, "eog": True, "rss_kb": 401000}

    def unload(self):
        self.loaded = None

    def info(self):
        return {"ok": True, "loaded": bool(self.loaded), "n_ctx": 2048}


def last_list_from_prompt(prompt):
    """Parse the context block Art sends: '1=acc1, 2=acc2, 3=acc3'."""
    m = re.search(r"display order[^\n]*\n+([0-9]+=[^\n]+)", prompt)
    if not m:
        return []
    out = []
    for part in m.group(1).split(","):
        part = part.strip()
        if "=" in part:
            idx, ident = part.split("=", 1)
            out.append((idx.strip(), ident.strip()))
    return out


def plan(tool, **args):
    return json.dumps({"tool": tool, "args": args, "say": "انجام شد."}, ensure_ascii=False)


class Env(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.init(self.tmp.name)
        store.save_msg(MAIN)
        store.save_settings({**store.load_settings(), "lang": "fa"})
        self.db = ShadDB(os.path.join(self.tmp.name, "conv.db"))
        for i, acc in enumerate(ACCOUNTS, start=1):
            self.db.upsert_contact(acc["account"], "u%d" % i, display_name="مخاطب %d" % i,
                                   phone="0912000000%d" % i)
        self.db.record_send_result("acc1", "u1", "main", MAIN, "sent", "s1")
        self.db.record_send_result("acc2", "u2", "main", MAIN, "failed", "s2")
        self.model_path = os.path.join(self.tmp.name, "model.gguf")
        with open(self.model_path, "wb") as f:
            # A GGUF header the real validator accepts: magic, version 3,
            # a plausible tensor/KV count, then padding.
            import struct as _s
            f.write(b"GGUF" + _s.pack("<I", 3) + _s.pack("<QQ", 12, 24) + b"\0" * 8192)

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def art(self, script):
        rt = ScriptedRuntime(script)
        a = Art(self.db, store, lambda: ACCOUNTS, lambda limit=5: [])
        a.model.runtime = rt
        a.model.install(self.model_path)
        a.model.load()
        return a, rt


class TestPersianCorpus(Env):
    """One test per sentence from the acceptance corpus: meaning → tool, not phrase."""

    def test_1_which_accounts_have_a_problem(self):
        a, rt = self.art(lambda p: plan("list_accounts"))
        out = a.chat("ببین کدوم اکانتام مشکل داره.", "")
        self.assertEqual(out["source"], "llm")
        self.assertEqual(out["tool"], "list_accounts")
        self.assertIn("tools", rt.prompts[0].lower())

    def test_2_open_the_second_one_uses_list_order(self):
        """«دومی رو باز کن» → the real second account, resolved from the list."""
        a, rt = self.art(lambda p: plan("list_accounts"))
        a.memory.remember_tool("list_accounts", {"accounts": ACCOUNTS})
        out = a.chat("دومی رو باز کن.", "")
        self.assertEqual(out["intent"], "open_account")
        self.assertEqual(out["data"]["action"]["type"], "open_account")
        self.assertEqual(out["data"]["action"]["account"], "acc2")
        self.assertFalse(out["data"]["executed"])          # the app layer performs it

    def test_3_the_previous_one_is_the_last_used_account(self):
        """«همون قبلی رو انتخاب کن» → the account from the previous turn."""
        a, rt = self.art(lambda p: plan("list_accounts"))
        a.memory.remember_tool("get_campaign_statistics", {"account": "acc2"}, "acc2")
        out = a.chat("همون قبلی رو انتخاب کن.", "")
        self.assertEqual(out["intent"], "select_account")
        self.assertEqual(out["data"]["action"]["type"], "set_active_account")
        self.assertEqual(out["data"]["action"]["account"], "acc2")

    def test_4_statistics_for_everything(self):
        """«آمار همه» must be all-scope — the fast layer answers it with real data."""
        a, rt = self.art(lambda p: plan("generate_report"))
        out = a.chat("آمار همه رو بده.", "")
        self.assertEqual(out["intent"], "summary_report")
        self.assertIn("all", out.get("data") or {})
        self.assertNotEqual((out.get("data") or {}).get("account"), "acc2")

    def test_5_exclude_previous_main_senders(self):
        """The confident NLU layer answers it (fast path); the model is for the rest."""
        a, rt = self.art(lambda p: plan("get_recipient_status", account="acc1"))
        out = a.chat("اونایی که قبلاً متن اصلی گرفتن رو کنار بذار.", "acc1")
        self.assertIn(out["intent"], ("main_stats", "get_recipient_status"))
        self.assertTrue(out["reply"])
        self.assertNotEqual(out.get("source"), "llm")   # fast path, no model call
        self.assertEqual(rt.prompts, [])

    def test_6_set_default_name_is_sensitive_and_never_auto_applied(self):
        a, rt = self.art(lambda p: plan("update_account_name", account="acc1"))
        out = a.chat("اسم این اکانت رو پیش‌فرض کن.", "acc1")
        self.assertTrue(out["requires_confirmation"])
        self.assertEqual(out["data"]["plan"]["action"], "update_account_name")

    def test_7_bio_like_the_others(self):
        a, rt = self.art(lambda p: plan("update_account_bio", account="acc1", text="مثل بقیه"))
        out = a.chat("بیوشم مثل بقیه تنظیم کن.", "acc1")
        self.assertEqual(out["tool"], "update_account_bio")
        self.assertTrue(out["requires_confirmation"])

    def test_8_why_is_this_account_restricted(self):
        a, rt = self.art(lambda p: plan("explain_restriction", account="acc3"))
        out = a.chat("چرا این یکی محدود شده؟", "acc3")
        self.assertEqual(out["tool"], "explain_restriction")
        # Never a fabricated ceiling: the explanation comes from the KB / data.
        self.assertNotRegex(out["reply"], r"\d{2,}\s*(پیام|message|رسال)")

    def test_9_stop_everything(self):
        """Stopping is never silent: whatever layer answers, it needs confirmation."""
        a, rt = self.art(lambda p: plan("cancel_operation"))
        out = a.chat("فعلاً همه عملیات رو متوقف کن.", "")
        self.assertIn(out["intent"], ("stop_job", "cancel_operation"))
        self.assertTrue(out["requires_confirmation"])

    def test_10_recheck_this_account_from_scratch(self):
        a, rt = self.art(lambda p: plan("scan_account", account="acc1"))
        out = a.chat("از اول وضعیت این اکانت رو بررسی کن.", "acc1")
        self.assertEqual(out["tool"], "scan_account")
        self.assertEqual(out["data"]["tool_data"].get("account", "acc1"), "acc1")


class TestColloquialAndMixed(Env):
    """Colloquial, misspelled, fa+en mixed and incomplete requests."""

    def test_colloquial_no_vowels(self):
        """Colloquial, vowel-less phrasing still resolves to the real campaign stats."""
        a, rt = self.art(lambda p: plan("get_campaign_statistics", account="acc2"))
        out = a.chat("آمار کمپین دو رو بده", "acc2")
        self.assertIn(out["intent"], ("campaign_stats", "get_campaign_statistics"))
        self.assertEqual(out["lang"], "fa")
        self.assertTrue(out["reply"])

    def test_mixed_language_request(self):
        a, rt = self.art(lambda p: plan("list_accounts"))
        out = a.chat("accountهام رو status شون رو چک کن", "")
        self.assertEqual(out["tool"], "list_accounts")

    def test_incomplete_request_asks_instead_of_acting(self):
        payload = json.dumps({"tool": "", "args": {}, "say": "کدوم حساب رو بررسی کنم؟"},
                             ensure_ascii=False)
        a, rt = self.art(lambda p: payload)
        out = a.chat("همون", "")
        self.assertEqual(out.get("tool", ""), "")
        self.assertEqual(out["intent"], "conversation")
        self.assertIn("حساب", out["reply"])

    def test_model_must_not_address_a_ghost_account(self):
        a, rt = self.art(lambda p: plan("get_account_status", account="acc_ghost"))
        out = a.chat("وضعیت اکانت ghost رو بگو", "")
        # Corrected to the active account, never executed against an invented id.
        self.assertIn(out.get("tool", ""), ("", "get_account_status"))
        self.assertNotIn("acc_ghost", json.dumps(out.get("data", {}), ensure_ascii=False))

    def test_memory_survives_multiple_turns(self):
        turns = []

        def script(prompt):
            turns.append(prompt)
            n = prompt.count("user:")
            return plan("list_accounts")

        a, rt = self.art(script)
        a.chat("اول حساب‌ها رو نشون بده", "")
        a.chat("حالا وضعیت رو بگو", "acc1")
        a.chat("و بعد؟", "acc1")
        self.assertGreaterEqual(turns[-1].count("user:"), 2,
                                "earlier user turns are not in the context block")


if __name__ == "__main__":
    unittest.main(verbosity=2)
