"""On-device LLM runtime: model management + the real llama.cpp bridge.

Nothing in this module fabricates a model. `status()` reports what is on disk and
what the native library reports; when either is missing the caller gets an
explicit reason, and Art falls back to the deterministic NLU/retrieval engine.

Layers:
  ModelManager  — files on disk, GGUF validation, SHA-256, install / delete,
                  RAM and context budget, chat-template selection.
  NativeRuntime — thin adapter over com.xart.shad.LlamaBridge (Chaquopy) or an
                  injected implementation (tests / desktop benchmark).
"""
import hashlib
import json
import os
import struct
import time

GGUF_MAGIC = b"GGUF"

# ---------------------------------------------------------------------------
# The models this build can run. Sizes are real file sizes of the published
# quantizations; they are used only for the RAM/space estimate, never as a
# substitute for measuring the file on disk.
CANDIDATES = [
    {
        "id": "qwen2.5-0.5b-instruct-q4_k_m",
        "name": "Qwen2.5-0.5B-Instruct",
        "quant": "Q4_K_M",
        "file": "qwen2.5-0.5b-instruct-q4_k_m.gguf",
        "approx_mb": 398,
        "ram_mb": 850,
        "ctx": 2048,
        "langs": ["fa", "en", "ar"],
        "license": "Apache-2.0",
        "source": "https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF",
        "chat_template": "chatml",
        "why": "smallest model in the family that still follows tool JSON; fits 2 GB RAM phones",
    },
    {
        "id": "qwen2.5-1.5b-instruct-q4_k_m",
        "name": "Qwen2.5-1.5B-Instruct",
        "quant": "Q4_K_M",
        "file": "qwen2.5-1.5b-instruct-q4_k_m.gguf",
        "approx_mb": 986,
        "ram_mb": 1900,
        "ctx": 2048,
        "langs": ["fa", "en", "ar"],
        "license": "Apache-2.0",
        "source": "https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF",
        "chat_template": "chatml",
        "why": "better reasoning; needs a 3 GB+ phone",
    },
]

DEFAULT_MODEL = CANDIDATES[0]["id"]


def _now():
    return int(time.time())


class ModelError(Exception):
    pass


def gguf_meta(path):
    """Read enough of the GGUF header to prove the file is complete and usable.

    A file that starts with the magic but stops before the version/counters is a
    truncated download, not a model: it must be refused here so an interrupted
    transfer never becomes installable.
    """
    import os
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            head = f.read(24)
    except PermissionError:
        return {"valid": False, "reason": "permission_denied"}
    except FileNotFoundError:
        return {"valid": False, "reason": "missing"}
    except Exception as e:
        return {"valid": False, "reason": "read_error: %s" % e}
    if size <= 0:
        return {"valid": False, "reason": "empty"}
    if len(head) < 4:
        return {"valid": False, "reason": "truncated_header"}
    if head[:4] != GGUF_MAGIC:
        return {"valid": False, "reason": "not_gguf"}
    if len(head) < 8:
        return {"valid": False, "reason": "truncated_header"}
    version = struct.unpack("<I", head[4:8])[0]
    if version not in (2, 3):
        return {"valid": False, "reason": "unsupported_version"}
    if len(head) < 24:
        return {"valid": False, "reason": "truncated_header"}
    tensor_count, kv_count = struct.unpack("<QQ", head[8:24])
    if tensor_count <= 0 or tensor_count > 200000:
        return {"valid": False, "reason": "bad_tensor_count"}
    if kv_count > 400000:
        return {"valid": False, "reason": "bad_kv_count"}
    return {"valid": True, "version": version, "tensor_count": tensor_count,
            "kv_count": kv_count, "bytes": size}


def available_mem_bytes():
    """MemAvailable from /proc/meminfo, or 0 when the device does not say."""
    try:
        with open("/proc/meminfo", "r") as f:
            for line in f:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) * 1024
    except Exception:
        pass
    return 0


def sha256_file(path, chunk=1024 * 1024):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


