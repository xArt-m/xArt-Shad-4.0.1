"""Art — Mother AI / Central Orchestrator (offline, trilingual).

Three-agent architecture:
  * Art (Orchestrator)      — intent routing, synthesis, confirmation gate
  * Campaign Intelligence   — contacts, main/verify stats, duplicates, errors
  * Account Intelligence    — account/session health, service limits, DB health

Everything here is 100% offline: it only reads the local ShadDB (SQLite) and
the local JSON store. No network, no external model. Sensitive operations
(starting a campaign) are NEVER executed directly — Art returns a preview
plan with requires_confirmation=True and a one-time confirm token; the UI
must ask the user first, then call confirm().

No secret (password / OTP / 2FA / session token) is ever stored in memory,
logs, or returned.
"""
import json
import os
import re
import time
import uuid

from .brains import Guardian, Insight, Sentinel
from .db import content_hash, normalize_text
from .tools import ToolError, build_registry

# ---------------------------------------------------------------- language
_FA_CHARS = set("گچپژ")
_AR_CHARS = set("يكةة")
_SECRET_KEYS = {"password", "pass", "otp", "code", "2fa", "two_step", "token",
                "session", "secret", "key", "pin", "رمز", "کد"}
_MEMORY_KEYS = {"display_name", "preferred_lang", "theme", "account_labels",
                "report_pref", "campaign_pref"}


def detect_language(text):
    """Return 'fa' | 'ar' | 'en' from script + distinctive letters."""
    t = text or ""
    fa = sum(1 for c in t if c in _FA_CHARS)
    ar = sum(1 for c in t if c in _AR_CHARS)
    arabic = sum(1 for c in t if "\u0600" <= c <= "\u06ff")
    if arabic:
        if fa > ar:
            return "fa"
        if ar > fa:
            return "ar"
        return "fa"  # Arabic-script without distinctive letters defaults to fa
    return "en"


# ---------------------------------------------------------------- intents
_INTENTS = [
    ("greeting", ["سلام", "درود", "هی", "hello", "hi", "hey", "مرحبا", "السلام", "اهلا", "أهلا"]),
    ("help", ["راهنما", "کمک", "چه کاری", "help", "what can you", "مساعدة", "ماذا تستطيع"]),
    ("stop_job", ["توقف", "متوقف", "لغو", "stop", "cancel", "halt", "اوقف", "إيقاف", "الغاء"]),
    ("account_status", ["وضعیت حساب", "حساب اول", "حساب دوم", "وضعیت اکانت", "account status",
                        "حالة الحساب", "حساب‌ها", "حسابها", "accounts"]),
    ("compare_accounts", ["مقایسه", "مقايسه", "compare", "مقارنة", "قارن"]),
    ("errors_today", ["خطاهای امروز", "خطاها", "errors", "اخطاء", "أخطاء", "مشکلات"]),
    ("duplicate_check", ["تکراری", "تكراري", "duplicate", "مكرر", "مكرر", "تکراری‌ها"]),
    ("verify_stats", ["متن تأیید", "متن تایید", "تایید", "تأیید", "verify", "confirmation",
                      "تأكيد", "تاكيد"]),
    ("main_stats", ["متن اصلی", "متن اصلي", "main message", "main text", "الرسالة الرئيسية", "الرئيسية",
                    "وضعیت ارسال", "ارسال ها", "ارسالهای امروز", "ارسال های امروز",
                    "delivery status", "sent today", "حالة الإرسال"]),
    ("campaign_stats", ["آمار", "امار", "گزارش", "stats", "report", "statistics", "إحصائ", "احصائ", "تقرير"]),
    ("prepare_verify", ["آماده کن", "اماده کن", "prepare", "جهز", "جهّز", "حضّر", "حضر"]),
    ("prepare_campaign", ["کمپین جدید", "کمپین", "campaign", "حملة", "حمله"]),
    ("set_name", ["اسم من", "نام من", "my name", "اسمي", "اسمى"]),
    # --- app control (executed through the Dart service layer)
    ("theme_dark", ["تاریک کن", "تیره کن", "دارک", "dark mode", "make it dark", "وضع داكن", "داكن"]),
    ("theme_light", ["روشن کن", "لایت", "light mode", "make it light", "فاتح", "وضع فاتح"]),
    ("lang_fa", ["فارسی کن", "زبان فارسی", "switch to persian", "farsi", "بالفارسية"]),
    ("lang_ar", ["عربی کن", "زبان عربی", "switch to arabic", "بالعربية"]),
    ("lang_en", ["انگلیسی کن", "زبان انگلیسی", "switch to english", "بالإنجليزية"]),
    ("notif_off", ["اعلان‌ها رو خاموش", "اعلان رو خاموش", "notifications off", "mute notifications", "أوقف الإشعارات"]),
    ("notif_on", ["اعلان‌ها رو روشن", "اعلان رو روشن", "notifications on", "شغّل الإشعارات"]),
    ("motion_reduce", ["انیمیشن رو کم", "انیمیشن کمتر", "انیمیشن ها رو کمتر", "کم کردن انیمیشن",
                       "reduce motion", "less animation", "reduce animations", "animations off",
                       "قلل الحركة", "تقليل الحركة"]),
    ("reset_theme", ["ظاهر پیش‌فرض", "تم پیش‌فرض", "default theme", "reset theme", "المظهر الافتراضي"]),
    ("open_ai", ["بخش ai", "بخش هوش مصنوعی", "open ai", "open the ai tab", "افتح الذكاء"]),
    ("open_settings", ["تنظیمات رو باز", "برو تنظیمات", "open settings", "افتح الإعدادات"]),
    ("open_accounts", ["صفحه اکانت", "صفحه حساب‌ها", "open accounts", "افتح الحسابات"]),
    ("replay_intro", ["معرفی رو دوباره", "پخش دوباره معرفی", "replay intro", "أعد المقدمة"]),
    ("account_profile", ["اسم و بیو", "نام و بیو", "بیوش", "bio", "profile", "پروفایل", "الاسم والسيرة", "نبذة"]),
    # --- brain-specific questions
    ("scan_account", ["اسکن کن", "اسکن اکانت", "scan the account", "scan account", "افحص الحساب", "فحص الحساب"]),
    ("unknown_count", ["نامشخص", "unknown", "غير معروف", "غير مؤكد"]),
    ("why_restricted", ["چرا محدود", "چرا محدود ش", "محدود شد", "علت محدودیت", "چرا بلاک",
                        "why restricted", "why blocked", "why was it blocked", "لماذا محظور"]),
    ("threshold_question", ["چند ارسال", "چندتا ارسال", "سقف ارسال", "how many messages", "how many sends", "كم رسالة"]),
    ("needs_relogin", ["نیاز به ورود", "ورود مجدد", "relogin", "needs login", "إعادة تسجيل"]),
    ("health_check", ["سالم", "سلامت", "health", "healthy", "الصحة"]),
    ("summary_report", ["گزارش کلی", "خلاصه آمار", "summary report", "overall report", "تقرير عام"]),
]


