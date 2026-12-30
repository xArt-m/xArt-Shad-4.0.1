"""Art Sentinel — Account & Message Intelligence (Brain 01).

Responsibilities:
  * scan a (new) account from real local sources only — no backup required,
  * classify every contact into one explicit state,
  * report main/verify delivery truth with sources and confidence,
  * never invent a delivery state: unknowable ⇒ UNKNOWN / MAIN_STATUS_UNKNOWN.

The brain is read-only toward the platform: it never sends anything.
"""
from ..db import MAIN_SENT_STATES, content_hash


class Sentinel:
    name = "sentinel"
    label = "Art Sentinel · Account & Message Intelligence"

    def __init__(self, db, store):
        self.db = db
        self.store = store

    # ---------------------------------------------------------------- helpers
    def _cached_contacts(self, account):
        data = self.store.jload("contacts_%s.json" % account, None) or {}
        return [u for u in (data.get("users") or []) if not u.get("deleted")]

    def _sync_cache_to_db(self, account, users):
        """Make the DB own the contact list so analysis works without the cache."""
        written = 0
        for u in users:
            guid = str(u.get("guid") or "")
            if not guid:
                continue
            self.db.upsert_contact(
                account, guid,
                display_name=(" ".join(filter(None, [u.get("first_name"), u.get("last_name")]))).strip(),
                phone=str(u.get("phone") or ""),
                username=str(u.get("username") or ""),
                last_online=int(u.get("last_online") or 0),
            )
            written += 1
        return written

    # ---------------------------------------------------------------- scan
    def scan(self, account, main_body, verify_body=""):
        """Full account scan. Returns explicit, sourced numbers."""
        users = self._cached_contacts(account)
        source = "contact_cache+local_db"
        if users:
            self._sync_cache_to_db(account, users)
        rows = self.db.contact_rows(account)
        if not rows:
            # Nothing to analyse: report the truth instead of zero-filled guesses.
            return {
                "account": account,
                "scanned": 0,
                "total": 0,
                "data_source": source,
                "complete": False,
                "reason": "no_local_contacts",
                "note": "این حساب هیچ مخاطب محلی ندارد؛ ابتدا مخاطبین را همگام کنید.",
                "counts": {},
                "eligible_not_sent": 0,
                "confidence": 0.0,
            }

        main_map, main_hash = self.db.message_status_map(account, "main", main_body)
        verify_map, verify_hash = self.db.message_status_map(account, "verify", verify_body)

        states = {}
        counts = {
            "main_sent": 0,
            "main_not_sent": 0,
            "main_failed": 0,
            "no_private_chat": 0,
            "main_unknown": 0,
        }
        confirmation = {"sent": 0, "received": 0, "not_sent": 0}
        eligible_not_sent = 0
        for r in rows:
            guid = r["guid"]
            phone = (r["phone"] or "").strip()
            m = main_map.get(guid)
            v = verify_map.get(guid)
            if not phone:
                states[guid] = "NO_PRIVATE_CHAT"
                counts["no_private_chat"] += 1
                continue
            if m == "sent":
                counts["main_sent"] += 1
                if v == "sent":
                    states[guid] = "CONFIRMATION_SENT"
                    confirmation["sent"] += 1
                else:
                    states[guid] = "MAIN_SENT"
                    confirmation["not_sent"] += 1
                continue
            if m == "failed":
                states[guid] = "MAIN_FAILED"
                counts["main_failed"] += 1
                continue
            if m == "unknown":
                # The service never confirmed the outcome: never treat as "not sent".
                states[guid] = "MAIN_STATUS_UNKNOWN"
                counts["main_unknown"] += 1
                continue
            states[guid] = "MAIN_NOT_SENT"
            counts["main_not_sent"] += 1
            eligible_not_sent += 1

        written = self.db.set_contact_states(account, states)
        self.db.record_scan(
            account,
            scanned_count=len(rows),
            total_count=len(rows),
            error_count=counts["main_failed"],
            duplicate_count=counts["main_sent"],
            status="completed",
            summary_json=str({"counts": counts, "confirmation": confirmation,
                              "main_hash": main_hash, "verify_hash": verify_hash}),
        )
        self.db.add_audit("account_scan",
                          "total=%d sent=%d not_sent=%d no_pv=%d unknown=%d" % (
                              len(rows), counts["main_sent"], counts["main_not_sent"],
                              counts["no_private_chat"], counts["main_unknown"]),
                          account=account)
        return {
            "account": account,
            "scanned": written,
            "total": len(rows),
            "data_source": source,
            "complete": True,
            "main_hash": main_hash,
            "verify_hash": verify_hash,
            "counts": counts,
            "confirmation": confirmation,
            "eligible_not_sent": eligible_not_sent,
            "excluded": len(rows) - eligible_not_sent,
            "confidence": 0.95 if main_hash else 0.6,
            "warnings": [] if main_hash else ["متن اصلی تعریف نشده؛ وضعیت ارسال بر پایه دیتابیس محلی است."],
        }

    # ---------------------------------------------------------------- queries
    def message_status(self, account, kind, body):
        m, h = self.db.message_status_map(account, kind, body)
        sent = [g for g, st in m.items() if st == "sent"]
        failed = [g for g, st in m.items() if st == "failed"]
        unknown = [g for g, st in m.items() if st == "unknown"]
        return {"content_hash": h, "sent": sent, "failed": failed, "unknown": unknown,
                "known": len(m)}

    def unknown_contacts(self, account):
        rows = self.db.conn.execute(
            "SELECT guid, display_name FROM contacts WHERE account=? AND state IN "
            "('MAIN_STATUS_UNKNOWN','UNKNOWN')", (account,)).fetchall()
        return [dict(r) for r in rows]

    def recipient_status(self, account, guid):
        row = self.db.conn.execute(
            "SELECT guid, display_name, phone, state FROM contacts WHERE account=? AND guid=?",
            (account, guid)).fetchone()
        if row is None:
            return {"found": False, "account": account, "guid": guid}
        d = dict(row)
        d["found"] = True
        d["main_delivered"] = d["state"] in MAIN_SENT_STATES or d["state"] == "MAIN_SENT"
        d["verify_delivered"] = d["state"] in ("CONFIRMATION_SENT", "CONFIRMED", "CONFIRMATION_RECEIVED")
        return d

    def campaign_statistics(self, account):
        m, _ = self.db.message_status_map(account, "main", self.store.load_msg())
        v, _ = self.db.message_status_map(account, "verify", self.store.load_tpl())
        return {
            "account": account,
            "main": {"sent": sum(1 for s in m.values() if s == "sent"),
                     "failed": sum(1 for s in m.values() if s == "failed"),
                     "unknown": sum(1 for s in m.values() if s == "unknown")},
            "verify": {"sent": sum(1 for s in v.values() if s == "sent"),
                       "failed": sum(1 for s in v.values() if s == "failed"),
                       "unknown": sum(1 for s in v.values() if s == "unknown")},
            "states": self.db.counts_by_state(account),
        }

    def analyze_history(self, account, kind="main"):
        body = self.store.load_msg() if kind == "main" else self.store.load_tpl()
        h = content_hash(body)
        rows = self.db.conn.execute(
            "SELECT status, COUNT(*) c, MIN(created_at) first_at, MAX(created_at) last_at "
            "FROM message_history WHERE account=? AND kind=? AND content_hash=? GROUP BY status",
            (account, kind, h)).fetchall()
        return {"account": account, "kind": kind, "content_hash": h,
                "by_status": [dict(r) for r in rows]}
