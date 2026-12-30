"""Trilingual intent + slot extraction, fully rule/statistics based (offline).

Deliberately deterministic: the same sentence always yields the same intent and
the same tool plan, which is what makes verification and auditing possible.
A neural model can later re-rank these candidates, but never replaces the
validated tool contract.
"""
import re

from ..db import normalize_text
from ..ai import parse_intent

FA_DIGITS = "۰۱۲۳۴۵۶۷۸۹"
AR_DIGITS = "٠١٢٣٤٥٦٧٨٩"

FA_STOP = {"رو", "را", "به", "از", "که", "با", "برای", "در", "و", "هم", "این", "آن", "یه", "یک"}
EN_STOP = {"the", "a", "an", "to", "of", "for", "in", "on", "and", "is", "are", "me", "my", "please", "show"}
AR_STOP = {"من", "في", "على", "إلى", "عن", "هل", "ما", "هو", "هي", "و"}


def to_latin_digits(s):
    out = []
    for ch in s:
        if ch in FA_DIGITS:
            out.append(str(FA_DIGITS.index(ch)))
        elif ch in AR_DIGITS:
            out.append(str(AR_DIGITS.index(ch)))
        else:
            out.append(ch)
    return "".join(out)


class NLU:
    def detect_lang(self, text):
        t = text or ""
        if re.search(r"[\u0600-\u06FF]", t):
            # Persian-specific letters vs Arabic-only letters
            fa = len(re.findall(r"[پچژگکی]", t))
            ar = len(re.findall(r"[يكةى]", t))
            return "fa" if fa >= ar else "ar"
        if re.search(r"[A-Za-z]", t):
            return "en"
        return ""

    def tokens(self, text, lang=""):
        lang = lang or self.detect_lang(text)
        t = to_latin_digits(normalize_text(text))
        toks = re.findall(r"[0-9a-z\u0600-\u06FF_]+", t)
        stop = FA_STOP if lang == "fa" else (AR_STOP if lang == "ar" else EN_STOP)
        return [x for x in toks if x not in stop and len(x) > 1]

    def parse(self, text):
        lang = self.detect_lang(text)
        intent, conf = parse_intent(text)
        t = to_latin_digits(normalize_text(text))
        slots = {}
        if re.search(r"حساب\s*(اول|۱|1)", t) or "first account" in t:
            slots["account_index"] = 0
        m = re.search(r"(?:حساب|account)\s*(\d+)", t)
        if m:
            slots["account_index"] = max(0, int(m.group(1)) - 1)
        m = re.search(r"\b(\d{3,5})\b", t)
        if m and intent in ("scan_account", "unknown_count"):
            slots["expected"] = int(m.group(1))
        m = re.search(r"([\w.@+-]+@[\w.-]+|\+?\d{7,15})", text)
        if m:
            slots["contact_ref"] = m.group(1)
        if "verify" in t or "تایید" in t or "تأكيد" in t or "تأیید" in t:
            slots["kind"] = "verify"
        elif "main" in t or "اصلی" in t or "رئيسية" in t:
            slots["kind"] = "main"
        return {"intent": intent, "confidence": conf, "lang": lang, "slots": slots,
                "tokens": self.tokens(text, lang)}
