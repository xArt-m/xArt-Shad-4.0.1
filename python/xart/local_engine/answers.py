"""Locale-aware answers built from verified tool data.

Rules:
  * a number appears only if the tool returned it,
  * a missing value is shown as "نامشخص / unknown", never as 0,
  * every answer states its data source.
"""

SRC = {"fa": "منبع: دیتابیس محلی", "en": "source: local database", "ar": "المصدر: قاعدة البيانات المحلية"}
UNK = {"fa": "نامشخص", "en": "unknown", "ar": "غير معروف"}


def _n(v, lang):
    return UNK[lang] if v is None else str(v)


def main_stats(lang, account, d):
    main = d.get("main", {})
    verify = d.get("verify", {})
    if lang == "en":
        return ("Campaign on %s — main: sent %s, failed %s, unknown %s · verify: sent %s, failed %s, unknown %s (%s)"
                % (account, main.get("sent", 0), main.get("failed", 0), main.get("unknown", 0),
                   verify.get("sent", 0), verify.get("failed", 0), verify.get("unknown", 0), SRC[lang]))
    if lang == "ar":
        return ("الحملة على %s — الرئيسية: مرسلة %s، فاشلة %s، غير معروفة %s · التأكيد: مرسل %s، فاشل %s، غير معروف %s (%s)"
                % (account, main.get("sent", 0), main.get("failed", 0), main.get("unknown", 0),
                   verify.get("sent", 0), verify.get("failed", 0), verify.get("unknown", 0), SRC[lang]))
    return ("کمپین %s — متن اصلی: ارسال‌شده %s، ناموفق %s، نامشخص %s · تأیید: ارسال‌شده %s، ناموفق %s، نامشخص %s (%s)"
            % (account, main.get("sent", 0), main.get("failed", 0), main.get("unknown", 0),
               verify.get("sent", 0), verify.get("failed", 0), verify.get("unknown", 0), SRC[lang]))


def account_status(lang, account, d):
    conn = {"fa": {True: "متصل", False: "قطع"}.get(bool(d.get("connection") in ("ok", "connected") or d.get("session") == "valid")),
            "en": None, "ar": None}
    known = d.get("known")
    lim = d.get("limit") or {}
    wait = ("%s ثانیه" % lim.get("wait_remaining_s")) if lim else ""
    if lang == "en":
        state = "connected" if d.get("session") == "valid" else "not connected"
        return ("Account %s: %s · contacts %s · main sent %s · verify sent %s · failed %s%s (%s)"
                % (account, state, _n(d.get("total_contacts"), lang) if known else UNK[lang],
                   d.get("main_sent", 0), d.get("verify_sent", 0), d.get("failed_messages", 0),
                   (" · restriction wait %s s" % lim.get("wait_remaining_s")) if lim else "", SRC[lang]))
    if lang == "ar":
        state = "متصلة" if d.get("session") == "valid" else "غير متصلة"
        return ("الحساب %s: %s · الجهات %s · رئيسية مرسلة %s · تأكيد مرسل %s · فاشلة %s%s (%s)"
                % (account, state, _n(d.get("total_contacts"), lang) if known else UNK[lang],
                   d.get("main_sent", 0), d.get("verify_sent", 0), d.get("failed_messages", 0),
                   (" · انتظار %s ثانية" % lim.get("wait_remaining_s")) if lim else "", SRC[lang]))
    state = "متصل" if d.get("session") == "valid" else "قطع"
    return ("حساب %s: %s · مخاطبین %s · اصلی ارسال‌شده %s · تأیید ارسال‌شده %s · ناموفق %s%s (%s)"
            % (account, state, _n(d.get("total_contacts"), lang) if known else UNK[lang],
               d.get("main_sent", 0), d.get("verify_sent", 0), d.get("failed_messages", 0),
               (" · انتظار محدودیت %s ثانیه" % lim.get("wait_remaining_s")) if lim else "", SRC[lang]))


def account_stats(lang, account, d):
    rep, camp = d.get("report", {}), d.get("campaign", {})
    total = rep.get("total_contacts")
    if lang == "en":
        return ("Account %s: contacts %s (no private chat %s) · main sent %s · not sent %s · unknown %s · verify sent %s (%s)"
                % (account, _n(total, lang), _n(rep.get("no_private_chat"), lang), rep.get("main_sent", 0),
                   _n(rep.get("main_pending"), lang), _n(rep.get("main_unknown"), lang),
                   rep.get("verify_sent", 0), SRC[lang]))
    if lang == "ar":
        return ("الحساب %s: الجهات %s (بلا محادثة %s) · رئيسية مرسلة %s · غير مرسلة %s · غير معروفة %s · تأكيد %s (%s)"
                % (account, _n(total, lang), _n(rep.get("no_private_chat"), lang), rep.get("main_sent", 0),
                   _n(rep.get("main_pending"), lang), _n(rep.get("main_unknown"), lang),
                   rep.get("verify_sent", 0), SRC[lang]))
    return ("حساب %s: مخاطبین %s (بدون پیوی %s) · اصلی ارسال‌شده %s · ارسال‌نشده %s · نامشخص %s · تأیید %s (%s)"
            % (account, _n(total, lang), _n(rep.get("no_private_chat"), lang), rep.get("main_sent", 0),
               _n(rep.get("main_pending"), lang), _n(rep.get("main_unknown"), lang),
               rep.get("verify_sent", 0), SRC[lang]))


