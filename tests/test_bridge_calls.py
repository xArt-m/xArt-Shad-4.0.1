"""Every Dart bridge call must resolve to a real Python handler.

The screen code talks to the core only through `Bridge.map('name')`; the core
dispatches to `m_name` in `python/xart/bridge.py`. A typo would fail at runtime on
a device, so the link is checked here instead. Native-only channels are listed
explicitly.
"""
import glob
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NATIVE_ONLY = {"file_pick"}


def dart_calls():
    src = ""
    for path in glob.glob(os.path.join(ROOT, "lib", "**", "*.dart"), recursive=True):
        with open(path, encoding="utf-8") as f:
            src += f.read()
    return sorted(set(re.findall(r"Bridge\.(?:map|call)\('([a-z0-9_]+)'", src)))


class TestBridgeCalls(unittest.TestCase):
    def test_every_call_has_a_python_handler(self):
        with open(os.path.join(ROOT, "python", "xart", "bridge.py"), encoding="utf-8") as f:
            code = f.read()
        missing = [c for c in dart_calls()
                   if c not in NATIVE_ONLY and ("def m_%s(" % c) not in code]
        self.assertEqual(missing, [], "Dart calls with no Python handler")

    def test_the_text_management_calls_are_wired(self):
        calls = set(dart_calls())
        for name in ("texts_overview", "texts_versions", "text_save", "text_activate"):
            self.assertIn(name, calls)
        sys.path.insert(0, os.path.join(ROOT, "python"))
        from xart import bridge
        for name in ("texts_overview", "texts_versions", "text_save", "text_activate", "texts_edits"):
            self.assertTrue(callable(getattr(bridge, "m_" + name, None)), name)


if __name__ == "__main__":
    unittest.main(verbosity=2)
