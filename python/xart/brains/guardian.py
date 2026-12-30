"""Art Guardian — Shad Platform Intelligence & Policy (Brain 03).

Ships a small, versioned, source-tagged offline knowledge base and uses the
limits engine for evidence. Certainty is always explicit:

  confirmed  — the service itself said it (official error text / wait time)
  documented — matches our versioned knowledge base entry
  uncertain  — plausible but unproven; must be presented as unknown

The Guardian refuses to invent numeric spam thresholds.
"""
import json
import os

from .. import limits

KB_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "knowledge", "shad_kb.json")

DEFAULTS = {
    "version": "2026-12-1",
    "entries": [
        {
            "id": "auth.session_expired",
            "category": "authentication",
            "patterns": ["session expired", "unauthorized", "login required", "نشست منقضی", "احراز هویت"],
            "certainty": "documented",
            "explain": {
                "en": "The saved session is no longer valid. Sign in again from Accounts; nothing is sent while the session is invalid.",
                "fa": "نشست ذخیره‌شده دیگر معتبر نیست. از صفحه حساب‌ها دوباره وارد شوید؛ تا معتبرشدن نشست چیزی ارسال نمی‌شود.",
                "ar": "الجلسة المحفوظة لم تعد صالحة. سجّل الدخول مجدداً من صفحة الحسابات؛ لا يُرسل شيء والجلسة غير صالحة.",
            },
            "source": "Shad client behavior (darkob 1.20.0)",
        },
        {
            "id": "limit.flood",
            "category": "official_limits",
            "patterns": ["flood", "too many requests", "rate limit", "محدودیت", "الحد الأقصى"],
            "certainty": "documented",
            "explain": {
                "en": "Shad reported a send-limit (flood) error. The official wait must pass before any further sending on that account.",
                "fa": "شاد خطای محدودیت ارسال (Flood) اعلام کرده است. تا پایان زمان انتظار رسمی، ارسال بیشتری روی آن حساب انجام نمی‌شود.",
                "ar": "أبلغ شاد عن خطأ حد الإرسال (Flood). يجب انقضاء مدة الانتظار الرسمية قبل أي إرسال آخر على ذلك الحساب.",
            },
            "source": "official service response",
        },
        {
            "id": "delivery.unknown",
            "category": "delivery_status",
            "patterns": ["timeout", "no response", "unknown"],
            "certainty": "documented",
            "explain": {
                "en": "A timeout does not prove failure or success. The recipient stays in an unknown state and is never re-sent automatically.",
                "fa": "Timeout نه اثبات موفقیت است نه شکست. مخاطب در وضعیت نامشخص می‌ماند و به‌صورت خودکار دوباره ارسال نمی‌شود.",
                "ar": "المهلة لا تثبت النجاح أو الفشل. تبقى الجهة في حالة غير معروفة ولا يُعاد الإرسال تلقائياً.",
            },
            "source": "internal policy (dedup engine)",
        },
        {
            "id": "policy.thresholds",
            "category": "platform_policies",
            "patterns": ["how many", "چند تا", "چندتا", "كم"],
            "certainty": "uncertain",
            "explain": {
                "en": "Shad does not publish a fixed sending threshold. No number is guaranteed; the app only records real errors and respects stated waits.",
                "fa": "شاد سقف ارسال مشخصی اعلام نکرده است. هیچ عددی تضمینی نیست؛ برنامه فقط خطاهای واقعی را ثبت می‌کند و انتظارهای اعلام‌شده را رعایت می‌کند.",
                "ar": "لا يعلن شاد حداً ثابتاً للإرسال. لا يوجد رقم مضمون؛ يسجل التطبيق الأخطاء الحقيقية فقط ويحترم مدد الانتظار المعلنة.",
            },
            "source": "absence of an official published threshold",
        },
        {
            "id": "network.error",
            "category": "api_errors",
            "patterns": ["timeout", "connection", "socket", "network", "شبکه", "اتصال"],
            "certainty": "documented",
            "explain": {
                "en": "This is a network/transport error, not an account penalty. Retry only after the connection is stable.",
                "fa": "این خطای شبکه/انتقال است، نه جریمه حساب. فقط پس از پایدارشدن اتصال دوباره تلاش کنید.",
                "ar": "هذا خطأ شبكة/نقل وليس عقوبة على الحساب. أعد المحاولة بعد استقرار الاتصال فقط.",
            },
            "source": "internal classification",
        },
    ],
}


