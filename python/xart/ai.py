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
import re
import time
import uuid

from .db import content_hash, normalize_text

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
    ("main_stats", ["متن اصلی", "متن اصلي", "main message", "main text", "الرسالة الرئيسية", "الرئيسية"]),
    ("campaign_stats", ["آمار", "امار", "گزارش", "stats", "report", "statistics", "إحصائ", "احصائ", "تقرير"]),
    ("prepare_verify", ["آماده کن", "اماده کن", "prepare", "جهز", "جهّز", "حضّر", "حضر"]),
    ("prepare_campaign", ["کمپین جدید", "کمپین", "campaign", "حملة", "حمله"]),
    ("set_name", ["اسم من", "نام من", "my name", "اسمي", "اسمى"]),
]


def parse_intent(text):
    """Offline keyword intent parser. Returns (intent, confidence)."""
    t = normalize_text(text)
    if not t:
        return "unknown", 0.0
    best, best_hits = "unknown", 0
    for intent, keys in _INTENTS:
        hits = sum(1 for k in keys if normalize_text(k) in t)
        if hits > best_hits:
            best, best_hits = intent, hits
    if best_hits == 0:
        return "unknown", 0.3
    return best, min(0.55 + 0.15 * best_hits, 0.95)


# ---------------------------------------------------------------- memory
class ArtMemory:
    """Short-term (session) + long-term (persisted, non-sensitive only)."""

    def __init__(self, store):
        self.store = store
        self.short = {"last_intent": "", "last_account": "", "pending": None,
                      "topic": ""}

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
        return {}


# ---------------------------------------------------------------- agents
def _report(request_id, agent, task, result, confidence, warnings=None,
            requires_confirmation=False):
    return {"request_id": request_id, "source_agent": agent, "task": task,
            "result": result, "confidence": confidence,
            "timestamp": int(time.time()), "warnings": warnings or [],
            "requires_confirmation": requires_confirmation}


class CampaignAgent:
    """Campaign Intelligence — real numbers from ShadDB only."""

    def __init__(self, db):
        self.db = db

    def dashboard(self, account):
        return self.db.get_dashboard_counts(account)

    def message_stats(self, account, kind, body):
        guids = self._guids(account)
        return self.db.batch_classify_cross_account(account, kind, body, guids)

    def verify_eligible(self, account, verify_body):
        guids = self._guids(account)
        return self.db.batch_classify_for_message(account, "verify", verify_body, guids)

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
    """Account & System Intelligence — registry + session + error health."""

    def __init__(self, accounts_provider, errors_provider, db_health_provider=None):
        self.accounts_provider = accounts_provider
        self.errors_provider = errors_provider
        self.db_health_provider = db_health_provider

    def list_accounts(self):
        return self.accounts_provider()

    def health(self):
        out = {"accounts": self.accounts_provider(), "errors": self.errors_provider(10)}
        if self.db_health_provider:
            out["db"] = self.db_health_provider()
        return out


# ---------------------------------------------------------------- Art
class Art:
    """Central orchestrator: routes intents, synthesizes, gates sensitive ops."""

    def __init__(self, db, store, accounts_provider, errors_provider,
                 db_health_provider=None, executor=None):
        self.db = db
        self.store = store
        self.campaign = CampaignAgent(db)
        self.account = AccountAgent(accounts_provider, errors_provider, db_health_provider)
        self.memory = ArtMemory(store)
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
        return self.executor(plan)
