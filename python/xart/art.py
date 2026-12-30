"""
X.Art Shad — Art, the Mother AI (offline, local).

Three-agent architecture, fully on-device (no network needed):
  * Art            — central orchestrator: understands the user (fa/en/ar,
                     colloquial + typos), routes work, merges agent reports,
                     asks for confirmation before sensitive operations.
  * CampaignAgent  — contacts / main-text / verify-text campaign analysis.
  * AccountAgent   — account & system health (sessions, errors, jobs).

Every turn returns a structured envelope:
  {request_id, lang, text, reports:[{request_id, source_agent, task, result,
   confidence, timestamp, warnings, requires_confirmation}], action, pending,
   confidence, suggestions}

Reports are data, never fabricated: when local data is missing the agent
says so (low confidence + warning) instead of guessing.
"""
import difflib, json, os, re, time, uuid

from . import store
from .util import fmt_phone, now_s, redact

MEM_FILE = "art_memory.json"

# --------------------------------------------------------------------- memory
def mem_get():
    d = store.jload(MEM_FILE, {})
    return d if isinstance(d, dict) else {}

def mem_set(**kw):
    """Persist only whitelisted, non-sensitive preferences."""
    ok = {}
    for k in ("display_name", "lang", "last_account", "labels"):
        if k in kw and kw[k] not in (None, ""):
            ok[k] = kw[k]
    if not ok:
        return mem_get()
    d = mem_get()
    d.update(ok)
    d["updated"] = now_s()
    store.jsave(MEM_FILE, d)
    return d

def mem_clear():
    try:
        os.remove(store.p(MEM_FILE))
    except OSError:
        pass
    return {}

# ------------------------------------------------------------------ language
_FA_WORDS = ("سلام", "حساب", "مخاطب", "کمپین", "وضعیت", "متن", "تأیید", "ارسال", "گزارش",
             "خطا", "ممنون", "چطور", "بده", "رو", "کن", "اسم", "نام", "حافظه", "امروز",
             "اصلی", "همگام", "شروع", "توقف", "متوقف", "مقایسه", "پیام")
_AR_WORDS = ("الحساب", "جهات", "حملة", "إرسال", "تقرير", "أخطاء", "شكرا", "مرحبا",
             "أريد", "حالة", "النص", "الرئيسي", "التأكيد", "مزامنة", "ذاكرة", "إيقاف")
_EN_WORDS = ("account", "contact", "campaign", "status", "message", "send", "report",
             "error", "today", "memory", "stop", "compare", "verify", "main", "sync", "help")

def detect_lang(text, fallback="en"):
    t = str(text or "").lower()
    fa = sum(1 for w in _FA_WORDS if w in t)
    ar = sum(1 for w in _AR_WORDS if w in t)
    en = sum(1 for w in _EN_WORDS if re.search(r"\b" + re.escape(w) + r"\b", t))
    if any(ch in t for ch in "گچپژ‌") :
        fa += 2
    if fa == 0 and ar == 0 and en == 0:
        # script-only fallback
        if re.search(r"[؀-ۿ]", t):
            return fallback if fallback in ("fa", "ar") else "fa"
        return fallback
    best = max(fa, ar, en)
    if en == best and en > 0:
        # latin script with english words beats script guesswork
        if not re.search(r"[؀-ۿ]", t):
            return "en"
    if ar == best and ar > 0:
        return "ar"
    if fa == best and fa > 0:
        return "fa"
    return fallback

