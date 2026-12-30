"""Resumable, verified model download (stage E, app size).

The base APK ships without weights. When the user installs a model the app
streams the GGUF to ``models/<name>.part``, resuming with an HTTP Range request,
verifies the SHA-256 from the manifest, and only then renames it to the final
name. A truncated or tampered file never becomes a model: ``installed`` stays
empty and the UI shows the exact reason.

Nothing here trusts the server: the size and hash come from the manifest, and a
mismatch is a hard failure (the partial file is kept so the user can retry, but
it is never promoted).
"""
import hashlib
import json
import os
import threading
import time
import urllib.error
import urllib.request

CHUNK = 1024 * 256


class DownloadError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


def sha256_partial(path):
    h = hashlib.sha256()
    if os.path.exists(path):
        with open(path, "rb") as f:
            for block in iter(lambda: f.read(CHUNK), b""):
                h.update(block)
    return h


class ModelDownloader:
    """One download at a time; state is readable from any thread."""

    def __init__(self, models_dir, opener=None, timeout=30):
        self.models_dir = models_dir
        self.opener = opener or urllib.request.urlopen
        self.timeout = timeout
        self._lock = threading.Lock()
        self._thread = None
        self._cancel = threading.Event()
        self.state = {
            "active": False, "name": "", "url": "", "bytes": 0, "expected": 0,
            "sha256": "", "done": False, "error": "", "code": "", "resumed": False,
            "started_at": 0, "finished_at": 0, "speed_bps": 0,
        }

    # ---------------------------------------------------------------- helpers
    def _path(self, name):
        return os.path.join(self.models_dir, name)

    def _set(self, **kw):
        with self._lock:
            self.state.update(kw)

    def status(self):
        with self._lock:
            return dict(self.state)

    # ---------------------------------------------------------------- manifest
    @staticmethod
    def parse_manifest(raw):
        """Manifest = {"model": name, "url": ..., "sha256": ..., "bytes": n}."""
        try:
            data = json.loads(raw) if isinstance(raw, (str, bytes)) else dict(raw)
        except Exception as e:
            raise DownloadError("bad_manifest", "مانيفست مدل خوانده نشد: %s" % e)
        for key in ("model", "url", "sha256"):
            if not str(data.get(key) or "").strip():
                raise DownloadError("bad_manifest", "فیلد %s در مانيفست نیست." % key)
        name = str(data["model"])
        if "/" in name or "\\" in name or name.startswith("."):
            raise DownloadError("bad_manifest", "نام فایل مدل نامعتبر است.")
        sha = str(data["sha256"]).strip().lower()
        if len(sha) != 64 or any(c not in "0123456789abcdef" for c in sha):
            raise DownloadError("bad_manifest", "SHA-256 نامعتبر است.")
        return {"model": name, "url": str(data["url"]), "sha256": sha,
                "bytes": int(data.get("bytes") or 0)}

    # ---------------------------------------------------------------- control
    def start(self, manifest, in_background=True):
        man = self.parse_manifest(manifest)
        with self._lock:
            if self.state["active"]:
                raise DownloadError("busy", "یک دانلود در جریان است.")
            self._cancel.clear()
            self.state.update({"active": True, "name": man["model"], "url": man["url"],
                               "bytes": 0, "expected": man["bytes"], "sha256": man["sha256"],
                               "done": False, "error": "", "code": "", "resumed": False,
                               "started_at": time.time(), "finished_at": 0, "speed_bps": 0})
        os.makedirs(self.models_dir, exist_ok=True)
        if in_background:
            self._thread = threading.Thread(target=self._run, args=(man,),
                                            name="xart-model-dl", daemon=True)
            self._thread.start()
            return self.status()
        self._run(man)
        return self.status()

    def cancel(self):
        self._cancel.set()
        return self.status()

    def wait(self, timeout=120):
        t = self._thread
        if t is not None:
            t.join(timeout)
        return self.status()

    # ---------------------------------------------------------------- transfer
    def _request(self, url, offset):
        req = urllib.request.Request(url, headers={"User-Agent": "xart-shad/5.0.2"})
        if offset:
            req.add_header("Range", "bytes=%d-" % offset)
        return self.opener(req, timeout=self.timeout)

    def _run(self, man):
        final = self._path(man["model"])
        part = final + ".part"
        offset = os.path.getsize(part) if os.path.exists(part) else 0
        if os.path.exists(final) and not os.path.exists(part):
            # Already installed: verify instead of downloading again.
            if sha256_partial(final).hexdigest() == man["sha256"]:
                self._set(active=False, done=True, bytes=os.path.getsize(final),
                          finished_at=time.time(), resumed=False)
                return
            os.remove(final)
        try:
            resp = self._request(man["url"], offset)
            status = getattr(resp, "status", 200) or 200
            if offset and status != 206:
                # Server ignored the Range header: restart cleanly rather than
                # appending two different streams.
                resp.close()
                if os.path.exists(part):
                    os.remove(part)
                offset = 0
                resp = self._request(man["url"], 0)
            total = man["bytes"]
            length = resp.headers.get("Content-Length") if hasattr(resp, "headers") else None
            if not total and length:
                total = offset + int(length)
            self._set(resumed=offset > 0, expected=total)
            written = offset
            t0 = time.time()
            h = sha256_partial(part) if offset else hashlib.sha256()
            mode = "ab" if offset else "wb"
            with open(part, mode) as out:
                while True:
                    if self._cancel.is_set():
                        self._set(active=False, error="cancelled", code="cancelled")
                        return
                    block = resp.read(CHUNK)
                    if not block:
                        break
                    out.write(block)
                    h.update(block)
                    written += len(block)
                    elapsed = max(time.time() - t0, 0.001)
                    self._set(bytes=written, speed_bps=int((written - offset) / elapsed))
            if hasattr(resp, "close"):
                resp.close()
            if total and written != total:
                self._set(active=False, code="size_mismatch",
                          error="حجم فایل کامل نیست (%d از %d)." % (written, total))
                return
            digest = h.hexdigest()
            if digest != man["sha256"]:
                # Keep the .part for a retry but never promote it.
                self._set(active=False, code="sha_mismatch",
                          error="SHA-256 مطابقت ندارد؛ فایل ناقص یا دستکاری‌شده است.")
                return
            if os.path.exists(final):
                os.remove(final)
            os.rename(part, final)
            self._set(active=False, done=True, bytes=written, sha256=digest,
                      finished_at=time.time())
        except urllib.error.HTTPError as e:
            self._set(active=False, code="http_%d" % e.code,
                      error="خطای شبکه (%d)." % e.code)
        except DownloadError as e:
            self._set(active=False, code=e.code, error=e.message)
        except Exception as e:                     # network/disk/timeout
            self._set(active=False, code="network", error=str(e)[:200])