# ---------------------------------------------------------------------------
class NativeRuntime:
    """Real runtime adapter. On Android this calls the JNI library through
    Chaquopy; everywhere else it stays unavailable unless a test injects one."""

    def __init__(self):
        self._bridge = None
        self._error = ""
        self._load_attempted = False

    def _resolve(self):
        if self._bridge is not None or self._load_attempted:
            return self._bridge
        self._load_attempted = True
        try:
            from java import jclass  # Chaquopy only
        except Exception:
            self._error = "python_java_bridge_unavailable"
            return None
        try:
            cls = jclass("com.xart.shad.LlamaBridge")
            # Kotlin `object` → INSTANCE
            self._bridge = getattr(cls, "INSTANCE", cls)
        except Exception as e:
            self._error = "bridge_class_missing: %s" % e
            return None
        return self._bridge

    # ------------------------------------------------------------ capability
    def available(self):
        b = self._resolve()
        if b is None:
            return False
        try:
            if hasattr(b, "isAvailable"):
                return bool(b.isAvailable())
            if hasattr(b, "getAvailable"):
                return bool(b.getAvailable())
        except Exception as e:
            self._error = str(e)
        return False

    def error(self):
        return self._error

    # ------------------------------------------------------------ calls
    def load(self, path, n_ctx=2048, n_threads=4, n_gpu_layers=0):
        b = self._resolve()
        if b is None:
            return {"ok": False, "error": self._error or "runtime_unavailable"}
        raw = b.load(str(path), int(n_ctx), int(n_threads), int(n_gpu_layers))
        return json.loads(str(raw))

    def generate(self, prompt, max_tokens=192, temp=0.7, top_p=0.95, stops=()):
        b = self._resolve()
        if b is None:
            return {"ok": False, "error": self._error or "runtime_unavailable"}
        raw = b.generate(str(prompt), int(max_tokens), float(temp), float(top_p),
                         ",".join(stops or ()))
        return json.loads(str(raw))

    def unload(self):
        b = self._resolve()
        if b is not None:
            try:
                b.unload()
            except Exception as e:
                self._error = str(e)

    def info(self):
        b = self._resolve()
        if b is None:
            return {"ok": False, "error": self._error or "runtime_unavailable"}
        try:
            return json.loads(str(b.diagnostic()))
        except Exception as e:
            return {"ok": False, "error": str(e)}


