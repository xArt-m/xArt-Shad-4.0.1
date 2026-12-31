"""Message detection engine (mandate §16).

The only source of truth is the text configured for the campaign. A message is
"the main text" when it matches that text after a documented normalisation, and
a reply is a confirmation only when the evidence supports it. Similar-looking
unrelated messages and ambiguous replies stay unknown — an optimistic guess is a
bug, not a feature.

Everything here is pure: input strings in, a decision object out. No database, no
network, no UI. That is what makes it testable on its own.

Decision shape::

    {
      "decision": "main" | "verify" | "not_matched" | "duplicate" | "ambiguous",
      "kind": "main" | "verify" | "",
      "confidence": 0.0 - 1.0,
      "reason": "exact" | "formatting" | "emoji" | "link" | "invisible" |
                "similar_unrelated" | "out_of_campaign" | "duplicate" | ...,
      "distance": int,          # edit distance over the comparable skeleton
      "ratio": float,           # similarity of the skeletons
    }

Reply decisions::

    {"confirmed": bool, "confidence": float, "reason": str}
"""
import re
import unicodedata
from difflib import SequenceMatcher

# ---------------------------------------------------------------- normalisation

# Arabic <-> Persian letter forms, plus the presentation variants that phones
# emit. Both directions are folded onto one canonical letter.
_LETTERS = {
    "\u064a": "\u06cc",  # ي -> ی
    "\u0649": "\u06cc",  # ى -> ی
    "\u0626": "\u06cc",  # ئ -> ی
    "\u0643": "\u06a9",  # ك -> ک
    "\u06aa": "\u06a9",  # ڪ -> ک
    "\u0629": "\u0647",  # ة -> ه
    "\u06c0": "\u0647",  # ۀ -> ه
    "\u0623": "\u0627",  # أ -> ا
    "\u0625": "\u0627",  # إ -> ا
    "\u0622": "\u0627",  # آ -> ا
    "\u0671": "\u0627",  # ٱ -> ا
    "\u0624": "\u0648",  # ؤ -> و
    "\u06c1": "\u0647",  # ہ -> ه
}

# Characters that take space on the server but not on screen. Two copies of the
# same text differ only in these, so they must never cause a mismatch.
_INVISIBLE = dict.fromkeys(
    [0x200B, 0x200C, 0x200D, 0x200E, 0x200F, 0x202A, 0x202B, 0x202C, 0x202D,
     0x202E, 0x2060, 0x2061, 0x2062, 0x2063, 0xFEFF, 0x00AD, 0x034F],
    None,
)

# Arabic diacritics (harakat) and Quranic marks.
_DIACRITICS = re.compile(r"[\u0610-\u061a\u064b-\u065f\u0670\u06d6-\u06ed]")

_EMOJI = re.compile(
    "[" "\U0001F000-\U0001FAFF" "\U00002600-\U000027BF" "\U0001F1E6-\U0001F1FF"
    "\U00002190-\U000021FF" "\U00002B00-\U00002BFF" "\uFE0F\u20E3" "]+"
)

_URL = re.compile(r"(https?://\S+|www\.\S+|\S+\.(?:com|ir|org|net|me|io|ly)/?\S*)", re.I)
_DIGITS_FA = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
# Word characters plus the Arabic/Persian letter blocks only: Arabic punctuation
# (؟ ، ؛) is punctuation, not a letter, and must go with the rest.
_PUNCT = re.compile(r"[^\w\u0620-\u064a\u066e-\u06d3\u06fa-\u06ff]+", re.UNICODE)
_SPACE = re.compile(r"\s+")


def _strip_marks(s):
    out = []
    for ch in s:
        if unicodedata.combining(ch):
            continue
        out.append(ch)
    return "".join(out)


def clean(text):
    """Canonical form used for every comparison.

    * removes invisible characters (ZWNJ/ZWJ/bidi marks/BOM/soft hyphen)
    * folds Arabic letter variants onto the Persian forms
    * drops Arabic diacritics
    * removes emoji and links (they are decoration, not content)
    * turns Persian/Arabic digits into ASCII digits
    * lower-cases Latin text, collapses whitespace
    """
    t = _strip_marks(str(text or ""))
    t = t.translate(_INVISIBLE)
    t = _DIACRITICS.sub("", t)
    t = _EMOJI.sub(" ", t)
    t = _URL.sub(" ", t)
    for a, b in _LETTERS.items():
        t = t.replace(a, b)
    t = t.translate(_DIGITS_FA)
    t = t.lower()
    return _SPACE.sub(" ", t).strip()


def skeleton(text):
    """Comparison key: `clean` with punctuation and every space removed.

    «سلام، خوبی؟» and «سلام خوبی» must be the same message; so must «می‌خواهم»
    and «می خواهم», and a text that only differs by line breaks. Removing all
    whitespace makes the key insensitive to nim-fasele, wrapping and joining.
    """
    t = clean(text)
    t = _PUNCT.sub(" ", t)
    return _SPACE.sub("", t)


