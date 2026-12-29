"""Async persistent send runner with independent per-account workers."""
from __future__ import annotations

import asyncio
import random
import time
import uuid
from typing import Any, Dict, List, Optional

from ..util import PROFILES, redact
from .constants import (
    DELIVERY_CONFIRMED_FAILED,
    DELIVERY_CONFIRMED_SENT,
    DELIVERY_RATE_LIMITED,
    DELIVERY_UNKNOWN,
    JOB_FINISHED,
    JOB_INTERRUPTED,
    JOB_RUNNING,
    JOB_STOPPED,
    JOB_STOPPING,
    QUEUED,
    SCOPE_ACCOUNT,
    SCOPE_SERVICE,
)
from .rate_limit import RateLimitManager
from .repository import DeliveryRepository
from .verdict import DeliveryVerdict, classify_send_attempt


class JobRun:
    """Runtime view over durable per-account message_jobs rows."""

    def __init__(self, repository: DeliveryRepository, plans: List[Dict[str, Any]], profile: str):
        self.repo = repository
        self.plans = plans
        self.profile = profile
        self.run_id = uuid.uuid4().hex
        self.stop = False
        self.stop_event = asyncio.Event()
        self.reason = ""
        self.last_error = ""
        self.t0 = time.time()
        self.log: List[str] = []
        self.current_account = plans[0]["account"] if plans else ""
        self.current_index = 0
        self.tasks: List[asyncio.Task] = []

    def add_log(self, text: str) -> None:
        self.log.append("%s %s" % (time.strftime("%H:%M:%S"), redact(text, 240)))
        self.log = self.log[-80:]

    @property
    def done(self) -> bool:
        return bool(self.tasks) and all(task.done() for task in self.tasks)

    def snapshot(self) -> Dict[str, Any]:
        rows = [self.repo.job_row(p["job_id"]) for p in self.plans]
        rows = [r for r in rows if r]
        if not rows:
            return {"status": "idle"}
        snapshots = [self.repo.job_snapshot(int(r["job_id"])) for r in rows]
        total = sum(int(r["total"] or 0) for r in rows)
        processed = sum(int(r["processed"] or 0) for r in rows)
        ok = sum(int(r["ok"] or 0) for r in rows)
        fail = sum(int(r["fail"] or 0) for r in rows)
        unknown = sum(int(r["unknown"] or 0) for r in rows)
        limited = sum(int(r["rate_limited"] or 0) for r in rows)
        remaining = sum(int(s.get("remaining", 0)) for s in snapshots)
        unresolved = sum(int(s.get("unresolved", 0)) for s in snapshots)
        statuses = {r["status"] for r in rows}
        if self.stop and (statuses & {"RUNNING", "STOPPING", "PENDING"}):
            status = "stopping"
        elif statuses & {"RUNNING", "STOPPING", "PENDING"}:
            status = "running"
        elif "INTERRUPTED" in statuses:
            status = "interrupted"
        elif statuses == {JOB_FINISHED} and unresolved == 0:
            status = "finished"
        else:
            status = "stopped"
        elapsed = max(time.time() - self.t0, 0.1)
        rate = processed / elapsed
        left = max(total - processed, 0)
        eta = int(left / rate / 60) + 1 if rate > 0 and left > 0 and status == "running" else 0
        reason = self.reason or next((r["reason"] for r in rows if r["reason"]), "")
        return {
            "status": status, "total": total, "processed": processed, "left": left,
            "remaining": remaining, "ok": ok, "fail": fail, "unknown": unknown,
            "rate_limited": limited, "unresolved": unresolved, "rate": round(rate, 2), "eta_min": eta,
            "acc": self.current_account, "acc_index": self.current_index + 1,
            "acc_count": len(self.plans), "tag": self.plans[self.current_index].get("tag", "") if self.plans else "",
            "reason": reason, "profile": self.profile, "log": self.log[-25:],
            "last_error": self.last_error or next((r["last_error"] for r in rows if r["last_error"]), ""),
            "run_id": self.run_id, "resumable": remaining > 0,
            "can_verify": unresolved > 0, "jobs": snapshots,
        }


