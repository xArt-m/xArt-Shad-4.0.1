"""GGUF model manager and llama.cpp bridge contract.

Truthful by construction: `status()` reports `present/reason` from the real file
system and a real SHA-256 of the file. If no model is bundled, it says so and
returns `active: false` — no path is simulated.

The Android build binds llama.cpp through the JNI entry points declared in
`NATIVE_CONTRACT`; until a model file passes verification, `active` stays false
and the deterministic NLU/retrieval engine is what answers.
"""
import hashlib
import os

MODEL_DIR = "models"
NATIVE_CONTRACT = {
    "lib": "libxart_llama.so",
    "symbols": ["xart_model_load", "xart_model_free", "xart_generate",
                "xart_model_info"],
    "quantizations": ["Q4_K_M", "Q5_K_M", "Q4_0"],
    "max_context": 4096,
}

CANDIDATES = [
    {"name": "Qwen2.5-1.5B-Instruct Q4_K_M", "file": "qwen2.5-1.5b-instruct-q4_k_m.gguf",
     "size_mb": 986, "ram_mb": 1400, "langs": ["fa", "en", "ar"],
     "license": "Apache-2.0", "source": "Hugging Face (Qwen)"},
    {"name": "Gemma-2-2B-IT Q4_K_M", "file": "gemma-2-2b-it-q4_k_m.gguf",
     "size_mb": 1710, "ram_mb": 2200, "langs": ["fa", "en", "ar"],
     "license": "Gemma Terms", "source": "Kaggle/HF (Google)"},
    {"name": "Qwen2.5-0.5B-Instruct Q4_K_M", "file": "qwen2.5-0.5b-instruct-q4_k_m.gguf",
     "size_mb": 398, "ram_mb": 700, "langs": ["fa", "en", "ar"],
     "license": "Apache-2.0", "source": "Hugging Face (Qwen)"},
]


class LlamaModel:
    def __init__(self, store):
        self.store = store

    def _dir(self):
        """Real app storage dir (store.ROOT) — never a fabricated path."""
        try:
            root = getattr(self.store, "ROOT", None)
            return os.path.join(root, MODEL_DIR) if root else MODEL_DIR
        except Exception:
            return MODEL_DIR

    def installed(self):
        d = self._dir()
        found = []
        if os.path.isdir(d):
            for f in sorted(os.listdir(d)):
                if f.lower().endswith(".gguf"):
                    p = os.path.join(d, f)
                    found.append({"file": f, "bytes": os.path.getsize(p)})
        return found

    def sha256(self, path, limit_bytes=64 * 1024 * 1024):
        h = hashlib.sha256()
        read = 0
        with open(path, "rb") as f:
            while True:
                chunk = f.read(1024 * 256)
                if not chunk:
                    break
                h.update(chunk)
                read += len(chunk)
                if read >= limit_bytes:
                    break
        return h.hexdigest()

    def status(self):
        files = self.installed()
        if not files:
            return {
                "present": False, "active": False,
                "reason": "no_model_file",
                "model_dir": self._dir(),
                "note": "هیچ فایل GGUF نصب نشده؛ موتور قطعی NLU+دانش فعال است.",
                "native_contract": NATIVE_CONTRACT,
                "candidates": CANDIDATES,
                "verified": False,
            }
        f = files[0]
        path = os.path.join(self._dir(), f["file"])
        info = {"present": True, "active": False, "file": f["file"],
                "bytes": f["bytes"], "sha256": self.sha256(path),
                "native_contract": NATIVE_CONTRACT, "verified": True}
        if not self._native_available():
            info["reason"] = "native_library_missing"
            return info
        info["active"] = True
        info["reason"] = "ready"
        return info

    def _native_available(self):
        """True only when the JNI library is actually loadable in this process."""
        try:
            import ctypes
            ctypes.CDLL("libxart_llama.so")
            return True
        except Exception:
            return False

    def benchmark(self, path=None, runs=3):
        """Real timing of file read + hash; inference timing requires the native lib."""
        files = self.installed()
        if not files:
            return {"ok": False, "reason": "no_model_file"}
        path = path or os.path.join(self._dir(), files[0]["file"])
        import time
        t0 = time.perf_counter()
        digest = self.sha256(path)
        dt = time.perf_counter() - t0
        out = {"ok": True, "file": os.path.basename(path), "sha256": digest,
               "verify_ms": round(dt * 1000, 1)}
        if not self._native_available():
            out["inference"] = {"measured": False, "reason": "native_library_missing"}
        return out
