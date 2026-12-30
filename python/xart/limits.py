"""Shad Limits Engine — official service-limit analysis (no bypassing, ever).

Rules enforced here:
  * Only restrictions reported by the official Shad API are recorded.
  * A wait time is recorded ONLY when the service itself states one
    (``official=True``). Unknown waits stay ``known=False`` -> reported as UNKNOWN,
    never guessed.
  * Network errors are classified separately from account restrictions.
  * Capacity is calculated from recorded official limits; a hard cap is never
    invented, and blocked accounts reduce the allowed capacity to 0.
  * The engine only ever stops work. It never has code to work around an
    anti-spam limit and it never suggests spreading load over other accounts.
"""
import re

# Restriction / rate-limit signatures reported by the service.
_RESTRICTION_PATTERNS = [
    r"too many requests",
    r"rate.?limit",
    r"flood",
    r"slow down",
    r"try again (later|after)",
    r"temporar(il)?y (blocked|unavailable|limited)",
    r"blocked",
    r"restricted",
    r"limit(ed)? (reached|exceeded)",
    r"daily limit",
    r"درخواست(های)? بیش از حد",
    r"محدودیت",
    r"مسدود",
    r"تلاش مجدد",
    r"الحد الأقصى",
    r"محظور",
    r"قيود",
    r"حاول مرة أخرى",
]
_AUTH_PATTERNS = [
    r"unauthorized", r"auth", r"session (expired|invalid)", r"token",
    r"login (required|needed)", r"احراز هویت", r"نشست", r"رمز",
    r"تسجيل الدخول", r"الجلسة",
]
_NETWORK_PATTERNS = [
    r"timeout", r"timed out", r"connection", r"network", r"socket",
    r"dns", r"unreachable", r"ssl", r"proxy", r"اتصال", r"شبکه",
    r"اینترنت", r"الشبكة", r"الاتصال", r"انترنت",
]
# "retry after 30s" / "try again in 5 minutes" / "۳۰ ثانیه"
_WAIT_PATTERNS = [
    r"(?:retry|try again|wait|available)[^0-9]{0,20}(\d{1,6})\s*(seconds|second|secs|s\b|minutes|minute|mins|m\b|hours|hour|h\b)",
    r"(\d{1,6})\s*(seconds|second|secs|s\b|minutes|minute|mins|m\b|hours|hour|h\b)[^0-9]{0,20}(?:later|after|remaining)",
    r"(\d{1,6})\s*(ثانیه|دقیقه|ساعت)",
    r"(\d{1,6})\s*(ثانية|ثواني|دقيقة|دقائق|ساعة|ساعات)",
]
_UNIT_SECONDS = {
    "s": 1, "secs": 1, "second": 1, "seconds": 1,
    "m": 60, "mins": 60, "minute": 60, "minutes": 60,
    "h": 3600, "hour": 3600, "hours": 3600,
    "ثانیه": 1, "دقیقه": 60, "ساعت": 3600,
    "ثانية": 1, "ثواني": 1, "دقيقة": 60, "دقائق": 60,
    "ساعة": 3600, "ساعات": 3600,
}


def _hits(patterns, text):
    t = (text or "").lower()
    return [p for p in patterns if re.search(p, t, re.IGNORECASE)]


def parse_wait(text):
    """Return (seconds, official) parsed from the service message; (0, False) if none."""
    t = (text or "").lower()
    for pat in _WAIT_PATTERNS:
        m = re.search(pat, t, re.IGNORECASE)
        if not m:
            continue
        try:
            n = int(m.group(1))
        except (TypeError, ValueError):
            continue
        unit = m.group(2) if m.lastindex and m.lastindex >= 2 else ""
        mult = _UNIT_SECONDS.get((unit or "").strip(), 0)
        if mult:
            return max(0, n * mult), True
        return max(0, n), True
    return 0, False


def classify_error(error_text):
    """Classify a real service/transport error.

    kind: 'restriction' | 'auth' | 'network' | 'other'
    official: True only when the service itself stated a wait.
    """
    text = str(error_text or "")
    restriction = _hits(_RESTRICTION_PATTERNS, text)
    auth = _hits(_AUTH_PATTERNS, text)
    network = _hits(_NETWORK_PATTERNS, text)
    wait_s, official = parse_wait(text)
    if restriction:
        kind = "restriction"
    elif auth:
        kind = "auth"
    elif network:
        kind = "network"
    else:
        kind = "other"
    return {
        "kind": kind,
        "restricted": kind == "restriction",
        "auth_error": kind == "auth",
        "network_error": kind == "network",
        "retry_after_s": wait_s if kind == "restriction" else 0,
        "official": bool(official) and kind == "restriction",
        "matched": (restriction or auth or network)[:3],
        "message": text[:500],
    }


