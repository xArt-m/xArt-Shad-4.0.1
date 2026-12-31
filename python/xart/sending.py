"""Sending planner and execution service.

This module is intentionally independent from Flutter and from the native
bridge.  The bridge supplies darkob client factories and per-account locks;
all durable recipient state lives in :mod:`xart.ledger`.
"""
from __future__ import annotations

import asyncio
import json
import os
import random
import re
import secrets
import threading
import time
from typing import Any, Awaitable, Callable

from . import store
from .ledger import (
    CONFIRMED,
    FAILED,
    PENDING,
    RESTRICTED,
    SENT,
    SKIPPED,
    SUCCESS_STATUSES,
    UNKNOWN,
    UNREACHABLE,
    Ledger,
    campaign_identifier,
    idempotency_key,
    text_identifier,
)
from .util import (
    DEFAULTS,
    PHONE_TOKENS,
    PROFILES,
    fmt_phone,
    friendly_error,
    is_restriction,
    md5_8,
    redact,
    uname,
)


class JobState:
    def __init__(self, job_id: str, plan: list[dict[str, Any]], *, status: str = "running",
                 result: dict[str, Any] | None = None, resume_of: str | None = None):
        self.job_id = job_id
        self.plan = plan
        self.status = status
        self.acc_index = 0
        self.cur_acc = ""
        self.cur_tag = ""
        self.total = sum(len(p.get("items", [])) for p in plan)
        self.ok = int((result or {}).get("ok", 0))
        self.fail = int((result or {}).get("fail", 0))
        self.unknown = int((result or {}).get("unknown", 0))
        self.skipped = int((result or {}).get("skipped", 0))
        self.processed = int((result or {}).get("processed", 0))
        self.reason = (result or {}).get("reason", "")
        self.t0 = float((result or {}).get("t0", time.time()))
        self.stop = status in ("stopping", "stopped")
        self.log = list((result or {}).get("log", []))[-80:]
        self.profile = (result or {}).get("profile", "")
        self.last_error = (result or {}).get("last_error", "")
        self.resume_of = resume_of or (result or {}).get("resume_of")
        self.started = bool((result or {}).get("started", status == "running"))

    def add_log(self, value: str) -> None:
        self.log.append("%s %s" % (time.strftime("%H:%M:%S"), redact(value, 200)))
        self.log = self.log[-80:]

    def result_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "ok": self.ok,
            "fail": self.fail,
            "unknown": self.unknown,
            "skipped": self.skipped,
            "processed": self.processed,
            "total": self.total,
            "reason": self.reason,
            "t0": self.t0,
            "log": self.log,
            "profile": self.profile,
            "last_error": self.last_error,
            "resume_of": self.resume_of,
            "started": self.started,
        }

    def snapshot(self) -> dict[str, Any]:
        elapsed = max(time.time() - self.t0, 0.1)
        rate = self.processed / elapsed
        left = max(self.total - self.processed, 0)
        eta = int(left / rate / 60) + 1 if rate > 0 and left > 0 and self.status == "running" else 0
        return {
            "job_id": self.job_id,
            "status": self.status,
            "total": self.total,
            "ok": self.ok,
            "fail": self.fail,
            "unknown": self.unknown,
            "skipped": self.skipped,
            "processed": self.processed,
            "left": left,
            "rate": round(rate, 2),
            "eta_min": eta,
            "acc": self.cur_acc,
            "acc_index": self.acc_index,
            "acc_count": len(self.plan),
            "tag": self.cur_tag,
            "reason": self.reason,
            "profile": self.profile,
            "log": self.log[-25:],
            "last_error": self.last_error,
            "resume_of": self.resume_of,
            "can_resume": self.status in ("interrupted", "stopped", "error"),
            "persistent": True,
        }


class SendResultError(RuntimeError):
    """An API returned an explicit error instead of raising an exception."""


class ApiResponseError(SendResultError):
    """A definite error payload returned by the API rather than an exception."""


class MissingApiConfirmation(SendResultError):
    """The SDK did not provide enough evidence to call the send successful."""


