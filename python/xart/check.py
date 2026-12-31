"""Per-account delivery check (mandate §13, §15, §16).

One account, one campaign, fifteen numbered steps, and a saved report. The check
never invents a number: every step is computed from `contact_deliveries`,
`message_history`, `phone_confirmations` and — when the caller supplies it — the
service history for each contact, matched by the detection engine.

Nothing here talks to the network. The bridge fetches the history and passes it
in, so this module stays testable and can be re-run offline after a crash.

Step numbering is fixed, because the UI and the report show it:

 1 contacts           6 verify text       11 receivers not confirmed
 2 unique ids         7 main history      12 confirmed
 3 reachability       8 verify history    13 unknown
 4 active campaign    9 successful main   14 final stats
 5 main text         10 non-receivers     15 saved report
"""
import json
import time

from . import delivery as D
from . import detect as X

STEPS = [
    (1, "contacts"),
    (2, "unique_ids"),
    (3, "reachability"),
    (4, "campaign"),
    (5, "main_text"),
    (6, "verify_text"),
    (7, "main_history"),
    (8, "verify_history"),
    (9, "main_delivered"),
    (10, "non_receivers"),
    (11, "awaiting_confirmation"),
    (12, "confirmed"),
    (13, "unknown"),
    (14, "stats"),
    (15, "report"),
]

_REPORT_SCHEMA = """
CREATE TABLE IF NOT EXISTS account_checks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account TEXT NOT NULL,
    campaign_id INTEGER NOT NULL,
    created_at INTEGER NOT NULL,
    source TEXT NOT NULL DEFAULT 'local_db',
    report_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_checks_account ON account_checks(account, created_at);

CREATE TABLE IF NOT EXISTS detections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account TEXT NOT NULL,
    campaign_id INTEGER NOT NULL,
    guid TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT '',
    direction TEXT NOT NULL DEFAULT 'out',
    message_id TEXT DEFAULT '',
    decision TEXT NOT NULL,
    confidence REAL NOT NULL DEFAULT 0,
    reason TEXT DEFAULT '',
    text_id INTEGER DEFAULT 0,
    text_version INTEGER DEFAULT 0,
    created_at INTEGER NOT NULL,
    UNIQUE(account, campaign_id, guid, direction, message_id, decision)
);
CREATE INDEX IF NOT EXISTS idx_det_contact ON detections(account, campaign_id, guid);
"""


def init(db):
    db.conn.executescript(_REPORT_SCHEMA)
    # Older databases gain the version columns without losing a row.
    have = {r[1] for r in db.conn.execute("PRAGMA table_info(detections)").fetchall()}
    for name in ("text_id", "text_version"):
        if name not in have:
            db.conn.execute("ALTER TABLE detections ADD COLUMN %s INTEGER DEFAULT 0" % name)
    db.conn.commit()


def _now():
    return int(time.time())


# ------------------------------------------------------------------ detections
def record_detection(db, account, campaign_id, guid, hit, direction="out", now=None):
    """Store one detection with its reason and confidence. Idempotent."""
    now = _now() if now is None else int(now)
    db.conn.execute(
        "INSERT OR IGNORE INTO detections (account, campaign_id, guid, kind, direction,"
        " message_id, decision, confidence, reason, text_id, text_version, created_at)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (account, campaign_id, guid, hit.get("kind", ""), direction,
         str(hit.get("message_id") or ""), hit.get("decision", ""),
         float(hit.get("confidence") or 0.0), hit.get("reason", ""),
         int(hit.get("text_id") or 0), int(hit.get("text_version") or 0), now),
    )
    db.conn.commit()


def detections_for(db, account, campaign_id=None, guid=None, limit=200):
    sql = "SELECT * FROM detections WHERE account=?"
    args = [account]
    if campaign_id:
        sql += " AND campaign_id=?"
        args.append(campaign_id)
    if guid:
        sql += " AND guid=?"
        args.append(guid)
    sql += " ORDER BY id DESC LIMIT ?"
    args.append(int(limit))
    return [dict(r) for r in db.conn.execute(sql, args).fetchall()]


