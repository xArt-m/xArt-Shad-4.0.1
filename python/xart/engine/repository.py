"""Transactional repository for persistent jobs, operations and real statistics."""
from __future__ import annotations

import json
import time
from types import SimpleNamespace
from typing import Any, Dict, Iterable, List, Optional

from .constants import (
    DELIVERY_CONFIRMED_FAILED,
    DELIVERY_CONFIRMED_SENT,
    DELIVERY_RATE_LIMITED,
    DELIVERY_UNKNOWN,
    CONSENT_GRANTED,
    JOB_FINISHED,
    JOB_INTERRUPTED,
    JOB_PENDING,
    JOB_RUNNING,
    JOB_STOPPED,
    JOB_STOPPING,
    QUEUED,
    INFLIGHT,
    DONE,
    SKIPPED,
    SCOPE_ACCOUNT,
    SCOPE_SERVICE,
)
from .ids import json_dumps, operation_key, request_number
from .schema import DeliveryDB, now_iso
from ..util import public_data, redact_public_text


MAX_FAILED_ATTEMPTS = 3


def _checkpoint_ts() -> str:
    return "%s-%d" % (now_iso(), time.time_ns())


def _payload_text(payload: Any) -> str:
    if isinstance(payload, str):
        return payload
    return json_dumps(payload)


def _payload_message_text(payload: Any) -> str:
    """Return only the send-relevant text from a stored operation payload."""
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except Exception:
            return payload
    if isinstance(payload, dict):
        return str(payload.get("text") or "")
    return str(payload or "")


def _diagnostic_text(value: Any, mask_tokens: bool = False) -> str:
    """Sanitize free-form diagnostics without rewriting stable identifiers."""
    if value is None:
        return ""
    return redact_public_text(value, mask_phone=True, mask_tokens=mask_tokens)[:1000]


def _has_message_id(value: Any) -> bool:
    if value is None or isinstance(value, bool) or not isinstance(value, (str, int)):
        return False
    if isinstance(value, str):
        return value not in ("", "0") and bool(value.strip())
    return value != 0