class SendEngine:
    def __init__(self, repository: DeliveryRepository, client_provider: Any,
                 settings_provider: Any, sleep: Any = asyncio.sleep,
                 request_timeout: float = 45.0, shutdown_timeout: float = 8.0):
        self.repo = repository
        self.db = repository.db
        self.client_provider = client_provider
        self.settings_provider = settings_provider
        self.sleep = sleep
        self.request_timeout = request_timeout
        self.shutdown_timeout = shutdown_timeout
        self.rate = RateLimitManager(repository)
        self.active_run: Optional[JobRun] = None
        self.last_run: Optional[JobRun] = None

    async def start(self, plans: List[Dict[str, Any]], profile: str = "2") -> Dict[str, Any]:
        if self.active_run is not None and not self.active_run.done:
            raise RuntimeError("یک عملیات ارسال در حال اجراست.")
        if not plans:
            raise RuntimeError("چیزی برای ارسال نیست.")
        account_ids = [str(p["account"]) for p in plans]
        if len(set(account_ids)) != len(account_ids):
            raise RuntimeError("each account may have only one plan in a run")
        run = JobRun(self.repo, plans, profile)
        self.active_run = run
        self.last_run = run
        for plan in plans:
            self.repo.set_job_running(plan["job_id"])
        run.add_log("job %s started with %d account plan(s)" % (run.run_id, len(plans)))
        run.tasks = [asyncio.create_task(self._run_account(run, plan), name="xart-send-" + plan["account"])
                     for plan in plans]
        # Do not await the send tasks here; the bridge remains responsive.
        return {"started": True, "run_id": run.run_id}

    async def cancel(self) -> Dict[str, Any]:
        run = self.active_run
        if run is None or run.done:
            return {}
        run.stop = True
        run.stop_event.set()
        run.reason = "لغو توسط شما"
        for plan in run.plans:
            self.repo.set_job_stopping(plan["job_id"], run.reason)
        run.add_log("stop requested; no new send; inflight request will be resolved, never blindly retried")
        return {"stopping": True}

    async def wait(self) -> None:
        run = self.active_run
        if run is None:
            return
        if run.tasks:
            results = await asyncio.gather(*run.tasks, return_exceptions=True)
            for result in results:
                if isinstance(result, BaseException):
                    run.add_log("worker exception: " + redact(result, 240))
                    self.repo.error("", "WORKER_EXCEPTION", redact(result, 500))
        if self.active_run is run:
            self.active_run = None

    async def shutdown(self) -> None:
        run = self.active_run
        if run is not None:
            run.stop = True
            run.stop_event.set()
            run.reason = "application shutdown; inflight outcome requires verification"
            for plan in run.plans:
                self.repo.set_job_stopping(plan["job_id"], run.reason)
            if run.tasks:
                # Give an already initiated request a short grace period.  If
                # it does not finish, cancellation is ambiguous and is persisted
                # as UNKNOWN by _run_account; it is never blindly retried.
                _, pending = await asyncio.wait(run.tasks, timeout=self.shutdown_timeout)
                for task in pending:
                    task.cancel()
                if pending:
                    await asyncio.gather(*pending, return_exceptions=True)
                if run.tasks:
                    await asyncio.gather(*run.tasks, return_exceptions=True)
            # Also cover a task cancelled before its first claim and any stale
            # row left by a previous process.  Queued rows are not changed.
            self.repo.recover_interrupted()
            for plan in run.plans:
                job = self.repo.job_row(plan["job_id"])
                if job and job["status"] in (JOB_RUNNING, JOB_STOPPING, JOB_INTERRUPTED):
                    self.repo.finish_job(plan["job_id"], JOB_STOPPED, run.reason)
            run.add_log("shutdown complete; unresolved operations require explicit verification")
        if self.active_run is run:
            self.active_run = None

    def snapshot(self) -> Dict[str, Any]:
        run = self.active_run or self.last_run
        if run is not None:
            return run.snapshot()
        # Include PENDING and INTERRUPTED jobs: after a process restart the
        # durable queue must be visible even though no worker is running.
        row = self.db.query_one(
            """SELECT job_id FROM message_jobs
            ORDER BY updated_at DESC,job_id DESC LIMIT 1""")
        if row:
            job_id = int(row["job_id"])
            snap = self.repo.job_snapshot(job_id)
            job = self.repo.job_row(job_id)
            snap.update({"acc": job["account"], "acc_index": 1, "acc_count": 1, "log": []})
            return snap
        return {"status": "idle"}

    def resumable_plans(self, job_ids: Optional[List[int]] = None) -> List[Dict[str, Any]]:
        sql = """SELECT j.job_id,j.account,j.campaign_hash,j.kind,j.status
        FROM message_jobs j
        WHERE j.status IN ('PENDING','STOPPED','INTERRUPTED','FINISHED')
          AND EXISTS (SELECT 1 FROM processing_queue q
                      WHERE q.job_id=j.job_id AND q.status='QUEUED' AND q.eligible=1)"""
        params: List[Any] = []
        if job_ids:
            marks = ",".join("?" for _ in job_ids)
            sql += " AND j.job_id IN (%s)" % marks
            params.extend(int(x) for x in job_ids)
        sql += " ORDER BY j.updated_at DESC,j.job_id DESC"
        plans = []
        for row in self.db.query(sql, tuple(params)):
            snap = self.repo.job_snapshot(int(row["job_id"]))
            if not snap.get("remaining"):
                continue
            plans.append({"job_id": int(row["job_id"]), "account": row["account"],
                          "campaign_hash": row["campaign_hash"], "kind": row["kind"],
                          "tag": row["kind"], "total": snap["remaining"]})
        return plans

    async def resume(self, job_ids: Optional[List[int]] = None) -> Dict[str, Any]:
        if self.active_run is not None and not self.active_run.done:
            raise RuntimeError("یک عملیات ارسال در حال اجراست.")
        plans = self.resumable_plans(job_ids)
        if not plans:
            raise RuntimeError("عملیات آمادهٔ ادامه در صف پایدار وجود ندارد؛ UNKNOWN/RATE_LIMITED را retry نمی‌کنیم.")
        profile = str((self.settings_provider() or {}).get("profile") or "2")
        return await self.start(plans, profile)

    async def _get_client(self, account: str):
        return await self.client_provider(account)

    async def _delay(self, run: JobRun, seconds: float) -> None:
        """Wait for either the configured delay or an explicit stop request."""
        sleeper = asyncio.create_task(self.sleep(seconds))
        stopper = asyncio.create_task(run.stop_event.wait())
        try:
            await asyncio.wait({sleeper, stopper}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in (sleeper, stopper):
                if not task.done():
                    task.cancel()
            await asyncio.gather(sleeper, stopper, return_exceptions=True)

    @staticmethod
    def _local_validation(text: str) -> Optional[DeliveryVerdict]:
        if not isinstance(text, str) or not text.strip():
            return DeliveryVerdict(DELIVERY_CONFIRMED_FAILED, error_code="INVALID_INPUT",
                                   error_text="empty message", evidence="local validation: empty message", is_final=True)
        if len(text) > 4096 or text.count("\n") > 128:
            return DeliveryVerdict(DELIVERY_CONFIRMED_FAILED, error_code="MESSAGE_TOO_LONG",
                                   error_text="message exceeds darkob limits",
                                   evidence="local validation: darkob message limits", is_final=True)
        return None

    async def _invoke(self, client: Any, operation: Dict[str, Any],
                      on_request_sent: Any = None):
        text = operation["text"]
        input_data = {"object_guid": operation["contact_guid"], "text": text,
                      "reply_to_message_id": None, "rnd": operation["rnd"]}
        if getattr(client, "xart_single_attempt", False):
            # The real wrapper never falls back to darkob.send_message: that
            # method can chunk text and its API layer can retry/swallow errors.
            if not callable(getattr(client, "xart_request_once", None)):
                raise RuntimeError("single-attempt client does not expose its request seam")
            # The real transport checks the connection and records pre-send
            # failures.  Controlled clients may implement the same seam without
            # an aiohttp connection object.
            return await client.xart_request_once(method="sendMessage", input=input_data,
                                                  on_request_sent=on_request_sent)
        if callable(getattr(client, "request", None)):
            # Controlled mocks and alternate test clients still expose one
            # request call.  The callback records dispatch for timeline tests.
            if on_request_sent is not None:
                on_request_sent()
            return await client.request(method="sendMessage", input=input_data)
        # Never use send_message as a hidden compatibility retry path.
        raise RuntimeError("client does not provide a single-attempt request transport")

    @staticmethod
    def _has_response(error: BaseException) -> bool:
        for name in ("response", "result", "data"):
            try:
                if getattr(error, name, None) is not None:
                    return True
            except Exception:
                pass
        return False

    async def _run_account(self, run: JobRun, plan: Dict[str, Any]) -> None:
        account = plan["account"]
        job_id = int(plan["job_id"])
        campaign_hash = plan["campaign_hash"]
        settings = self.settings_provider() or {}
        profile_id = str(settings.get("profile") or run.profile or "2")
        _, concurrency, delay = PROFILES.get(profile_id, PROFILES["2"])
        # One atomic claim per account worker.  Additional concurrency must
        # never bypass the durable queue claim.
        del concurrency
        streak = 0
        claimed = None
        try:
            self.rate.refresh_due()
            client = await self._get_client(account)
            if self.repo.active_rate_limit(account, campaign_hash):
                self.repo.ensure_account(account, status="limited")
                self.repo.finish_job(job_id, JOB_STOPPED, "account/service rate limit is active")
                run.add_log("%s stopped: active rate limit" % account)
                return
            self.repo.ensure_account(account, status="ok", last_error=None,
                                     rate_limited_until=None, rate_limit_reason=None)
            run.current_account = account
            run.current_index = run.plans.index(plan)
            run.add_log("%s worker connected" % account)
            while not run.stop:
                if self.repo.active_rate_limit(account, campaign_hash):
                    self.repo.ensure_account(account, status="limited")
                    self.repo.finish_job(job_id, JOB_STOPPED, "rate limit detected; queue and checkpoint preserved")
                    run.add_log("%s stopped by rate limit" % account)
                    return
                claimed = self.repo.claim_next(account, job_id, run.run_id + ":" + account)
                if claimed and claimed.get("blocked") == "rate_limited":
                    self.repo.ensure_account(account, status="limited")
                    self.repo.finish_job(job_id, JOB_STOPPED, "rate limit detected; queue and checkpoint preserved")
                    run.add_log("%s stopped by rate limit" % account)
                    return
                if claimed and claimed.get("blocked") in ("consent", "unavailable"):
                    reason = "recipient consent changed; queued operation held" if claimed["blocked"] == "consent" else "recipient is deleted; queued operation held"
                    self.repo.finish_job(job_id, JOB_STOPPED, reason)
                    run.add_log("%s stopped: %s" % (account, reason))
                    return
                if claimed is None:
                    break
                operation = claimed
                attempt_id = int(claimed["attempt_id"])
                local = self._local_validation(operation.get("text", ""))
                returned = None
                error = None
                if local is not None:
                    verdict = local
                else:
                    self.repo.mark_attempt_started(attempt_id)
                    try:
                        returned = await asyncio.wait_for(
                            self._invoke(client, operation,
                                         on_request_sent=lambda: self.repo.mark_attempt_sent(attempt_id)),
                            timeout=self.request_timeout)
                        if returned is not None:
                            self.repo.mark_attempt_response(attempt_id)
                        verdict = classify_send_attempt(
                            returned=returned, request_id=operation["request_id"],
                            expected_rnd=str(operation.get("rnd") or ""),
                            expected_contact_guid=operation["contact_guid"])
                    except asyncio.CancelledError as exc:
                        error = exc
                        verdict = classify_send_attempt(error=exc, request_id=operation["request_id"])
                        self.repo.complete_attempt(attempt_id, verdict)
                        raise
                    except Exception as exc:
                        error = exc
                        if self._has_response(exc):
                            self.repo.mark_attempt_response(attempt_id)
                        verdict = classify_send_attempt(
                            error=exc, request_id=operation["request_id"],
                            expected_rnd=str(operation.get("rnd") or ""),
                            expected_contact_guid=operation["contact_guid"])
                rate_event = None
                if verdict.state == DELIVERY_RATE_LIMITED or verdict.rate_limited:
                    rate_event = self.rate.record(account, campaign_hash, verdict, error,
                                                  contact_guid=operation["contact_guid"], kind=operation["kind"])
                self.repo.complete_attempt(attempt_id, verdict)
                if verdict.state == DELIVERY_CONFIRMED_SENT:
                    streak = 0
                    run.add_log("%s %s CONFIRMED_SENT" % (account, operation["contact_guid"]))
                elif verdict.state == DELIVERY_CONFIRMED_FAILED:
                    streak += 1
                    run.add_log("%s %s CONFIRMED_FAILED" % (account, operation["contact_guid"]))
                    if streak >= max(1, int(settings.get("fail_streak", 6) or 6)):
                        self.repo.finish_job(job_id, JOB_STOPPED, "consecutive confirmed failures")
                        run.add_log("%s stopped after confirmed failure streak" % account)
                        return
                elif verdict.state == DELIVERY_RATE_LIMITED:
                    run.add_log("%s %s RATE_LIMITED; queue preserved" % (account, operation["contact_guid"]))
                else:
                    run.add_log("%s %s UNKNOWN; verification required" % (account, operation["contact_guid"]))
                if verdict.rate_limited and rate_event and rate_event.get("scope") in (SCOPE_ACCOUNT, SCOPE_SERVICE):
                    self.repo.finish_job(job_id, JOB_STOPPED, "account/service rate limit; no automatic retry")
                    return
                if run.stop:
                    break
                low, high = delay
                # Stop during the inter-message delay immediately; an
                # already initiated HTTP request is still resolved as UNKNOWN
                # if its response is lost, never sent again automatically.
                await self._delay(run, random.uniform(low, high))
            snap = self.repo.job_snapshot(job_id)
            if run.stop:
                self.repo.finish_job(job_id, JOB_STOPPED, run.reason or "stopped by user")
            elif snap.get("remaining", 0) == 0 and snap.get("inflight", 0) == 0:
                if snap.get("unresolved", 0):
                    self.repo.finish_job(job_id, JOB_STOPPED,
                                         "run ended with UNKNOWN/RATE_LIMITED operations; verification/recovery required")
                else:
                    self.repo.finish_job(job_id, JOB_FINISHED, "")
        except asyncio.CancelledError:
            if claimed and claimed.get("attempt_id"):
                attempt = self.db.get("message_attempts", {"attempt_id": int(claimed["attempt_id"])})
                if attempt and attempt["status"] in ("PENDING", "SENT"):
                    self.repo.complete_attempt(int(claimed["attempt_id"]),
                                               DeliveryVerdict(DELIVERY_UNKNOWN, evidence="worker cancelled; outcome unknown"))
            self.repo.finish_job(job_id, JOB_STOPPED, "worker cancelled; unresolved operations require verification")
            raise
        except Exception as exc:
            # If an exception occurred between network dispatch and durable
            # completion, preserve ambiguity rather than leaving PENDING.
            if claimed and claimed.get("attempt_id"):
                attempt = self.db.get("message_attempts", {"attempt_id": int(claimed["attempt_id"])})
                if attempt and attempt["status"] in ("PENDING", "SENT"):
                    self.repo.complete_attempt(int(claimed["attempt_id"]),
                                               DeliveryVerdict(DELIVERY_UNKNOWN, error_code=type(exc).__name__,
                                                               error_text=redact(exc, 240),
                                                               evidence="worker error before verdict; outcome unknown"))
            message = redact(exc, 500)
            self.repo.error(account, type(exc).__name__, message, campaign_hash=campaign_hash)
            self.repo.ensure_account(account, status="error", last_error=message)
            self.repo.finish_job(job_id, JOB_STOPPED, message)
            run.last_error = message
            run.add_log("%s worker error: %s" % (account, message))

    async def verify_unknown(self, operation: Dict[str, Any]) -> Dict[str, Any]:
        """Explicit verification path; never sends another message."""
        from .contacts import ContactIntelligence
        account = operation["account"]
        client = await self._get_client(account)
        intelligence = ContactIntelligence(self.repo)
        await intelligence.fetch_history(client, account, operation["contact_guid"])
        verdict = intelligence.verify_operation(account, operation, client=client)
        self.repo.record_verification(operation, verdict)
        return verdict