# ------------------------------------------------------------------ history
def apply_history(db, campaign_id, account, history, now=None):
    """Re-derive what the service history proves, without ever downgrading.

    `history` maps guid -> list of messages ({'id','text','out'}) oldest first.
    Returns per-guid decisions so the caller can report them.
    """
    now = _now() if now is None else int(now)
    active = {
        "main": (D.text_for(db, campaign_id, "main") or {}).get("body", ""),
        "verify": (D.text_for(db, campaign_id, "verify") or {}).get("body", ""),
    }
    # Older versions stay part of the reference set: an old message in the chat
    # is still the campaign's text, and editing the text never rewrites history.
    candidates = {
        kind: [v for v in D.versions(db, campaign_id, kind)] for kind in ("main", "verify")
    }
    texts = active
    def best(body):
        """Best (kind, version) match for one message across every version."""
        winner = None
        for kind in ("main", "verify"):
            for v in candidates.get(kind) or []:
                m = X.match_text(body, v["body"], kind)
                if winner is None or m["confidence"] > winner["confidence"]:
                    winner = dict(m, kind=kind, text_id=v["id"], text_version=v["version"])
        return winner or {"decision": "not_matched", "kind": "", "confidence": 0.0,
                          "reason": "no_config", "text_id": 0, "text_version": 0}

    out = {}
    for guid, messages in (history or {}).items():
        hits = []
        seen = set()
        for msg in messages or []:
            body_ = msg.get("text") or msg.get("body") or ""
            hit = best(body_)
            if hit["decision"] in ("main", "verify"):
                key = (hit["kind"], X.skeleton(body_))
                if key in seen:
                    hit = dict(hit, decision="duplicate", confidence=1.0, reason="duplicate")
                else:
                    seen.add(key)
            hits.append(dict(hit, message_id=str(msg.get("id") or msg.get("message_id") or ""),
                             out=bool(msg.get("out", True))))
        for h in hits:
            record_detection(db, account, campaign_id, guid, h, "out", now)
        main_hit = next((h for h in hits if h["decision"] == "main"), None)
        verify_hit = next((h for h in hits if h["decision"] == "verify"), None)
        # A reply is what the contact wrote back to us.
        replies = [m for m in messages if not m.get("out", True)]
        verify_mid = str((verify_hit or {}).get("message_id") or "")
        confirm = None
        for m in replies:
            link = str(m.get("reply_to") or m.get("reply_to_message_id") or "")
            # "linked" means this message is a direct reply to the verify message,
            # not merely that the verify message exists in the chat.
            linked = bool(link and verify_mid and link == verify_mid)
            r = X.reply_is_confirmation(
                m.get("text") or "",
                texts["verify"],
                replied_to_verify=linked,
                has_verify_in_history=bool(verify_hit),
                main_in_history=bool(main_hit),
            )
            record_detection(db, account, campaign_id, guid,
                             dict(r, decision="reply", kind="verify",
                                  message_id=str(m.get("id") or "")), "in", now)
            if r["confirmed"]:
                confirm = r
                break
        if main_hit:
            _upgrade(db, campaign_id, guid, "main", "sent",
                     server_message_id=str(main_hit.get("message_id") or ""),
                     reason="history:%s" % main_hit["reason"], now=now,
                     text_id=main_hit.get("text_id") or 0)
        if verify_hit:
            _upgrade(db, campaign_id, guid, "verify", "sent",
                     server_message_id=str(verify_hit.get("message_id") or ""),
                     reason="history:%s" % verify_hit["reason"], now=now,
                     text_id=verify_hit.get("text_id") or 0)
        if confirm and main_hit:
            _upgrade(db, campaign_id, guid, "main", "confirmed", reason="confirmed_reply", now=now,
                     text_id=main_hit.get("text_id") or 0)
            db.conn.execute(
                "INSERT INTO phone_confirmations (account, guid, phone, status, response_text, updated_at)"
                " VALUES (?,?,?,?,?,?) ON CONFLICT(account, guid) DO UPDATE SET"
                " status='CONFIRMED', response_text=excluded.response_text, updated_at=excluded.updated_at",
                (account, guid, "", "CONFIRMED", confirm.get("reason", ""), now),
            )
        elif verify_hit and not confirm:
            # The contact received the verify text but has not confirmed: this is
            # "awaiting", not "confirmed" and not "failed".
            db.conn.execute(
                "UPDATE contact_deliveries SET reason=CASE WHEN reason='' THEN 'awaiting_confirmation' ELSE reason END,"
                " last_checked=?, updated_at=? WHERE campaign_id=? AND guid=? AND kind='verify'"
                " AND state IN ('pending','unknown')",
                (now, now, campaign_id, guid),
            )
        out[guid] = {
            "main": main_hit["reason"] if main_hit else "",
            "verify": verify_hit["reason"] if verify_hit else "",
            "confirmed": bool(confirm),
            "confidence": (confirm or {}).get("confidence", 0.0),
        }
    db.conn.commit()
    return out