# ------------------------------------------------------------------ text norm
_FA_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
def normalize(text):
    t = str(text or "").lower()
    t = t.translate(_FA_DIGITS)
    t = t.replace("ي", "ی").replace("ك", "ک").replace("ة", "ه").replace("أ", "ا") \
         .replace("إ", "ا").replace("آ", "ا").replace("ى", "ی").replace("ؤ", "و") \
         .replace("ـ", "")  # tatweel
    t = re.sub(r"[ً-ٰٟ]", "", t)
    t = re.sub(r"[^0-9a-zآ-ی ]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()

# -------------------------------------------------------------------- intents
INTENT_PHRASES = {
    "greeting": ["سلام", "درود", "صبح بخیر", "شب بخیر", "hello", "hi", "hey", "مرحبا", "اهلا", "أهلا"],
    "thanks": ["ممنون", "مرسی", "تشکر", "thanks", "thank you", "شكرا", "شكرًا"],
    "help": ["راهنما", "چه کارهایی", "میتونی", "می تونی", "help", "what can you", "مساعدة", "ماذا تستطيع", "ساعدني"],
    "account_status": ["وضعیت حساب", "حساب رو بررسی", "حساب را بررسی", "حساب اول", "حساب دوم",
                       "account status", "check account", "account health", "حالة الحساب", "فحص الحساب", "وضع الحساب"],
    "main_stats": ["متن اصلی", "آمار متن اصلی", "آمار اصلی", "main message", "main text", "announcement stats",
                   "النص الرئيسي", "الرسالة الرئيسية"],
    "verify_stats": ["متن تایید", "متن تأیید", "آمار تایید", "آمار تأیید", "وضعیت تایید", "وضعیت تأیید", "verify text", "verification stats",
                     "نص التأكيد", "رسالة التأكيد"],
    "contacts_stats": ["آمار مخاطبین", "آمار مخاطب", "وضعیت مخاطبین", "contact stats", "contacts overview",
                       "إحصائيات جهات الاتصال", "جهات الاتصال"],
    "errors_report": ["گزارش خطا", "خطاهای امروز", "خطاها", "error report", "today errors", "تقرير الأخطاء", "أخطاء اليوم"],
    "job_status": ["وضعیت ارسال", "وضعیت عملیات", "عملیات در حال", "ارسال کجا", "job status", "send status", "حالة الإرسال", "حالة العملية"],
    "stop_job": ["متوقف کن", "توقف کن", "توقف ارسال", "لغو ارسال", "عملیات رو متوقف", "stop job", "stop sending",
                 "cancel send", "إيقاف", "أوقف"],
    "compare_accounts": ["مقایسه حساب", "مقایسه کن", "compare account", "قارن الحسابات", "مقارنة الحسابات"],
    "build_main": ["کمپین جدید", "کمپین بساز", "کمپین بسازید", "برای واجد شرایط", "متن اصلی رو ارسال",
                   "ارسال متن اصلی", "create campaign", "build campaign", "new campaign", "send main",
                   "أنشئ حملة", "حملة جديدة", "إنشاء حملة"],
    "build_verify": ["تایید رو آماده", "تأیید رو آماده", "ارسال تایید", "ارسال تأیید", "متن تایید رو بفرست",
                     "متن تأیید رو بفرست", "send verify", "verification campaign", "تجهيز التأكيد", "إرسال التأكيد"],
    "sync_contacts": ["همگام کن", "همگام‌سازی کن", "همگام سازی", "بروزرسانی مخاطبین", "sync contacts", "refresh contacts",
                      "مزامنة جهات", "زامن"],
    "memory_show": ["حافظه ات", "حافظه‌ات", "چی یادته", "چه چیزی یادته", "your memory", "what do you remember", "ذاكرتك", "ماذا تتذكر"],
    "memory_clear": ["حافظه رو پاک", "حافظه ات رو پاک", "فراموش کن", "پاک کردن حافظه", "clear memory", "forget everything",
                     "امسح الذاكرة", "انس كل شيء"],
}
_BUILD = ("build_main", "build_verify")
_STATS = ("main_stats", "verify_stats", "contacts_stats", "account_status", "errors_report", "compare_accounts", "job_status")

def _intent_scores(nt):
    toks = nt.split()
    scores = {}
    for intent, phrases in INTENT_PHRASES.items():
        sc = 0.0
        for ph in phrases:
            if ph in nt:
                sc += 1.0 + 0.35 * len(ph.split())
        # typo tolerance: fuzzy token match against single words of phrases
        if sc == 0:
            vocab = set()
            for ph in phrases:
                vocab.update(w for w in ph.split() if len(w) >= 4)
            for tok in toks:
                if len(tok) < 4:
                    continue
                for v in vocab:
                    if difflib.SequenceMatcher(None, tok, v).ratio() >= 0.82:
                        sc += 0.8
                        break
        if sc > 0:
            scores[intent] = sc
    return scores

def detect_intents(text):
    nt = normalize(text)
    scores = _intent_scores(nt)
    # compound: "وضعیت متن اصلی و تأیید حساب اول" -> both stats reports
    if "اصلی" in nt and "تایید" in nt and any(w in nt for w in ("متن", "وضعیت", "امار", "آمار")):
        scores["main_stats"] = max(scores.get("main_stats", 0), 1.2)
        scores["verify_stats"] = max(scores.get("verify_stats", 0), 1.2)
    if not scores:
        return [], 0.0
    # a build intent dominates single-purpose reads
    builds = {b: scores[b] for b in _BUILD if scores.get(b, 0) >= 1.0}
    if builds:
        # "متن تأیید رو ... آماده کن" must win over a generic main-campaign phrase
        if "تایید" in nt and any(w in nt for w in ("اماده", "بفرست", "ارسال کن", "بساز")):
            return ["build_verify"], 0.92
        b = max(builds, key=lambda k: builds[k])
        return [b], min(0.97, 0.55 + builds[b] * 0.12)
    ranked = sorted(scores.items(), key=lambda kv: -kv[1])
    picked = [k for k, v in ranked if v >= 1.0][:3]
    if not picked:
        top = ranked[0][1]
        return ([ranked[0][0]] if top >= 0.8 else []), min(0.9, ranked[0][1] * 0.45)
    # account_status is implied by "حساب اول" inside stats requests
    if any(k in picked for k in ("main_stats", "verify_stats")) and "account_status" in scores and "account_status" not in picked:
        picked.append("account_status")
    return picked, min(0.97, 0.6 + ranked[0][1] * 0.1)

# ------------------------------------------------------------------- entities
_ORDINALS = [
    (("اول", "یکم", "first", "الأول", "الاول"), 0),
    (("دوم", "second", "الثاني"), 1),
    (("سوم", "third", "الثالث"), 2),
    (("چهارم", "fourth", "الرابع"), 3),
    (("پنجم", "fifth", "الخامس"), 4),
]

def _account_names():
    return sorted(store.acc_registry().keys())

def resolve_account(text, ctx):
    nt = normalize(text)
    names = _account_names()
    if not names:
        return None
    # explicit name / display name
    reg = store.acc_registry()
    for n in names:
        if re.search(r"\b" + re.escape(n.lower()) + r"\b", nt) or n.lower() in nt:
            return n
        label = str(reg.get(n, {}).get("label") or reg.get(n, {}).get("name") or "").strip()
        if label and normalize(label) in nt:
            return n
    # ordinal: "حساب اول" / "account 2" / "الحساب الثاني"
    for words, idx in _ORDINALS:
        for w in words:
            if w in nt and idx < len(names):
                return names[idx]
    m = re.search(r"(?:حساب|account|الحساب)\s*(\d)", nt)
    if m:
        i = int(m.group(1)) - 1
        if 0 <= i < len(names):
            return names[i]
    # context fallbacks
    act = ctx.get("active_account") or ""
    if act in names:
        return act
    last = mem_get().get("last_account") or ""
    if last in names:
        return last
    if len(names) == 1:
        return names[0]
    return None

def extract_limit(text):
    nt = normalize(text)
    for m in re.finditer(r"\b(\d{1,5})\b", nt):
        v = int(m.group(1))
        if 1 <= v <= 100000:
            # ignore bare account ordinals handled elsewhere ("حساب 2" small numbers are fine to skip)
            if re.search(r"(حساب|account|الحساب)\s*" + m.group(1) + r"\b", nt):
                continue
            return v
    return 0

_NAME_PATTERNS = [
    r"(?:اسم من|نام من|اسمم)\s+([^\s.!؟?\n]{2,30})",
    r"^من\s+([^\s.!؟?\n]{2,30})\s+(?:هستم|ام)\b",
    r"my name is\s+([A-Za-z][A-Za-z .'-]{1,29})",
    r"\bi am\s+([A-Za-z][A-Za-z .'-]{1,29})\b",
    r"call me\s+([A-Za-z][A-Za-z .'-]{1,29})",
    r"(?:اسمي|أنا)\s+([^\s.!؟?\n]{2,30})",
]

def extract_display_name(text):
    for pat in _NAME_PATTERNS:
        m = re.search(pat, str(text or ""), re.I)
        if m:
            v = m.group(1).strip(" .،")
            # never store codes / numbers as a name
            if v and not re.fullmatch(r"[0-9۰-۹٠-٩+\s-]+", v):
                return v[:30]
    return ""

# -------------------------------------------------------------------- helpers
def _rid():
    return "art-" + uuid.uuid4().hex[:10]

def _report(agent, task, result, confidence, warnings=None, confirm=False):
    return {"request_id": _rid(), "source_agent": agent, "task": task,
            "result": result, "confidence": round(float(confidence), 2),
            "timestamp": now_s(), "warnings": warnings or [],
            "requires_confirmation": bool(confirm)}

def _cached_users(acc):
    c = store.jload("contacts_%s.json" % acc, None)
    if not c or not isinstance(c.get("users"), list):
        return None, c
    return c["users"], c

def _ops():
    out = []
    try:
        with open(store.p("ops.jsonl"), encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        out.append(json.loads(line))
                    except Exception:
                        pass
    except Exception:
        pass
    return out

def _today_ts():
    return int(time.time()) - 86400

# ------------------------------------------------------------------- templates
T = {
    "fa": {
        "greet": "سلام {name}! من Art هستم؛ دستیار هوشمند X.Art Shad. چه کاری برات انجام بدم؟",
        "help": "می‌تونم این کارها رو انجام بدم:\n• وضعیت حساب‌ها و نشست‌ها رو بررسی کنم\n• آمار متن اصلی و متن تأیید رو بدم\n• آمار مخاطبین و خطاهای امروز رو گزارش کنم\n• برای مخاطبین واجد شرایط کمپین بسازم (اول پیش‌نمایش می‌دم و با تأیید تو اجرا می‌کنم)\n• عملیات در حال اجرا رو متوقف کنم\n• حساب‌ها رو با هم مقایسه کنم\nکافیه به زبان خودت بگی؛ فارسی، انگلیسی یا عربی.",
        "thanks": "خواهش می‌کنم {name}. در خدمتم.",
        "clarify": "دقیق متوجه نشدم. می‌خوای وضعیت حساب رو بررسی کنم، آمار بدی، یا کمپین بسازی؟ فقط یک مورد بگو تا انجامش بدم.",
        "ask_account": "حساب‌ها: {list}\nکدوم حساب مدنظرته؟ فقط اسم یا شماره‌ش رو بگو (مثلاً «حساب اول»).",
        "no_accounts": "هنوز حسابی وارد نشده. از تب «حساب‌ها» یک حساب اضافه کن؛ بعد می‌تونم وضعیتش رو بررسی کنم.",
        "main_stats": "حساب {acc} — متن اصلی:\n• کل مخاطبین: {contacts}\n• قبلاً این متن را گرفته‌اند: {already}\n• باقی‌مانده برای ارسال: {remaining}\n• حذف‌شده با فیلتر/مستثنا: {excluded}{unknown}",
        "verify_stats": "حساب {acc} — متن تأیید:\n• متن اصلی را گرفته‌اند: {got}\n• قبلاً تأیید گرفته‌اند: {already}\n• در انتظار تأیید (با شماره): {remaining}\n• بدون شماره: {nophone}{unknown}",
        "contacts_stats": "حساب {acc} — مخاطبین:\n• کل: {total}  •  امروز آنلاین: {today}  •  ۳۰ روز اخیر: {d30}\n• قدیمی‌تر: {old}  •  نامعلوم: {unknown}  •  بدون شماره: {nophone}",
        "account_status": "حساب {acc} ({label}):\n• نشست ذخیره‌شده: {session}\n• اتصال زنده الان: {live}\n• مخاطبین ذخیره‌شده: {contacts} (آخرین همگام‌سازی: {synced})\n• کمپین‌های ثبت‌شده: {campaigns}\n• خطای ۲۴ ساعت اخیر: {errors}",
        "errors": "گزارش خطاهای ۲۴ ساعت اخیر:\n• مجموع خطا: {total}\n• موفق: {ok}\n{by_acc}{top}",
        "compare": "مقایسه حساب‌ها:\n{lines}",
        "job_none": "الان عملیات ارسالی در حال اجرا نیست.",
        "job_running": "عملیات در حال اجراست: حساب {acc} — {done}/{total} پردازش شده، {ok} موفق، {fail} ناموفق.",
        "stopped": "عملیات متوقف شد. پیام‌های در صف اجرا نمی‌شوند؛ می‌تونی هر وقت خواستی از تب پیام‌رسانی ادامه بدی.",
        "plan_main": "پیش‌نمایش کمپین متن اصلی برای حساب {acc}:\n• تعداد این دور: {total}\n• زمان تقریبی: ~{est} دقیقه • سرعت: {profile}{unknown}\nقبل از اجرا تأیید کن:",
        "plan_verify": "پیش‌نمایش ارسال متن تأیید برای حساب {acc}:\n• تعداد این دور: {total}\n• زمان تقریبی: ~{est} دقیقه • سرعت: {profile}{unknown}\nقبل از اجرا تأیید کن:",
        "plan_empty": "برای حساب {acc} چیزی برای ارسال نیست.\n{detail}",
        "sync_confirm": "مخاطبین حساب {acc} از سرور شاد به‌روز می‌شود. این کار نیازمند اینترنت است. تأیید می‌کنی؟",
        "memory_show": "حافظه مجاز من:\n{lines}",
        "memory_empty": "هنوز چیزی در حافظه ذخیره نشده (فقط نام نمایشی، زبان و حساب اخیر نگه داشته می‌شود؛ رمز و کد هرگز).",
        "memory_cleared": "حافظه Art پاک شد.",
        "name_saved": "خوشوقتم، {name}! ذخیره کردم.",
        "unknown_warn": "\n• ⚠ {n} مخاطب وضعیت نامشخص دارند (ارسالشان شروع شده بود ولی ثبت نشده) و برای جلوگیری از ارسال تکراری کنار گذاشته شدند.",
        "no_cache": "برای حساب {acc} هنوز مخاطبین همگام نشده‌اند. اول از تب مخاطبین همگام کن تا آمار دقیق بدم.",
        "segment_no_pv": "فیلتر «بدون پیوی»: {n} نفر",
        "suggest": ["وضعیت حساب اول رو بررسی کن", "آمار متن اصلی رو بده", "گزارش خطاهای امروز", "برای واجد شرایط کمپین بساز"],
    },
    "en": {
        "greet": "Hi {name}! I'm Art, the smart assistant of X.Art Shad. How can I help?",
        "help": "Here's what I can do:\n• Check account and session status\n• Give main-text and verify-text statistics\n• Report contacts and today's errors\n• Build a campaign for eligible contacts (I show a preview first and run it only after you confirm)\n• Stop a running operation\n• Compare accounts\nJust ask in your own words — Persian, English or Arabic.",
        "thanks": "You're welcome, {name}. Always here.",
        "clarify": "I didn't quite get that. Should I check an account, show statistics, or build a campaign? Tell me one thing and I'll do it.",
        "ask_account": "Accounts: {list}\nWhich one do you mean? Just say its name or number (e.g. \"account 1\").",
        "no_accounts": "No account is signed in yet. Add one from the Accounts tab, then I can check its status.",
        "main_stats": "Account {acc} — main text:\n• Total contacts: {contacts}\n• Already received this text: {already}\n• Remaining to send: {remaining}\n• Filtered/excluded: {excluded}{unknown}",
        "verify_stats": "Account {acc} — verify text:\n• Received the main text: {got}\n• Already verified: {already}\n• Waiting for verify (with phone): {remaining}\n• No phone number: {nophone}{unknown}",
        "contacts_stats": "Account {acc} — contacts:\n• Total: {total}  •  Online today: {today}  •  Last 30 days: {d30}\n• Older: {old}  •  Unknown: {unknown}  •  No phone: {nophone}",
        "account_status": "Account {acc} ({label}):\n• Saved session: {session}\n• Live connection now: {live}\n• Cached contacts: {contacts} (last sync: {synced})\n• Registered campaigns: {campaigns}\n• Errors in last 24h: {errors}",
        "errors": "Errors in the last 24 hours:\n• Total errors: {total}\n• Successful: {ok}\n{by_acc}{top}",
        "compare": "Account comparison:\n{lines}",
        "job_none": "No sending operation is running right now.",
        "job_running": "Operation running: account {acc} — {done}/{total} processed, {ok} ok, {fail} failed.",
        "stopped": "Operation stopped. Queued messages won't be sent; you can resume anytime from the Messaging tab.",
        "plan_main": "Main-text campaign preview for account {acc}:\n• This run: {total}\n• ETA ~{est} min • Speed: {profile}{unknown}\nConfirm before I run it:",
        "plan_verify": "Verify-text sending preview for account {acc}:\n• This run: {total}\n• ETA ~{est} min • Speed: {profile}{unknown}\nConfirm before I run it:",
        "plan_empty": "Nothing to send for account {acc}.\n{detail}",
        "sync_confirm": "Contacts of account {acc} will be refreshed from the Shad server. This needs internet. Confirm?",
        "memory_show": "My allowed memory:\n{lines}",
        "memory_empty": "Nothing is stored yet (only display name, language and last account are kept; never codes or passwords).",
        "memory_cleared": "Art's memory has been cleared.",
        "name_saved": "Nice to meet you, {name}! Saved.",
        "unknown_warn": "\n• ⚠ {n} contacts have an unknown delivery state (send started but wasn't recorded) and were skipped to prevent duplicates.",
        "no_cache": "Contacts for account {acc} haven't been synced yet. Sync from the Contacts tab first so I can give exact numbers.",
        "segment_no_pv": "\"No PV\" filter: {n} people",
        "suggest": ["Check account 1 status", "Give me main text stats", "Today's error report", "Build a campaign for eligible contacts"],
    },
    "ar": {
        "greet": "مرحباً {name}! أنا Art، المساعد الذكي في X.Art Shad. كيف أساعدك؟",
        "help": "يمكنني القيام بما يلي:\n• فحص حالة الحسابات والجلسات\n• إعطاء إحصائيات النص الرئيسي ونص التأكيد\n• تقرير جهات الاتصال وأخطاء اليوم\n• إنشاء حملة للمؤهلين (أعرض معاينة أولاً ولا أُنفّذ إلا بعد تأكيدك)\n• إيقاف عملية جارية\n• مقارنة الحسابات\nاطلب بلغتك الخاصة — الفارسية أو الإنجليزية أو العربية.",
        "thanks": "على الرحب والسعة يا {name}. أنا هنا دائماً.",
        "clarify": "لم أفهم تماماً. هل أفحص حساباً أم أعرض إحصائيات أم أبني حملة؟ قل شيئاً واحداً وسأنفّذه.",
        "ask_account": "الحسابات: {list}\nأي حساب تقصد؟ قل اسمه أو رقمه فقط (مثل «الحساب الأول»).",
        "no_accounts": "لم يتم تسجيل أي حساب بعد. أضف واحداً من تب «الحسابات» ثم أستطيع فحصه.",
        "main_stats": "الحساب {acc} — النص الرئيسي:\n• إجمالي جهات الاتصال: {contacts}\n• استلموا هذا النص سابقاً: {already}\n• المتبقي للإرسال: {remaining}\n• مستبعد بالفلتر/الاستثناء: {excluded}{unknown}",
        "verify_stats": "الحساب {acc} — نص التأكيد:\n• استلموا النص الرئيسي: {got}\n• تم تأكيدهم سابقاً: {already}\n• بانتظار التأكيد (مع رقم): {remaining}\n• بدون رقم: {nophone}{unknown}",
        "contacts_stats": "الحساب {acc} — جهات الاتصال:\n• الإجمالي: {total}  •  متصل اليوم: {today}  •  آخر ٣٠ يوماً: {d30}\n• أقدم: {old}  •  غير معروف: {unknown}  •  بدون رقم: {nophone}",
        "account_status": "الحساب {acc} ({label}):\n• جلسة محفوظة: {session}\n• اتصال مباشر الآن: {live}\n• جهات اتصال محفوظة: {contacts} (آخر مزامنة: {synced})\n• حملات مسجلة: {campaigns}\n• أخطاء آخر ٢٤ ساعة: {errors}",
        "errors": "أخطاء آخر ٢٤ ساعة:\n• مجموع الأخطاء: {total}\n• ناجح: {ok}\n{by_acc}{top}",
        "compare": "مقارنة الحسابات:\n{lines}",
        "job_none": "لا توجد عملية إرسال جارية الآن.",
        "job_running": "العملية جارية: الحساب {acc} — تمت معالجة {done}/{total}، ناجح {ok}، فاشل {fail}.",
        "stopped": "تم إيقاف العملية. الرسائل في الانتظار لن تُرسل؛ يمكنك الاستئناف من تب المراسلة.",
        "plan_main": "معاينة حملة النص الرئيسي للحساب {acc}:\n• هذه الدفعة: {total}\n• الوقت التقريبي: ~{est} دقيقة • السرعة: {profile}{unknown}\nأكّد قبل التنفيذ:",
        "plan_verify": "معاينة إرسال نص التأكيد للحساب {acc}:\n• هذه الدفعة: {total}\n• الوقت التقريبي: ~{est} دقيقة • السرعة: {profile}{unknown}\nأكّد قبل التنفيذ:",
        "plan_empty": "لا شيء للإرسال للحساب {acc}.\n{detail}",
        "sync_confirm": "سيتم تحديث جهات اتصال الحساب {acc} من خادم شاد. هذا يتطلب الإنترنت. هل تؤكد؟",
        "memory_show": "ذاكرتي المسموحة:\n{lines}",
        "memory_empty": "لا شيء مخزّن بعد (يُحتفظ فقط بالاسم واللغة وآخر حساب؛ أبداً لا رموز أو كلمات مرور).",
        "memory_cleared": "تم مسح ذاكرة Art.",
        "name_saved": "سعيد بلقائك يا {name}! تم الحفظ.",
        "unknown_warn": "\n• ⚠ لدى {n} جهة اتصال حالة تسليم غير معروفة (بدأ الإرسال ولم يُسجَّل) وتم تخطيها لمنع التكرار.",
        "no_cache": "لم تتم مزامنة جهات اتصال الحساب {acc} بعد. زامن من تب «جهات الاتصال» أولاً لأعطيك أرقاماً دقيقة.",
        "segment_no_pv": "فلتر «بدون محادثة خاصة»: {n} شخص",
        "suggest": ["افحص حالة الحساب الأول", "أعطني إحصائيات النص الرئيسي", "تقرير أخطاء اليوم", "أنشئ حملة للمؤهلين"],
    },
}

def _t(lang, key, **kw):
    s = T.get(lang, T["en"]).get(key) or T["en"].get(key) or key
    for k, v in kw.items():
        s = s.replace("{" + k + "}", str(v))
    return s

def _unknown_suffix(lang, n):
    return _t(lang, "unknown_warn", n=n) if n else ""

# ------------------------------------------------------------------ agents
class CampaignAgent:
    agent = "campaign"

    def _plan_info(self, acc, kind, segment=""):
        from .bridge import _build_plan_for
        users, cache = _cached_users(acc)
        if users is None:
            return None, None
        plan = _build_plan_for(acc, kind, 0, set(), users, segment)
        return plan["info"], users

    def main_stats(self, acc, lang):
        info, _u = self._plan_info(acc, "announce")
        if info is None:
            return _report(self.agent, "main_stats", {"account": acc}, 0.3,
                           [_t(lang, "no_cache", acc=acc)]), _t(lang, "no_cache", acc=acc)
        res = {"account": acc, "contacts": info["contacts"], "already_sent": info.get("already", 0),
               "remaining": info.get("remaining", 0), "excluded": info.get("excluded", 0),
               "unknown": info.get("unknown", 0)}
        warns = []
        if info.get("pv_available") is False:
            warns.append("pv")
        txt = _t(lang, "main_stats", acc=acc, contacts=res["contacts"], already=res["already_sent"],
                 remaining=res["remaining"], excluded=res["excluded"],
                 unknown=_unknown_suffix(lang, res["unknown"]))
        return _report(self.agent, "main_stats", res, 0.92, warns), txt

    def verify_stats(self, acc, lang):
        info, _u = self._plan_info(acc, "verify")
        if info is None:
            return _report(self.agent, "verify_stats", {"account": acc}, 0.3,
                           [_t(lang, "no_cache", acc=acc)]), _t(lang, "no_cache", acc=acc)
        # got-main count: already-verified + remaining + nophone + unknown-ish
        got = info.get("already", 0) + info.get("remaining", 0) + info.get("nophone", 0)
        res = {"account": acc, "got_main": got, "already_verified": info.get("already", 0),
               "remaining_verify": info.get("remaining", 0), "nophone": info.get("nophone", 0),
               "unknown": info.get("unknown", 0)}
        txt = _t(lang, "verify_stats", acc=acc, got=got, already=res["already_verified"],
                 remaining=res["remaining_verify"], nophone=res["nophone"],
                 unknown=_unknown_suffix(lang, res["unknown"]))
        return _report(self.agent, "verify_stats", res, 0.92), txt

    def contacts_stats(self, acc, lang):
        users, cache = _cached_users(acc)
        if users is None:
            return _report(self.agent, "contacts_stats", {"account": acc}, 0.3,
                           [_t(lang, "no_cache", acc=acc)]), _t(lang, "no_cache", acc=acc)
        from .bridge import _stats
        st = _stats(users)
        res = {"account": acc, "total": st["total"], "today": st["today"], "d30": st["d30"],
               "old": st["old"], "unknown": st["unknown"], "no_phone": st["no_phone"]}
        txt = _t(lang, "contacts_stats", acc=acc, total=st["total"], today=st["today"], d30=st["d30"],
                 old=st["old"], unknown=st["unknown"], nophone=st["no_phone"])
        return _report(self.agent, "contacts_stats", res, 0.92), txt

    def errors_report(self, lang):
        now = int(time.time())
        window = [r for r in _ops() if now - int(r.get("t") or 0) <= 86400] if False else None
        # ops timestamps are wall-clock strings; use stored numeric fallback: count all with day filter via history is overkill.
        # ops.jsonl records carry "t" as now_s() string in bridge._record -> parse when possible.
        rows = []
        for r in _ops():
            try:
                ts = time.mktime(time.strptime(str(r.get("t") or ""), "%Y-%m-%d %H:%M:%S"))
            except Exception:
                ts = now
            if now - ts <= 86400:
                rows.append(r)
        errs = [r for r in rows if not r.get("ok")]
        by_acc = {}
        top = {}
        for r in errs:
            by_acc[r.get("acc", "?")] = by_acc.get(r.get("acc", "?"), 0) + 1
            e = redact(r.get("err", ""), 80)
            if e:
                top[e] = top.get(e, 0) + 1
        ok_n = sum(1 for r in rows if r.get("ok"))
        by_lines = "\n".join("• %s: %d" % (k, v) for k, v in sorted(by_acc.items())) or "—"
        top_lines = ""
        if top:
            top_lines = "\n" + "\n".join("• %dx %s" % (v, k) for k, v in sorted(top.items(), key=lambda kv: -kv[1])[:3])
        res = {"errors_24h": len(errs), "ok_24h": ok_n, "by_account": by_acc}
        txt = _t(lang, "errors", total=len(errs), ok=ok_n, by_acc=by_lines, top=top_lines)
        return _report(self.agent, "errors_report", res, 0.9), txt

    def build(self, acc, kind, lang, limit=0, segment=""):
        """Prepare (never start) a campaign; returns report + action for confirmation."""
        from .bridge import m_job_prepare
        if _cached_users(acc)[0] is None:
            txt = _t(lang, "no_cache", acc=acc)
            return _report(self.agent, "build_" + kind, {"account": acc}, 0.3, [txt], confirm=False), txt, None
        try:
            p = m_job_prepare({"kind": kind, "accounts": [acc], "limit": limit, "segment": segment})
        except Exception as e:
            msg = redact(str(e), 160)
            return _report(self.agent, "build_" + kind, {"account": acc}, 0.4, [msg]), msg, None
        info = (p.get("infos") or [{}])[0]
        unknown = int(info.get("unknown", 0) or 0)
        res = {"account": acc, "kind": kind, "segment": segment or ("main_not_sent" if kind == "announce" else "verify_pending"),
               "total": p.get("total", 0), "est_min": p.get("est_min", 0), "profile": p.get("profile", ""),
               "unknown": unknown, "already": info.get("already", 0), "excluded": info.get("excluded", 0)}
        if segment == "no_pv":
            res["no_pv"] = info.get("pv_no", 0)
            res["pv_available"] = info.get("pv_available", True)
        key = "plan_main" if kind == "announce" else "plan_verify"
        if p.get("total", 0) > 0:
            txt = _t(lang, key, acc=acc, total=p["total"], est=p.get("est_min", 0),
                     profile=p.get("profile", ""), unknown=_unknown_suffix(lang, unknown))
            action = {"type": "confirm_plan", "token": p["token"], "kind": kind, "account": acc,
                      "segment": res["segment"], "limit": limit, "total": p["total"]}
            return _report(self.agent, "build_" + kind, res, 0.93, [], confirm=True), txt, action
        detail_bits = []
        if unknown:
            detail_bits.append("unknown=%d" % unknown)
        if segment == "no_pv" and info.get("pv_available") is False:
            detail_bits.append("pv_unavailable")
            txt = _t(lang, "plan_empty", acc=acc, detail="PV data unavailable — chats were never synced.")
            return _report(self.agent, "build_" + kind, res, 0.5, ["pv_unavailable"]), txt, None
        detail = "already=%s excluded=%s" % (info.get("already", 0), info.get("excluded", 0))
        txt = _t(lang, "plan_empty", acc=acc, detail=detail)
        return _report(self.agent, "build_" + kind, res, 0.9, detail_bits), txt, None


class AccountAgent:
    agent = "account"

    def status(self, acc, lang):
        from . import bridge as B
        reg = store.acc_registry().get(acc, {})
        label = reg.get("label") or reg.get("name") or acc
        _u, cache = _cached_users(acc)
        contacts_n = reg.get("contacts", 0)
        synced = reg.get("synced_at", "") or ((cache or {}).get("at", "") if cache else "")
        now = int(time.time())
        err24 = 0
        for r in _ops():
            if r.get("acc") != acc or r.get("ok"):
                continue
            try:
                ts = time.mktime(time.strptime(str(r.get("t") or ""), "%Y-%m-%d %H:%M:%S"))
            except Exception:
                ts = now
            if now - ts <= 86400:
                err24 += 1
        res = {"account": acc, "label": label, "has_session": bool(B._has_session(acc)),
               "connected": acc in getattr(B, "_clients", {}), "contacts": contacts_n,
               "synced_at": synced, "campaigns": len(store.sent_files(acc)), "errors_24h": err24}
        conf = 0.9 if res["has_session"] else 0.75
        txt = _t(lang, "account_status", acc=acc, label=label,
                 session="✓" if res["has_session"] else "✗", live="✓" if res["connected"] else "—",
                 contacts=contacts_n, synced=synced or "—", campaigns=res["campaigns"], errors=err24)
        return _report(self.agent, "account_status", res, conf), txt

    def compare(self, lang):
        from . import bridge as B
        lines = []
        rows = []
        for acc in _account_names():
            reg = store.acc_registry().get(acc, {})
            ok = sum(1 for r in _ops() if r.get("acc") == acc and r.get("ok"))
            fail = sum(1 for r in _ops() if r.get("acc") == acc and not r.get("ok"))
            row = {"account": acc, "contacts": reg.get("contacts", 0), "ok": ok, "fail": fail,
                   "campaigns": len(store.sent_files(acc)), "connected": acc in getattr(B, "_clients", {})}
            rows.append(row)
            lines.append("• %s: contacts=%s ok=%s fail=%s campaigns=%s" % (acc, row["contacts"], ok, fail, row["campaigns"]))
        txt = _t(lang, "compare", lines="\n".join(lines) or "—")
        return _report(self.agent, "compare_accounts", {"accounts": rows, "count": len(rows)}, 0.9), txt


CAMPAIGN = CampaignAgent()
ACCOUNT = AccountAgent()

# ------------------------------------------------------------------ Art (mother)
def _memory_lines(mem):
    lines = []
    if mem.get("display_name"):
        lines.append("display_name: %s" % mem["display_name"])
    if mem.get("lang"):
        lines.append("language: %s" % mem["lang"])
    if mem.get("last_account"):
        lines.append("last_account: %s" % mem["last_account"])
    labels = mem.get("labels") or {}
    for k, v in labels.items():
        lines.append("label[%s]: %s" % (k, v))
    return lines

def handle_chat(text, ctx=None):
    ctx = ctx or {}
    text = str(text or "").strip()
    rid = _rid()
    mem = mem_get() if ctx.get("memory_enabled", True) else {}
    lang = detect_lang(text, ctx.get("lang") or mem.get("lang") or "en")
    name = mem.get("display_name") or ctx.get("display_name") or ""

    def done(txt, reports=None, action=None, pending=None, conf=0.9):
        return {"request_id": rid, "lang": lang, "text": txt, "reports": reports or [],
                "action": action, "pending": pending, "confidence": round(conf, 2),
                "suggestions": T[lang].get("suggest", [])}

    if not text:
        return done(_t(lang, "clarify"), conf=0.2)

    # learn a display name (non-sensitive) when memory is on
    learned = extract_display_name(text)
    if learned and ctx.get("memory_enabled", True):
        mem_set(display_name=learned, lang=lang)
        name = learned
        # if the message is only the introduction, greet back; otherwise continue working
        if len(normalize(text).split()) <= 6:
            return done(_t(lang, "name_saved", name=name), conf=0.95)

    # resolve a pending "which account?" question
    pending_in = ctx.get("pending") or {}
    eff_text = text
    if pending_in.get("await") == "account":
        acc = resolve_account(text, ctx)
        if acc:
            eff_text = pending_in.get("intent_text") or text
            # fall through with resolved account forced via ctx
            ctx = dict(ctx)
            ctx["active_account"] = acc

    intents, conf = detect_intents(eff_text)
    if not intents:
        return done(_t(lang, "clarify"), conf=conf or 0.2)

    reports, texts = [], []
    action = None

    def need_account(intent_text):
        names = _account_names()
        if not names:
            return None, done(_t(lang, "no_accounts"), conf=0.5)
        acc = resolve_account(intent_text, ctx)
        if acc:
            return acc, None
        lst = ", ".join("%s (%s)" % (n, i + 1) for i, n in enumerate(names))
        pend = {"await": "account", "intent": intents[0], "intent_text": intent_text}
        return None, done(_t(lang, "ask_account", list=lst), pending=pend, conf=0.6)

    for intent in intents:
        if intent == "greeting":
            rep = _report("art", "greeting", {}, 0.95)
            reports.append(rep)
            texts.append(_t(lang, "greet", name=name or "👋"))
        elif intent == "thanks":
            reports.append(_report("art", "thanks", {}, 0.95))
            texts.append(_t(lang, "thanks", name=name))
        elif intent == "help":
            reports.append(_report("art", "help", {}, 0.95))
            texts.append(_t(lang, "help"))
        elif intent == "memory_show":
            if not ctx.get("memory_enabled", True):
                texts.append(_t(lang, "memory_empty"))
                reports.append(_report("art", "memory_show", {"enabled": False}, 0.9))
            else:
                lines = _memory_lines(mem)
                reports.append(_report("art", "memory_show", {"entries": len(lines)}, 0.9))
                texts.append(_t(lang, "memory_show", lines="\n".join("• " + x for x in lines)) if lines else _t(lang, "memory_empty"))
        elif intent == "memory_clear":
            mem_clear()
            reports.append(_report("art", "memory_clear", {}, 0.95))
            texts.append(_t(lang, "memory_cleared"))
        elif intent == "stop_job":
            from .bridge import m_job_cancel, m_job_status
            st = m_job_status({})
            if st.get("status") in ("running", "stopping"):
                m_job_cancel({})
                reports.append(_report("art", "stop_job", {"was": st.get("status")}, 0.95))
                texts.append(_t(lang, "stopped"))
            else:
                reports.append(_report("art", "stop_job", {"was": st.get("status")}, 0.9))
                texts.append(_t(lang, "job_none"))
        elif intent == "job_status":
            from .bridge import m_job_status
            st = m_job_status({})
            if st.get("status") in ("running", "stopping"):
                reports.append(_report("art", "job_status", {k: st.get(k) for k in ("status", "acc", "processed", "total", "ok", "fail")}, 0.95))
                texts.append(_t(lang, "job_running", acc=st.get("acc", ""), done=st.get("processed", 0),
                                total=st.get("total", 0), ok=st.get("ok", 0), fail=st.get("fail", 0)))
            else:
                reports.append(_report("art", "job_status", {"status": st.get("status")}, 0.9))
                texts.append(_t(lang, "job_none"))
        elif intent == "sync_contacts":
            acc, err = need_account(eff_text)
            if err:
                return err
            reports.append(_report("account", "sync_contacts", {"account": acc}, 0.8, [], confirm=True))
            texts.append(_t(lang, "sync_confirm", acc=acc))
            action = {"type": "confirm_sync", "account": acc}
        elif intent in _BUILD:
            acc, err = need_account(eff_text)
            if err:
                return err
            kind = "announce" if intent == "build_main" else "verify"
            segment = ""
            nt = normalize(eff_text)
            if kind == "announce" and ("پیوی" in eff_text or "بدون پیوی" in nt or "no pv" in nt or "بدون محادثة" in nt):
                segment = "no_pv"
            limit = extract_limit(eff_text)
            rep, txt, act = CAMPAIGN.build(acc, kind, lang, limit=limit, segment=segment)
            reports.append(rep)
            texts.append(txt)
            if act:
                action = act
            if ctx.get("memory_enabled", True):
                mem_set(last_account=acc, lang=lang)
        elif intent == "main_stats":
            acc, err = need_account(eff_text)
            if err:
                return err
            rep, txt = CAMPAIGN.main_stats(acc, lang)
            reports.append(rep); texts.append(txt)
        elif intent == "verify_stats":
            acc, err = need_account(eff_text)
            if err:
                return err
            rep, txt = CAMPAIGN.verify_stats(acc, lang)
            reports.append(rep); texts.append(txt)
        elif intent == "contacts_stats":
            acc, err = need_account(eff_text)
            if err:
                return err
            rep, txt = CAMPAIGN.contacts_stats(acc, lang)
            reports.append(rep); texts.append(txt)
        elif intent == "account_status":
            acc, err = need_account(eff_text)
            if err:
                return err
            rep, txt = ACCOUNT.status(acc, lang)
            reports.append(rep); texts.append(txt)
            if ctx.get("memory_enabled", True):
                mem_set(last_account=acc, lang=lang)
        elif intent == "errors_report":
            rep, txt = CAMPAIGN.errors_report(lang)
            reports.append(rep); texts.append(txt)
        elif intent == "compare_accounts":
            rep, txt = ACCOUNT.compare(lang)
            reports.append(rep); texts.append(txt)

    if not texts:
        return done(_t(lang, "clarify"), reports=reports, conf=conf)
    return done("\n\n".join(texts), reports=reports, action=action, conf=conf)