def parse_intent(text):
    """Offline keyword intent parser. Returns (intent, confidence)."""
    t = normalize_text(text)
    if not t:
        return "unknown", 0.0
    best, best_score, best_hits = "unknown", 0.0, 0
    for intent, keys in _INTENTS:
        matched = [k for k in keys if normalize_text(k) in t]
        if not matched:
            continue
        # Longer, more specific phrases beat short generic ones ("گزارش کلی" > "گزارش").
        score = sum(len(normalize_text(k)) for k in matched)
        if score > best_score:
            best, best_score, best_hits = intent, score, len(matched)
    if best_hits == 0:
        return "unknown", 0.3
    return best, min(0.55 + 0.12 * best_hits + min(best_score, 200) / 1000.0, 0.97)


# ---------------------------------------------------------------- memory
class ArtMemory:
    """Short-term (session) + long-term (persisted, non-sensitive only)."""

    def __init__(self, store):
        self.store = store
        self.short = {"last_intent": "", "last_account": "", "pending": None,
                      "topic": ""}
        # Session-only working memory for the model: what was said, what the
        # last tool returned and which items the last list showed. This is what
        # makes «دومی رو باز کن» / "the previous one" resolvable — and it never
        # leaves the device or touches the database.
        self.turns = []
        self.last_list = []
        self.last_tool = None

    def add_turn(self, role, text):
        text = (text or "").strip()
        if not text:
            return
        self.turns.append({"role": role, "text": text[:400]})
        del self.turns[:-12]

    def recent(self, n=6):
        return self.turns[-n:]

    def remember_tool(self, tool, data, account=""):
        """Record the last tool + the ordered items it produced (for ordinals)."""
        ids = []
        if isinstance(data, dict):
            for key in ("accounts", "rows", "items", "contacts", "recipients"):
                rows = data.get(key)
                if isinstance(rows, list) and rows:
                    for row in rows:
                        if isinstance(row, dict):
                            ident = row.get("account") or row.get("id") or row.get("phone")
                        else:
                            ident = row
                        if ident not in (None, ""):
                            ids.append(str(ident))
                    break
        if ids:
            self.last_list = [{"index": i + 1, "id": x} for i, x in enumerate(ids[:20])]
        self.last_tool = {"tool": tool or "", "account": account or ""}
        return self.last_list

    def context(self):
        return {"turns": self.recent(6), "last_list": list(self.last_list),
                "last_tool": dict(self.last_tool or {})}

    def get_long(self):
        data = self.store.jload("art_memory.json", {})
        return {k: v for k, v in data.items() if k in _MEMORY_KEYS}

    def set_long(self, key, value):
        if key not in _MEMORY_KEYS:
            raise ValueError("کلید حافظه مجاز نیست: %s" % key)
        if key in _SECRET_KEYS:
            raise ValueError("اطلاعات حساس هرگز در حافظه ذخیره نمی‌شود.")
        data = self.get_long()
        data[key] = value
        self.store.jsave("art_memory.json", data)
        return data

    def clear_long(self):
        self.store.jsave("art_memory.json", {})
        self.short = {"last_intent": "", "last_account": "", "pending": None, "topic": ""}
        self.turns, self.last_list, self.last_tool = [], [], None
        return {}