_RANK = {"pending": 0, "failed": 0, "unknown": 1, "unreachable": 1, "restricted": 1,
         "skipped": 1, "sending": 2, "sent": 3, "confirmed": 4}


def _upgrade(db, campaign_id, guid, kind, state, server_message_id="", reason="", now=None,
             text_id=0):
    """Move a row forward only.

    A recorded success is never overwritten by weaker or older evidence, and a
    confirmation may be added on top of a proven send.

    `text_id` names the version the evidence belongs to (the message matched that
    version's text). Proof found on an older version is mirrored onto the active
    version as `previously_sent` — the contact did receive the campaign text, and
    pretending otherwise would resend to them.
    """
    now = _now() if now is None else int(now)
    row = None
    if text_id:
        row = db.conn.execute(
            "SELECT * FROM contact_deliveries WHERE campaign_id=? AND guid=? AND kind=? AND text_id=?",
            (campaign_id, guid, kind, int(text_id)),
        ).fetchone()
    if not row:
        row = db.conn.execute(
            "SELECT * FROM contact_deliveries WHERE campaign_id=? AND guid=? AND kind=?",
            (campaign_id, guid, kind),
        ).fetchone()
    if not row:
        return False
    cur = row["state"]
    forward = _RANK.get(state, 0) > _RANK.get(cur, 0) or (state == "confirmed" and cur == "sent")
    if not forward:
        return False
    db.conn.execute(
        "UPDATE contact_deliveries SET state=?,"
        " server_message_id=CASE WHEN ?<>'' THEN ? ELSE server_message_id END,"
        " reason=?, last_checked=?, updated_at=? WHERE id=?",
        (state, server_message_id, server_message_id, reason, now, now, row["id"]),
    )
    active_id = D.active_text_id(db, campaign_id, kind)
    if active_id and row["text_id"] != active_id:
        act = db.conn.execute(
            "SELECT * FROM contact_deliveries WHERE campaign_id=? AND guid=? AND kind=? AND text_id=?",
            (campaign_id, guid, kind, active_id),
        ).fetchone()
        if act and _RANK.get(act["state"], 0) < _RANK.get(state, 0):
            db.conn.execute(
                "UPDATE contact_deliveries SET state=?, reason='previously_sent', updated_at=? WHERE id=?",
                (state, now, act["id"]),
            )
    db.conn.commit()
    return True


# ------------------------------------------------------------------ the check
def _contacts(db, account):
    rows = db.conn.execute(
        "SELECT guid, display_name, phone, state FROM contacts WHERE account=? ORDER BY guid",
        (account,)).fetchall()
    return [dict(r) for r in rows]


