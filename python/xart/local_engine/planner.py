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
    def plan(self, intent, parsed, account="", lang=None):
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
        lang = lang or (parsed or {}).get("lang") or "en"
        plan = {"intent": intent, "tool": tool, "permission": perm, "args": args,
                "needs_confirmation": perm == "sensitive",
                "steps": self._steps(tool, lang)}
        return plan

    STEPS = {
        "get_campaign_statistics": {
            "fa": ["خواندن آمار کمپین از دیتابیس محلی", "تفکیک متن اصلی و تأیید", "کنترل وضعیت نامشخص"],
            "en": ["Reading campaign stats from the local database", "Separating main and verify",
                   "Checking unknown states"],
            "ar": ["قراءة إحصاءات الحملة من القاعدة المحلية", "فصل الرئيسية عن التأكيد",
                   "التحقق من الحالات غير المعروفة"],
        },
        "scan_account": {
            "fa": ["انتخاب حساب", "خواندن مخاطبین از حافظه محلی", "تطبیق تاریخچه ارسال",
                   "تعیین وضعیت هر مخاطب", "ساخت آمار از دیتابیس"],
            "en": ["Selecting the account", "Reading contacts from local storage",
                   "Matching send history", "Classifying every contact", "Building stats from the database"],
            "ar": ["تحديد الحساب", "قراءة الجهات من التخزين المحلي", "مطابقة سجل الإرسال",
                   "تصنيف كل جهة", "بناء الإحصاءات من القاعدة"],
        },
        "get_account_status": {
            "fa": ["بررسی وضعیت حساب و نشست", "خواندن محدودیت رسمی"],
            "en": ["Checking account and session state", "Reading the official limit row"],
            "ar": ["فحص حالة الحساب والجلسة", "قراءة سجل التقييد الرسمي"],
        },
        "get_account_statistics": {
            "fa": ["خواندن آمار حساب", "شمارش مخاطبین با/بدون پیوی"],
            "en": ["Reading account statistics", "Counting contacts with/without private chat"],
            "ar": ["قراءة إحصاءات الحساب", "عدّ الجهات مع/بدون محادثة"],
        },
        "generate_report": {
            "fa": ["جمع داده واقعی همه حساب‌ها", "ساخت گزارش"],
            "en": ["Collecting real data from all accounts", "Building the report"],
            "ar": ["جمع البيانات الحقيقية لكل الحسابات", "بناء التقرير"],
        },
        "list_accounts": {
            "fa": ["خواندن فهرست حساب‌ها", "بررسی وضعیت اتصال"],
            "en": ["Reading the account list", "Checking connection state"],
            "ar": ["قراءة قائمة الحسابات", "فحص حالة الاتصال"],
        },
        "check_send_threshold": {
            "fa": ["بررسی پایگاه دانش رسمی", "پرهیز از ساختن عدد"],
            "en": ["Checking the official knowledge base", "Refusing to invent a number"],
            "ar": ["فحص قاعدة المعرفة الرسمية", "الامتناع عن اختراع رقم"],
        },
        "explain_restriction": {
            "fa": ["خواندن خطاهای ثبت‌شده", "یافتن انتظار رسمی", "ساخت توضیح"],
            "en": ["Reading recorded errors", "Finding the official wait", "Building the explanation"],
            "ar": ["قراءة الأخطاء المسجلة", "إيجاد مدة الانتظار", "بناء الشرح"],
        },
        "get_ai_status": {
            "fa": ["بررسی موتور محلی", "بررسی وضعیت مدل و پایگاه دانش"],
            "en": ["Checking the local engine", "Checking model and knowledge-base status"],
            "ar": ["فحص المحرك المحلي", "فحص حالة النموذج وقاعدة المعرفة"],
        },
    }

    def _steps(self, tool, lang="fa"):
        lang = lang if lang in ("fa", "en", "ar") else "en"
        table = self.STEPS.get(tool) or {
            "fa": ["اجرای ابزار"], "en": ["Running the tool"], "ar": ["تنفيذ الأداة"]}
        return table[lang]