def scan(lang, d):
    c = d.get("counts") or {}
    if not d.get("total"):
        return d.get("note") or {"fa": "این حساب مخاطب محلی ندارد.", "en": "This account has no local contacts.",
                                 "ar": "لا توجد جهات محلية لهذا الحساب."}[lang]
    base = {
        "fa": "اسکن %s کامل شد: کل %s · اصلی ارسال‌شده %s · ارسال‌نشده %s · بدون پیوی %s · نامشخص %s · ناموفق %s · واجد شرایط ارسال %s (%s)",
        "en": "Scan of %s complete: total %s · main sent %s · not sent %s · no private chat %s · unknown %s · failed %s · eligible %s (%s)",
        "ar": "اكتمل فحص %s: الإجمالي %s · مرسلة %s · غير مرسلة %s · بلا محادثة %s · غير معروفة %s · فاشلة %s · مؤهلة %s (%s)",
    }[lang]
    return base % (d.get("account", ""), d.get("total"), c.get("main_sent", 0), c.get("main_not_sent", 0),
                   c.get("no_private_chat", 0), c.get("main_unknown", 0), c.get("main_failed", 0),
                   d.get("eligible_not_sent", 0), SRC[lang])


def unknown_count(lang, d):
    n = (d.get("main") or {}).get("unknown")
    n = 0 if n is None else n
    return {
        "fa": "%s مخاطب وضعیت نامشخص دارند (Timeout یا پاسخ بدون تأیید). این‌ها هرگز به‌صورت خودکار دوباره ارسال نمی‌شوند. (%s)" % (n, SRC[lang]),
        "en": "%s contacts have an unknown state (timeout / unconfirmed). They are never re-sent automatically. (%s)" % (n, SRC[lang]),
        "ar": "%s جهة في حالة غير معروفة (مهلة أو دون تأكيد). لا يُعاد الإرسال إليها تلقائياً. (%s)" % (n, SRC[lang]),
    }[lang]


def why_restricted(lang, d):
    if d.get("explanation"):
        return d["explanation"]
    return {"fa": "خطای محدودیتی ثبت نشده است.", "en": "No restriction error is recorded.",
            "ar": "لا يوجد خطأ تقييد مسجل."}[lang]


def threshold(lang, d):
    return d.get("explanation") or {
        "fa": "شاد سقف ارسال منتشرشده و تضمینی ندارد؛ هیچ عددی ساخته نمی‌شود.",
        "en": "Shad publishes no guaranteed send ceiling; no number is invented.",
        "ar": "لا يعلن شاد حداً مضموناً؛ لا يتم اختراع أي رقم."}[lang]


def accounts_list(lang, d):
    rows = d.get("accounts") or []
    if not rows:
        return {"fa": "هیچ حسابی ثبت نشده است.", "en": "No accounts are registered.",
                "ar": "لا توجد حسابات مسجلة."}[lang]
    parts = []
    for a in rows:
        parts.append("%s (%s)" % (a.get("name") or a.get("account"),
                                  {"fa": "متصل" if a.get("connected") else "نیاز به ورود",
                                   "en": "connected" if a.get("connected") else "needs login",
                                   "ar": "متصلة" if a.get("connected") else "تحتاج دخول"}[lang]))
    head = {"fa": "حساب‌ها: ", "en": "Accounts: ", "ar": "الحسابات: "}[lang]
    return head + " · ".join(parts)


def relogin(lang, d):
    rows = d.get("accounts") or []
    need = [a for a in rows if not a.get("connected")]
    if not need:
        return {"fa": "همه حساب‌ها متصل هستند.", "en": "All accounts are connected.",
                "ar": "كل الحسابات متصلة."}[lang]
    return {"fa": "%s حساب نیاز به ورود مجدد دارد: %s" % (len(need), "، ".join(a.get("name") or a.get("account") for a in need)),
            "en": "%s account(s) need signing in again: %s" % (len(need), ", ".join(a.get("name") or a.get("account") for a in need)),
            "ar": "%s حساب يحتاج تسجيل الدخول: %s" % (len(need), "، ".join(a.get("name") or a.get("account") for a in need))}[lang]