# ---------------------------------------------------------------------------
class ModelManager:
    """Installs, validates, loads and reports one local model."""

    def __init__(self, store, runtime=None, registry_name="llm_registry.json"):
        self.store = store
        self.registry_name = registry_name
        self.runtime = runtime or NativeRuntime()
        self._loaded = None          # candidate dict that is loaded
        self._load_report = {}

    # ------------------------------------------------------------ paths
    def models_dir(self):
        root = getattr(self.store, "ROOT", None) or "."
        d = os.path.join(root, "models")
        os.makedirs(d, exist_ok=True)
        return d

    def registry(self):
        return self.store.jload(self.registry_name, {})

    def _save_registry(self, data):
        self.store.jsave(self.registry_name, data)

    def installed(self):
        out = []
        try:
            names = sorted(os.listdir(self.models_dir()))
        except Exception:
            names = []
        reg = self.registry()
        for n in names:
            if not n.lower().endswith(".gguf"):
                continue
            p = os.path.join(self.models_dir(), n)
            try:
                size = os.path.getsize(p)
            except OSError:
                continue
            meta = reg.get(n, {})
            out.append({
                "file": n,
                "bytes": size,
                "mb": round(size / (1024 * 1024), 1),
                "sha256": meta.get("sha256", ""),
                "verified": bool(meta.get("verified")),
                "installed_at": meta.get("installed_at", 0),
                "gguf": gguf_meta(p),
                "path": p,
            })
        return out

    # ------------------------------------------------------------ install
    def install(self, source_path, candidate_id=None, copy=True, expected_sha256=""):
        """Install a GGUF from a local path (download or USB copy)."""
        if not os.path.isfile(source_path):
            raise ModelError("file_not_found")
        meta = gguf_meta(source_path)
        if not meta.get("valid"):
            raise ModelError("invalid_gguf: %s" % meta.get("reason"))
        name = os.path.basename(source_path)
        dst = os.path.join(self.models_dir(), name)
        if os.path.abspath(source_path) != os.path.abspath(dst):
            if os.path.exists(dst) and os.path.getsize(dst) == os.path.getsize(source_path):
                pass
            elif copy:
                with open(source_path, "rb") as src, open(dst, "wb") as out:
                    while True:
                        chunk = src.read(1024 * 1024)
                        if not chunk:
                            break
                        out.write(chunk)
            else:
                dst = source_path
        digest = sha256_file(dst)
        if expected_sha256 and digest.lower() != expected_sha256.lower():
            os.remove(dst)
            raise ModelError("sha256_mismatch")
        reg = self.registry()
        reg[name] = {
            "sha256": digest,
            "verified": True,
            "installed_at": _now(),
            "candidate_id": candidate_id or self._guess_id(name),
            "source": "imported",
        }
        self._save_registry(reg)
        return {"installed": name, "sha256": digest, "bytes": os.path.getsize(dst)}

    def remove(self, name):
        p = os.path.join(self.models_dir(), name)
        if os.path.exists(p):
            os.remove(p)
        reg = self.registry()
        reg.pop(name, None)
        self._save_registry(reg)
        if self._loaded and self._loaded.get("file") == name:
            self.unload()
        return {"removed": name}

    def _guess_id(self, filename):
        low = filename.lower()
        for c in CANDIDATES:
            if c["file"].lower() == low or c["id"] in low:
                return c["id"]
        return "custom"

    def _candidate_for(self, name):
        for c in CANDIDATES:
            if c["file"] == name:
                return c
        return {"id": "custom", "name": name, "file": name, "ctx": 2048,
                "chat_template": "chatml", "langs": [], "license": "unknown",
                "source": "imported"}

    # ------------------------------------------------------------ load
    def load(self, name=None, n_ctx=None, n_threads=None, n_gpu_layers=0):
        files = self.installed()
        if not files:
            return {"ok": False, "error": "no_model_file"}
        target = None
        for f in files:
            if name is None or f["file"] == name:
                target = f
                break
        if target is None:
            return {"ok": False, "error": "model_not_found", "file": name}
        cand = self._candidate_for(target["file"])
        if self._loaded and self._loaded.get("file") != target["file"]:
            # Two models at once only when the device can actually hold them.
            need = int(target["bytes"] * 1.15)
            free = available_mem_bytes()
            if free and need > free:
                return {"ok": False, "error": "insufficient_memory",
                        "need_bytes": need, "available_bytes": free,
                        "loaded": self._loaded.get("file")}
            self.unload()
        ctx = int(n_ctx or cand.get("ctx") or 2048)
        threads = int(n_threads or max(2, min(4, (os.cpu_count() or 4) - 1)))
        rep = self.runtime.load(target["path"], ctx, threads, n_gpu_layers)
        if rep.get("ok"):
            self._loaded = dict(cand, path=target["path"], bytes=target["bytes"],
                                sha256=target["sha256"])
            self._load_report = rep
        return rep

    def unload(self):
        self.runtime.unload()
        self._loaded = None
        self._load_report = {}
        return {"unloaded": True}

    @property
    def loaded(self):
        return self._loaded

    def active(self):
        return bool(self._loaded) and bool(self.runtime.available())

    # ------------------------------------------------------------ generate
    def generate(self, prompt, max_tokens=192, temp=0.7, top_p=0.95, stops=()):
        if not self.active():
            return {"ok": False, "error": "model_not_loaded"}
        t0 = time.time()
        out = self.runtime.generate(prompt, max_tokens, temp, top_p, stops)
        out["wall_ms"] = round((time.time() - t0) * 1000, 1)
        return out

    # ------------------------------------------------------------ status
    def status(self):
        files = self.installed()
        runtime_ok = self.runtime.available()
        base = {
            "present": bool(files),
            "active": self.active(),
            "runtime": {
                "available": runtime_ok,
                "error": self.runtime.error() if not runtime_ok else "",
                "library": "libxart_llama.so",
                "engine": "llama.cpp",
            },
            "model_dir": self.models_dir(),
            "files": [{k: f[k] for k in ("file", "bytes", "mb", "sha256", "verified", "gguf")}
                      for f in files],
            "loaded": ({"file": os.path.basename(self._loaded["path"]),
                        "ctx": self._load_report.get("n_ctx"),
                        "threads": self._load_report.get("n_threads"),
                        "load_ms": self._load_report.get("load_ms"),
                        "rss_kb": self._load_report.get("rss_kb")} if self._loaded else None),
            "candidates": CANDIDATES,
            "default": DEFAULT_MODEL,
        }
        if not files:
            base["reason"] = "no_model_file"
            base["note"] = ("هیچ مدل GGUF نصب نشده است؛ موتور NLU+دانش به‌صورت آفلاین پاسخ می‌دهد."
                            if True else "")
        elif not runtime_ok:
            base["reason"] = "runtime_unavailable"
        else:
            base["reason"] = "ready"
        return base

    def budget(self):
        """Context/token budget derived from the loaded model, not guessed."""
        if not self._loaded:
            return {"ctx": 0, "max_new_tokens": 0}
        ctx = int(self._load_report.get("n_ctx") or self._loaded.get("ctx") or 2048)
        return {"ctx": ctx, "max_new_tokens": min(256, max(64, ctx // 8))}
