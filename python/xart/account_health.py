"""Post-login account verification and the operational profile (stage E, §3).

The old behaviour — "the session file exists, so the account is connected" — is
not a verification. After every login (and on demand) an account gets a real
operational profile built from two kinds of sources:

    * what the database can prove (ledger states, limits, last operations,
      contacts), and
    * what a live probe returns, when the app actually has a session.

If the live probe is missing or failed, the affected fields are reported as
`None` with a reason and the verification level becomes `partial` — never
`ready`. Nothing here invents a number: an unknown count is `None`, not 0.
"""
import time

SEND_STATES = ("sent", "failed", "unknown", "reserved")

# Fields a complete verification must be able to answer.
REQUIRED = ("connection", "session", "send_capability", "limit")


def _now(now=None):
    return int(time.time()) if now is None else int(now)


def _counts(db, account):
    """Per-kind ledger counts, straight from SQLite (no cached counters)."""
    out = {}
    try:
        rows = db.conn.execute(
            "SELECT kind, state, COUNT(*) c FROM send_ledger WHERE account=?"
            " GROUP BY kind, state", (account,)).fetchall()
    except Exception:
        rows = []
    for r in rows:
        out.setdefault(r["kind"], {})[r["state"]] = r["c"]
    return out


def _last_message(db, account, kind, ok):
    try:
        row = db.conn.execute(
            "SELECT created_at, status FROM message_history WHERE account=? AND kind=?"
            " AND status" + ("!=" if ok else "=") + " 'failed' ORDER BY created_at DESC LIMIT 1",
            (account, kind)).fetchone()
    except Exception:
        return None
    return int(row["created_at"]) if row else None


def _last_operation(db, account):
    try:
        row = db.conn.execute(
            "SELECT id, state, total, ok, failed, skipped, updated_at FROM operations"
            " WHERE account=? ORDER BY updated_at DESC LIMIT 1", (account,)).fetchone()
    except Exception:
        return None
    return dict(row) if row else None


def verify_account(db, store, account, probe=None, registry_row=None, now=None):
    """Build one account's operational profile.

    `probe` is an optional mapping produced by the app when it really talked to
    the service, e.g.::

        {"connection": True, "session": True, "send_capability": True,
         "limit": {"blocked": False, "wait_remaining_s": 0, "known": True},
         "error": ""}

    Anything the probe does not answer stays unknown.
    """
    now = _now(now)
    acc = str(account)
    row = dict(registry_row or {})
    unknown_fields = []

    def answer(key, fallback=None):
        if probe and key in probe and probe[key] is not None:
            return probe[key]
        unknown_fields.append(key)
        return fallback

    connection = answer("connection")
    session_ok = answer("session")
    send_ok = answer("send_capability")
    limit = answer("limit")

    # ---- database truth (always available, never guessed)
    counts = _counts(db, acc)
    ledger_counts = {}
    for kind, states in counts.items():
        ledger_counts[kind] = {s: int(states.get(s, 0)) for s in SEND_STATES}

    limits = None
    try:
        limits = db.active_limit(acc, now=now)
    except Exception:
        limits = None

    if limit is None and limits is not None:
        limit = {"blocked": True, "wait_remaining_s": limits.get("wait_remaining_s", 0),
                 "known": bool(limits.get("known")), "source": "recorded_limit"}

    contacts_total = None
    try:
        r = db.conn.execute("SELECT COUNT(*) c FROM contacts WHERE account=?", (acc,)).fetchone()
        contacts_total = int(r["c"]) if r else None
    except Exception:
        contacts_total = None

    last_ok = _last_message(db, acc, "main", True)
    last_fail = _last_message(db, acc, "main", False)
    op = _last_operation(db, acc)

    # ---- verification level: honest about what is missing
    answered = [k for k in REQUIRED if probe and probe.get(k) is not None]
    if len(answered) == len(REQUIRED):
        level = "complete"
    elif answered:
        level = "partial"
    else:
        level = "partial" if row.get("connected") else "failed"

    reasons = []
    for f in REQUIRED:
        if f not in answered:
            reasons.append({
                "connection": "no_live_probe",
                "session": "session_not_checked",
                "send_capability": "send_capability_not_checked",
                "limit": "no_official_limit_answer",
            }[f])

    profile = {
        "account": acc,
        "name": row.get("name", ""),
        "username": row.get("username", ""),
        "phone_mask": row.get("phone_mask", ""),
        "connected": bool(row.get("connected")) if not probe else bool(probe.get("connection")),
        "authentication": session_ok,
        "send_capability": send_ok,
        "limit": limit,
        "limit_recorded": limits,
        "last_check": now,
        "last_success": last_ok,
        "last_failure": last_fail,
        "verified_messages": (ledger_counts.get("main", {}).get("sent", 0)),
        "failed_messages": (ledger_counts.get("main", {}).get("failed", 0)),
        "pending_messages": (ledger_counts.get("main", {}).get("reserved", 0)),
        "unknown_messages": (ledger_counts.get("main", {}).get("unknown", 0)),
        "confirmation": ledger_counts.get("verify", {}),
        "contacts": contacts_total,
        "ledger": ledger_counts,
        "last_operation": op,
        "processing": (op or {}).get("state") if op else None,
        "verification": level,
        "unknown_fields": unknown_fields,
        "verification_reasons": reasons,
        "error": (probe or {}).get("error", "") if probe else "",
    }
    return profile


