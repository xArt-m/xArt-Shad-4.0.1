"""Files reach Art only when the user picked them (§8), and are validated.

These call the same bridge method the chat uses after the system picker returns
a path. Nothing here walks the phone.
"""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, "python")

from xart import bridge, store   # noqa: E402


class TestFileImport(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.init(self.tmp.name)
        bridge._state["data"] = self.tmp.name
        bridge._state["db"] = None

    def tearDown(self):
        try:
            bridge._get_db().close()
        except Exception:
            pass
        bridge._state["db"] = None
        bridge._state["data"] = None
        self.tmp.cleanup()

    def _write(self, name, data, binary=False):
        p = os.path.join(self.tmp.name, name)
        mode = "wb" if binary else "w"
        with open(p, mode) as f:
            f.write(data)
        return p

    def test_text_file_is_read(self):
        p = self._write("a.txt", "سلام " * 30)
        r = bridge.m_file_import({"path": p})
        self.assertEqual(r["kind"], "text")
        self.assertGreater(r["chars"], 50)
        self.assertIn("سلام", r["preview"])

    def test_json_and_csv_are_accepted(self):
        j = self._write("a.json", '{"a": 1}')
        c = self._write("a.csv", "name,phone\nx,1\n")
        self.assertEqual(bridge.m_file_import({"path": j})["kind"], "text")
        self.assertEqual(bridge.m_file_import({"path": c})["kind"], "text")

    def test_unsupported_type_is_refused(self):
        p = self._write("a.bin", "x")
        with self.assertRaises(ValueError):
            bridge.m_file_import({"path": p})

    def test_missing_path_is_refused(self):
        with self.assertRaises(ValueError):
            bridge.m_file_import({"path": os.path.join(self.tmp.name, "nope.txt")})

    def test_empty_file_is_refused(self):
        p = self._write("empty.txt", "")
        with self.assertRaises(ValueError):
            bridge.m_file_import({"path": p})

    def test_fake_gguf_is_refused_by_magic(self):
        p = self._write("bad.gguf", b"NOPE" + b"0" * (2 * 1024 * 1024), binary=True)
        with self.assertRaises(ValueError) as ctx:
            bridge.m_file_import({"path": p})
        self.assertIn("GGUF", str(ctx.exception))

    def test_tiny_gguf_is_refused_by_size(self):
        p = self._write("tiny.gguf", b"GGUF" + b"0" * 1000, binary=True)
        with self.assertRaises(ValueError):
            bridge.m_file_import({"path": p})

    def test_text_is_stored_as_context(self):
        p = self._write("ctx.txt", "این متن باید در حافظه بماند")
        bridge.m_file_import({"path": p})
        d = bridge.m_file_context({})
        names = [f["name"] for f in d["files"]]
        self.assertIn("ctx.txt", names)
        one = bridge.m_file_context({"name": "ctx.txt"})
        self.assertIn("حافظه", one["file"]["text"])

    def test_file_pick_method_is_declared(self):
        src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "android_overlay", "kotlin", "MainActivity.kt"), encoding="utf-8").read()
        self.assertIn('"file_pick"', src)
        self.assertIn("ACTION_OPEN_DOCUMENT", src)


if __name__ == "__main__":
    unittest.main(verbosity=2)