# ---------------------------------------------------------------- agents
def _report(request_id, agent, task, result, confidence, warnings=None,
            requires_confirmation=False):
    return {"request_id": request_id, "source_agent": agent, "task": task,
            "result": result, "confidence": confidence,
            "timestamp": int(time.time()), "warnings": warnings or [],
            "requires_confirmation": requires_confirmation}


class CampaignAgent:
    """Assistant 01 — Campaign Intelligence, backed by the Sentinel brain."""

    def __init__(self, db, store=None):
        self.db = db
        self.sentinel = Sentinel(db, store) if store is not None else None
        self.store = store

    def dashboard(self, account):
        return self.db.get_dashboard_counts(account)

    def message_stats(self, account, kind, body):
        guids = self._guids(account)
        return self.db.batch_classify_cross_account(account, kind, body, guids)

    def verify_eligible(self, account, verify_body):
        guids = self._guids(account)
        return self.db.batch_classify_for_message(account, "verify", verify_body, guids)

    def scan(self, account):
        if self.sentinel is None:
            raise RuntimeError("Sentinel در دسترس نیست.")
        return self.sentinel.scan(account, self.store.load_msg(), self.store.load_tpl())

    def _guids(self, account):
        rows = self.db.conn.execute(
            "SELECT guid FROM contacts WHERE account=?", (account,)).fetchall()
        return [r["guid"] for r in rows]

    def error_analysis(self, account, limit=20):
        rows = self.db.conn.execute(
            "SELECT context, message, created_at FROM error_logs WHERE account=? "
            "ORDER BY id DESC LIMIT ?", (account, limit)).fetchall()
        return [dict(r) for r in rows]


class AccountAgent:
    """Assistant 02 — Account & System Intelligence, backed by Insight + Guardian."""

    def __init__(self, accounts_provider, errors_provider, db_health_provider=None,
                 db=None, guardian=None):
        self.accounts_provider = accounts_provider
        self.errors_provider = errors_provider
        self.db_health_provider = db_health_provider
        self.db = db
        self.guardian = guardian

    def list_accounts(self):
        return self.accounts_provider()

    def health(self):
        out = {"accounts": self.accounts_provider(), "errors": self.errors_provider(10)}
        if self.db_health_provider:
            out["db"] = self.db_health_provider()
        return out

    def why_restricted(self, account, lang="en"):
        if self.guardian is None:
            raise RuntimeError("Guardian در دسترس نیست.")
        return self.guardian.why_restricted(account, lang)


# ---------------------------------------------------------------- Art
# Intents that are executed by the app service layer (never by the model itself).
ACTION_INTENTS = {
    "theme_dark": {"type": "set_theme", "value": "dark"},
    "theme_light": {"type": "set_theme", "value": "light"},
    "lang_fa": {"type": "set_language", "value": "fa"},
    "lang_ar": {"type": "set_language", "value": "ar"},
    "lang_en": {"type": "set_language", "value": "en"},
    "notif_off": {"type": "set_notifications", "value": "off"},
    "notif_on": {"type": "set_notifications", "value": "on"},
    "motion_reduce": {"type": "set_motion", "value": "reduced"},
    "reset_theme": {"type": "reset_theme", "value": ""},
    "open_ai": {"type": "open_ai", "value": ""},
    "open_settings": {"type": "open_settings", "value": ""},
    "open_accounts": {"type": "open_accounts", "value": ""},
    "replay_intro": {"type": "open_intro", "value": ""},
}

# Actions that change something the user did not just point at => confirm first.
_SENSITIVE_ACTIONS = {"set_account_name", "set_account_bio", "set_active_account", "reset_theme"}


