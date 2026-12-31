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
from . import accounts as account_ops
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
_ACCOUNT_INTENTS = {
    "add_account": "add_account",
    "login_account": "login_account",
    "import_account": "import_account",
    "select_account": "select_account",
    "open_account": "open_account",
    "account_details": "account_details",
    "remove_account": "remove_account",
    "reconnect_account": "reconnect_account",
    "default_profile": "update_default_profile",
}


_INTENTS = [
    ("greeting", ["سلام", "درود", "هی", "hello", "hi", "hey", "مرحبا", "السلام", "اهلا", "أهلا"]),
    ("help", ["راهنما", "کمک", "چه کاری", "چیکار", "چی کار", "چی بلدی", "چه بلدی",
             "help", "what can you", "مساعدة", "ماذا تستطيع", "ماذا تفعل"]),
    ("stop_job", ["توقف", "متوقف", "لغو", "stop", "cancel", "halt", "اوقف", "إيقاف", "الغاء"]),
    ("account_status", ["وضعیت حساب", "حساب دومم", "حساب اولم", "حسابم", "حسابمو",
                        "وضعیت اکانت", "وضعیتش", "وضعیتشون", "وضعیتشون چیه",
                        "وضعیت همین اکانت", "وضعیت این اکانت", "وضعیت این حساب",
                        "وضعیت اکانتم", "حالش", "حالشون",
                        "account status", "its status", "their status",
                        "حالة الحساب", "وضعه", "حالة هذا الحساب"]),
    ("list_accounts", ["اکانت‌ها رو لیست", "اکانتم رو ببینم", "چند حساب دارم", "همه حساب‌ها رو نشون", "اکانت‌هام", "اکانتهام", "اکانت هام", "اکانت‌هایم", "اکانت هایم",
                       "حساب‌هام", "حسابهام", "حساب‌ها", "حسابها", "لیست اکانت", "لیست حساب",
                       "my accounts", "list accounts", "show accounts", "show my accounts",
                       "accounts list", "حساباتي", "حساباتى", "اعرض الحسابات", "قائمة الحسابات",
                       "accounts"]),
    ("compare_accounts", ["مقایسه حساب", "مقایسه اکانت", "compare accounts", "compare the accounts", "compare", "مقايسه", "مقارنة", "قارن"]),
    ("errors_today", ["خطاهای امروز", "خطاها", "errors", "اخطاء", "أخطاء", "مشکلات"]),
    ("duplicate_check", ["تکراری", "تكراري", "تكرارات", "duplicate", "مكرر", "تکراری‌ها"]),
    ("verify_stats", ["متن تأیید", "متن تایید", "تایید", "تأیید", "verify", "confirmation",
                      "تأكيد", "تاكيد"]),
    ("show_texts", ["متن اصلی رو نشون بده", "متن اصلی را نشان بده", "متن اصلی چیه", "متن اصلی چیست",
                    "متن تایید رو نشون", "متن تأیید رو نشون", "متن تأیید چیه", "متن تایید چیه",
                    "متن‌ها رو نشون", "متن ها رو نشون", "show the main text", "show the verify text",
                    "show the texts", "اعرض النص الرئيسي"]),
    ("set_text", ["متن اصلی این کمپین رو تغییر بده", "متن اصلی رو تغییر بده", "متن اصلی را تغییر بده",
                  "متن اصلی این کمپین را عوض کن", "متن اصلی رو عوض کن", "متن اصلی رو ذخیره کن",
                  "متن اصلی را ذخیره کن", "متن اصلی رو ویرایش کن", "متن تایید رو تغییر بده",
                  "متن تأیید رو تغییر بده", "متن تأیید را تغییر بده", "متن تأیید رو ویرایش کن",
                  "متن تایید رو ویرایش کن", "متن تأیید رو ذخیره کن", "متن تایید رو ذخیره کن",
                  "change the main text", "edit the main text", "save the main text",
                  "change the verify text", "edit the verify text", "edit confirmation text"]),
    ("main_stats", ["متن اصلی", "متن اصلي", "main message", "main text", "الرسالة الرئيسية", "الرئيسية",
                    "وضعیت ارسال", "ارسال ها", "ارسالهای امروز", "ارسال های امروز",
                    "delivery status", "sent today", "حالة الإرسال"]),
    ("refresh_stats", ["بروزرسانی آمار", "به‌روزرسانی آمار", "بروزرسانی وضعیت", "به روز رسانی امار",
                       "آپدیت آمار", "update stats", "refresh stats", "تحديث الإحصاءات", "تحديث الإحصاء"]),
    ("delivery_remaining", ["باقی‌مانده", "باقی مانده", "باقی مونده", "باقیمانده", "چه کسانی باقی",
                            "remaining contacts", "who is remaining", "who is left", "who remains",
                            "remaining", "المتبقي", "من تبقّى", "من تبقى"]),
    ("delivery_main_check", ["بررسی وضعیت اصلی", "بررسی اصلی", "اصلی رو بررسی", "وضعیت اصلی",
                             "check the main", "main status", "فحص الرئيسية"]),
    ("prepare_send", ["آماده‌سازی ارسال", "اماده سازی ارسال", "ارسال رو آماده", "آماده کن ارسال",
                      "prepare sending", "prepare send", "تحضير الإرسال"]),
    ("campaign_report", ["گزارش کمپین", "گزارش کامل", "campaign report", "تقرير الحملة"]),
    ("engine_status", ["وضعیت موتور", "وضعیت هوش", "engine status", "حالة المحرك"]),
    ("account_check", ["بررسی کامل حساب", "بررسی کامل", "چک کامل حساب", "بررسی ۱۵ گامی", "بررسی پانزده گام",
                       "full account check", "check the account fully", "فحص كامل الحساب"]),
    ("active_account", ["اکانت فعال", "حساب فعال", "اکانت فعلی", "active account", "الحساب النشط"]),
    ("campaign_stats", ["آمار", "امار", "گزارش", "stats", "report", "statistics", "إحصائ", "احصائ", "تقرير"]),
    ("prepare_verify", ["متن تأیید رو آماده", "متن تأیید آماده", "نص التأكيد", "آماده کن", "اماده کن", "prepare", "جهز", "جهّز", "حضّر", "حضر"]),
    ("prepare_campaign", ["کمپین جدید", "کمپین", "campaign", "حملة", "حمله", "حملة جديدة"]),
    ("set_name", ["اسم من", "نام من", "my name", "اسمي", "اسمى"]),
    # --- app control (executed through the Dart service layer)
    ("theme_dark", ["تاریک کن", "تیره کن", "دارک", "dark mode", "make it dark", "وضع داكن", "داكن",
                    "شب شه", "شب بشه", "حالت شب", "تم شب", "dark", "night mode"]),
    ("theme_light", ["روشن کن", "تم روشن", "لایت", "light mode", "make it light", "فاتح", "وضع فاتح",
                     "روز شه", "روز بشه", "حالت روز", "تم روز", "light"]),
    ("lang_fa", ["فارسی کن", "زبان فارسی", "switch to persian", "farsi", "بالفارسية"]),
    ("lang_ar", ["عربی کن", "زبان عربی", "switch to arabic", "بالعربية"]),
    ("lang_en", ["انگلیسی کن", "زبان انگلیسی", "به انگلیسی", "switch to english", "بالإنجليزية"]),
    ("font_bigger", ["فونت رو بزرگ کن", "فونت بزرگ‌تر", "متن رو بزرگ کن", "فونت را بزرگ کن",
                     "bigger font", "increase font", "larger text"]),
    ("font_smaller", ["فونت رو کوچک کن", "فونت کوچک‌تر", "متن رو کوچک کن", "فونت را کوچک کن",
                      "smaller font", "decrease font", "smaller text"]),
    ("font_normal", ["فونت پیش‌فرض", "فونت عادی", "سایز فونت پیش‌فرض", "default font", "normal font"]),
    ("notif_off", ["اعلان‌ها رو خاموش", "اعلان رو خاموش", "notifications off", "mute notifications", "أوقف الإشعارات"]),
    ("notif_on", ["اعلان‌ها رو روشن", "اعلان رو روشن", "notifications on", "شغّل الإشعارات"]),
    ("motion_reduce", ["افکت ها رو کم", "افکت‌ها رو کم", "انیمیشن رو کم", "انیمیشن کمتر", "انیمیشن ها رو کمتر", "کم کردن انیمیشن",
                       "reduce motion", "less animation", "reduce animations", "animations off",
                       "قلل الحركة", "تقليل الحركة"]),
    ("reset_theme", ["ظاهر پیش‌فرض", "تم پیش‌فرض", "default theme", "reset theme", "المظهر الافتراضي"]),
    ("open_ai", ["بخش ai", "بخش هوش مصنوعی", "تب هوش مصنوعی", "بخش مدل", "open ai", "open the ai tab", "افتح الذكاء"]),
    ("open_settings", ["تنظیمات رو باز", "برو تنظیمات", "بخش تنظیمات", "صفحه تنظیمات", "open settings", "افتح الإعدادات"]),
    ("open_accounts", ["حساب‌ها رو باز", "اکانت‌ها رو باز", "صفحه حساب‌ها", "صفحه اکانت‌ها",
                      "open accounts", "افتح الحسابات"]),
    ("replay_intro", ["معرفی رو دوباره", "دوباره معرفی", "معرفی رو نشون", "پخش دوباره معرفی", "replay intro", "أعد المقدمة"]),
    ("default_profile", ["اسم پیش‌فرض", "نام پیش‌فرض", "بیو پیش‌فرض", "بیوی پیش‌فرض",
                         "بیوگرافی پیش‌فرض", "اطلاعات پیش‌فرض", "پروفایل پیش‌فرض",
                         "default profile", "default name", "default bio",
                         "الاسم الافتراضي", "السيرة الافتراضية", "البيو الافتراضي"]),
    ("account_profile", ["اسم و بیو", "نام و بیو", "بیوش", "بیو حساب", "بیو", "bio",
                         "الاسم والسيرة", "نبذة"]),
    # --- account lifecycle (stage E): the fast layer still answers these; the
    # model is used for free-form phrasing of the same requests.
    ("add_account", ["اکانت اضاف کن", "اکانت اضاف", "اکاونت جدید", "حساب جدید بساز",
                        "اکانت جدید", "اکانت اضافه", "حساب جدید", "حساب اضافه", "اکانت نو",
                     "یه اکانت اضافه", "یک اکانت اضافه", "add account", "new account",
                     "add an account", "حساب جديد", "إضافة حساب", "اضف حساب"]),
    ("login_account", ["ورود کن", "لاگین", "وارد شو", "وارد حساب", "ورود به حساب",
                       "login", "log in", "sign in", "سجل الدخول", "تسجيل الدخول"]),
    ("import_account", ["ایمپورت", "وارد کردن حساب", "import account", "استيراد حساب"]),
    ("select_account", ["انتخاب کن", "انتخاب حساب", "سوییچ", "سوئیچ", "select account",
                        "switch account", "switch to", "اختر الحساب", "بدل الحساب"]),
    ("open_account", ["باز کن", "بازکردن حساب", "برو داخل", "داخل اکانت", "open account",
                      "open the account", "افتح الحساب"]),
    ("account_details", ["مشخصات", "جزئیات حساب", "پروفایل حساب", "پروفایل", "اطلاعات حساب", "details", "account info",
                         "تفاصيل الحساب", "معلومات الحساب"]),
    ("remove_account", ["حذف حساب", "اکانت رو حذف", "حساب رو حذف", "پاک کن حساب", "remove account",
                        "delete account", "احذف الحساب", "حذف الحساب",
                        "حذف کن", "حذفش", "پاکش", "بردار", "برداشتن", "حذفش کن",
                        "delete it", "remove it", "احذفه", "امسح"]),
    ("reconnect_account", ["اتصال مجدد", "دوباره وصل", "وصلش کن", "درستش کن",
                           "اتصالش رو درست", "reconnect", "reconnect account", "fix the connection",
                           "repair the connection", "إعادة الاتصال", "اعد الاتصال", "صلح الاتصال",
                           "اتصال این اکانت", "اتصال این حساب", "اتصال اکانت"]),
    ("ai_status", ["وضعیت هوش مصنوعی", "هوش مصنوعی", "وضعیت مدل", "ai status", "model status",
                   "حالة الذكاء"]),
    # --- brain-specific questions
    ("scan_account", ["اسکن کن", "اسکن اکانت", "scan the account", "scan account", "افحص الحساب", "فحص الحساب"]),
    ("unknown_count", ["نامشخص", "unknown", "غير معروف", "غير مؤكد"]),
    ("why_restricted", ["چرا محدود", "چرا محدود ش", "محدود شد", "علت محدودیت", "مشکل محدودیت", "چرا بلاک",
                        "why restricted", "why blocked", "why was it blocked",
                        "why is this account", "why is it restricted", "why this account",
                        "لماذا محظور", "لماذا هذا الحساب"]),
    ("threshold_question", ["چند ارسال", "چندتا ارسال", "چند تا ارسال", "چند پیام", "سقف ارسال", "how many messages", "how many sends", "كم رسالة"]),
    ("needs_relogin", ["نیاز به ورود", "نیازمند ورود", "حساب‌های نیازمند", "ورود مجدد",
                       "relogin", "re-login", "need re-login", "needs a re-login",
                       "accounts that need", "تحتاج تسجيل الدخول", "إعادة تسجيل"]),
    ("health_check", ["سالم", "سلامت", "سلامت سیستم", "health", "healthy", "فحص النظام", "الصحة"]),
    ("summary_report", ["گزارش کلی", "خلاصه آمار", "خلاصه بده", "summary report", "overall report", "ملخص", "تقرير عام"]),
]


