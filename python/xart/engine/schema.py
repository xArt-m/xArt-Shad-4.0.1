"""SQLite schema and a small, thread-safe transaction wrapper.

The database is deliberately the only authoritative store for delivery state.
Legacy JSON/text files are inputs to the one-time migration, not a second
live delivery system.
"""
from __future__ import annotations

import os
import sqlite3
import threading
import time
from contextlib import contextmanager
from typing import Any, Dict, Iterable, List, Optional

from .constants import SCHEMA_VERSION


def now_iso() -> str:
    """UTC timestamp shared by created_at/updated_at columns."""
    return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime())


_SCHEMA = r"""
CREATE TABLE IF NOT EXISTS schema_version (
    version INTEGER PRIMARY KEY,
    upgraded_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS migration_state (
    name TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    payload TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS accounts (
    account TEXT PRIMARY KEY,
    guid TEXT UNIQUE,
    name TEXT,
    username TEXT,
    phone_mask TEXT,
    status TEXT NOT NULL DEFAULT 'saved',
    last_connected_at TEXT,
    last_error TEXT,
    rate_limited_until INTEGER,
    rate_limit_reason TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_accounts_status ON accounts(status);

CREATE TABLE IF NOT EXISTS contacts (
    contact_id INTEGER PRIMARY KEY AUTOINCREMENT,
    account TEXT NOT NULL,
    guid TEXT NOT NULL,
    first_name TEXT,
    last_name TEXT,
    username TEXT,
    phone TEXT,
    verified INTEGER NOT NULL DEFAULT 0,
    deleted INTEGER NOT NULL DEFAULT 0,
    last_online INTEGER NOT NULL DEFAULT 0,
    avatar_hash TEXT,
    status TEXT NOT NULL DEFAULT 'active',
    reviewed_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(account, guid)
);
CREATE INDEX IF NOT EXISTS idx_contacts_account ON contacts(account);
CREATE INDEX IF NOT EXISTS idx_contacts_phone ON contacts(account, phone);
CREATE INDEX IF NOT EXISTS idx_contacts_guid ON contacts(account, guid);

CREATE TABLE IF NOT EXISTS conversations (
    conv_id INTEGER PRIMARY KEY AUTOINCREMENT,
    account TEXT NOT NULL,
    peer_guid TEXT NOT NULL,
    conversation_id TEXT NOT NULL,
    kind TEXT,
    last_message_id TEXT,
    status TEXT NOT NULL DEFAULT 'active',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(account, conversation_id)
);
CREATE INDEX IF NOT EXISTS idx_conversations_peer ON conversations(account, peer_guid);

CREATE TABLE IF NOT EXISTS conversation_messages (
    message_row_id INTEGER PRIMARY KEY AUTOINCREMENT,
    account TEXT NOT NULL,
    conversation_id TEXT NOT NULL,
    peer_guid TEXT NOT NULL,
    message_id TEXT NOT NULL,
    sender_guid TEXT,
    request_id TEXT,
    text_hash TEXT NOT NULL,
    message_status TEXT,
    status TEXT NOT NULL DEFAULT 'ACTIVE',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(account, conversation_id, message_id)
);
CREATE INDEX IF NOT EXISTS idx_conv_messages_peer ON conversation_messages(account, peer_guid, message_id);
CREATE INDEX IF NOT EXISTS idx_conv_messages_request ON conversation_messages(account, request_id);

CREATE TABLE IF NOT EXISTS campaigns (
    campaign_id INTEGER PRIMARY KEY AUTOINCREMENT,
    hash TEXT NOT NULL,
    campaign_key TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL,
    preview TEXT,
    message_hash TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(hash, kind, message_hash)
);
CREATE INDEX IF NOT EXISTS idx_campaigns_hash ON campaigns(hash);
CREATE INDEX IF NOT EXISTS idx_campaigns_status ON campaigns(status);

CREATE TABLE IF NOT EXISTS campaign_accounts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    campaign_id INTEGER NOT NULL REFERENCES campaigns(campaign_id) ON DELETE CASCADE,
    account TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(campaign_id, account)
);
CREATE INDEX IF NOT EXISTS idx_campaign_accounts_account ON campaign_accounts(account);

CREATE TABLE IF NOT EXISTS message_jobs (
    job_id INTEGER PRIMARY KEY AUTOINCREMENT,
    account TEXT NOT NULL,
    campaign_hash TEXT NOT NULL,
    kind TEXT NOT NULL,
    message_text_hash TEXT,
    status TEXT NOT NULL DEFAULT 'PENDING',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT,
    total INTEGER NOT NULL DEFAULT 0,
    processed INTEGER NOT NULL DEFAULT 0,
    ok INTEGER NOT NULL DEFAULT 0,
    fail INTEGER NOT NULL DEFAULT 0,
    unknown INTEGER NOT NULL DEFAULT 0,
    rate_limited INTEGER NOT NULL DEFAULT 0,
    checkpoint_at TEXT,
    resume_token TEXT,
    reason TEXT,
    last_error TEXT,
    UNIQUE(account, campaign_hash, kind)
);
CREATE INDEX IF NOT EXISTS idx_jobs_status ON message_jobs(status);
CREATE INDEX IF NOT EXISTS idx_jobs_account ON message_jobs(account);

CREATE TABLE IF NOT EXISTS message_attempts (
    attempt_id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER REFERENCES message_jobs(job_id) ON DELETE CASCADE,
    account TEXT NOT NULL,
    contact_guid TEXT NOT NULL,
    campaign_hash TEXT NOT NULL,
    kind TEXT NOT NULL,
    attempt_no INTEGER NOT NULL DEFAULT 1,
    request_id TEXT,
    result TEXT NOT NULL,
    error_code TEXT,
    error_text TEXT,
    server_msg_id TEXT,
    server_conv_id TEXT,
    evidence TEXT,
    status TEXT NOT NULL DEFAULT 'RECORDED',
    -- Network timeline.  These fields make the acceptance/recovery audit
    -- possible after a crash; they are never inferred from message text.
    request_started_at TEXT,
    request_sent_at TEXT,
    response_received_at TEXT,
    server_accepted_at TEXT,
    receipt_received_at TEXT,
    transport_attempts INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(job_id, contact_guid, kind, attempt_no)
);
CREATE INDEX IF NOT EXISTS idx_attempts_key ON message_attempts(account, contact_guid, campaign_hash, kind);
CREATE INDEX IF NOT EXISTS idx_attempts_result ON message_attempts(result);

CREATE TABLE IF NOT EXISTS delivery_states (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account TEXT NOT NULL,
    contact_guid TEXT NOT NULL,
    campaign_hash TEXT NOT NULL,
    kind TEXT NOT NULL,
    state TEXT NOT NULL,
    evidence TEXT,
    request_id TEXT,
    message_id TEXT,
    conversation_id TEXT,
    attempt_count INTEGER NOT NULL DEFAULT 0,
    eligible INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'ACTIVE',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(account, contact_guid, campaign_hash, kind)
);
CREATE INDEX IF NOT EXISTS idx_dstate_state ON delivery_states(state);
CREATE INDEX IF NOT EXISTS idx_dstate_account ON delivery_states(account);
CREATE INDEX IF NOT EXISTS idx_dstate_campaign ON delivery_states(account, campaign_hash, kind);

CREATE TABLE IF NOT EXISTS delivery_receipts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account TEXT NOT NULL,
    contact_guid TEXT NOT NULL,
    campaign_hash TEXT NOT NULL,
    kind TEXT NOT NULL,
    message_id TEXT,
    conversation_id TEXT,
    request_id TEXT,
    server_status TEXT,
    received_at TEXT,
    evidence TEXT,
    status TEXT NOT NULL DEFAULT 'RECORDED',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(account, contact_guid, campaign_hash, kind, message_id)
);
CREATE INDEX IF NOT EXISTS idx_receipts_operation ON delivery_receipts(account, contact_guid, campaign_hash, kind);

-- Explicit verification evidence is separate from network attempts.  A
-- verification can change an UNKNOWN verdict without creating a fake send.
CREATE TABLE IF NOT EXISTS delivery_verifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    attempt_id INTEGER REFERENCES message_attempts(attempt_id) ON DELETE SET NULL,
    account TEXT NOT NULL,
    contact_guid TEXT NOT NULL,
    campaign_hash TEXT NOT NULL,
    kind TEXT NOT NULL,
    request_id TEXT,
    message_id TEXT,
    conversation_id TEXT,
    state TEXT NOT NULL,
    evidence TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'RECORDED',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_verifications_operation ON delivery_verifications(account, contact_guid, campaign_hash, kind);

CREATE TABLE IF NOT EXISTS rate_limit_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account TEXT NOT NULL,
    scope TEXT NOT NULL,
    campaign_hash TEXT,
    contact_guid TEXT,
    kind TEXT,
    error_code TEXT,
    error_text TEXT,
    detected_at TEXT NOT NULL,
    lift_at INTEGER,
    -- NULL means the server did not say whether the limit is temporary.
    temporary INTEGER,
    status TEXT NOT NULL DEFAULT 'ACTIVE',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_rl_account ON rate_limit_events(account, detected_at);
CREATE INDEX IF NOT EXISTS idx_rl_scope ON rate_limit_events(account, scope, status);

-- A recovery row is created only by an explicit user evidence action.  It is
-- consumed by the next claim, so an old recovery can never authorize an
-- automatic retry after a later rate-limit event.
CREATE TABLE IF NOT EXISTS rate_limit_recoveries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account TEXT NOT NULL,
    contact_guid TEXT NOT NULL,
    campaign_hash TEXT NOT NULL,
    kind TEXT NOT NULL,
    evidence TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'VALID',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(account, contact_guid, campaign_hash, kind)
);
CREATE INDEX IF NOT EXISTS idx_rate_recoveries_operation ON rate_limit_recoveries(account, contact_guid, campaign_hash, kind);

CREATE TABLE IF NOT EXISTS cross_account_stats (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    computed_at TEXT NOT NULL,
    payload TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'REAL',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS processing_queue (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER REFERENCES message_jobs(job_id) ON DELETE CASCADE,
    account TEXT NOT NULL,
    contact_guid TEXT NOT NULL,
    campaign_hash TEXT NOT NULL,
    kind TEXT NOT NULL,
    priority INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'QUEUED',
    locked_by TEXT,
    locked_at TEXT,
    payload TEXT NOT NULL,
    eligible INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(account, contact_guid, campaign_hash, kind)
);
CREATE INDEX IF NOT EXISTS idx_queue_status ON processing_queue(status, account);
CREATE INDEX IF NOT EXISTS idx_queue_job ON processing_queue(job_id, status);

CREATE TABLE IF NOT EXISTS campaign_checkpoints (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL REFERENCES message_jobs(job_id) ON DELETE CASCADE,
    account TEXT NOT NULL,
    checkpoint_at TEXT NOT NULL,
    state_json TEXT,
    status TEXT NOT NULL DEFAULT 'VALID',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(job_id, account, checkpoint_at)
);
CREATE INDEX IF NOT EXISTS idx_checkpoints_job ON campaign_checkpoints(job_id, account);

CREATE TABLE IF NOT EXISTS activity_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    level TEXT NOT NULL,
    module TEXT,
    message TEXT NOT NULL,
    account TEXT,
    status TEXT NOT NULL DEFAULT 'RECORDED',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_logs_ts ON activity_logs(ts);
CREATE INDEX IF NOT EXISTS idx_logs_account ON activity_logs(account, ts);

CREATE TABLE IF NOT EXISTS recipient_preferences (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account TEXT NOT NULL,
    contact_guid TEXT NOT NULL,
    consent TEXT NOT NULL DEFAULT 'unknown',
    opted_out INTEGER NOT NULL DEFAULT 0,
    scope TEXT,
    status TEXT NOT NULL DEFAULT 'ACTIVE',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(account, contact_guid)
);
CREATE INDEX IF NOT EXISTS idx_preferences_account ON recipient_preferences(account);

-- Error evidence is deliberately separate from delivery_states.  Inserting an
-- error row must never, by itself, change a send result.
CREATE TABLE IF NOT EXISTS error_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    account TEXT,
    campaign_hash TEXT,
    contact_guid TEXT,
    kind TEXT,
    code TEXT,
    message TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'RECORDED',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_errors_account ON error_logs(account, ts);
"""


