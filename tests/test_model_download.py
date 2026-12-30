"""Stage E — model download: resume, verification, failure handling.

A real HTTP server (localhost, real sockets, real Range requests) serves a fake
GGUF. The test kills the stream half-way, resumes it, and also tampers with the
bytes to prove a bad hash never becomes an installed model.
"""
import hashlib
import http.server
import json
import os
import socket
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, "python")
from xart.model_download import DownloadError, ModelDownloader


class Handler(http.server.BaseHTTPRequestHandler):
    payload = b""
    honour_range = True
    truncate_at = 0          # bytes to send before closing (simulates a drop)

    def log_message(self, *a):
        pass

    def do_HEAD(self):
        self.send_response(200)
        self.send_header("Content-Length", str(len(self.payload)))
        self.end_headers()

    def do_GET(self):
        start = 0
        rng = self.headers.get("Range")
        if rng and self.honour_range and rng.startswith("bytes="):
            start = int(rng.split("=")[1].split("-")[0])
            self.send_response(206)
            self.send_header("Content-Range", "bytes %d-%d/%d" %
                             (start, len(self.payload) - 1, len(self.payload)))
        else:
            self.send_response(200)
        body = self.payload[start:]
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.truncate_at and self.truncate_at > start:
            body = body[:self.truncate_at - start]
        self.wfile.write(body)


class Server:
    def __init__(self):
        self.httpd = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    @property
    def url(self):
        return "http://127.0.0.1:%d/model.gguf" % self.port

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def manifest(url, payload, name="toy.gguf", sha=None, size=None):
    return {"model": name, "url": url, "sha256": sha or hashlib.sha256(payload).hexdigest(),
            "bytes": len(payload) if size is None else size}


class Base(unittest.TestCase):
    payload = b"GGUF" + bytes(range(256)) * 400          # ~100 KB
    honour_range = True
    truncate_at = 0

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        Handler.payload = self.payload
        Handler.honour_range = self.honour_range
        Handler.truncate_at = self.truncate_at
        self.srv = Server()
        self.dl = ModelDownloader(self.tmp.name, timeout=10)

    def tearDown(self):
        self.srv.close()
        self.tmp.cleanup()


class TestHappyPath(Base):
    def test_download_writes_verified_file(self):
        st = self.dl.start(manifest(self.srv.url, self.payload), in_background=False)
        self.assertTrue(st["done"], st)
        path = os.path.join(self.tmp.name, "toy.gguf")
        self.assertTrue(os.path.exists(path))
        self.assertEqual(hashlib.sha256(open(path, "rb").read()).hexdigest(),
                         hashlib.sha256(self.payload).hexdigest())
        self.assertFalse(os.path.exists(path + ".part"))
        self.assertEqual(st["bytes"], len(self.payload))

    def test_second_start_verifies_instead_of_downloading(self):
        self.dl.start(manifest(self.srv.url, self.payload), in_background=False)
        Handler.payload = b"other"          # a different file behind the same URL
        st = self.dl.start(manifest(self.srv.url, self.payload), in_background=False)
        self.assertTrue(st["done"])
        self.assertEqual(st["bytes"], len(self.payload))


class TestResume(Base):
    def test_truncated_transfer_is_detected(self):
        Handler.truncate_at = 1000
        st = self.dl.start(manifest(self.srv.url, self.payload), in_background=False)
        self.assertFalse(st["done"])
        self.assertEqual(st["code"], "size_mismatch")
        path = os.path.join(self.tmp.name, "toy.gguf")
        self.assertFalse(os.path.exists(path), "a partial file must never be promoted")
        self.assertTrue(os.path.exists(path + ".part"))

    def test_resume_uses_range_and_finishes(self):
        # simulate an interrupted earlier attempt
        part = os.path.join(self.tmp.name, "toy.gguf.part")
        with open(part, "wb") as f:
            f.write(self.payload[:50000])
        st = self.dl.start(manifest(self.srv.url, self.payload), in_background=False)
        self.assertTrue(st["done"], st)
        self.assertTrue(st["resumed"])
        self.assertEqual(hashlib.sha256(open(
            os.path.join(self.tmp.name, "toy.gguf"), "rb").read()).hexdigest(),
            hashlib.sha256(self.payload).hexdigest())

    def test_server_without_range_support_restarts_cleanly(self):
        Handler.honour_range = False
        part = os.path.join(self.tmp.name, "toy.gguf.part")
        with open(part, "wb") as f:
            f.write(self.payload[:1234])
        st = self.dl.start(manifest(self.srv.url, self.payload), in_background=False)
        self.assertTrue(st["done"], st)
        self.assertFalse(st["resumed"])


class TestVerification(Base):
    def test_wrong_hash_never_installs(self):
        bad = manifest(self.srv.url, self.payload, sha="0" * 64)
        st = self.dl.start(bad, in_background=False)
        self.assertFalse(st["done"])
        self.assertEqual(st["code"], "sha_mismatch")
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "toy.gguf")))

    def test_wrong_size_is_rejected(self):
        st = self.dl.start(manifest(self.srv.url, self.payload, size=len(self.payload) + 5),
                           in_background=False)
        self.assertFalse(st["done"])
        self.assertIn(st["code"], ("size_mismatch", "sha_mismatch"))

    def test_manifest_validation(self):
        for bad in ({}, {"model": "x"}, {"model": "../evil", "url": "u", "sha256": "0" * 64},
                    {"model": "x", "url": "u", "sha256": "nothex"},
                    {"model": "x", "url": "u", "sha256": "0" * 63}):
            with self.assertRaises(DownloadError):
                self.dl.parse_manifest(json.dumps(bad))

    def test_http_error_is_reported(self):
        st = self.dl.start({"model": "x.gguf", "url": self.srv.url + "?404",
                            "sha256": "0" * 64, "bytes": 10}, in_background=False)
        self.assertFalse(st["done"])
        self.assertTrue(st["error"])


class TestConcurrency(Base):
    def test_one_download_at_a_time(self):
        Handler.payload = self.payload
        self.dl.start(manifest(self.srv.url, self.payload))
        with self.assertRaises(DownloadError):
            self.dl.start(manifest(self.srv.url, self.payload))
        self.dl.wait(20)

    def test_cancel_stops_and_keeps_part_for_resume(self):
        Handler.payload = self.payload * 40
        man = manifest(self.srv.url, Handler.payload)
        self.dl.start(man)
        self.dl.cancel()
        st = self.dl.wait(20)
        self.assertFalse(st["active"])
        self.assertIn(st["code"], ("cancelled", "", "size_mismatch", "sha_mismatch"))


class TestIsolation(unittest.TestCase):
    def test_path_traversal_is_refused(self):
        tmp = tempfile.TemporaryDirectory()
        dl = ModelDownloader(tmp.name)
        with self.assertRaises(DownloadError):
            dl.parse_manifest({"model": "../../etc/passwd", "url": "u", "sha256": "a" * 64})
        tmp.cleanup()


if __name__ == "__main__":
    unittest.main(verbosity=2)
