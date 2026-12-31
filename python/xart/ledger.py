"""Durable, per-recipient delivery ledger.

The old app kept only ``sent_<account>_<hash>.txt`` files.  Those files are kept
for compatibility, but they cannot distinguish a lost connection from a definite
failure and cannot resume an interrupted job safely.  This module is the new
source of truth for new sends.  It deliberately uses only Python's standard
library so it also works in the Chaquopy Android runtime.

A row is never marked Sent until ``send_message`` returns successfully.  An
        attempt which is still in progress, or whose process died before the result was
        written, is recovered as Unknown.  Unknown is never silently retried; a
        legacy sent-file import may resolve it only when positive evidence exists.
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import threading
import time
from typing import Any, Iterable


PENDING = "Pending"
SENDING = "Sending"
SENT = "Sent"
FAILED = "Failed"
UNKNOWN = "Unknown"
UNREACHABLE = "Unreachable"
RESTRICTED = "Restricted"
CONFIRMED = "Confirmed"
SKIPPED = "Skipped"
STATUSES = (PENDING, SENDING, SENT, FAILED, UNKNOWN, UNREACHABLE, RESTRICTED, CONFIRMED, SKIPPED)
SUCCESS_STATUSES = {SENT, CONFIRMED}


def sha256_text(value: str) -> str:
    return hashlib.sha256(str(value).encode("utf-8")).hexdigest()


def text_identifier(value: str) -> str:
    """Full SHA-256, rather than the old eight-character MD5 prefix."""
    return sha256_text(value)


def campaign_identifier(account: str, kind: str, text_id: str) -> str:
    return sha256_text("%s|%s|%s" % (account, kind, text_id))[:40]


def idempotency_key(account: str, campaign_id: str, recipient: str, text_id: str, operation: str) -> str:
    return sha256_text("%s|%s|%s|%s|%s" % (account, campaign_id, recipient, text_id, operation))


def _now() -> int:
    return int(time.time())


class Ledger:
    """Thread-safe SQLite store with atomic attempt transitions."""

    def __init__(self, root: str):
        self.root = os.path.abspath(root)
        os.makedirs(self.root, exist_ok=True)
        self.path = os.path.join(self.root, "xart_ledger.sqlite3")
        self._lock = threading.RLock()
        self._initialise()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=30000")
        return conn

    def _initialise(self) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=FULL")
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS campaigns (
                    id TEXT PRIMARY KEY,
                    account TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    text_id TEXT NOT NULL,
                    legacy_hash TEXT,
                    text TEXT NOT NULL DEFAULT '',
                    created_at INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL,
                    UNIQUE(account, kind, text_id)
                );
                CREATE INDEX IF NOT EXISTS campaigns_account_idx
                    ON campaigns(account, kind);

                CREATE TABLE IF NOT EXISTS deliveries (
                    idempotency_key TEXT PRIMARY KEY,
                    account TEXT NOT NULL,
                    campaign_id TEXT NOT NULL,
                    parent_campaign_id TEXT,
                    recipient_guid TEXT NOT NULL,
                    recipient_name TEXT NOT NULL DEFAULT '',
                    phone TEXT NOT NULL DEFAULT '',
                    text_id TEXT NOT NULL,
                    operation TEXT NOT NULL,
                    status TEXT NOT NULL,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    created_at INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL,
                    last_attempt_at INTEGER,
                    last_checked_at INTEGER,
                    error TEXT,
                    response TEXT,
                    confirmed_at INTEGER,
                    source TEXT NOT NULL DEFAULT 'api',
                    UNIQUE(account, campaign_id, recipient_guid, text_id, operation)
                );
                CREATE INDEX IF NOT EXISTS deliveries_campaign_idx
                    ON deliveries(account, campaign_id, operation, status);
                CREATE INDEX IF NOT EXISTS deliveries_parent_idx
                    ON deliveries(account, parent_campaign_id, operation);
                CREATE INDEX IF NOT EXISTS deliveries_recipient_idx
                    ON deliveries(account, recipient_guid, operation);

                CREATE TABLE IF NOT EXISTS attempts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    idempotency_key TEXT NOT NULL,
                    attempt_no INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    error TEXT,
                    response TEXT,
                    created_at INTEGER NOT NULL,
                    finished_at INTEGER,
                    UNIQUE(idempotency_key, attempt_no)
                );
                CREATE INDEX IF NOT EXISTS attempts_key_idx
                    ON attempts(idempotency_key, attempt_no);

                CREATE TABLE IF NOT EXISTS confirmations (
                    parent_campaign_id TEXT NOT NULL,
                    account TEXT NOT NULL,
                    recipient_guid TEXT NOT NULL,
                    text_id TEXT NOT NULL,
                    operation TEXT NOT NULL,
                    status TEXT NOT NULL,
                    evidence TEXT NOT NULL DEFAULT '',
                    updated_at INTEGER NOT NULL,
                    confirmed_at INTEGER,
                    PRIMARY KEY(parent_campaign_id, account, recipient_guid, text_id, operation)
                );

                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    plan_json TEXT NOT NULL,
                    created_at INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL,
                    started_at INTEGER,
                    finished_at INTEGER,
                    result_json TEXT NOT NULL DEFAULT '{}'
                );
                CREATE INDEX IF NOT EXISTS jobs_status_idx ON jobs(status, updated_at);

                CREATE TABLE IF NOT EXISTS metadata (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                """
            )

    @staticmethod
    def _row_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
        return dict(row) if row is not None else None

    def ensure_campaign(self, account: str, kind: str, text: str, legacy_hash: str | None = None) -> dict[str, Any]:
        if kind not in ("announce", "verify"):
            raise ValueError("نوع کمپین نامعتبر است")
        text_id = text_identifier(text)
        cid = campaign_identifier(account, kind, text_id)
        now = _now()
        with self._lock, self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM campaigns WHERE id=?", (cid,)).fetchone()
            if row is None:
                conn.execute(
                    "INSERT INTO campaigns(id,account,kind,text_id,legacy_hash,text,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)",
                    (cid, account, kind, text_id, legacy_hash, text, now, now),
                )
            else:
                conn.execute(
                    "UPDATE campaigns SET text=?, legacy_hash=COALESCE(?,legacy_hash), updated_at=? WHERE id=?",
                    (text, legacy_hash, now, cid),
                )
            row = conn.execute("SELECT * FROM campaigns WHERE id=?", (cid,)).fetchone()
        return dict(row)

    def ensure_legacy_campaign(self, account: str, kind: str, legacy_hash: str) -> dict[str, Any]:
        """A lossless placeholder identity for an old text whose body is unknown."""
        if kind not in ("announce", "verify"):
            raise ValueError("نوع کمپین نامعتبر است")
        text_id = "legacy:" + legacy_hash
        cid = "legacy-" + campaign_identifier(account, kind, text_id)
        now = _now()
        with self._lock, self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                """INSERT OR IGNORE INTO campaigns(id,account,kind,text_id,legacy_hash,text,created_at,updated_at)
                   VALUES(?,?,?,?,?,?,?,?)""",
                (cid, account, kind, text_id, legacy_hash, "", now, now),
            )
            row = conn.execute("SELECT * FROM campaigns WHERE id=?", (cid,)).fetchone()
        return dict(row)

    def get_campaign(self, campaign_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            return self._row_dict(conn.execute("SELECT * FROM campaigns WHERE id=?", (campaign_id,)).fetchone())

    def list_campaigns(self, account: str, kind: str | None = None) -> list[dict[str, Any]]:
        sql = "SELECT * FROM campaigns WHERE account=?"
        args: list[Any] = [account]
        if kind:
            sql += " AND kind=?"
            args.append(kind)
        sql += " ORDER BY updated_at DESC"
        with self._connect() as conn:
            return [dict(r) for r in conn.execute(sql, args).fetchall()]

    def ensure_recipient(
        self,
        campaign: dict[str, Any],
        recipient: str,
        *,
        name: str = "",
        phone: str = "",
        operation: str | None = None,
        parent_campaign_id: str | None = None,
        source: str = "api",
        status: str = PENDING,
        reopen_skipped: bool = False,
    ) -> dict[str, Any]:
        operation = operation or campaign["kind"]
        key = idempotency_key(campaign["account"], campaign["id"], recipient, campaign["text_id"], operation)
        now = _now()
        with self._lock, self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                """INSERT OR IGNORE INTO deliveries
                (idempotency_key,account,campaign_id,parent_campaign_id,recipient_guid,recipient_name,phone,text_id,operation,status,attempts,created_at,updated_at,source)
                VALUES(?,?,?,?,?,?,?,?,?,?,0,?,?,?)""",
                (key, campaign["account"], campaign["id"], parent_campaign_id, recipient, name, phone,
                 campaign["text_id"], operation, status, now, now, source),
            )
            # Profile metadata may be refreshed without changing the delivery state.
            conn.execute(
                "UPDATE deliveries SET recipient_name=?, phone=?, parent_campaign_id=COALESCE(?,parent_campaign_id) WHERE idempotency_key=?",
                (name, phone, parent_campaign_id, key),
            )
            row = conn.execute("SELECT * FROM deliveries WHERE idempotency_key=?", (key,)).fetchone()
            # Only an explicit planner decision may reopen an eligibility skip.
            # Metadata refreshes never reopen it, and Unknown/Restricted/
            # Unreachable are never reopened by this method.
            if row["status"] == SKIPPED and status == PENDING and reopen_skipped:
                if row["error"] in (
                    "announce_not_received", "audience_excluded", "missing_phone_for_verification"
                ):
                    conn.execute(
                        "UPDATE deliveries SET status=?, error=NULL, updated_at=? WHERE idempotency_key=?",
                        (PENDING, now, key),
                    )
                    row = conn.execute("SELECT * FROM deliveries WHERE idempotency_key=?", (key,)).fetchone()
        return dict(row)

    def mark_skipped(self, campaign: dict[str, Any], recipient: str, reason: str, **kwargs: Any) -> dict[str, Any]:
        """Record an ineligible contact without overwriting a real sent result."""
        row = self.ensure_recipient(campaign, recipient, status=SKIPPED, **kwargs)
        if row["status"] not in (PENDING, SKIPPED):
            return row
        with self._lock, self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                "UPDATE deliveries SET status=?, error=?, updated_at=?, last_checked_at=? WHERE idempotency_key=? AND status IN (?,?)",
                (SKIPPED, reason, _now(), _now(), row["idempotency_key"], PENDING, SKIPPED),
            )
            row = conn.execute("SELECT * FROM deliveries WHERE idempotency_key=?", (row["idempotency_key"],)).fetchone()
        return dict(row)

    def mark_legacy_sent(self, campaign: dict[str, Any], recipient: str, *, name: str = "", phone: str = "",
                         operation: str | None = None, parent_campaign_id: str | None = None) -> dict[str, Any]:
        """Import a GUID from an old sent-file as historical evidence.

        Old files were written only after send_message returned, so importing
        them as Sent is safe.  They remain untouched for old-version fallback.
        """
        operation = operation or campaign["kind"]
        row = self.ensure_recipient(campaign, recipient, name=name, phone=phone, operation=operation,
                                    parent_campaign_id=parent_campaign_id, source="legacy", status=SENT)
        # A legacy sent file is positive historical evidence: it can resolve a
        # skip or an ambiguous Unknown without causing another send.  Definite
        # terminal states (Restricted/Unreachable/Failed) are not overwritten.
        if row["status"] in (PENDING, SKIPPED, UNKNOWN):
            with self._lock, self._connect() as conn:
                conn.execute("BEGIN IMMEDIATE")
                conn.execute(
                    """UPDATE deliveries SET status=?, source='legacy', error=NULL, last_checked_at=?, updated_at=?
                       WHERE idempotency_key=? AND status IN (?,?,?)""",
                    (SENT, _now(), _now(), row["idempotency_key"], PENDING, SKIPPED, UNKNOWN),
                )
                row = conn.execute("SELECT * FROM deliveries WHERE idempotency_key=?", (row["idempotency_key"],)).fetchone()
        return dict(row)

    def get_delivery(self, key: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            return self._row_dict(conn.execute("SELECT * FROM deliveries WHERE idempotency_key=?", (key,)).fetchone())

    def delivery_for(self, campaign: dict[str, Any], recipient: str, operation: str | None = None) -> dict[str, Any] | None:
        operation = operation or campaign["kind"]
        key = idempotency_key(campaign["account"], campaign["id"], recipient, campaign["text_id"], operation)
        return self.get_delivery(key)

    def begin_attempt(
        self,
        campaign: dict[str, Any],
        recipient: str,
        *,
        name: str = "",
        phone: str = "",
        operation: str | None = None,
        parent_campaign_id: str | None = None,
        allow_failed: bool = True,
    ) -> dict[str, Any]:
        """Atomically claim one attempt.

        Sent/Confirmed, Sending, Unknown, Restricted and Unreachable are not
        claimed.  Failed may be retried only because the user has just seen a
        fresh preview; network-ambiguous Unknown is never in this category.
        """
        operation = operation or campaign["kind"]
        key = idempotency_key(campaign["account"], campaign["id"], recipient, campaign["text_id"], operation)
        now = _now()
        with self._lock, self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM deliveries WHERE idempotency_key=?", (key,)).fetchone()
            if row is None:
                # Insert on this connection: calling ensure_recipient here would
                # open a second write transaction while this one is open.
                conn.execute(
                    """INSERT INTO deliveries
                    (idempotency_key,account,campaign_id,parent_campaign_id,recipient_guid,recipient_name,phone,text_id,operation,status,attempts,created_at,updated_at,source)
                    VALUES(?,?,?,?,?,?,?,?,?,?,0,?,?,?)""",
                    (key, campaign["account"], campaign["id"], parent_campaign_id, recipient, name, phone,
                     campaign["text_id"], operation, PENDING, now, now, "api"),
                )
                row = conn.execute("SELECT * FROM deliveries WHERE idempotency_key=?", (key,)).fetchone()
            status = row["status"]
            if status in SUCCESS_STATUSES:
                return {"allowed": False, "reason": "already_sent", "status": status, "key": key}
            if status == SENDING:
                return {"allowed": False, "reason": "in_progress", "status": status, "key": key}
            if status == UNKNOWN:
                return {"allowed": False, "reason": "unknown_requires_review", "status": status, "key": key}
            if status == RESTRICTED:
                return {"allowed": False, "reason": "restricted", "status": status, "key": key}
            if status in (UNREACHABLE, SKIPPED):
                return {"allowed": False, "reason": "not_eligible", "status": status, "key": key}
            if status == FAILED and not allow_failed:
                return {"allowed": False, "reason": "retry_not_approved", "status": status, "key": key}
            attempt_no = int(row["attempts"]) + 1
            conn.execute(
                """UPDATE deliveries SET status=?, attempts=?, last_attempt_at=?, updated_at=?, error=NULL, response=NULL
                   WHERE idempotency_key=?""",
                (SENDING, attempt_no, now, now, key),
            )
            conn.execute(
                "INSERT INTO attempts(idempotency_key,attempt_no,status,created_at) VALUES(?,?,?,?)",
                (key, attempt_no, SENDING, now),
            )
            row = conn.execute("SELECT * FROM deliveries WHERE idempotency_key=?", (key,)).fetchone()
        return {"allowed": True, "attempt_no": attempt_no, "status": SENDING, "key": key, "delivery": dict(row)}

    def finish_attempt(self, key: str, status: str, *, attempt_no: int | None = None,
                       error: str = "", response: str = "") -> dict[str, Any]:
        """Finish one attempt without letting a stale worker rewrite the ledger.

        ``begin_attempt`` returns an attempt number; callers must pass that
        number back here.  The attempt row is always updated, including when a
        late result arrives after recovery or after a newer attempt has claimed
        the delivery.  The delivery itself is changed only by the attempt which
        currently owns a Sending row.  Thus a late success/failure cannot
        overwrite a confirmation, a newer attempt, or an Unknown review state;
        the late result remains available in the attempt audit trail.
        """
        if status not in STATUSES or status in (PENDING, SENDING):
            raise ValueError("وضعیت نهایی نامعتبر است")
        now = _now()
        with self._lock, self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM deliveries WHERE idempotency_key=?", (key,)).fetchone()
            if row is None:
                raise KeyError("delivery not found")
            if attempt_no is None:
                attempt = conn.execute(
                    "SELECT * FROM attempts WHERE idempotency_key=? ORDER BY attempt_no DESC LIMIT 1", (key,)
                ).fetchone()
            else:
                attempt = conn.execute(
                    "SELECT * FROM attempts WHERE idempotency_key=? AND attempt_no=?", (key, attempt_no)
                ).fetchone()
            if attempt is None:
                raise KeyError("attempt not found")

            # Record the result against its own attempt, never against the
            # latest attempt by position.  This preserves the audit trail even
            # when the delivery has since moved on.
            conn.execute(
                "UPDATE attempts SET status=?, error=?, response=?, finished_at=? WHERE id=?",
                (status, error, response, now, attempt["id"]),
            )
            latest = conn.execute(
                "SELECT * FROM attempts WHERE idempotency_key=? ORDER BY attempt_no DESC LIMIT 1", (key,)
            ).fetchone()
            owns_delivery = (
                row["status"] == SENDING
                and latest is not None
                and int(latest["attempt_no"]) == int(attempt["attempt_no"])
            )
            if owns_delivery:
                # Confirmed is handled only by the explicit confirmation path;
                # this branch is restricted to the currently Sending attempt.
                final_status = status
                conn.execute(
                    """UPDATE deliveries SET status=?, error=?, response=?, last_checked_at=?, updated_at=?,
                       confirmed_at=CASE WHEN ?='Confirmed' THEN COALESCE(confirmed_at,?) ELSE confirmed_at END
                       WHERE idempotency_key=? AND status=?""",
                    (final_status, error, response, now, now, final_status, now, key, SENDING),
                )
            row = conn.execute("SELECT * FROM deliveries WHERE idempotency_key=?", (key,)).fetchone()
        return dict(row)

    def recover_interrupted(self) -> dict[str, int]:
        """Conservatively recover state after a process restart.

        No network request is made here.  In particular, a Sending row is not
        guessed to be Sent or Failed; it becomes Unknown and is excluded from
        automatic queues until a person reviews it.
        """
        now = _now()
        with self._lock, self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            deliveries = conn.execute("SELECT COUNT(*) FROM deliveries WHERE status=?", (SENDING,)).fetchone()[0]
            attempts = conn.execute("SELECT COUNT(*) FROM attempts WHERE status=?", (SENDING,)).fetchone()[0]
            job_rows = conn.execute("SELECT id,result_json FROM jobs WHERE status IN ('running','stopping')").fetchall()
            jobs = len(job_rows)
            conn.execute(
                "UPDATE deliveries SET status=?, error=COALESCE(error,'Process stopped before the result was confirmed'), last_checked_at=?, updated_at=? WHERE status=?",
                (UNKNOWN, now, now, SENDING),
            )
            conn.execute(
                "UPDATE attempts SET status=?, finished_at=? WHERE status=?", (UNKNOWN, now, SENDING)
            )
            for job_row in job_rows:
                try:
                    result = json.loads(job_row["result_json"])
                except Exception:
                    result = {}
                result["reason"] = "Process restarted; review before resuming"
                conn.execute(
                    "UPDATE jobs SET status='interrupted', finished_at=?, updated_at=?, result_json=? WHERE id=?",
                    (now, now, json.dumps(result, ensure_ascii=False), job_row["id"]),
                )
        return {"unknown_deliveries": deliveries, "unknown_attempts": attempts, "interrupted_jobs": jobs}

    def list_deliveries(
        self,
        account: str,
        *,
        campaign_id: str | None = None,
        parent_campaign_id: str | None = None,
        operation: str | None = None,
        status: str | None = None,
        recipient: str | None = None,
        limit: int = 5000,
    ) -> list[dict[str, Any]]:
        sql = "SELECT * FROM deliveries WHERE account=?"
        args: list[Any] = [account]
        for column, value in (("campaign_id", campaign_id), ("parent_campaign_id", parent_campaign_id),
                              ("operation", operation), ("status", status), ("recipient_guid", recipient)):
            if value is not None:
                sql += " AND %s=?" % column
                args.append(value)
        sql += " ORDER BY updated_at DESC LIMIT ?"
        args.append(max(1, min(int(limit), 50000)))
        with self._connect() as conn:
            return [dict(r) for r in conn.execute(sql, args).fetchall()]

    def attempts(self, key: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            return [dict(r) for r in conn.execute(
                "SELECT * FROM attempts WHERE idempotency_key=? ORDER BY attempt_no", (key,)
            ).fetchall()]

    def record_confirmation(
        self,
        account: str,
        parent_campaign_id: str,
        recipient: str,
        text_id: str,
        *,
        operation: str = "announce",
        evidence: str = "",
        status: str = CONFIRMED,
        verify_campaign_id: str | None = None,
    ) -> dict[str, Any]:
        """Record reviewed evidence for one stage, never for both stages.

        ``operation='announce'`` confirms the primary message.  A reply to the
        second/verification message uses ``operation='verify'`` and may only
        close the matching successful verification delivery.  In particular,
        confirming the second message must not silently confirm the primary
        announcement (or vice versa).
        """
        if operation not in ("announce", "verify"):
            raise ValueError("مرحلهٔ تأیید نامعتبر است")
        if status not in STATUSES:
            raise ValueError("وضعیت تأیید نامعتبر است")
        parent = self.get_campaign(parent_campaign_id)
        if parent is None or parent["account"] != account or parent["kind"] != "announce":
            raise ValueError("کمپین اصلی یافت نشد")
        announce = self.delivery_for(parent, recipient, "announce")
        if announce is None or announce["status"] not in SUCCESS_STATUSES:
            raise ValueError("برای این مخاطب ارسال اصلی موفق ثبت نشده است")

        targets: list[dict[str, Any]] = []
        if operation == "announce":
            # The parent campaign is the authoritative identity.  Normalize
            # legacy/hash aliases instead of storing a second, conflicting
            # text identity for the same confirmation.
            text_id = parent["text_id"]
            targets = [announce]
        else:
            verify_rows = self.list_deliveries(
                account, parent_campaign_id=parent_campaign_id, operation="verify",
                recipient=recipient, limit=50000,
            )
            successful = [r for r in verify_rows if r["status"] in SUCCESS_STATUSES]
            if verify_campaign_id:
                verify_campaign = self.get_campaign(verify_campaign_id)
                if (verify_campaign is None or verify_campaign["account"] != account
                        or verify_campaign["kind"] != "verify"):
                    raise ValueError("کمپین تأیید یافت نشد")
                successful = [r for r in successful if r["campaign_id"] == verify_campaign_id]
                if not successful:
                    raise ValueError("برای این مخاطب ارسال تأیید موفق ثبت نشده است")
                text_id = verify_campaign["text_id"]
                targets = successful
            else:
                # Callers historically pass the parent text id.  Accept that
                # form only when it is unambiguous; otherwise require the
                # verification campaign identity explicitly.
                matching = [r for r in successful if r["text_id"] == text_id]
                if matching:
                    targets = matching
                elif len(successful) == 1:
                    targets = successful
                    text_id = successful[0]["text_id"]
                else:
                    raise ValueError("کمپین پیام دوم برای ثبت تأیید مشخص نیست")

        now = _now()
        key = (parent_campaign_id, account, recipient, text_id, operation)
        with self._lock, self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if status == CONFIRMED:
                for target in targets:
                    # Only the stage named by operation is closed.  Unknown,
                    # Failed and Restricted rows are never promoted here.
                    conn.execute(
                        """UPDATE deliveries SET status=?, confirmed_at=COALESCE(confirmed_at,?), updated_at=?
                           WHERE idempotency_key=? AND status=?""",
                        (CONFIRMED, now, now, target["idempotency_key"], SENT),
                    )
            conn.execute(
                """INSERT INTO confirmations(parent_campaign_id,account,recipient_guid,text_id,operation,status,evidence,updated_at,confirmed_at)
                   VALUES(?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(parent_campaign_id,account,recipient_guid,text_id,operation) DO UPDATE SET
                   status=excluded.status,evidence=excluded.evidence,updated_at=excluded.updated_at,
                   confirmed_at=COALESCE(confirmations.confirmed_at,excluded.confirmed_at)""",
                (*key, status, evidence, now, now if status == CONFIRMED else None),
            )
            row = conn.execute(
                "SELECT * FROM confirmations WHERE parent_campaign_id=? AND account=? AND recipient_guid=? AND text_id=? AND operation=?",
                key,
            ).fetchone()
        return dict(row)

    def confirmations(self, account: str, parent_campaign_id: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            return [dict(r) for r in conn.execute(
                "SELECT * FROM confirmations WHERE account=? AND parent_campaign_id=? ORDER BY updated_at DESC",
                (account, parent_campaign_id),
            ).fetchall()]

    # ---- persistent jobs -------------------------------------------------
    def save_job(self, job_id: str, status: str, plan: Iterable[dict[str, Any]], result: dict[str, Any] | None = None,
                 *, started: bool = False) -> None:
        now = _now()
        payload = json.dumps(list(plan), ensure_ascii=False)
        result_payload = json.dumps(result or {}, ensure_ascii=False)
        with self._lock, self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                """INSERT INTO jobs(id,status,plan_json,created_at,updated_at,started_at,finished_at,result_json)
                   VALUES(?,?,?,?,?,?,?,?)
                   ON CONFLICT(id) DO UPDATE SET status=excluded.status,plan_json=excluded.plan_json,
                   updated_at=excluded.updated_at,started_at=COALESCE(jobs.started_at,excluded.started_at),
                   finished_at=excluded.finished_at,result_json=excluded.result_json""",
                (job_id, status, payload, now, now, now if started else None, now if status in ("finished", "stopped", "error", "interrupted") else None, result_payload),
            )

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        if row is None:
            return None
        out = dict(row)
        try:
            out["plan"] = json.loads(out.pop("plan_json"))
            out["result"] = json.loads(out.pop("result_json"))
        except Exception:
            out["plan"] = []
            out["result"] = {}
        return out

    def latest_job(self) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT id FROM jobs ORDER BY updated_at DESC LIMIT 1").fetchone()
        return self.get_job(row["id"]) if row else None

    def jobs_by_status(self, statuses: Iterable[str]) -> list[dict[str, Any]]:
        marks = ",".join("?" for _ in statuses)
        ids = list(statuses)
        with self._connect() as conn:
            rows = conn.execute("SELECT id FROM jobs WHERE status IN (%s) ORDER BY updated_at DESC" % marks, ids).fetchall()
        return [self.get_job(r["id"]) for r in rows]

    def backup_to(self, destination: str) -> None:
        """Consistent online backup, including committed WAL content."""
        with self._lock:
            source = self._connect()
            target = sqlite3.connect(destination)
            try:
                source.backup(target)
                target.commit()
            finally:
                target.close()
                source.close()

    def restore_from(self, source_path: str) -> None:
        """Restore a validated SQLite backup without exposing a partial file."""
        with self._lock:
            # Keep a recovery copy before replacing the live database.
            recovery = self.path + ".pre-restore"
            self.backup_to(recovery)
            source = sqlite3.connect(source_path)
            target = self._connect()
            try:
                source.backup(target)
                target.commit()
            finally:
                target.close()
                source.close()
            self._initialise()

    def metadata_get(self, key: str, default: Any = None) -> Any:
        with self._connect() as conn:
            row = conn.execute("SELECT value FROM metadata WHERE key=?", (key,)).fetchone()
        if row is None:
            return default
        try:
            return json.loads(row["value"])
        except Exception:
            return row["value"]

    def metadata_set(self, key: str, value: Any) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("INSERT OR REPLACE INTO metadata(key,value) VALUES(?,?)", (key, json.dumps(value, ensure_ascii=False)))