class SendingService:
    def __init__(
        self,
        ledger: Ledger,
        *,
        client_factory: Callable[[str], Awaitable[Any]],
        lock_factory: Callable[[str], Any],
        schedule: Callable[[Any], Any],
        record: Callable[[str, str, bool, str, str], None],
        history: Callable[[str], None],
    ):
        self.ledger = ledger
        self.client_factory = client_factory
        self.lock_factory = lock_factory
        self.schedule = schedule
        self.record = record
        self.history = history
        self._prepared: dict[str, list[dict[str, Any]]] = {}
        self._job: JobState | None = None
        self._state_lock = threading.RLock()
        self.recovery: dict[str, int] = {}

    # ------------------------------------------------------------------ legacy
    def initialise(self) -> None:
        self.migrate_legacy()
        self.recovery = self.ledger.recover_interrupted()

    def migrate_legacy(self) -> None:
        """Import every legacy sent/verify file without inventing missing text.

        The legacy eight-character hash is retained as a compatibility hint,
        never as the new idempotency identity.  If an old text body is no longer
        available, a explicitly-marked legacy campaign preserves its GUID evidence.
        """
        accounts = set(store.acc_registry())
        for name in os.listdir(store.ROOT):
            match = re.match(r"^(?:sent|ver)_(.*)_[0-9a-f]{8}\.txt$", name)
            if match:
                accounts.add(match.group(1))
        for acc in sorted(accounts):
            for kind, files, current in (
                ("announce", store.sent_files(acc), store.load_msg()),
                ("verify", store.ver_files(acc), store.load_tpl()),
            ):
                current_hash = md5_8(current)
                for legacy_hash, filename in files:
                    signature = "%s:%s:%s:%s" % (acc, kind, legacy_hash, os.path.getsize(store.p(filename)))
                    marker = "legacy-import:%s:%s" % (signature, "current" if legacy_hash == current_hash else "legacy")
                    if self.ledger.metadata_get(marker, False):
                        continue
                    if legacy_hash == current_hash:
                        campaign = self.ledger.ensure_campaign(acc, kind, current, legacy_hash)
                    else:
                        # Keep the old GUID evidence even when the old text body
                        # is no longer available; never guess or invent its text.
                        campaign = self.ledger.ensure_legacy_campaign(acc, kind, legacy_hash)
                    guids = store.read_set(filename)
                    for guid in sorted(guids):
                        if not guid:
                            continue
                        self.ledger.mark_legacy_sent(campaign, guid, operation=kind)
                    self.ledger.metadata_set(marker, True)

    # ------------------------------------------------------------------ planning
    @staticmethod
    def _guid(user: dict[str, Any]) -> str:
        return str(user.get("guid") or user.get("user_guid") or "").strip()

    @staticmethod
    def _name(user: dict[str, Any]) -> str:
        return ("%s %s" % (user.get("first_name", ""), user.get("last_name", ""))).strip() or uname(user)

    @staticmethod
    def _select_targets(users: list[dict[str, Any]], settings: dict[str, Any], use_filter: bool) -> list[dict[str, Any]]:
        out = list(users)
        days = int(settings.get("only_days", 0) or 0)
        if use_filter and days > 0:
            limit = int(time.time()) - days * 86400
            out = [u for u in out if int(u.get("last_online", 0) or 0) >= limit]
        if settings.get("order", "new") == "new":
            out.sort(key=lambda u: int(u.get("last_online", 0) or 0), reverse=True)
        else:
            out.sort(key=lambda u: (int(u.get("last_online", 0) or 0) == 0, int(u.get("last_online", 0) or 0)))
        return out

    @staticmethod
    def _fill(text: str, user: dict[str, Any], style: str) -> str:
        phone = fmt_phone(user.get("phone"), style)
        out = text
        for token in PHONE_TOKENS:
            out = out.replace(token, phone)
        return out.replace("{name}", str(user.get("first_name", "") or "").strip())

    def _legacy_announce_map(self, acc: str, audience: set[str]) -> dict[str, dict[str, Any]]:
        """Read old sent files as fallback evidence for old campaigns."""
        result: dict[str, dict[str, Any]] = {}
        for legacy_hash, filename in store.sent_files(acc):
            if audience and legacy_hash not in audience:
                continue
            for guid in store.read_set(filename):
                if guid and guid not in result:
                    result[guid] = {
                        "recipient_guid": guid,
                        "campaign_id": "legacy:%s" % legacy_hash,
                        "legacy_hash": legacy_hash,
                        "status": SENT,
                        "source": "legacy",
                    }
        return result

    def _announce_map(self, acc: str, audience: set[str]) -> dict[str, dict[str, Any]]:
        allowed_campaigns: set[str] = set()
        for campaign in self.ledger.list_campaigns(acc, "announce"):
            if not audience:
                allowed_campaigns.add(campaign["id"])
            elif audience.intersection({campaign["id"], campaign["text_id"], campaign.get("legacy_hash") or ""}):
                allowed_campaigns.add(campaign["id"])
        rows = self.ledger.list_deliveries(acc, operation="announce", limit=50000)
        result: dict[str, dict[str, Any]] = {}
        for row in rows:
            if row["status"] not in SUCCESS_STATUSES:
                continue
            if audience and row["campaign_id"] not in allowed_campaigns:
                continue
            old = result.get(row["recipient_guid"])
            if old is None or int(row.get("updated_at", 0)) >= int(old.get("updated_at", 0)):
                result[row["recipient_guid"]] = row
        # Old campaigns may not have a full text in the new database yet.
        for guid, row in self._legacy_announce_map(acc, audience).items():
            result.setdefault(guid, row)
        return result

    def _campaign_aliases(self, acc: str, audience: set[str]) -> set[str]:
        if not audience:
            return set()
        aliases: set[str] = set()
        for campaign in self.ledger.list_campaigns(acc, "announce"):
            values = {campaign["id"], campaign["text_id"], campaign.get("legacy_hash") or ""}
            if audience.intersection(values):
                aliases.add(campaign["id"])
        return aliases

    def _build_plan_for(
        self,
        acc: str,
        kind: str,
        limit: int,
        audience: set[str],
        users: list[dict[str, Any]],
        audience_mode: str = "all",
    ) -> dict[str, Any]:
        if kind not in ("announce", "verify"):
            raise ValueError("نوع عملیات نامعتبر است")
        settings = store.load_settings()
        exclusions = store.load_exclude()
        style = settings["phone_fmt"]
        text = store.load_msg() if kind == "announce" else store.load_tpl()
        legacy_hash = md5_8(text)
        campaign = self.ledger.ensure_campaign(acc, kind, text, legacy_hash)
        store.campaign_register(text)
        active = [u for u in users if not u.get("deleted", False)]
        targets = self._select_targets(active, settings, use_filter=(kind == "announce"))
        kept = [u for u in targets if not store.is_excluded(u, exclusions)]
        excluded = len(targets) - len(kept)
        info: dict[str, Any] = {
            "acc": acc,
            "contacts": len(active),
            "excluded": excluded,
            "campaign_id": campaign["id"],
            "text_id": campaign["text_id"],
            "legacy_hash": legacy_hash,
            "kind": kind,
            "invalid": 0,
            "unknown": 0,
            "restricted": 0,
            "unreachable": 0,
            "not_announced": 0,
            "audience_required": False,
        }
        items: list[dict[str, Any]] = []
        already = 0
        nophone = 0

        if kind == "verify":
            if audience_mode == "prev" and not audience:
                info["audience_required"] = True
                info.update(already=0, remaining=0, this_run=0, nophone=0, tag="tayid=%s" % legacy_hash)
                return {
                    "acc": acc, "kind": kind, "items": [], "done_file": store.ver_name(acc, text),
                    "tag": info["tag"] if "tag" in info else "tayid=%s" % legacy_hash,
                    "names": [], "info": info, "hash": legacy_hash, "campaign_id": campaign["id"],
                    "text_id": campaign["text_id"], "text": text,
                }
            announce_map = self._announce_map(acc, audience)
            info["announce_sent"] = len(announce_map)
            info["selected_campaigns"] = sorted(self._campaign_aliases(acc, audience))

        for user in kept:
            guid = self._guid(user)
            name = self._name(user)
            phone = fmt_phone(user.get("phone"), style)
            if not guid:
                info["invalid"] += 1
                # A stable synthetic reference lets the UI report invalid
                # contacts without ever calling send_message with an empty ID.
                import hashlib
                ref = "invalid:" + hashlib.sha256((name + "|" + phone).encode("utf-8")).hexdigest()[:24]
                self.ledger.ensure_recipient(campaign, ref, name=name, phone=phone, status=UNREACHABLE)
                continue
            if kind == "verify" and guid not in announce_map:
                info["not_announced"] += 1
                self.ledger.mark_skipped(campaign, guid, "announce_not_received", name=name, phone=phone)
                continue
            if kind == "verify" and not phone:
                nophone += 1
                self.ledger.mark_skipped(campaign, guid, "missing_phone_for_verification", name=name, phone=phone)
                continue

            # The old sent file is authoritative historical evidence.  Import it
            # before deciding whether this recipient is still pending.
            done_file = store.sent_name(acc, text) if kind == "announce" else store.ver_name(acc, text)
            if guid in store.read_set(done_file):
                self.ledger.mark_legacy_sent(campaign, guid, name=name, phone=phone, operation=kind)
            row = self.ledger.ensure_recipient(
                campaign,
                guid,
                name=name,
                phone=phone,
                operation=kind,
                parent_campaign_id=(announce_map[guid]["campaign_id"] if kind == "verify" else None),
                # This is an explicit fresh planning decision.  Only an
                # audience-related skip may become eligible again; a missing
                # phone or any network-ambiguous state stays excluded.
                reopen_skipped=True,
            )
            status = row["status"]
            if status in SUCCESS_STATUSES:
                already += 1
                continue
            if status == UNKNOWN:
                info["unknown"] += 1
                continue
            if status == RESTRICTED:
                info["restricted"] += 1
                continue
            if status == UNREACHABLE:
                info["unreachable"] += 1
                continue
            if status == "Sending":
                info.setdefault("in_progress", 0)
                info["in_progress"] += 1
                continue
            if status == SKIPPED:
                # ensure_recipient reopens audience skips above; any remaining
                # skip is not silently sent.
                continue
            parent = announce_map[guid]["campaign_id"] if kind == "verify" else None
            items.append({
                "guid": guid,
                "text": self._fill(text, user, style),
                "key": row["idempotency_key"],
                "campaign_id": campaign["id"],
                "parent_campaign_id": parent,
                "text_id": campaign["text_id"],
                "operation": kind,
                "recipient_name": name,
                "phone": phone,
                "eligible": True,
            })

        remaining = len(items)
        cap = int(settings.get("max_per_run", 0) or 0)
        if limit and int(limit) > 0:
            cap = min(cap, int(limit)) if cap > 0 else int(limit)
        if cap > 0:
            items = items[:cap]
        info.update(
            already=already,
            remaining=remaining,
            this_run=len(items),
            nophone=nophone,
            tag=("matn=" if kind == "announce" else "tayid=") + legacy_hash,
        )
        return {
            "acc": acc,
            "kind": kind,
            "items": items,
            "done_file": store.sent_name(acc, text) if kind == "announce" else store.ver_name(acc, text),
            "tag": info["tag"],
            "names": [self._name(u) for u in kept if self._guid(u) in {i["guid"] for i in items}],
            "info": info,
            "hash": legacy_hash,
            "campaign_id": campaign["id"],
            "text_id": campaign["text_id"],
            "text": text,
        }

    def prepare(self, accounts: list[str], kind: str, limit: int = 0, audience: list[str] | None = None,
                audience_mode: str = "all") -> dict[str, Any]:
        if kind not in ("announce", "verify"):
            raise ValueError("نوع عملیات نامعتبر است")
        accounts = [str(x) for x in accounts]
        if not accounts:
            raise ValueError("حداقل یک حساب انتخاب کنید.")
        audience_set = set(audience or [])
        plans: list[dict[str, Any]] = []
        infos: list[dict[str, Any]] = []
        for acc in accounts:
            cached = store.jload("contacts_%s.json" % acc, None)
            if not cached:
                raise RuntimeError("مخاطبین حساب %s هنوز همگام‌سازی نشده‌اند؛ ابتدا از صفحه مخاطبین بروزرسانی کنید." % acc)
            plan = self._build_plan_for(acc, kind, limit, audience_set, cached["users"], audience_mode)
            plans.append(plan)
            infos.append(plan["info"])
        token = "p" + secrets.token_hex(12)
        self._prepared[token] = plans
        # Keep the in-memory cache bounded; SQLite remains the durable copy.
        if len(self._prepared) > 20:
            self._prepared.pop(next(iter(self._prepared)), None)
        settings = store.load_settings()
        _, concurrency, delay = PROFILES[settings["profile"]]
        estimate = int(sum(len(p["items"]) for p in plans) * ((delay[0] + delay[1]) / 2.0) / concurrency / 60) + 1
        first = plans[0]
        sample = [
            {"name": item["recipient_name"], "text": item["text"]}
            for item in first["items"][:5]
        ]
        result = {
            "token": token,
            "infos": infos,
            "total": sum(len(p["items"]) for p in plans),
            "est_min": estimate,
            "profile": PROFILES[settings["profile"]][0],
            "profile_id": settings["profile"],
            "sample": sample,
            "message": first.get("text", ""),
            "kind": kind,
            "audience_mode": audience_mode,
            "requires_confirmation": True,
        }
        self.ledger.save_job(token, "prepared", plans, result)
        return result

    def _get_prepared(self, token: str) -> list[dict[str, Any]] | None:
        if token in self._prepared:
            return self._prepared[token]
        saved = self.ledger.get_job(token)
        if saved and saved["status"] == "prepared":
            self._prepared[token] = saved["plan"]
            return saved["plan"]
        return None

    def start(self, token: str) -> dict[str, Any]:
        with self._state_lock:
            if self._job is not None and self._job.status in ("running", "stopping"):
                raise RuntimeError("یک عملیات ارسال در حال اجراست.")
            plans = self._get_prepared(token)
            if plans is None:
                raise RuntimeError("پیش‌نمایش منقضی شده؛ دوباره آماده‌سازی کنید.")
            plans = [p for p in plans if p.get("items")]
            if not plans:
                raise RuntimeError("چیزی برای ارسال نیست.")
            job = JobState(token, plans)
            job.profile = PROFILES[store.load_settings()["profile"]][0]
            job.started = True
            self._job = job
            self.ledger.save_job(token, "running", plans, job.result_dict(), started=True)
            self.schedule(self.run(job))
            return {"started": True, "job_id": token}

    def status(self) -> dict[str, Any]:
        with self._state_lock:
            if self._job is not None:
                return self._job.snapshot()
        saved = self.ledger.latest_job()
        if saved is None:
            return {"status": "idle"}
        if saved["status"] == "prepared":
            return {"status": "idle"}
        return JobState(saved["id"], saved["plan"], status=saved["status"], result=saved["result"]).snapshot()

    def interrupt(self) -> dict[str, int]:
        """Stop acceptance of new work and conservatively recover in-flight rows."""
        with self._state_lock:
            job = self._job
            if job is not None and job.status in ("running", "stopping"):
                job.stop = True
                job.status = "interrupted"
                job.reason = "برنامه بسته شد؛ نتیجهٔ عملیات در حال انجام نیاز به بررسی دارد"
                self.ledger.save_job(job.job_id, job.status, job.plan, job.result_dict())
        return self.ledger.recover_interrupted()

    def cancel(self) -> dict[str, Any]:
        with self._state_lock:
            job = self._job
            if job is not None and job.status == "running":
                job.stop = True
                job.status = "stopping"
                job.reason = "لغو توسط شما"
                job.add_log("لغو شد؛ پیام‌های در حال ارسال کامل می‌شوند…")
                self.ledger.save_job(job.job_id, job.status, job.plan, job.result_dict())
            else:
                saved = self.ledger.latest_job()
                if saved and saved["status"] in ("running", "stopping"):
                    saved_result = dict(saved["result"])
                    saved_result["reason"] = "لغو توسط شما"
                    self.ledger.save_job(saved["id"], "stopping", saved["plan"], saved_result)
        return {}

    def resume(self, token: str | None = None, confirm: bool = False) -> dict[str, Any]:
        """Prepare a safe resume; Unknown/Sending are never put back in queue."""
        saved = self.ledger.get_job(token) if token else self.ledger.latest_job()
        if saved is None or saved["status"] not in ("interrupted", "stopped", "error"):
            raise RuntimeError("عملیات قابل بازیابی پیدا نشد.")
        remaining: list[dict[str, Any]] = []
        for old_plan in saved["plan"]:
            plan = dict(old_plan)
            plan["items"] = []
            done_file = old_plan.get("done_file", "")
            done = store.read_set(done_file) if done_file else set()
            campaign = self.ledger.get_campaign(old_plan.get("campaign_id", ""))
            for item in old_plan.get("items", []):
                guid = item["guid"]
                if guid in done:
                    continue
                row = self.ledger.get_delivery(item["key"])
                if row is not None and row["status"] not in (PENDING, FAILED):
                    continue
                if campaign is not None:
                    # Refresh metadata without changing a terminal state.
                    self.ledger.ensure_recipient(
                        campaign, guid, name=item.get("recipient_name", ""), phone=item.get("phone", ""),
                        operation=item["operation"], parent_campaign_id=item.get("parent_campaign_id"),
                    )
                plan["items"].append(item)
            if plan["items"]:
                remaining.append(plan)
        if not remaining:
            raise RuntimeError("مورد واجد شرایط برای ادامه پیدا نشد؛ وضعیت‌های نامشخص نیاز به بررسی دارند.")
        new_token = "r" + secrets.token_hex(12)
        self._prepared[new_token] = remaining
        preview = {
            "token": new_token,
            "resume_of": saved["id"],
            "total": sum(len(p["items"]) for p in remaining),
            "requires_confirmation": True,
            "unknown_excluded": True,
            "infos": [p["info"] for p in remaining],
        }
        self.ledger.save_job(new_token, "prepared", remaining, preview)
        if confirm:
            self.start(new_token)
            preview["started"] = True
        return preview

    # ------------------------------------------------------------------ execution
    async def run(self, job: JobState) -> None:
        settings = store.load_settings()
        try:
            for index, plan in enumerate(job.plan):
                if job.stop:
                    break
                job.acc_index = index + 1
                job.cur_acc, job.cur_tag = plan["acc"], plan.get("tag", "")
                job.add_log("حساب %s: %d پیام" % (plan["acc"], len(plan["items"])))
                self.ledger.save_job(job.job_id, job.status, job.plan, job.result_dict(), started=True)
                async with self.lock_factory(plan["acc"]):
                    try:
                        client = await self.client_factory(plan["acc"])
                    except Exception as exc:
                        job.last_error = friendly_error(exc)
                        job.reason = job.last_error
                        job.add_log("خطا در اتصال: " + job.last_error)
                        job.stop = True
                        break
                    await self._run_send(job, client, plan, settings)
                if index < len(job.plan) - 1 and not job.stop:
                    job.add_log("۱۵ ثانیه تا حساب بعدی…")
                    for _ in range(15):
                        if job.stop:
                            break
                        await asyncio.sleep(1)
            job.status = "stopped" if job.stop else "finished"
        except Exception as exc:  # keep the durable job recoverable
            job.status = "error"
            job.reason = friendly_error(exc)
            job.add_log("خطای غیرمنتظره: " + job.reason)
        finally:
            job.stop = True
            self.ledger.save_job(job.job_id, job.status, job.plan, job.result_dict())
            self.history("send ledger=%s %s ok=%d fail=%d unknown=%d baghi=%d %s" % (
                job.job_id, ",".join(p["acc"] for p in job.plan), job.ok, job.fail, job.unknown,
                max(job.total - job.processed, 0), job.reason,
            ))

    @staticmethod
    def _response_payload(result: Any) -> dict[str, Any] | None:
        """Return a safe mapping for dict and darkob Data/Event responses."""
        if isinstance(result, dict):
            return result
        if result is None:
            return None
        for method_name in ("to_clean_dict", "to_dict"):
            method = getattr(result, method_name, None)
            if not callable(method):
                continue
            try:
                value = method()
            except Exception:
                continue
            if isinstance(value, dict):
                return value
        original = getattr(result, "original_data", None)
        if isinstance(original, dict):
            return original
        return None

    @classmethod
    def _has_message_evidence(cls, payload: Any) -> bool:
        """Recognize an actual API acknowledgement, not a truthy/None return."""
        if not isinstance(payload, dict):
            return False
        if payload.get("ok") is True:
            return True
        status = str(payload.get("status") or payload.get("status_det") or "").upper()
        if status in {"OK", "SUCCESS", "SENT"}:
            return True
        for key in ("message_id", "new_message_id", "hash", "object_guid", "guid", "user_guid", "message"):
            if payload.get(key):
                return True
        for key, value in payload.items():
            if key == "client":
                continue
            if isinstance(value, dict) and cls._has_message_evidence(value):
                return True
            if isinstance(value, (list, tuple)) and any(cls._has_message_evidence(v) for v in value):
                return True
        return False

    @classmethod
    def checked_send_result(cls, result: Any) -> dict[str, Any]:
        """Validate the SDK result before any durable Sent transition."""
        payload = cls._response_payload(result)
        error = cls._explicit_api_error(payload if payload is not None else result)
        if error:
            raise ApiResponseError(error)
        if payload is None or not cls._has_message_evidence(payload):
            raise MissingApiConfirmation("پاسخ send_message تأیید ارسال را نشان نمی‌دهد؛ نتیجه نامشخص است")
        return payload

    @staticmethod
    def _explicit_api_error(result: Any) -> str | None:
        if not isinstance(result, dict):
            return None
        if result.get("ok") is False:
            return str(result.get("error") or "API returned ok=false")
        if result.get("error"):
            return str(result["error"])
        status = str(result.get("status_det") or result.get("status") or "").upper()
        if status in {"ERROR", "FAILED", "FAIL", "INVALID_INPUT", "INVALID_GUID", "NOT_FOUND"}:
            return status
        # A nested API envelope can carry the actual status under data.
        nested = result.get("data")
        if isinstance(nested, dict) and nested is not result:
            return SendingService._explicit_api_error(nested)
        return None

    @staticmethod
    def _classify_error(exc: Exception) -> tuple[str, str]:
        message = friendly_error(exc)
        low = (type(exc).__name__ + " " + str(exc)).lower()
        if is_restriction(exc):
            return RESTRICTED, message
        network_hints = ("timeout", "timed out", "connection", "connect", "network", "unreachable", "aiohttp", "clientoserror", "websocket")
        if any(h in low for h in network_hints):
            return UNKNOWN, message
        unreachable_hints = ("invalid guid", "invalid user", "invalid recipient", "user not found", "peer not found", "chat not found", "no chat", "contact not found", "not registered")
        if any(h in low for h in unreachable_hints):
            return UNREACHABLE, message
        if isinstance(exc, MissingApiConfirmation):
            return UNKNOWN, message
        if isinstance(exc, ApiResponseError):
            # Only a definite recipient/input error is Failed.  An unrecognised
            # API payload remains Unknown instead of being guessed or retried.
            definite = ("invalid recipient", "invalid guid", "invalid user", "user not found",
                        "peer not found", "chat not found", "no chat", "contact not found",
                        "not registered", "invalid input", "invalid_input")
            if any(h in low for h in definite):
                return (UNREACHABLE if any(h in low for h in ("recipient", "guid", "user", "peer", "chat", "contact", "registered"))
                        else FAILED), message
            return UNKNOWN, message
        if isinstance(exc, (ValueError, SendResultError)):
            return FAILED, message
        # An unknown exception is not proof of failure or success.  Keeping it
        # Unknown is safer than automatically sending the same message again.
        return UNKNOWN, message

    def _record_safely(self, *args: Any, **kwargs: Any) -> None:
        try:
            self.record(*args, **kwargs)
        except Exception:
            # A logging failure must not change an already-recorded delivery.
            pass

    def _append_legacy(self, plan: dict[str, Any], guid: str) -> None:
        # Compatibility only.  The ledger is written first and remains
        # authoritative if this best-effort file cannot be written.
        try:
            with open(store.p(plan["done_file"]), "a", encoding="utf-8") as handle:
                handle.write(guid + "\n")
        except OSError:
            pass

    async def _run_send(self, job: JobState, client: Any, plan: dict[str, Any], settings: dict[str, Any]) -> None:
        _, concurrency, delay = PROFILES[settings["profile"]]
        streak_max = max(1, int(settings.get("fail_streak", 6)))
        auto_slow = bool(settings.get("auto_slow", True))
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        for item in plan["items"]:
            queue.put_nowait(item)
        state = {"streak": 0, "slow": 1.0}

        async def worker() -> None:
            while not job.stop:
                try:
                    item = queue.get_nowait()
                except asyncio.QueueEmpty:
                    return
                key = item["key"]
                delay_item = False
                backoff = 0
                api_accepted = False
                ok_counted = False
                try:
                    claim = self.ledger.begin_attempt(
                        self.ledger.get_campaign(item["campaign_id"]) or {
                            "id": item["campaign_id"], "account": plan["acc"], "kind": item["operation"],
                            "text_id": item["text_id"], "text": plan.get("text", ""),
                        },
                        item["guid"],
                        name=item.get("recipient_name", ""), phone=item.get("phone", ""),
                        operation=item["operation"], parent_campaign_id=item.get("parent_campaign_id"),
                    )
                    if not claim["allowed"]:
                        if claim["reason"] == "already_sent":
                            job.skipped += 1
                        elif claim["reason"] == "unknown_requires_review":
                            job.unknown += 1
                        else:
                            job.skipped += 1
                        job.add_log("ارسال تکراری/نامشخص رد شد: %s (%s)" % (item["guid"], claim["reason"]))
                        continue
                    try:
                        result = await client.send_message(item["guid"], item["text"])
                        response = self.checked_send_result(result)
                        # From this point on, an exception in local bookkeeping
                        # must never turn a real API success into Failed/Unknown
                        # in the delivery row.
                        api_accepted = True
                        finished = self.ledger.finish_attempt(
                            key, SENT, attempt_no=claim["attempt_no"],
                            response=redact(str(response), 300),
                        )
                        current_success = (
                            finished["status"] in SUCCESS_STATUSES
                            and int(finished.get("attempts", 0)) == int(claim["attempt_no"])
                        )
                        if current_success:
                            self._append_legacy(plan, item["guid"])
                            job.ok += 1
                            ok_counted = True
                            delay_item = True
                            state["streak"] = 0
                            state["slow"] = max(1.0, state["slow"] * 0.97)
                        else:
                            # The API accepted this attempt, but recovery or a
                            # newer attempt owns the delivery now.  Keep the
                            # result in attempt history without writing a
                            # misleading legacy sent-file or counting a retry
                            # as the current recipient's successful send.
                            job.unknown += 1
                            job.add_log("API موفق بود؛ نتیجهٔ این تلاش برای وضعیت فعلی قطعی نیست.")
                        self._record_safely(plan["acc"], item["operation"], True)
                    except Exception as exc:
                        if api_accepted:
                            # The API accepted the message.  Only a missing
                            # durable confirmation remains Unknown; never
                            # overwrite a row which is already Sent/Confirmed.
                            current = self.ledger.get_delivery(key)
                            if (current and current["status"] in SUCCESS_STATUSES
                                    and int(current.get("attempts", 0)) == int(claim["attempt_no"])):
                                if not ok_counted:
                                    job.ok += 1
                                    ok_counted = True
                                job.add_log("API موفق بود؛ کتابخانهٔ محلی پس از ثبت نتیجه خطا داد.")
                            else:
                                job.unknown += 1
                                try:
                                    # Do not overwrite a late result which was
                                    # already written to this attempt's audit row.
                                    attempt_row = next(
                                        (a for a in self.ledger.attempts(key)
                                         if int(a["attempt_no"]) == int(claim["attempt_no"])),
                                        None,
                                    )
                                    if attempt_row is not None and attempt_row["status"] in ("Sending", "Unknown"):
                                        self.ledger.finish_attempt(
                                            key, UNKNOWN, attempt_no=claim["attempt_no"],
                                            error="API موفق بود، ولی ثبت نتیجه قطعی نشد: %s" % friendly_error(exc),
                                        )
                                except Exception:
                                    # The row remains Sending and will be recovered
                                    # as Unknown on the next start; never mark Sent.
                                    pass
                                job.add_log("API موفق بود اما ثبت قطعی نتیجه کامل نشد: %s" % friendly_error(exc))
                            continue
                        status, message = self._classify_error(exc)
                        self.ledger.finish_attempt(key, status, attempt_no=claim["attempt_no"], error=message)
                        state["streak"] += 1
                        job.last_error = message
                        if status == UNKNOWN:
                            job.unknown += 1
                            backoff = 10 if auto_slow else 0
                        else:
                            job.fail += 1
                        self._record_safely(plan["acc"], item["operation"], False, err=message)
                        job.add_log("خطا (%s): %s" % (status, message))
                        if status == RESTRICTED:
                            job.stop = True
                            job.reason = "محدودیت یا مشکل احراز هویت: " + message
                            return
                        if auto_slow:
                            state["slow"] = min(4.0, state["slow"] * 1.5)
                        if state["streak"] >= streak_max:
                            job.stop = True
                            job.reason = "خطاهای پشت‌سرهم؛ عملیات برای بررسی متوقف شد"
                            return
                finally:
                    # Progress is visible immediately; a backoff must not make
                    # the UI look like the attempt is still being processed.
                    job.processed += 1
                    if not job.stop:
                        if backoff:
                            await asyncio.sleep(backoff)
                        elif delay_item:
                            await asyncio.sleep(random.uniform(*delay) * state["slow"])
                    if job.processed % 5 == 0:
                        self.ledger.save_job(job.job_id, job.status, job.plan, job.result_dict(), started=True)

        try:
            await asyncio.gather(*[worker() for _ in range(concurrency)])
        finally:
            job.add_log("حساب %s تمام شد" % plan["acc"])

    # ------------------------------------------------------------------ real stats
    def campaign_status(self, account: str, *, campaign_id: str | None = None, text: str | None = None,
                        legacy_hash: str | None = None, users: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        if campaign_id is None:
            if text is None:
                text = store.load_msg()
            campaign = self.ledger.ensure_campaign(account, "announce", text, md5_8(text))
            campaign_id = campaign["id"]
        campaign = self.ledger.get_campaign(campaign_id)
        if campaign is None or campaign["account"] != account:
            raise ValueError("کمپین پیدا نشد")
        if users is None:
            cached = store.jload("contacts_%s.json" % account, None)
            users = cached["users"] if cached else []
        all_active = [u for u in users if not u.get("deleted", False)]
        active = [u for u in all_active if self._guid(u)]
        active_guids = {self._guid(u) for u in active}
        contact_capabilities = {
            "total": len(all_active),
            "valid_guid": len(active),
            "invalid_guid": len(all_active) - len(active),
            "no_phone": sum(1 for u in all_active if not fmt_phone(u.get("phone"))),
            "excluded": sum(1 for u in all_active if store.is_excluded(u, store.load_exclude())),
            "note": "دسترسی گفت‌وگو فقط با نتیجهٔ واقعی API یا بررسی صریح تأیید می‌شود؛ نبود شماره/شناسه به‌تنهایی اثبات محدودیت پلتفرم نیست.",
        }
        announce = self.ledger.list_deliveries(account, campaign_id=campaign_id, operation="announce", limit=50000)
        by_guid = {r["recipient_guid"]: r for r in announce}
        sent = {guid for guid, row in by_guid.items() if row["status"] in SUCCESS_STATUSES}
        confirmations = self.ledger.confirmations(account, campaign_id)
        # Primary and second-message confirmations are separate facts.  A
        # verification reply must not make the original announcement look
        # confirmed (or remove it from the primary waiting queue).
        confirmed = {
            r["recipient_guid"] for r in confirmations
            if r["operation"] == "announce" and r["status"] == CONFIRMED
            and r["recipient_guid"] in sent
        }
        confirmed |= {guid for guid, row in by_guid.items() if row["status"] == CONFIRMED and guid in sent}
        verify = self.ledger.list_deliveries(account, parent_campaign_id=campaign_id, operation="verify", limit=50000)
        verify_sent = {
            r["recipient_guid"] for r in verify
            if r["status"] in SUCCESS_STATUSES and r["recipient_guid"] in sent
        }
        successful_verify_stages = {
            (r["recipient_guid"], r["text_id"])
            for r in verify if r["status"] in SUCCESS_STATUSES and r["recipient_guid"] in sent
        }
        verify_confirmed = {
            r["recipient_guid"] for r in confirmations
            if r["operation"] == "verify" and r["status"] == CONFIRMED
            and (r["recipient_guid"], r["text_id"]) in successful_verify_stages
        }
        verify_confirmed |= {
            r["recipient_guid"] for r in verify
            if r["status"] == CONFIRMED and r["recipient_guid"] in verify_sent
        }
        counts = {s: sum(1 for r in announce if r["status"] == s) for s in
                  (PENDING, SENT, FAILED, UNKNOWN, UNREACHABLE, RESTRICTED, CONFIRMED, SKIPPED)}
        remaining = active_guids - sent
        eligible_remaining = {
            guid for guid in remaining
            if guid not in by_guid or by_guid[guid]["status"] in (PENDING, FAILED)
        }
        recipients = []
        user_map = {self._guid(u): u for u in active}
        confirmation_map = {
            r["recipient_guid"]: r for r in confirmations if r["operation"] == "announce"
        }
        verify_confirmation_map = {
            (r["recipient_guid"], r["text_id"]): r
            for r in confirmations if r["operation"] == "verify"
        }
        for guid in sorted(active_guids | set(by_guid) | {r["recipient_guid"] for r in verify}):
            row = by_guid.get(guid)
            user = user_map.get(guid, {})
            verify_row = next((r for r in verify if r["recipient_guid"] == guid), None)
            verify_evidence = verify_confirmation_map.get(
                (guid, verify_row["text_id"]) if verify_row else ("", ""), {}
            )
            recipients.append({
                "guid": guid,
                "name": self._name(user) if user else (row or {}).get("recipient_name", ""),
                "phone": user.get("phone", "") if user else (row or {}).get("phone", ""),
                "announce_status": (row or {}).get("status", PENDING),
                "confirmed": guid in confirmed,
                "verify_confirmed": guid in verify_confirmed,
                "verify_status": verify_row["status"] if verify_row else "NotRequested",
                "attempts": (row or {}).get("attempts", 0),
                "attempt_history": self.ledger.attempts(row["idempotency_key"]) if row else [],
                "confirmation_evidence": (confirmation_map.get(guid) or {}).get("evidence", ""),
                "verify_confirmation_evidence": verify_evidence.get("evidence", ""),
                "last_attempt_at": (row or {}).get("last_attempt_at"),
                "last_checked_at": (row or {}).get("last_checked_at"),
                "source": (row or {}).get("source", ""),
                "error": (row or {}).get("error", ""),
            })
        return {
            "account": account,
            "campaign": campaign,
            "total_contacts": len(active),
            "eligible_contacts": len(active_guids),
            "contact_capabilities": contact_capabilities,
            "announce_sent": len(sent),
            "announce_confirmed": len(confirmed),
            "announce_remaining": len(remaining),
            "announce_eligible_remaining": len(eligible_remaining),
            "announce_counts": counts,
            "verify_sent": len(verify_sent & sent),
            "verify_confirmed": len(verify_confirmed),
            "waiting_confirmation": len(sent - confirmed),
            "recipients": recipients,
            "updated_at": int(time.time()),
        }

    def refresh_status(self, account: str, *, refresh_contacts: bool = False) -> dict[str, Any]:
        # The caller (bridge) performs a real network refresh when requested;
        # this method always recomputes from durable rows and current cache.
        return self.campaign_status(account)