def verify_all(db, store, accounts, probes=None, now=None):
    """Profiles for every account; `probes` maps account id → probe mapping."""
    probes = probes or {}
    out = []
    for row in accounts or []:
        acc = str(row.get("account") or "")
        if not acc:
            continue
        out.append(verify_account(db, store, acc, probe=probes.get(acc),
                                  registry_row=row, now=now))
    return {
        "accounts": out,
        "count": len(out),
        "complete": sum(1 for p in out if p["verification"] == "complete"),
        "partial": sum(1 for p in out if p["verification"] == "partial"),
        "failed": sum(1 for p in out if p["verification"] == "failed"),
        "checked_at": _now(now),
    }


def suggestions(db, store, accounts, profiles=None, job_status=None):
    """Chat suggestions that come from real state, not a fixed list (§9).

    Each item explains *why* it is offered, so the user can see the reason.
    """
    accounts = accounts or []
    profiles = profiles or []
    job_status = job_status or {}
    out = []

    if not accounts:
        return [{"id": "add_account", "text": "افزودن حساب", "why": "هیچ حسابی ثبت نشده است"}]

    unverified = [p["account"] for p in profiles if p.get("verification") != "complete"]
    if unverified:
        out.append({"id": "verify_accounts",
                    "text": "بررسی کامل حساب‌ها",
                    "why": "%d حساب هنوز بررسی نشده است" % len(unverified),
                    "accounts": unverified})

    blocked = [p["account"] for p in profiles if (p.get("limit") or {}).get("blocked")]
    if blocked:
        out.append({"id": "limits", "text": "وضعیت محدودیت‌ها",
                    "why": "%d حساب محدودیت رسمی دارد" % len(blocked), "accounts": blocked})

    failed = sum(int((p.get("failed_messages") or 0)) for p in profiles)
    if failed:
        out.append({"id": "errors", "text": "تحلیل خطاهای ارسال",
                    "why": "%d ارسال ناموفق ثبت شده است" % failed})

    unknown_n = sum(int((p.get("unknown_messages") or 0)) for p in profiles)
    if unknown_n:
        out.append({"id": "unknown", "text": "وضعیت‌های نامشخص",
                    "why": "%d نتیجه نامشخص است (ارسال دوباره خودکار انجام نمی‌شود)" % unknown_n})

    state = (job_status or {}).get("status")
    if state in ("running", "stopping"):
        out.append({"id": "job", "text": "مدیریت عملیات جاری",
                    "why": "عملیات در حال اجراست (%s)" % state})
    elif state in ("finished", "stopped", "error"):
        out.append({"id": "report", "text": "گزارش آخرین عملیات",
                    "why": "آخرین عملیات: %s" % state})

    sent = sum(int((p.get("verified_messages") or 0)) for p in profiles)
    if sent:
        out.append({"id": "stats", "text": "آمار ارسال",
                    "why": "%d پیام تأییدشده توسط سرویس ثبت شده است" % sent})

    if not any(o["id"] == "stats" for o in out):
        out.append({"id": "start", "text": "ساخت عملیات ارسال",
                    "why": "هنوز ارسالی ثبت نشده است"})

    out.append({"id": "accounts", "text": "وضعیت همه حساب‌ها",
                "why": "%d حساب ثبت شده است" % len(accounts)})
    return out