def record_error(db, account, error_text, context="send"):
    """Classify + persist. Returns the classification (and the stored limit row)."""
    info = classify_error(error_text)
    if info["kind"] == "restriction":
        row = db.record_limit(account, context, info["message"],
                              retry_after_s=info["retry_after_s"],
                              official=info["official"])
        info["limit_id"] = row["id"]
    db.add_audit(
        "error_" + info["kind"],
        "account=%s official_wait=%ss" % (account, info["retry_after_s"]),
        account=account,
    )
    return info


def capacity(db, account, requested=0):
    """Allowed send capacity for one account, from official state only.

    Returns dict with:
      allowed   — number of sends permitted right now
      blocked   — True when an unexpired restriction exists
      known     — False when the service never stated a duration (UNKNOWN)
      wait_remaining_s
    Capacity for a blocked account is 0. We never borrow another account's quota.
    """
    lim = db.active_limit(account)
    req = max(0, int(requested or 0))
    if lim is None:
        return {"account": account, "allowed": req, "blocked": False,
                "known": True, "wait_remaining_s": 0, "reason": "ok"}
    wait = lim.get("wait_remaining_s", 0)
    if not lim.get("known"):
        return {"account": account, "allowed": 0, "blocked": True, "known": False,
                "kind": "restriction", "wait_remaining_s": 0,
                "reason": "restriction_unknown_duration", "limit": lim}
    return {"account": account, "allowed": 0, "blocked": True, "known": True,
            "kind": "restriction", "wait_remaining_s": wait,
            "reason": "restriction_active", "limit": lim}


def explain(info_or_limit, lang="en"):
    """Human explanation for Art / the UI (en | fa | ar)."""
    if info_or_limit is None:
        return {"en": "No restriction recorded.", "fa": "محدودیتی ثبت نشده است.",
                "ar": "لا يوجد قيد مسجل."}.get(lang, "")
    d = dict(info_or_limit)
    kind = d.get("kind")
    if kind not in ("restriction", "auth", "network", "other"):
        # DB rows carry context ("send:main"); a stored limit row is a restriction
        kind = "restriction" if (d.get("id") or d.get("blocked")) else "other"
    wait = int(d.get("retry_after_s") or d.get("wait_remaining_s") or 0)
    official = bool(d.get("official", d.get("known", False)))
    if kind == "network":
        return {"en": "This was a network error, not an account limit. Check the connection and retry safely.",
                "fa": "این خطا شبکه بود، نه محدودیت حساب. اتصال را بررسی کنید و با احتیاط دوباره تلاش کنید.",
                "ar": "كان هذا خطأ شبكة وليس قيداً على الحساب. تحقق من الاتصال وأعد المحاولة."}.get(lang, "")
    if kind == "auth":
        return {"en": "The session is no longer valid. Sign in again from Accounts; no message was sent.",
                "fa": "نشست معتبر نیست. از صفحه حساب‌ها دوباره وارد شوید؛ پیامی ارسال نشده است.",
                "ar": "الجلسة غير صالحة. سجّل الدخول مجدداً من صفحة الحسابات؛ لم تُرسل أي رسالة."}.get(lang, "")
    if kind != "restriction":
        return {"en": "Error recorded. Review the details before retrying.",
                "fa": "خطا ثبت شد. پیش از تلاش مجدد جزئیات را ببینید.",
                "ar": "تم تسجيل الخطأ. راجع التفاصيل قبل إعادة المحاولة."}.get(lang, "")
    if official and wait:
        mins = max(1, round(wait / 60))
        return {"en": "Shad reported a send limit. Wait about %d min (%ds) before continuing. This limit applies as stated." % (mins, wait),
                "fa": "شاد محدودیت ارسال اعلام کرد. حدود %d دقیقه (%d ثانیه) صبر کنید. این محدودیت دور زده نمی‌شود." % (mins, wait),
                "ar": "أبلغ شاد عن حد للإرسال. انتظر نحو %d دقيقة (%d ثانية) قبل المتابعة. لا يتم تجاوز هذا القيد." % (mins, wait)}.get(lang, "")
    return {"en": "Shad reported a send limit but stated no duration (UNKNOWN). Stop sending and check the account in the Shad app.",
            "fa": "شاد محدودیت ارسال اعلام کرد اما زمانی اعلام نکرد (نامشخص). ارسال را متوقف کنید و وضعیت حساب را در اپ شاد بررسی کنید.",
            "ar": "أبلغ شاد عن حد للإرسال دون تحديد مدة (غير معروف). أوقف الإرسال وتحقق من الحساب في تطبيق شاد."}.get(lang, "")
