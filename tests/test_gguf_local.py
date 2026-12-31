"""GGUF handling for a file the user picked (mandate §19).

A picked model is only installed when the header proves it is a complete GGUF:
magic, version, tensor/KV counters. A truncated transfer, a renamed file, an
unsupported version or a file the app cannot read must be refused with a reason —
never installed and never loaded.
"""
import os
import stat
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, "python")
from xart import store
from xart.llm import ModelError, ModelManager, gguf_meta, available_mem_bytes

MAGIC = b"GGUF"


def header(version=3, tensors=12, kv=24, extra=b"\x00" * 64):
    return MAGIC + struct.pack("<I", version) + struct.pack("<QQ", tensors, kv) + extra


class FakeRuntime:
    """A runtime that reports success; no native library needed here."""

    def __init__(self, ok=True):
        self.ok = ok
        self.loaded = None

    def available(self):
        return self.ok

    def error(self):
        return "" if self.ok else "no library"

    def load(self, path, ctx, threads, gpu_layers=0):
        if not self.ok:
            return {"ok": False, "error": "runtime_unavailable"}
        self.loaded = path
        return {"ok": True, "file": os.path.basename(path), "rss_kb": 1024}

    def unload(self):
        self.loaded = None
        return {"ok": True}

    def generate(self, *a, **kw):
        return {"ok": True, "text": "x", "tokens_out": 1}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.init(self.tmp.name)
        self.dir = os.path.join(self.tmp.name, "picked")
        os.makedirs(self.dir, exist_ok=True)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name, data):
        path = os.path.join(self.dir, name)
        with open(path, "wb") as f:
            f.write(data)
        return path


class TestHeader(Base):
    def test_a_complete_header_is_valid(self):
        meta = gguf_meta(self.write("a.gguf", header()))
        self.assertTrue(meta["valid"])
        self.assertEqual(meta["version"], 3)
        self.assertEqual(meta["tensor_count"], 12)
        self.assertEqual(meta["kv_count"], 24)

    def test_a_file_that_stops_after_the_magic_is_truncated(self):
        meta = gguf_meta(self.write("b.gguf", MAGIC))
        self.assertFalse(meta["valid"])
        self.assertEqual(meta["reason"], "truncated_header")

    def test_a_file_that_stops_before_the_counters_is_truncated(self):
        meta = gguf_meta(self.write("c.gguf", MAGIC + struct.pack("<I", 3)))
        self.assertFalse(meta["valid"])
        self.assertEqual(meta["reason"], "truncated_header")

    def test_a_renamed_file_is_not_a_model(self):
        meta = gguf_meta(self.write("d.gguf", b"NOPE" + b"\x00" * 64))
        self.assertFalse(meta["valid"])
        self.assertEqual(meta["reason"], "not_gguf")

    def test_an_unsupported_version_is_refused(self):
        meta = gguf_meta(self.write("e.gguf", header(version=1)))
        self.assertFalse(meta["valid"])
        self.assertEqual(meta["reason"], "unsupported_version")

    def test_a_nonsense_tensor_count_is_refused(self):
        meta = gguf_meta(self.write("f.gguf", header(tensors=0)))
        self.assertFalse(meta["valid"])
        self.assertEqual(meta["reason"], "bad_tensor_count")

    def test_an_empty_file_is_refused(self):
        meta = gguf_meta(self.write("g.gguf", b""))
        self.assertFalse(meta["valid"])
        self.assertEqual(meta["reason"], "empty")

    def test_a_missing_file_says_so(self):
        self.assertEqual(gguf_meta(os.path.join(self.dir, "nope.gguf"))["reason"], "missing")

    @unittest.skipIf(os.geteuid() == 0, "root can read chmod 000 files")
    def test_a_file_without_permission_is_reported_not_crashed(self):
        path = self.write("h.gguf", header())
        os.chmod(path, 0)
        try:
            meta = gguf_meta(path)
        finally:
            os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
        self.assertFalse(meta["valid"])
        self.assertEqual(meta["reason"], "permission_denied")


class TestInstall(Base):
    def setUp(self):
        super().setUp()
        self.mgr = ModelManager(store, runtime=FakeRuntime())

    def test_a_valid_file_is_installed_with_its_hash(self):
        path = self.write("model.gguf", header())
        rep = self.mgr.install(path)
        self.assertEqual(rep["installed"], "model.gguf")
        self.assertEqual(len(rep["sha256"]), 64)
        self.assertTrue(any(f["file"] == "model.gguf" for f in self.mgr.installed()))

    def test_a_truncated_file_never_becomes_a_model(self):
        path = self.write("half.gguf", MAGIC + struct.pack("<I", 3))
        with self.assertRaises(ModelError) as e:
            self.mgr.install(path)
        self.assertIn("invalid_gguf", str(e.exception))
        self.assertEqual(self.mgr.installed(), [])

    def test_a_wrong_hash_is_refused_and_the_copy_removed(self):
        path = self.write("bad.gguf", header())
        with self.assertRaises(ModelError):
            self.mgr.install(path, expected_sha256="0" * 64)
        self.assertEqual(self.mgr.installed(), [])

    def test_installing_twice_is_idempotent(self):
        path = self.write("dup.gguf", header())
        self.mgr.install(path)
        self.mgr.install(path)
        names = [f["file"] for f in self.mgr.installed()]
        self.assertEqual(names.count("dup.gguf"), 1)

    def test_two_models_can_be_installed(self):
        self.mgr.install(self.write("one.gguf", header()))
        self.mgr.install(self.write("two.gguf", header(tensors=7)))
        names = sorted(f["file"] for f in self.mgr.installed())
        self.assertEqual(names, ["one.gguf", "two.gguf"])

    def test_load_reports_a_missing_runtime_instead_of_pretending(self):
        mgr = ModelManager(store, runtime=FakeRuntime(ok=False))
        mgr.install(self.write("m.gguf", header()))
        out = mgr.load()
        self.assertFalse(out.get("ok", True))
        self.assertFalse(mgr.active())

    def test_a_second_model_unloads_the_first_when_memory_allows(self):
        self.mgr.install(self.write("a.gguf", header()))
        self.mgr.install(self.write("b.gguf", header(tensors=9)))
        self.assertTrue(self.mgr.load("a.gguf").get("ok"))
        self.assertTrue(self.mgr.load("b.gguf").get("ok"))
        self.assertEqual(self.mgr.loaded["file"], "b.gguf")

    def test_available_memory_is_a_number_or_zero(self):
        mem = available_mem_bytes()
        self.assertIsInstance(mem, int)
        self.assertGreaterEqual(mem, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