# ---------------------------------------------------------------- composites
# Verb × object understanding for account commands. This is the *fallback* layer:
# the model handles free phrasing first; these rules exist so the app still
# understands "اکانت دوم رو پاک کن" and "delete account 3" with no model installed.
_ACC_NOUNS = {"اکانت", "اکانتم", "اکانتها", "اکانتهام", "اکونت", "حساب", "حسابم",
              "حسابها", "حسابهام", "account", "accounts", "profile", "الحساب", "حسابي"}

_ACC_VERBS = [
    ("remove_account", {"حذف", "پاک", "پاکش", "remove", "delete", "drop", "احذف", "امسح"}),
    ("add_account", {"اضافه", "بساز", "جدید", "add", "new", "create", "اضف", "انشئ"}),
    ("login_account", {"ورود", "لاگین", "وارد", "login", "signin", "دخول", "سجل"}),
    ("reconnect_account", {"وصل", "اتصال", "درست", "اصلاح", "reconnect", "fix", "repair"}),
    ("account_details", {"مشخصات", "جزئیات", "اطلاعات", "پروفایل", "details", "info",
                         "profile", "تفاصيل", "معلومات"}),
    ("open_account", {"باز", "بازکن", "open", "افتح"}),
    ("select_account", {"انتخاب", "سوییچ", "سوئیچ", "برو", "select", "switch", "choose",
                        "اختر", "بدل", "goto"}),
]


