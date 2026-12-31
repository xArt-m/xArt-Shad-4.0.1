"""Stage D tests: the neural layer, model management and the fallback contract.

The GGUF file itself is provisioned in CI (see .github/workflows/android.yml);
these tests exercise every code path that surrounds it with a deterministic
stand-in runtime, so a broken prompt/validator/fallback is caught without a
device. What is *not* proven here is GPU/CPU inference on a phone, and the
report says so.
"""
import json
import os
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, "python")
from xart import store
from xart.ai import Art
from xart.db import ShadDB
from xart.llm import CANDIDATES, ModelError, ModelManager, gguf_meta
from xart.llm_brain import MotherBrain, chatml, extract_json, PlanError

MAIN = "متن اصلی کمپین"


def write_fake_gguf(path, size_kb=8):
    """A file whose header passes the real GGUF validator (magic, v3, counters)."""
    with open(path, "wb") as f:
        f.write(b"GGUF")
        f.write(struct.pack("<I", 3))
        f.write(struct.pack("<QQ", 12, 24))
        f.write(b"\0" * (size_kb * 1024))


class FakeRuntime:
    """Stands in for the llama.cpp JNI library."""

    def __init__(self, available=True, reply="", ok=True):
        self._available = available
        self.reply = reply
        self._ok = ok
        self.loaded = None
        self.calls = []

    def available(self):
        return self._available

    def error(self):
        return "" if self._available else "library_not_loaded"

    def load(self, path, n_ctx=2048, n_threads=4, n_gpu_layers=0):
        if not self._available:
            return {"ok": False, "error": "library_not_loaded"}
        self.loaded = {"path": path, "ctx": n_ctx, "threads": n_threads}
        return {"ok": True, "n_ctx": n_ctx, "n_threads": n_threads, "load_ms": 412,
                "rss_kb": 389120, "n_params": 494032768, "model_size": os.path.getsize(path)}

    def generate(self, prompt, max_tokens=192, temp=0.7, top_p=0.95, stops=()):
        self.calls.append({"prompt": prompt, "max_tokens": max_tokens, "temp": temp})
        if not self._available:
            return {"ok": False, "error": "library_not_loaded"}
        text = self.reply(prompt) if callable(self.reply) else self.reply
        return {"ok": self._ok, "text": text, "tokens_prompt": 120, "tokens_out": 18,
                "prefill_ms": 210.0, "gen_ms": 640.0, "tok_per_s": 28.1, "eog": True,
                "rss_kb": 402000}

    def unload(self):
        self.loaded = None

    def info(self):
        return {"ok": True, "loaded": bool(self.loaded), "n_ctx": 2048}