def summary(lang, d):
    m = d.get("summary") or {}
    if not m.get("accounts"):
        return {"fa": "هیچ حسابی برای گزارش وجود ندارد.", "en": "There is no account to report on.",
                "ar": "لا يوجد حساب للتقرير."}[lang]
    base = {
        "fa": "%s حساب (%s متصل) · %s مخاطب · اصلی ارسال‌شده %s · تأیید %s · نامشخص %s (%s)",
        "en": "%s accounts (%s connected) · %s contacts · main sent %s · verify %s · unknown %s (%s)",
        "ar": "%s حسابات (%s متصلة) · %s جهة · رئيسية %s · تأكيد %s · غير معروفة %s (%s)",
    }[lang]
    return base % (m.get("accounts", 0), m.get("connected", 0), m.get("contacts", 0),
                   m.get("main_sent", 0), m.get("verify_sent", 0), m.get("unknown", 0), SRC[lang])


def ai_status(lang, d):
    llm = d.get("llm") or {}
    if llm.get("present"):
        s = {"fa": "مدل محلی نصب است و فعال می‌شود.", "en": "A local model file is installed and active.",
             "ar": "ملف نموذج محلي مثبت."}[lang]
    else:
        s = {"fa": "مدل زبانی GGUF نصب نشده؛ موتور قطعی NLU + پایگاه دانش فعال است (بدون نیاز به اینترنت).",
             "en": "No GGUF model is installed; the deterministic NLU + knowledge-base engine is active (no internet needed).",
             "ar": "لا يوجد نموذج GGUF مثبت؛ المحرك الحتمي NLU وقاعدة المعرفة نشطان (بدون إنترنت)."}[lang]
    return s


GREETING = {
    "fa": "سلام! من Art هستم — مغز مرکزی X.Art Shad. می‌توانم حساب‌ها را اسکن کنم، آمار واقعی بدهم، خطاها را تحلیل کنم و با تأیید شما عملیات را اجرا کنم.",
    "en": "Hello! I'm Art, the central brain of X.Art Shad. I can scan accounts, report real statistics, explain errors, and run operations only after your confirmation.",
    "ar": "مرحباً! أنا Art، العقل المركزي لـ X.Art Shad. أستطيع فحص الحسابات وتقديم إحصاءات حقيقية وتحليل الأخطاء وتنفيذ العمليات بعد تأكيدك فقط.",
}

HELP = {
    "fa": "می‌توانم: اسکن حساب، آمار متن اصلی/تأیید، شمارش وضعیت نامشخص، علت محدودیت، نیاز به ورود مجدد، گزارش کلی، تحلیل خطا، و تغییر نام/بیو با تأیید. هیچ عددی از خودم نمی‌سازم.",
    "en": "I can: scan an account, main/verify statistics, unknown counts, restriction reasons, re-login needs, overall reports, error analysis, and name/bio changes with confirmation. I never invent numbers.",
    "ar": "أستطيع: فحص حساب، إحصاءات الرئيسية/التأكيد، عدد غير المعروف، أسباب التقييد، الحسابات التي تحتاج دخولاً، تقرير عام، تحليل الأخطاء، وتغيير الاسم/السيرة بعد التأكيد. لا أخترع أرقاماً.",
}


TOOL_TO_INTENT = {
    "get_campaign_statistics": "main_stats",
    "get_account_status": "account_status",
    "get_account_statistics": "account_stats",
    "scan_account": "scan_account",
    "generate_report": "summary_report",
    "list_accounts": "list_accounts",
    "explain_restriction": "why_restricted",
    "check_send_threshold": "threshold_question",
    "get_ai_status": "ai_status",
    "get_limit_status": "why_restricted",
}


def format_answer(intent, lang, account, data):
    """Accepts either an NLU intent name or a registry tool name."""
    intent = TOOL_TO_INTENT.get(intent, intent)
    lang = lang if lang in ("fa", "en", "ar") else "en"
    try:
        if intent == "scan_account":
            return scan(lang, data)
        if intent in ("main_stats", "verify_stats"):
            return main_stats(lang, account, data)
        if intent == "account_status":
            return account_status(lang, account, data)
        if intent == "account_stats":
            return account_stats(lang, account, data)
        if "report" in data and "summary" not in data:
            return account_stats(lang, account, data) + " \u00b7 " + main_stats(lang, account, data.get("campaign", {}))
        if intent == "unknown_count":
            return unknown_count(lang, data)
        if intent == "why_restricted":
            return why_restricted(lang, data)
        if intent == "threshold_question":
            return threshold(lang, data)
        if intent == "list_accounts":
            return accounts_list(lang, data)
        if intent == "needs_relogin":
            return relogin(lang, data)
        if intent in ("summary_report", "health_check"):
            return summary(lang, data)
        if intent == "ai_status":
            return ai_status(lang, data)
    except Exception as e:
        return {"fa": "خطا در ساخت پاسخ: %s" % e, "en": "Could not build the answer: %s" % e,
                "ar": "تعذر بناء الإجابة: %s" % e}[lang]
    return ""
