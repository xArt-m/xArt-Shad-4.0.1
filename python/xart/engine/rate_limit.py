"""Persistent rate-limit policy with explicit scopes and recovery evidence."""
from __future__ import annotations

import time
from typing import Any, Optional

from ..util import redact_public_text
from .constants import (
    DELIVERY_RATE_LIMITED,
    SCOPE_ACCOUNT,
    SCOPE_OPERATION,
    SCOPE_SERVICE,
)
from .schema import now_iso


class RateLimitManager:
    def __init__(self, repository):
        self.repo = repository
        self.db = repository.db

    @staticmethod
    def _scope(error: Optional[BaseException], verdict: Any = None) -> str:
        explicit = getattr(error, "rate_limit_scope", None) if error is not None else None
        if explicit in (SCOPE_ACCOUNT, SCOPE_OPERATION, SCOPE_SERVICE):
            return explicit
        text = ""
        if error is not None:
            text = "%s %s" % (type(error).__name__, getattr(error, "dev_message", "") or str(error))
        low = text.lower()
        if any(x in low for x in ("service", "global", "all accounts", "server wide", "dcs")):
            return SCOPE_SERVICE
        # Do not infer operation scope merely because the method is
        # sendMessage.  Operation scope requires an explicit server/test
        # attribute or response field; otherwise account scope is conservative
        # and avoids silently widening the affected operation set.
        return SCOPE_ACCOUNT

    @staticmethod
    def _temporary(error: Optional[BaseException], verdict: Any) -> Optional[bool]:
        text = ""
        if error is not None:
            text = "%s %s" % (type(error).__name__, getattr(error, "dev_message", "") or str(error))
        low = text.lower()
        if any(x in low for x in ("permanent", "permanently", "banned", "permanent ban")):
            return False
        if any(x in low for x in ("temporary", "temporarily", "floodwait", "retry after", "wait ")):
            return True
        if getattr(verdict, "lift_at", None) is not None:
            return True
        return None  # unknown: do not claim temporary or permanent

    def record(self, account: str, campaign_hash: Optional[str], verdict: Any,
               error: Optional[BaseException] = None, scope: Optional[str] = None,
               contact_guid: Optional[str] = None, kind: Optional[str] = None) -> dict:
        """Record the actual response; this method never changes a delivery verdict."""
        if scope is None:
            scope = self._scope(error, verdict)
        if scope not in (SCOPE_ACCOUNT, SCOPE_OPERATION, SCOPE_SERVICE):
            scope = SCOPE_ACCOUNT
        event_account = "*" if scope == SCOPE_SERVICE else account
        ts = now_iso()
        lift_at = getattr(verdict, "lift_at", None)
        temporary = self._temporary(error, verdict)
        code = getattr(verdict, "error_code", None) or (type(error).__name__ if error else "RATE_LIMITED")
        code = redact_public_text(code, mask_phone=False, mask_tokens=True)[:200]
        text = redact_public_text(
            getattr(verdict, "error_text", "") or (str(error) if error else ""),
            mask_phone=True, mask_tokens=True)[:500]
        cursor = self.db.execute(
            """INSERT INTO rate_limit_events
            (account,scope,campaign_hash,contact_guid,kind,error_code,error_text,detected_at,
             lift_at,temporary,status,created_at,updated_at)
            VALUES (?,?,?,?,?,?,?,?,?,?, 'ACTIVE',?,?)""",
            (event_account, scope, campaign_hash, contact_guid, kind, str(code), text, ts,
             lift_at, temporary, ts, ts))
        if scope in (SCOPE_ACCOUNT, SCOPE_SERVICE):
            targets = [r["account"] for r in self.db.query("SELECT account FROM accounts")] if scope == SCOPE_SERVICE else [account]
            for target in targets:
                self.repo.ensure_account(target, status="limited", rate_limited_until=lift_at,
                                         rate_limit_reason=text)
        self.repo.activity(account, "WARN", "rate_limit",
                           "scope=%s campaign=%s contact=%s code=%s lift_at=%s" %
                           (scope, campaign_hash or "", contact_guid or "", code, lift_at))
        return {"id": int(cursor.lastrowid), "scope": scope, "account": event_account,
                "campaign_hash": campaign_hash, "contact_guid": contact_guid, "kind": kind}

    def _sync_account_status(self, account: str) -> None:
        """Clear an account badge only when no active account/service limit remains."""
        now = int(time.time())
        active = self.db.query_one(
            """SELECT * FROM rate_limit_events
            WHERE status='ACTIVE' AND (lift_at IS NULL OR lift_at>?)
              AND (account=? OR (scope='service' AND account='*'))
              AND scope IN ('account','service')
            ORDER BY detected_at DESC LIMIT 1""", (now, account))
        if active:
            self.repo.ensure_account(account, status="limited", rate_limited_until=active["lift_at"],
                                     rate_limit_reason=active["error_text"] or "")
        else:
            current = self.db.get("accounts", {"account": account})
            # Expiry clears only the rate-limit badge.  It must not turn a
            # connected or errored account into a generic saved account.
            status = current["status"] if current and current["status"] != "limited" else "saved"
            self.repo.ensure_account(account, status=status, rate_limited_until=None,
                                     rate_limit_reason="")

    def refresh_due(self) -> int:
        """Resolve only events whose server-supplied lift_at has actually passed.

        This changes the event badge, not the operation verdict.  A rate-limited
        operation still needs an explicit recovery row before it can be claimed.
        """
        now = int(time.time())
        rows = self.db.query(
            "SELECT * FROM rate_limit_events WHERE status='ACTIVE' AND lift_at IS NOT NULL AND lift_at<=?",
            (now,))
        ts = now_iso()
        affected = set()
        for row in rows:
            self.db.execute("UPDATE rate_limit_events SET status='EXPIRED',updated_at=? WHERE id=?", (ts, row["id"]))
            if row["scope"] == SCOPE_SERVICE:
                affected.update(r["account"] for r in self.db.query("SELECT account FROM accounts"))
            elif row["account"] != "*":
                affected.add(row["account"])
            self.repo.activity(row["account"], "INFO", "rate_limit",
                               "official lift time reached; event=%s; operation still needs explicit recovery" % row["id"])
        for account in affected:
            self._sync_account_status(account)
        return len(rows)

    def resolve(self, account: str, evidence: str, scope: Optional[str] = None,
                campaign_hash: Optional[str] = None, contact_guid: Optional[str] = None,
                kind: Optional[str] = None) -> int:
        """Resolve events only with explicit evidence and create single-use recoveries.

        No send is started here.  The next job_prepare/job_start is required, and
        claim_next consumes each recovery row exactly once.  Expired events can
        be recovered, but an older event can never authorize a newer operation.
        Operation-scoped recovery can be restricted to one exact operation.
        """
        evidence = redact_public_text(
            (evidence or "").strip(), mask_phone=True, mask_tokens=True)[:500]
        if not evidence or not evidence.replace("*", "").strip():
            raise ValueError("official rate-limit recovery evidence is required")
        # Keep the original bridge call compatible: an omitted scope is the
        # conservative account scope, never an implicit service-wide recovery.
        if scope is None:
            scope = SCOPE_ACCOUNT
        if scope not in (SCOPE_ACCOUNT, SCOPE_OPERATION, SCOPE_SERVICE):
            raise ValueError("invalid rate-limit recovery scope")
        operation_values = (campaign_hash, contact_guid, kind)
        exact_operation = all(value is not None for value in operation_values)
        if any(value is not None for value in operation_values) and not exact_operation:
            raise ValueError("campaign_hash, contact_guid and kind must be supplied together")
        if scope == SCOPE_OPERATION and not exact_operation:
            raise ValueError("operation recovery requires campaign, contact and kind")
        ts = now_iso()
        if scope == SCOPE_SERVICE:
            clause = "status IN ('ACTIVE','EXPIRED') AND scope='service' AND account='*'"
            params: list[Any] = []
        else:
            clause = "status IN ('ACTIVE','EXPIRED') AND scope=? AND account=?"
            params = [scope, account]
        # A previously resolved event may be used only for an exact operation
        # recovery (for example after a badge was cleared by another action).
        # It can never become a new broad account/service authorization.
        if exact_operation:
            clause = clause.replace("status IN ('ACTIVE','EXPIRED')",
                                    "status IN ('ACTIVE','EXPIRED','RESOLVED')")
        if scope == SCOPE_OPERATION:
            clause += " AND campaign_hash=? AND contact_guid=? AND kind=?"
            params.extend((campaign_hash, contact_guid, kind))
        rows = self.db.query("SELECT * FROM rate_limit_events WHERE " + clause + " ORDER BY id", tuple(params))
        candidate_ids = {int(row["id"]) for row in rows}
        with self.db.transaction():
            state_sql = "SELECT * FROM delivery_states WHERE account=? AND state=?"
            state_params: list[Any] = [account, DELIVERY_RATE_LIMITED]
            if exact_operation:
                state_sql += " AND campaign_hash=? AND contact_guid=? AND kind=?"
                state_params.extend(operation_values)
            states = self.db.query(state_sql, tuple(state_params))
            for state in states:
                # Find the latest applicable event for this exact operation,
                # regardless of its current status.  Only that event may be
                # recovered by this explicit action.
                latest = self.db.query_one(
                    """SELECT * FROM rate_limit_events
                    WHERE (account=? OR (scope='service' AND account='*'))
                      AND (scope IN ('account','service')
                           OR (scope='operation' AND campaign_hash=?
                               AND (contact_guid IS NULL OR contact_guid=?)
                               AND (kind IS NULL OR kind=?)))
                    ORDER BY id DESC LIMIT 1""",
                    (account, state["campaign_hash"], state["contact_guid"], state["kind"]))
                if not latest or int(latest["id"]) not in candidate_ids:
                    continue
                if scope and latest["scope"] != scope:
                    continue
                self.db.execute(
                    """INSERT INTO rate_limit_recoveries
                    (account,contact_guid,campaign_hash,kind,evidence,status,created_at,updated_at)
                    VALUES (?,?,?,?,?,'VALID',?,?)
                    ON CONFLICT(account,contact_guid,campaign_hash,kind) DO UPDATE SET
                    evidence=excluded.evidence,status='VALID',updated_at=excluded.updated_at""",
                    (account, state["contact_guid"], state["campaign_hash"], state["kind"],
                     evidence, ts, ts))
            for event in rows:
                self.db.execute("UPDATE rate_limit_events SET status='RESOLVED',updated_at=? WHERE id=?",
                                (ts, event["id"]))
                self.repo.activity(account, "INFO", "rate_limit",
                                   "resolved event=%s scope=%s with explicit evidence" % (event["id"], event["scope"]))
            # A service badge belongs to every account, but recovery rows are
            # deliberately created only for the account that supplied evidence.
            affected_accounts = ([r["account"] for r in self.db.query("SELECT account FROM accounts")]
                                 if scope == SCOPE_SERVICE else [account])
            for target in affected_accounts:
                self._sync_account_status(target)
        return len(rows)