class DeliveryRepository:
    def __init__(self, db: DeliveryDB):
        self.db = db

    # ------------------------------------------------------------------ basic rows
    def ensure_account(self, account: str, **values: Any) -> None:
        ts = now_iso()
        row = {"account": account, "status": values.pop("status", "saved"),
               "created_at": ts, "updated_at": ts}
        row.update(values)
        for key in ("last_error", "rate_limit_reason"):
            if row.get(key):
                row[key] = redact_public_text(row[key], mask_phone=True, mask_tokens=True)
        row["updated_at"] = ts
        self.db.upsert("accounts", ["account"], row,
                       update_cols=[k for k in row if k not in ("account", "created_at")])

    def ensure_contact(self, account: str, user: Dict[str, Any]) -> None:
        ts = now_iso()
        guid = str(user.get("guid") or user.get("user_guid") or "")
        if not guid:
            raise ValueError("contact has no stable user_guid")
        row = {
            "account": account, "guid": guid,
            "first_name": str(user.get("first_name") or ""),
            "last_name": str(user.get("last_name") or ""),
            "username": str(user.get("username") or ""),
            "phone": str(user.get("phone") or ""),
            "verified": int(bool(user.get("verified") or user.get("is_verified"))),
            "deleted": int(bool(user.get("deleted") or user.get("is_deleted"))),
            "last_online": int(user.get("last_online") or 0),
            "avatar_hash": str(user.get("avatar_hash") or ""),
            "status": "deleted" if (user.get("deleted") or user.get("is_deleted")) else "active",
            "created_at": ts, "updated_at": ts,
        }
        self.db.upsert("contacts", ["account", "guid"], row,
                       update_cols=["first_name", "last_name", "username", "phone", "verified",
                                    "deleted", "last_online", "avatar_hash", "status", "updated_at"])

    def ensure_conversation(self, account: str, peer_guid: str, conversation_id: str,
                            kind: str = "", last_message_id: str = "") -> None:
        if not conversation_id:
            return
        existing = self.db.get("conversations", {"account": account, "conversation_id": conversation_id})
        if existing and existing["peer_guid"] != peer_guid:
            raise ValueError("conversation peer changed; manual identity review required")
        ts = now_iso()
        row = {"account": account, "peer_guid": peer_guid, "conversation_id": conversation_id,
               "kind": kind, "last_message_id": last_message_id, "status": "active",
               "created_at": ts, "updated_at": ts}
        self.db.upsert("conversations", ["account", "conversation_id"], row,
                       update_cols=["peer_guid", "kind", "last_message_id", "status", "updated_at"])

    def ensure_campaign(self, campaign_key: str, public_hash: str, kind: str,
                        message_hash: str, preview: str = "") -> int:
        existing = self.db.get("campaigns", {"campaign_key": campaign_key})
        if existing and (existing["kind"] != kind
                         or existing["message_hash"] != message_hash):
            raise ValueError("campaign key is bound to a different kind or message")
        ts = now_iso()
        row = {"hash": public_hash, "campaign_key": campaign_key, "kind": kind,
               "preview": preview, "message_hash": message_hash, "status": "active",
               "created_at": ts, "updated_at": ts}
        self.db.upsert("campaigns", ["campaign_key"], row,
                       # Archival is an explicit user decision.  Preparing the
                       # same text again must not silently reactivate it.
                       update_cols=["hash", "kind", "preview", "message_hash", "updated_at"])
        row_db = self.db.get("campaigns", {"campaign_key": campaign_key})
        if row_db is None:
            raise RuntimeError("campaign could not be persisted")
        return int(row_db["campaign_id"])

    def ensure_job(self, account: str, campaign_key: str, kind: str,
                   message_hash: str = "") -> int:
        existing = self.db.get("message_jobs", {
            "account": account, "campaign_hash": campaign_key, "kind": kind})
        if existing:
            if existing["message_text_hash"] != message_hash:
                raise ValueError("job is bound to a different message")
            return int(existing["job_id"])
        ts = now_iso()
        row = {"account": account, "campaign_hash": campaign_key, "kind": kind,
               "message_text_hash": message_hash, "status": JOB_PENDING,
               "created_at": ts, "updated_at": ts}
        self.db.upsert("message_jobs", ["account", "campaign_hash", "kind"], row,
                       update_cols=["message_text_hash", "updated_at"])
        row_db = self.db.get("message_jobs", {
            "account": account, "campaign_hash": campaign_key, "kind": kind})
        if row_db is None:
            raise RuntimeError("job could not be persisted")
        return int(row_db["job_id"])

    def link_campaign_account(self, campaign_id: int, account: str) -> None:
        ts = now_iso()
        self.db.upsert("campaign_accounts", ["campaign_id", "account"], {
            "campaign_id": campaign_id, "account": account, "status": "pending",
            "created_at": ts, "updated_at": ts,
        }, update_cols=["status", "updated_at"])

    # ------------------------------------------------------------------ prepare / queue
    def _refresh_job_counters(self, job_id: int) -> None:
        """Recompute counters from operations, never from network attempts.

        A retry is another attempt for the same operation, not another delivered
        message.  Holds for consent/cap/archive are not part of the run total;
        UNKNOWN and RATE_LIMITED remain visible as their own verdicts.
        """
        job = self.job_row(job_id)
        if not job:
            return
        rows = self.db.query(
            """SELECT q.status,d.state
            FROM processing_queue q
            LEFT JOIN delivery_states d
              ON d.account=q.account AND d.contact_guid=q.contact_guid
             AND d.campaign_hash=q.campaign_hash AND d.kind=q.kind
            WHERE q.job_id=?""", (job_id,))
        relevant = [r for r in rows if r["status"] not in ("HOLD", "HOLD_CONSENT", SKIPPED)]
        terminal = {DONE, "FAILED", "HOLD_UNKNOWN", "RATE_LIMITED"}
        counts = {state: 0 for state in (DELIVERY_CONFIRMED_SENT, DELIVERY_CONFIRMED_FAILED,
                                         DELIVERY_UNKNOWN, DELIVERY_RATE_LIMITED)}
        for row in relevant:
            if row["state"] in counts:
                counts[row["state"]] += 1
        self.db.execute(
            """UPDATE message_jobs SET total=?,processed=?,ok=?,fail=?,unknown=?,rate_limited=?,updated_at=?
            WHERE job_id=?""",
            (len(relevant), sum(1 for r in relevant if r["status"] in terminal),
             counts[DELIVERY_CONFIRMED_SENT], counts[DELIVERY_CONFIRMED_FAILED],
             counts[DELIVERY_UNKNOWN], counts[DELIVERY_RATE_LIMITED], now_iso(), job_id))

    def prepare_job(self, account: str, campaign_key: str, public_hash: str, kind: str,
                    message_text: str, message_hash: str, preview: str,
                    candidates: Iterable[Dict[str, Any]], allow_failed_retry: bool = True) -> Dict[str, Any]:
        """Persist every candidate before any worker can claim it.

        candidates contain contact_guid, payload and optionally contact.  Existing
        confirmed/unknown/rate-limited operations are retained but not made eligible.
        """
        candidates = list(candidates)
        with self.db.transaction():
            campaign_id = self.ensure_campaign(campaign_key, public_hash, kind, message_hash, preview)
            campaign_row = self.db.get("campaigns", {"campaign_key": campaign_key})
            if campaign_row and campaign_row["status"] == "archived":
                raise RuntimeError("campaign is archived; explicitly unarchive it before preparing another run")
            self.link_campaign_account(campaign_id, account)
            job_id = self.ensure_job(account, campaign_key, kind, message_hash)
            job = self.db.get("message_jobs", {"job_id": job_id})
            if job and job["status"] in (JOB_RUNNING, JOB_STOPPING):
                raise RuntimeError("job is already running")
            seen = set()
            for candidate in candidates:
                guid = str(candidate["contact_guid"])
                seen.add(guid)
                payload = _payload_text(candidate.get("payload", {}))
                candidate_eligible = bool(candidate.get("eligible", True))
                op_key = operation_key(account, guid, campaign_key, kind)
                state = self.db.get("delivery_states", {
                    "account": account, "contact_guid": guid,
                    "campaign_hash": campaign_key, "kind": kind})
                queue = self.db.get("processing_queue", {
                    "account": account, "contact_guid": guid,
                    "campaign_hash": campaign_key, "kind": kind})
                if queue is not None:
                    attempted = self.db.query_one(
                        """SELECT 1 FROM message_attempts
                        WHERE job_id=? AND account=? AND contact_guid=? AND campaign_hash=? AND kind=?
                        LIMIT 1""",
                        (queue["job_id"], account, guid, campaign_key, kind))
                    attempted_operation = (state is not None or attempted is not None
                                           or queue["status"] in
                                           (INFLIGHT, DONE, "FAILED", "HOLD_UNKNOWN", "RATE_LIMITED"))
                    if attempted_operation and (
                            _payload_message_text(queue["payload"])
                            != _payload_message_text(candidate.get("payload", {}))):
                        raise ValueError("attempted operation payload cannot be changed")
                if queue is None:
                    initial_status = QUEUED if candidate_eligible else candidate.get("hold_status", "HOLD_CONSENT")
                    self.db.execute(
                        """INSERT INTO processing_queue
                        (job_id,account,contact_guid,campaign_hash,kind,priority,status,payload,eligible,created_at,updated_at)
                        VALUES (?,?,?,?,?,0,?,?,?,?,?)""",
                        (job_id, account, guid, campaign_key, kind, initial_status, payload,
                         1 if candidate_eligible else 0, now_iso(), now_iso()))
                    continue
                state_value = state["state"] if state else None
                if state_value == DELIVERY_CONFIRMED_SENT:
                    status, eligible = DONE, 0
                elif state_value == DELIVERY_UNKNOWN:
                    status, eligible = "HOLD_UNKNOWN", 0
                elif state_value == DELIVERY_RATE_LIMITED:
                    # Passing lift_at is not user recovery evidence.  Only an
                    # explicit recovery row authorizes the next preparation;
                    # that row is consumed by claim_next.
                    active_limit = self.active_rate_limit(account, campaign_key, guid, kind)
                    recovery = self.db.get("rate_limit_recoveries", {
                        "account": account, "contact_guid": guid,
                        "campaign_hash": campaign_key, "kind": kind})
                    if active_limit or not recovery:
                        status, eligible = "RATE_LIMITED", 0
                    else:
                        status, eligible = QUEUED, 1
                elif state_value == DELIVERY_CONFIRMED_FAILED:
                    attempts = int(state["attempt_count"] or 0)
                    if allow_failed_retry and attempts < MAX_FAILED_ATTEMPTS:
                        status, eligible = QUEUED, 1
                    else:
                        status, eligible = "FAILED", 0
                elif queue["status"] == INFLIGHT:
                    # A stale inflight row is never blindly retried.
                    status, eligible = "HOLD_UNKNOWN", 0
                    self.db.execute(
                        """INSERT INTO delivery_states
                    (account,contact_guid,campaign_hash,kind,state,evidence,request_id,attempt_count,eligible,status,created_at,updated_at)
                    VALUES (?,?,?,?,?,?,?,?,0,'ACTIVE',?,?)
                    ON CONFLICT(account,contact_guid,campaign_hash,kind) DO UPDATE SET
                    state=excluded.state,evidence=excluded.evidence,request_id=excluded.request_id,
                    message_id=NULL,conversation_id=NULL,eligible=0,updated_at=excluded.updated_at""",
                    (account, guid, campaign_key, kind, DELIVERY_UNKNOWN,
                     "interrupted operation requires verification", op_key,
                     int(state["attempt_count"] if state else 0), now_iso(), now_iso()))
                elif candidate_eligible and queue["status"] in (QUEUED, "HOLD", "HOLD_CONSENT", SKIPPED):
                    # HOLD can mean "outside this run's cap", not a delivery
                    # verdict.  A later explicitly eligible preparation may
                    # select it; a true UNKNOWN state never takes this path.
                    status, eligible = QUEUED, 1
                elif queue["status"] == QUEUED:
                    status, eligible = QUEUED, 1
                else:
                    # A DONE/FAILED row without a delivery state is inconsistent;
                    # preserve it as unknown instead of sending again.
                    status, eligible = "HOLD_UNKNOWN", 0
                if (not candidate_eligible and queue["status"] != INFLIGHT
                        and state_value not in (DELIVERY_CONFIRMED_SENT, DELIVERY_UNKNOWN)):
                    status, eligible = candidate.get("hold_status", "HOLD_CONSENT"), 0
                self.db.execute(
                    """UPDATE processing_queue SET job_id=?,payload=?,status=?,eligible=?,updated_at=?
                    WHERE account=? AND contact_guid=? AND campaign_hash=? AND kind=?""",
                    (job_id, payload, status, eligible, now_iso(), account, guid, campaign_key, kind))
            # Contacts missing from a newer cache are held, never deleted.
            rows = self.db.query(
                "SELECT contact_guid,status FROM processing_queue WHERE job_id=? AND account=? AND campaign_hash=? AND kind=?",
                (job_id, account, campaign_key, kind))
            for row in rows:
                if row["contact_guid"] not in seen and row["status"] == QUEUED:
                    self.db.execute(
                        "UPDATE processing_queue SET status='HOLD',eligible=0,updated_at=? WHERE job_id=? AND contact_guid=?",
                        (now_iso(), job_id, row["contact_guid"]))
            total = int(self.db.query_one(
                "SELECT COUNT(*) AS n FROM processing_queue WHERE job_id=? AND status='QUEUED' AND eligible=1",
                (job_id,))["n"])
            ts = now_iso()
            self._refresh_job_counters(job_id)
            self.db.execute(
                """UPDATE message_jobs SET status=?,started_at=NULL,finished_at=NULL,
                checkpoint_at=NULL,reason='',last_error='',updated_at=? WHERE job_id=?""",
                (JOB_PENDING, ts, job_id))
            self.db.execute("UPDATE campaign_accounts SET status='pending',updated_at=? WHERE campaign_id=? AND account=?",
                            (ts, campaign_id, account))
            return {"job_id": job_id, "total": total, "campaign_id": campaign_id}

    # ------------------------------------------------------------------ claiming / completion
    def active_rate_limit(self, account: str, campaign_hash: Optional[str] = None,
                          contact_guid: Optional[str] = None, kind: Optional[str] = None) -> Optional[Any]:
        """Return an active account/service limit, or a matching operation limit.

        Omitting contact/kind deliberately checks only account/service scope;
        an operation-scoped event must not stop every other recipient.
        """
        now = int(time.time())
        if contact_guid is not None and kind is not None and campaign_hash is not None:
            sql = """SELECT * FROM rate_limit_events
            WHERE status='ACTIVE' AND (lift_at IS NULL OR lift_at > ?)
              AND ((account=? OR (scope='service' AND account='*'))
                   AND scope IN ('account','service')
                   OR (scope='operation' AND account=? AND campaign_hash=?
                       AND contact_guid=? AND kind=?))
            ORDER BY detected_at DESC LIMIT 1"""
            params = (now, account, account, campaign_hash, contact_guid, kind)
        else:
            sql = """SELECT * FROM rate_limit_events
            WHERE status='ACTIVE' AND (lift_at IS NULL OR lift_at > ?)
              AND (account=? OR (scope='service' AND account='*'))
              AND scope IN ('account','service')
            ORDER BY detected_at DESC LIMIT 1"""
            params = (now, account)
        return self.db.query_one(sql, params)

    def claim_next(self, account: str, job_id: int, worker_id: str) -> Optional[Dict[str, Any]]:
        """Atomically claim one eligible operation; no two workers can claim it."""
        with self.db.transaction():
            job = self.db.get("message_jobs", {"job_id": job_id})
            campaign_hash = job["campaign_hash"] if job else None
            limited = self.active_rate_limit(account, campaign_hash)
            if limited:
                return {"blocked": "rate_limited", "event": dict(limited)}
            consent_blocked = False
            unavailable_blocked = False
            while True:
                row = self.db.query_one(
                    """SELECT q.*,d.state AS delivery_state,d.attempt_count AS state_attempts
                    FROM processing_queue q
                    LEFT JOIN delivery_states d ON d.account=q.account AND d.contact_guid=q.contact_guid
                      AND d.campaign_hash=q.campaign_hash AND d.kind=q.kind
                    WHERE q.job_id=? AND q.account=? AND q.status='QUEUED' AND q.eligible=1
                    ORDER BY q.priority,q.id LIMIT 1""",
                    (job_id, account))
                if row is None:
                    if consent_blocked:
                        return {"blocked": "consent"}
                    if unavailable_blocked:
                        return {"blocked": "unavailable"}
                    return None
                # Consent is checked again at the durable claim boundary.  A
                # preview or a previously granted preference is not permission
                # to send after the recipient opts out.
                preference = self.db.get("recipient_preferences", {
                    "account": account, "contact_guid": row["contact_guid"]})
                if (preference is None or preference["opted_out"]
                        or preference["consent"] != CONSENT_GRANTED):
                    self.db.execute(
                        "UPDATE processing_queue SET status='HOLD_CONSENT',eligible=0,locked_by=NULL,locked_at=NULL,updated_at=? WHERE id=?",
                        (now_iso(), row["id"]))
                    self.activity(account, "WARN", "consent",
                                  "claim held: consent is not currently granted for %s" % row["contact_guid"],
                                  campaign_hash=row["campaign_hash"])
                    consent_blocked = True
                    continue
                contact = self.db.get("contacts", {"account": account, "guid": row["contact_guid"]})
                if contact and (contact["deleted"] or contact["status"] == "deleted"):
                    self.db.execute(
                        "UPDATE processing_queue SET status='HOLD',eligible=0,locked_by=NULL,locked_at=NULL,updated_at=? WHERE id=?",
                        (now_iso(), row["id"]))
                    self.activity(account, "WARN", "consent",
                                  "claim held: recipient is deleted for %s" % row["contact_guid"],
                                  campaign_hash=row["campaign_hash"])
                    unavailable_blocked = True
                    continue
                state = row["delivery_state"]
                if state == DELIVERY_CONFIRMED_SENT:
                    self.db.execute("UPDATE processing_queue SET status='DONE',eligible=0,updated_at=? WHERE id=?",
                                    (now_iso(), row["id"]))
                    continue
                if state == DELIVERY_UNKNOWN:
                    self.db.execute("UPDATE processing_queue SET status='HOLD_UNKNOWN',eligible=0,updated_at=? WHERE id=?",
                                    (now_iso(), row["id"]))
                    continue
                if state == DELIVERY_RATE_LIMITED:
                    recovery = self.db.get("rate_limit_recoveries", {
                        "account": account, "contact_guid": row["contact_guid"],
                        "campaign_hash": row["campaign_hash"], "kind": row["kind"]})
                    if not recovery:
                        self.db.execute("UPDATE processing_queue SET status='RATE_LIMITED',eligible=0,updated_at=? WHERE id=?",
                                        (now_iso(), row["id"]))
                        continue
                operation_limit = self.active_rate_limit(
                    account, row["campaign_hash"], row["contact_guid"], row["kind"])
                if operation_limit:
                    # Skip only the affected operation; other recipients in the
                    # same campaign remain eligible to run.
                    self.db.execute(
                        "UPDATE processing_queue SET status='RATE_LIMITED',eligible=0,updated_at=? WHERE id=?",
                        (now_iso(), row["id"]))
                    self.db.execute(
                        """INSERT INTO delivery_states
                        (account,contact_guid,campaign_hash,kind,state,evidence,request_id,attempt_count,eligible,status,created_at,updated_at)
                        VALUES (?,?,?,?,?,?,?,0,0,'ACTIVE',?,?)
                        ON CONFLICT(account,contact_guid,campaign_hash,kind) DO UPDATE SET
                        state='RATE_LIMITED',evidence=excluded.evidence,request_id=excluded.request_id,
                        eligible=0,updated_at=excluded.updated_at""",
                        (account, row["contact_guid"], row["campaign_hash"], row["kind"],
                         DELIVERY_RATE_LIMITED, "active operation-scoped rate limit",
                         operation_key(account, row["contact_guid"], row["campaign_hash"], row["kind"]),
                         now_iso(), now_iso()))
                    continue
                attempt_no = int(self.db.query_one(
                    "SELECT COALESCE(MAX(attempt_no),0)+1 AS n FROM message_attempts WHERE job_id=? AND contact_guid=? AND kind=?",
                    (job_id, row["contact_guid"], row["kind"]))["n"])
                op_id = operation_key(account, row["contact_guid"], row["campaign_hash"], row["kind"])
                ts = now_iso()
                self.db.execute(
                    """UPDATE processing_queue SET status='INFLIGHT',locked_by=?,locked_at=?,eligible=0,updated_at=?
                    WHERE id=? AND status='QUEUED'""",
                    (worker_id, ts, ts, row["id"]))
                if self.db.query_one("SELECT changes() AS n")["n"] != 1:
                    continue
                # Explicit recovery is single-use.  If the process crashes
                # after this claim, the operation becomes UNKNOWN instead of
                # silently inheriting the old recovery permission.
                self.db.execute(
                    """DELETE FROM rate_limit_recoveries
                    WHERE account=? AND contact_guid=? AND campaign_hash=? AND kind=?""",
                    (account, row["contact_guid"], row["campaign_hash"], row["kind"]))
                self.db.execute(
                    """INSERT INTO delivery_states
                    (account,contact_guid,campaign_hash,kind,state,evidence,request_id,attempt_count,eligible,status,created_at,updated_at)
                    VALUES (?,?,?,?,?,?,?,?,0,'ACTIVE',?,?)
                    ON CONFLICT(account,contact_guid,campaign_hash,kind) DO UPDATE SET
                    state='UNKNOWN',evidence=excluded.evidence,request_id=excluded.request_id,
                    message_id=NULL,conversation_id=NULL,
                    attempt_count=excluded.attempt_count,eligible=0,updated_at=excluded.updated_at""",
                    (account, row["contact_guid"], row["campaign_hash"], row["kind"], DELIVERY_UNKNOWN,
                     "claimed; server outcome not yet known", op_id, attempt_no, ts, ts))
                try:
                    payload = json.loads(row["payload"])
                except Exception:
                    payload = {"text": ""}
                attempt_id = self.db.execute(
                    """INSERT INTO message_attempts
                    (job_id,account,contact_guid,campaign_hash,kind,attempt_no,request_id,result,status,
                     transport_attempts,created_at,updated_at)
                    VALUES (?,?,?,?,?,?,?,'UNKNOWN','PENDING',0,?,?)""",
                    (job_id, account, row["contact_guid"], row["campaign_hash"], row["kind"],
                     attempt_no, op_id, ts, ts)).lastrowid
                self.db.execute(
                    "UPDATE message_jobs SET status='RUNNING',started_at=COALESCE(started_at,?),updated_at=? WHERE job_id=?",
                    (ts, ts, job_id))
                return {
                    "attempt_id": int(attempt_id), "job_id": job_id, "account": account,
                    "contact_guid": row["contact_guid"], "campaign_hash": row["campaign_hash"],
                    "kind": row["kind"], "attempt_no": attempt_no, "request_id": op_id,
                    "rnd": request_number(op_id), "payload": payload,
                    "text": payload.get("text", ""),
                }

    def mark_attempt_started(self, attempt_id: int) -> None:
        """Record that a claimed operation is about to enter the client."""
        self.db.execute(
            """UPDATE message_attempts SET request_started_at=COALESCE(request_started_at,?),
            updated_at=? WHERE attempt_id=? AND status='PENDING'""",
            (now_iso(), now_iso(), attempt_id))

    def mark_attempt_sent(self, attempt_id: int) -> None:
        """Record immediately before the single HTTP POST is initiated.

        The transition is deliberately one-way.  A stale callback must not
        dispatch after cancellation/recovery has already recorded an outcome.
        """
        ts = now_iso()
        cur = self.db.execute(
            """UPDATE message_attempts SET request_sent_at=COALESCE(request_sent_at,?),
            transport_attempts=1,status='SENT',updated_at=?
            WHERE attempt_id=? AND status='PENDING'""",
            (ts, ts, attempt_id))
        if cur.rowcount != 1:
            raise RuntimeError("attempt is no longer pending; refusing to dispatch")

    def mark_attempt_response(self, attempt_id: int) -> None:
        """Record that a response/error payload was received, not acceptance."""
        self.db.execute(
            """UPDATE message_attempts SET response_received_at=COALESCE(response_received_at,?),
            updated_at=? WHERE attempt_id=? AND status IN ('PENDING','SENT')""",
            (now_iso(), now_iso(), attempt_id))

    def complete_attempt(self, attempt_id: int, verdict: Any, scope: str = SCOPE_ACCOUNT) -> None:
        """Atomically persist verdict, receipt, queue transition and checkpoint."""
        if isinstance(verdict, dict):
            verdict = SimpleNamespace(**verdict)
        state = verdict.state
        if state not in (DELIVERY_CONFIRMED_SENT, DELIVERY_CONFIRMED_FAILED,
                         DELIVERY_UNKNOWN, DELIVERY_RATE_LIMITED):
            raise ValueError("invalid delivery state: %r" % state)
        receipt_message_id = getattr(verdict, "message_id", None)
        receipt_conversation_id = getattr(verdict, "conversation_id", None)
        missing_receipt = state == DELIVERY_CONFIRMED_SENT and not _has_message_id(receipt_message_id)
        if missing_receipt:
            # Never let a caller-supplied or malformed verdict invent a
            # confirmed delivery without a concrete server message id.
            state = DELIVERY_UNKNOWN
            receipt_message_id = None
            receipt_conversation_id = None
        with self.db.transaction():
            attempt = self.db.get("message_attempts", {"attempt_id": attempt_id})
            if attempt is None:
                raise RuntimeError("attempt does not exist")
            if attempt["status"] not in ("PENDING", "SENT"):
                return  # idempotent completion; never count twice
            ts = now_iso()
            accepted = state == DELIVERY_CONFIRMED_SENT and _has_message_id(receipt_message_id)
            error_code = _diagnostic_text(getattr(verdict, "error_code", None), mask_tokens=True) or None
            error_text = _diagnostic_text(getattr(verdict, "error_text", ""), mask_tokens=True)
            verdict_evidence = ("confirmed verdict lacked a concrete message id; outcome unknown"
                                if missing_receipt else
                                _diagnostic_text(getattr(verdict, "evidence", "")))
            self.db.execute(
                """UPDATE message_attempts SET result=?,error_code=?,error_text=?,server_msg_id=?,
                server_conv_id=?,evidence=?,status='RECORDED',
                server_accepted_at=CASE WHEN ? THEN COALESCE(server_accepted_at,?) ELSE server_accepted_at END,
                receipt_received_at=CASE WHEN ? THEN COALESCE(receipt_received_at,?) ELSE receipt_received_at END,
                updated_at=? WHERE attempt_id=?""",
                (state, error_code, error_text,
                 receipt_message_id, receipt_conversation_id,
                 verdict_evidence, accepted, ts,
                 accepted, ts, ts, attempt_id))
            existing = self.db.get("delivery_states", {
                "account": attempt["account"], "contact_guid": attempt["contact_guid"],
                "campaign_hash": attempt["campaign_hash"], "kind": attempt["kind"]})
            # A confirmed receipt is monotonic: a late ambiguous response can
            # never downgrade it to UNKNOWN or FAILED.
            if existing and existing["state"] == DELIVERY_CONFIRMED_SENT:
                # Receipts are monotonic in both directions: neither a late
                # ambiguous response nor a different late message id may replace
                # the already confirmed delivery evidence.
                final_state = DELIVERY_CONFIRMED_SENT
                evidence = _diagnostic_text(existing["evidence"]) or verdict_evidence
                message_id = existing["message_id"] or receipt_message_id
                conversation_id = existing["conversation_id"] or receipt_conversation_id
            else:
                final_state = state
                evidence = verdict_evidence
                message_id = receipt_message_id
                conversation_id = receipt_conversation_id
            self.db.execute(
                """INSERT INTO delivery_states
                (account,contact_guid,campaign_hash,kind,state,evidence,request_id,message_id,conversation_id,attempt_count,eligible,status,created_at,updated_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,0,'ACTIVE',?,?)
                ON CONFLICT(account,contact_guid,campaign_hash,kind) DO UPDATE SET
                state=excluded.state,evidence=excluded.evidence,request_id=excluded.request_id,
                message_id=excluded.message_id,conversation_id=excluded.conversation_id,
                attempt_count=excluded.attempt_count,eligible=0,updated_at=excluded.updated_at""",
                (attempt["account"], attempt["contact_guid"], attempt["campaign_hash"], attempt["kind"],
                 final_state, evidence, attempt["request_id"], message_id, conversation_id,
                 int(attempt["attempt_no"]), ts, ts))
            queue_status = {
                DELIVERY_CONFIRMED_SENT: DONE,
                DELIVERY_CONFIRMED_FAILED: "FAILED",
                DELIVERY_UNKNOWN: "HOLD_UNKNOWN",
                DELIVERY_RATE_LIMITED: "RATE_LIMITED",
            }.get(state, "HOLD_UNKNOWN")
            if final_state == DELIVERY_CONFIRMED_SENT:
                queue_status = DONE
            self.db.execute(
                """UPDATE processing_queue SET status=?,locked_by=NULL,locked_at=NULL,eligible=0,updated_at=?
                WHERE account=? AND contact_guid=? AND campaign_hash=? AND kind=?""",
                (queue_status, ts, attempt["account"], attempt["contact_guid"],
                 attempt["campaign_hash"], attempt["kind"]))
            if state == DELIVERY_CONFIRMED_SENT and _has_message_id(receipt_message_id):
                receipt_conversation_id = receipt_conversation_id or conversation_id
                receipt_evidence = verdict_evidence or evidence
                self.db.execute(
                    """INSERT INTO delivery_receipts
                    (account,contact_guid,campaign_hash,kind,message_id,conversation_id,request_id,
                     server_status,received_at,evidence,status,created_at,updated_at)
                    VALUES (?,?,?,?,?,?,?,?,?,?, 'RECORDED',?,?)
                    ON CONFLICT(account,contact_guid,campaign_hash,kind,message_id) DO UPDATE SET
                    conversation_id=excluded.conversation_id,request_id=excluded.request_id,
                    server_status=excluded.server_status,received_at=excluded.received_at,
                    evidence=excluded.evidence,updated_at=excluded.updated_at""",
                    (attempt["account"], attempt["contact_guid"], attempt["campaign_hash"], attempt["kind"],
                     receipt_message_id, receipt_conversation_id, attempt["request_id"], "OK", ts, receipt_evidence, ts, ts))
            if error_code or error_text:
                self.db.execute(
                    """INSERT INTO error_logs
                    (ts,account,campaign_hash,contact_guid,kind,code,message,status,created_at,updated_at)
                    VALUES (?,?,?,?,?,?,?,'RECORDED',?,?)""",
                    (ts, attempt["account"], attempt["campaign_hash"], attempt["contact_guid"], attempt["kind"],
                     error_code, error_text, ts, ts))
            self._refresh_job_counters(attempt["job_id"])
            checkpoint = _checkpoint_ts()
            state_json = json_dumps({"job_id": attempt["job_id"], "account": attempt["account"],
                                     "last_attempt": attempt_id, "state": final_state})
            self.db.execute(
                """INSERT INTO campaign_checkpoints
                (job_id,account,checkpoint_at,state_json,status,created_at,updated_at)
                VALUES (?,?,?,?,'VALID',?,?)""",
                (attempt["job_id"], attempt["account"], checkpoint, state_json, ts, ts))
            self.db.execute("UPDATE message_jobs SET checkpoint_at=?,updated_at=? WHERE job_id=?",
                            (checkpoint, ts, attempt["job_id"]))
            self.activity(attempt["account"], "INFO", "engine",
                          "attempt=%s state=%s" % (attempt_id, final_state),
                          campaign_hash=attempt["campaign_hash"])

    def record_verification(self, operation: Dict[str, Any], verdict: Any) -> None:
        """Persist verification evidence without creating a network attempt."""
        is_dict = isinstance(verdict, dict)
        state = verdict.get("state") if is_dict else getattr(verdict, "state", None)
        if state not in (DELIVERY_CONFIRMED_SENT, DELIVERY_CONFIRMED_FAILED,
                         DELIVERY_UNKNOWN, DELIVERY_RATE_LIMITED):
            raise ValueError("invalid verification state")
        verification_state = state
        verdict_message_id = (verdict.get("message_id") if is_dict
                              else getattr(verdict, "message_id", None))
        verdict_conversation_id = (verdict.get("conversation_id") if is_dict
                                   else getattr(verdict, "conversation_id", None))
        verdict_evidence = _diagnostic_text(
            verdict.get("evidence", "") if is_dict else getattr(verdict, "evidence", ""))
        if state == DELIVERY_CONFIRMED_SENT and not _has_message_id(verdict_message_id):
            state = DELIVERY_UNKNOWN
            verification_state = state
            verdict_message_id = None
            verdict_conversation_id = None
            verdict_evidence = "verification lacked a concrete message id; outcome unknown"
        account = operation["account"]
        guid = operation["contact_guid"]
        campaign = operation["campaign_hash"]
        kind = operation["kind"]
        with self.db.transaction():
            job = self.db.get("message_jobs", {"account": account, "campaign_hash": campaign, "kind": kind})
            if not job:
                raise RuntimeError("verification job does not exist")
            old = self.db.get("delivery_states", {"account": account, "contact_guid": guid,
                                                   "campaign_hash": campaign, "kind": kind})
            if old and old["state"] == DELIVERY_CONFIRMED_FAILED:
                raise RuntimeError("a confirmed failure cannot be rewritten by history verification")
            attempt_id = operation.get("attempt_id")
            if attempt_id is not None:
                if not isinstance(attempt_id, int) or isinstance(attempt_id, bool):
                    raise ValueError("attempt_id must be an integer")
                attempt = self.db.get("message_attempts", {"attempt_id": attempt_id})
                if (attempt is None or attempt["job_id"] != job["job_id"]
                        or attempt["account"] != account or attempt["contact_guid"] != guid
                        or attempt["campaign_hash"] != campaign or attempt["kind"] != kind):
                    raise RuntimeError("verification attempt identity does not match the operation")
            else:
                # Compatibility for internal callers that predate attempt ids;
                # bridge callers now always supply the exact attempt.
                attempt = self.db.query_one(
                    """SELECT * FROM message_attempts
                    WHERE job_id=? AND account=? AND contact_guid=? AND campaign_hash=? AND kind=?
                    ORDER BY attempt_no DESC,attempt_id DESC LIMIT 1""",
                    (job["job_id"], account, guid, campaign, kind))
            if (attempt is not None and operation.get("request_id")
                    and attempt["request_id"] and operation["request_id"] != attempt["request_id"]):
                raise RuntimeError("verification request id does not match the attempt")
            # Keep the actual verification outcome separate from the current
            # state.  A later fetch cannot erase a receipt or an active limit.
            final_state = state
            if old and old["state"] == DELIVERY_RATE_LIMITED and state == DELIVERY_UNKNOWN:
                final_state = DELIVERY_RATE_LIMITED
            if old and old["state"] == DELIVERY_CONFIRMED_SENT:
                final_state = DELIVERY_CONFIRMED_SENT
            ts = now_iso()
            request_id = ((attempt["request_id"] if attempt is not None else "")
                          or operation.get("request_id") or (old["request_id"] if old else ""))
            message_id = verdict_message_id
            conversation_id = verdict_conversation_id
            evidence = verdict_evidence
            if old and old["state"] == DELIVERY_CONFIRMED_SENT:
                message_id = old["message_id"] or verdict_message_id
                conversation_id = old["conversation_id"] or verdict_conversation_id
                evidence = _diagnostic_text(old["evidence"]) or verdict_evidence
            attempt_count = (int(attempt["attempt_no"]) if attempt is not None
                             else int(old["attempt_count"] or 0) if old else 0)
            cur = self.db.execute(
                """INSERT INTO delivery_verifications
                (attempt_id,account,contact_guid,campaign_hash,kind,request_id,message_id,
                 conversation_id,state,evidence,status,created_at,updated_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,'RECORDED',?,?)""",
                (int(attempt["attempt_id"]) if attempt is not None else None, account, guid, campaign, kind,
                 request_id, verdict_message_id, verdict_conversation_id, verification_state, verdict_evidence, ts, ts))
            verification_id = int(cur.lastrowid)
            self.db.execute(
                """INSERT INTO delivery_states
                (account,contact_guid,campaign_hash,kind,state,evidence,request_id,message_id,
                 conversation_id,attempt_count,eligible,status,created_at,updated_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,0,'ACTIVE',?,?)
                ON CONFLICT(account,contact_guid,campaign_hash,kind) DO UPDATE SET
                state=excluded.state,evidence=excluded.evidence,request_id=excluded.request_id,
                message_id=excluded.message_id,conversation_id=excluded.conversation_id,
                attempt_count=excluded.attempt_count,eligible=0,updated_at=excluded.updated_at""",
                (account, guid, campaign, kind, final_state, evidence, request_id, message_id,
                 conversation_id, attempt_count, ts, ts))
            queue_status = {DELIVERY_CONFIRMED_SENT: DONE, DELIVERY_CONFIRMED_FAILED: "FAILED",
                            DELIVERY_UNKNOWN: "HOLD_UNKNOWN", DELIVERY_RATE_LIMITED: "RATE_LIMITED"}[final_state]
            self.db.execute(
                """UPDATE processing_queue SET status=?,eligible=0,locked_by=NULL,locked_at=NULL,updated_at=?
                WHERE account=? AND contact_guid=? AND campaign_hash=? AND kind=?""",
                (queue_status, ts, account, guid, campaign, kind))
            if verification_state == DELIVERY_CONFIRMED_SENT and verdict_message_id:
                self.db.execute(
                    """INSERT INTO delivery_receipts
                    (account,contact_guid,campaign_hash,kind,message_id,conversation_id,request_id,
                     server_status,received_at,evidence,status,created_at,updated_at)
                    VALUES (?,?,?,?,?,?,?,'OK',?,?,'RECORDED',?,?)
                    ON CONFLICT(account,contact_guid,campaign_hash,kind,message_id) DO UPDATE SET
                    conversation_id=excluded.conversation_id,request_id=excluded.request_id,
                    server_status=excluded.server_status,received_at=excluded.received_at,
                    evidence=excluded.evidence,updated_at=excluded.updated_at""",
                    (account, guid, campaign, kind, verdict_message_id,
                     verdict_conversation_id or conversation_id, request_id,
                     ts, verdict_evidence or evidence, ts, ts))
            self._refresh_job_counters(job["job_id"])
            checkpoint = _checkpoint_ts()
            state_json = json_dumps({"job_id": job["job_id"], "account": account,
                                     "verification_id": verification_id, "state": final_state,
                                     "verification_state": verification_state})
            self.db.execute(
                """INSERT INTO campaign_checkpoints
                (job_id,account,checkpoint_at,state_json,status,created_at,updated_at)
                VALUES (?,?,?,?,'VALID',?,?)""",
                (job["job_id"], account, checkpoint, state_json, ts, ts))
            self.db.execute("UPDATE message_jobs SET checkpoint_at=?,updated_at=? WHERE job_id=?",
                            (checkpoint, ts, job["job_id"]))
            self.activity(account, "INFO", "verification",
                          "verification=%s state=%s current=%s; network attempts unchanged" %
                          (verification_id, verification_state, final_state), campaign_hash=campaign)

    # ------------------------------------------------------------------ recovery / status
    def recover_interrupted(self) -> Dict[str, int]:
        """Make crash ambiguity explicit; never automatically resend it."""
        recovered = {"queue": 0, "attempts": 0, "jobs": 0}
        with self.db.transaction():
            rows = self.db.query("SELECT * FROM processing_queue WHERE status='INFLIGHT'")
            ts = now_iso()
            for row in rows:
                identity = {"account": row["account"], "contact_guid": row["contact_guid"],
                            "campaign_hash": row["campaign_hash"], "kind": row["kind"]}
                existing = self.db.get("delivery_states", identity)
                if existing and existing["state"] == DELIVERY_CONFIRMED_SENT:
                    # A receipt is monotonic; never downgrade it during recovery.
                    self.db.execute(
                        "UPDATE processing_queue SET status='DONE',eligible=0,locked_by=NULL,locked_at=NULL,updated_at=? WHERE id=?",
                        (ts, row["id"]))
                    continue
                attempt_count = int(existing["attempt_count"] or 0) if existing else 0
                self.db.execute(
                    "UPDATE processing_queue SET status='HOLD_UNKNOWN',eligible=0,locked_by=NULL,locked_at=NULL,updated_at=? WHERE id=?",
                    (ts, row["id"]))
                self.db.execute(
                    """INSERT INTO delivery_states
                    (account,contact_guid,campaign_hash,kind,state,evidence,request_id,attempt_count,eligible,status,created_at,updated_at)
                    VALUES (?,?,?,?,?,?,?,?,0,'ACTIVE',?,?)
                    ON CONFLICT(account,contact_guid,campaign_hash,kind) DO UPDATE SET
                    state='UNKNOWN',evidence=excluded.evidence,request_id=excluded.request_id,
                    message_id=NULL,conversation_id=NULL,
                    attempt_count=excluded.attempt_count,eligible=0,updated_at=excluded.updated_at""",
                    (row["account"], row["contact_guid"], row["campaign_hash"], row["kind"], DELIVERY_UNKNOWN,
                     "process restarted while request was inflight; verify before any retry",
                     operation_key(row["account"], row["contact_guid"], row["campaign_hash"], row["kind"]),
                     attempt_count, ts, ts))
                recovered["queue"] += 1
            cur = self.db.execute(
                """UPDATE message_attempts SET result='UNKNOWN',status='RECORDED',
                evidence=CASE WHEN evidence IS NULL OR evidence='' THEN 'process restarted during request' ELSE evidence END,
                updated_at=? WHERE status IN ('PENDING','SENT')""",
                (ts,))
            recovered["attempts"] = cur.rowcount
            cur = self.db.execute(
                """UPDATE message_jobs SET status='INTERRUPTED',finished_at=?,updated_at=?,
                reason='process restarted; unresolved operations require verification'
                WHERE status IN ('RUNNING','STOPPING')""",
                (ts, ts))
            recovered["jobs"] = cur.rowcount
            for job in self.db.query("SELECT job_id FROM message_jobs"):
                self._refresh_job_counters(int(job["job_id"]))
        return recovered

    def finish_job(self, job_id: int, status: str = JOB_FINISHED, reason: str = "") -> None:
        ts = now_iso()
        safe_reason = _diagnostic_text(reason, mask_tokens=True)
        self.db.execute(
            """UPDATE message_jobs SET status=?,finished_at=?,reason=?,
            last_error=CASE WHEN ?='FINISHED' THEN '' ELSE ? END,updated_at=? WHERE job_id=?""",
            (status, ts, safe_reason, status, safe_reason, ts, job_id))
        self._refresh_job_counters(job_id)

    def set_job_running(self, job_id: int, reason: str = "") -> None:
        ts = now_iso()
        safe_reason = _diagnostic_text(reason, mask_tokens=True)
        self.db.execute(
            """UPDATE message_jobs SET status='RUNNING',reason=?,finished_at=NULL,
            last_error='',updated_at=? WHERE job_id=?""", (safe_reason, ts, job_id))

    def set_job_stopping(self, job_id: int, reason: str = "") -> None:
        ts = now_iso()
        safe_reason = _diagnostic_text(reason, mask_tokens=True)
        self.db.execute("UPDATE message_jobs SET status='STOPPING',reason=?,updated_at=? WHERE job_id=?",
                        (safe_reason, ts, job_id))

    def job_row(self, job_id: int):
        return self.db.get("message_jobs", {"job_id": job_id})

    def job_snapshot(self, job_id: int) -> Dict[str, Any]:
        job = self.job_row(job_id)
        if not job:
            return {"status": "idle"}
        counts = {r["status"]: int(r["n"]) for r in self.db.query(
            "SELECT status,COUNT(*) AS n FROM processing_queue WHERE job_id=? GROUP BY status", (job_id,))}
        status_map = {JOB_PENDING: "pending", JOB_RUNNING: "running", JOB_STOPPING: "stopping",
                      JOB_FINISHED: "finished", JOB_STOPPED: "stopped", JOB_INTERRUPTED: "interrupted"}
        total = int(job["total"] or 0)
        processed = int(job["processed"] or 0)
        unresolved = counts.get("HOLD_UNKNOWN", 0) + counts.get("RATE_LIMITED", 0)
        return {
            "job_id": int(job["job_id"]), "account": job["account"],
            "campaign_hash": job["campaign_hash"], "kind": job["kind"],
            "status": status_map.get(job["status"], "stopped"),
            "total": total, "processed": processed, "left": max(total - processed, 0),
            "ok": int(job["ok"] or 0), "fail": int(job["fail"] or 0),
            "unknown": int(job["unknown"] or 0), "rate_limited": int(job["rate_limited"] or 0),
            "remaining": counts.get(QUEUED, 0), "inflight": counts.get(INFLIGHT, 0),
            "hold_unknown": counts.get("HOLD_UNKNOWN", 0), "limited": counts.get("RATE_LIMITED", 0),
            "unresolved": unresolved,
            "resumable": counts.get(QUEUED, 0) > 0 and job["status"] in (JOB_PENDING, JOB_STOPPED, JOB_INTERRUPTED),
            "can_verify": unresolved > 0,
            "reason": _diagnostic_text(job["reason"], mask_tokens=True),
            "last_error": _diagnostic_text(job["last_error"], mask_tokens=True),
            "checkpoint_at": job["checkpoint_at"] or "", "counts": counts,
        }

    # ------------------------------------------------------------------ logging / preferences
    def activity(self, account: Optional[str], level: str, module: str, message: str,
                 campaign_hash: Optional[str] = None) -> None:
        ts = now_iso()
        # Keep operational IDs readable while removing credential assignments,
        # private keys and phone numbers from free-form history text.
        safe_message = redact_public_text(message, mask_phone=True, mask_tokens=False)
        self.db.execute(
            """INSERT INTO activity_logs (ts,level,module,message,account,status,created_at,updated_at)
            VALUES (?,?,?,?,?,'RECORDED',?,?)""",
            (ts, level, module, safe_message[:1000], account, ts, ts))

    def error(self, account: Optional[str], code: str, message: str,
              campaign_hash: Optional[str] = None, contact_guid: Optional[str] = None,
              kind: Optional[str] = None) -> None:
        ts = now_iso()
        safe_message = redact_public_text(message, mask_phone=True, mask_tokens=True)
        self.db.execute(
            """INSERT INTO error_logs (ts,account,campaign_hash,contact_guid,kind,code,message,status,created_at,updated_at)
            VALUES (?,?,?,?,?,?,?,'RECORDED',?,?)""",
            (ts, account, campaign_hash, contact_guid, kind, code, safe_message[:1000], ts, ts))

    def set_preference(self, account: str, contact_guid: str, consent: str = "unknown",
                       opted_out: bool = False, scope: str = "") -> None:
        ts = now_iso()
        self.db.upsert("recipient_preferences", ["account", "contact_guid"], {
            "account": account, "contact_guid": contact_guid, "consent": consent,
            "opted_out": int(opted_out), "scope": scope, "status": "ACTIVE",
            "created_at": ts, "updated_at": ts,
        }, update_cols=["consent", "opted_out", "scope", "status", "updated_at"])

    def preference(self, account: str, contact_guid: str):
        return self.db.get("recipient_preferences", {"account": account, "contact_guid": contact_guid})

    # ------------------------------------------------------------------ real dashboard
    def report(self) -> Dict[str, Any]:
        states = self.db.query("SELECT state,COUNT(*) AS n FROM delivery_states GROUP BY state")
        by_state = {r["state"]: int(r["n"]) for r in states}
        accounts = self.db.query("SELECT * FROM accounts ORDER BY account")
        per_account = []
        for acc in accounts:
            name = acc["account"]
            rows = self.db.query(
                "SELECT state,COUNT(*) AS n FROM delivery_states WHERE account=? GROUP BY state", (name,))
            counts = {r["state"]: int(r["n"]) for r in rows}
            campaigns = int(self.db.query_one(
                """SELECT COUNT(DISTINCT c.campaign_key) AS n FROM campaigns c
                JOIN campaign_accounts ca ON ca.campaign_id=c.campaign_id WHERE ca.account=?""", (name,))["n"])
            per_account.append({
                "account": name, "ok": counts.get(DELIVERY_CONFIRMED_SENT, 0),
                "fail": counts.get(DELIVERY_CONFIRMED_FAILED, 0),
                "unknown": counts.get(DELIVERY_UNKNOWN, 0),
                "rate_limited": counts.get(DELIVERY_RATE_LIMITED, 0),
                "campaigns": campaigns, "status": acc["status"],
                "last_error": acc["last_error"] or "",
                "rate_limited_until": acc["rate_limited_until"] or 0,
            })
        per_campaign = []
        for row in self.db.query(
            """SELECT account,campaign_hash,kind,COUNT(*) AS total,
            SUM(CASE WHEN state='CONFIRMED_SENT' THEN 1 ELSE 0 END) AS ok,
            SUM(CASE WHEN state='CONFIRMED_FAILED' THEN 1 ELSE 0 END) AS fail,
            SUM(CASE WHEN state='UNKNOWN' THEN 1 ELSE 0 END) AS unknown,
            SUM(CASE WHEN state='RATE_LIMITED' THEN 1 ELSE 0 END) AS rate_limited
            FROM delivery_states GROUP BY account,campaign_hash,kind
            ORDER BY account,campaign_hash,kind"""):
            per_campaign.append({k: row[k] for k in row.keys()})
        errors = [dict(r) for r in self.db.query(
            "SELECT * FROM error_logs ORDER BY ts DESC,id DESC LIMIT 30")]
        history = [dict(r) for r in self.db.query(
            "SELECT ts,level,module,message,account FROM activity_logs ORDER BY ts DESC,id DESC LIMIT 60")]
        queue_counts = {r["status"]: int(r["n"]) for r in self.db.query(
            "SELECT status,COUNT(*) AS n FROM processing_queue GROUP BY status")}
        active_jobs = int(self.db.query_one(
            "SELECT COUNT(*) AS n FROM message_jobs WHERE status IN ('RUNNING','STOPPING')")["n"])
        stopped_jobs = int(self.db.query_one(
            "SELECT COUNT(*) AS n FROM message_jobs WHERE status IN ('STOPPED','INTERRUPTED')")["n"])
        limited_accounts = [a["account"] for a in accounts if a["status"] == "limited"]
        error_accounts = [a["account"] for a in accounts if a["status"] == "error"]
        last_activity = self.db.query_one("SELECT MAX(ts) AS ts FROM activity_logs")
        eligible = int(self.db.query_one(
            "SELECT COUNT(*) AS n FROM processing_queue WHERE status='QUEUED' AND eligible=1")["n"])
        total_contacts = int(self.db.query_one("SELECT COUNT(*) AS n FROM contacts WHERE deleted=0")["n"])
        reviewed = int(self.db.query_one("SELECT COUNT(*) AS n FROM contacts WHERE reviewed_at IS NOT NULL")["n"])
        connected = [a["account"] for a in accounts if a["status"] == "ok"]
        pending = sum(v for k, v in queue_counts.items() if k in (QUEUED, INFLIGHT, "HOLD_UNKNOWN", "RATE_LIMITED", "HOLD"))
        result = {
            "ok": by_state.get(DELIVERY_CONFIRMED_SENT, 0),
            "fail": by_state.get(DELIVERY_CONFIRMED_FAILED, 0),
            "unknown": by_state.get(DELIVERY_UNKNOWN, 0),
            "rate_limited": by_state.get(DELIVERY_RATE_LIMITED, 0),
            "pending": pending,
            "eligible": eligible,
            "total_contacts": total_contacts,
            "reviewed_contacts": reviewed,
            "completed": by_state.get(DELIVERY_CONFIRMED_SENT, 0) + by_state.get(DELIVERY_CONFIRMED_FAILED, 0),
            "remaining": queue_counts.get(QUEUED, 0),
            "active_campaigns": active_jobs,
            "stopped_campaigns": stopped_jobs,
            "connected_accounts": len(connected),
            "error_accounts": len(error_accounts),
            "limited_accounts": len(limited_accounts),
            "last_activity": (last_activity["ts"] if last_activity else ""),
            "per_account": per_account,
            "per_campaign": per_campaign,
            "errors": [{"t": e["ts"], "acc": e["account"] or "", "kind": e["kind"] or "",
                        "err": e["message"], "code": e["code"] or ""} for e in errors],
            "history": ["%s | %s | %s" % (h["ts"], h["account"] or "", h["message"]) for h in history],
            "recent": history[:30],
            "queue": queue_counts,
        }
        # Persist a real aggregate snapshot for diagnostics; it is never an input
        # to the numbers above.
        # Persist the same safe diagnostic shape exposed by the bridge; raw
        # per-account errors/history must not be copied into another table.
        safe_result = public_data(result)
        self.db.execute(
            "INSERT INTO cross_account_stats (computed_at,payload,status,created_at,updated_at) VALUES (?,?, 'REAL',?,?)",
            (now_iso(), json_dumps(safe_result), now_iso(), now_iso()))
        return result
