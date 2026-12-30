"""Multi-layer local memory.

short       last N turns of the current conversation (RAM only)
long        user-approved facts (JSON in app storage)
operational current operation/scan summaries
knowledge   the versioned Shad knowledge base (read-only)

Hard rule: anything that looks like a credential is redacted before storage.
"""
import json
import re

SECRET_RE = re.compile(
    r"(\b\d{4,8}\b.*(?:code|کد|رمز|code)|auth|token|password|رمز|کد\s*تایید|otp)", re.I)


class LayeredMemory:
    def __init__(self, store, max_short=40):
        self.store = store
        self.max_short = max_short
        self._short = []

    # ---------------------------------------------------------------- short
    def remember_turn(self, role, text, lang="en"):
        self._short.append({"role": role, "text": self._scrub(text), "lang": lang})
        self._short = self._short[-self.max_short:]

    def short(self, limit=10):
        return self._short[-limit:]

    def short_count(self):
        return len(self._short)

    def clear_short(self):
        self._short = []

    # ---------------------------------------------------------------- long
    def remember_fact(self, key, value):
        data = self.store.jload("memory_long.json", {})
        data[key] = {"value": self._scrub(str(value)), "approved": True}
        self.store.jsave("memory_long.json", data)
        return data[key]

    def facts(self):
        return self.store.jload("memory_long.json", {})

    def forget(self, key=None):
        if key is None:
            self.store.jsave("memory_long.json", {})
            return True
        data = self.store.jload("memory_long.json", {})
        data.pop(key, None)
        self.store.jsave("memory_long.json", data)
        return True

    # ---------------------------------------------------------------- operational
    def remember_operation(self, op):
        data = self.store.jload("memory_ops.json", {})
        data["last"] = {"id": op.get("id"), "state": op.get("state"),
                        "total": op.get("total"), "ok": op.get("ok"),
                        "failed": op.get("failed")}
        self.store.jsave("memory_ops.json", data)
        return data["last"]

    def last_operation(self):
        return self.store.jload("memory_ops.json", {}).get("last")

    # ---------------------------------------------------------------- helpers
    def stats(self):
        return {"short_turns": len(self._short), "long_facts": len(self.facts()),
                "operational": self.last_operation() is not None,
                "knowledge": "versioned_kb"}

    @staticmethod
    def _scrub(text):
        t = str(text)
        if SECRET_RE.search(t):
            return "[redacted: credential]"
        return t[:500]
