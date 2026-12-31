"""SQLite persistence, deduplication, and state-machine engine for xArt Shad 5.0.2.

Enforces database-level rules for:
  * Normalized message content hashing (SHA-256)
  * Strict deduplication across campaigns (never re-send identical delivered messages)
  * Strict Phone Confirmation ordering (requires prior MAIN_SENT)
  * Per-contact state machine:
      MAIN_PENDING, MAIN_SENT, MAIN_FAILED,
      CONFIRMATION_PENDING, CONFIRMATION_SENT, CONFIRMATION_FAILED,
      CONFIRMED, UNKNOWN
  * Consent / permission enforcement (opted_in == 1)
  * Full Account Scanner result persistence
"""

import hashlib
import os
import re
import sqlite3
import time

VALID_STATES = (
    # message lifecycle
    "MAIN_PENDING",
    "MAIN_SENT",
    "MAIN_FAILED",
    "CONFIRMATION_PENDING",
    "CONFIRMATION_SENT",
    "CONFIRMATION_FAILED",
    "CONFIRMED",
    "UNKNOWN",
    # scan / audience states (independent, never merged with each other)
    "NOT_SCANNED",
    "MAIN_NOT_SENT",
    "NO_PRIVATE_CHAT",
    "MAIN_STATUS_UNKNOWN",
    "CONFIRMATION_RECEIVED",
    "CONFIRMATION_NOT_RECEIVED",
)

# States that mean "the main message is proven delivered".
MAIN_SENT_STATES = ("MAIN_SENT", "CONFIRMATION_PENDING", "CONFIRMATION_SENT",
                    "CONFIRMED", "CONFIRMATION_RECEIVED", "CONFIRMATION_FAILED")

_WS_RE = re.compile(r"\s+")
_AR_FA_MAP = str.maketrans({
    "\u064a": "\u06cc",  # Arabic Yeh -> Persian Yeh
    "\u0643": "\u06a9",  # Arabic Kaf -> Persian Kaf
    "\u0629": "\u0647",  # Teh Marbuta -> Heh
    "\u200c": " ",       # Zero-width non-joiner (نیم‌فاصله) -> space
    "\u200f": "",        # RLM
    "\u200e": "",        # LRM
    "\u0623": "\u0627",  # Alef with hamza above -> alef
    "\u0625": "\u0627",  # Alef with hamza below -> alef
    "\u0622": "\u0627",  # Alef with madda     -> alef
    "\u0671": "\u0627",  # Alef wasla          -> alef
    "\u0649": "\u06cc",  # Alef maksura        -> Persian yeh
})


def normalize_text(text):
    t = (text or "").translate(_AR_FA_MAP)
    return _WS_RE.sub(" ", t.strip().lower())


def content_hash(text):
    norm = normalize_text(text)
    if not norm:
        return ""
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()


def _now():
    return int(time.time())


