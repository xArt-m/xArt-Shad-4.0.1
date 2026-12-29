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

def to_plain(o, _seen=None):
    """Convert supported response objects without dumping client internals.

    darkob ``Data``/``Event`` objects have an explicit clean payload API.  An
    arbitrary object's ``__dict__`` is deliberately not serialized: it often
    contains a client, connection, session, or private key.
    """
    if isinstance(o, dict):
        seen = set() if _seen is None else _seen
        if id(o) in seen:
            return None
        seen.add(id(o))
        return {str(k): to_plain(v, seen) for k, v in o.items()}
    if isinstance(o, (list, tuple, set)):
        seen = set() if _seen is None else _seen
        if id(o) in seen:
            return None
        seen.add(id(o))
        return [to_plain(v, seen) for v in o]
    if isinstance(o, (str, int, float, bool)) or o is None:
        return o
    seen = set() if _seen is None else _seen
    if id(o) in seen:
        return None
    seen.add(id(o))
    # Prefer the payload-only API.  In particular Event.to_dict() may contain
    # an injected client, while to_clean_dict() excludes it.
    for name in ("to_clean_dict", "original_data", "to_dict"):
        try:
            attr = getattr(o, name)
            candidate = attr() if callable(attr) else attr
        except Exception:
            continue
        if candidate is not o and isinstance(candidate, (dict, list, tuple)):
            return to_plain(candidate, seen)
    return None


_SENSITIVE_KEY_PARTS = {
    "auth", "authorization", "password", "passwd", "passcode", "token",
    "secret", "privatekey", "sessionkey", "stringsession", "dataenc",
    "signature", "requestheaders", "decodeauth", "importkey", "apikey",
    "encryptionkey", "signingkey", "credentials", "cookie",
}
_SENSITIVE_KEYS = {
    "client", "connection", "session", "tmp session", "tmp_session",
    "key", "sign", "headers", "request", "requestenvelope", "envelope",
}
_SENSITIVE_KEYS = {re.sub(r"[^a-z0-9]", "", k.lower()) for k in _SENSITIVE_KEYS}
_PREVIEW_TOKEN = re.compile(r"p[0-9a-f]{32}\Z")
_PRIVATE_KEY_BLOCK = re.compile(
    r"-----BEGIN [^-]*PRIVATE KEY-----.*?-----END [^-]*PRIVATE KEY-----",
    re.DOTALL,
)
_SECRET_ASSIGNMENT = re.compile(
    r"(?i)[\"']?\b(?:auth|authorization|password|passwd|passcode|token|"
    r"access[_-]?token|refresh[_-]?token|session[_-]?key|string[_-]?session|"
    r"private[_-]?key|secret|otp|code|phone)\b[\"']?\s*[:=]\s*"
    r"(?:\"[^\"]*\"|'[^']*'|[^\r\n,;}]+)"
)
_PHONE_TEXT = re.compile(r"(?<!\d)(?:\+?\d[\d\s().-]{8,}\d)(?!\d)")


def _mask_phone_text(match):
    digits = re.sub(r"\D", "", match.group(0))
    return "***" if 10 <= len(digits) <= 15 else match.group(0)


def redact_public_text(value, mask_phone=False, mask_tokens=True):
    """Redact credentials without truncating message bodies or stable IDs.

    Token-shaped substitution is optional because a message id, request id or
    campaign hash can also be a long alphanumeric string.  Diagnostic callers
    enable it; identifier and explicit content fields do not.
    """
    text = str(value)
    text = _PRIVATE_KEY_BLOCK.sub("***", text)
    text = _SECRET_ASSIGNMENT.sub("***", text)
    if mask_tokens:
        text = _SECRET.sub("***", text)
    if mask_phone:
        text = _PHONE_TEXT.sub(_mask_phone_text, text)
    return text


def _sensitive_public_key(key):
    normalized = re.sub(r"[^a-z0-9]", "", str(key).lower())
    if normalized in _SENSITIVE_KEYS:
        return True
    return any(normalized.endswith(part) for part in _SENSITIVE_KEY_PARTS)


