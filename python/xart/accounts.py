"""Real account operations for Art Mother (stage E).

What this module owns
---------------------
* resolving *which* account a sentence means («دومی», "the previous one",
  "acc2", a display name, a phone suffix …) without ever inventing one;
* the data for account details / profile (real registry + DB, `null` when a value
  cannot be proven);
* handing the app layer a validated **action** for operations that need the real
  login/UI/native service (add, login, open, reconnect, remove).

What it deliberately does not own
---------------------------------
It never talks to Shad, never stores a credential, and never reports an action as
executed: every action request comes back with ``executed: False`` and
``requires_client_execution: True``. The Dart service layer performs the real
call and Art re-reads the real state afterwards.
"""
import re

from .db import normalize_text

FA_DIGITS = "۰۱۲۳۴۵۶۷۸۹"
AR_DIGITS = "٠١٢٣٤٥٦٧٨٩"

ORDINALS = {
    # en (spoken numbers are ordinals in context: "delete account two")
    "first": 1, "one": 1, "second": 2, "two": 2, "third": 3, "three": 3,
    "fourth": 4, "four": 4, "fifth": 5, "five": 5,
    # fa
    "اول": 1, "اولی": 1, "اولین": 1, "یکم": 1,
    "دوم": 2, "دومی": 2, "دومین": 2,
    "سوم": 3, "سومی": 3, "سومین": 3,
    "چهارم": 4, "چهارمی": 4, "چهارمین": 4,
    "پنجم": 5, "پنجمی": 5,
    "ششم": 6, "ششمی": 6, "ششمین": 6,
    "هفتم": 7, "هفتمی": 7,
    "هشتم": 8, "هشتمی": 8,
    "نهم": 9, "نهمی": 9,
    "دهم": 10, "دهمی": 10,
    # en
    "first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5,
    "1st": 1, "2nd": 2, "3rd": 3, "4th": 4, "5th": 5,
    "sixth": 6, "seventh": 7, "eighth": 8, "ninth": 9, "tenth": 10,
    "6th": 6, "7th": 7, "8th": 8, "9th": 9, "10th": 10,
    # ar
    "الأول": 1, "الاول": 1, "الثاني": 2, "الثانى": 2, "الثالث": 3,
    "الرابع": 4, "الخامس": 5, "السادس": 6, "السابع": 7, "الثامن": 8, "التاسع": 9, "العاشر": 10,
}

PREVIOUS = {"قبلی", "قبلى", "همون", "همین", "قبلی‌ترین", "previous", "last one", "same",
            "السابق", "نفسه", "هو نفسه"}
THIS = {"این", "همین", "اینیکی", "این‌یکی", "فعلی", "current", "this", "this one",
        "هذا", "هذه", "الحالي"}
LATEST = {"آخرین", "اخرین", "آخر", "latest", "newest", "الأخير", "الاخير"}


def _digits(s):
    out = []
    for ch in s:
        if ch in FA_DIGITS:
            out.append(str(FA_DIGITS.index(ch)))
        elif ch in AR_DIGITS:
            out.append(str(AR_DIGITS.index(ch)))
        else:
            out.append(ch)
    return "".join(out)


class AccountRef:
    """Result of resolving a reference: an id, or an honest reason why not."""

    def __init__(self, account="", reason="", index=None):
        self.account = account
        self.reason = reason
        self.index = index

    @property
    def ok(self):
        return bool(self.account)

    def as_dict(self):
        return {"account": self.account, "reason": self.reason, "index": self.index}