class ShadDB:
    def __init__(self, path):
        self.path = path
        if path != ":memory:":
            parent = os.path.dirname(os.path.abspath(path))
            if parent and not os.path.exists(parent):
                os.makedirs(parent, exist_ok=True)
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self._init_schema()

    def close(self):
        try:
            self.conn.close()
        except Exception:
            pass

    def _init_schema(self):
        cur = self.conn.cursor()
        cur.executescript(
            """
            PRAGMA journal_mode=WAL;
            PRAGMA foreign_keys=ON;
            PRAGMA busy_timeout=5000;

            CREATE TABLE IF NOT EXISTS contacts (
                account TEXT NOT NULL,
                guid TEXT NOT NULL,
                display_name TEXT DEFAULT '',
                phone TEXT DEFAULT '',
                username TEXT DEFAULT '',
                last_online INTEGER DEFAULT 0,
                state TEXT DEFAULT 'UNKNOWN',
                updated_at INTEGER DEFAULT 0,
                PRIMARY KEY (account, guid)
            );

            CREATE TABLE IF NOT EXISTS contact_permissions (
                account TEXT NOT NULL,
                guid TEXT NOT NULL,
                opted_in INTEGER NOT NULL DEFAULT 0,
                source TEXT DEFAULT '',
                updated_at INTEGER DEFAULT 0,
                PRIMARY KEY (account, guid)
            );

            CREATE TABLE IF NOT EXISTS message_templates (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                kind TEXT NOT NULL, -- 'main' | 'verify'
                name TEXT NOT NULL,
                body TEXT NOT NULL,
                content_hash TEXT NOT NULL,
                created_at INTEGER NOT NULL,
                updated_at INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS campaigns (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                account TEXT NOT NULL,
                kind TEXT NOT NULL, -- 'main' | 'verify'
                name TEXT NOT NULL,
                body TEXT NOT NULL,
                content_hash TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'draft', -- draft|running|paused|completed|cancelled
                eligible_count INTEGER DEFAULT 0,
                sent_count INTEGER DEFAULT 0,
                failed_count INTEGER DEFAULT 0,
                skipped_duplicate_count INTEGER DEFAULT 0,
                created_at INTEGER NOT NULL,
                updated_at INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS campaign_recipients (
                campaign_id INTEGER NOT NULL,
                guid TEXT NOT NULL,
                status TEXT NOT NULL, -- queued|sent|failed|skipped_duplicate|skipped_order|skipped_permission|unknown
                reason TEXT DEFAULT '',
                updated_at INTEGER NOT NULL,
                PRIMARY KEY (campaign_id, guid),
                FOREIGN KEY (campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS message_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                account TEXT NOT NULL,
                guid TEXT NOT NULL,
                campaign_id INTEGER,
                kind TEXT NOT NULL, -- 'main' | 'verify'
                content_hash TEXT NOT NULL,
                body TEXT NOT NULL,
                status TEXT NOT NULL, -- 'sent' | 'failed' | 'unknown'
                server_message_id TEXT DEFAULT '',
                error TEXT DEFAULT '',
                created_at INTEGER NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_msg_dedup
                ON message_history (account, guid, kind, content_hash, status);

            -- Idempotency ledger: one row per (account, kind, text, contact).
            -- The UNIQUE constraint is what physically prevents a duplicate send,
            -- even with several workers, queues or a callback re-entering.
            CREATE TABLE IF NOT EXISTS send_ledger (
                account TEXT NOT NULL,
                kind TEXT NOT NULL,
                content_hash TEXT NOT NULL,
                guid TEXT NOT NULL,
                state TEXT NOT NULL, -- reserved|sent|failed|unknown
                operation_id TEXT DEFAULT '',
                attempts INTEGER NOT NULL DEFAULT 1,
                server_message_id TEXT DEFAULT '',
                error TEXT DEFAULT '',
                reserved_at INTEGER NOT NULL,
                updated_at INTEGER NOT NULL,
                PRIMARY KEY (account, kind, content_hash, guid)
            );

            CREATE TABLE IF NOT EXISTS operations (
                id TEXT PRIMARY KEY,          -- uuid, unique per started operation
                kind TEXT NOT NULL,           -- announce|verify|scan|...
                account TEXT NOT NULL,
                campaign_key TEXT NOT NULL,   -- account|kind|content_hash
                state TEXT NOT NULL,          -- starting|running|stopping|done|failed|cancelled
                total INTEGER NOT NULL DEFAULT 0,
                done INTEGER NOT NULL DEFAULT 0,
                ok INTEGER NOT NULL DEFAULT 0,
                failed INTEGER NOT NULL DEFAULT 0,
                skipped INTEGER NOT NULL DEFAULT 0,
                reason TEXT DEFAULT '',
                started_at INTEGER NOT NULL,
                updated_at INTEGER NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_ops_account ON operations (account, started_at);
            CREATE UNIQUE INDEX IF NOT EXISTS idx_ops_one_active
                ON operations (campaign_key) WHERE state IN ('starting','running','stopping');

            CREATE TABLE IF NOT EXISTS delivery_receipts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                account TEXT NOT NULL,
                guid TEXT NOT NULL,
                server_message_id TEXT NOT NULL,
                delivered_at INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS phone_confirmations (
                account TEXT NOT NULL,
                guid TEXT NOT NULL,
                phone TEXT NOT NULL,
                status TEXT NOT NULL, -- CONFIRMATION_PENDING|CONFIRMATION_SENT|CONFIRMATION_FAILED|CONFIRMED
                response_text TEXT DEFAULT '',
                updated_at INTEGER NOT NULL,
                PRIMARY KEY (account, guid)
            );

            CREATE TABLE IF NOT EXISTS scan_results (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                account TEXT NOT NULL,
                scanned_count INTEGER NOT NULL,
                total_count INTEGER NOT NULL,
                error_count INTEGER NOT NULL DEFAULT 0,
                duplicate_count INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL, -- running|paused|completed|failed
                summary_json TEXT NOT NULL,
                started_at INTEGER NOT NULL,
                finished_at INTEGER DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS send_limits (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                account TEXT NOT NULL,
                kind TEXT NOT NULL,
                matched_text TEXT NOT NULL,
                retry_after_s INTEGER DEFAULT 0,
                official INTEGER DEFAULT 0,
                created_at INTEGER NOT NULL,
                expires_at INTEGER DEFAULT 0,
                cleared_at INTEGER DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS audit_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                account TEXT DEFAULT '',
                action TEXT NOT NULL,
                detail TEXT DEFAULT '',
                created_at INTEGER NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_limits_acc
                ON send_limits(account, cleared_at, created_at);
            CREATE INDEX IF NOT EXISTS idx_audit_created
                ON audit_log(created_at);

            CREATE TABLE IF NOT EXISTS error_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                account TEXT DEFAULT '',
                context TEXT NOT NULL,
                message TEXT NOT NULL,
                created_at INTEGER NOT NULL
            );
            """
        )
        self.conn.commit()
        # Additive migrations: new columns on old databases, never a rewrite.
        self._ensure_columns()
        # The per-contact delivery engine owns its own tables (campaign_texts,
        # contact_deliveries, campaign_refreshes); creating them here means an
        # existing database gains them without a manual migration step.
        from .delivery import init as _delivery_init

        _delivery_init(self)

    def _ensure_columns(self):
        """Add columns that newer code needs, keeping existing rows untouched."""
        wanted = {
            "message_history": (
                ("text_id", "INTEGER DEFAULT 0"),
                ("text_version", "INTEGER DEFAULT 0"),
            ),
        }
        for table, cols in wanted.items():
            have = {r[1] for r in self.conn.execute("PRAGMA table_info(%s)" % table).fetchall()}
            for name, decl in cols:
                if name not in have:
                    self.conn.execute("ALTER TABLE %s ADD COLUMN %s %s" % (table, name, decl))
        self.conn.commit()

    # ------------------------------------------------------------ contacts
    def upsert_contact(self, account, guid, display_name="", phone="", username="", last_online=0, state=None):
        now = _now()
        cur = self.conn.cursor()
        row = cur.execute(
            "SELECT state FROM contacts WHERE account=? AND guid=?",
            (account, guid),
        ).fetchone()
        new_state = state if state in VALID_STATES else (row["state"] if row else "UNKNOWN")
        cur.execute(
            """
            INSERT INTO contacts (account, guid, display_name, phone, username, last_online, state, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(account, guid) DO UPDATE SET
                display_name=excluded.display_name,
                phone=excluded.phone,
                username=excluded.username,
                last_online=excluded.last_online,
                state=excluded.state,
                updated_at=excluded.updated_at
            """,
            (account, guid, display_name, phone, username, int(last_online or 0), new_state, now),
        )
        self.conn.commit()

    def set_permission(self, account, guid, opted_in, source="manual"):
        now = _now()
        self.conn.execute(
            """
            INSERT INTO contact_permissions (account, guid, opted_in, source, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(account, guid) DO UPDATE SET
                opted_in=excluded.opted_in,
                source=excluded.source,
                updated_at=excluded.updated_at
            """,
            (account, guid, 1 if opted_in else 0, source, now),
        )
        self.conn.commit()

    def is_opted_in(self, account, guid):
        row = self.conn.execute(
            "SELECT opted_in FROM contact_permissions WHERE account=? AND guid=?",
            (account, guid),
        ).fetchone()
        return bool(row and row["opted_in"] == 1)

    def get_contact_state(self, account, guid):
        row = self.conn.execute(
            "SELECT state FROM contacts WHERE account=? AND guid=?",
            (account, guid),
        ).fetchone()
        return row["state"] if row else "UNKNOWN"

    def set_contact_state(self, account, guid, state):
        if state not in VALID_STATES:
            raise ValueError(f"Invalid state: {state}")
        now = _now()
        self.conn.execute(
            "UPDATE contacts SET state=?, updated_at=? WHERE account=? AND guid=?",
            (state, now, account, guid),
        )
        self.conn.commit()

    # ------------------------------------------------------------ eligibility & dedup
    def has_sent_message(self, account, guid, kind, msg_hash):
        row = self.conn.execute(
            """
            SELECT 1 FROM message_history
            WHERE account=? AND guid=? AND kind=? AND content_hash=? AND status='sent'
            LIMIT 1
            """,
            (account, guid, kind, msg_hash),
        ).fetchone()
        return row is not None

    def has_unknown_message(self, account, guid, kind, msg_hash):
        row = self.conn.execute(
            """
            SELECT 1 FROM message_history
            WHERE account=? AND guid=? AND kind=? AND content_hash=? AND status='unknown'
            LIMIT 1
            """,
            (account, guid, kind, msg_hash),
        ).fetchone()
        return row is not None

    def has_received_main(self, account, guid):
        row = self.conn.execute(
            """
            SELECT 1 FROM message_history
            WHERE account=? AND guid=? AND kind='main' AND status='sent'
            LIMIT 1
            """,
            (account, guid),
        ).fetchone()
        return row is not None

    def check_send_eligibility(self, account, guid, kind, body, require_permission=False):
        """Returns (eligible: bool, reason: str)."""
        if require_permission and not self.is_opted_in(account, guid):
            return False, "skipped_permission"

        h = content_hash(body)
        if not h:
            return False, "empty_message"

        if self.has_sent_message(account, guid, kind, h):
            return False, "skipped_duplicate"

        if self.has_unknown_message(account, guid, kind, h):
            return False, "unknown_previous_delivery"

        if kind == "verify":
            if not self.has_received_main(account, guid):
                return False, "skipped_order_main_required"
            row = self.conn.execute(
                "SELECT phone FROM contacts WHERE account=? AND guid=?",
                (account, guid),
            ).fetchone()
            if not row or not (row["phone"] or "").strip():
                return False, "missing_valid_phone"

        return True, "ok"

    def record_send_result(self, account, guid, kind, body, status, server_message_id="", error="",
                           campaign_id=None, text_id=0, text_version=0):
        """Records a real send attempt and updates the contact state machine atomically.

        The text version that was actually transmitted is stored with the row, so
        history keeps answering "which text did this person receive?" even after
        the campaign text is edited.
        """
        if status not in ("sent", "failed", "unknown"):
            raise ValueError(f"Invalid send status: {status}")
        now = _now()
        h = content_hash(body)
        cur = self.conn.cursor()
        cur.execute(
            """
            INSERT INTO message_history (account, guid, campaign_id, kind, content_hash, body, status,
                                         server_message_id, error, created_at, text_id, text_version)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (account, guid, campaign_id, kind, h, body, status, str(server_message_id or ""),
             str(error or ""), now, int(text_id or 0), int(text_version or 0)),
        )
        if status == "sent" and server_message_id:
            cur.execute(
                "INSERT INTO delivery_receipts (account, guid, server_message_id, delivered_at) VALUES (?, ?, ?, ?)",
                (account, guid, str(server_message_id), now),
            )
        # Update contact state machine
        if kind == "main":
            new_state = "MAIN_SENT" if status == "sent" else ("MAIN_FAILED" if status == "failed" else "UNKNOWN")
        else:
            new_state = "CONFIRMATION_SENT" if status == "sent" else ("CONFIRMATION_FAILED" if status == "failed" else "UNKNOWN")
        cur.execute(
            "UPDATE contacts SET state=?, updated_at=? WHERE account=? AND guid=?",
            (new_state, now, account, guid),
        )
        if error:
            cur.execute(
                "INSERT INTO error_logs (account, context, message, created_at) VALUES (?, ?, ?, ?)",
                (account, f"send:{kind}", str(error), now),
            )
        self.conn.commit()
        return new_state

    # ------------------------------------------------------------ idempotency
    def reserve_send(self, account, kind, body, guid, operation_id="", allow_failed=False, now=None):
        """Atomically claim the right to send one message to one contact.

        Returns ``(True, row)`` when this call owns the claim, ``(False, row)``
        when a previous claim exists. Because the claim is a single PRIMARY KEY
        insert, two workers (or a retried callback) can never both own it — the
        loser is rejected by SQLite, not by a Python `if`.
        """
        now = _now() if now is None else int(now)
        h = content_hash(body)
        cur = self.conn.cursor()
        try:
            cur.execute(
                "INSERT INTO send_ledger (account, kind, content_hash, guid, state,"
                " operation_id, attempts, reserved_at, updated_at)"
                " VALUES (?,?,?,?,'reserved',?,1,?,?)",
                (account, kind, h, guid, operation_id, now, now),
            )
            self.conn.commit()
            return True, self._ledger_row(account, kind, h, guid)
        except sqlite3.IntegrityError:
            self.conn.rollback()
        row = self._ledger_row(account, kind, h, guid)
        if row is None:
            return False, None
        if allow_failed and row["state"] == "failed" and row["state"] != "reserved":
            cur.execute(
                "UPDATE send_ledger SET state='reserved', attempts=attempts+1,"
                " operation_id=?, updated_at=? WHERE account=? AND kind=?"
                " AND content_hash=? AND guid=? AND state='failed'",
                (operation_id, now, account, kind, h, guid),
            )
            self.conn.commit()
            if cur.rowcount == 1:
                return True, self._ledger_row(account, kind, h, guid)
        return False, row

    def finalize_send(self, account, kind, body, guid, state, server_message_id="", error=""):
        """Write the real outcome onto the claim. `unknown` stays unknown forever."""
        if state not in ("sent", "failed", "unknown"):
            raise ValueError("Invalid ledger state: %s" % state)
        h = content_hash(body)
        self.conn.execute(
            "UPDATE send_ledger SET state=?, server_message_id=?, error=?, updated_at=?"
            " WHERE account=? AND kind=? AND content_hash=? AND guid=?",
            (state, str(server_message_id or ""), str(error or ""), _now(),
             account, kind, h, guid),
        )
        self.conn.commit()
        return self._ledger_row(account, kind, h, guid)

    def release_send(self, account, kind, body, guid):
        """Drop a claim only when nothing was transmitted (e.g. gate rejected)."""
        h = content_hash(body)
        self.conn.execute(
            "DELETE FROM send_ledger WHERE account=? AND kind=? AND content_hash=?"
            " AND guid=? AND state='reserved'", (account, kind, h, guid))
        self.conn.commit()

    def _ledger_row(self, account, kind, h, guid):
        row = self.conn.execute(
            "SELECT * FROM send_ledger WHERE account=? AND kind=? AND content_hash=? AND guid=?",
            (account, kind, h, guid)).fetchone()
        return dict(row) if row else None

    def ledger_counts(self, account, kind, body):
        h = content_hash(body)
        rows = self.conn.execute(
            "SELECT state, COUNT(*) c FROM send_ledger WHERE account=? AND kind=? AND"
            " content_hash=? GROUP BY state", (account, kind, h)).fetchall()
        return {r["state"]: r["c"] for r in rows} or {}

    # ------------------------------------------------------------ operations
    def start_operation(self, op_id, kind, account, campaign_key, total=0):
        """Register an operation. A second concurrent op on the same campaign is
        refused by the partial UNIQUE index, so two queues cannot run together."""
        now = _now()
        try:
            self.conn.execute(
                "INSERT INTO operations (id, kind, account, campaign_key, state, total,"
                " started_at, updated_at) VALUES (?,?,?,?,'running',?,?,?)",
                (op_id, kind, account, campaign_key, int(total), now, now),
            )
            self.conn.commit()
            return {"started": True, "id": op_id}
        except sqlite3.IntegrityError:
            self.conn.rollback()
            active = self.active_operation(campaign_key=campaign_key)
            return {"started": False, "reason": "already_running",
                    "active": active}

    def update_operation(self, op_id, **fields):
        allowed = {"state", "total", "done", "ok", "failed", "skipped", "reason"}
        sets, vals = [], []
        for k, v in fields.items():
            if k in allowed:
                sets.append("%s=?" % k)
                vals.append(v)
        if not sets:
            return None
        sets.append("updated_at=?")
        vals.append(_now())
        vals.append(op_id)
        self.conn.execute("UPDATE operations SET %s WHERE id=?" % ", ".join(sets), vals)
        self.conn.commit()
        return self.operation(op_id)

    def operation(self, op_id):
        row = self.conn.execute("SELECT * FROM operations WHERE id=?", (op_id,)).fetchone()
        return dict(row) if row else None

    def active_operation(self, account=None, campaign_key=None):
        q = "SELECT * FROM operations WHERE state IN ('starting','running','stopping')"
        args = []
        if account:
            q += " AND account=?"
            args.append(account)
        if campaign_key:
            q += " AND campaign_key=?"
            args.append(campaign_key)
        row = self.conn.execute(q + " ORDER BY started_at DESC LIMIT 1", args).fetchone()
        return dict(row) if row else None

    def finish_operation(self, op_id, state="done", reason=""):
        return self.update_operation(op_id, state=state, reason=reason)

    def recover_stale_operations(self, max_age_s=3600):
        """After a crash no operation may stay 'running' and block the next one."""
        cutoff = _now() - int(max_age_s)
        cur = self.conn.execute(
            "UPDATE operations SET state='failed', reason='stale_after_crash', updated_at=?"
            " WHERE state IN ('starting','running','stopping') AND updated_at<?",
            (_now(), cutoff))
        self.conn.commit()
        # Claims that were reserved but never finalized cannot be re-sent blindly.
        cur2 = self.conn.execute(
            "UPDATE send_ledger SET state='unknown', error='interrupted', updated_at=?"
            " WHERE state='reserved' AND updated_at<?", (_now(), cutoff))
        self.conn.commit()
        return {"operations": cur.rowcount, "claims": cur2.rowcount}

    # ------------------------------------------------------------ limits & audit
    def record_limit(self, account, kind, matched_text, retry_after_s=0,
                     official=False, now=None):
        """Persist a restriction reported by the official service.

        `official` is True only when the API itself stated a wait time; we never
        invent a number. Unknown waits are stored as 0 => status UNKNOWN.
        """
        now = _now() if now is None else int(now)
        retry = max(0, int(retry_after_s or 0))
        expires = now + retry if retry else 0
        cur = self.conn.execute(
            "INSERT INTO send_limits (account, kind, matched_text, retry_after_s,"
            " official, created_at, expires_at) VALUES (?,?,?,?,?,?,?)",
            (account, kind, str(matched_text)[:500], retry, 1 if official else 0, now, expires),
        )
        self.conn.commit()
        return {"id": cur.lastrowid, "account": account, "kind": kind,
                "retry_after_s": retry, "official": bool(official),
                "created_at": now, "expires_at": expires}

    def active_limit(self, account, now=None):
        """Return the newest unexpired restriction for an account, else None."""
        now = _now() if now is None else int(now)
        row = self.conn.execute(
            "SELECT * FROM send_limits WHERE account=? AND cleared_at=0 "
            "AND (expires_at=0 OR expires_at>?) ORDER BY id DESC LIMIT 1",
            (account, now),
        ).fetchone()
        if row is None:
            return None
        d = dict(row)
        d["wait_remaining_s"] = max(0, (d["expires_at"] or 0) - now) if d["expires_at"] else 0
        d["known"] = bool(d["expires_at"])
        return d

    def clear_limits(self, account):
        self.conn.execute(
            "UPDATE send_limits SET cleared_at=? WHERE account=? AND cleared_at=0",
            (_now(), account),
        )
        self.conn.commit()

    def add_audit(self, action, detail="", account=""):
        self.conn.execute(
            "INSERT INTO audit_log (account, action, detail, created_at) VALUES (?,?,?,?)",
            (str(account), str(action), str(detail)[:1000], _now()),
        )
        self.conn.commit()

    def get_audit(self, limit=100, account=""):
        if account:
            rows = self.conn.execute(
                "SELECT * FROM audit_log WHERE account=? ORDER BY id DESC LIMIT ?",
                (account, int(limit)),
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (int(limit),),
            ).fetchall()
        return [dict(r) for r in rows]

    def record_scan(self, account, scanned_count, total_count, error_count, duplicate_count, status, summary_json):
        now = _now()
        finished = now if status in ("completed", "failed") else 0
        self.conn.execute(
            """
            INSERT INTO scan_results (account, scanned_count, total_count, error_count, duplicate_count, status, summary_json, started_at, finished_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (account, int(scanned_count), int(total_count), int(error_count), int(duplicate_count), status, summary_json, now, finished),
        )
        self.conn.commit()

    # ------------------------------------------------------------ scan support
    def set_contact_state(self, account, guid, state):
        if state not in VALID_STATES:
            raise ValueError("وضعیت نامعتبر: %s" % state)
        self.conn.execute(
            "UPDATE contacts SET state=?, updated_at=? WHERE account=? AND guid=?",
            (state, _now(), account, guid),
        )

    def set_contact_states(self, account, mapping):
        """Bulk state write inside one transaction (scan result commit)."""
        if not mapping:
            return 0
        now = _now()
        rows = [(st, now, account, g) for g, st in mapping.items() if st in VALID_STATES]
        self.conn.executemany(
            "UPDATE contacts SET state=?, updated_at=? WHERE account=? AND guid=?", rows)
        self.conn.commit()
        return len(rows)

    def contact_rows(self, account):
        rows = self.conn.execute(
            "SELECT guid, display_name, phone, state, last_online FROM contacts WHERE account=?",
            (account,)).fetchall()
        return [dict(r) for r in rows]

    def message_status_map(self, account, kind, body):
        """Best-known delivery status per guid for one exact (normalized) message."""
        h = content_hash(body)
        if not h:
            return {}, ""
        rows = self.conn.execute(
            "SELECT guid, status, created_at FROM message_history "
            "WHERE account=? AND kind=? AND content_hash=? ORDER BY id",
            (account, kind, h)).fetchall()
        out = {}
        for r in rows:
            g, st = r["guid"], r["status"]
            if out.get(g) != "sent":
                out[g] = st
        return out, h

    def last_operation(self, account=""):
        if account:
            row = self.conn.execute(
                "SELECT * FROM audit_log WHERE account=? AND action LIKE 'job_%' ORDER BY id DESC LIMIT 1",
                (account,)).fetchone()
        else:
            row = self.conn.execute(
                "SELECT * FROM audit_log WHERE action LIKE 'job_%' ORDER BY id DESC LIMIT 1").fetchone()
        return dict(row) if row else None

    def counts_by_state(self, account):
        rows = self.conn.execute(
            "SELECT state, COUNT(*) c FROM contacts WHERE account=? GROUP BY state",
            (account,)).fetchall()
        return {r["state"]: r["c"] for r in rows}

    # ------------------------------------------------------------ audience filters
    def audience_filter(self, account, mode, guids, main_body="", verify_body=""):
        """The four official audience filters, computed from the database only.

        mode:
          main_not_sent        -> no successful main delivery for this main text
          no_pv                -> contact has no private-chat phone (no PV)
          main_sent_no_verify  -> main delivered, phone confirmation not yet recorded
          verify_not_sent      -> phone confirmation for this verify text not sent yet
        Returns (kept_guids, removed_count_by_reason, matched_missing_phone).
        """
        guids = [g for g in guids if g]
        if not guids:
            return [], 0, []
        mh = content_hash(main_body) if main_body else ""
        vh = content_hash(verify_body) if verify_body else ""
        placeholders = ",".join("?" for _ in guids)
        cur = self.conn.cursor()

        def status_set(kind, h):
            if not h:
                return {}
            rows = cur.execute(
                f"""SELECT guid, status FROM message_history
                    WHERE account=? AND kind=? AND content_hash=? AND guid IN ({placeholders})""",
                [account, kind, h] + guids,
            ).fetchall()
            out = {}
            for r in rows:
                if out.get(r["guid"]) != "sent":
                    out[r["guid"]] = r["status"]
            return out

        def sent_set(kind, h):
            if not h:
                return set()
            rows = cur.execute(
                f"""SELECT DISTINCT guid FROM message_history
                    WHERE account=? AND kind=? AND content_hash=? AND status='sent'
                      AND guid IN ({placeholders})""",
                [account, kind, h] + guids,
            ).fetchall()
            return {r["guid"] for r in rows}

        # "main sent" is message-independent when no body is available: use contact state.
        if mh:
            main_sent = sent_set("main", mh)
        else:
            rows = cur.execute(
                f"""SELECT guid FROM contacts WHERE account=?
                    AND state IN ('MAIN_SENT','CONFIRMATION_PENDING','CONFIRMATION_SENT','CONFIRMED','CONFIRMATION_FAILED')
                    AND guid IN ({placeholders})""",
                [account] + guids,
            ).fetchall()
            main_sent = {r["guid"] for r in rows}

        verify_sent = sent_set("verify", vh) if vh else set()
        phone_rows = cur.execute(
            f"SELECT guid, phone FROM contacts WHERE account=? AND guid IN ({placeholders})",
            [account] + guids,
        ).fetchall()
        phone_map = {r["guid"]: (r["phone"] or "").strip() for r in phone_rows}

        if mode in ("all", "", None):
            kept = list(guids)
            missing = []
        elif mode == "main_not_sent":
            # Honest audience: a contact is only "not sent" when this exact main
            # text has no record at all. Ambiguous/unknown or failed deliveries are
            # never auto-included (they could duplicate a real send).
            st = status_set("main", mh) if mh else {}
            kept = [g for g in guids
                    if g not in main_sent and g not in st and phone_map.get(g)]
            missing = []
        elif mode == "main_failed_retry":
            st = status_set("main", mh) if mh else {}
            kept = [g for g in guids if st.get(g) == "failed" and phone_map.get(g)]
            missing = []
        elif mode == "no_pv":
            kept = [g for g in guids if not phone_map.get(g)]
            missing = [g for g in kept]
        elif mode == "main_sent_no_verify":
            kept = [g for g in guids if g in main_sent and g not in verify_sent]
            missing = []
        elif mode == "verify_not_sent":
            kept = [g for g in guids if g not in verify_sent]
            missing = [g for g in kept if not phone_map.get(g)]
        else:
            raise ValueError("فیلتر نامعتبر: %s" % mode)
        removed = len(guids) - len(kept)
        return kept, removed, missing

    def batch_classify_cross_account(self, current_account, kind, body, guids):
        """Cross-account Smart Duplicate Intelligence in one fast indexed SQLite query."""
        t0 = time.perf_counter()
        h = content_hash(body)
        res = {
            "content_hash": h,
            "sent_by_current": [],
            "sent_by_other": [],  # list of {"guid": g, "account": acc, "created_at": ts}
            "failed": [],
            "unknown": [],
            "eligible": [],
            "elapsed_ms": 0.0,
        }
        if not h or not guids:
            res["elapsed_ms"] = round((time.perf_counter() - t0) * 1000.0, 3)
            return res

        placeholders = ",".join("?" for _ in guids)
        rows = self.conn.execute(
            f"""
            SELECT guid, account, status, created_at FROM message_history
            WHERE kind=? AND content_hash=? AND guid IN ({placeholders})
            ORDER BY created_at DESC
            """,
            [kind, h] + list(guids),
        ).fetchall()

        best = {}
        for r in rows:
            g = r["guid"]
            cur_st = best[g]["status"] if g in best else None
            if cur_st == "sent":
                continue
            if r["status"] == "sent" or cur_st is None or (cur_st == "failed" and r["status"] == "unknown"):
                best[g] = {"account": r["account"], "status": r["status"], "created_at": r["created_at"]}

        for g in guids:
            info = best.get(g)
            if not info:
                res["eligible"].append(g)
            elif info["status"] == "sent":
                if info["account"] == current_account:
                    res["sent_by_current"].append(g)
                else:
                    res["sent_by_other"].append({"guid": g, "account": info["account"], "created_at": info["created_at"]})
            elif info["status"] == "unknown":
                res["unknown"].append(g)
            else:
                res["failed"].append(g)

        res["elapsed_ms"] = round((time.perf_counter() - t0) * 1000.0, 3)
        return res

    def batch_classify_for_message(self, account, kind, body, guids):
        """Ultra-fast single-query classification of contacts for a specific message body."""
        h = content_hash(body)
        res = {
            "content_hash": h,
            "already_sent": [],
            "unknown_delivery": [],
            "missing_main": [],
            "missing_phone": [],
            "eligible": [],
        }
        if not h or not guids:
            return res

        placeholders = ",".join("?" for _ in guids)
        cur = self.conn.cursor()

        # Fetch prior statuses for this exact message hash in one query
        rows = cur.execute(
            f"""
            SELECT guid, status FROM message_history
            WHERE account=? AND kind=? AND content_hash=? AND guid IN ({placeholders})
            """,
            [account, kind, h] + list(guids),
        ).fetchall()
        status_map = {}
        for r in rows:
            g, st = r["guid"], r["status"]
            if status_map.get(g) != "sent":
                status_map[g] = st

        main_sent_set = set()
        phone_map = {}
        if kind == "verify":
            mrows = cur.execute(
                f"""
                SELECT DISTINCT guid FROM message_history
                WHERE account=? AND kind='main' AND status='sent' AND guid IN ({placeholders})
                """,
                [account] + list(guids),
            ).fetchall()
            main_sent_set = {r["guid"] for r in mrows}
            prows = cur.execute(
                f"SELECT guid, phone FROM contacts WHERE account=? AND guid IN ({placeholders})",
                [account] + list(guids),
            ).fetchall()
            phone_map = {r["guid"]: (r["phone"] or "").strip() for r in prows}

        for g in guids:
            st = status_map.get(g)
            if st == "sent":
                res["already_sent"].append(g)
            elif st == "unknown":
                res["unknown_delivery"].append(g)
            elif kind == "verify" and g not in main_sent_set:
                res["missing_main"].append(g)
            elif kind == "verify" and not phone_map.get(g):
                res["missing_phone"].append(g)
            else:
                res["eligible"].append(g)

        return res

    def get_dashboard_counts(self, account):
        cur = self.conn.cursor()
        total = cur.execute("SELECT COUNT(*) FROM contacts WHERE account=?", (account,)).fetchone()[0]
        permitted = cur.execute("SELECT COUNT(*) FROM contact_permissions WHERE account=? AND opted_in=1", (account,)).fetchone()[0]
        main_sent = cur.execute("SELECT COUNT(DISTINCT guid) FROM message_history WHERE account=? AND kind='main' AND status='sent'", (account,)).fetchone()[0]
        verify_sent = cur.execute("SELECT COUNT(DISTINCT guid) FROM message_history WHERE account=? AND kind='verify' AND status='sent'", (account,)).fetchone()[0]
        failed = cur.execute("SELECT COUNT(*) FROM message_history WHERE account=? AND status='failed'", (account,)).fetchone()[0]
        unknown = cur.execute("SELECT COUNT(*) FROM contacts WHERE account=? AND state='UNKNOWN'", (account,)).fetchone()[0]
        last_scan = cur.execute(
            "SELECT scanned_count, total_count, status, finished_at FROM scan_results WHERE account=? ORDER BY id DESC LIMIT 1",
            (account,),
        ).fetchone()
        return {
            "total_contacts": total,
            "permitted_contacts": permitted,
            "main_sent": main_sent,
            "verify_sent": verify_sent,
            "failed_messages": failed,
            "unknown_contacts": unknown,
            "last_scan": dict(last_scan) if last_scan else None,
        }
