"""Intent -> validated tool plan. Art never improvises an action outside this map."""

TOOL_ARGS = {
    "main_stats": ("get_campaign_statistics", "read"),
    "verify_stats": ("get_campaign_statistics", "read"),
    "account_status": ("get_account_status", "read"),
    "account_stats": ("get_account_statistics", "read"),
    "scan_account": ("scan_account", "write"),
    "unknown_count": ("get_campaign_statistics", "read"),
    "why_restricted": ("explain_restriction", "read"),
    "threshold_question": ("check_send_threshold", "read"),
    "needs_relogin": ("list_accounts", "read"),
    "health_check": ("generate_report", "read"),
    "summary_report": ("generate_report", "read"),
    "list_accounts": ("list_accounts", "read"),
    "ai_status": ("get_ai_status", "read"),
    "main_recipients": ("get_campaign_statistics", "read"),
    "default_profile": ("get_default_profile", "read"),
    "settings": ("get_app_settings", "read"),
    "account_profile": ("update_account_name", "sensitive"),
}


class Planner:
    def plan(self, intent, parsed, account=""):
        spec = TOOL_ARGS.get(intent)
        if spec is None:
            return {"intent": intent, "tool": None, "permission": None,
                    "reason": "no_tool_for_intent"}
        tool, perm = spec
        args = {"account": account}
        if intent == "scan_account":
            args["depth"] = "full"
        if intent == "unknown_count":
            args["section"] = "unknown"
        if intent in ("why_restricted", "threshold_question"):
            args["lang"] = "fa"
        plan = {"intent": intent, "tool": tool, "permission": perm, "args": args,
                "needs_confirmation": perm == "sensitive",
                "steps": self._steps(tool)}
        return plan

    @staticmethod
    def _steps(tool):
        base = {
            "scan_account": ["حساب انتخاب شد", "مخاطبین از حافظه محلی خوانده شد",
                             "تاریخچه ارسال تطبیق داده شد", "وضعیت هر مخاطب ثبت شد",
                             "آمار نهایی از دیتابیس ساخته شد"],
            "get_campaign_statistics": ["آمار کمپین از دیتابیس محلی خوانده شد"],
            "get_account_status": ["وضعیت حساب و نشست بررسی شد"],
            "get_account_statistics": ["آمار حساب و مخاطبین از دیتابیس محلی خوانده شد"],
            "generate_report": ["گزارش از داده واقعی ساخته شد"],
            "list_accounts": ["فهرست حساب‌های ثبت‌شده خوانده شد"],
            "check_send_threshold": ["پایگاه دانش رسمی بررسی شد"],
            "get_limit_status": ["خطاهای ثبت‌شده و انتظار رسمی بررسی شد"],
            "get_ai_status": ["وضعیت مغزها و مدل محلی بررسی شد"],
        }
        return base.get(tool, ["ابزار اجرا شد"])