_ALL_SCOPE = {"همه", "همشون", "همه‌شون", "کل", "تمام", "کلشون", "all", "every",
              "everything", "كل", "جميع", "الجميع"}
_STAT_WORDS = {"آمار", "امار", "گزارش", "وضعیت", "خلاصه", "خلاصه‌شون", "stats",
               "report", "statistics", "summary", "تقرير", "إحصائ", "احصائ", "وضع"}


def _composite_intent(t):
    """(intent, confidence) from a verb+object reading, or None."""
    words = set(t.split())
    if (words & _ALL_SCOPE) and (words & _STAT_WORDS):
        return "summary_report", 0.8
    if (words & _ALL_SCOPE) and (words & {"ارسال", "پیام", "send", "messages", "رسائل"}):
        return "summary_report", 0.78
    if not (words & _ACC_NOUNS):
        return None
    for intent, verbs in _ACC_VERBS:
        if words & verbs:
            return intent, 0.78
    return None


_SEQ_CONNECTOR = re.compile(
    r"\s*(?:،|,)?\s*(?:و\s*بعد\s*از\s*(?:اون|آن|این|ش)?|و\s*بعدش|و\s*بعد|بعد\s*از\s*اون|بعدش|"
    r"سپس|و\s*سپس|بعد\s*از\s*اینکه\s*که|then|and\s+then|after\s+that|ثم|وبعد|ومن\s*ثم|"
    r"(?:^|\s)بعد(?:\s|$))\s*",
    re.I)



# An intent about an account/connection is only believed when the sentence
# actually mentions one. Otherwise «قهوه درست کن» would count as "fix the
# connection"; the words alone are never enough.
_NOUN_GUARD = {
    "reconnect_account": {"اکانت", "حساب", "اتصال", "وصل", "account", "connection", "connect",
                          "الحساب", "حسابي"},
    "account_details": {"اکانت", "حساب", "account", "الحساب", "پروفایل", "profile"},
    "open_account": {"اکانت", "حساب", "account", "الحساب"},
    "remove_account": {"اکانت", "حساب", "account", "الحساب"},
}

# «دومی رو باز کن» / "open the second one" name their target without the noun:
# an ordinal, a deixis word or an explicit number is a reference too.
_REF_WORDS = {"اول", "اولی", "اولین", "دوم", "دومی", "دومین", "سوم", "سومی", "سومین",
              "چهارم", "چهارمی", "پنجم", "پنجمی", "آخر", "آخرین", "قبلی", "همین", "این",
              "همون", "الاول", "الأول", "الثاني", "الثانى", "الثاني", "الأخير", "السابق",
              "هذا", "هذه", "النفس", "one", "two", "three", "first", "second", "third",
              "last", "previous", "same", "this", "that", "current"}


def _names_account(text, rows):
    """Does the sentence actually point at an account (ordinal, name, number)?"""
    t = normalize_text(text)
    if not t:
        return False
    if re.search(r"\d", t):
        return True
    words = set(t.split())
    if words & {normalize_text(w) for w in (account_ops.THIS | account_ops.PREVIOUS | account_ops.LATEST)}:
        return True
    for w in account_ops.ORDINALS:
        if re.search(r"(^|\s)%s(\s|$)" % re.escape(normalize_text(w)), t):
            return True
    for a in rows or []:
        for f in (a.get("account"), a.get("name"), a.get("username"), a.get("phone_mask")):
            if f and normalize_text(str(f)) in t:
                return True
    return False


def split_clauses(text):
    """Split a compound sentence into ordered clauses.

    Only explicit *sequencing* connectors count («و بعد», «سپس», "and then",
    «ثم» …). A plain «و» is not enough — «اکانت اول و دوم» is one request, not a
    chain. Returns [] when the sentence is not compound.
    """
    raw = (text or "").strip()
    if not raw:
        return []
    parts = [p.strip(" .،,") for p in _SEQ_CONNECTOR.split(raw) if p and p.strip(" .،,")]
    if len(parts) >= 2:
        return parts
    # No sequencing word: a comma or «و» still joins two real requests
    # («…رو باز کن، وضعیتش رو بگو»). Both sides must carry an intent, otherwise
    # the sentence is one request and stays whole.
    loose = [p.strip(" .،,") for p in re.split(r"\s*(?:،|,|;|\bو\b)\s+|\s+و\s+", raw)
             if p and p.strip(" .،,")]
    if len(loose) < 2:
        return []
    known = sum(1 for p in loose if parse_intent(p)[0] not in ("unknown", "unresolved"))
    if known < 2:
        return []
    return loose


_SHOW_WORDS = ("نشون", "نشان", "ببینم", "چیه", "چیست", "چی هست", "محتوا",
               "show", "what is", "what's", "display")


def _asks_to_show_text(text):
    """True when the sentence asks to read a text, not to measure it."""
    t = normalize_text(text)
    if not t or ("متن" not in t and "text" not in t):
        return False
    if any(w in t for w in ("وضعیت", "آمار", "چند", "تعداد", "گزارش", "stats", "count")):
        return False
    return any(w in t for w in _SHOW_WORDS)


def parse_intent(text, names=()):
    """Offline keyword intent parser. Returns (intent, confidence).

    `names` are the live account names/usernames: a sentence that names an
    account is understood even when it does not use the word "account"
    («Sara رو باز کن»). Nothing is guessed — the names come from the registry.
    """
    t = normalize_text(text)
    if not t:
        return "unknown", 0.0
    best, best_score, best_hits, best_key_len = "unknown", 0.0, 0, 0
    for intent, keys in _INTENTS:
        matched = []
        for k in keys:
            nk = normalize_text(k)
            if not nk:
                continue
            if nk.isascii() and len(nk) <= 4:
                # "hi" must not match inside "this"
                if re.search(r"(^|[^a-z])%s([^a-z]|$)" % re.escape(nk), t):
                    matched.append(nk)
            elif nk in t:
                matched.append(nk)
        if not matched:
            continue
        # Longer, more specific phrases beat short generic ones ("گزارش کلی" > "گزارش").
        score = sum(len(k) for k in matched)
        if score > best_score:
            best, best_score, best_hits = intent, score, len(matched)
            best_key_len = max(len(k) for k in matched)
    conf = (min(0.55 + 0.12 * best_hits + min(best_score, 200) / 1000.0, 0.97)
            if best_hits else 0.3)
    composite = _composite_intent(t)
    decisive_phrase = best_key_len >= 8
    if composite and (best_hits == 0 or conf < 0.6
                      or (conf < 0.72 and not decisive_phrase)
                      or composite[0] == "summary_report"):
        return composite
    if best_hits == 0:
        return "unknown", 0.3
    need = None if best == "remove_account" else _NOUN_GUARD.get(best)
    if need:
        words = set(t.split())
        has_noun = (any(n in t for n in need) or bool(words & _REF_WORDS)
                    or any(f and normalize_text(str(f)) in t for f in names))
        if not has_noun:
            return ("unknown", 0.3) if composite is None else composite
    return best, conf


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


