"""Real pre-schema backups and one-time legacy data migration."""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import tempfile
import time
import zipfile
from typing import Any, Dict, Optional

from ..util import redact
from .constants import (
    DELIVERY_UNKNOWN,
    KIND_ANNOUNCE,
    KIND_VERIFY,
    SCHEMA_VERSION,
)
from .ids import legacy_key, message_key, operation_key, public_hash
from .repository import DeliveryRepository
from .schema import DeliveryDB, now_iso


_DB_NAME = "shad.db"
_SENSITIVE_PARTS = ("password", "passwd", "private_key", "privatekey", "secret", "token", "auth", "session")


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _safe_name(name: str) -> bool:
    low = name.lower()
    if name.startswith(".") or name.endswith((".pyc", ".max", ".session")):
        return False
    if any(part in low for part in _SENSITIVE_PARTS):
        return False
    return True


def _sqlite_snapshot(db_path: str, destination: str) -> None:
    """Use SQLite's online backup API so WAL contents are included safely."""
    source = sqlite3.connect(db_path)
    try:
        target = sqlite3.connect(destination)
        try:
            source.backup(target)
        finally:
            target.close()
    finally:
        source.close()


def backup_data_dir(root: str, label: str = "pre_schema") -> Dict[str, Any]:
    """Create and verify a real zip backup of the non-sensitive data directory.

    Login sessions live in a separate home directory and are deliberately not
    read or copied.  The manifest contains hashes, not file contents or secrets.
    """
    root = os.path.abspath(root)
    os.makedirs(root, exist_ok=True)
    backup_dir = os.path.join(root, "backups")
    os.makedirs(backup_dir, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S", time.gmtime()) + "_%d" % (time.time_ns() % 1000000)
    path = os.path.join(backup_dir, "xart-%s-%s.zip" % (label, stamp))
    files = []
    for name in sorted(os.listdir(root)):
        full = os.path.join(root, name)
        if not os.path.isfile(full) or name == "backups" or name == _DB_NAME or not _safe_name(name):
            continue
        if name.startswith("shad.db-"):
            # The online snapshot below is the consistent DB representation.
            continue
        files.append((name, full))
    manifest = {"label": label, "created_at": now_iso(), "schema_version": SCHEMA_VERSION,
                "files": [], "note": "login sessions and secrets are excluded"}
    fd, db_snapshot = tempfile.mkstemp(prefix="xart-db-", suffix=".db")
    os.close(fd)
    try:
        db_path = os.path.join(root, _DB_NAME)
        if os.path.exists(db_path):
            _sqlite_snapshot(db_path, db_snapshot)
            files.append((_DB_NAME, db_snapshot))
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
            for name, full in files:
                digest = _sha256(full)
                z.write(full, name)
                manifest["files"].append({"name": name, "sha256": digest, "size": os.path.getsize(full)})
            z.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        with zipfile.ZipFile(path) as z:
            bad = z.testzip()
            if bad:
                raise RuntimeError("backup CRC verification failed: " + bad)
        with open(path, "rb") as f:
            os.fsync(f.fileno())
        return {"path": path, "files": len(manifest["files"]), "sha256": _sha256(path),
                "created_at": manifest["created_at"]}
    finally:
        try:
            os.remove(db_snapshot)
        except OSError:
            pass


def _jload(root: str, name: str, default: Any) -> Any:
    try:
        with open(os.path.join(root, name), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def _text(root: str, name: str, default: str = "") -> str:
    try:
        with open(os.path.join(root, name), encoding="utf-8") as f:
            value = f.read().strip()
            return value or default
    except Exception:
        return default


def _lines(root: str, name: str) -> list[str]:
    try:
        with open(os.path.join(root, name), encoding="utf-8") as f:
            return [x.strip() for x in f if x.strip()]
    except Exception:
        return []


def _migration_done(db: DeliveryDB) -> bool:
    row = db.get("migration_state", {"name": "legacy_v1"})
    return bool(row and row["status"] == "done")


def _migrate_legacy_impl(root: str, db: DeliveryDB) -> Dict[str, int]:
    """Import old files once, without inventing server receipts."""
    if _migration_done(db):
        return {"skipped": 1}
    repo = DeliveryRepository(db)
    counts = {"accounts": 0, "contacts": 0, "campaigns": 0, "operations": 0, "logs": 0}
    ts = now_iso()
    registry = _jload(root, "accounts.json", {})
    if isinstance(registry, dict):
        for account, values in registry.items():
            if not isinstance(values, dict):
                continue
            repo.ensure_account(account, guid=values.get("guid") or None,
                                name=values.get("name") or "", username=values.get("username") or "",
                                phone_mask=values.get("phone_mask") or "", status="saved")
            counts["accounts"] += 1

    # Cached contacts are useful matching evidence, but are not marked as
    # conversation-reviewed merely because they were cached.
    for name in sorted(os.listdir(root)):
        m = re.fullmatch(r"contacts_(.+)\.json", name)
        if not m:
            continue
        account = m.group(1)
        repo.ensure_account(account, status="saved")
        data = _jload(root, name, {})
        users = data.get("users", []) if isinstance(data, dict) else []
        for user in users:
            if not isinstance(user, dict):
                continue
            guid = user.get("guid") or user.get("user_guid")
            if not guid:
                continue
            repo.ensure_contact(account, user)
            counts["contacts"] += 1

    current = {
        KIND_ANNOUNCE: _text(root, "message.txt"),
        KIND_VERIFY: _text(root, "verify_template.txt"),
    }
    metadata = _jload(root, "campaigns.json", {})
    if not isinstance(metadata, dict):
        metadata = {}
    sent_pattern = re.compile(r"^(sent|ver)_(.*)_([0-9a-f]{8})\.txt$")
    for name in sorted(os.listdir(root)):
        match = sent_pattern.fullmatch(name)
        if not match:
            continue
        prefix, account, short_hash = match.groups()
        kind = KIND_ANNOUNCE if prefix == "sent" else KIND_VERIFY
        text = current.get(kind, "")
        if text and public_hash(text) == short_hash:
            campaign_key = message_key(text)
            message_hash = campaign_key
        else:
            # The old file does not contain the full text, so its identity is
            # explicitly marked legacy rather than guessed to be current.
            # The short legacy hash is not unique across kinds/accounts and the
            # old file does not contain full text.  Never merge those unknown
            # campaigns into one receipt/history identity.
            campaign_key = legacy_key("%s:%s:%s" % (kind, account, short_hash))
            message_hash = campaign_key
        meta = metadata.get(short_hash, {}) if isinstance(metadata, dict) else {}
        preview = meta.get("preview", "") if isinstance(meta, dict) else ""
        repo.ensure_account(account, status="saved")
        campaign_id = repo.ensure_campaign(campaign_key, short_hash, kind, message_hash, preview)
        repo.link_campaign_account(campaign_id, account)
        job_id = repo.ensure_job(account, campaign_key, kind, message_hash)
        for guid in _lines(root, name):
            repo.db.execute(
                """INSERT INTO contacts (account,guid,status,created_at,updated_at)
                VALUES (?,?, 'active',?,?)
                ON CONFLICT(account,guid) DO NOTHING""",
                (account, guid, ts, ts))
            op_id = operation_key(account, guid, campaign_key, kind)
            repo.db.execute(
                """INSERT INTO delivery_states
                (account,contact_guid,campaign_hash,kind,state,evidence,request_id,attempt_count,eligible,status,created_at,updated_at)
                VALUES (?,?,?,?,?,?,?,0,0,'ACTIVE',?,?)
                ON CONFLICT(account,contact_guid,campaign_hash,kind) DO NOTHING""",
                (account, guid, campaign_key, kind, DELIVERY_UNKNOWN,
                 "legacy sent-list entry; no server receipt available", op_id, ts, ts))
            repo.db.execute(
                """INSERT INTO processing_queue
                (job_id,account,contact_guid,campaign_hash,kind,status,payload,eligible,created_at,updated_at)
                VALUES (?,?,?,?,?,'HOLD_UNKNOWN',?,0,?,?)
                ON CONFLICT(account,contact_guid,campaign_hash,kind) DO NOTHING""",
                (job_id, account, guid, campaign_key, kind,
                 json.dumps({"text": "", "legacy": True}, ensure_ascii=False), ts, ts))
            counts["operations"] += 1
        counts["campaigns"] += 1

    # Old ops are activity/error evidence only.  They are not converted into
    # delivery states or fake OK/FAIL dashboard counters.
    for line in _lines(root, "ops.jsonl"):
        try:
            rec = json.loads(line)
        except Exception:
            continue
        account = str(rec.get("acc") or "")
        ok = bool(rec.get("ok"))
        repo.activity(account, "INFO" if ok else "WARN", "legacy",
                      "legacy operation kind=%s ok=%s" % (rec.get("kind") or "", ok))
        counts["logs"] += 1
        if not ok:
            repo.error(account, "LEGACY_ERROR", redact(rec.get("err") or "", 500),
                       kind=rec.get("kind"))
    for line in _lines(root, "history.txt"):
        repo.activity("", "INFO", "legacy", redact(line, 1000))
        counts["logs"] += 1

    # Known exclusions become recipient preferences.  The original exclude.txt
    # remains as a configuration backup and is still checked during planning.
    for value in _lines(root, "exclude.txt"):
        low = value.lower()
        for row in repo.db.query("SELECT account,guid,username,phone FROM contacts"):
            if low in (str(row["guid"]).lower(), str(row["username"] or "").lower(), str(row["phone"] or "").lower()):
                repo.set_preference(row["account"], row["guid"], consent="denied", opted_out=True,
                                    scope="legacy-exclude")
    db.execute(
        """INSERT INTO migration_state (name,status,payload,created_at,updated_at)
        VALUES ('legacy_v1','done',?,?,?)
        ON CONFLICT(name) DO UPDATE SET status='done',payload=excluded.payload,updated_at=excluded.updated_at""",
        (json.dumps(counts, ensure_ascii=False), ts, ts))
    return counts


def migrate_legacy(root: str, db: DeliveryDB) -> Dict[str, int]:
    """Run the legacy import atomically; a failed import never looks complete."""
    if _migration_done(db):
        return {"skipped": 1}
    with db.transaction():
        return _migrate_legacy_impl(root, db)


def _schema_needs_backup(db_path: str) -> bool:
    """Return true when opening/migrating this DB could change its schema/data."""
    if not os.path.exists(db_path) or os.path.getsize(db_path) == 0:
        return True
    try:
        probe = sqlite3.connect(db_path)
        try:
            tables = {r[0] for r in probe.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            required = {"schema_version", "migration_state", "delivery_verifications", "rate_limit_recoveries",
                        "message_attempts"}
            if not required.issubset(tables):
                return True
            version = probe.execute("SELECT MAX(version) FROM schema_version").fetchone()[0]
            if version is None or int(version) < SCHEMA_VERSION:
                return True
            attempt_columns = {r[1] for r in probe.execute("PRAGMA table_info(message_attempts)")}
            if not {"request_started_at", "request_sent_at", "response_received_at",
                    "server_accepted_at", "receipt_received_at", "transport_attempts"}.issubset(attempt_columns):
                return True
            marker = probe.execute(
                "SELECT status FROM migration_state WHERE name='legacy_v1'").fetchone()
            if not marker or marker[0] != "done":
                return True
            columns = {r[1]: r for r in probe.execute("PRAGMA table_info(rate_limit_events)")}
            if not {"contact_guid", "kind"}.issubset(columns):
                return True
            temporary = columns.get("temporary")
            if temporary is None or int(temporary[3]):
                return True
            # Crash recovery is also a durable state transition.  Back up before
            # marking INFLIGHT/PENDING work UNKNOWN or interrupting a job.
            if probe.execute("SELECT 1 FROM processing_queue WHERE status='INFLIGHT' LIMIT 1").fetchone():
                return True
            if probe.execute("SELECT 1 FROM message_attempts WHERE status IN ('PENDING','SENT') LIMIT 1").fetchone():
                return True
            if probe.execute("SELECT 1 FROM message_jobs WHERE status IN ('RUNNING','STOPPING') LIMIT 1").fetchone():
                return True
            return False
        finally:
            probe.close()
    except Exception:
        # If the existing file cannot be inspected, do not risk migration;
        # make a backup attempt and let the explicit error remain visible.
        return True


def open_engine_db(root: str) -> tuple[DeliveryDB, Optional[Dict[str, Any]], Dict[str, int]]:
    """Back up before schema/data migration, then open and recover."""
    root = os.path.abspath(root)
    db_path = os.path.join(root, _DB_NAME)
    needs_backup = _schema_needs_backup(db_path)
    backup = backup_data_dir(root, "pre_schema") if needs_backup else None
    db = DeliveryDB(db_path)
    counts = migrate_legacy(root, db)
    repo = DeliveryRepository(db)
    recovered = repo.recover_interrupted()
    return db, backup, {**counts, **recovered}
