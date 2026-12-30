"""Art's real memory layers (stage E6).

Layers, each with its own lifetime and trust level:

    conversation  the last turns of this conversation (RAM, capped)
    preference    learned settings ("پسوند پیام را کوتاه کن")
    correction    an explicit correction from the user — highest trust
    operation     what Art actually did (with its real result)
    unfinished    an operation that was interrupted and can be resumed
    error         known failures and how they were explained
    app           structural knowledge (which page holds what)
    account       which account is active / was used last

Rules that the code enforces, not just documents:
  * every entry carries `confidence` (definite | probable), `source` and
    `created` (unix time) and an optional `expires` timestamp;
  * a correction supersedes a probable guess and is marked definite;
  * credentials (password, OTP, login code, session) are refused at the door:
    `SecretRejected` is raised and nothing is written;
  * `expires` is honoured on read, so stale facts never answer a question;
  * the user can list, delete one entry, delete a layer or wipe everything.
"""
import json
import re
import time

KEY = "memory_v2.json"
MAX_TURNS = 40

# Nothing that looks like a credential may ever be stored. The pattern is
# deliberately broad: a false positive costs one unremembered sentence, a false
# negative would put a password on disk.
_SECRET_PATTERNS = [
    re.compile(r"(?i)\b(password|passw0rd|passcode)\b"),
    re.compile(r"(?i)\b(otp|one[-\s]?time\s+code|2fa|two[-\s]?factor)\b"),
    re.compile(r"(?i)(رمز|پسورد|کلمه\s*عبور)"),
    re.compile(r"(?i)(کد\s*(تایید|تأیید|ورود|امنیتی)|کد\s*\d{4,8})"),
    re.compile(r"(?i)(session|sessionid|auth[_-]?token|bearer\s+[a-z0-9])"),
    re.compile(r"(?i)\b(كلمة\s*المرور|رمز\s*التحقق|رمز\s*الدخول)\b"),
    re.compile(r"^\s*\d{4,8}\s*$"),          # a bare login code
]

CONFIDENCE = ("definite", "probable")
LAYERS = ("preference", "correction", "operation", "unfinished", "error", "app", "account")
HALF_LIFE_HINTS = 0.6


class SecretRejected(Exception):
    """Raised instead of storing anything that looks like a credential."""

    def __init__(self, reason="credential"):
        super().__init__("ذخیره‌ی رمز/کد ورود/نشست مجاز نیست.")
        self.reason = reason


def looks_secret(text):
    t = str(text or "")
    return any(p.search(t) for p in _SECRET_PATTERNS)


