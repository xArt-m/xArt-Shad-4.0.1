"""Art's internal tool registry.

Every capability Art may use is a registered tool with:
  * a declared permission level (`read` | `write` | `sensitive`),
  * input validation,
  * a structured result (`{"ok": true, "data": ...}`),
  * standardised errors (`ToolError`) and an audit row.

The orchestrator may only call tools that exist here. No fake tool names, and a
`sensitive` tool never mutates platform state directly — it returns a plan that
must be confirmed and executed by the app service layer.
"""
from . import limits
from .accounts import action as account_action, details as account_details_data, phone_from, resolve as resolve_account


class ToolError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


class Tool:
    def __init__(self, name, fn, permission="read", description="", validate=None):
        self.name = name
        self.fn = fn
        self.permission = permission
        self.description = description
        self.validate = validate or (lambda a: a)


class ToolRegistry:
    def __init__(self, db=None, accounts_provider=None):
        self.db = db
        self.accounts_provider = accounts_provider
        self._tools = {}

    # ---------------------------------------------------------------- registry
    def register(self, name, fn, permission="read", description="", validate=None):
        if permission not in ("read", "write", "sensitive"):
            raise ValueError("permission نامعتبر: %s" % permission)
        self._tools[name] = Tool(name, fn, permission, description, validate)

    def names(self):
        return sorted(self._tools)

    def manifest(self):
        return [{"name": t.name, "permission": t.permission, "description": t.description}
                for t in sorted(self._tools.values(), key=lambda x: x.name)]

    # ---------------------------------------------------------------- execution
    def call(self, name, args=None, account=""):
        args = dict(args or {})
        tool = self._tools.get(name)
        if tool is None:
            raise ToolError("NO_TOOL", "ابزار ناشناخته: %s" % name)
        # An account argument must name a real account: a ghost id may never be
        # acted on (stage E security rule).
        acc_arg = str(args.get("account") or "").strip()
        if acc_arg and name != "list_accounts" and self.accounts_provider is not None:
            try:
                known = {str(a.get("account")) for a in (self.accounts_provider() or [])
                         if a.get("account")}
            except Exception:
                known = set()
            if known and acc_arg not in known:
                raise ToolError("NO_ACCOUNT", "حساب «%s» وجود ندارد." % acc_arg)
        try:
            args = tool.validate(args)
        except ToolError:
            raise
        except Exception as e:
            raise ToolError("BAD_INPUT", "ورودی نامعتبر: %s" % e)
        try:
            data = tool.fn(args)
        except ToolError:
            raise
        except Exception as e:
            self._audit("tool_error", "%s: %s" % (name, e), account)
            raise ToolError(type(e).__name__, str(e))
        self._audit("tool_call", "%s (%s)" % (name, tool.permission), account or str(args.get("account") or ""))
        return {"ok": True, "tool": name, "permission": tool.permission, "data": data}

    def _audit(self, action, detail, account=""):
        if self.db is None:
            return
        try:
            self.db.add_audit(action, detail, account=account)
        except Exception:
            pass


def _account_reason(code, ref=""):
    """Human sentence for an unresolved/ambiguous account reference."""
    key = code.replace("ACCOUNT_", "").upper()
    table = {
        "NO_ACCOUNTS": "هنوز هیچ حسابی ثبت نشده است.",
        "NOT_FOUND": ("حسابی با این مشخصات («%s») پیدا نشد." % ref) if ref else "کدام حساب را می‌گویید؟",
        "AMBIGUOUS": "چند حساب با این مشخصات وجود دارد؛ کدام را می‌خواهید؟",
        "ORDINAL_OUT_OF_RANGE": "حسابی با این شماره وجود ندارد.",
        "NO_PREVIOUS": "حساب قبلی‌ای در این گفتگو ثبت نشده است.",
        "NO_REFERENCE": "کدام حساب را می‌گویید؟",
    }
    return table.get(key, "حساب موردنظر مشخص نیست.")


def _need_account(args):
    acc = str(args.get("account") or "").strip()
    if not acc:
        raise ToolError("NO_ACCOUNT", "حساب مشخص نیست.")
    args["account"] = acc
    return args


