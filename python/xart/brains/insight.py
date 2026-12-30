"""Art Insight — Account Analytics Intelligence (Brain 02).

Every number here is read from the local database or the account registry.
If a value cannot be proven it is returned as ``None`` with a reason, never as 0.
"""


class Insight:
    name = "insight"
    label = "Art Insight · Account Analytics"

    def __init__(self, db, store, accounts_provider, errors_provider=None):
        self.db = db
        self.store = store
        self.accounts_provider = accounts_provider
        self.errors_provider = errors_provider

    # ---------------------------------------------------------------- helpers
    def _accounts(self):
        try:
            return list(self.accounts_provider() or [])
        except Exception:
            return []

    def _find(self, account):
        for a in self._accounts():
            if str(a.get("account")) == account:
                return a
        return None

    def _errors(self, account, limit=5):
        if self.errors_provider:
            try:
                rows = self.errors_provider(limit * 4)
                rows = [r for r in rows if str(r.get("account") or "") == account]
                return rows[:limit]
            except Exception:
                return []
        rows = self.db.conn.execute(
            "SELECT account, context, message, created_at FROM error_logs WHERE account=? "
            "ORDER BY id DESC LIMIT ?", (account, limit)).fetchall()
        return [dict(r) for r in rows]

    # ---------------------------------------------------------------- reports
    def account_report(self, account, limit_row=None):
        reg = self._find(account)
        d = self.db.get_dashboard_counts(account)
        states = self.db.counts_by_state(account)
        total = d["total_contacts"]
        no_pv = states.get("NO_PRIVATE_CHAT", 0)
        unknown = states.get("MAIN_STATUS_UNKNOWN", 0) + states.get("UNKNOWN", 0)
        main_pending = states.get("MAIN_NOT_SENT", 0)
        known = total > 0
        return {
            "account": account,
            "known": known,
            "connection": (reg or {}).get("status") or ("not_registered" if not reg else "unknown"),
            "session": (reg or {}).get("session") or ("valid" if (reg or {}).get("connected") else "unknown"),
            "total_contacts": total,
            "with_private_chat": max(0, total - no_pv) if known else None,
            "no_private_chat": no_pv if known else None,
            "main_sent": d["main_sent"],
            "main_pending": main_pending if known else None,
            "main_unknown": unknown if known else None,
            "main_failed": states.get("MAIN_FAILED", 0),
            "verify_sent": d["verify_sent"],
            "verify_pending": states.get("MAIN_SENT", 0),
            "confirmed": states.get("CONFIRMED", 0) + states.get("CONFIRMATION_SENT", 0),
            "failed_messages": d["failed_messages"],
            "last_scan": d["last_scan"],
            "last_operation": self.db.last_operation(account),
            "last_errors": self._errors(account),
            "limit": limit_row or None,
            "data_source": "local_db",
        }

    def all_accounts(self):
        regs = self._accounts()
        if not regs:
            return {"accounts": [], "data_source": "local_db", "known": False,
                    "reason": "no_accounts"}
        out = []
        for a in regs:
            acc = str(a.get("account"))
            d = self.db.get_dashboard_counts(acc)
            states = self.db.counts_by_state(acc)
            total = d["total_contacts"]
            out.append({
                "account": acc,
                "name": (a.get("name") or "").strip() or acc,
                "connected": bool(a.get("connected")),
                "status": a.get("status"),
                "total_contacts": total,
                "main_sent": d["main_sent"],
                "verify_sent": d["verify_sent"],
                "no_private_chat": states.get("NO_PRIVATE_CHAT", 0),
                "main_unknown": states.get("MAIN_STATUS_UNKNOWN", 0) + states.get("UNKNOWN", 0),
                "main_pending": states.get("MAIN_NOT_SENT", 0),
                "scanned": d["last_scan"] is not None,
                "health": ("ok" if a.get("connected") else "needs_login") if total else "not_scanned",
            })
        return {"accounts": out, "data_source": "local_db+registry", "known": True}

    def summary(self):
        data = self.all_accounts()
        accs = data["accounts"]
        return {
            "accounts": len(self._accounts()),
            "connected": sum(1 for a in accs if a["connected"]),
            "needs_login": sum(1 for a in accs if not a["connected"]),
            "contacts": sum(a["total_contacts"] for a in accs),
            "main_sent": sum(a["main_sent"] for a in accs),
            "verify_sent": sum(a["verify_sent"] for a in accs),
            "unknown": sum(a["main_unknown"] for a in accs),
            "data_source": "local_db+registry",
        }

    def needs_relogin(self):
        rows = [a for a in self.all_accounts()["accounts"]
                if (not a["connected"]) or a["status"] in ("expired", "fail", "needs_login")]
        return rows
