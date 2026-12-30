"""Stage E — memory exposed to the app (bridge contract).

The memory layers are only real if the app can read and manage them. These
checks call the same `m_memory_*` functions the Flutter bridge dispatches to.
"""
import sys
import tempfile
import unittest

sys.path.insert(0, "python")
from xart import store, bridge


class TestMemoryBridge(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.init(self.tmp.name)
        bridge._memory = None          # fresh singleton per test

    def tearDown(self):
        bridge._memory = None
        self.tmp.cleanup()

    def test_methods_are_dispatched(self):
        names = [n for n in dir(bridge) if n.startswith("m_memory")]
        for need in ("m_memory_view", "m_memory_stats", "m_memory_remember",
                     "m_memory_delete", "m_memory_clear", "m_memory_correction"):
            self.assertIn(need, names)

    def test_remember_and_view(self):
        r = bridge.m_memory_remember({"layer": "preference", "key": "tone", "value": "formal"})
        self.assertTrue(r["stored"])
        view = bridge.m_memory_view({})
        self.assertEqual(view["layers"]["preference"][0]["value"], "formal")

    def test_secret_is_refused_not_stored(self):
        r = bridge.m_memory_remember({"layer": "preference", "key": "pw",
                                      "value": "password: hunter2"})
        self.assertFalse(r["stored"])
        self.assertEqual(r["code"], "secret_rejected")
        self.assertEqual(bridge.m_memory_stats({})["entries"], 0)

    def test_delete_single_entry(self):
        bridge.m_memory_remember({"layer": "error", "key": "E1", "value": "x"})
        self.assertTrue(bridge.m_memory_delete({"layer": "error", "key": "E1"})["deleted"])
        self.assertEqual(bridge.m_memory_stats({})["entries"], 0)

    def test_clear_everything(self):
        bridge.m_memory_remember({"layer": "app", "key": "page", "value": "4"})
        bridge.m_memory_clear({})
        self.assertEqual(bridge.m_memory_stats({})["entries"], 0)

    def test_correction_wins(self):
        bridge.m_memory_remember({"layer": "preference", "key": "len", "value": "long"})
        bridge.m_memory_correction({"wrong": "long", "right": "short", "layer": "preference",
                                    "key": "len"})
        entry = bridge.m_memory_view({})["layers"]["preference"][0]
        self.assertEqual(entry["value"], "short")
        self.assertEqual(entry["confidence"], "definite")

    def test_missing_key_is_an_honest_error(self):
        with self.assertRaises(ValueError):
            bridge.m_memory_remember({"layer": "preference", "value": "x"})
        with self.assertRaises(ValueError):
            bridge.m_memory_delete({})


if __name__ == "__main__":
    unittest.main(verbosity=2)
