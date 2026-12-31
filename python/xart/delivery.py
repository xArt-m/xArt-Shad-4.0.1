"""Per-contact delivery engine — the single source of truth for "what did this
person actually receive, and what is still owed to them".

The older layer answered "has this *body* been sent to this guid" (message_history
+ send_ledger). That is enough to avoid duplicates, but it cannot answer the
question this module answers: for one campaign, one text and one specific person,
what is the current, provable state — and where must the next run continue?

Design rules (they are tested in tests/test_delivery_engine.py):

* One row per identity ``(campaign, text, guid, kind)``. The row is created
  before anything is transmitted, so a crash leaves evidence, not a mystery.
* ``sent`` is written only after a caller reports a confirmed success. A caller
  that lost the connection reports ``unknown``; ``unknown`` is never silently
  treated as sent *or* as failed, and it is never resent without a decision.
* ``main`` and ``verify`` are independent rows. A verify row cannot leave
  ``pending`` until the main row for the same campaign really is delivered.
* ``claim()`` is a compare-and-set UPDATE, so two workers cannot both own the
  same person, and a retried callback cannot send twice.
* Every refresh writes an audit row; the numbers a user sees come from that
  audit, not from a UI counter.
"""

import json
import re
import threading
import time

DELIVERY_STATES = (
    "pending",     # owed, not attempted yet
    "sending",     # a claim was taken, outcome not written yet
    "sent",        # engine confirmed success
    "failed",      # engine confirmed failure (retryable)
    "unknown",     # connection lost / outcome not proven — needs a decision
    "unreachable", # cannot be reached through any channel we have
    "restricted",  # official limit or privacy setting forbids sending
    "confirmed",   # main delivered and the expected confirmation was recorded
    "skipped",     # deliberately excluded (duplicate, opt-out, wrong text)
)

REACH_GROUPS = (
    "reachable",           # 1 — has a private chat usable for sending
    "no_private_chat",     # 2 — no accessible conversation
    "privacy_blocked",     # 3 — privacy settings / not permitted
    "invalid_id",          # 4 — guid missing or malformed
    "network_unknown",     # 5 — last check failed because of the network
    "official_restriction",# 6 — Shad officially restricts sending to them
    "previously_sent",     # 7 — has a proven successful delivery already
)

# States that mean "this person is owed nothing more for this text".
TERMINAL_OK = ("sent", "confirmed")
# States that block an automatic retry until a human (or a rule) decides.
NEEDS_REVIEW = ("unknown", "sending")

_GUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


def _now():
    return int(time.time())


def _key(campaign_id, text_id, guid, kind):
    return "%s|%s|%s|%s" % (campaign_id, text_id, guid, kind)


def valid_guid(guid):
    """A guid that is not a standard UUID is not a usable recipient id."""
    return bool(guid) and bool(_GUID_RE.match((guid or "").strip().lower()))