def run(db, account, campaign_id=None, history=None, now=None, save=True, source="local_db"):
    """The fifteen steps for one account. Pure aggregation over real rows."""
    now = _now() if now is None else int(now)
    init(db)
    if campaign_id is None:
        row = db.conn.execute(
            "SELECT id FROM campaigns WHERE account=? ORDER BY id DESC LIMIT 1", (account,)
        ).fetchone()
        campaign_id = row["id"] if row else None

    contacts = _contacts(db, account)
    guids = [c["guid"] for c in contacts]
    unique = len(set(guids))
    duplicate_ids = len(guids) - unique

    camp = None
    if campaign_id:
        r = db.conn.execute("SELECT * FROM campaigns WHERE id=?", (campaign_id,)).fetchone()
        camp = dict(r) if r else None

    texts = {"main": "", "verify": "", "main_id": None, "verify_id": None}
    if camp:
        m = D.text_for(db, campaign_id, "main")
        v = D.text_for(db, campaign_id, "verify")
        texts = {"main": (m or {}).get("body", ""), "verify": (v or {}).get("body", ""),
                 "main_id": (m or {}).get("id"), "verify_id": (v or {}).get("id")}

    delivery_rows = {}
    if camp:
        for r in db.conn.execute(
            "SELECT * FROM contact_deliveries WHERE campaign_id=? ORDER BY id", (campaign_id,)
        ).fetchall():
            delivery_rows.setdefault(r["guid"], {})[r["kind"]] = dict(r)

    hist = {}
    if camp:
        for r in db.conn.execute(
            "SELECT guid, kind, status, server_message_id, created_at FROM message_history"
            " WHERE account=? AND campaign_id=? ORDER BY id", (account, campaign_id)
        ).fetchall():
            hist.setdefault(r["guid"], []).append(dict(r))

    history_report = apply_history(db, campaign_id, account, history, now) if (camp and history) else {}

    unreachable = sum(1 for c in contacts
                      if (delivery_rows.get(c["guid"], {}).get("main") or {}).get("reach") in
                      ("invalid_id", "no_private_chat"))
    restricted = sum(1 for c in contacts
                     if (delivery_rows.get(c["guid"], {}).get("main") or {}).get("state") == "restricted")

    main_states = {}
    verify_states = {}
    for c in contacts:
        row = delivery_rows.get(c["guid"], {})
        main_states[c["guid"]] = (row.get("main") or {}).get("state", "pending")
        verify_states[c["guid"]] = (row.get("verify") or {}).get("state", "pending")

    main_delivered = [g for g, s in main_states.items() if s in ("sent", "confirmed")]
    confirmed = [g for g, s in main_states.items() if s == "confirmed"]
    failed = [g for g, s in main_states.items() if s == "failed"]
    unknown = [g for g, s in main_states.items() if s == "unknown"]
    non_receivers = [g for g, s in main_states.items() if s not in ("sent", "confirmed")]
    awaiting = [g for g in main_delivered if g not in confirmed]
    verify_delivered = [g for g, s in verify_states.items() if s in ("sent", "confirmed")]
    verify_awaiting = [g for g in main_delivered if g not in set(confirmed)]

    def ids(group):
        return sorted(group)

    stats = {
        "total": len(contacts),
        "main_delivered": len(main_delivered),
        "main_remaining": len(non_receivers),
        "verify_delivered": len(verify_delivered),
        "main_receivers_without_verify": len(verify_awaiting),
        "failed": len(failed),
        "unknown": len(unknown),
        "unreachable": unreachable,
        "restricted": restricted,
        "confirmed": len(confirmed),
        "non_receivers": len(non_receivers),
        "awaiting_confirmation": len(awaiting),
    }
    # Consistency rules the UI relies on: no contact in two contradictory groups.
    assert stats["main_delivered"] + stats["main_remaining"] == stats["total"], "totals must add up"
    assert stats["confirmed"] <= stats["main_delivered"]

    steps = []
    for n, key in STEPS:
        if key == "campaign":
            value = camp["id"] if camp else 0
        elif key == "main_text":
            value = bool(texts["main"])
        elif key == "verify_text":
            value = bool(texts["verify"])
        elif key == "main_history":
            value = sum(1 for g in hist if any(h["kind"] == "main" for h in hist[g]))
        elif key == "verify_history":
            value = sum(1 for g in hist if any(h["kind"] == "verify" for h in hist[g]))
        elif key == "contacts":
            value = len(contacts)
        elif key == "unique_ids":
            value = unique
        elif key == "reachability":
            value = len(contacts) - unreachable - restricted
        elif key == "report":
            value = 1 if save else 0
        else:
            value = stats.get(key, 0)
        steps.append({"n": n, "key": key, "value": value})

    report = {
        "account": account,
        "campaign_id": campaign_id,
        "created_at": now,
        "source": source if not history else "service+local_db",
        "history_checked": bool(history),
        "texts": {"main": texts["main"], "verify": texts["verify"]},
        "steps": steps,
        "stats": stats,
        "groups": {
            "main_delivered": ids(main_delivered),
            "non_receivers": ids(non_receivers),
            "awaiting_confirmation": ids(awaiting),
            "confirmed": ids(confirmed),
            "failed": ids(failed),
            "unknown": ids(unknown),
        },
        "history": history_report,
        "needs_check": [] if (history and camp) else ["server_history"],
    }
    if save and campaign_id:
        db.conn.execute(
            "INSERT INTO account_checks (account, campaign_id, created_at, source, report_json)"
            " VALUES (?,?,?,?,?)",
            (account, campaign_id, now, report["source"], json.dumps(report, ensure_ascii=False)),
        )
        db.conn.commit()
    return report


def last_report(db, account):
    init(db)
    row = db.conn.execute(
        "SELECT report_json FROM account_checks WHERE account=? ORDER BY id DESC LIMIT 1", (account,)
    ).fetchone()
    return json.loads(row["report_json"]) if row else None