class ArtMemory:
    """A small, inspectable memory with trust levels and expiry."""

    def __init__(self, store, now=None):
        self.store = store
        self._now = now or (lambda: int(time.time()))
        self._turns = []

    # ------------------------------------------------------------------ storage
    def _load(self):
        data = self.store.jload(KEY, None)
        if not isinstance(data, dict):
            data = {}
        data.setdefault("version", 2)
        data.setdefault("entries", {})
        data.setdefault("seq", 0)
        return data

    def _save(self, data):
        self.store.jsave(KEY, data)

    # -------------------------------------------------------------- conversation
    def remember_turn(self, role, text, lang="en"):
        if looks_secret(text):
            # A turn that contains a credential is kept only as a redacted stub,
            # so the conversation still has a shape without the secret.
            self._turns.append({"role": role, "text": "[redacted]", "lang": lang,
                                "t": self._now(), "redacted": True})
        else:
            self._turns.append({"role": role, "text": str(text)[:500], "lang": lang,
                                "t": self._now()})
        self._turns = self._turns[-MAX_TURNS:]

    def turns(self, limit=12):
        return self._turns[-limit:]

    def clear_turns(self):
        self._turns = []
        return True

    # ------------------------------------------------------------------ entries
    def put(self, layer, key, value, confidence="probable", source="user", ttl=None,
            supersedes=None):
        """Write one memory entry.

        A `probable` guess never overwrites a `definite` fact; a correction always
        wins and is stored as definite. Raises SecretRejected for credentials.
        """
        if layer not in LAYERS:
            raise ValueError("لایه نامعتبر: %s" % layer)
        if confidence not in CONFIDENCE:
            raise ValueError("سطح اطمینان نامعتبر: %s" % confidence)
        if looks_secret(value) or looks_secret(key):
            raise SecretRejected()

        data = self._load()
        entries = data["entries"]
        old = entries.get(layer, {}).get(key)
        if old and old.get("confidence") == "definite" and confidence == "probable":
            return old  # never downgrade knowledge

        now = self._now()
        data["seq"] = int(data.get("seq", 0)) + 1
        entry = {
            "id": data["seq"],
            "layer": layer,
            "key": key,
            "value": str(value)[:1000],
            "confidence": confidence,
            "source": source,
            "created": now,
            "updated": now,
            "expires": (now + int(ttl)) if ttl else 0,
            "hits": 0,
            "supersedes": supersedes or "",
        }
        entries.setdefault(layer, {})[key] = entry
        self._save(data)
        return entry

    def get(self, layer, key, default=None):
        entry = self._load()["entries"].get(layer, {}).get(key)
        if not entry:
            return default
        if entry.get("expires") and entry["expires"] <= self._now():
            self.drop(layer, key)          # expired knowledge is not knowledge
            return default
        entry = dict(entry)
        entry["hits"] = int(entry.get("hits", 0)) + 1
        self._touch(layer, key, entry["hits"])
        return entry

    def _touch(self, layer, key, hits):
        data = self._load()
        try:
            data["entries"][layer][key]["hits"] = hits
        except KeyError:
            return
        self._save(data)

    def layer(self, layer):
        entries = self._load()["entries"].get(layer, {})
        out = []
        now = self._now()
        for e in entries.values():
            if e.get("expires") and e["expires"] <= now:
                continue
            out.append(e)
        return sorted(out, key=lambda e: e["created"])

    def view(self):
        """Everything the user may inspect, grouped by layer."""
        out = {}
        for layer in LAYERS:
            rows = self.layer(layer)
            if rows:
                out[layer] = rows
        turns = len(self._turns)
        return {"layers": out, "turns": turns, "version": 2}

    # ----------------------------------------------------------------- deletion
    def drop(self, layer, key):
        data = self._load()
        bucket = data["entries"].get(layer, {})
        if key in bucket:
            bucket.pop(key)
            self._save(data)
            return True
        return False

    def drop_id(self, entry_id):
        data = self._load()
        for layer, bucket in data["entries"].items():
            for key, e in list(bucket.items()):
                if e.get("id") == int(entry_id):
                    bucket.pop(key)
                    self._save(data)
                    return True
        return False

    def clear_layer(self, layer):
        data = self._load()
        data["entries"][layer] = {}
        self._save(data)
        return True

    def wipe(self):
        self._turns = []
        self._save({"version": 2, "entries": {}, "seq": 0})
        return True

    # -------------------------------------------------------------- corrections
    def correct(self, wrong, right, layer="preference", key=None, source="user"):
        """The user corrected Art. The correction is definite and permanent."""
        if looks_secret(right) or looks_secret(wrong):
            raise SecretRejected()
        if layer == "correction":
            raise ValueError("correction is derived, not written directly")
        k = key or re.sub(r"\s+", "_", str(wrong).strip())[:60]
        entry = self.put("correction", "was:%s" % k, str(wrong)[:200],
                         confidence="definite", source=source)
        entry2 = self.put(layer, k, str(right), confidence="definite", source=source,
                          supersedes=entry["key"])
        return {"wrong": wrong, "right": right, "entry": entry2, "recorded": entry}

    def corrections(self):
        return self.layer("correction")

    # --------------------------------------------------------------- operations
    def remember_operation(self, op_id, action, account="", state="", result=None):
        return self.put("operation", str(op_id),
                        json.dumps({"action": action, "account": account, "state": state,
                                    "result": result}, ensure_ascii=False),
                        confidence="definite", source="tool")

    def last_operation(self):
        rows = self.layer("operation")
        if not rows:
            return None
        e = rows[-1]
        try:
            payload = json.loads(e["value"])
        except Exception:
            payload = {"raw": e["value"]}
        payload["created"] = e["created"]
        payload["id"] = e["id"]
        return payload

    # --------------------------------------------------------------- unfinished
    def mark_unfinished(self, op_id, label, account=""):
        return self.put("unfinished", str(op_id),
                        json.dumps({"label": label, "account": account,
                                    "at": self._now()}, ensure_ascii=False),
                        confidence="definite", source="tool")

    def unfinished(self):
        return self.layer("unfinished")

    def finish(self, op_id):
        return self.drop("unfinished", str(op_id))

    # -------------------------------------------------------------------- errors
    def remember_error(self, code, text, fix=""):
        return self.put("error", str(code), json.dumps({"text": text, "fix": fix},
                                                       ensure_ascii=False),
                        confidence="definite", source="tool")

    def known_error(self, code):
        return self.get("error", str(code))

    # ------------------------------------------------------------------- account
    def set_active_account(self, account, name=""):
        return self.put("account", "active",
                        json.dumps({"account": account, "name": name}, ensure_ascii=False),
                        confidence="definite", source="app")

    def active_account(self):
        e = self.get("account", "active")
        if not e:
            return ""
        try:
            return json.loads(e["value"]).get("account", "")
        except Exception:
            return ""

    # ------------------------------------------------------- no redundant asking
    def ask_once(self, question_key, answered_value=None):
        """Returns True when the question has already been answered.

        Mother calls this before asking anything, so a user is never asked the
        same thing twice in a session; the answer is stored as a preference.
        """
        e = self.get("preference", "q:%s" % question_key)
        if e is None:
            return False
        return bool(e.get("value"))

    def answered(self, question_key, value):
        return self.put("preference", "q:%s" % question_key, str(value),
                        confidence="definite", source="user")

    # --------------------------------------------------------------------- stats
    def stats(self):
        data = self._load()
        counts = {layer: len(self.layer(layer)) for layer in LAYERS}
        return {"entries": sum(counts.values()), "by_layer": counts,
                "turns": len(self._turns), "version": 2}