# --------------------------------------------------------------------- schema
def init(db):
    db.conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS campaign_texts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            campaign_id INTEGER NOT NULL,
            account TEXT NOT NULL,
            kind TEXT NOT NULL,              -- main | verify
            body TEXT NOT NULL,
            content_hash TEXT NOT NULL,
            created_at INTEGER NOT NULL,
            UNIQUE(campaign_id, kind, content_hash)
        );

        CREATE TABLE IF NOT EXISTS contact_deliveries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            dkey TEXT NOT NULL UNIQUE,       -- campaign|text|guid|kind (idempotency key)
            campaign_id INTEGER NOT NULL,
            text_id INTEGER NOT NULL,
            account TEXT NOT NULL,
            guid TEXT NOT NULL,
            kind TEXT NOT NULL,
            state TEXT NOT NULL,
            reach TEXT NOT NULL DEFAULT 'reachable',
            attempts INTEGER NOT NULL DEFAULT 0,
            reason TEXT DEFAULT '',
            server_message_id TEXT DEFAULT '',
            operation_id TEXT DEFAULT '',
            first_attempt_at INTEGER DEFAULT 0,
            last_attempt_at INTEGER DEFAULT 0,
            last_checked INTEGER NOT NULL,
            created_at INTEGER NOT NULL,
            updated_at INTEGER NOT NULL
        );
        CREATE UNIQUE INDEX IF NOT EXISTS idx_del_identity
            ON contact_deliveries(campaign_id, text_id, guid, kind);
        CREATE INDEX IF NOT EXISTS idx_del_queue
            ON contact_deliveries(campaign_id, kind, state, reach);

        CREATE TABLE IF NOT EXISTS chat_sessions (
            id TEXT PRIMARY KEY,
            title TEXT DEFAULT '',
            account TEXT DEFAULT '',
            created_at INTEGER NOT NULL,
            updated_at INTEGER NOT NULL
        );

        CREATE TABLE IF NOT EXISTS chat_messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL,
            role TEXT NOT NULL,              -- user | art
            body TEXT NOT NULL,
            meta_json TEXT DEFAULT '',
            created_at INTEGER NOT NULL,
            FOREIGN KEY (session_id) REFERENCES chat_sessions(id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS idx_chat_msgs
            ON chat_messages(session_id, id);

        CREATE TABLE IF NOT EXISTS campaign_text_edits (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            campaign_id INTEGER NOT NULL,
            kind TEXT NOT NULL,
            text_id INTEGER NOT NULL,
            version INTEGER NOT NULL,
            previous_version INTEGER DEFAULT 0,
            previous_text_id INTEGER DEFAULT 0,
            account TEXT DEFAULT '',
            source TEXT DEFAULT 'app',
            created_at INTEGER NOT NULL
        );

        CREATE TABLE IF NOT EXISTS campaign_text_active (
            campaign_id INTEGER NOT NULL,
            kind TEXT NOT NULL,              -- main | verify
            text_id INTEGER NOT NULL,
            updated_at INTEGER NOT NULL,
            PRIMARY KEY (campaign_id, kind)
        );

        CREATE TABLE IF NOT EXISTS campaign_refreshes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            campaign_id INTEGER NOT NULL,
            source TEXT NOT NULL,            -- ai | startup | manual
            report_json TEXT NOT NULL,
            created_at INTEGER NOT NULL
        );
        """
    )
    db.conn.commit()


# ----------------------------------------------------------------- text rows
def ensure_text(db, campaign_id, kind, body):
    """Register (or find) the text a campaign sends. A text is its own id, so a
    delivery can never be attributed to the wrong body."""
    from .db import content_hash

    h = content_hash(body)
    if not h:
        raise ValueError("empty_text")
    now = _now()
    row = db.conn.execute(
        "SELECT * FROM campaign_texts WHERE campaign_id=? AND kind=? AND content_hash=?",
        (campaign_id, kind, h),
    ).fetchone()
    if row:
        return dict(row)
    account = ""
    c = db.conn.execute("SELECT account FROM campaigns WHERE id=?", (campaign_id,)).fetchone()
    if c:
        account = c["account"]
    db.conn.execute(
        "INSERT INTO campaign_texts (campaign_id, account, kind, body, content_hash, created_at)"
        " VALUES (?,?,?,?,?,?)",
        (campaign_id, account, kind, body, h, now),
    )
    db.conn.commit()
    row = db.conn.execute(
        "SELECT * FROM campaign_texts WHERE campaign_id=? AND kind=? AND content_hash=?",
        (campaign_id, kind, h),
    ).fetchone()
    return dict(row)


def _version_number(db, campaign_id, kind, text_id):
    """1-based position of a text inside its campaign/kind, in creation order."""
    row = db.conn.execute(
        "SELECT COUNT(*) AS n FROM campaign_texts WHERE campaign_id=? AND kind=? AND id<=?",
        (campaign_id, kind, int(text_id)),
    ).fetchone()
    return int(row["n"] or 1)


def text_with_version(db, campaign_id, kind):
    """The active text plus its version number, or None."""
    row = text_for(db, campaign_id, kind)
    if not row:
        return None
    row = dict(row)
    row["version"] = _version_number(db, campaign_id, kind, row["id"])
    row["active"] = True
    return row


def versions(db, campaign_id, kind):
    """Every stored version of one text, newest first, with its state."""
    active_id = active_text_id(db, campaign_id, kind)
    rows = db.conn.execute(
        "SELECT * FROM campaign_texts WHERE campaign_id=? AND kind=? ORDER BY id ASC",
        (campaign_id, kind),
    ).fetchall()
    out = []
    total = len(rows)
    for i, r in enumerate(rows):
        out.append({
            "id": r["id"],
            "version": i + 1,
            "body": r["body"],
            "content_hash": r["content_hash"],
            "created_at": r["created_at"],
            "chars": len(r["body"] or ""),
            "active": (r["id"] == active_id) if active_id else (i == total - 1),
        })
    out.reverse()
    return out


def active_text_id(db, campaign_id, kind):
    row = db.conn.execute(
        "SELECT text_id FROM campaign_text_active WHERE campaign_id=? AND kind=?",
        (campaign_id, kind),
    ).fetchone()
    return int(row["text_id"]) if row else 0


def text_for(db, campaign_id, kind):
    """The text the engine must send now.

    It is the explicitly activated version when one exists, otherwise the newest
    stored version — so a plain old campaign keeps working unchanged.
    """
    active_id = active_text_id(db, campaign_id, kind)
    if active_id:
        row = db.conn.execute(
            "SELECT * FROM campaign_texts WHERE campaign_id=? AND kind=? AND id=?",
            (campaign_id, kind, active_id),
        ).fetchone()
        if row:
            return dict(row)
    row = db.conn.execute(
        "SELECT * FROM campaign_texts WHERE campaign_id=? AND kind=? ORDER BY id DESC LIMIT 1",
        (campaign_id, kind),
    ).fetchone()
    return dict(row) if row else None


def _carry_previous_proof(db, campaign_id, kind, new_text_id, now=None):
    """Copy proven outcomes of older versions onto the new version.

    Without this a text edit would silently re-open the queue for people who
    already received the old version — the exact duplicate the user forbids.
    Only proven states travel; pending/failed/unknown stay as they were.
    """
    now = _now() if now is None else int(now)
    rows = db.conn.execute(
        "SELECT guid, state, server_message_id, reason, reach, last_checked FROM contact_deliveries"
        " WHERE campaign_id=? AND kind=? AND text_id<>? AND state IN ('sent','confirmed')"
        " ORDER BY id",
        (campaign_id, kind, new_text_id),
    ).fetchall()
    carried = 0
    for r in rows:
        key = _key(campaign_id, new_text_id, r["guid"], kind)
        db.conn.execute(
            "INSERT INTO contact_deliveries (dkey, campaign_id, text_id, account, guid, kind,"
            " state, reach, attempts, reason, server_message_id, last_checked, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,1,?,?,?,?,?)"
            " ON CONFLICT(dkey) DO UPDATE SET"
            "   state=CASE WHEN contact_deliveries.state IN ('sent','confirmed')"
            "              THEN contact_deliveries.state ELSE excluded.state END,"
            "   server_message_id=CASE WHEN contact_deliveries.server_message_id<>''"
            "              THEN contact_deliveries.server_message_id ELSE excluded.server_message_id END,"
            "   reason=CASE WHEN contact_deliveries.reason<>'' THEN contact_deliveries.reason"
            "              ELSE excluded.reason END,"
            "   updated_at=excluded.updated_at",
            (key, campaign_id, new_text_id, _account_of(db, campaign_id), r["guid"], kind,
             r["state"], "previously_sent" if r["reach"] == "reachable" else r["reach"],
             "previous_version", str(r["server_message_id"] or ""), now, now, now),
        )
        carried += 1
    db.conn.commit()
    return carried


def _account_of(db, campaign_id):
    row = db.conn.execute("SELECT account FROM campaigns WHERE id=?", (campaign_id,)).fetchone()
    return row["account"] if row else ""


def set_text(db, campaign_id, kind, body, now=None, source="app"):
    """Save a new version of main/verify and make it the one the engine sends.

    Returns everything the UI needs to report honestly: the new version number,
    the previous one, whether anything actually changed, and how many already
    delivered contacts were carried over so they are never messaged twice.
    """
    if kind not in ("main", "verify"):
        raise ValueError("invalid_kind")
    body = (body or "").strip()
    if not body:
        raise ValueError("empty_text")
    now = _now() if now is None else int(now)
    prev = text_for(db, campaign_id, kind)
    prev_version = _version_number(db, campaign_id, kind, prev["id"]) if prev else 0
    text = ensure_text(db, campaign_id, kind, body)
    version = _version_number(db, campaign_id, kind, text["id"])
    db.conn.execute(
        "INSERT INTO campaign_text_active (campaign_id, kind, text_id, updated_at)"
        " VALUES (?,?,?,?) ON CONFLICT(campaign_id, kind) DO UPDATE SET"
        " text_id=excluded.text_id, updated_at=excluded.updated_at",
        (campaign_id, kind, text["id"], now),
    )
    db.conn.commit()
    sync(db, campaign_id, kind)
    carried = _carry_previous_proof(db, campaign_id, kind, text["id"], now)
    db.conn.execute(
        "INSERT INTO campaign_text_edits (campaign_id, kind, text_id, version, previous_version,"
        " previous_text_id, account, source, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
        (campaign_id, kind, text["id"], version, prev_version,
         prev["id"] if prev else 0, text.get("account", ""), source, now),
    )
    db.conn.commit()
    return {
        "campaign_id": campaign_id,
        "kind": kind,
        "text_id": text["id"],
        "version": version,
        "previous_version": prev_version,
        "previous_text_id": prev["id"] if prev else 0,
        "changed": (prev["id"] != text["id"]) if prev else True,
        "body": text["body"],
        "chars": len(text["body"]),
        "carried": carried,
        "saved_at": now,
        "source": source,
    }


def text_edits(db, campaign_id, kind=None, limit=20):
    sql = ("SELECT e.*, t.body FROM campaign_text_edits e"
           " LEFT JOIN campaign_texts t ON t.id=e.text_id WHERE e.campaign_id=?")
    args = [campaign_id]
    if kind:
        sql += " AND e.kind=?"
        args.append(kind)
    sql += " ORDER BY e.id DESC LIMIT ?"
    args.append(int(limit))
    return [dict(r) for r in db.conn.execute(sql, args).fetchall()]


def activate_text(db, campaign_id, kind, text_id, now=None):
    """Make an earlier version current again, without deleting anything."""
    now = _now() if now is None else int(now)
    row = db.conn.execute(
        "SELECT * FROM campaign_texts WHERE id=? AND campaign_id=? AND kind=?",
        (int(text_id), campaign_id, kind),
    ).fetchone()
    if not row:
        raise ValueError("unknown_text")
    db.conn.execute(
        "INSERT INTO campaign_text_active (campaign_id, kind, text_id, updated_at)"
        " VALUES (?,?,?,?) ON CONFLICT(campaign_id, kind) DO UPDATE SET"
        " text_id=excluded.text_id, updated_at=excluded.updated_at",
        (campaign_id, kind, row["id"], now),
    )
    db.conn.commit()
    sync(db, campaign_id, kind)
    carried = _carry_previous_proof(db, campaign_id, kind, row["id"], now)
    return {"text_id": row["id"], "version": _version_number(db, campaign_id, kind, row["id"]),
            "body": row["body"], "carried": carried}


# ------------------------------------------------------------- classification
def classify_reach(contact, permitted=None, last_error=None):
    """The seven reachability groups, from real evidence only.

    ``contact`` is a contacts row (guid, phone, state). ``permitted`` is the
    contact_permissions.opted_in flag when known. ``last_error`` is the text of
    the last transport error for this contact, if any.
    """
    if contact is None:
        return "invalid_id"
    guid = (contact["guid"] or "").strip()
    if not valid_guid(guid):
        return "invalid_id"
    state = (contact["state"] or "").upper()
    if state == "NO_PRIVATE_CHAT":
        return "no_private_chat"
    if permitted == 0 or state in ("OPTED_OUT", "BLOCKED_BY_CONTACT"):
        return "privacy_blocked"
    if permitted is False:
        return "privacy_blocked"
    if not (contact["phone"] or "").strip():
        return "no_private_chat"
    err = (last_error or "").lower()
    if any(t in err for t in ("timeout", "connection", "network", "socket", "dns")):
        return "network_unknown"
    if any(t in err for t in ("flood", "limit", "restricted", "ban", "too many", "rate")):
        return "official_restriction"
    return "reachable"


# --------------------------------------------------------------------- sync
def sync(db, campaign_id, kind=None, body=None, now=None):
    """Materialise one delivery row per contact for this campaign/text.

    Existing rows are never overwritten blindly: their proveable state is
    re-derived from message_history and phone_confirmations, while ``sending``
    rows are left for ``recover()`` so an interrupted attempt stays visible.
    """
    from .db import content_hash

    now = _now() if now is None else int(now)
    camp = db.conn.execute("SELECT * FROM campaigns WHERE id=?", (campaign_id,)).fetchone()
    if not camp:
        raise ValueError("unknown_campaign")
    account = camp["account"]
    kinds = [kind] if kind else ["main", "verify"]
    created = 0
    for k in kinds:
        body_ = body
        if body_ is None:
            existing = text_for(db, campaign_id, k)
            if not existing:
                body_ = camp["body"] if camp["kind"] == k else ""
            else:
                body_ = existing["body"]
        # A campaign carries at most one text per kind; a second body becomes a
        # second text only when the caller explicitly asks a new campaign.
        if not body_:
            continue
        text = ensure_text(db, campaign_id, k, body_)
        h = text["content_hash"]
        rows = db.conn.execute(
            "SELECT * FROM contacts WHERE account=?", (account,)
        ).fetchall()
        perm = {r["guid"]: r["opted_in"] for r in db.conn.execute(
            "SELECT guid, opted_in FROM contact_permissions WHERE account=?", (account,)).fetchall()}
        sent_history = {r["guid"]: r["status"] for r in db.conn.execute(
            "SELECT guid, status FROM message_history WHERE account=? AND kind=? AND content_hash=?"
            " AND guid IN (SELECT guid FROM contacts WHERE account=?)",
            (account, k, h, account)).fetchall()}
        confirmed = {r["guid"] for r in db.conn.execute(
            "SELECT guid FROM phone_confirmations WHERE account=? AND status='CONFIRMED'",
            (account,)).fetchall()}
        for c in rows:
            key = _key(campaign_id, text["id"], c["guid"], k)
            reach = classify_reach(c, perm.get(c["guid"]))
            hist = sent_history.get(c["guid"])
            state, reason = "pending", ""
            if hist == "sent":
                state = "confirmed" if (k == "main" and c["guid"] in confirmed) else "sent"
            elif hist == "unknown":
                state, reason = "unknown", "previous_attempt_unproven"
            elif hist == "failed":
                state, reason = "failed", "previous_attempt_failed"
            if reach == "official_restriction":
                state, reason = "restricted", reason or "official_limit"
            elif reach in ("invalid_id", "no_private_chat"):
                state = "unreachable" if state == "pending" else state
                reason = reason or ("invalid_guid" if reach == "invalid_id" else "no_private_chat")
            if state in TERMINAL_OK:
                reach = "previously_sent" if reach == "reachable" else reach
            cur = db.conn.execute(
                "INSERT INTO contact_deliveries (dkey, campaign_id, text_id, account, guid, kind,"
                " state, reach, attempts, reason, last_checked, created_at, updated_at)"
                " VALUES (?,?,?,?,?,?,?,?,0,?,?,?,?)"
                " ON CONFLICT(dkey) DO UPDATE SET"
                "   reach=excluded.reach,"
                "   state=CASE WHEN contact_deliveries.state='sending' THEN 'sending'"
                "              WHEN contact_deliveries.state IN ('sent','confirmed') THEN contact_deliveries.state"
                "              ELSE excluded.state END,"
                "   reason=CASE WHEN contact_deliveries.state IN ('sent','confirmed','sending')"
                "               THEN contact_deliveries.reason ELSE excluded.reason END,"
                "   last_checked=excluded.last_checked, updated_at=excluded.updated_at",
                (key, campaign_id, text["id"], account, c["guid"], k, state, reach,
                 reason, now, now, now),
            )
            created += 1 if cur.rowcount else 0
    db.conn.commit()
    return {"rows": created, "account": account}


# ------------------------------------------------------------------- claiming
_CLAIM_LOCK = threading.RLock()


def claim(db, campaign_id, kind, guid, operation_id="", now=None):
    """Atomically take ownership of one delivery. Returns (True, row) only when
    this caller may transmit. Everything else returns (False, row, reason).

    The work is serialised by a process lock *and* guarded by the conditional
    UPDATE, so a double tap, two screens or two threads can never both transmit
    the same contact: exactly one caller sees a changed row.
    """
    with _CLAIM_LOCK:
        return _claim_locked(db, campaign_id, kind, guid, operation_id, now)


def _claim_locked(db, campaign_id, kind, guid, operation_id="", now=None):
    now = _now() if now is None else int(now)
    text = text_for(db, campaign_id, kind)
    if not text:
        return False, None, "no_text"
    key = _key(campaign_id, text["id"], guid, kind)
    if kind == "verify":
        # Ordering is a database rule, not a UI rule: a verify message may only
        # be claimed for someone whose main text is really delivered.
        main_text = text_for(db, campaign_id, "main")
        if not main_text:
            return False, None, "no_main_text"
        # Any proven main delivery counts, whichever text version carried it:
        # editing the main text must never re-open the confirmation gate.
        m = db.conn.execute(
            "SELECT state FROM contact_deliveries WHERE campaign_id=? AND guid=? AND kind='main'"
            " AND state IN ('sent','confirmed') LIMIT 1",
            (campaign_id, guid),
        ).fetchone()
        if not m:
            return False, None, "main_not_delivered"
    cur = db.conn.execute(
        "UPDATE contact_deliveries SET state='sending', attempts=attempts+1,"
        " operation_id=?, first_attempt_at=CASE WHEN first_attempt_at=0 THEN ? ELSE first_attempt_at END,"
        " last_attempt_at=?, last_checked=?, updated_at=?"
        " WHERE dkey=? AND state IN ('pending','failed')",
        (operation_id, now, now, now, now, key),
    )
    db.conn.commit()
    row = db.conn.execute("SELECT * FROM contact_deliveries WHERE dkey=?", (key,)).fetchone()
    row = dict(row) if row else None
    if cur.rowcount == 1:
        return True, row, "claimed"
    if row is None:
        return False, None, "not_prepared"
    return False, row, "state_%s" % row["state"]


def finish(db, campaign_id, kind, guid, result, server_message_id="", reason="", now=None):
    """Write the proven outcome of an attempt.

    ``result`` must be one of sent/failed/unknown/restricted/unreachable/skipped.
    Only ``sent`` means the engine confirmed delivery.
    """
    if result not in ("sent", "failed", "unknown", "restricted", "unreachable", "skipped"):
        raise ValueError("invalid_result: %s" % result)
    now = _now() if now is None else int(now)
    text = text_for(db, campaign_id, kind)
    if not text:
        raise ValueError("no_text")
    key = _key(campaign_id, text["id"], guid, kind)
    reach = None
    if result == "restricted":
        reach = "official_restriction"
    elif result == "unreachable":
        reach = "no_private_chat"
    db.conn.execute(
        "UPDATE contact_deliveries SET state=?, server_message_id=?, reason=?,"
        " reach=COALESCE(?, reach), last_checked=?, updated_at=?"
        " WHERE dkey=? AND state='sending'",
        (result, str(server_message_id or ""), reason, reach, now, now, key),
    )
    db.conn.commit()
    # Mirror into the historical layer so both answers agree.
    from .db import content_hash
    try:
        db.record_send_result(text["account"], guid, kind, text["body"],
                              "unknown" if result == "unknown" else
                              ("sent" if result == "sent" else "failed"),
                              server_message_id=str(server_message_id or ""),
                              error=reason or "", campaign_id=campaign_id,
                              text_id=text["id"],
                              text_version=_version_number(db, campaign_id, kind, text["id"]))
    except Exception:
        pass
    row = db.conn.execute("SELECT * FROM contact_deliveries WHERE dkey=?", (key,)).fetchone()
    return dict(row) if row else None


def confirm(db, campaign_id, guid, now=None):
    """Record the expected confirmation for a main delivery. Refused when the
    main text was not delivered — the state machine may not invent receivers."""
    now = _now() if now is None else int(now)
    text = text_for(db, campaign_id, "main")
    if not text:
        return False, "no_main_text"
    key = _key(campaign_id, text["id"], guid, "main")
    cur = db.conn.execute(
        "UPDATE contact_deliveries SET state='confirmed', reason='', last_checked=?, updated_at=?"
        " WHERE dkey=? AND state='sent'",
        (now, now, key),
    )
    db.conn.commit()
    return (cur.rowcount == 1), ("confirmed" if cur.rowcount else "main_not_delivered")


def resolve_unknown(db, campaign_id, kind, guid, decision, now=None):
    """A human decision on an unproven delivery.

    decision: 'retry' -> back to failed (eligible again, attempts preserved)
              'assume_sent' -> sent, with an explicit reason
              'skip' -> skipped
    Never happens automatically.
    """
    if decision not in ("retry", "assume_sent", "skip"):
        raise ValueError("invalid_decision")
    now = _now() if now is None else int(now)
    text = text_for(db, campaign_id, kind)
    if not text:
        raise ValueError("no_text")
    key = _key(campaign_id, text["id"], guid, kind)
    target = {"retry": "failed", "assume_sent": "sent", "skip": "skipped"}[decision]
    reason = {"retry": "manual_retry_after_unknown", "assume_sent": "manual_proof_of_delivery",
              "skip": "manual_skip_after_unknown"}[decision]
    cur = db.conn.execute(
        "UPDATE contact_deliveries SET state=?, reason=?, last_checked=?, updated_at=?"
        " WHERE dkey=? AND state='unknown'",
        (target, reason, now, now, key),
    )
    db.conn.commit()
    return cur.rowcount == 1


# ------------------------------------------------------------------ recovery
def recover(db, now=None):
    """Whatever was in flight when the app died is unknown, not sent.

    Called on every app start and before every operation. It never resends: the
    rows become ``unknown`` and appear in the review list until someone decides.
    """
    now = _now() if now is None else int(now)
    rows = db.conn.execute(
        "SELECT dkey, campaign_id, guid, kind, attempts FROM contact_deliveries WHERE state='sending'"
    ).fetchall()
    for r in rows:
        db.conn.execute(
            "UPDATE contact_deliveries SET state='unknown', reason='operation_interrupted',"
            " last_checked=?, updated_at=? WHERE dkey=?",
            (now, now, r["dkey"]),
        )
    if rows:
        db.conn.execute(
            "INSERT INTO audit_log (account, action, detail, created_at) VALUES ('','delivery_recover',?,?)",
            (json.dumps({"count": len(rows), "keys": [r["dkey"] for r in rows]}), now),
        )
    db.conn.commit()
    return [dict(r) for r in rows]


# -------------------------------------------------------------------- queues
def queue(db, campaign_id, kind, limit=0, include_failed=True):
    """The exact list the next run may process — and nothing else.

    main   : people with no proven delivery (pending, optionally failed),
             reachable, valid id, no official restriction, not ``unknown``.
    verify : only people whose *main* row is sent for this campaign, whose verify
             row is still owed.

    A person already reached under another version of the same text is never in
    the queue: editing a text must not message the same people twice.
    """
    text = text_for(db, campaign_id, kind)
    if not text:
        return []
    states = ["pending"] + (["failed"] if include_failed else [])
    ph = ",".join("?" for _ in states)
    already = (
        "SELECT 1 FROM contact_deliveries d WHERE d.campaign_id=x.campaign_id"
        " AND d.guid=x.guid AND d.kind=x.kind AND d.text_id<>x.text_id"
        " AND d.state IN ('sent','confirmed','sending')"
    )
    if kind == "main":
        sql = (
            "SELECT * FROM contact_deliveries x WHERE x.campaign_id=? AND x.text_id=?"
            " AND x.kind='main' AND x.state IN (%s) AND x.reach='reachable'"
            " AND NOT EXISTS (" + already + ") ORDER BY x.id"
        ) % ph
        args = [campaign_id, text["id"]] + states
    elif kind == "verify":
        main_text = text_for(db, campaign_id, "main")
        if not main_text:
            return []
        # Verify is owed only to a proven main receiver who has not confirmed.
        sql = (
            "SELECT v.* FROM contact_deliveries v"
            " JOIN contact_deliveries m ON m.campaign_id=v.campaign_id AND m.guid=v.guid"
            "  AND m.kind='main' AND m.state='sent'"
            " WHERE v.campaign_id=? AND v.text_id=? AND v.kind='verify'"
            "  AND v.state IN (%s) AND v.reach='reachable'"
            "  AND NOT EXISTS (" + already.replace("x.", "v.") + ")"
            "  AND NOT EXISTS (SELECT 1 FROM contact_deliveries c WHERE c.campaign_id=v.campaign_id"
            "   AND c.guid=v.guid AND c.kind='main' AND c.state='confirmed')"
            " ORDER BY v.id"
        ) % ph
        args = [campaign_id, text["id"]] + states
    else:
        raise ValueError("invalid_kind")
    if limit:
        sql += " LIMIT ?"
        args.append(int(limit))
    return [dict(r) for r in db.conn.execute(sql, args).fetchall()]


def review_list(db, campaign_id, kind=None):
    """Rows a human must decide about (unproven outcomes), never auto-sent."""
    sql = ("SELECT * FROM contact_deliveries WHERE campaign_id=? AND state='unknown'")
    args = [campaign_id]
    if kind:
        sql += " AND kind=?"
        args.append(kind)
    return [dict(r) for r in db.conn.execute(sql + " ORDER BY id", args).fetchall()]


# --------------------------------------------------------------------- stats
def stats(db, campaign_id, kind=None):
    """Live numbers for one campaign, straight from the delivery table."""
    rows = db.conn.execute(
        "SELECT kind, state, reach, COUNT(*) c FROM contact_deliveries WHERE campaign_id=?"
        " GROUP BY kind, state, reach", (campaign_id,)).fetchall()
    out = {
        "campaign_id": campaign_id,
        "total_contacts": 0,
        "by_state": {},
        "by_reach": {},
        "by_kind": {},
        "duplicates": 0,
        "last_refresh": None,
    }
    per_kind = {}
    for r in rows:
        k = r["kind"]
        d = per_kind.setdefault(k, {"total": 0, "by_state": {}, "by_reach": {}})
        d["total"] += r["c"]
        d["by_state"][r["state"]] = d["by_state"].get(r["state"], 0) + r["c"]
        d["by_reach"][r["reach"]] = d["by_reach"].get(r["reach"], 0) + r["c"]
    if kind:
        per_kind = {kind: per_kind.get(kind, {"total": 0, "by_state": {}, "by_reach": {}})}
    out["by_kind"] = per_kind
    picked = per_kind.get(kind) if kind else per_kind.get("main", {"total": 0, "by_state": {}, "by_reach": {}})
    out["total_contacts"] = picked["total"]
    out["by_state"] = picked["by_state"]
    out["by_reach"] = picked["by_reach"]
    out["duplicates"] = duplicate_count(db, campaign_id)
    last = db.conn.execute(
        "SELECT created_at FROM campaign_refreshes WHERE campaign_id=? ORDER BY id DESC LIMIT 1",
        (campaign_id,),
    ).fetchone()
    out["last_refresh"] = last["created_at"] if last else None
    return out


def duplicate_count(db, campaign_id):
    """Contacts that share a phone number inside the same campaign audience."""
    row = db.conn.execute(
        "SELECT COUNT(*) c FROM ("
        "  SELECT c.phone, COUNT(DISTINCT c.guid) n FROM contacts c"
        "  JOIN campaigns ca ON ca.account=c.account"
        "  WHERE ca.id=? AND TRIM(IFNULL(c.phone,''))<>''"
        "  GROUP BY c.phone HAVING n>1)", (campaign_id,)).fetchone()
    return int(row["c"] or 0)


# ------------------------------------------------------------------- refresh
def refresh(db, campaign_id, source="ai", now=None):
    """The real work behind the "update stats with AI" button.

    Re-reads contacts and history, re-classifies reachability, re-derives every
    state, counts the result, stores the audit row and returns a report the UI
    can show without inventing anything.
    """
    now = _now() if now is None else int(now)
    camp = db.conn.execute("SELECT * FROM campaigns WHERE id=?", (campaign_id,)).fetchone()
    if not camp:
        raise ValueError("unknown_campaign")
    recovered = recover(db, now=now)
    synced = sync(db, campaign_id, now=now)
    st = stats(db, campaign_id)
    report = {
        "campaign_id": campaign_id,
        "campaign": {"name": camp["name"], "account": camp["account"], "kind": camp["kind"]},
        "computed_at": now,
        "source": source,
        "synced_rows": synced["rows"],
        "recovered_sending": len(recovered),
        "main": _kind_block(db, campaign_id, "main"),
        "verify": _kind_block(db, campaign_id, "verify"),
        "reach": st["by_reach"],
        "duplicates": st["duplicates"],
        "needs_review": len(review_list(db, campaign_id)),
        "last_refresh": None,
    }
    cur = db.conn.execute(
        "INSERT INTO campaign_refreshes (campaign_id, source, report_json, created_at) VALUES (?,?,?,?)",
        (campaign_id, source, json.dumps(report, ensure_ascii=False), now),
    )
    db.conn.commit()
    report["report_id"] = cur.lastrowid
    report["last_refresh"] = now
    return report


def status_report(db, campaign_id, now=None, source="status_button"):
    """The honest answer behind «به‌روزرسانی وضعیت ارسال».

    It re-reads the real rows (nothing is sent): interrupted operations become
    ``unknown``, contacts added after the campaign are materialised, every state
    is re-derived, and one report row is stored with its timestamp. The result is
    deliberately small — the numbers the user asked for — while the full detail
    stays in the tables and in `campaign_refreshes`.
    """
    now = _now() if now is None else int(now)
    camp = db.conn.execute("SELECT * FROM campaigns WHERE id=?", (campaign_id,)).fetchone()
    if not camp:
        raise ValueError("unknown_campaign")
    recovered = recover(db, now=now)
    synced = sync(db, campaign_id, now=now)
    full = refresh(db, campaign_id, source=source, now=now)

    main_text = text_for(db, campaign_id, "main")
    ver_text = text_for(db, campaign_id, "verify")

    def counts(text, kind):
        if not text:
            return {}
        rows = db.conn.execute(
            "SELECT state, COUNT(*) c FROM contact_deliveries WHERE campaign_id=? AND kind=?"
            " AND text_id=? GROUP BY state", (campaign_id, kind, text["id"])).fetchall()
        return {r["state"]: r["c"] for r in rows}

    m = counts(main_text, "main")
    v = counts(ver_text, "verify")
    main_sent = m.get("sent", 0) + m.get("confirmed", 0)
    main_open = m.get("pending", 0) + m.get("failed", 0)
    main_unknown = m.get("unknown", 0)
    verify_sent = v.get("sent", 0) + v.get("confirmed", 0)
    # A confirmation is only owed to somebody whose main message is proven.
    awaiting = 0
    not_allowed = 0
    if ver_text and main_text:
        awaiting = db.conn.execute(
            "SELECT COUNT(*) c FROM contact_deliveries v JOIN contact_deliveries m"
            " ON m.campaign_id=v.campaign_id AND m.guid=v.guid AND m.kind='main' AND m.text_id=?"
            " WHERE v.campaign_id=? AND v.kind='verify' AND v.text_id=?"
            " AND m.state IN ('sent','confirmed') AND v.state IN ('pending','failed')",
            (main_text["id"], campaign_id, ver_text["id"])).fetchone()["c"]
        not_allowed = db.conn.execute(
            "SELECT COUNT(*) c FROM contact_deliveries v JOIN contact_deliveries m"
            " ON m.campaign_id=v.campaign_id AND m.guid=v.guid AND m.kind='main' AND m.text_id=?"
            " WHERE v.campaign_id=? AND v.kind='verify' AND v.text_id=?"
            " AND m.state NOT IN ('sent','confirmed')",
            (main_text["id"], campaign_id, ver_text["id"])).fetchone()["c"]
    # Engine/database contradictions are never guessed away: they become review items.
    mismatches = db.conn.execute(
        "SELECT COUNT(*) c FROM contact_deliveries v JOIN contact_deliveries m"
        " ON m.campaign_id=v.campaign_id AND m.guid=v.guid AND m.kind='main'"
        " WHERE v.campaign_id=? AND v.kind='verify' AND v.state IN ('sent','confirmed')"
        " AND m.state NOT IN ('sent','confirmed')", (campaign_id,)).fetchone()["c"]
    out = {
        "campaign_id": campaign_id,
        "checked_at": now,
        "report_id": full.get("report_id"),
        "recovered": len(recovered),
        "synced_rows": synced.get("rows", 0),
        "main": {
            "sent": main_sent,
            "not_sent": main_open,
            "unknown": main_unknown,
            "failed": m.get("failed", 0),
            "total": sum(m.values()),
            "text_version": (_version_number(db, campaign_id, "main", main_text["id"]) if main_text else 0),
        },
        "verify": {
            "sent": verify_sent,
            "awaiting": awaiting,
            "not_allowed": not_allowed,
            "unknown": v.get("unknown", 0),
            "total": sum(v.values()),
            "text_version": (_version_number(db, campaign_id, "verify", ver_text["id"]) if ver_text else 0),
        },
        "needs_review": len(review_list(db, campaign_id)) + mismatches,
        "mismatches": mismatches,
    }
    return out


def diagnose(db, campaign_id, kind):
    """Why is "remaining" zero? Answer from the rows, never from a guess.

    The screen shows this when the queue is empty, so a zero can never look like
    a successful run: it names the real reason (no text, no contacts, unsynced
    contacts, everything already reached, carried over from an older version,
    unreachable recipients, or verify before any main send).
    """
    camp = db.conn.execute("SELECT * FROM campaigns WHERE id=?", (campaign_id,)).fetchone()
    account = camp["account"] if camp else ""
    out = {
        "kind": kind,
        "contacts_total": 0,
        "synced_contacts": 0,
        "text_present": False,
        "text_version": 0,
        "rows": 0,
        "pending": 0, "failed": 0, "sending": 0, "sent": 0, "confirmed": 0,
        "unknown": 0, "unreachable": 0, "restricted": 0, "invalid": 0,
        "previously_sent": 0,
        "main_sent": 0,
        "remaining": 0,
        "reasons": [],
    }
    if not camp:
        out["reasons"] = ["unknown_campaign"]
        return out
    out["contacts_total"] = db.conn.execute(
        "SELECT COUNT(*) c FROM contacts WHERE account=?", (account,)).fetchone()["c"]
    text = text_for(db, campaign_id, kind)
    out["text_present"] = bool(text)
    if not text:
        out["reasons"] = ["no_text"] if out["contacts_total"] else ["no_text", "no_contacts"]
        return out
    out["text_version"] = _version_number(db, campaign_id, kind, text["id"])
    rows = db.conn.execute(
        "SELECT state, reach, reason, COUNT(*) c FROM contact_deliveries"
        " WHERE campaign_id=? AND kind=? AND text_id=? GROUP BY state, reach, reason",
        (campaign_id, kind, text["id"])).fetchall()
    reaches = {}
    for r in rows:
        out["rows"] += r["c"]
        reaches[r["reach"]] = reaches.get(r["reach"], 0) + r["c"]
        if r["state"] in out:
            out[r["state"]] += r["c"]
        if r["state"] in ("sent", "confirmed") and r["reason"] == "previous_version":
            out["previously_sent"] += r["c"]
    out["by_reach"] = reaches
    out["not_reachable"] = sum(c for k, c in reaches.items() if k != "reachable")
    if out["unreachable"] == 0:
        out["unreachable"] = out["not_reachable"]
    out["synced_contacts"] = db.conn.execute(
        "SELECT COUNT(DISTINCT guid) c FROM contact_deliveries WHERE campaign_id=? AND kind=? AND text_id=?",
        (campaign_id, kind, text["id"])).fetchone()["c"]
    if kind == "verify":
        main_text = text_for(db, campaign_id, "main")
        if main_text:
            out["main_sent"] = db.conn.execute(
                "SELECT COUNT(*) c FROM contact_deliveries WHERE campaign_id=? AND kind='main'"
                " AND text_id=? AND state IN ('sent','confirmed')",
                (campaign_id, main_text["id"])).fetchone()["c"]
    remaining = len(queue(db, campaign_id, kind))
    out["remaining"] = remaining
    reasons = out["reasons"]
    if out["contacts_total"] == 0:
        reasons.append("no_contacts")
    elif out["synced_contacts"] < out["contacts_total"]:
        reasons.append("not_synced")
    if remaining == 0:
        if out["rows"] and out["previously_sent"] >= out["sent"] + out["confirmed"] and out["previously_sent"]:
            reasons.append("carried_previous_version")
        if out["sent"] + out["confirmed"] and not out["previously_sent"]:
            reasons.append("already_reached")
        if out["not_reachable"]:
            reasons.append("unreachable_only")
        if kind == "verify" and out["main_sent"] == 0:
            reasons.append("verify_needs_main")
    if not reasons:
        reasons.append("queue_ready" if remaining else "nothing_queued")
    return out


def _kind_block(db, campaign_id, kind):
    text = text_for(db, campaign_id, kind)
    block = {
        "kind": kind,
        "text_id": text["id"] if text else None,
        "has_text": bool(text),
        "total": 0,
        "sent": 0,
        "confirmed": 0,
        "awaiting": 0,
        "remaining": 0,
        "failed": 0,
        "unknown": 0,
        "unreachable": 0,
        "restricted": 0,
        "skipped": 0,
        "sending": 0,
        "pending": 0,
    }
    if not text:
        return block
    rows = db.conn.execute(
        "SELECT state, COUNT(*) c FROM contact_deliveries WHERE campaign_id=? AND kind=? AND text_id=?"
        " GROUP BY state", (campaign_id, kind, text["id"])).fetchall()
    counts = {r["state"]: r["c"] for r in rows}
    block["total"] = sum(counts.values())
    for k in ("sent", "confirmed", "failed", "unknown", "unreachable", "restricted",
              "skipped", "sending", "pending"):
        block[k] = counts.get(k, 0)
    # "Remaining" must equal what the engine would actually offer, otherwise the
    # screen promises a number the preview then refuses to run.
    queued = len(queue(db, campaign_id, kind))
    if kind == "main":
        block["remaining"] = queued
        block["awaiting"] = block["sent"]
    else:
        main_text = text_for(db, campaign_id, "main")
        if main_text:
            delivered = db.conn.execute(
                "SELECT COUNT(*) c FROM contact_deliveries m JOIN contact_deliveries v"
                " ON v.campaign_id=m.campaign_id AND v.guid=m.guid AND v.kind='verify'"
                " WHERE m.campaign_id=? AND m.text_id=? AND m.kind='main'"
                " AND m.state='sent' AND v.text_id=?"
                " AND v.state IN ('pending','failed')",
                (campaign_id, main_text["id"], text["id"])).fetchone()["c"]
            block["awaiting"] = int(delivered or 0)
        block["remaining"] = queued
    return block


# ------------------------------------------------------------------ campaigns
def create_campaign(db, account, name, main_body, verify_body="", kind="main"):
    """Create (or reuse) the campaign that owns the two texts.

    Reusing instead of duplicating matters: the idempotency key starts with the
    campaign id, so two runs of the same campaign must share one row set.
    """
    from .db import content_hash

    now = _now()
    h = content_hash(main_body)
    if not h:
        raise ValueError("empty_main_text")
    row = db.conn.execute(
        "SELECT * FROM campaigns WHERE account=? AND content_hash=? AND name=?",
        (account, h, name),
    ).fetchone()
    if row:
        camp = dict(row)
    else:
        cur = db.conn.execute(
            "INSERT INTO campaigns (account, kind, name, body, content_hash, status, created_at, updated_at)"
            " VALUES (?,?,?,?,?,'draft',?,?)",
            (account, kind, name, main_body, h, now, now),
        )
        db.conn.commit()
        camp = dict(db.conn.execute("SELECT * FROM campaigns WHERE id=?", (cur.lastrowid,)).fetchone())
    ensure_text(db, camp["id"], "main", main_body)
    if verify_body:
        ensure_text(db, camp["id"], "verify", verify_body)
    return camp


# ------------------------------------------------------------ chat persistence
def chat_new_session(db, title="", account="", sid=None):
    """A conversation lives in the database, so closing the app is not a delete."""
    import uuid

    now = _now()
    sid = sid or uuid.uuid4().hex
    db.conn.execute(
        "INSERT INTO chat_sessions (id, title, account, created_at, updated_at) VALUES (?,?,?,?,?)",
        (sid, title[:120], account, now, now),
    )
    db.conn.commit()
    return {"id": sid, "title": title[:120], "account": account, "created_at": now, "updated_at": now}


def chat_sessions(db, limit=30):
    rows = db.conn.execute(
        "SELECT s.id, s.title, s.account, s.created_at, s.updated_at,"
        " (SELECT COUNT(*) FROM chat_messages m WHERE m.session_id=s.id) AS messages"
        " FROM chat_sessions s ORDER BY s.updated_at DESC, s.rowid DESC LIMIT ?", (int(limit),)).fetchall()
    return [dict(r) for r in rows]


def chat_append(db, session_id, role, body, meta=None):
    if role not in ("user", "art"):
        raise ValueError("invalid_role")
    if not (session_id or "").strip():
        raise ValueError("no_session")
    now = _now()
    exists = db.conn.execute("SELECT id FROM chat_sessions WHERE id=?", (session_id,)).fetchone()
    if not exists:
        raise ValueError("unknown_session")
    cur = db.conn.execute(
        "INSERT INTO chat_messages (session_id, role, body, meta_json, created_at) VALUES (?,?,?,?,?)",
        (session_id, role, body, json.dumps(meta or {}, ensure_ascii=False), now),
    )
    db.conn.execute("UPDATE chat_sessions SET updated_at=? WHERE id=?", (now, session_id))
    # The first user line becomes the title, so the history list is readable.
    if role == "user":
        db.conn.execute(
            "UPDATE chat_sessions SET title=? WHERE id=? AND (title IS NULL OR title='')",
            ((body or "").strip()[:60], session_id),
        )
    db.conn.commit()
    return {"id": cur.lastrowid, "created_at": now}


def chat_search(db, query, limit=30):
    """Find old conversations by their text (mandate §10: history search).

    A session can match through its title or through any message. The snippet
    comes from the newest message that really contains the query; when the match
    came from the title, the title is the snippet. One row per session.
    """
    q = (query or "").strip()
    if not q:
        return []
    safe = q.replace("%", "").replace("_", "")
    like = "%" + safe + "%"
    needle = safe.lower()
    rows = db.conn.execute(
        "SELECT m.session_id AS sid, m.role, m.body, m.created_at,"
        "       s.title AS title,"
        " (SELECT COUNT(*) FROM chat_messages x WHERE x.session_id=s.id) AS messages"
        "  FROM chat_messages m JOIN chat_sessions s ON s.id=m.session_id"
        " WHERE m.body LIKE ? OR s.title LIKE ?"
        " ORDER BY m.id DESC LIMIT ?",
        (like, like, int(limit) * 4),
    ).fetchall()
    best = {}
    for r in rows:
        body = r["body"] or ""
        title = r["title"] or ""
        in_body = needle in body.lower()
        if not in_body and needle not in title.lower():
            continue
        cur = best.get(r["sid"])
        # Prefer a real body match; among equals keep the newest (rows arrive
        # newest first, so the first one seen wins).
        if cur is None or (not cur["in_body"] and in_body):
            idx = body.lower().find(needle)
            start = max(0, idx - 40) if idx >= 0 else 0
            best[r["sid"]] = {
                "id": r["sid"],
                "title": title,
                "role": r["role"],
                "messages": r["messages"],
                "created_at": r["created_at"],
                "snippet": (body[start:start + 120] if in_body else title),
                "in_body": in_body,
            }
    out = list(best.values())
    for row in out:
        row.pop("in_body", None)
    return out[:int(limit)]


def chat_messages(db, session_id, limit=500):
    rows = db.conn.execute(
        "SELECT id, role, body, meta_json, created_at FROM chat_messages"
        " WHERE session_id=? ORDER BY id LIMIT ?", (session_id, int(limit))).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        try:
            d["meta"] = json.loads(d.pop("meta_json") or "{}")
        except Exception:
            d["meta"] = {}
            d.pop("meta_json", None)
        out.append(d)
    return out


def chat_clear(db, session_id):
    cur = db.conn.execute("DELETE FROM chat_messages WHERE session_id=?", (session_id,))
    db.conn.execute("UPDATE chat_sessions SET updated_at=? WHERE id=?", (_now(), session_id))
    db.conn.commit()
    return {"deleted": cur.rowcount}


def chat_delete(db, session_id):
    db.conn.execute("DELETE FROM chat_messages WHERE session_id=?", (session_id,))
    cur = db.conn.execute("DELETE FROM chat_sessions WHERE id=?", (session_id,))
    db.conn.commit()
    return {"deleted": cur.rowcount}
