"""Pure helpers ported from ShadSender shad_v4.py (no darkob needed)."""
import hashlib, json, os, re, time

_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
PHONE_TOKENS = ("{phone}", "{shomare}", "شماره اکانت شاد مخاطب")

PROFILES = {
    "1": ("aman", 1, (3.0, 6.0)),
    "2": ("motevaset", 2, (1.0, 2.0)),
    "3": ("sari", 4, (0.4, 0.8)),
}
DEFAULTS = {
    "profile": "2", "report_every": 15, "order": "new", "only_days": 0,
    "max_per_run": 0, "fail_streak": 6, "auto_slow": True, "phone_fmt": "09",
}
DEFAULT_MSG = "سلام دانش‌آموزان عزیز\nفردا مدرسه تعطیل است. لطفاً هیچ‌کس مدرسه نیاید."
DEFAULT_TPL = "شماره ثبت شده شما\n({phone})\nدرست است؟"

def norm_digits(s):
    return str(s).translate(_DIGITS).replace(" ", "").replace("-", "")

def normalize_phone(p):
    d = "".join(ch for ch in norm_digits(p) if ch.isdigit())
    if d.startswith("0098"):
        d = d[2:]
    if d.startswith("09") and len(d) == 11:
        d = "98" + d[1:]
    elif d.startswith("9") and len(d) == 10:
        d = "98" + d
    return d

def valid_phone(p):
    d = normalize_phone(p)
    return d.isdigit() and 10 <= len(d) <= 15

def g(o, k, d=None):
    try:
        v = o[k]
    except Exception:
        v = getattr(o, k, d)
    return d if v is None else v

def to_plain(o):
    """Convert darkob Data objects into JSON-safe python structures."""
    if isinstance(o, dict):
        return {str(k): to_plain(v) for k, v in o.items()}
    if isinstance(o, (list, tuple, set)):
        return [to_plain(v) for v in o]
    if isinstance(o, (str, int, float, bool)) or o is None:
        return o
    if hasattr(o, "to_dict"):
        try:
            return to_plain(o.to_dict())
        except Exception:
            pass
    if hasattr(o, "__dict__"):
        return to_plain({k: v for k, v in vars(o).items() if not k.startswith("_")})
    return str(o)

def last_ts(u):
    ts = g(u, "last_online")
    if not ts:
        ts = g(g(u, "online_time", {}), "exact_time", 0)
    try:
        return int(ts or 0)
    except Exception:
        return 0

def uname(u):
    n = (str(g(u, "first_name", "")) + " " + str(g(u, "last_name", ""))).strip()
    return n or "(بدون نام)"

def fmt_phone(p, style="09"):
    d = re.sub(r"\D", "", str(p or ""))
    if d.startswith("0098"):
        d = "98" + d[4:]
    if d.startswith("98") and len(d) == 12:
        d = "0" + d[2:]
    elif len(d) == 10 and d.startswith("9"):
        d = "0" + d
    if style == "+98" and d.startswith("09") and len(d) == 11:
        return "+98" + d[1:]
    return d

def fill(text, u, style="09"):
    ph = fmt_phone(g(u, "phone"), style)
    out = text
    for tok in PHONE_TOKENS:
        out = out.replace(tok, ph)
    out = out.replace("{name}", str(g(u, "first_name", "") or "").strip())
    return out, ph

def md5_8(t):
    return hashlib.md5(t.encode("utf-8")).hexdigest()[:8]

def now_s():
    return time.strftime("%Y-%m-%d %H:%M:%S")

_SECRET = re.compile(r"[A-Za-z0-9+/_\-]{32,}={0,2}")
def redact(s, limit=240):
    """Never let tokens / keys reach UI or logs."""
    return _SECRET.sub("***", str(s))[:limit]

def friendly_error(e):
    name = type(e).__name__
    msg = str(e)
    low = (name + " " + msg).lower()
    if msg == "NO_SESSION":
        return "برای این حساب نشست ذخیره‌شده‌ای وجود ندارد؛ دوباره وارد شوید."
    if name in ("ValueError", "RuntimeError", "TimeoutError") and msg and any("\u0600" <= ch <= "\u06ff" for ch in msg):
        return msg
    if "invalid_auth_input" in low:
        return "ورودی احراز هویت نامعتبر است؛ نشست یافت نشد."
    if "notregistered" in low or "not_registered" in low:
        return "این شماره در شاد ثبت‌نام نشده است."
    if "invalidaccess" in low or "authError".lower() in low or "invalid_auth" in low:
        return "نشست منقضی شده؛ دوباره وارد حساب شوید."
    if "invalid_input" in low or "invalidinput" in low or "code is incorrect" in low:
        return "ورودی نامعتبر یا کد اشتباه/منقضی است. چند دقیقه صبر کنید و از اول وارد شوید."
    if "too" in low and "request" in low:
        return "محدودیت نرخ شاد فعال شد؛ کمی صبر کنید."
    if "unreachable" in low or "timeout" in low or "timed out" in low or "connect" in low:
        return "اتصال به سرورهای شاد برقرار نشد. اینترنت را بررسی و دوباره تلاش کنید."
    return redact("%s: %s" % (name, msg), 200)

RESTRICTION_HINTS = ("toorequests", "too_requests", "too many", "flood", "limit",
                     "blocked", "banned", "restrict", "invalidaccess", "autherror",
                     "invalid_auth", "notregistered")
def is_restriction(e):
    low = (type(e).__name__ + " " + str(e)).lower()
    return any(h in low for h in RESTRICTION_HINTS)