class Env(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.init(self.tmp.name)
        store.save_msg(MAIN)
        store.save_settings({**store.load_settings(), "lang": "fa"})
        self.db = ShadDB(os.path.join(self.tmp.name, "llm.db"))
        self.db.upsert_contact("acc1", "u1", display_name="A", phone="09120000001")
        self.db.upsert_contact("acc1", "u2", display_name="B", phone="09120000002")
        self.db.record_send_result("acc1", "u1", "main", MAIN, "sent", "s1")
        self.model_path = os.path.join(self.tmp.name, "fake.gguf")
        write_fake_gguf(self.model_path)

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def art(self, runtime, install=True):
        art = Art(self.db, store, lambda: [{"account": "acc1", "connected": True}],
                  lambda limit=5: [])
        art.model.runtime = runtime
        if install:
            art.model.install(self.model_path)
        return art


class TestPromptAndParsing(unittest.TestCase):
    def test_chatml_shape(self):
        p = chatml([{"role": "system", "content": "S"}, {"role": "user", "content": "U"}])
        self.assertTrue(p.startswith("<|im_start|>system\nS<|im_end|>"))
        self.assertTrue(p.endswith("<|im_start|>assistant\n"))

    def test_extract_plain_json(self):
        self.assertEqual(extract_json('{"tool":"x","args":{}}')["tool"], "x")

    def test_extract_from_fence_and_prose(self):
        raw = 'Sure:\n```json\n{"tool": "list_accounts", "args": {}}\n```\n'
        self.assertEqual(extract_json(raw)["tool"], "list_accounts")

    def test_extract_tolerates_trailing_comma(self):
        self.assertEqual(extract_json('{"tool":"x", "args":{},}')["tool"], "x")

    def test_no_json_raises(self):
        with self.assertRaises(PlanError):
            extract_json("I cannot help with that")

    def test_unbalanced_raises(self):
        with self.assertRaises(PlanError):
            extract_json('{"tool": "x"')

    def test_nested_object_is_kept_whole(self):
        raw = '{"tool":"generate_report","args":{"account":"acc1","days":3},"say":"ok"}'
        out = extract_json(raw)
        self.assertEqual(out["args"]["days"], 3)


class TestMotherBrainPlanning(Env):
    def brain(self, reply):
        art = self.art(FakeRuntime(reply=reply))
        return art, art.mother

    def test_hallucinated_tool_is_rejected_not_executed(self):
        art, brain = self.brain(json.dumps({"tool": "delete_everything", "args": {},
                                            "say": "sure"}))
        art.model.load()
        plan = brain.plan("پاک کن همه چیز رو", "acc1")
        self.assertEqual(plan["tool"], "")
        self.assertEqual(plan["rejected_tool"], "delete_everything")
        out = brain.handle("پاک کن همه چیز رو", "acc1")
        self.assertEqual(out["intent"], "conversation")

    def test_invalid_json_returns_no_plan(self):
        art, brain = self.brain("I think you should check the accounts.")
        art.model.load()
        self.assertIsNone(brain.plan("حساب‌ها رو بررسی کن", "acc1"))
        self.assertIsNone(brain.handle("حساب‌ها رو بررسی کن", "acc1"))

    def test_real_tool_call_is_executed_and_grounded(self):
        payload = json.dumps({"tool": "get_account_status", "args": {"account": "acc1"},
                              "say": "بررسی می‌کنم"})
        art, brain = self.brain(lambda prompt: payload if "Result JSON" not in prompt
                                else "حساب acc1 متصل است و ۱ پیام اصلی ارسال شده.")
        art.model.load()
        out = brain.handle("وضعیت حساب رو بگو", "acc1")
        self.assertEqual(out["tool"], "get_account_status")
        self.assertIn("acc1", out["reply"])
        self.assertEqual(out["data"]["main_sent"], 1)

    def test_sensitive_tool_requires_confirmation(self):
        payload = json.dumps({"tool": "update_account_name",
                              "args": {"account": "acc1", "text": "X"}, "say": "آماده‌ام"})
        art, brain = self.brain(payload)
        art.model.load()
        out = brain.handle("اسم اکانت رو بذار X", "acc1")
        self.assertTrue(out["requires_confirmation"])
        self.assertEqual(out["data"]["plan"]["type"], "set_account_name")

    def test_phrase_uses_real_numbers_only(self):
        payload = json.dumps({"tool": "get_campaign_statistics", "args": {"account": "acc1"},
                              "say": ""})
        art, brain = self.brain(lambda prompt: payload if "Result JSON" not in prompt
                                else "در حساب acc1، ۱ پیام اصلی ارسال شده و ۰ ناموفق.")
        art.model.load()
        out = brain.handle("آمار کمپین", "acc1")
        self.assertEqual(out["tool"], "get_campaign_statistics")
        self.assertTrue(out["grounded_reply"])
        self.assertIn("ارسال", out["reply"])


class TestArtIntegration(Env):
    def test_model_absent_keeps_deterministic_answer(self):
        art = self.art(FakeRuntime(available=False), install=False)
        out = art.chat("چندتا مخاطب نامشخص داریم", "acc1")
        self.assertIn(out["intent"], ("unknown_count", "campaign_stats", "main_stats"))
        self.assertFalse(art.mother.available())

    def test_llm_takes_over_only_when_nlu_is_unsure(self):
        payload = json.dumps({"tool": "list_accounts", "args": {}, "say": ""})
        art = self.art(FakeRuntime(reply=payload))
        art.model.load()
        # confident NLU request → fast path, no model call
        art.mother.last_trace.clear()
        out = art.chat("وضعیت ارسال ها چطوره", "acc1")
        self.assertNotEqual(out.get("source"), "llm")
        self.assertEqual(art.mother.last_trace, [])
        # free-form sentence the router cannot map → model plans
        out2 = art.chat("یه نگاهی بنداز ببین اوضاع چطوره رفیق", "acc1")
        self.assertEqual(out2.get("source"), "llm")
        self.assertEqual(out2["tool"], "list_accounts")

    def test_llm_payload_is_shaped_for_flutter(self):
        payload = json.dumps({"tool": "get_account_status", "args": {"account": "acc1"},
                              "say": "انجام شد"})
        art = self.art(FakeRuntime(reply=payload))
        art.model.load()
        out = art.chat("این حساب چه خبره داداش", "acc1")
        for key in ("reply", "intent", "confidence", "lang", "reports", "confirm_token",
                    "steps", "tool", "engine"):
            self.assertIn(key, out)
        self.assertEqual(out["engine"], "local_llm")
        self.assertTrue(out["reports"])

    def test_generation_failure_falls_back_without_crash(self):
        art = self.art(FakeRuntime(ok=False, reply=""))
        art.model.load()
        out = art.chat("یه چیزی بگو", "acc1")
        self.assertTrue(out["reply"])


class TestModelManager(Env):
    def test_status_without_model_is_honest(self):
        mm = ModelManager(store, runtime=FakeRuntime(available=False))
        st = mm.status()
        self.assertFalse(st["present"])
        self.assertFalse(st["active"])
        self.assertEqual(st["reason"], "no_model_file")
        self.assertFalse(st["runtime"]["available"])

    def test_install_rejects_non_gguf(self):
        bad = os.path.join(self.tmp.name, "bad.gguf")
        with open(bad, "wb") as f:
            f.write(b"NOPE" + b"0" * 100)
        mm = ModelManager(store, runtime=FakeRuntime())
        with self.assertRaises(ModelError):
            mm.install(bad)

    def test_install_verifies_sha256(self):
        mm = ModelManager(store, runtime=FakeRuntime())
        with self.assertRaises(ModelError):
            mm.install(self.model_path, expected_sha256="deadbeef")

    def test_install_records_and_persists(self):
        mm = ModelManager(store, runtime=FakeRuntime())
        rep = mm.install(self.model_path)
        self.assertTrue(rep["sha256"])
        st = mm.status()
        self.assertTrue(st["present"])
        self.assertTrue(st["files"][0]["verified"])
        again = ModelManager(store, runtime=FakeRuntime()).status()
        self.assertEqual(again["files"][0]["sha256"], rep["sha256"])
        self.assertEqual(again["files"][0]["gguf"]["version"], 3)

    def test_load_requires_runtime(self):
        mm = ModelManager(store, runtime=FakeRuntime(available=False))
        mm.install(self.model_path)
        self.assertFalse(mm.load()["ok"])
        self.assertFalse(mm.active())

    def test_load_then_generate_measures(self):
        rt = FakeRuntime(reply='{"tool":"","args":{},"say":"سلام"}')
        mm = ModelManager(store, runtime=rt)
        mm.install(self.model_path)
        rep = mm.load(n_ctx=1024, n_threads=2)
        self.assertTrue(rep["ok"])
        self.assertTrue(mm.active())
        out = mm.generate("prompt", max_tokens=32)
        self.assertTrue(out["ok"])
        self.assertIn("wall_ms", out)
        self.assertEqual(mm.budget()["ctx"], 1024)
        st = mm.status()
        self.assertEqual(st["loaded"]["ctx"], 1024)
        self.assertEqual(st["reason"], "ready")

    def test_remove_clears_files_and_registry(self):
        mm = ModelManager(store, runtime=FakeRuntime())
        mm.install(self.model_path)
        name = mm.status()["files"][0]["file"]
        mm.remove(name)
        self.assertEqual(mm.status()["files"], [])
        self.assertFalse(mm.status()["present"])

    def test_candidate_table_matches_dataset_expectations(self):
        self.assertEqual(CANDIDATES[0]["quant"], "Q4_K_M")
        self.assertIn("fa", CANDIDATES[0]["langs"])
        self.assertEqual(CANDIDATES[0]["license"], "Apache-2.0")

    def test_status_does_not_claim_active_until_loaded(self):
        mm = ModelManager(store, runtime=FakeRuntime())
        mm.install(self.model_path)
        st = mm.status()
        self.assertTrue(st["present"])
        self.assertFalse(st["active"])
        self.assertIsNone(st["loaded"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