_PROTOCOL_CODES = {
    "OK", "ERROR", "FAILED", "UNKNOWN", "INVALID_INPUT", "INVALIDINPUT",
    "INVALID_CHAT_INPUT", "INVALID_USERNAME", "NOT_REGISTERED", "MESSAGE_TOO_LONG",
    "VALIDATION_ERROR", "INVALID_ARGUMENT", "BAD_REQUEST", "CODE_IS_EXPIRED",
    "CODE_IS_USED", "USERNAME_EXIST", "TOO_REQUESTS", "TOO_MANY_REQUESTS",
    "RATE_LIMIT", "RATE_LIMITED", "FLOOD_WAIT", "INVALID_AUTH", "INVALID_ACCESS",
    "AUTH_ERROR", "UNAUTHORIZED", "SESSION_EXPIRED", "NO_CONNECTION",
    "NETWORK_ERROR", "SERVER_ERROR", "INTERNAL_PROBLEM", "CONNECTION_ERROR",
    "TIMEOUT", "INVALID_TIMEOUT", "DISCONNECTED", "DECRYPT_ERROR",
    "INVALID_RESPONSE", "AUTH_NOT_READY", "ENCRYPTION_ERROR",
}


def _protocol_code(value):
    # Only known protocol labels (or explicit HTTP status labels) survive a
    # field named ``code``.  Arbitrary alphanumeric OTPs must be removed.
    if value is None:
        return True
    if not isinstance(value, str):
        return False
    normalized = value.upper()
    return (normalized in _PROTOCOL_CODES
            or bool(re.fullmatch(r"HTTP_[0-9]{3}", normalized))
            or bool(re.fullmatch(r"[A-Z]+(?:_[A-Z]+)+", normalized)))


_DIAGNOSTIC_KEYS = {
    "error", "errors", "err", "errortext", "errormessage", "lasterror",
    "evidence", "reason", "history", "recent", "info", "prompt", "log",
    "logs", "darkobimport", "crypto", "note", "detail", "details",
}
_CONTENT_KEYS = {"text", "template", "preview", "sample", "message"}
_IDENTIFIER_KEYS = {
    "requestid", "rnd", "idempotencykey", "operationid", "messageid", "msgid",
    "servermsgid", "sentmessageid", "messageguid", "conversationid", "convid",
    "chatid", "chatguid", "contactguid", "guid", "userguid", "peerguid",
    "objectguid", "senderguid", "authorguid", "campaignhash", "campaignkey",
    "account", "kind", "state", "status", "queuestatus", "runid",
}


def public_data(value, preserve_text=False, diagnostic=False, _key="", _seen=None,
                allow_preview_token=False):
    """Return a JSON-safe, credential-filtered bridge response value.

    Sensitive fields are removed at every depth.  Explicit message/template
    fields retain their content (apart from credential assignments), while
    diagnostic prose is redacted and may have phone numbers masked.  Stable
    identifiers are never rewritten merely because they look token-like.
    """
    seen = set() if _seen is None else _seen
    if isinstance(value, dict):
        if id(value) in seen:
            return None
        seen.add(id(value))
        try:
            out = {}
            for key, item in value.items():
                normalized = re.sub(r"[^a-z0-9]", "", str(key).lower())
                if (allow_preview_token and normalized in ("token", "previewtoken")
                        and isinstance(item, str) and _PREVIEW_TOKEN.fullmatch(item)):
                    out[str(key)] = item  # one-time capability needed by job_start
                    continue
                if normalized == "code" and _protocol_code(item):
                    out[str(key)] = item
                    continue
                if (_sensitive_public_key(key)
                        or normalized in ("code", "otp", "verificationcode", "logincode", "smscode")):
                    continue
                child_diagnostic = diagnostic or normalized in _DIAGNOSTIC_KEYS
                child_preserve = (preserve_text or normalized in _CONTENT_KEYS) and not child_diagnostic
                out[str(key)] = public_data(
                    item, preserve_text=child_preserve, diagnostic=child_diagnostic,
                    _key=normalized, _seen=seen, allow_preview_token=False)
            return out
        finally:
            seen.remove(id(value))
    if isinstance(value, (list, tuple, set)):
        if id(value) in seen:
            return None
        seen.add(id(value))
        try:
            return [public_data(item, preserve_text=preserve_text, diagnostic=diagnostic,
                                _key=_key, _seen=seen, allow_preview_token=False)
                    for item in value]
        finally:
            seen.remove(id(value))
    if isinstance(value, str):
        if _key in _IDENTIFIER_KEYS:
            return value
        if preserve_text:
            return redact_public_text(value, mask_phone=False, mask_tokens=False)
        return redact_public_text(value, mask_phone=diagnostic, mask_tokens=diagnostic)
    if value is None or isinstance(value, (int, float, bool)):
        return value
    if id(value) in seen:
        return None
    seen.add(id(value))
    try:
        converted = to_plain(value)
        if converted is value:
            return None
        return public_data(converted, preserve_text=preserve_text, diagnostic=diagnostic,
                           _key=_key, _seen=seen, allow_preview_token=allow_preview_token)
    finally:
        seen.remove(id(value))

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