class DeliveryDB:
    """A serialized SQLite connection safe for the bridge's worker threads."""

    def __init__(self, path: str):
        self._path = path
        self._lock = threading.RLock()
        self._local = threading.local()
        parent = os.path.dirname(os.path.abspath(path))
        os.makedirs(parent or ".", exist_ok=True)
        # Autocommit mode makes standalone statements durable immediately;
        # multi-statement operations use an explicit BEGIN IMMEDIATE transaction.
        self._conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.execute("PRAGMA journal_mode = WAL")
        self._conn.execute("PRAGMA synchronous = FULL")
        self._conn.execute("PRAGMA busy_timeout = 5000")
        self._ensure_schema()

    @property
    def path(self) -> str:
        return self._path

    def _ensure_schema(self) -> None:
        with self._lock:
            self._conn.executescript(_SCHEMA)
            self._migrate_rate_limit_temporary()
            self._migrate_rate_limit_columns()
            self._migrate_attempt_timeline()
            row = self._conn.execute(
                "SELECT version FROM schema_version ORDER BY version DESC LIMIT 1"
            ).fetchone()
            if row is None:
                self._conn.execute(
                    "INSERT INTO schema_version(version, upgraded_at) VALUES (?, ?)",
                    (SCHEMA_VERSION, now_iso()),
                )
            elif int(row["version"]) < SCHEMA_VERSION:
                # Baseline v1 has no destructive alteration.  Future migrations
                # must be added explicitly and tested; never silently downgrade.
                self._conn.execute(
                    "INSERT INTO schema_version(version, upgraded_at) VALUES (?, ?)",
                    (SCHEMA_VERSION, now_iso()),
                )

    def _migrate_rate_limit_temporary(self) -> None:
        """Allow an explicit unknown temporary/permanent value in v1 databases.

        SQLite cannot drop NOT NULL with ALTER COLUMN.  Rebuild only this small
        table when an older database was created with the v1 constraint.  The
        rebuild is transactional and preserves all existing events.
        """
        columns = self._conn.execute("PRAGMA table_info(rate_limit_events)").fetchall()
        temporary = next((c for c in columns if c["name"] == "temporary"), None)
        if temporary is None or not int(temporary["notnull"]):
            return
        with self.transaction():
            self._conn.execute(
                """CREATE TABLE rate_limit_events_v2 (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                account TEXT NOT NULL,
                scope TEXT NOT NULL,
                campaign_hash TEXT,
                error_code TEXT,
                error_text TEXT,
                detected_at TEXT NOT NULL,
                lift_at INTEGER,
                temporary INTEGER,
                status TEXT NOT NULL DEFAULT 'ACTIVE',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
                )"""
            )
            self._conn.execute(
                """INSERT INTO rate_limit_events_v2
                (id,account,scope,campaign_hash,error_code,error_text,detected_at,lift_at,temporary,status,created_at,updated_at)
                SELECT id,account,scope,campaign_hash,error_code,error_text,detected_at,lift_at,temporary,status,created_at,updated_at
                FROM rate_limit_events"""
            )
            self._conn.execute("DROP TABLE rate_limit_events")
            self._conn.execute("ALTER TABLE rate_limit_events_v2 RENAME TO rate_limit_events")
            self._conn.execute(
                "CREATE INDEX idx_rl_account ON rate_limit_events(account, detected_at)")
            self._conn.execute(
                "CREATE INDEX idx_rl_scope ON rate_limit_events(account, scope, status)")

    def _migrate_rate_limit_columns(self) -> None:
        """Add operation-scope identity columns without destructive migration."""
        columns = {c["name"] for c in self._conn.execute("PRAGMA table_info(rate_limit_events)")}
        missing = [name for name in ("contact_guid", "kind") if name not in columns]
        if not missing:
            return
        with self.transaction():
            for name in missing:
                self._conn.execute("ALTER TABLE rate_limit_events ADD COLUMN %s TEXT" % name)

    def _migrate_attempt_timeline(self) -> None:
        """Add durable network timestamps without discarding v1-v4 attempts."""
        columns = {c["name"] for c in self._conn.execute("PRAGMA table_info(message_attempts)")}
        definitions = {
            "request_started_at": "TEXT",
            "request_sent_at": "TEXT",
            "response_received_at": "TEXT",
            "server_accepted_at": "TEXT",
            "receipt_received_at": "TEXT",
            "transport_attempts": "INTEGER NOT NULL DEFAULT 0",
        }
        missing = [name for name in definitions if name not in columns]
        if not missing:
            return
        with self.transaction():
            for name in missing:
                # Names are fixed above, never taken from an input value.
                self._conn.execute("ALTER TABLE message_attempts ADD COLUMN %s %s" % (name, definitions[name]))

    def execute(self, sql: str, params: Iterable[Any] = ()) -> sqlite3.Cursor:
        with self._lock:
            return self._conn.execute(sql, tuple(params))

    def executemany(self, sql: str, seq: Iterable[Iterable[Any]]) -> None:
        with self._lock:
            self._conn.executemany(sql, [tuple(s) for s in seq])

    def commit(self) -> None:
        # With isolation_level=None there is nothing to commit outside a
        # transaction.  Keep this method for callers that use the old wrapper.
        with self._lock:
            if getattr(self._local, "in_tx", False):
                self._conn.commit()

    @contextmanager
    def transaction(self):
        """BEGIN IMMEDIATE + commit/rollback, serialized across threads."""
        with self._lock:
            depth = getattr(self._local, "tx_depth", 0)
            if depth:
                # Nested scopes use a savepoint rather than committing an outer
                # transaction accidentally.
                name = "xart_sp_%d" % depth
                self._conn.execute("SAVEPOINT " + name)
                self._local.tx_depth = depth + 1
                try:
                    yield self
                except BaseException:
                    self._conn.execute("ROLLBACK TO " + name)
                    self._conn.execute("RELEASE " + name)
                    raise
                else:
                    self._conn.execute("RELEASE " + name)
                finally:
                    self._local.tx_depth = depth
                return
            self._conn.execute("BEGIN IMMEDIATE")
            self._local.tx_depth = 1
            self._local.in_tx = True
            try:
                yield self
            except BaseException:
                self._conn.rollback()
                raise
            else:
                self._conn.commit()
            finally:
                self._local.tx_depth = 0
                self._local.in_tx = False

    def query(self, sql: str, params: Iterable[Any] = ()) -> List[sqlite3.Row]:
        with self._lock:
            return self._conn.execute(sql, tuple(params)).fetchall()

    def query_one(self, sql: str, params: Iterable[Any] = ()) -> Optional[sqlite3.Row]:
        with self._lock:
            return self._conn.execute(sql, tuple(params)).fetchone()

    def restore_from(self, snapshot_path: str) -> None:
        """Restore a consistent SQLite snapshot through the online backup API."""
        with self._lock:
            if getattr(self._local, "in_tx", False):
                raise RuntimeError("cannot restore inside a transaction")
            source = sqlite3.connect(snapshot_path)
            try:
                source.backup(self._conn)
            finally:
                source.close()
            self._ensure_schema()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def upsert(self, table: str, conflict_cols: List[str], values: Dict[str, Any],
               update_cols: Optional[List[str]] = None) -> None:
        """Insert/update using a real UNIQUE constraint; never a read-then-write race."""
        cols = list(values)
        if not cols:
            raise ValueError("upsert requires values")
        names = ", ".join(cols)
        marks = ", ".join("?" for _ in cols)
        updates = update_cols if update_cols is not None else [c for c in cols if c not in conflict_cols]
        if updates:
            action = "DO UPDATE SET " + ", ".join("%s=excluded.%s" % (c, c) for c in updates)
        else:
            action = "DO NOTHING"
        sql = "INSERT INTO %s (%s) VALUES (%s) ON CONFLICT(%s) %s" % (
            table, names, marks, ", ".join(conflict_cols), action)
        with self._lock:
            self._conn.execute(sql, tuple(values[c] for c in cols))

    def get(self, table: str, where: Dict[str, Any]):
        if not where:
            return None
        clause = " AND ".join("%s=?" % k for k in where)
        return self.query_one("SELECT * FROM %s WHERE %s" % (table, clause), tuple(where.values()))

    def count(self, table: str, where: Optional[Dict[str, Any]] = None) -> int:
        clause = ""
        params: tuple = ()
        if where:
            clause = " WHERE " + " AND ".join("%s=?" % k for k in where)
            params = tuple(where.values())
        row = self.query_one("SELECT COUNT(*) AS n FROM %s%s" % (table, clause), params)
        return int(row["n"]) if row else 0

    @staticmethod
    def dict(row) -> Dict[str, Any]:
        return dict(row) if row is not None else {}
