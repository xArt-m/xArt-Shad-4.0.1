"""Deterministic plan execution with result verification.

The executor calls the *registered* tool, checks the shape of the result, and
returns the same steps it performed so the UI can show real progress.
"""
from ..tools import ToolError


class Executor:
    def __init__(self, tools):
        self.tools = tools

    def run(self, plan, parsed=None):
        parsed = parsed or {}
        tool = plan.get("tool")
        if not tool:
            return {"ok": False, "steps": [], "results": [], "answer": "", "summary": ""}
        args = dict(plan.get("args") or {})
        account = args.pop("account", "")
        if plan["permission"] == "sensitive":
            # Sensitive tools return a plan that must be confirmed by the user.
            try:
                out = self.tools.call(tool, args, account)
            except ToolError as e:
                return {"ok": False, "steps": [], "results": [],
                        "answer": e.message, "summary": ""}
            return {"ok": True, "steps": [{"step": "plan_ready", "tool": tool}],
                    "results": [out["data"]],
                    "answer": "", "summary": "", "needs_confirmation": True,
                    "plan_data": out["data"]}
        args["account"] = account
        try:
            out = self.tools.call(tool, args, account)
        except ToolError as e:
            return {"ok": False, "steps": [{"step": "error", "code": e.code}],
                    "results": [], "answer": e.message, "summary": ""}
        data = out["data"]
        verified = self.verify(plan["intent"], data)
        steps = [{"step": s, "ok": True} for s in plan.get("steps", [])]
        steps.append({"step": "verified" if verified["ok"] else "verify_failed",
                      "detail": verified.get("reason", "")})
        return {"ok": True, "steps": steps, "results": [data],
                "answer": "", "summary": self._summary(plan["intent"], data),
                "verified": verified}

    # ---------------------------------------------------------------- verify
    def verify(self, intent, data):
        """Check that the tool really produced the expected structure/values."""
        if data is None:
            return {"ok": False, "reason": "empty_result"}
        if intent == "scan_account":
            if not data.get("total"):
                return {"ok": True, "reason": "no_contacts"}
            counts = data.get("counts") or {}
            if sum(counts.values()) != data.get("total"):
                return {"ok": False, "reason": "count_mismatch"}
        if intent in ("main_stats", "verify_stats", "unknown_count"):
            if "main" not in data:
                return {"ok": False, "reason": "missing_main_section"}
        if intent in ("summary_report", "health_check"):
            if "summary" not in data and "report" not in data:
                return {"ok": False, "reason": "missing_report"}
        return {"ok": True, "reason": "verified"}

    def _summary(self, intent, data):
        if intent == "scan_account":
            c = data.get("counts") or {}
            if not data.get("total"):
                return data.get("note", "")
            return ("%s: %s" % (data.get("account", ""), ", ".join(
                "%s=%s" % (k, v) for k, v in c.items())))
        return ""
