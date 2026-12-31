"""No AI surface may remain in the app (executive order §1).

The delivery engine, accounts, contacts, campaigns and the stored data must stay
untouched; only the chat/model/AI surfaces are gone. These checks read the Dart
sources, so a re-introduced chat page or model screen fails the build.
"""
import glob
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FORBIDDEN_IDENTIFIERS = (
    "ArtChatPage", "ArtClient", "ArtMemoryPage", "AIModelPage",
    "ArtSettingsPage(onOpenAi", "class ArtWelcome",
)
FORBIDDEN_BRIDGE = (
    "'ai_chat'", "'ai_confirm'", "'ai_tools'", "'engine_chat'", "'engine_status'",
    "'art_dashboard'", "'art_suggestions'", "'ai_memory_get'", "'ai_memory_set'",
    "'ai_memory_clear'", "'llm_", "'model_",
)


def dart_sources():
    out = {}
    for path in glob.glob(os.path.join(ROOT, "lib", "**", "*.dart"), recursive=True):
        with open(path, encoding="utf-8") as f:
            out[os.path.relpath(path, ROOT)] = f.read()
    return out


class TestNoAiSurface(unittest.TestCase):
    def test_the_ai_folder_is_gone(self):
        self.assertFalse(os.path.isdir(os.path.join(ROOT, "lib", "ai")))
        self.assertEqual(glob.glob(os.path.join(ROOT, "lib", "ai", "*.dart")), [])

    def test_no_dart_file_imports_an_ai_module(self):
        bad = []
        for name, src in dart_sources().items():
            if "../ai/" in src or "ai_chat_page" in src or "art_client" in src:
                bad.append(name)
        self.assertEqual(bad, [])

    def test_no_ai_identifiers_remain(self):
        bad = []
        for name, src in dart_sources().items():
            for token in FORBIDDEN_IDENTIFIERS:
                if token in src:
                    bad.append("%s: %s" % (name, token))
        self.assertEqual(bad, [])

    def test_no_bridge_call_reaches_an_ai_endpoint(self):
        bad = []
        for name, src in dart_sources().items():
            for token in FORBIDDEN_BRIDGE:
                if "Bridge.map(%s" % token in src or "Bridge.call(%s" % token in src:
                    bad.append("%s: %s" % (name, token))
        self.assertEqual(bad, [])

    def test_the_status_button_is_wired_in_both_screens(self):
        src = dart_sources()
        manage = src.get(os.path.join("lib", "pages", "text_manage.dart"), "")
        messaging = src.get(os.path.join("lib", "pages", "messaging.dart"), "")
        self.assertIn("'status_refresh'", manage)
        self.assertIn("'status_refresh'", messaging)
        self.assertIn("tm_status_btn", manage)

    def test_the_engine_and_data_layers_are_still_present(self):
        # Removing the AI surface must not remove the real work.
        for rel in ("python/xart/delivery.py", "python/xart/db.py", "python/xart/check.py",
                    "lib/pages/messaging.dart", "lib/pages/accounts.dart",
                    "lib/pages/contacts.dart", "lib/pages/text_manage.dart"):
            self.assertTrue(os.path.exists(os.path.join(ROOT, rel)), rel)
        with open(os.path.join(ROOT, "python", "xart", "delivery.py"), encoding="utf-8") as f:
            code = f.read()
        self.assertIn("def queue(", code)
        self.assertIn("def claim(", code)
        self.assertIn("def status_report(", code)


if __name__ == "__main__":
    unittest.main(verbosity=2)


class TestBridgeRefusesAi(unittest.TestCase):
    """Even a stray channel call cannot reach the old AI endpoints."""

    def test_ai_methods_are_refused_and_delivery_still_works(self):
        import json
        import tempfile
        sys.path.insert(0, os.path.join(ROOT, "python"))
        from xart import bridge as br
        from xart import store
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store.init(tmp.name)
        br._state["data"] = tmp.name
        br._state["db"] = None
        try:
            for method in ("ai_chat", "art_dashboard", "engine_status", "llm_load", "model_info"):
                out = json.loads(br.call(method))
                self.assertFalse(out["ok"], method)
                self.assertEqual(out["code"], "AI_REMOVED", method)
            ok = json.loads(br.call("delivery_list"))
            self.assertTrue(ok["ok"])
        finally:
            try:
                br._get_db().close()
            except Exception:
                pass
            br._state["db"] = None
            br._state["data"] = None