_DELIVERY_INTENTS = {"refresh_stats", "delivery_remaining", "delivery_main_check",
                     "prepare_send", "campaign_report", "account_check"}
_TEXT_INTENTS = {"show_texts", "set_text"}


class CampaignAgent:
    """Assistant 01 — Campaign Intelligence, backed by the Sentinel brain."""

    def __init__(self, db, store=None):
        self.db = db
        self.sentinel = Sentinel(db, store) if store is not None else None
        self.store = store

    def dashboard(self, account):
        """Account dashboard. When the account has campaigns, the per-contact
        delivery engine is the source of truth: its numbers are the ones that can
        be proven row by row, so they win over any aggregate counter."""
        base = self.db.get_dashboard_counts(account)
        try:
            from . import delivery
            rows = self.db.conn.execute(
                "SELECT id FROM campaigns WHERE account=? ORDER BY id DESC LIMIT 5", (account,)).fetchall()
            if rows:
                camps = []
                for r in rows:
                    st = delivery.stats(self.db, r["id"])
                    camps.append({"id": r["id"],
                                  "main": delivery._kind_block(self.db, r["id"], "main"),
                                  "verify": delivery._kind_block(self.db, r["id"], "verify"),
                                  "reach": st["by_reach"], "duplicates": st["duplicates"],
                                  "last_refresh": st["last_refresh"]})
                base["campaigns"] = camps
                base["source"] = "delivery_engine"
                main_block = camps[0]["main"]
                base["delivery"] = {
                    "main_sent": main_block["sent"],
                    "main_confirmed": main_block["confirmed"],
                    "main_remaining": main_block["remaining"],
                    "main_unknown": main_block["unknown"],
                    "main_failed": main_block["failed"],
                    "verify_sent": camps[0]["verify"]["sent"],
                    "verify_awaiting": camps[0]["verify"]["awaiting"],
                }
        except Exception:
            pass
        return base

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
    "font_bigger": {"type": "set_font_scale", "value": "1.2"},
    "font_smaller": {"type": "set_font_scale", "value": "0.9"},
    "font_normal": {"type": "set_font_scale", "value": "1.0"},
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


    _TEXT_VERIFY_WORDS = ("تأیید", "تایید", "تاييد", "تأييد", "verify", "confirmation")

    @staticmethod
    def _text_kind(sentence):
        # Only the instruction counts: the body itself may contain «تأیید کنید».
        instr = (sentence or "").split(":", 1)[0].split("：", 1)[0]
        low = instr.lower()
        if any(w in low for w in Art._TEXT_VERIFY_WORDS):
            return "verify"
        if any(w in low for w in ("اصلی", "main")):
            return "main"
        return ""

    @staticmethod
    def _text_body(sentence):
        """The new text the user dictated, if they dictated one.

        Supported shapes: after a colon, inside «...» or "...", or after "به".
        Anything else returns "" and Art asks for the text instead of guessing.
        """
        s = (sentence or "").strip()
        for opener, closer in (("«", "»"), ("\u201c", "\u201d"), ('"', '"'), ("'", "'")):
            i = s.find(opener)
            if i >= 0:
                j = s.find(closer, i + 1)
                if j > i + 1:
                    return s[i + 1:j].strip()
        for sep in (":", "："):
            if sep in s:
                after = s.split(sep, 1)[1].strip()
                if after:
                    return after
        for token in (" به ", " becomes ", " to "):
            if token in s:
                after = s.split(token, 1)[1].strip()
                if after and len(after) > 4:
                    return after
        return ""

    def _text_command(self, intent, acc, text, lang, conf, request_id):
        """Show or change the campaign text through the real tools.

        Nothing is written before the user sees the preview and confirms; a
        sentence with no new text only asks for it.
        """
        fa = lang != "en"
        kind = self._text_kind(text)
        tail = text.split(":", 1)[1].strip() if ":" in text else (
            text.split("：", 1)[1].strip() if "：" in text else "")
        if intent == "show_texts":
            try:
                res = self.tools.call("get_campaign_texts", {"account": acc}, acc)
            except ToolError as e:
                msg = ("برای این حساب کمپینی ثبت نشده است؛ اول کمپین و متن‌ها را بساز."
                       if e.code == "NO_CAMPAIGN" else e.message)
                return self._art_payload(request_id, lang, intent, conf, msg,
                                         data={"ok": False, "error": e.code}, tool="get_campaign_texts")
            data = res.get("data") or {}
            t = data.get("texts") or {}
            main = t.get("main") or {}
            ver = t.get("verify") or {}
            def block(label, item):
                if not item.get("present"):
                    return "%s: ثبت نشده" % label
                return "%s (نسخهٔ %s، %s نویسه):\n%s" % (
                    label, item.get("version", 0), len(item.get("body") or ""), item.get("body"))
            reply = (block("متن اصلی", main) + "\n\n" + block("متن تأیید", ver)) if fa else (
                block("Main", main) + "\n\n" + block("Verify", ver))
            return self._art_payload(request_id, lang, intent, conf, reply,
                                     data={"tool": "get_campaign_texts", "tool_data": data,
                                           "executed": False}, tool="get_campaign_texts")

        # set_text
        if not kind:
            reply = ("متن اصلی یا متن تأیید را می‌گویی؟" if fa
                     else "Do you mean the main text or the verification text?")
            return self._art_payload(request_id, lang, intent, conf, reply,
                                     data={"ok": False, "reason": "kind_unknown"})
        body = tail or self._text_body(text)
        if not body:
            reply = (("متن جدید %s را بنویس؛ مثلاً: متن اصلی این کمپین رو تغییر بده: <متن جدید>." %
                      ("اصلی" if kind == "main" else "تأیید")) if fa else
                     ("Send the new %s text, e.g. 'change the main text: <new text>'." %
                      ("main" if kind == "main" else "verification")))
            return self._art_payload(request_id, lang, intent, conf, reply,
                                     data={"ok": False, "reason": "body_missing", "kind": kind})
        try:
            res = self.tools.call("set_campaign_text",
                                  {"account": acc, "kind": kind, "body": body, "dry_run": True}, acc)
        except ToolError as e:
            return self._art_payload(request_id, lang, intent, conf, e.message,
                                     data={"ok": False, "error": e.code}, tool="set_campaign_text")
        data = res.get("data") or {}
        pv = data.get("preview") or {}
        same = bool(data.get("same_as_current"))
        if same:
            reply = ("این متن با نسخهٔ فعال یکی است؛ چیزی برای ذخیره نیست." if fa
                     else "This is identical to the active version; nothing to save.")
            return self._art_payload(request_id, lang, intent, conf, reply,
                                     data={"tool_data": data, "executed": False},
                                     tool="set_campaign_text")
        label = ("متن اصلی" if kind == "main" else "متن تأیید")
        reply = (("پیش‌نمایش %s — نسخهٔ %s (فعلی: %s)، %s نویسه:\n%s\n\nذخیره شود؟" % (
                    label, pv.get("next_version", 0), pv.get("current_version", 0),
                    pv.get("chars", 0), pv.get("body", ""))) if fa else
                 ("%s preview — version %s (current %s), %s chars:\n%s\n\nSave it?" % (
                    ("Main text" if kind == "main" else "Verification text"),
                    pv.get("next_version", 0), pv.get("current_version", 0),
                    pv.get("chars", 0), pv.get("body", ""))))
        token = "art-" + uuid.uuid4().hex[:8]
        self._pending[token] = {
            "tool": "set_campaign_text",
            "args": {"account": acc, "kind": kind, "body": body, "dry_run": False, "confirm": True},
            "account": acc, "lang": lang, "kind": kind,
            "intent": intent,
        }
        self.memory.short["pending"] = token
        return self._art_payload(request_id, lang, intent, conf, reply,
                                 data={"tool_data": data, "pending": True, "kind": kind},
                                 requires=True, token=token, tool="set_campaign_text")

    def _delivery_command(self, intent, acc, lang, conf, request_id):
        """Run one campaign command through the tool registry and report the result.

        The reply is built only from what the tool returned. With no campaign or no
        account the answer says exactly that instead of inventing numbers.
        """
        fa = lang != "en"
        if intent == "account_check":
            tool, args = "account_check", {"account": acc}
        elif intent == "refresh_stats":
            tool, args = "refresh_campaign_stats", {"account": acc}
        elif intent == "delivery_remaining":
            tool, args = "get_delivery_queue", {"account": acc, "kind": "main", "limit": 20}
        elif intent == "delivery_main_check":
            tool, args = "get_campaign_report", {"account": acc}
        elif intent == "prepare_send":
            tool, args = "prepare_campaign_send", {"account": acc, "kind": "main"}
        else:
            tool, args = "get_campaign_report", {"account": acc}
        try:
            res = self.tools.call(tool, args, acc)
        except ToolError as e:
            msg = e.message
            if e.code == "NO_CAMPAIGN":
                msg = ("برای این حساب هنوز کمپینی ثبت نشده است؛ اول متن اصلی و متن تأیید را ذخیره کن."
                       if fa else "No campaign exists for this account yet; save the main and confirmation texts first.")
            return self._art_payload(request_id, lang, intent, conf, msg,
                                     data={"tool": tool, "ok": False, "error": e.code},
                                     tool=tool)
        data = res.get("data") or {}
        if tool == "refresh_campaign_stats":
            main = data.get("main") or {}
            ver = data.get("verify") or {}
            reply = (("بازخوانی انجام شد. اصلی: %s ارسال موفق، %s باقی‌مانده، %s تأییدشده، %s نامشخص. "
                      "تأیید: %s ارسال‌شده، %s در انتظار. %s مورد نیاز به تصمیم دارد.") % (
                main.get("sent", 0), main.get("remaining", 0), main.get("confirmed", 0),
                main.get("unknown", 0), ver.get("sent", 0), ver.get("awaiting", 0),
                data.get("needs_review", 0))) if fa else (
                ("Refreshed. Main: %s delivered, %s remaining, %s confirmed, %s unknown. "
                 "Confirmation: %s sent, %s awaiting. %s need a decision.") % (
                    main.get("sent", 0), main.get("remaining", 0), main.get("confirmed", 0),
                    main.get("unknown", 0), ver.get("sent", 0), ver.get("awaiting", 0),
                    data.get("needs_review", 0)))
        elif tool == "account_check":
            st = data.get("stats") or {}
            reply = (("بررسی ۱۵ گامی انجام شد و گزارش ذخیره شد. کل %s، تحویل اصلی %s، باقی‌مانده %s، "
                      "تأییدشده %s، ناموفق %s، نامشخص %s، غیرقابل‌دسترس %s. "
                      "سابقه سرویس بررسی نشد." if "server_history" in (data.get("needs_check") or []) else
                      "بررسی ۱۵ گامی با سابقه سرویس انجام شد. کل %s، تحویل اصلی %s، باقی‌مانده %s، "
                      "تأییدشده %s، ناموفق %s، نامشخص %s، غیرقابل‌دسترس %s.") % (
                st.get("total", 0), st.get("main_delivered", 0), st.get("main_remaining", 0),
                st.get("confirmed", 0), st.get("failed", 0), st.get("unknown", 0),
                st.get("unreachable", 0))) if fa else (
                ("The fifteen-step check finished and the report was saved. Total %s, main delivered %s, "
                 "remaining %s, confirmed %s, failed %s, unknown %s, unreachable %s. "
                 "Service history was not checked." if "server_history" in (data.get("needs_check") or []) else
                 "The fifteen-step check ran with the service history. Total %s, main delivered %s, "
                 "remaining %s, confirmed %s, failed %s, unknown %s, unreachable %s.") % (
                    st.get("total", 0), st.get("main_delivered", 0), st.get("main_remaining", 0),
                    st.get("confirmed", 0), st.get("failed", 0), st.get("unknown", 0),
                    st.get("unreachable", 0)))
        elif tool == "get_delivery_queue":
            n = data.get("count", 0)
            reply = (("در صف اجرای بعدی %s نفر هستند و بقیه وارد نمی‌شوند." % n) if fa
                     else ("%s people are in the next queue; nobody else is included." % n))
        elif tool == "prepare_campaign_send":
            if data.get("blocked"):
                reply = (("آماده‌سازی ممکن نیست: محدودیت رسمی فعال است (%s)." % data.get("reason", ""))
                         if fa else ("Cannot prepare: an official limit is active (%s)." % data.get("reason", "")))
            else:
                reply = (("آماده شد: %s نفر واجد شرایط از %s بدهی. برای شروع باید تأیید کنی." % (
                    data.get("count", 0), data.get("owed", 0))) if fa else
                    ("Prepared: %s eligible of %s owed. Confirm to start." % (
                        data.get("count", 0), data.get("owed", 0))))
        else:
            main = data.get("main") or {}
            ver = data.get("verify") or {}
            reply = (("گزارش کمپین: اصلی %s موفق، %s باقی‌مانده، %s ناموفق، %s نامشخص، %s فاقد امکان ارسال. "
                      "تأیید: %s ارسال، %s در انتظار. تکراری: %s.") % (
                main.get("sent", 0), main.get("remaining", 0), main.get("failed", 0),
                main.get("unknown", 0), main.get("unreachable", 0), ver.get("sent", 0),
                ver.get("awaiting", 0), data.get("duplicates", 0))) if fa else (
                ("Campaign report: main %s delivered, %s remaining, %s failed, %s unknown, %s unreachable. "
                 "Confirmation: %s sent, %s awaiting. Duplicates: %s.") % (
                    main.get("sent", 0), main.get("remaining", 0), main.get("failed", 0),
                    main.get("unknown", 0), main.get("unreachable", 0), ver.get("sent", 0),
                    ver.get("awaiting", 0), data.get("duplicates", 0)))
        if acc:
            self.memory.remember_tool(tool, data, acc)
        token = ""
        if data.get("requires_confirmation"):
            token = "art-" + uuid.uuid4().hex[:8]
            self._pending[token] = {"action": data.get("plan"), "intent": intent}
        return self._art_payload(request_id, lang, intent, conf, reply,
                                 data={"tool_data": data, "tool": tool,
                                       "executed": tool == "refresh_campaign_stats"},
                                 requires=bool(data.get("requires_confirmation")),
                                 token=token, tool=tool)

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
        self.memory = ArtMemory(store)
        self.tools = build_registry(db, store,
                                    {"sentinel": self.sentinel, "insight": self.insight,
                                     "guardian": self.guardian},
                                    accounts_provider,
                                    operation_status=operation_status,
                                    memory=self.memory,
                                    active_account=lambda: self.memory.short.get("last_account", ""))
        from .local_engine import LocalEngine
        from .llm import ModelManager
        from .llm_brain import MotherBrain
        self.engine = LocalEngine(db, store, self.tools, self.guardian, lang)
        # Real on-device neural layer (GGUF via llama.cpp). Absent ⇒ inactive.
        self.model = ModelManager(store)
        self.mother = MotherBrain(self.tools, self.model, memory=self.memory,
                                  accounts_provider=self._account_ids, lang=lang)
        self.llm_autoload_tried = False
        self.executor = executor or (lambda plan: {"executed": False, "reason": "no_executor"})
        self._pending = {}

    # ------------------------------------------------------------ helpers
    def _account(self, text, hint=""):
        """The account a sentence is about — resolved, never guessed.

        Order: a *valid* hint, then a real reference in the text (ordinal, name,
        «این/قبلی», number) through `accounts.resolve`, then the account used
        last. A sentence that names an account which does not exist resolves to
        nothing, so the caller can answer honestly instead of acting on the
        wrong account.
        """
        try:
            rows = self.account.list_accounts() or []
        except Exception:
            rows = []
        ids = [str(r.get("account")) for r in rows if r.get("account")]
        # A hint is accepted when the registry cannot contradict it (empty list)
        # or when it names a real account. A hint that contradicts a populated
        # registry is ignored: Art never acts on a ghost id.
        hint_ok = str(hint) if hint and (not ids or str(hint) in ids) else ""
        # The account used last is the most recent truth; the screen hint is a
        # default for the first turn only.
        active = (self.memory.short.get("last_account") or hint_ok
                  or (ids[0] if ids else ""))
        try:
            ref = account_ops.resolve(text or "", rows, memory=self.memory, active=active)
        except Exception:
            return active
        # An explicit reference in the sentence beats the UI's default account.
        if ref.ok:
            return ref.account
        # No registry at all: the app's hint is all the truth there is.
        if hint_ok and not ids:
            return hint_ok
        # An explicit but impossible reference must stay impossible; a sentence
        # that never named an account keeps the default one.
        if ref.reason == "not_found" and not _names_account(text or "", rows):
            return active
        if ref.reason in ("not_found", "ambiguous", "ordinal_out_of_range", "no_accounts"):
            return ""
        return active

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
        "add_account", "login_account", "import_account", "select_account", "open_account",
        "account_details", "remove_account", "reconnect_account",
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

    # ---------------------------------------------------- account commands
    def _account_command(self, text, intent, acc, lang, conf, request_id):
        """Real account operations: resolve → validated action → honest answer."""
        tool = _ACCOUNT_INTENTS[intent]
        try:
            rows = self.account.list_accounts() or []
        except Exception:
            rows = []
        ids = [str(r.get("account")) for r in rows if r.get("account")]
        args = {}
        target = ""
        if intent in ("select_account", "open_account", "account_details",
                      "remove_account", "reconnect_account"):
            ref = account_ops.resolve(text, rows, memory=self.memory,
                                      active=self.memory.short.get("last_account", "") or acc)
            if not ref.ok:
                reason = {"NO_ACCOUNTS": "هنوز هیچ حسابی ثبت نشده است. اول یک حساب اضافه کنید.",
                          "AMBIGUOUS": "چند حساب با این مشخصات هست؛ کدام را می‌خواهید؟",
                          "ORDINAL_OUT_OF_RANGE": "حسابی با این شماره وجود ندارد.",
                          "NO_PREVIOUS": "حساب قبلی‌ای در این گفتگو ثبت نشده است.",
                          "NOT_FOUND": "حسابی با این مشخصات پیدا نشد.",
                          }.get(ref.reason.upper(), "کدام حساب را می‌خواهید؟")
                # Not resolved = not done. The payload says so, so neither the
                # chain engine nor the UI can report a success that never happened.
                return self._art_payload(request_id, lang, intent, conf, reason,
                                         data={"resolved": ref.as_dict(), "accounts": ids,
                                               "ok": False, "code": ref.reason,
                                               "executed": False})
            target = ref.account
            args["account"] = target
        if intent in ("add_account", "login_account"):
            phone = account_ops.phone_from(text)
            if phone:
                args["phone"] = phone
        try:
            res = self.tools.call(tool, args, target or acc)
        except ToolError as e:
            return self._art_payload(request_id, lang, intent, conf, e.message,
                                     data={"error": e.code, "tool": tool,
                                           "ok": False, "executed": False})
        data = res.get("data") or {}
        action = data.get("action") or data.get("plan")
        requires = bool(data.get("requires_confirmation"))
        token = ""
        if requires:
            token = "art-" + uuid.uuid4().hex[:8]
            self._pending[token] = {"action": action, "intent": intent}
            self.memory.short["pending"] = token
        reply = self._account_reply(intent, lang, data, target)
        if target:
            self.memory.remember_tool(tool, data, target)
            self.memory.short["last_account"] = target
        return self._art_payload(request_id, lang, intent, conf, reply,
                                 data={"tool_data": data, "action": action,
                                       "executed": False, "tool": tool},
                                 requires=requires, token=token, tool=tool)

    def _account_reply(self, intent, lang, data, target):
        fa = lang != "en"
        if intent == "add_account":
            phone = data.get("phone") or ""
            return ("صفحه ورود حساب را باز می‌کنم%s. شماره و کد تأیید را خودتان وارد کنید." %
                    (" برای " + phone if phone else "")) if fa else (
                   "Opening the real account login%s. You enter the phone and the code." %
                   (" for " + phone if phone else ""))
        if intent == "login_account":
            return ("ورود حساب را شروع می‌کنم؛ کد تأیید را خودتان وارد کنید.")
        if intent == "import_account":
            return ("ایمپورت حساب از دستگاه دیگر پشتیبانی نمی‌شود؛ می‌توانید با شماره وارد شوید."
                    if fa else "Importing an account from another device is not supported; sign in with the phone number.")
        if intent == "select_account":
            return ("حساب %s را فعال می‌کنم." % target) if fa else ("Switching to %s." % target)
        if intent == "open_account":
            return ("صفحه حساب %s را باز می‌کنم." % target) if fa else ("Opening %s." % target)
        if intent == "account_details":
            d = data or {}
            name = d.get("name") or "—"
            conn = d.get("connected")
            conn_txt = ("متصل" if conn else "قطع") if fa else ("connected" if conn else "disconnected")
            return (("حساب %s · %s · وضعیت: %s · مخاطبین: %s") %
                    (target, name, conn_txt,
                     d.get("contacts") if d.get("contacts") is not None else "نامشخص")) if fa else (
                   ("Account %s · %s · %s · contacts: %s") %
                    (target, name, conn_txt,
                     d.get("contacts") if d.get("contacts") is not None else "unknown"))
        if intent == "reconnect_account":
            return ("اتصال مجدد حساب %s را شروع می‌کنم." % target) if fa else (
                   "Starting a real reconnect for %s." % target)
        if intent == "remove_account":
            return (("حذف حساب %s و نشست آن تأیید شود؟") % target) if fa else (
                   "Delete account %s and its stored session?" % target)
        return ""

    def _art_payload(self, request_id, lang, intent, conf, reply, data=None,
                     requires=False, token="", tool=""):
        return {"request_id": request_id, "lang": lang, "intent": intent,
                "confidence": conf, "reply": reply, "reports": [],
                "requires_confirmation": requires, "confirm_token": token,
                "data": data or {}, "tool": tool, "engine": "xart_local_engine",
                "source": "accounts"}

    # ------------------------------------------------------------ tools
    def call_tool(self, name, args=None, account=""):
        """Single controlled entry point for every tool Art uses."""
        try:
            return self.tools.call(name, args, account)
        except ToolError as e:
            return {"ok": False, "tool": name, "code": e.code, "error": e.message}

    # ------------------------------------------------------------ main entry
    def _try_chain(self, text, account_hint, lang, request_id):
        """Execute a multi-part request step by step, or refuse it honestly.

        Returns None when the sentence is not compound (the normal path answers),
        otherwise a payload whose `steps` list is the real execution record.
        """
        clauses = split_clauses(text)
        if len(clauses) < 2:
            return None
        plans = []
        names = self._account_names()
        for i, c in enumerate(clauses, 1):
            ci, cc = parse_intent(c, names)
            plans.append({"n": i, "clause": c, "intent": ci, "conf": cc})
        # Ellipsis: «… اکانت دوم رو» means the previous verb applies to it. When a
        # clause is just an account reference, it inherits the previous intent
        # instead of being called unparsable.
        for i, p in enumerate(plans):
            if p["intent"] == "unknown" and i > 0 and plans[i - 1]["intent"] != "unknown":
                try:
                    rows = self.account.list_accounts() or []
                except Exception:
                    rows = []
                ref = account_ops.resolve(p["clause"], rows, memory=self.memory,
                                          active=self.memory.short.get("last_account", "") or "")
                if ref.ok and len(p["clause"].split()) <= 4:
                    p["intent"] = plans[i - 1]["intent"]
                    p["conf"] = 0.6
                    p["inherited"] = True
        known = [p for p in plans if p["intent"] not in ("unknown", "unresolved")]
        if not known:
            return None                     # nothing understood: normal unknown path
        bad = [p for p in plans if p["intent"] == "unknown"]
        if bad:
            # A step that cannot be planned refuses the chain: nothing is executed
            # and Art says which step it did not understand.
            n = bad[0]["n"]
            reply = {"fa": "قدم %d را نفهمیدم («%s»)، پس هیچ‌کدام از قدم‌ها را اجرا نکردم."
                             % (n, bad[0]["clause"]),
                     "en": "I could not understand step %d (\"%s\"), so I executed nothing."
                             % (n, bad[0]["clause"]),
                     "ar": "لم أفهم الخطوة %d (\"%s\")، لذلك لم أنفّذ أي خطوة."
                             % (n, bad[0]["clause"])}.get(lang, "") or (
                     "قدم %d را نفهمیدم." % n)
            return {"request_id": request_id, "lang": lang, "intent": "unresolved",
                    "confidence": 0.4, "reply": reply, "tool": "", "engine": "xart_local_engine",
                    "requires_confirmation": False, "confirm_token": "", "reports": [],
                    "steps": [{"step": p["clause"], "tool": "", "ok": False,
                               "intent": p["intent"]} for p in plans],
                    "data": {"invalid_step": n, "executed": False, "ok": False,
                             "code": "invalid_step"}}

        steps, reports, reply_lines = [], [], []
        ran_any = False
        hint = account_hint
        failed_at = 0
        payload = None
        for p in plans:
            payload = self.chat(p["clause"], hint)
            intent_i = payload.get("intent")
            action = (payload.get("data") or {}).get("action") or {}
            d = payload.get("data") or {}
            ok = intent_i not in ("unresolved", "unknown")
            if d.get("ok") is False or d.get("code") in ("not_found", "ordinal_out_of_range",
                                                         "no_reference", "ambiguous",
                                                         "no_previous", "no_accounts"):
                ok = False
            if intent_i in _ACCOUNT_INTENTS and not action and payload.get("tool", "") == "":
                ok = False
            if d.get("executed") is True:
                ran_any = True
            steps.append({"step": p["clause"], "tool": payload.get("tool") or intent_i or "",
                          "intent": intent_i, "ok": bool(ok),
                          "account": action.get("account") or (payload.get("data") or {}).get("account") or ""})
            reports.extend(payload.get("reports") or [])
            reply_lines.append(payload.get("reply") or "")
            # dependency: the next step inherits the account this step resolved
            nxt = action.get("account") or (payload.get("data") or {}).get("account") or ""
            if nxt:
                hint = str(nxt)
            if not ok:
                failed_at = p["n"]
                break

        # Honesty about state: a planned action is *prepared* for the app layer,
        # only a step that really ran (and said so) counts as executed.
        prepared_any = any(st["ok"] and st.get("account") for st in steps)
        executed_any = ran_any
        head = {"fa": "قدم‌ها را به ترتیب اجرا کردم:" if not failed_at else "قدم %d انجام نشد؛ بقیه را اجرا نکردم:" % failed_at,
                "en": "Ran the steps in order:" if not failed_at else "Step %d failed; I did not run the rest:" % failed_at,
                "ar": "نفّذت الخطوات بالترتيب:" if not failed_at else "الخطوة %d لم تنجح؛ لم أنفّذ الباقي:" % failed_at}.get(lang, "")
        body = []
        for s_ in steps:
            mark = "✓" if s_["ok"] else "✗"
            body.append("%s %d. %s" % (mark, steps.index(s_) + 1, s_["step"]))
        reply = (head + "\n" + "\n".join(body)).strip()
        return {"request_id": request_id, "lang": lang,
                "intent": steps[0]["intent"] if steps else "unresolved",
                "confidence": 0.8, "reply": reply,
                "tool": steps[0]["tool"] if steps else "",
                "engine": "xart_local_engine",
                "requires_confirmation": any((r or {}).get("requires_confirmation") for r in reports),
                "confirm_token": "", "reports": reports, "steps": steps,
                "data": {"executed": executed_any, "prepared": prepared_any,
                         "ok": not failed_at, "failed_step": failed_at,
                         "count": len(steps)}}

    def _account_names(self):
        """Names a sentence may use for an account (registry truth only)."""
        try:
            rows = self.accounts_provider() or []
        except Exception:
            rows = []
        out = []
        for r in rows:
            for f in (r.get("name"), r.get("username"), r.get("account")):
                if f:
                    out.append(str(f))
        return out

    def chat(self, text, account_hint=""):
        request_id = "art-" + uuid.uuid4().hex[:8]
        lang = detect_language(text)
        intent, conf = parse_intent(text, self._account_names())
        # «متن اصلی چیه؟» asks to show the text, not for statistics; the generic
        # "متن اصلی" keyword would otherwise win on the stats intent.
        if intent in ("main_stats", "verify_stats", "campaign_stats", "unknown") \
                and _asks_to_show_text(text):
            intent, conf = "show_texts", max(conf, 0.8)
        self.memory.short["last_intent"] = intent
        acc = self._account(text, account_hint)
        if acc:
            self.memory.short["last_account"] = acc
        reports, reply_key, extra = [], None, {}
        self.memory.add_turn("user", text)

        # ---- compound sentence: the cheap layer plans it itself instead of
        # answering only the first half. Steps run in order, a failed step stops
        # the chain, and an impossible step refuses the whole thing.
        chain = self._try_chain(text, account_hint, lang, request_id)
        if chain is not None:
            self.memory.add_turn("assistant", chain.get("reply", ""))
            return chain

        # ---- real account commands: resolved from the real registry, executed as
        # validated actions by the app layer (never reported as done here).
        if intent in _ACCOUNT_INTENTS:
            out = self._account_command(text, intent, acc, lang, conf, request_id)
            self.memory.add_turn("assistant", out.get("reply", ""))
            return out

        # ---- delivery commands: executed through the registered tools and
        # answered with the numbers that came back (never from a counter).
        if intent in _TEXT_INTENTS:
            out = self._text_command(intent, acc, text, lang, conf, request_id)
            self.memory.add_turn("assistant", out.get("reply", ""))
            return out

        if intent in _DELIVERY_INTENTS:
            out = self._delivery_command(intent, acc, lang, conf, request_id)
            self.memory.add_turn("assistant", out.get("reply", ""))
            return out

        # ---- neural layer: the local model plans when the fast path is unsure
        neural = None
        if self._should_use_llm(intent, conf):
            neural = self._run_llm(text, acc, intent)
            if neural is not None:
                self.memory.add_turn("assistant", neural.get("reply", ""))
                return neural

        if intent == "list_accounts":
            rows = self.account.list_accounts() or []
            extra = {"accounts": rows, "count": len(rows)}
            if not rows:
                reply = ("هیچ حسابی ثبت نشده است." if lang != "en"
                         else "No account has been added yet.")
            else:
                lines = []
                for i, r in enumerate(rows, start=1):
                    state = ("متصل" if r.get("connected") else "قطع") if lang != "en" else (
                        "connected" if r.get("connected") else "disconnected")
                    nm = r.get("name") or r.get("username") or r.get("account")
                    lines.append("%d. %s · %s" % (i, nm, state))
                head = ("حساب‌های شما (%d):" % len(rows)) if lang != "en" else (
                       "Your accounts (%d):" % len(rows))
                reply = head + "\n" + "\n".join(lines)
            self.memory.remember_tool("list_accounts", extra, acc)
            self.memory.add_turn("assistant", reply)
            return {"request_id": request_id, "lang": lang, "intent": intent,
                    "confidence": conf, "reply": reply, "reports": [],
                    "requires_confirmation": False, "confirm_token": "",
                    "data": extra, "tool": "list_accounts", "engine": "xart_local_engine"}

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
            dl = (extra.get("dashboard") or {}).get("delivery") or {}
            camps = (extra.get("dashboard") or {}).get("campaigns") or []
            if camps:
                # The per-contact delivery table is the authority: report its
                # numbers, and say which state the question was about.
                main = camps[0].get("main") or {}
                ver = camps[0].get("verify") or {}
                if intent == "verify_stats":
                    return {"fa": "تأیید: ارسال‌شده %s، در انتظار تأیید %s، تأییدشده %s، نامشخص %s.",
                            "en": "Confirmation: sent %s, awaiting %s, confirmed %s, unknown %s.",
                            "ar": "التأكيد: أُرسل %s، بانتظار %s، مؤكد %s، غير معروف %s."}[lang] % (
                        ver.get("sent", 0), ver.get("awaiting", 0), ver.get("confirmed", 0),
                        ver.get("unknown", 0))
                return {"fa": "اصلی: ارسال موفق %s، باقی‌مانده %s، تأییدشده %s، ناموفق %s، نامشخص %s، فاقد امکان ارسال %s.",
                        "en": "Main: delivered %s, remaining %s, confirmed %s, failed %s, unknown %s, unreachable %s.",
                        "ar": "الرئيسية: أُرسلت %s، متبقٍ %s، مؤكد %s، فاشلة %s، غير معروف %s، لا يمكن الوصول %s."}[lang] % (
                    main.get("sent", 0), main.get("remaining", 0), main.get("confirmed", 0),
                    main.get("failed", 0), main.get("unknown", 0), main.get("unreachable", 0))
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
        if isinstance(plan, dict) and plan.get("tool"):
            # A confirmed tool runs here, in Python, against the real tables.
            try:
                res = self.tools.call(plan["tool"], plan.get("args") or {},
                                      plan.get("account") or "")
            except ToolError as e:
                return {"kind": "tool", "ok": False, "reply": e.message,
                        "error": e.code, "tool": plan["tool"]}
            data = res.get("data") or {}
            lang = plan.get("lang") or self.lang
            fa = lang != "en"
            kind = (data.get("result") or {}).get("kind") or plan.get("kind") or "main"
            label = ("متن اصلی" if kind == "main" else "متن تأیید") if fa else (
                "Main text" if kind == "main" else "Verification text")
            if data.get("saved"):
                r = data.get("result") or {}
                reply = (("%s ذخیره شد؛ نسخهٔ %s فعال است و از همین حالا در موتور ارسال استفاده می‌شود. "
                          "%s مخاطبِ قبلی دست نخورد." % (label, r.get("version", 0), r.get("carried", 0)))
                         if fa else
                         ("%s saved; version %s is active and is used by the sending engine now. "
                          "%s previously reached contacts were left untouched." %
                          (label, r.get("version", 0), r.get("carried", 0))))
            else:
                reply = ("ذخیره نشد." if fa else "Not saved.")
            return {"kind": "tool", "ok": bool(data.get("saved")), "reply": reply,
                    "data": data, "tool": plan["tool"]}
        if isinstance(plan, dict) and "action" in plan:
            # Handed to the app service layer (Dart) which re-validates and applies it.
            return {"kind": "action", "action": plan["action"],
                    "requires_client_execution": True}
        return self.executor(plan)