def tokens(text):
    t = _PUNCT.sub(" ", clean(text))
    t = _SPACE.sub(" ", t).strip()
    return t.split(" ") if t else []


def similarity(a, b):
    """Similarity of two skeletons, 0..1. Ratio plus token containment."""
    x, y = skeleton(a), skeleton(b)
    if not x or not y:
        return 0.0
    if x == y:
        return 1.0
    ratio = SequenceMatcher(None, x, y, autojunk=False).ratio()
    tx, ty = tokens(a), tokens(b)
    if len(tx) >= 3 and len(ty) >= 3:
        common = set(tx) & set(ty)
        contain = len(common) / float(min(len(tx), len(ty)))
        ratio = max(ratio, contain * 0.95)
    return round(ratio, 4)


def _distance(a, b):
    """Levenshtein distance, iterative, no dependencies."""
    x, y = skeleton(a), skeleton(b)
    if x == y:
        return 0
    if not x:
        return len(y)
    if not y:
        return len(x)
    prev = list(range(len(y) + 1))
    for i, cx in enumerate(x, 1):
        cur = [i]
        for j, cy in enumerate(y, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (cx != cy)))
        prev = cur
    return prev[-1]


# ---------------------------------------------------------------- identity of a text

def _why_different(raw, configured):
    """Which cosmetic differences turned an exact match into a near one.

    Only the characters that actually differ are classified, so a text with a
    changed comma says "formatting", and one with an added emoji says "emoji".
    """
    a, b = str(raw or ""), str(configured)
    sm = SequenceMatcher(None, a, b, autojunk=False)
    parts = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        parts.append(a[i1:i2])
        parts.append(b[j1:j2])
    blob = "".join(parts)
    why = []
    if any(ord(ch) in _INVISIBLE for ch in blob):
        why.append("invisible")
    if _EMOJI.search(blob):
        why.append("emoji")
    if _URL.search(blob):
        why.append("link")
    rest = _EMOJI.sub("", _URL.sub("", blob))
    rest = "".join(ch for ch in rest if ord(ch) not in _INVISIBLE)
    if rest.strip():
        why.append("formatting")
    if not why:
        why.append("formatting")
    return "+".join(why)


def match_text(body, configured, label="main"):
    """Is `body` the configured text?

    Thresholds are deliberately conservative:
      exact skeleton        -> confidence 1.00, reason exact/formatting
      distance <= 2         -> 0.95
      ratio >= 0.93 or >= 8 tokens and distance <= 3 -> 0.90
      ratio >= 0.80         -> not matched, reason "similar_unrelated"
      otherwise             -> not matched, reason "out_of_campaign"
    """
    conf = clean(configured)
    if not conf:
        return {"decision": "not_matched", "kind": "", "confidence": 0.0,
                "reason": "no_config", "distance": 0, "ratio": 0.0}
    if not clean(body):
        return {"decision": "not_matched", "kind": "", "confidence": 0.0,
                "reason": "empty", "distance": 0, "ratio": 0.0}
    if skeleton(body) == skeleton(configured):
        reason = "exact" if str(body) == str(configured) else _why_different(body, configured)
        return {"decision": label, "kind": label, "confidence": 1.0,
                "reason": reason, "distance": 0, "ratio": 1.0}
    d = _distance(body, configured)
    r = similarity(body, configured)
    long_text = len(tokens(configured)) >= 8
    if d <= 2:
        return {"decision": label, "kind": label, "confidence": 0.95,
                "reason": "formatting", "distance": d, "ratio": r}
    if r >= 0.93 or (long_text and d <= 3 and r >= 0.85):
        return {"decision": label, "kind": label, "confidence": 0.90,
                "reason": "minor_differences", "distance": d, "ratio": r}
    if r >= 0.80:
        return {"decision": "not_matched", "kind": "", "confidence": 0.0,
                "reason": "similar_unrelated", "distance": d, "ratio": r}
    return {"decision": "not_matched", "kind": "", "confidence": 0.0,
            "reason": "out_of_campaign", "distance": d, "ratio": r}


def match_any(body, texts):
    """Match against several configured texts.

    `texts` maps kind -> body. The best match wins; ties go to `main` because a
    contact that has both texts is still a main receiver first.
    """
    best = None
    for kind in ("main", "verify"):
        body_cfg = (texts or {}).get(kind) or ""
        if not body_cfg:
            continue
        m = match_text(body, body_cfg, kind)
        if best is None or m["confidence"] > best["confidence"]:
            best = m
    return best or {"decision": "not_matched", "kind": "", "confidence": 0.0,
                    "reason": "no_config", "distance": 0, "ratio": 0.0}