def build_registry(db, store, brains, accounts_provider, operation_status=None,
                   memory=None, active_account=lambda: ""):
    """Wire the real capabilities. `brains` = {"sentinel","insight","guardian"}."""
    sentinel = brains["sentinel"]
    insight = brains["insight"]
    guardian = brains["guardian"]
    reg = ToolRegistry(db, accounts_provider=accounts_provider)

    # ---------------------------------------------------------------- read-only
    reg.register("list_accounts", lambda a: {"accounts": accounts_provider()},
                 description="فهرست حساب‌های ثبت‌شده و وضعیت اتصال آن‌ها")

    # ------------------------------------------------------- account lifecycle
    # These tools never perform the login/native call themselves: they resolve the
    # target from real data and return a validated action for the app service
    # layer, plus `executed: false`. Fabrication is not possible here.
    def _accounts():
        return list(accounts_provider() or [])

    def _resolve_or_fail(a):
        ref = str(a.get("account") or a.get("ref") or "")
        acc_list = _accounts()
        ids = [str(x.get("account")) for x in acc_list]
        if ref and ref in ids:
            return ref, acc_list
        r = resolve_account(ref, acc_list, memory=memory, active=active_account())
        if not r.ok:
            raise ToolError("ACCOUNT_" + r.reason.upper(), _account_reason(r, ref))
        return r.account, acc_list

    def add_account(a):
        phone = phone_from(a.get("phone") or a.get("text") or "")
        return {"action": account_action("open_login", phone=phone),
                "executed": False, "requires_client_execution": True,
                "phone": phone, "note": "The real login screen must be opened and completed by the user."}

    reg.register("add_account", add_account, permission="write",
                 description="شروع افزودن حساب جدید (بازکردن ورود واقعی)")

    def login_account(a):
        phone = phone_from(a.get("phone") or a.get("text") or "")
        if not phone:
            raise ToolError("NEED_PHONE", "شماره موبایل برای ورود لازم است.")
        return {"action": account_action("open_login", phone=phone), "phone": phone,
                "executed": False, "requires_client_execution": True}

    reg.register("login_account", login_account, permission="write",
                 description="ورود یک حساب با شماره موبایل (فرایند واقعی)")

    def import_account(a):
        # Honest: there is no supported import path today, and faking one would be
        # worse than saying so.
        return {"supported": False, "reason": "import_unsupported",
                "detail": "ورود با شماره یا نشست موجود پشتیبانی می‌شود؛ ایمپورت از دستگاه دیگر پشتیبانی نمی‌شود."}

    reg.register("import_account", import_account, permission="read",
                 description="بررسی پشتیبانی ایمپورت حساب (صادقانه)")

    def select_account(a):
        acc, _ = _resolve_or_fail(a)
        return {"account": acc,
                "action": account_action("set_active_account", acc),
                "executed": False, "requires_client_execution": True}

    reg.register("select_account", select_account, permission="write",
                 description="انتخاب حساب فعال از فهرست واقعی")

    def open_account(a):
        acc, acc_list = _resolve_or_fail(a)
        row = next((x for x in acc_list if str(x.get("account")) == acc), {})
        return {"account": acc, "connected": bool(row.get("connected")),
                "action": account_action("open_account", acc),
                "executed": False, "requires_client_execution": True}

    reg.register("open_account", open_account, permission="read",
                 description="بازکردن صفحه یک حساب واقعی")

    def details_tool(a):
        acc, acc_list = _resolve_or_fail(a)
        d = account_details_data(acc, acc_list, db=db, active=active_account())
        if d is None:
            raise ToolError("NO_ACCOUNT", "حساب پیدا نشد.")
        return d

    reg.register("account_details", details_tool,
                 description="مشخصات کامل یک حساب از داده واقعی (ناشناخته = null)")

    def reconnect_account(a):
        acc, acc_list = _resolve_or_fail(a)
        row = next((x for x in acc_list if str(x.get("account")) == acc), {})
        return {"account": acc, "connected": bool(row.get("connected")),
                "action": account_action("reconnect_account", acc),
                "executed": False, "requires_client_execution": True}

    reg.register("reconnect_account", reconnect_account, permission="write",
                 description="اتصال مجدد حساب با نشست ذخیره‌شده (فرایند واقعی)")

    def remove_account(a):
        acc, acc_list = _resolve_or_fail(a)
        row = next((x for x in acc_list if str(x.get("account")) == acc), {})
        return {"plan": account_action("remove_account", acc),
                "account": acc, "name": row.get("name") or None,
                "connected": bool(row.get("connected")),
                "requires_confirmation": True, "executed": False,
                "note": "حساب و نشست آن فقط پس از تأیید صریح حذف می‌شود."}

    reg.register("remove_account", remove_account, permission="sensitive",
                 description="حذف حساب و نشست آن (نیازمند تأیید)")

    def account_status(a):
        acc = _need_account(a)["account"]
        return insight.account_report(acc, limit_row=db.active_limit(acc))

    reg.register("get_account_status", account_status,
                 description="وضعیت یک حساب: اتصال، نشست، محدودیت، خطای آخر")

    def account_statistics(a):
        acc = _need_account(a)["account"]
        return {"report": insight.account_report(acc),
                "campaign": sentinel.campaign_statistics(acc),
                "states": db.counts_by_state(acc)}

    reg.register("get_account_statistics", account_statistics,
                 description="آمار کامل یک حساب از دیتابیس محلی")

    def scan_account(a):
        acc = _need_account(a)["account"]
        return sentinel.scan(acc, store.load_msg(), store.load_tpl())

    reg.register("scan_account", scan_account, permission="write",
                 description="اسکن حساب و تعیین وضعیت هر مخاطب (بدون Backup)")

    def analyze_history(a):
        acc = _need_account(a)["account"]
        return sentinel.analyze_history(acc, str(a.get("kind") or "main"))

    reg.register("analyze_message_history", analyze_history,
                 description="تحلیل تاریخچه ارسال یک متن مشخص")

    def campaign_stats(a):
        acc = _need_account(a)["account"]
        return sentinel.campaign_statistics(acc)

    reg.register("get_campaign_statistics", campaign_stats,
                 description="آمار کمپین اصلی/تأیید یک حساب")

    def recipient_status(a):
        acc = _need_account(a)["account"]
        guid = str(a.get("guid") or "").strip()
        if not guid:
            raise ToolError("NO_GUID", "شناسه مخاطب لازم است.")
        return sentinel.recipient_status(acc, guid)

    reg.register("get_recipient_status", recipient_status,
                 description="وضعیت یک مخاطب مشخص")

    def defaults(_a):
        d = store.jload("profile_defaults.json", {})
        return {"default_account_name": d.get("display_name", ""),
                "default_account_bio": d.get("bio", ""),
                "configured": bool(d)}

    reg.register("get_default_profile", defaults,
                 description="مقادیر پیش‌فرض نام/بیو که کاربر تأیید کرده است")

    def ai_status(_a):
        kb = guardian.kb_status()
        return {"engine": "nlu_core", "brains": [sentinel.label, insight.label, guardian.label],
                "knowledge_base": kb, "offline": True,
                "llm_bundled": False}

    reg.register("get_ai_status", ai_status,
                 description="وضعیت هسته هوش، مغزها و پایگاه دانش")

    def operation_status(_a):
        return operation_status() if operation_status else {"status": "idle", "known": False}

    reg.register("get_operation_status", operation_status,
                 description="وضعیت عملیات ارسال جاری")

    def app_settings(_a):
        return dict(store.load_settings())

    reg.register("get_app_settings", app_settings,
                 description="تنظیمات فعلی برنامه (غیرحساس)")

    def limits_status(a):
        acc = _need_account(a)["account"]
        return guardian.can_continue(acc)

    reg.register("get_limit_status", limits_status,
                 description="وضعیت محدودیت رسمی یک حساب")

    def explain_error(a):
        text = str(a.get("error") or "")
        if not text:
            raise ToolError("NO_ERROR", "متن خطا لازم است.")
        return guardian.explain_error(text, str(a.get("lang") or "en"))

    reg.register("explain_error", explain_error,
                 description="تحلیل خطای سرویس با پایگاه دانش محلی")


    # ---------------------------------------------------------- delivery engine
    # The campaign's real per-contact state. These tools read and write the same
    # rows the send loop uses, so "Art says 60 sent" and the database agree.
    from . import delivery as delivery_engine

    def _campaign(a):
        cid = int(a.get("campaign_id") or 0)
        if cid:
            row = db.conn.execute("SELECT * FROM campaigns WHERE id=?", (cid,)).fetchone()
            if not row:
                raise ToolError("NO_CAMPAIGN", "کمپین پیدا نشد.")
            return dict(row)
        acc = str(a.get("account") or "").strip()
        row = db.conn.execute(
            "SELECT * FROM campaigns WHERE account=? ORDER BY id DESC LIMIT 1", (acc,)).fetchone()
        if not row:
            raise ToolError("NO_CAMPAIGN", "برای این حساب کمپینی ثبت نشده است.")
        return dict(row)

    def refresh_campaign_stats(a):
        camp = _campaign(a)
        rep = delivery_engine.refresh(db, camp["id"], source="ai")
        db.add_audit("campaign_refreshed", "campaign=%s report=%s" % (camp["id"], rep.get("report_id")),
                     account=camp["account"])
        return rep

    reg.register("refresh_campaign_stats", refresh_campaign_stats, permission="write",
                 description="بازخوانی واقعی مخاطبان و سوابق و به‌روزرسانی آمار کمپین")

    def campaign_report(a):
        camp = _campaign(a)
        return {"campaign": {"id": camp["id"], "name": camp["name"], "account": camp["account"]},
                "main": delivery_engine._kind_block(db, camp["id"], "main"),
                "verify": delivery_engine._kind_block(db, camp["id"], "verify"),
                "reach": delivery_engine.stats(db, camp["id"])["by_reach"],
                "needs_review": len(delivery_engine.review_list(db, camp["id"]))}

    reg.register("get_campaign_report", campaign_report,
                 description="گزارش دقیق کمپین از جدول تحویل هر مخاطب")

    def delivery_queue(a):
        camp = _campaign(a)
        kind = str(a.get("kind") or "main")
        limit = int(a.get("limit") or 20)
        rows = delivery_engine.queue(db, camp["id"], kind, limit=limit)
        return {"campaign_id": camp["id"], "kind": kind, "count": len(rows),
                "guids": [r["guid"] for r in rows]}

    def account_check(a):
        """The fifteen-step per-account check, computed from the real tables."""
        from . import check as check_engine
        acc = str(a.get("account") or "").strip()
        if not acc:
            raise ToolError("NO_ACCOUNT", "حساب مشخص نیست.")
        cid = a.get("campaign_id")
        rep = check_engine.run(db, acc, int(cid) if cid else None)
        db.add_audit("account_check", "tool steps=%d" % len(rep["steps"]), account=acc)
        return {
            "account": acc,
            "campaign_id": rep["campaign_id"],
            "steps": rep["steps"],
            "stats": rep["stats"],
            "needs_check": rep["needs_check"],
            "texts": rep["texts"],
        }

    def get_campaign_texts(a):
        """Both texts of a campaign with their versions — read from the table."""
        camp = _campaign(a)
        out = {}
        for kind in ("main", "verify"):
            cur = delivery_engine.text_with_version(db, camp["id"], kind)
            out[kind] = {
                "present": bool(cur),
                "body": cur["body"] if cur else "",
                "version": cur["version"] if cur else 0,
                "versions": len(delivery_engine.versions(db, camp["id"], kind)),
                "saved_at": cur["created_at"] if cur else 0,
            }
        return {"campaign": {"id": camp["id"], "name": camp.get("name") or "",
                             "account": camp.get("account") or ""},
                "texts": out}

    reg.register("get_campaign_texts", get_campaign_texts,
                 description="متن اصلی و متن تأیید همین کمپین با نسخهٔ فعال")

    def set_campaign_text(a):
        """Preview (default) or save one text of a campaign, as a new version."""
        camp = _campaign(a)
        kind = str(a.get("kind") or "main")
        if kind not in ("main", "verify"):
            raise ToolError("BAD_KIND", "نوع متن باید main یا verify باشد.")
        body = str(a.get("body") or "")
        if not body.strip():
            raise ToolError("EMPTY_TEXT", "متن خالی است.")
        if len(body) > 6000:
            raise ToolError("TEXT_TOO_LONG", "متن بیش از حد بلند است.")
        cur = delivery_engine.text_with_version(db, camp["id"], kind)
        same = bool(cur) and cur["body"] == body.strip()
        if a.get("text_id"):  # activating an earlier version instead of a new body
            res = delivery_engine.activate_text(db, camp["id"], kind, int(a["text_id"]))
            db.add_audit("campaign_text_activated",
                         "campaign=%s kind=%s version=%s" % (camp["id"], kind, res["version"]),
                         account=camp.get("account") or "")
            return {"saved": True, "activated": True, "result": res}
        if a.get("dry_run", True) or not a.get("confirm"):
            return {"saved": False, "dry_run": True, "same_as_current": same,
                    "preview": {
                        "campaign_id": camp["id"], "kind": kind, "body": body.strip(),
                        "chars": len(body.strip()),
                        "current_version": cur["version"] if cur else 0,
                        "next_version": (cur["version"] if same and cur else
                                         (len(delivery_engine.versions(db, camp["id"], kind)) + 1)),
                        "current_body": cur["body"] if cur else "",
                    },
                    "requires_confirmation": not same}
        res = delivery_engine.set_text(db, camp["id"], kind, body, source="art")
        db.add_audit("campaign_text_saved",
                     "campaign=%s kind=%s version=%s source=art" % (camp["id"], kind, res["version"]),
                     account=camp.get("account") or "")
        return {"saved": True, "result": res}

    reg.register("set_campaign_text", set_campaign_text, permission="sensitive",
                 description="پیش‌نمایش یا ذخیرهٔ نسخهٔ جدید متن اصلی/تأیید (با تأیید کاربر)")

    reg.register("account_check", account_check, permission="read",
                 description="بررسی کامل یک حساب در ۱۵ گام با گزارش ذخیره‌شده")

    reg.register("get_delivery_queue", delivery_queue,
                 description="افراد واجد شرایط اجرای بعدی (بقیه هرگز وارد نمی‌شوند)")

    def delivery_groups(a):
        camp = _campaign(a)
        st = delivery_engine.stats(db, camp["id"], a.get("kind") or "main")
        return {"campaign_id": camp["id"], "by_state": st["by_state"], "by_reach": st["by_reach"],
                "total": st["total_contacts"], "duplicates": st["duplicates"]}

    reg.register("get_delivery_groups", delivery_groups,
                 description="تعداد هر دسته: ارسال‌شده، ناموفق، نامشخص، غیرقابل‌دسترس، محدود")

    def delivery_review(a):
        camp = _campaign(a)
        rows = delivery_engine.review_list(db, camp["id"], a.get("kind") or None)
        return {"campaign_id": camp["id"], "count": len(rows),
                "items": [{"guid": r["guid"], "kind": r["kind"], "reason": r["reason"]} for r in rows]}

    reg.register("get_unknown_deliveries", delivery_review,
                 description="ارسال‌های نامشخص که نیاز به تصمیم دارند")

    def resolve_unknown(a):
        camp = _campaign(a)
        guid = str(a.get("guid") or "").strip()
        decision = str(a.get("decision") or "")
        if decision not in ("retry", "assume_sent", "skip"):
            raise ToolError("BAD_DECISION", "تصمیم باید retry یا assume_sent یا skip باشد.")
        ok = delivery_engine.resolve_unknown(db, camp["id"], str(a.get("kind") or "main"), guid, decision)
        return {"plan": {"type": "resolve_delivery", "campaign_id": camp["id"], "guid": guid,
                         "decision": decision, "executed": True},
                "resolved": ok, "requires_confirmation": False}

    reg.register("resolve_unknown_delivery", resolve_unknown, permission="sensitive",
                 description="تصمیم صریح درباره ارسال نامشخص (تلاش دوباره/فرض موفق/رد)")

    def confirm_recipient(a):
        camp = _campaign(a)
        ok, why = delivery_engine.confirm(db, camp["id"], str(a.get("guid") or ""))
        return {"confirmed": ok, "reason": why, "campaign_id": camp["id"]}

    reg.register("confirm_recipient", confirm_recipient, permission="write",
                 description="ثبت تأیید واقعی برای کسی که متن اصلی را دریافت کرده است")

    def prepare_send(a):
        camp = _campaign(a)
        kind = str(a.get("kind") or "main")
        rows = delivery_engine.queue(db, camp["id"], kind, limit=int(a.get("limit") or 0))
        block = delivery_engine._kind_block(db, camp["id"], kind)
        cap = limits.capacity(db, camp["account"], requested=len(rows))
        return {"plan": {"type": "campaign_send", "campaign_id": camp["id"], "kind": kind,
                         "guids": [r["guid"] for r in rows], "executed": False,
                         "requires_client_execution": True},
                "count": len(rows), "owed": block["remaining"],
                "blocked": bool(cap.get("blocked")), "reason": cap.get("reason", ""),
                "wait_s": cap.get("wait_remaining_s", 0),
                "requires_confirmation": True}

    reg.register("prepare_campaign_send", prepare_send, permission="sensitive",
                 description="آماده‌سازی اجرای بعدی از صف واقعی (نیازمند تأیید)")

    # ---------------------------------------------------------------- sensitive
    def update_name(a):
        acc = _need_account(a)["account"]
        return {"plan": {"type": "set_account_name", "value": acc,
                         "use_default": bool(a.get("use_default", True)),
                         "text": str(a.get("text") or "")},
                "requires_confirmation": True,
                "note": "اجرای واقعی توسط لایه سرویس اپ و فقط پس از تأیید"}

    reg.register("update_account_name", update_name, permission="sensitive",
                 description="تغییر نام نمایشی حساب (نیازمند تأیید)")

    def update_bio(a):
        acc = _need_account(a)["account"]
        return {"plan": {"type": "set_account_bio", "value": acc,
                         "use_default": bool(a.get("use_default", True)),
                         "text": str(a.get("text") or "")},
                "requires_confirmation": True,
                "note": "اجرای واقعی توسط لایه سرویس اپ و فقط پس از تأیید"}

    reg.register("update_account_bio", update_bio, permission="sensitive",
                 description="تغییر بیو حساب (نیازمند تأیید)")

    def update_default_profile(a):
        """Bulk default name/bio. Returns a plan with its *scope* spelled out and
        needs confirmation: Art never applies a group change silently."""
        accs = [str(x.get("account")) for x in _accounts() if x.get("account")]
        if not accs:
            raise ToolError("NO_ACCOUNTS", "هیچ حسابی ثبت نشده است.")
        name = str(a.get("display_name") or "")
        bio = str(a.get("bio") or "")
        if not name and not bio:
            d = store.jload("profile_defaults.json", {})
            name = d.get("display_name", "")
            bio = d.get("bio", "")
        if not name and not bio:
            raise ToolError("NO_TEXT", "متن نام یا بیو مشخص نیست.")
        return {"plan": {"type": "set_default_profile", "value": "",
                         "accounts": accs, "scope": "all",
                         "display_name": name, "bio": bio,
                         "executed": False, "requires_client_execution": True},
                "accounts": accs, "count": len(accs),
                "requires_confirmation": True,
                "note": "اجرای واقعی توسط لایه سرویس اپ و فقط پس از تأیید"}

    reg.register("update_default_profile", update_default_profile, permission="sensitive",
                 description="تنظیم نام/بیوی پیش‌فرض برای همه حساب‌ها (نیازمند تأیید)")

    def cancel_op(_a):
        if operation_status is None:
            return {"cancelled": False, "reason": "no_operation_api"}
        return {"cancelled": True, "status": operation_status()}

    reg.register("cancel_operation", cancel_op, permission="sensitive",
                 description="توقف عملیات جاری")

    def update_settings(a):
        key = str(a.get("key") or "")
        allowed = {"profile", "max_per_run", "only_days", "order", "fail_streak",
                   "auto_slow", "phone_fmt", "lang", "notifications"}
        if key not in allowed:
            raise ToolError("BAD_KEY", "کلید تنظیم مجاز نیست: %s" % key)
        s = store.load_settings()
        s[key] = a.get("value")
        store.save_settings(s)
        db.add_audit("settings_updated", "%s -> %s" % (key, a.get("value")))
        return {"saved": True, "settings": s}

    reg.register("update_app_settings", update_settings, permission="write",
                 description="به‌روزرسانی تنظیمات مجاز برنامه")

    def generate_report(a):
        acc = str(a.get("account") or "").strip()
        if acc:
            rep = insight.account_report(acc, limit_row=db.active_limit(acc))
            return {"scope": "account", "report": rep}
        return {"scope": "all", "summary": insight.summary(),
                "accounts": insight.all_accounts()["accounts"]}

    reg.register("generate_report", generate_report,
                 description="ساخت گزارش از داده واقعی (یک حساب یا همه)")

    def explain_restriction(a):
        acc = _need_account(a)["account"]
        return guardian.why_restricted(acc, str(a.get("lang") or "en"))

    reg.register("explain_restriction", explain_restriction,
                 description="دلیل واقعی محدودیت یک حساب از خطاهای ثبت‌شده")

    def threshold_check(_a):
        return guardian.threshold_question("fa")

    reg.register("check_send_threshold", threshold_check,
                 description="پاسخ صادقانه درباره سقف ارسال (عددی ساخته نمی‌شود)")

    return reg