class Guardian:
    name = "guardian"
    label = "Art Guardian · Shad Platform Intelligence"

    def __init__(self, db, lang="en"):
        self.db = db
        self.lang = lang
        self.kb = self._load()

    # ---------------------------------------------------------------- kb
    def _load(self):
        try:
            with open(KB_PATH, encoding="utf-8") as f:
                data = json.load(f)
            if not data.get("entries"):
                return DEFAULTS
            return data
        except Exception:
            return DEFAULTS

    def kb_status(self):
        return {"version": self.kb.get("version", "unknown"),
                "entries": len(self.kb.get("entries", [])),
                "categories": sorted({e.get("category", "") for e in self.kb.get("entries", [])})}

    def _match(self, text):
        t = (text or "").lower()
        hits = []
        for e in self.kb.get("entries", []):
            score = sum(1 for p in e.get("patterns", []) if p.lower() in t)
            if score:
                hits.append((score, e))
        hits.sort(key=lambda x: -x[0])
        return [e for _, e in hits]

    # ---------------------------------------------------------------- analysis
    def explain_error(self, error_text, lang=None):
        lang = lang or self.lang
        info = limits.classify_error(error_text)
        matches = self._match(error_text)
        entry = matches[0] if matches else None
        certainty = "confirmed" if (info["restricted"] and info["official"]) else (
            entry.get("certainty") if entry else "uncertain")
        body = (entry or {}).get("explain", {}).get(lang) or limits.explain(info, lang)
        return {
            "kind": info["kind"],
            "restricted": info["restricted"],
            "network_error": info["network_error"],
            "auth_error": info["auth_error"],
            "retry_after_s": info["retry_after_s"],
            "certainty": certainty,
            "kb_id": (entry or {}).get("id"),
            "source": (entry or {}).get("source") or "runtime classification",
            "explanation": body,
            "safe_actions": self._actions(info, lang),
        }

    def _actions(self, info, lang):
        if info["restricted"]:
            return {"fa": ["ارسال روی این حساب متوقف بماند", "زمان انتظار رسمی رعایت شود", "وضعیت در اپ شاد بررسی شود"],
                    "en": ["Keep sending paused on this account", "Honor the official wait", "Check the account in the Shad app"],
                    "ar": ["أوقف الإرسال على هذا الحساب", "احترم مدة الانتظار الرسمية", "تحقق من الحساب في تطبيق شاد"]}.get(lang, [])
        if info["auth_error"]:
            return {"fa": ["از صفحه حساب‌ها دوباره وارد شوید", "نشست را در Keystore حفظ کنید"],
                    "en": ["Sign in again from Accounts", "Keep the session in the secure store"],
                    "ar": ["سجّل الدخول من صفحة الحسابات", "احفظ الجلسة في المخزن الآمن"]}.get(lang, [])
        if info["network_error"]:
            return {"fa": ["اتصال را بررسی کنید", "پس از پایداری اتصال دوباره تلاش کنید"],
                    "en": ["Check the connection", "Retry after it is stable"],
                    "ar": ["تحقق من الاتصال", "أعد المحاولة بعد استقراره"]}.get(lang, [])
        return {"fa": ["جزئیات را بررسی کنید"], "en": ["Review the details"], "ar": ["راجع التفاصيل"]}.get(lang, [])

    def why_restricted(self, account, lang=None):
        lang = lang or self.lang
        lim = self.db.active_limit(account)
        errs = self.db.conn.execute(
            "SELECT message, created_at FROM error_logs WHERE account=? ORDER BY id DESC LIMIT 5",
            (account,)).fetchall()
        if lim is None and not errs:
            return {"account": account, "restricted": False, "certainty": "confirmed",
                    "explanation": {"fa": "هیچ خطای محدودیتی برای این حساب ثبت نشده است.",
                                    "en": "No restriction error is recorded for this account.",
                                    "ar": "لا يوجد خطأ قيد مسجل لهذا الحساب."}[lang]}
        last = dict(errs[0]) if errs else None
        if last is not None:
            ex = self.explain_error(last.get("message", ""), lang)
        else:
            # No error text survived, but a real official limit row does: explain
            # that record instead of a generic message.
            ex = {
                "kind": "restriction", "restricted": True, "network_error": False,
                "auth_error": False, "retry_after_s": int(lim.get("retry_after_s") or 0),
                "certainty": "confirmed" if lim.get("official") else "documented",
                "kb_id": None, "source": "send_limits row",
                "explanation": limits.explain(lim, lang),
                "safe_actions": self._actions(
                    {"restricted": True, "network_error": False, "auth_error": False}, lang),
            }
        ex.update({"account": account,
                   "restricted": bool(lim) or ex["restricted"],
                   "wait_remaining_s": (lim or {}).get("wait_remaining_s", 0),
                   "wait_known": (lim or {}).get("known", False),
                   "recorded_at": (lim or {}).get("created_at"),
                   "error_count": len(errs)})
        return ex

    def can_continue(self, account):
        cap = limits.capacity(self.db, account, requested=1)
        return {"account": account, "allowed": not cap["blocked"],
                "blocked": cap["blocked"], "known": cap["known"],
                "wait_remaining_s": cap["wait_remaining_s"],
                "explanation": limits.explain(cap.get("limit"), self.lang) if cap["blocked"] else ""}

    def threshold_question(self, lang=None):
        """Explicitly refuses to invent a limit number."""
        lang = lang or self.lang
        e = next((x for x in self.kb.get("entries", []) if x["id"] == "policy.thresholds"), None)
        return {"answerable": False, "certainty": "uncertain",
                "explanation": (e or {}).get("explain", {}).get(lang, ""),
                "source": (e or {}).get("source", "")}