def resolve(ref, accounts, memory=None, active=""):
    """Map a user reference to a real account id.

    ``accounts`` is the real list from the registry. Nothing is ever fabricated:
    an unknown or ambiguous reference returns ``AccountRef(account="")`` with a
    machine-readable reason that Art can say out loud.
    """
    ids = [str(a.get("account")) for a in accounts if a.get("account")]
    if not ids:
        return AccountRef(reason="no_accounts")
    text = _digits(normalize_text(str(ref or "")))
    text = text.replace("‌", " ").strip()

    if not text:
        if active and active in ids:
            return AccountRef(account=active, reason="active")
        return AccountRef(reason="no_reference")

    # exact id
    for acc in ids:
        if text == normalize_text(acc):
            return AccountRef(account=acc, reason="exact")

    # ordinal word / number ("دومم" = my second one)
    for word, idx in sorted(ORDINALS.items(), key=lambda kv: -len(kv[0])):
        if re.search(r"(^|\s)%s(\s|$)" % re.escape(normalize_text(word)), text):
            if 1 <= idx <= len(ids):
                return AccountRef(account=ids[idx - 1], reason="ordinal", index=idx - 1)
            return AccountRef(reason="ordinal_out_of_range", index=idx - 1)
    # Persian possessive ordinals: «اولم», «دومم», «سومم» («my first/second»)
    m = re.search(r"(?:^|\s)(اول|دوم|سوم|چهارم|پنجم)(?:م|مم|مو|موو)(?:\s|$)", text)
    if m and m.group(1) in ORDINALS:
        idx = ORDINALS[m.group(1)]
        if 1 <= idx <= len(ids):
            return AccountRef(account=ids[idx - 1], reason="ordinal", index=idx - 1)
        return AccountRef(reason="ordinal_out_of_range", index=idx - 1)

    m = re.search(r"(?:حساب|اکانت|account|الحساب)\s*([0-9]+)", text)
    if m:
        idx = int(m.group(1))
        if 1 <= idx <= len(ids):
            return AccountRef(account=ids[idx - 1], reason="ordinal", index=idx - 1)
        return AccountRef(reason="ordinal_out_of_range", index=idx - 1)

    # this / current account == the active one
    words = set(text.split())
    if words & {normalize_text(w) for w in THIS}:
        if active and active in ids:
            return AccountRef(account=active, reason="active")
        if memory is not None:
            last = (memory.context().get("last_tool") or {}).get("account") or ""
            if last in ids:
                return AccountRef(account=last, reason="active_memory")

    if words & {normalize_text(w) for w in PREVIOUS}:
        if memory is not None:
            last = (memory.context().get("last_tool") or {}).get("account") or ""
            if last in ids:
                return AccountRef(account=last, reason="previous")
            for item in reversed(memory.context().get("last_list") or []):
                if item.get("id") in ids:
                    return AccountRef(account=item["id"], reason="previous")
        # Deliberately no fallback to the active account here: «حساب قبلی»
        # names a *previous* account, and answering with a different one would be
        # an invention. When there is no previous account we say so.
        return AccountRef(reason="no_previous")
    if words & {normalize_text(w) for w in LATEST}:
        return AccountRef(account=ids[-1], reason="latest")

    # a sentence that only names the object ("اکانت رو حذف کن") has no target
    meaningful = [w for w in text.split() if w not in _GENERIC]
    if not meaningful and not any(w.isdigit() for w in text.split()):
        if active and active in ids and False:
            pass
        return AccountRef(reason="no_reference")

    # substring of id / display name / username / phone mask
    hits = []
    for a in accounts:
        acc = str(a.get("account"))
        fields = [acc, str(a.get("name") or ""), str(a.get("username") or ""),
                  str(a.get("phone_mask") or ""), str(a.get("display_name") or "")]
        if any(f and normalize_text(f) in text for f in fields):
            hits.append(acc)
    if len(hits) == 1:
        return AccountRef(account=hits[0], reason="name")
    if len(hits) > 1:
        return AccountRef(reason="ambiguous")

    # bare number that is not an ordinal: 2 → second
    m = re.fullmatch(r"\s*([0-9]{1,2})\s*", text)
    if m:
        idx = int(m.group(1))
        if 1 <= idx <= len(ids):
            return AccountRef(account=ids[idx - 1], reason="ordinal", index=idx - 1)
        return AccountRef(reason="ordinal_out_of_range", index=idx - 1)
    return AccountRef(reason="not_found")


def details(account, accounts, db=None, active=""):
    """Everything provable about one account; unknown stays ``None``."""
    row = next((a for a in accounts if str(a.get("account")) == str(account)), None)
    if row is None:
        return None
    out = {
        "account": row.get("account"),
        "name": row.get("name") or row.get("display_name") or None,
        "username": row.get("username") or None,
        "phone_mask": row.get("phone_mask") or None,
        "guid": row.get("guid") or None,
        "connected": row.get("connected"),
        "contacts": row.get("contacts"),
        "campaigns": row.get("campaigns"),
        "synced_at": row.get("synced_at") or None,
        "is_active": str(row.get("account")) == str(active or ""),
        "source": "account_registry",
    }
    if db is not None:
        try:
            out["send_counts"] = db.counts_by_state(account)
        except Exception:
            out["send_counts"] = None
        try:
            out["limit"] = db.active_limit(account)
        except Exception:
            out["limit"] = None
    return out


def action(kind, account="", **extra):
    """A validated request for the app layer — never an executed operation."""
    a = {"type": kind, "value": account, "account": account,
         "requires_client_execution": True, "executed": False}
    a.update(extra)
    return a


_GENERIC = {
    "اکانت", "اکانتم", "اکانتها", "اکانتهام", "اکونت", "حساب", "حسابم", "حسابها",
    "حسابهام", "account", "accounts", "profile", "الحساب", "حسابي",
    "رو", "را", "را", "به", "از", "که", "با", "برای", "در", "و", "هم", "این", "آن",
    "کن", "کنید", "کنش", "بده", "بدهید", "بگیر", "لطفا", "لطفاً", "میخوام", "میخواهم",
    "the", "a", "an", "to", "of", "for", "in", "on", "and", "please", "me", "my",
    "show", "give", "open", "select", "switch", "remove", "delete", "add", "new",
    "login", "signin", "reconnect", "fix", "repair", "details", "info", "one",
    "من", "في", "على", "الى", "عن", "هل", "ما", "هو", "هي", "و", "يا",
    # verbs of the account commands (removing them leaves the *target*)
    "حذف", "حذفش", "پاک", "پاکش", "اضافه", "بساز", "جدید", "ورود", "لاگین", "وارد",
    "وصل", "اتصال", "درست", "اصلاح", "مشخصات", "جزئیات", "اطلاعات", "پروفایل",
    "انتخاب", "سوییچ", "سوئیچ", "برو", "باز", "بازکن", "remove", "delete", "drop",
    "add", "new", "create", "login", "signin", "reconnect", "fix", "repair",
    "details", "info", "profile", "select", "switch", "choose", "open", "goto",
    "احذف", "امسح", "اضف", "انشئ", "دخول", "سجل", "تفاصيل", "معلومات", "اختر",
    "بدل", "افتح", "قائمة", "لیست", "list",
}

# account nouns themselves (no verb) — used to detect "no reference at all"
_NOUNS = {"اکانت", "اکانتم", "اکانتها", "اکانتهام", "اکونت", "حساب", "حسابم",
          "حسابها", "حسابهام", "account", "accounts", "profile", "الحساب", "حسابي"}


LOGIN_PHONE = re.compile(r"(\+?[0-9]{7,15})")


def phone_from(text):
    t = _digits(str(text or ""))
    m = LOGIN_PHONE.search(t)
    if not m:
        return ""
    digits = m.group(1).lstrip("+")
    return digits