def detect_messages(messages, texts):
    """Classify a chat history for one contact.

    `messages` is a list of dicts with at least `id` (or `message_id`) and
    `text`/`body`, ordered oldest first; `out` (bool) marks our own messages when
    known. Duplicates of an already accepted text are reported as duplicates and
    never counted twice.
    """
    seen = {"main": set(), "verify": set()}
    out = []
    for m in messages or []:
        body = m.get("text") or m.get("body") or ""
        mid = str(m.get("id") or m.get("message_id") or "")
        hit = match_any(body, texts)
        if hit["decision"] in ("main", "verify"):
            key = (hit["kind"], skeleton(body))
            if key in seen[hit["kind"]]:
                hit = dict(hit, decision="duplicate", confidence=1.0, reason="duplicate")
            else:
                seen[hit["kind"]].add(key)
        out.append(dict(hit, message_id=mid, out=bool(m.get("out", True))))
    return out


# ---------------------------------------------------------------- replies

# Words that are not a confirmation on their own: they agree, but they do not say
# what they agree to. Only explicit evidence below upgrades them.
_WEAK = {
    "ok", "okay", "باشه", "باشه.", "حله", "اوکی", "اوكی", "اوکی.", "خوب", "خب",
    "👍", "👍🏻", "❤", "thanks", "مرسی", "ممنون", "ثبت", "دیدم", "خوندم",
    "", "خ", "بله", "آره", "اره", "yes", "بلی",
}

# Phrases that state the confirmation in words.
_STRONG = (
    "تایید", "تأیید", "تايید", "تأييد", "تاییدیه", "confirm", "confirmed",
    "دریافت شد", "دریافت کردم", "رسید", "رسیده", "گرفتم", "به دستم رسید",
    "دریافت", "ثبت شد", "ثبت کن", "ثبت میکنم", "ثبت می کنم", "ثبت میکنم.",
    "received", "got it", "delivered", "تم", "تمام شد", "انجام شد",
    "کد", "code",
)
# Phrases that clearly mean "not confirmed" or "wrong number".
_NEGATIVE = (
    "نمی‌خوام", "نمیخوام", "نمی خواهم", "لغو", "اشتباه", "شماره اشتباه",
    "کی هستی", "کی هستی؟", "مزاحم", "اسپم", "spam", "wrong number", "cancel",
    "stop", "unsubscribe", "بلاک", "گزارش",
)


def reply_is_confirmation(reply, verify_text="", *, replied_to_verify=False,
                          has_verify_in_history=True, main_in_history=True):
    """Decide whether a reply confirms the verification message.

    Rules (any failure keeps it unknown — never a confirmation):

    * a negative phrase is never a confirmation;
    * an explicit confirmation phrase is accepted only when the contact actually
      received the verify message;
    * a weak agreement ("باشه", "ok") is enough only when it is a direct reply to
      the verify message and that message is in the history;
    * a bare "ok" without a direct reply link stays `ambiguous`;
    * an empty reply is `empty`.
    """
    text = str(reply or "").strip()
    if not clean(text):
        return {"confirmed": False, "confidence": 0.0, "reason": "empty"}
    low = clean(text)
    for w in _NEGATIVE:
        if w in low:
            return {"confirmed": False, "confidence": 0.0, "reason": "negative_reply"}
    strong = [w for w in _STRONG if clean(w) and clean(w) in low]
    if strong:
        if not has_verify_in_history:
            return {"confirmed": False, "confidence": 0.6, "reason": "verify_not_in_history"}
        willingness = 0.95 if len(strong) > 1 else 0.92
        if replied_to_verify:
            willingness = min(0.99, willingness + 0.03)
        return {"confirmed": True, "confidence": round(willingness, 2),
                "reason": "explicit_confirmation"}
    if low in {clean(w) for w in _WEAK}:
        if replied_to_verify and has_verify_in_history:
            return {"confirmed": True, "confidence": 0.8, "reason": "weak_but_linked"}
        return {"confirmed": False, "confidence": 0.0, "reason": "ambiguous_weak"}
    # Quoting the verify text back counts as confirmation of receipt.
    if verify_text and similarity(text, verify_text) >= 0.93:
        return {"confirmed": True, "confidence": 0.85, "reason": "quoted_text"}
    if not main_in_history:
        return {"confirmed": False, "confidence": 0.0, "reason": "not_a_receiver"}
    return {"confirmed": False, "confidence": 0.0, "reason": "unrelated_reply"}


# ---------------------------------------------------------------- message ids

_ID_RE = re.compile(r"^\s*(?:msg|message|m)?[-_ ]?(\d{6,})\s*$", re.I)


def parse_message_id(value):
    """Extract a numeric message id from whatever the client gives us."""
    if value is None:
        return ""
    if isinstance(value, int):
        return str(value)
    m = _ID_RE.match(str(value))
    if m:
        return m.group(1)
    s = str(value).strip()
    return s if s.isdigit() else ""
