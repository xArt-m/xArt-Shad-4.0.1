"""Art Mother: persistent conversation and a real application-tool router.

There is no llama.cpp/GGUF runtime in this repository.  This module therefore
never pretends that a model answered.  It provides two honest capabilities:
natural, small local replies for casual Persian/English messages, and deterministic
commands which call the actual xArt bridge.  A future GGUF engine can be added
behind the same interface without changing the UI or the sending ledger.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import shutil
import time
import uuid
import zipfile
from typing import Any

from . import store
from .ledger import Ledger, text_identifier
from .util import friendly_error, redact


CASUAL = {
    "خوبی": "خوبم، ممنون. چطور می‌تونم کمکت کنم؟",
    "چطوری": "خوبم، ممنون. تو چطوری؟",
    "چه خبر": "خبر خاصی نیست؛ من اینجام و آمادهٔ کمکت هستم.",
    "چیکار": "دارم آمادهٔ کمکت می‌شم. چه کاری از دستم برمیاد؟",
    "کی هستی": "من Art Mother، دستیار محلی xArt Shad هستم.",
    "اسمت": "اسمم Art Mother هست.",
    "چه کارهایی": "می‌تونم حساب‌ها، مخاطبین، متن‌ها، کمپین‌ها و آمار واقعی برنامه را بررسی و مدیریت کنم.",
    "hello": "Hello! How can I help you with xArt Shad?",
    "how are you": "I'm doing well, thanks. How can I help?",
    "what can you do": "I can help manage your Shad accounts, contacts, campaigns and real reports.",
}

QUICK_COMMANDS = [
    {"category": "accounts", "id": "accounts.list", "label": "نمایش حساب‌ها", "icon": "accounts"},
    {"category": "accounts", "id": "accounts.active", "label": "حساب فعال", "icon": "active"},
    {"category": "accounts", "id": "accounts.second", "label": "باز کردن اکانت دوم", "icon": "switch"},
    {"category": "accounts", "id": "accounts.profile", "label": "اطلاعات پروفایل", "icon": "profile"},
    {"category": "texts", "id": "texts.main", "label": "متن اصلی", "icon": "text"},
    {"category": "texts", "id": "texts.verify", "label": "متن تأیید", "icon": "text"},
    {"category": "stats", "id": "stats.refresh", "label": "به‌روزرسانی وضعیت و آمار با AI", "icon": "refresh"},
    {"category": "stats", "id": "stats.report", "label": "ساخت گزارش دقیق", "icon": "report"},
    {"category": "stats", "id": "stats.remaining", "label": "مخاطبان باقی‌مانده", "icon": "people"},
    {"category": "send", "id": "send.prepare_main", "label": "آماده‌سازی متن اصلی", "icon": "send"},
    {"category": "send", "id": "send.prepare_verify", "label": "آماده‌سازی متن تأیید", "icon": "verified"},
    {"category": "send", "id": "send.cancel", "label": "توقف عملیات", "icon": "stop"},
    {"category": "send", "id": "send.resume", "label": "ادامه از وضعیت قبلی", "icon": "resume"},
    {"category": "memory", "id": "memory.show", "label": "حافظه و زمینه", "icon": "memory"},
    {"category": "model", "id": "model.status", "label": "وضعیت مدل", "icon": "model"},
    {"category": "files", "id": "files.list", "label": "فایل‌های انتخاب‌شده", "icon": "file"},
]

# Methods are an allowlist, never a string supplied by the chat model.
TOOL_METHODS = {
    "list_accounts", "set_active", "rename_account", "restore_session", "get_profile", "get_contacts",
    "get_texts", "save_message", "save_template", "get_settings", "report",
    "job_prepare", "job_start", "job_status", "job_cancel", "job_resume",
    "campaign_status", "ai_refresh", "recovery_status", "logout", "send_test",
}

SENSITIVE_LABEL = re.compile(
    r"(password|passwd|passcode|one[ -]?time|otp|verification code|login code|session key|private key|"
    r"رمز عبور|رمز دومرحله|کد ورود|کد تأیید|کد یکبار|کد یک‌بار|توکن نشست)",
    re.IGNORECASE,
)
SECRET_ASSIGNMENT = re.compile(r"(?i)(password|passwd|otp|token|secret|private_key|session)\s*[:=]\s*\S+")


def _contains_secret(value: str) -> bool:
    if SECRET_ASSIGNMENT.search(value):
        return True
    if SENSITIVE_LABEL.search(value) and re.search(r"\d{4,}|[A-Za-z0-9+/_-]{20,}", value):
        return True
    return False


def _scrub_text(value: str) -> str:
    """Remove credential-like assignments before a selected file is indexed."""
    text = str(value or "")
    text = SECRET_ASSIGNMENT.sub(lambda m: m.group(0).split(":", 1)[0].split("=", 1)[0] + "=[redacted]", text)
    text = re.sub(r"(?i)(رمز عبور|رمز دومرحله|کد ورود|کد تأیید|کد یکبار|کد یک‌بار)(\s*[:：]\s*)\S+", r"\1\2[redacted]", text)
    return text


def _normal(value: str) -> str:
    value = str(value or "").lower()
    value = value.replace("ي", "ی").replace("ك", "ک").replace("‌", " ")
    return re.sub(r"\s+", " ", value).strip()


def _has(value: str, *words: str) -> bool:
    value = _normal(value)
    return any(_normal(word) in value for word in words)


def _json_safe(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


class ArtMother:
    def __init__(self, bridge: Any, ledger: Ledger):
        self.bridge = bridge
        self.ledger = ledger
        self._lock = __import__("threading").RLock()
        self._pending: dict[str, dict[str, Any]] = {}
        self.engine = None  # optional future inference engine; never simulated

    # ---------------------------------------------------------------- storage
    def _read(self) -> dict[str, Any]:
        value = store.jload("ai_conversations.json", {})
        return value if isinstance(value, dict) else {}

    def _write(self, value: dict[str, Any]) -> None:
        store.jsave("ai_conversations.json", value)

    def _new_conversation(self, account: str = "") -> dict[str, Any]:
        now = int(time.time())
        cid = uuid.uuid4().hex
        conversation = {
            "id": cid,
            "title": "مکالمهٔ جدید",
            "created_at": now,
            "updated_at": now,
            "account": account,
            "campaign_id": "",
            "messages": [],
        }
        data = self._read()
        data[cid] = conversation
        self._write(data)
        return conversation

    def _get(self, cid: str | None, account: str = "") -> dict[str, Any]:
        data = self._read()
        if cid and cid in data:
            return data[cid]
        if not cid:
            candidates = sorted(data.values(), key=lambda x: x.get("updated_at", 0), reverse=True)
            for candidate in candidates:
                if not account or candidate.get("account", "") in ("", account):
                    return candidate
        return self._new_conversation(account)

    def _save(self, conversation: dict[str, Any]) -> None:
        with self._lock:
            data = self._read()
            conversation["updated_at"] = int(time.time())
            data[conversation["id"]] = conversation
            self._write(data)

    @staticmethod
    def _message(role: str, content: str, **extra: Any) -> dict[str, Any]:
        return {"role": role, "content": content, "at": int(time.time()), **extra}

    def list_conversations(self) -> list[dict[str, Any]]:
        data = self._read()
        return [
            {k: v for k, v in item.items() if k != "messages"}
            | {"message_count": len(item.get("messages", []))}
            for item in sorted(data.values(), key=lambda x: x.get("updated_at", 0), reverse=True)
        ]

    def conversation(self, cid: str | None = None, account: str = "") -> dict[str, Any]:
        return _json_safe(self._get(cid, account))

    def new_conversation(self, account: str = "") -> dict[str, Any]:
        return _json_safe(self._new_conversation(account))

    def clear_conversation(self, cid: str) -> dict[str, Any]:
        data = self._read()
        if cid in data:
            data[cid]["messages"] = []
            data[cid]["updated_at"] = int(time.time())
            self._write(data)
        return self.conversation(cid)

    # ---------------------------------------------------------------- status / memory
    def quick_commands(self) -> list[dict[str, Any]]:
        return _json_safe(QUICK_COMMANDS)

    def status(self) -> dict[str, Any]:
        models = self._read_files().get("models", [])
        loaded = bool(self.engine is not None and getattr(self.engine, "loaded", False))
        return {
            "name": "Art Mother",
            "engine": "local-tool-router" if self.engine is None else type(self.engine).__name__,
            "model_loaded": loaded,
            "gguf_available": loaded,
            "gguf_registered": bool(models),
            "models": models,
            "tools": sorted(TOOL_METHODS),
            "note": "بدون موتور llama.cpp/GGUF در این سورس؛ پاسخ‌های محلی و ابزارهای واقعی برنامه فعال‌اند.",
        }

    def memory(self, cid: str | None = None, account: str = "") -> dict[str, Any]:
        conversation = self._get(cid, account)
        acc = conversation.get("account") or account or store.get_state("last_account", "")
        stats = None
        if acc:
            try:
                stats = self.bridge.m_campaign_status({"account": acc})
            except Exception:
                stats = None
        return {
            "account": acc,
            "campaign_id": conversation.get("campaign_id", ""),
            "last_messages": conversation.get("messages", [])[-8:],
            "recent_operations": store.history_tail(8),
            "campaign": stats,
            "registered_files": self._read_files().get("files", []),
            "note": "اطلاعات احراز هویت در حافظه مکالمه ذخیره نمی‌شود.",
        }

    # ---------------------------------------------------------------- tool execution
    def _tool(self, method: str, args: dict[str, Any] | None = None) -> Any:
        if method not in TOOL_METHODS:
            raise ValueError("این ابزار در اجازه‌نامهٔ چت نیست.")
        fn = getattr(self.bridge, "m_" + method, None)
        if fn is None:
            raise RuntimeError("ابزار %s در هسته فعال نیست." % method)
        return fn(args or {})

    @staticmethod
    def _account_name(account: str) -> str:
        registry = store.acc_registry().get(account, {})
        return registry.get("name") or account

    def _accounts_reply(self) -> tuple[str, dict[str, Any], list[str]]:
        data = self._tool("list_accounts")
        accounts = data.get("accounts", [])
        if not accounts:
            return "هنوز حسابی ذخیره نشده است.", data, ["list_accounts"]
        lines = []
        for item in accounts:
            state = "متصل" if item.get("connected") else "نشست ذخیره‌شده"
            lines.append("• %s (%s) — %s" % (self._account_name(item["account"]), item["account"], state))
        return "حساب‌های واقعی برنامه:\n" + "\n".join(lines), data, ["list_accounts"]

    def _stats_reply(self, account: str, refresh: bool = False, campaign_id: str = "") -> tuple[str, dict[str, Any], list[str]]:
        method = "ai_refresh" if refresh else "campaign_status"
        args = {"account": account, "refresh": refresh} if refresh else {"account": account}
        if campaign_id:
            args["campaign_id"] = campaign_id
        data = self._tool(method, args)
        reply = (
            "آمار واقعی کمپین:\n"
            "• متن اصلی موفق: {sent}\n• باقی‌مانده برای بررسی: {remaining}\n"
            "• تأیید ثبت‌شده: {confirmed}\n• در انتظار تأیید: {waiting}\n"
            "• وضعیت نامشخص: {unknown}"
        ).format(
            sent=data.get("announce_sent", 0), remaining=data.get("announce_remaining", 0),
            confirmed=data.get("announce_confirmed", 0), waiting=data.get("waiting_confirmation", 0),
            unknown=data.get("announce_counts", {}).get("Unknown", 0),
        )
        if refresh:
            reply += "\nمخاطبین دوباره از شاد خوانده شدند."
        return reply, data, [method]

    def _prepare_send(self, kind: str, account: str, audience: list[str] | None = None,
                      audience_mode: str = "all") -> tuple[str, dict[str, Any], list[str], dict[str, Any] | None]:
        if not account:
            raise ValueError("ابتدا یک حساب انتخاب کنید.")
        data = self._tool("job_prepare", {
            "kind": kind, "accounts": [account], "limit": 0,
            "audience": audience or [], "audience_mode": audience_mode,
        })
        total = int(data.get("total", 0))
        if total == 0:
            return "برای این عملیات مخاطب واجد شرایطی پیدا نشد؛ هیچ پیامی ارسال نشد.", data, ["job_prepare"], None
        pending = {
            "id": uuid.uuid4().hex,
            "method": "job_start",
            "args": {"token": data["token"]},
            "label": "شروع ارسال %s (%d پیام)" % ("اصلی" if kind == "announce" else "تأیید", total),
        }
        self._pending[pending["id"]] = pending
        reply = "پیش‌نمایش واقعی آماده شد: %d پیام. قبل از شروع، متن و فهرست گیرندگان را تأیید کنید." % total
        return reply, {"preview": data, "pending_action": pending}, ["job_prepare"], pending

    def _execute(self, command: str, message: str, account: str, conversation: dict[str, Any]) -> dict[str, Any]:
        """Map natural language/quick-command IDs to real bridge operations."""
        cmd = _normal(command)
        msg = _normal(message)
        accounts = self._tool("list_accounts").get("accounts", [])
        if not account and accounts:
            account = str(accounts[0]["account"])
        needs_account = command.startswith(("accounts.", "stats.", "send.", "texts.")) or any(
            x in msg for x in ("حساب", "اکانت", "ارسال", "آمار", "مخاطب")
        )
        if not account and needs_account:
            return {"reply": "ابتدا یک حساب وارد کنید.", "tools": ["list_accounts"], "data": {"accounts": accounts}}

        # Casual conversation must never enter the tool registry.  An explicit
        # quick-command ID is an instruction, not a casual message.
        if not command and not any(x in msg for x in ("حساب", "اکانت", "ارسال", "آمار", "گزارش", "متن", "مخاطب", "کمپین", "حافظه", "مدل", "فایل", "بررسی", "اصلی", "تأیید")):
            return {"reply": self._casual_reply(message), "tools": [], "data": {}}

        if _has(cmd, "accounts.list") or (_has(msg, "اکانت", "نشون") or _has(msg, "حساب", "نمایش") and "لیست" in msg):
            reply, data, tools = self._accounts_reply()
            return {"reply": reply, "data": data, "tools": tools}
        if _has(cmd, "accounts.active") or _has(msg, "حساب فعال", "اکانت فعال"):
            active = store.get_state("last_account", "")
            return {"reply": "حساب فعال: %s" % (self._account_name(active) if active else "هیچ‌کدام"), "data": {"account": active}, "tools": ["list_accounts"]}
        if _has(cmd, "accounts.second") or _has(msg, "اکانت دوم", "حساب دوم", "برو داخل اکانت"):
            if len(accounts) < 2:
                return {"reply": "اکانت دومی ذخیره نشده است.", "data": {"accounts": accounts}, "tools": ["list_accounts"]}
            selected = str(accounts[1]["account"])
            self._tool("set_active", {"account": selected})
            conversation["account"] = selected
            return {"reply": "اکانت دوم انتخاب شد: %s" % self._account_name(selected), "data": {"account": selected}, "tools": ["set_active"]}
        if _has(cmd, "accounts.rename") or _has(msg, "تغییر نام", "اسم اکانت", "نام اکانت"):
            match = re.search(r"(?:به|به‌)\\s+(.+)$", message)
            new_name = match.group(1).strip() if match else ""
            if not new_name:
                return {"reply": "اسم محلی جدید را بعد از «به» بنویسید؛ نام پروفایل شاد تغییر نمی‌کند.", "data": {"needs_input": True}, "tools": []}
            data = self._tool("rename_account", {"account": account, "name": new_name})
            return {"reply": "نام محلی حساب به «%s» تغییر کرد؛ پروفایل دورن شاد دست‌نخورده ماند." % new_name, "data": data, "tools": ["rename_account"]}
        if _has(msg, "اضافه", "جدید") and _has(msg, "اکانت", "حساب"):
            return {"reply": "برای افزودن حساب، صفحهٔ حساب‌ها را باز کنید و شماره را از مسیر رسمی ورود وارد کنید.", "data": {"navigation": "accounts"}, "tools": ["list_accounts"]}
        if _has(cmd, "accounts.profile") or _has(msg, "اطلاعات پروفایل", "بیوگرافی", "پروفایل"):
            if _has(msg, "بیوگرافی", "تغییر", "عوض"):
                return {"reply": "تغییر پروفایل از راه API فعلی تأیید نشده است؛ هیچ تغییری انجام نشد.", "data": {"supported": False}, "tools": []}
            data = self._tool("get_profile", {"account": account})
            data["phone"] = "****" + str(data.get("phone", ""))[-4:]
            return {"reply": "پروفایل واقعی حساب %s را خواندم." % self._account_name(account), "data": data, "tools": ["get_profile"]}
        if _has(cmd, "texts.main") or _has(msg, "متن اصلی"):
            data = self._tool("get_texts")
            return {"reply": "متن اصلی ذخیره‌شده را خواندم.", "data": data, "tools": ["get_texts"]}
        if _has(cmd, "texts.verify") or _has(msg, "متن تأیید"):
            data = self._tool("get_texts")
            return {"reply": "متن تأیید ذخیره‌شده را خواندم.", "data": data, "tools": ["get_texts"]}
        if _has(cmd, "stats.refresh") or _has(msg, "به‌روزرسانی", "آپدیت", "آمار با"):
            reply, data, tools = self._stats_reply(account, refresh=True, campaign_id=conversation.get("campaign_id", ""))
            conversation["campaign_id"] = data.get("campaign", {}).get("id", "")
            return {"reply": reply, "data": data, "tools": tools}
        if _has(cmd, "stats.remaining") or _has(msg, "باقی‌مانده", "باقی مونده"):
            reply, data, tools = self._stats_reply(account, refresh=False, campaign_id=conversation.get("campaign_id", ""))
            remaining_rows = [r for r in data.get("recipients", []) if r.get("announce_status") in ("Pending", "Failed")]
            listing = "\n".join("• %s (%s)" % (r.get("name") or r.get("guid"), r.get("guid")) for r in remaining_rows[:12])
            return {"reply": reply + ("\n" + listing if listing else "\nمورد باقی‌مانده‌ای نیست."), "data": data, "tools": tools}
        if _has(cmd, "stats.report") or _has(msg, "گزارش دقیق", "ساخت گزارش"):
            report = self._tool("report")
            stats = self._tool("campaign_status", {"account": account, "campaign_id": conversation.get("campaign_id", "")})
            if stats.get("campaign", {}).get("id"):
                conversation["campaign_id"] = stats["campaign"]["id"]
            return {"reply": "گزارش واقعی از دیتابیس و سوابق عملیات ساخته شد.", "data": {"report": report, "campaign": stats}, "tools": ["report", "campaign_status"]}
        if _has(cmd, "send.prepare_main") or _has(msg, "آماده‌سازی ارسال", "پیش‌نمایش ارسال", "شروع ارسال") and "تأیید" not in msg:
            reply, data, tools, pending = self._prepare_send("announce", account)
            return {"reply": reply, "data": data, "tools": tools, "pending_action": pending, "requires_confirmation": bool(pending)}
        if _has(cmd, "send.prepare_verify") or _has(msg, "ارسال تأیید", "آماده‌سازی تأیید"):
            reply, data, tools, pending = self._prepare_send("verify", account)
            return {"reply": reply, "data": data, "tools": tools, "pending_action": pending, "requires_confirmation": bool(pending)}
        if _has(cmd, "send.cancel") or _has(msg, "توقف", "لغو عملیات"):
            data = self._tool("job_cancel")
            return {"reply": "درخواست توقف به موتور ارسال ارسال شد؛ تلاش‌های در حال انجام نتیجهٔ واقعی خود را ثبت می‌کنند.", "data": data, "tools": ["job_cancel"]}
        if _has(cmd, "send.resume") or _has(msg, "ادامه عملیات", "ادامه از"):
            data = self._tool("job_resume", {"job_id": conversation.get("job_id", ""), "confirm": False})
            pending = None
            if data.get("token"):
                pending = {"id": uuid.uuid4().hex, "method": "job_start", "args": {"token": data["token"]},
                           "label": "ادامه عملیات (%d پیام)" % data.get("total", 0)}
                self._pending[pending["id"]] = pending
            return {"reply": "فقط موارد واجد شرایط برای ادامه آماده شدند؛ وضعیت‌های نامشخص حذف شدند.", "data": data, "tools": ["job_resume"], "pending_action": pending, "requires_confirmation": bool(pending)}
        if _has(cmd, "memory.show") or _has(msg, "حافظه", "زمینه مکالمه"):
            data = self.memory(conversation["id"], account)
            return {"reply": "زمینهٔ فعال و آخرین عملیات واقعی را خواندم.", "data": data, "tools": []}
        if _has(cmd, "model.status") or _has(msg, "مدل", "gguf", "llama"):
            data = self.status()
            return {"reply": data["note"], "data": data, "tools": []}
        if _has(msg, "فایل", "فایل‌های انتخاب"):
            if _has(msg, "پاک", "حذف", "غیرفعال"):
                files = self._read_files()
                removed = []
                for kind, items in files.items():
                    for item in items:
                        if kind != "model" or _has(msg, "مدل", "gguf"):
                            self._remove_selected("model" if kind == "model" else "file", str(item.get("id", "")))
                            removed.append("%s:%s" % (kind, item.get("id", "")))
                return {"reply": "دسترسی فایل‌های انتخاب‌شده حذف شد: %s" % ", ".join(removed), "data": {"removed": removed}, "tools": []}
            data = self._read_files()
            return {"reply": "فایل‌های صریحاً انتخاب‌شده را نشان می‌دهم.", "data": data, "tools": []}
        if _has(msg, "خروج", "حذف اکانت"):
            pending = {"id": uuid.uuid4().hex, "method": "logout", "args": {"account": account, "terminate_remote": False},
                       "label": "خروج و حذف نشست %s" % account}
            self._pending[pending["id"]] = pending
            return {"reply": "این عملیات نشست و داده‌های محلی حساب را حذف می‌کند. برای ادامه تأیید شما لازم است.", "data": {}, "tools": [], "pending_action": pending, "requires_confirmation": True}
        return {"reply": "منظور دستور را نفهمیدم. می‌توانید یکی از دستورهای آماده را انتخاب کنید یا وضعیت حساب/آمار را بپرسید.", "data": {}, "tools": []}

    @staticmethod
    def _casual_reply(message: str) -> str:
        normalized = _normal(message)
        for key, reply in CASUAL.items():
            if _normal(key) in normalized:
                return reply
        if re.search(r"[\u0600-\u06ff]", message):
            return "من اینجا هستم. می‌تونید دربارهٔ حساب‌ها، ارسال‌ها یا آمار واقعی برنامه بپرسید."
        return "I'm here. Ask me about your Shad accounts, campaigns, or real reports."

    # ---------------------------------------------------------------- chat persistence
    def chat(self, message: str, cid: str | None = None, account: str = "", command: str = "") -> dict[str, Any]:
        raw = str(message or "").strip()
        if not raw and not command:
            raise ValueError("پیام خالی است.")
        if _contains_secret(raw):
            # Do not even persist the sensitive user text.
            return {
                "reply": "برای حفظ حریم خصوصی، رمز/کد/توکن را در چت ننویسید. این پیام ذخیره نشد؛ از مسیر رسمی ورود استفاده کنید.",
                "conversation_id": cid or "", "stored": False, "sensitive": True, "tools": [], "data": {},
            }
        with self._lock:
            conversation = self._get(cid, account)
            if account:
                conversation["account"] = account
            conversation.setdefault("messages", []).append(self._message("user", raw))
            try:
                if command:
                    result = self._execute(command, raw, conversation.get("account", account), conversation)
                else:
                    result = self._execute("", raw, conversation.get("account", account), conversation)
                reply = str(result.get("reply") or "عملیاتی انجام نشد.")
                assistant = self._message("assistant", reply, tools=result.get("tools", []))
                conversation["messages"].append(assistant)
                if result.get("pending_action"):
                    conversation["pending_action"] = result["pending_action"]
                elif conversation.get("pending_action") and not result.get("requires_confirmation"):
                    conversation.pop("pending_action", None)
                self._save(conversation)
                return {
                    "reply": reply,
                    "conversation_id": conversation["id"],
                    "conversation": _json_safe(conversation),
                    "tools": result.get("tools", []),
                    "data": _json_safe(result.get("data", {})),
                    "requires_confirmation": bool(result.get("requires_confirmation")),
                    "pending_action": _json_safe(result.get("pending_action")),
                    "engine": self.status()["engine"],
                    "stored": True,
                }
            except Exception as exc:
                # Return the real error as an assistant message, never a fake
                # success or a fabricated statistics response.
                error = redact(friendly_error(exc), 500)
                conversation["messages"].append(self._message("assistant", "خطا: " + error, error=True))
                self._save(conversation)
                return {
                    "reply": "خطا: " + error, "conversation_id": conversation["id"],
                    "conversation": _json_safe(conversation), "error": error, "tools": [], "data": {},
                    "requires_confirmation": False, "stored": True,
                }

    def confirm(self, cid: str, action_id: str, confirmed: bool = True) -> dict[str, Any]:
        conversation = self._get(cid)
        pending = self._pending.get(action_id) or conversation.get("pending_action")
        if not pending or pending.get("id") != action_id:
            raise ValueError("درخواست تأیید منقضی یا نامعتبر است.")
        if not confirmed:
            conversation.pop("pending_action", None)
            self._save(conversation)
            self._pending.pop(action_id, None)
            return {"confirmed": False, "executed": False}
        method = pending.get("method")
        if method not in TOOL_METHODS:
            raise ValueError("عملیات مجاز نیست.")
        # This is the only path which can turn a chat preview into an action.
        data = self._tool(method, pending.get("args", {}))
        conversation.pop("pending_action", None)
        self._save(conversation)
        self._pending.pop(action_id, None)
        conversation["messages"].append(self._message("assistant", "عملیات تأییدشده با نتیجهٔ واقعی اجرا شد.", tools=[method]))
        self._save(conversation)
        return {"confirmed": True, "executed": True, "method": method, "data": _json_safe(data)}

    # ---------------------------------------------------------------- selected files/models
    def _files_path(self) -> str:
        return store.p("ai_files.json")

    def _read_files(self) -> dict[str, Any]:
        data = store.jload("ai_files.json", {})
        return data if isinstance(data, dict) else {"files": [], "models": []}

    def _write_files(self, data: dict[str, Any]) -> None:
        store.jsave("ai_files.json", data)

    def register_file(self, path: str, kind: str = "") -> dict[str, Any]:
        if not path or not os.path.isfile(path):
            raise ValueError("فایل انتخاب‌شده در دسترس نیست.")
        extension = os.path.splitext(path)[1].lower().lstrip(".")
        kind = (kind or extension).lower()
        allowed = {"gguf", "txt", "json", "csv", "pdf", "zip"}
        if kind not in allowed:
            raise ValueError("فرمت پشتیبانی نمی‌شود: %s" % kind)
        size = os.path.getsize(path)
        if size <= 0:
            raise ValueError("فایل خالی است.")
        file_id = uuid.uuid4().hex
        item: dict[str, Any] = {
            "id": file_id, "name": os.path.basename(path), "kind": kind, "size": size,
            "source_path": path, "registered_at": int(time.time()), "loaded": False,
        }
        if kind == "gguf":
            with open(path, "rb") as handle:
                magic = handle.read(4)
            if magic != b"GGUF":
                raise ValueError("ساختار GGUF معتبر نیست.")
            item["sha256"] = self._hash_file(path)
            item["status"] = "validated_not_loaded"
            item["error"] = "موتور llama.cpp در این build وجود ندارد؛ مدل بارگذاری نشد."
        elif kind in ("txt", "json", "csv", "pdf"):
            if size > 4 * 1024 * 1024:
                raise ValueError("برای استخراج متن، فایل باید کمتر از ۴ مگابایت باشد.")
            text = self._extract_text(path, kind)
            item["text"] = redact(_scrub_text(text), 200000)
            item["status"] = "indexed"
        elif kind == "zip":
            if not zipfile.is_zipfile(path):
                raise ValueError("فایل پشتیبان ZIP معتبر نیست.")
            with zipfile.ZipFile(path) as archive:
                item["entries"] = archive.namelist()[:100]
            item["status"] = "validated"
        data = self._read_files()
        data.setdefault("files", []).append(item)
        if kind == "gguf":
            data.setdefault("models", []).append({k: v for k, v in item.items() if k != "text"})
        self._write_files(data)
        # The text copy is inside app-private storage; the original SAF path is
        # metadata only and is never scanned by the assistant.
        return _json_safe(item)

    def _remove_selected(self, kind: str, file_id: str) -> None:
        data = self._read_files()
        for key in ("files", "models"):
            data[key] = [item for item in data.get(key, []) if str(item.get("id", "")) != file_id]
        if kind == "file":
            # The original user file is never modified or deleted.
            for item in data.get("files", []):
                item["source_path"] = "removed_after_user_request"
        self._write_files(data)

    @staticmethod
    def _hash_file(path: str) -> str:
        digest = hashlib.sha256()
        with open(path, "rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()

    @staticmethod
    def _extract_text(path: str, kind: str) -> str:
        if kind in ("txt", "json", "csv"):
            with open(path, "r", encoding="utf-8-sig") as handle:
                raw = handle.read()
            if kind == "json":
                value = json.loads(raw)
                return json.dumps(value, ensure_ascii=False, indent=2)
            if kind == "csv":
                rows = list(csv.reader(io.StringIO(raw)))
                return "\n".join(",".join(row) for row in rows[:1000])
            return raw
        if kind == "pdf":
            try:
                from pypdf import PdfReader
            except ImportError:
                try:
                    from PyPDF2 import PdfReader
                except ImportError as exc:
                    raise RuntimeError("خوانش PDF به کتابخانهٔ pypdf نیاز دارد؛ فایل ایندکس نشد.") from exc
            reader = PdfReader(path)
            return "\n".join((page.extract_text() or "") for page in reader.pages[:100])
        raise ValueError("فرمت ناشناخته")

    def read_selected_file(self, file_id: str, query: str = "") -> dict[str, Any]:
        data = self._read_files()
        item = next((x for x in data.get("files", []) if x.get("id") == file_id), None)
        if item is None:
            raise ValueError("فایل انتخاب‌شده پیدا نشد.")
        text = item.get("text", "")
        if query:
            index = text.lower().find(query.lower())
            if index < 0:
                return {**item, "text": "", "match": False}
            text = text[max(0, index - 300): index + len(query) + 700]
        return {**item, "text": redact(_scrub_text(text), 100000), "match": bool(query)}

    # ---------------------------------------------------------------- reply analysis
    def analyze_reply(self, text: str, recipient: str = "", campaign_id: str = "") -> dict[str, Any]:
        raw = str(text or "").strip()
        if _contains_secret(raw):
            return {"category": "sensitive", "requires_review": True, "suggested_status": "Unknown",
                    "action": "use_official_auth", "confidence": 1.0}
        normalized = _normal(raw)
        context = bool(recipient and campaign_id)
        stop_words = ("stop", "unsubscribe", "don't message", "لغو", "توقف", "دیگر پیام", "نمی‌خواهم", "نمیخواهم")
        confirm_words = ("yes", "confirm", "درست است", "تأیید می‌کنم", "تایید", "بله")
        if any(word in normalized for word in stop_words):
            category = "stop_requested"
            confidence = 0.9 if context else 0.55
        elif any(word in normalized for word in confirm_words):
            category = "confirmation_candidate" if context else "needs_review"
            confidence = 0.75 if context else 0.35
        elif re.search(r"[?؟]", raw) or any(word in normalized for word in ("how", "چه", "چرا", "چطور")):
            category = "unrelated_or_question"
            confidence = 0.65
        else:
            category = "needs_review"
            confidence = 0.25
        return {
            "category": category,
            "requires_review": True,
            "suggested_status": "Confirmed" if category == "confirmation_candidate" else "Unknown",
            "action": "review_before_database_update",
            "confidence": confidence,
            "context_matched": context,
            "note": "تغییر وضعیت بدون بررسی کاربر انجام نمی‌شود؛ رمز و کد از مسیر رسمی مدیریت شود.",
        }

    def apply_reply(self, text: str, recipient: str, campaign_id: str, confirmed: bool = False,
                    account: str = "", operation: str = "announce", verify_campaign_id: str = "",
                    text_id: str = "") -> dict[str, Any]:
        analysis = self.analyze_reply(text, recipient, campaign_id)
        if not confirmed:
            return {"applied": False, "analysis": analysis, "note": "برای ثبت تأیید، بررسی صریح کاربر لازم است."}
        if analysis["category"] != "confirmation_candidate" or not recipient or not campaign_id:
            return {"applied": False, "analysis": analysis, "note": "شواهد کافی یا زمینهٔ کمپین برای تأیید وجود ندارد."}
        if not account:
            return {"applied": False, "analysis": analysis, "note": "حساب کمپین مشخص نیست."}
        operation = str(operation or "announce")
        if operation not in ("announce", "verify"):
            return {"applied": False, "analysis": analysis, "note": "مرحلهٔ تأیید نامعتبر است."}
        # A keyword alone never changes the database.  This path requires the
        # caller's explicit confirmation plus matching account/campaign/recipient
        # context, and stores a reviewable evidence excerpt.
        parent = self.ledger.get_campaign(campaign_id)
        if parent is None or parent["account"] != account:
            return {"applied": False, "analysis": analysis, "note": "کمپین و حساب مطابقت ندارند."}
        text_id = text_id or parent["text_id"]
        try:
            row = self.ledger.record_confirmation(
                account, campaign_id, recipient, text_id, operation=operation,
                evidence=redact(text, 500), status="Confirmed",
                verify_campaign_id=verify_campaign_id or None,
            )
        except ValueError as exc:
            return {"applied": False, "analysis": analysis, "note": friendly_error(exc)}
        return {"applied": True, "analysis": analysis, "confirmation": _json_safe(row),
                "note": "تأیید صریح کاربر با زمینهٔ کمپین ثبت شد."}