class Art:
    """Central orchestrator: routes intents, synthesizes, gates sensitive ops."""

    def __init__(self, db, store, accounts_provider, errors_provider,
                 db_health_provider=None, executor=None, lang="en",
                 operation_status=None):
        self.db = db
        self.store = store
        self.lang = lang
        self.accounts_provider = accounts_provider
        # three specialist brains
        self.sentinel = Sentinel(db, store)
        self.insight = Insight(db, store, accounts_provider, errors_provider)
        self.guardian = Guardian(db, lang)
        self.campaign = CampaignAgent(db, store)
        self.account = AccountAgent(accounts_provider, errors_provider, db_health_provider,
                                    db=db, guardian=self.guardian)
        self.tools = build_registry(db, store,
                                    {"sentinel": self.sentinel, "insight": self.insight,
                                     "guardian": self.guardian},
                                    accounts_provider,
                                    operation_status=operation_status)
        from .local_engine import LocalEngine
        from .llm import ModelManager
        from .llm_brain import MotherBrain
        self.engine = LocalEngine(db, store, self.tools, self.guardian, lang)
        # Session memory shared by the router and the model, so the planner sees
        # the same turns / last list the rest of Art sees.
        self.memory = ArtMemory(store)
        # Real on-device neural layer (GGUF via llama.cpp). Absent ⇒ inactive.
        self.model = ModelManager(store)
        self.mother = MotherBrain(self.tools, self.model, memory=self.memory,
                                  accounts_provider=self._account_ids, lang=lang)
        self.llm_autoload_tried = False
        self.executor = executor or (lambda plan: {"executed": False, "reason": "no_executor"})
        self._pending = {}

    # ------------------------------------------------------------ helpers
    def _account(self, text, hint=""):
        """Resolve account from hint, text (acc name), or last used."""
        accs = [a["account"] for a in self.account.list_accounts()]
        if hint:
            return hint
        for a in accs:
            if a and a in (text or ""):
                return a
        if self.memory.short.get("last_account") in accs:
            return self.memory.short["last_account"]
        return accs[0] if accs else ""

    def _msg(self, lang):
        return {
            "fa": {
                "no_account": "هنوز حسابی متصل نیست. ابتدا از صفحه حساب‌ها وارد شوید.",
                "greeting": "سلام! من Art هستم. می‌توانم وضعیت حساب‌ها، آمار کمپین، متن اصلی و تأیید و خطاها را بررسی کنم.",
                "help": "می‌توانم این کارها را انجام دهم: وضعیت حساب‌ها، آمار متن اصلی/تأیید، بررسی تکراری‌ها، خطاهای امروز، مقایسه حساب‌ها، توقف عملیات. برای شروع کمپین، ابتدا پیش‌نمایش نشان می‌دهم و تأیید شما را می‌خواهم.",
                "unknown": "درخواست را دقیق متوجه نشدم. می‌توانید بپرسید: «وضعیت حساب اول»، «آمار متن اصلی»، «خطاهای امروز».",
            },
            "en": {
                "no_account": "No account is connected yet. Please sign in from the Accounts page first.",
                "greeting": "Hello! I'm Art. I can check account status, campaign stats, main/verify messages and errors.",
                "help": "I can: check account status, main/verify stats, duplicates, today's errors, compare accounts, stop operations. For campaigns I always show a preview and ask your confirmation first.",
                "unknown": "I didn't quite get that. Try: 'account status', 'main message stats', 'today errors'.",
            },
            "ar": {
                "no_account": "لا يوجد حساب متصل بعد. سجّل الدخول من صفحة الحسابات أولاً.",
                "greeting": "مرحباً! أنا Art. يمكنني فحص حالة الحسابات وإحصائيات الحملة والرسائل والأخطاء.",
                "help": "يمكنني: فحص حالة الحسابات، إحصائيات الرسالة الرئيسية والتأكيد، التكرارات، أخطاء اليوم، مقارنة الحسابات، إيقاف العمليات. للحملات أعرض معاينة وأطلب تأكيدك أولاً.",
                "unknown": "لم أفهم الطلب تماماً. جرّب: «حالة الحساب»، «إحصائيات الرسالة الرئيسية»، «أخطاء اليوم».",
            },
        }.get(lang, {})

    # ------------------------------------------------------------ neural layer
    # Intents the keyword layer answers reliably; everything else is language the
    # model should interpret. The NLU stays as the cheap fast path, never removed.
    _FAST_INTENTS = {
        "greeting", "help", "main_stats", "campaign_stats", "verify_stats",
        "account_status", "account_stats", "unknown_count", "why_restricted",
        "threshold_question", "summary_report", "scan_account", "needs_relogin",
        "list_accounts", "health_check", "ai_status", "stop_job", "duplicate_check",
    }

    def _should_use_llm(self, intent, conf):
        """The model plans whenever the cheap path is not both confident *and*
        one of the intents it maps exactly; the NLU keeps answering the rest."""
        if self.mother is None or not self.mother.available():
            return False
        if intent == "unknown":
            return True
        if intent in self._FAST_INTENTS and conf >= 0.72:
            return False
        return True

    def _ensure_llm_loaded(self):
        if self.mother is None or self.mother.available():
            return True
        if self.llm_autoload_tried:
            return False
        self.llm_autoload_tried = True
        try:
            st = self.model.status()
            files = st.get("files") or []
            if not files or not st.get("runtime", {}).get("available"):
                return False
            rep = self.model.load()
            return bool(rep.get("ok"))
        except Exception:
            return False

    def _account_ids(self):
        """Account ids the model is allowed to name in tool arguments."""
        try:
            rows = self.accounts_provider() or []
        except Exception:
            rows = []
        ids = []
        for row in rows:
            if isinstance(row, dict):
                ident = row.get("account") or row.get("id")
                if ident:
                    ids.append(str(ident))
            elif row:
                ids.append(str(row))
        return ids

    def _run_llm(self, text, acc, nlu_intent):
        if not self._ensure_llm_loaded():
            return None
        try:
            out = self.mother.handle(text, acc, fast_intent=nlu_intent)
        except Exception as e:
            out = None
            self.last_llm_error = str(e)
        if out is None:
            return None
        lang = out.get("plan", {}).get("lang") or detect_language(text)
        data = out.get("data")
        payload = {"reply": out.get("reply", ""), "intent": out.get("intent") or "llm",
                   "confidence": 0.9 if out.get("tool") else 0.7, "lang": lang,
                   "requires_confirmation": bool(out.get("requires_confirmation")),
                   "confirm_token": "", "data": {}, "reports": []}
        if data is not None:
            payload["data"]["tool_data"] = data
        if out.get("tool"):
            self.memory.remember_tool(out.get("tool"), data, data.get("account") if isinstance(data, dict) else acc)
        if out.get("requires_confirmation"):
            token = "art-" + uuid.uuid4().hex[:8]
            payload["confirm_token"] = token
            payload["data"]["plan"] = {"account": acc, "kind": "custom", "action": out.get("tool")}
            self._pending[token] = {"plan": {"type": out.get("tool")}, "meta": out.get("plan")}
        replies = out.get("steps") or []
        payload["steps"] = [x.get("step") if isinstance(x, dict) else str(x) for x in replies]
        payload["tool"] = out.get("tool", "")
        payload["engine"] = "local_llm"
        payload["source"] = "llm"
        payload["llm"] = {
            "model": os.path.basename(self.model.loaded["path"]) if self.model.loaded else "",
            "gen_ms": None,
            "trace": self.mother.last_trace[-2:],
        }
        payload["reports"] = [{
            "request_id": "art-" + uuid.uuid4().hex[:8],
            "source_agent": "mother_llm",
            "task": out.get("tool") or "conversation",
            "result": out.get("data") if out.get("data") is not None else {"reply": out.get("reply", "")},
            "confidence": 0.9,
            "timestamp": int(__import__("time").time()),
            "warnings": [],
            "requires_confirmation": bool(out.get("requires_confirmation")),
        }]
        return payload

    # ------------------------------------------------------------ tools
    def call_tool(self, name, args=None, account=""):
        """Single controlled entry point for every tool Art uses."""
        try:
            return self.tools.call(name, args, account)
        except ToolError as e:
            return {"ok": False, "tool": name, "code": e.code, "error": e.message}

    # ------------------------------------------------------------ main entry
    def chat(self, text, account_hint=""):
        request_id = "art-" + uuid.uuid4().hex[:8]
        lang = detect_language(text)
        intent, conf = parse_intent(text)
        self.memory.short["last_intent"] = intent
        acc = self._account(text, account_hint)
        if acc:
            self.memory.short["last_account"] = acc
        reports, reply_key, extra = [], None, {}
        self.memory.add_turn("user", text)

        # ---- neural layer: the local model plans when the fast path is unsure
        neural = None
        if self._should_use_llm(intent, conf):
            neural = self._run_llm(text, acc, intent)
            if neural is not None:
                self.memory.add_turn("assistant", neural.get("reply", ""))
                return neural

        if intent == "greeting":
            reply_key = "greeting"
        elif intent == "help":
            reply_key = "help"
        elif intent == "account_status":
            if not acc:
                reply_key = "no_account"
            else:
                h = self.account.health()
                d = self.campaign.dashboard(acc)
                reports.append(_report(request_id, "account_agent", "account_status",
                                       {"account": acc, "health": h, "dashboard": d}, 0.9))
                reports.append(_report(request_id, "campaign_agent", "campaign_status",
                                       d, 0.9))
                extra = {"account": acc, "dashboard": d}
        elif intent in ("campaign_stats", "main_stats", "verify_stats"):
            if not acc:
                reply_key = "no_account"
            else:
                d = self.campaign.dashboard(acc)
                kind = "verify" if intent == "verify_stats" else "main"
                body = self._body(kind)
                stats = self.campaign.message_stats(acc, kind, body) if body else {}
                reports.append(_report(request_id, "campaign_agent", intent,
                                       {"dashboard": d, "message_stats": stats}, 0.9))
                extra = {"account": acc, "dashboard": d, "message_stats": stats}
        elif intent == "duplicate_check":
            if not acc:
                reply_key = "no_account"
            else:
                body = self._body("main")
                stats = self.campaign.message_stats(acc, "main", body) if body else {}
                reports.append(_report(request_id, "campaign_agent", "duplicate_check",
                                       stats, 0.9))
                extra = {"message_stats": stats}
        elif intent == "errors_today":
            if not acc:
                reply_key = "no_account"
            else:
                errs = self.campaign.error_analysis(acc)
                reports.append(_report(request_id, "campaign_agent", "errors_today",
                                       {"errors": errs}, 0.85))
                extra = {"errors": errs}
        elif intent == "compare_accounts":
            accs = [a["account"] for a in self.account.list_accounts()]
            cmp_ = {a: self.campaign.dashboard(a) for a in accs}
            reports.append(_report(request_id, "campaign_agent", "compare_accounts", cmp_, 0.9))
            extra = {"compare": cmp_}
        elif intent == "stop_job":
            reports.append(_report(request_id, "art", "stop_job",
                                   {"action": "stop_requested"}, 0.9,
                                   requires_confirmation=True))
            extra = {"action": "stop_job"}
        elif intent in ("prepare_campaign", "prepare_verify"):
            if not acc:
                reply_key = "no_account"
            else:
                kind = "verify" if intent == "prepare_verify" else "main"
                body = self._body(kind)
                stats = self.campaign.message_stats(acc, kind, body) if body else {}
                plan = {"account": acc, "kind": kind,
                        "eligible": len(stats.get("eligible", [])),
                        "sent_current": len(stats.get("sent_by_current", [])),
                        "sent_other": len(stats.get("sent_by_other", [])),
                        "unknown": len(stats.get("unknown", [])),
                        "failed": len(stats.get("failed", [])),
                        "elapsed_ms": stats.get("elapsed_ms", 0)}
                token = uuid.uuid4().hex
                self._pending[token] = plan
                self.memory.short["pending"] = token
                reports.append(_report(request_id, "campaign_agent", intent, plan, 0.9,
                                       requires_confirmation=True))
                extra = {"plan": plan, "confirm_token": token}
        elif intent == "scan_account":
            if not acc:
                reply_key = "no_account"
            else:
                scan = self.sentinel.scan(acc, self.store.load_msg(), self.store.load_tpl())
                reports.append(_report(request_id, "campaign_agent", "scan_account", scan,
                                        scan.get("confidence", 0.6), scan.get("warnings")))
                extra = {"scan": scan, "account": acc}
        elif intent == "unknown_count":
            if not acc:
                reply_key = "no_account"
            else:
                rows = self.sentinel.unknown_contacts(acc)
                reports.append(_report(request_id, "campaign_agent", "unknown_count",
                                       {"count": len(rows), "contacts": rows[:50]}, 0.9))
                extra = {"unknown": {"count": len(rows)}}
        elif intent == "why_restricted":
            if not acc:
                reply_key = "no_account"
            else:
                ex = self.guardian.why_restricted(acc, lang)
                reports.append(_report(request_id, "account_agent", "why_restricted", ex,
                                        0.9 if ex.get("restricted") else 0.6))
                extra = {"guardian": ex}
        elif intent == "threshold_question":
            th = self.guardian.threshold_question(lang)
            reports.append(_report(request_id, "account_agent", "threshold_question", th, 0.5,
                                   warnings=["no official threshold is published"]))
            extra = {"threshold": th}
        elif intent == "needs_relogin":
            rows = self.insight.needs_relogin()
            reports.append(_report(request_id, "account_agent", "needs_relogin",
                                   {"accounts": rows}, 0.9))
            extra = {"relogin": rows}
        elif intent == "health_check":
            data = self.insight.summary()
            reports.append(_report(request_id, "account_agent", "health_check", data, 0.9))
            extra = {"summary": data}
        elif intent == "summary_report":
            data = self.insight.summary()
            accs = self.insight.all_accounts()
            reports.append(_report(request_id, "account_agent", "summary_report",
                                   {"summary": data, "accounts": accs["accounts"]}, 0.9))
            extra = {"summary": data, "all": accs["accounts"]}
        elif intent in ACTION_INTENTS:
            action = dict(ACTION_INTENTS[intent])
            reports.append(_report(request_id, "art", "app_action", action, 0.9))
            extra = {"action": action}
        elif intent == "account_profile":
            if not acc:
                reply_key = "no_account"
            else:
                row = self.db.conn.execute(
                    "SELECT display_name, phone, state FROM contacts WHERE account=? LIMIT 1",
                    (acc,)).fetchone()
                prof = self.memory.get_long()
                cur = {"account": acc,
                       "display_name": prof.get("account_labels", {}).get(acc, "") if isinstance(prof.get("account_labels"), dict) else "",
                       "default_name": prof.get("account_labels", {}).get("default", "") if isinstance(prof.get("account_labels"), dict) else ""}
                action = {"type": "set_account_name", "value": acc, "use_default": True}
                token = uuid.uuid4().hex
                self._pending[token] = {"action": action, "intent": "account_profile", "account": acc}
                reports.append(_report(request_id, "account_agent", "account_profile",
                                       {"current": cur, "proposed": action}, 0.75,
                                       warnings=["default profile values are used only if the user confirmed them"],
                                       requires_confirmation=True))
                extra = {"action": action, "confirm_token": token, "profile": cur}
        elif intent == "set_name":
            m = re.search(r"(?:اسم من|نام من|my name is|اسمي)\s*[:：]?\s*(.+)", text or "", re.I)
            if m:
                name = m.group(1).strip()[:40]
                self.memory.set_long("display_name", name)
                extra = {"display_name": name}
            else:
                reply_key = "unknown"
        else:
            reply_key = "unknown"

        reply = self._msg(lang).get(reply_key, "") if reply_key else self._summary(lang, intent, extra)
        self.memory.add_turn("assistant", reply)
        return {"request_id": request_id, "lang": lang, "intent": intent,
                "confidence": conf, "reply": reply, "reports": reports,
                "requires_confirmation": any(r["requires_confirmation"] for r in reports),
                "confirm_token": extra.get("confirm_token", ""),
                "data": extra}

    def _body(self, kind):
        try:
            return self.store.load_msg() if kind == "main" else self.store.load_tpl()
        except Exception:
            return ""

    def _summary(self, lang, intent, extra):
        d = extra.get("dashboard") or {}
        if intent == "account_status" and d:
            base = {"fa": "حساب %s: مخاطب %s، اصلی ارسال‌شده %s، تأیید ارسال‌شده %s، ناموفق %s.",
                    "en": "Account %s: contacts %s, main sent %s, verify sent %s, failed %s.",
                    "ar": "الحساب %s: جهات اتصال %s، رئيسية مرسلة %s، تأكيد مرسل %s، فاشلة %s."}[lang]
            return base % (extra.get("account", ""), d.get("total_contacts", 0),
                           d.get("main_sent", 0), d.get("verify_sent", 0), d.get("failed_messages", 0))
        if intent in ("campaign_stats", "main_stats", "verify_stats"):
            ms = extra.get("message_stats") or {}
            base = {"fa": "آمار پیام: ارسال‌شده این حساب %s، حساب‌های دیگر %s، ناموفق %s، نامشخص %s، واجد شرایط %s (در %sms).",
                    "en": "Message stats: sent here %s, other accounts %s, failed %s, unknown %s, eligible %s (%sms).",
                    "ar": "إحصائيات الرسالة: مرسلة هنا %s، حسابات أخرى %s، فاشلة %s، غير معروفة %s، مؤهلة %s (%sms)."}[lang]
            return base % (len(ms.get("sent_by_current", [])), len(ms.get("sent_by_other", [])),
                           len(ms.get("failed", [])), len(ms.get("unknown", [])),
                           len(ms.get("eligible", [])), ms.get("elapsed_ms", 0))
        if intent == "errors_today":
            n = len(extra.get("errors", []))
            return {"fa": "%s خطای اخیر ثبت شده است." % n,
                    "en": "%s recent errors recorded." % n,
                    "ar": "تم تسجيل %s أخطاء حديثة." % n}[lang]
        if intent == "compare_accounts":
            return {"fa": "مقایسه حساب‌ها آماده است؛ جزئیات در گزارش.",
                    "en": "Account comparison ready; see report details.",
                    "ar": "مقارنة الحسابات جاهزة؛ راجع تفاصيل التقرير."}[lang]
        if intent == "stop_job":
            return {"fa": "برای توقف عملیات، لطفاً تأیید کنید.", "en": "Please confirm to stop the operation.",
                    "ar": "يرجى التأكيد لإيقاف العملية."}[lang]
        if "plan" in extra:
            p = extra["plan"]
            base = {"fa": "پیش‌نمایش کمپین برای حساب %s: واجد شرایط %s، قبلاً ارسال‌شده %s، حساب‌های دیگر %s، نامشخص %s. برای اجرا تأیید کنید.",
                    "en": "Campaign preview for %s: eligible %s, already sent %s, other accounts %s, unknown %s. Confirm to run.",
                    "ar": "معاينة الحملة للحساب %s: مؤهلة %s، مرسلة سابقاً %s، حسابات أخرى %s، غير معروفة %s. أكّد للتنفيذ."}[lang]
            return base % (p["account"], p["eligible"], p["sent_current"], p["sent_other"], p["unknown"])
        if "scan" in extra:
            sc = extra["scan"]
            c = sc.get("counts") or {}
            base = {"fa": "اسکن %s: کل %s | اصلی ارسال‌شده %s | ارسال‌نشده %s | بدون پیوی %s | نامشخص %s | واجد شرایط %s",
                    "en": "Scan %s: total %s | main sent %s | not sent %s | no PV %s | unknown %s | eligible %s",
                    "ar": "فحص %s: الإجمالي %s | مرسلة %s | غير مرسلة %s | بلا محادثة %s | غير معروفة %s | مؤهلة %s"}[lang]
            return base % (sc.get("account", ""), sc.get("total", 0), c.get("main_sent", 0),
                           c.get("main_not_sent", 0), c.get("no_private_chat", 0),
                           c.get("main_unknown", 0), sc.get("eligible_not_sent", 0))
        if "unknown" in extra:
            return {"fa": "%s مخاطب وضعیت نامشخص دارند و به‌صورت خودکار دوباره ارسال نمی‌شوند." % extra["unknown"]["count"],
                    "en": "%s contacts have an unknown state and are never re-sent automatically." % extra["unknown"]["count"],
                    "ar": "%s جهة في حالة غير معروفة ولا يُعاد الإرسال إليها تلقائياً." % extra["unknown"]["count"]}[lang]
        if "guardian" in extra:
            g = extra["guardian"]
            return g.get("explanation") or self._msg(lang).get("unknown", "")
        if "threshold" in extra:
            return extra["threshold"].get("explanation") or self._msg(lang).get("unknown", "")
        if "relogin" in extra:
            n = len(extra["relogin"])
            return {"fa": "%s حساب نیاز به ورود مجدد دارد." % n,
                    "en": "%s account(s) need signing in again." % n,
                    "ar": "%s حساب يحتاج تسجيل الدخول مجدداً." % n}[lang]
        if "summary" in extra:
            m = extra["summary"]
            base = {"fa": "%s حساب (%s متصل) · %s مخاطب · اصلی ارسال‌شده %s · تأیید %s · نامشخص %s",
                    "en": "%s accounts (%s connected) · %s contacts · main sent %s · verify %s · unknown %s",
                    "ar": "%s حسابات (%s متصل) · %s جهة · رئيسية مرسلة %s · تأكيد %s · غير معروفة %s"}[lang]
            return base % (m.get("accounts", 0), m.get("connected", 0), m.get("contacts", 0),
                           m.get("main_sent", 0), m.get("verify_sent", 0), m.get("unknown", 0))
        if "action" in extra and extra["action"].get("type", "").startswith("set_"):
            a = extra["action"]
            labels = {"set_theme": ("ظاهر", "theme", "المظهر"),
                      "set_language": ("زبان", "language", "اللغة"),
                      "set_notifications": ("اعلان‌ها", "notifications", "الإشعارات"),
                      "set_motion": ("انیمیشن", "motion", "الحركة")}
            name = labels.get(a["type"], ("تنظیم", "setting", "إعداد"))
            return {"fa": "%s روی «%s» تنظیم می‌شود." % (name[0], a.get("value", "")),
                    "en": "%s will be set to \"%s\"." % (name[1], a.get("value", "")),
                    "ar": "%s سيُضبط على «%s»." % (name[2], a.get("value", ""))}[lang]
        if "profile" in extra:
            return {"fa": "برای حساب %s مقادیر پیش‌فرض اعمال شود؟ برای تأیید، دکمه را بزنید." % extra.get("account", ""),
                    "en": "Apply saved defaults to account %s? Confirm to continue." % extra.get("account", ""),
                    "ar": "أتطبق القيم الافتراضية على الحساب %s؟ أكّد للمتابعة." % extra.get("account", "")}[lang]
        if "display_name" in extra:
            return {"fa": "نام شما ذخیره شد: %s" % extra["display_name"],
                    "en": "Your name saved: %s" % extra["display_name"],
                    "ar": "تم حفظ اسمك: %s" % extra["display_name"]}[lang]
        return self._msg(lang).get("unknown", "")

    def confirm(self, token):
        plan = self._pending.pop(token, None)
        if plan is None:
            raise RuntimeError("توکن تأیید نامعتبر یا منقضی است.")
        self.memory.short["pending"] = None
        if isinstance(plan, dict) and "action" in plan:
            # Handed to the app service layer (Dart) which re-validates and applies it.
            return {"kind": "action", "action": plan["action"],
                    "requires_client_execution": True}
        return self.executor(plan)
