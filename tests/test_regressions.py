"""Focused regression tests for durable recovery, verification and migration.

These are offline mock tests; no Shad request is made.
"""
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "python"))
sys.path.insert(0, HERE)

from test_engine import FakeClient, TooRequests, no_sleep
from xart.engine.backup import open_engine_db
from xart.engine.constants import *
from xart.engine.contacts import ContactIntelligence
from xart.engine.rate_limit import RateLimitManager
from xart.engine.repository import DeliveryRepository
from xart.engine.runner import SendEngine
from xart.engine.schema import DeliveryDB, now_iso
from xart.engine.verdict import DeliveryVerdict


class OperationLimit(TooRequests):
    rate_limit_scope = SCOPE_OPERATION


class RegressionScenarios(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="xart-regression-")
        self.db, _, _ = open_engine_db(self.root)
        self.repo = DeliveryRepository(self.db)
        self.repo.ensure_account("a1", guid="me")

    def tearDown(self):
        try:
            self.db.close()
        except Exception:
            pass
        shutil.rmtree(self.root, ignore_errors=True)

    def prepare(self, contacts=("u1",), text="hello"):
        from xart.engine.ids import message_key, public_hash
        key = message_key(text)
        candidates = []
        for guid in contacts:
            self.repo.ensure_contact("a1", {"guid": guid, "first_name": guid, "phone": "989120000001"})
            self.repo.set_preference("a1", guid, consent=CONSENT_GRANTED, scope="own_contacts")
            candidates.append({"contact_guid": guid, "eligible": True, "payload": {"text": text}})
        prep = self.repo.prepare_job("a1", key, public_hash(text), KIND_ANNOUNCE,
                                     text, key, text, candidates)
        return {"job_id": prep["job_id"], "account": "a1", "campaign_hash": key,
                "kind": KIND_ANNOUNCE, "total": prep["total"]}

    def engine(self, client):
        async def provider(_account):
            return client
        return SendEngine(self.repo, provider, lambda: {"profile": "1", "fail_streak": 6},
                          sleep=no_sleep, request_timeout=0.2)

    def run_engine(self, engine, plan):
        async def go():
            await engine.start([plan], "1")
            await engine.wait()
        import asyncio
        asyncio.run(go())

    def test_verification_does_not_create_a_send_attempt(self):
        plan = self.prepare()
        claimed = self.repo.claim_next("a1", plan["job_id"], "w")
        self.repo.complete_attempt(claimed["attempt_id"], DeliveryVerdict(DELIVERY_UNKNOWN))
        before = self.db.count("message_attempts")
        intelligence = ContactIntelligence(self.repo)
        intelligence.ingest_messages("a1", "conv-1", "u1", [{
            "message_id": "server-1", "rnd": str(claimed["rnd"]), "text": "hello", "sender_guid": "me"}])
        verdict = intelligence.verify_operation("a1", claimed)
        self.assertEqual(verdict["state"], DELIVERY_CONFIRMED_SENT)
        self.repo.record_verification(claimed, verdict)
        self.assertEqual(self.db.count("message_attempts"), before)
        self.assertEqual(self.db.count("delivery_verifications"), 1)
        state = self.db.get("delivery_states", {"account": "a1", "contact_guid": "u1",
                                                 "campaign_hash": plan["campaign_hash"], "kind": KIND_ANNOUNCE})
        self.assertEqual(state["state"], DELIVERY_CONFIRMED_SENT)
        self.assertEqual(self.repo.job_row(plan["job_id"])["ok"], 1)

    def test_waiting_for_lift_time_does_not_auto_retry(self):
        plan = self.prepare()
        limited = self.engine(FakeClient(lambda _data: (_ for _ in ()).throw(TooRequests())))
        self.run_engine(limited, plan)
        event = self.db.query_one("SELECT * FROM rate_limit_events")
        self.db.execute("UPDATE rate_limit_events SET lift_at=1 WHERE id=?", (event["id"],))
        limited.rate.refresh_due()
        self.assertEqual(self.prepare()["total"], 0)
        self.assertEqual(self.db.get("processing_queue", {"account": "a1", "contact_guid": "u1",
                                                           "campaign_hash": plan["campaign_hash"], "kind": KIND_ANNOUNCE})["status"],
                         "RATE_LIMITED")
        limited.rate.resolve("a1", "official recovery evidence", scope=SCOPE_ACCOUNT,
                             campaign_hash=plan["campaign_hash"], contact_guid="u1", kind=KIND_ANNOUNCE)
        self.assertEqual(self.prepare()["total"], 1)
        self.run_engine(self.engine(FakeClient()), self.prepare())
        state = self.db.get("delivery_states", {"account": "a1", "contact_guid": "u1",
                                                 "campaign_hash": plan["campaign_hash"], "kind": KIND_ANNOUNCE})
        self.assertEqual(state["state"], DELIVERY_CONFIRMED_SENT)
        self.assertEqual(self.db.count("rate_limit_recoveries"), 0)

    def test_operation_limit_skips_only_its_recipient(self):
        plan = self.prepare(("u1", "u2"))
        engine = self.engine(FakeClient())
        verdict = DeliveryVerdict(DELIVERY_RATE_LIMITED, error_code="TOO_REQUESTS", error_text="operation")
        engine.rate.record("a1", plan["campaign_hash"], verdict, OperationLimit("limited"),
                           contact_guid="u1", kind=KIND_ANNOUNCE)
        claimed = self.repo.claim_next("a1", plan["job_id"], "w")
        self.assertEqual(claimed["contact_guid"], "u2")
        u1 = self.db.get("delivery_states", {"account": "a1", "contact_guid": "u1",
                                              "campaign_hash": plan["campaign_hash"], "kind": KIND_ANNOUNCE})
        self.assertEqual(u1["state"], DELIVERY_RATE_LIMITED)
        self.repo.complete_attempt(claimed["attempt_id"], DeliveryVerdict(DELIVERY_CONFIRMED_SENT, message_id="m2"))
        self.repo.finish_job(plan["job_id"])
        self.assertIsNone(self.repo.claim_next("a1", plan["job_id"], "w"))
        engine.rate.resolve("a1", "official operation recovery", scope=SCOPE_OPERATION,
                            campaign_hash=plan["campaign_hash"], contact_guid="u1", kind=KIND_ANNOUNCE)
        self.assertEqual(self.prepare(("u1", "u2"))["total"], 1)
        recovered = self.repo.claim_next("a1", plan["job_id"], "w")
        self.assertEqual(recovered["contact_guid"], "u1")
        self.assertEqual(self.db.count("rate_limit_recoveries"), 0)

    def test_targeted_operation_recovery_does_not_authorize_other_recipient(self):
        plan = self.prepare(("u1", "u2"))
        engine = self.engine(FakeClient())
        for guid in ("u1", "u2"):
            claimed = self.repo.claim_next("a1", plan["job_id"], "w")
            self.assertEqual(claimed["contact_guid"], guid)
            verdict = DeliveryVerdict(DELIVERY_RATE_LIMITED, error_code="TOO_REQUESTS")
            self.repo.complete_attempt(claimed["attempt_id"], verdict)
            engine.rate.record("a1", plan["campaign_hash"], verdict, OperationLimit("limited"),
                               scope=SCOPE_OPERATION, contact_guid=guid, kind=KIND_ANNOUNCE)
        self.repo.finish_job(plan["job_id"], JOB_STOPPED, "test complete")
        engine.rate.resolve("a1", "exact operation evidence", scope=SCOPE_OPERATION,
                            campaign_hash=plan["campaign_hash"], contact_guid="u1", kind=KIND_ANNOUNCE)
        self.assertIsNotNone(self.repo.db.get("rate_limit_recoveries", {
            "account": "a1", "contact_guid": "u1", "campaign_hash": plan["campaign_hash"], "kind": KIND_ANNOUNCE}))
        self.assertIsNone(self.repo.db.get("rate_limit_recoveries", {
            "account": "a1", "contact_guid": "u2", "campaign_hash": plan["campaign_hash"], "kind": KIND_ANNOUNCE}))
        self.assertEqual(self.db.query_one("SELECT status FROM rate_limit_events WHERE contact_guid='u2'")["status"], "ACTIVE")
        with self.assertRaises(ValueError):
            engine.rate.resolve("a1", "missing exact operation", scope=SCOPE_OPERATION)
        self.assertEqual(self.prepare(("u1", "u2"))["total"], 1)

    def test_diagnostic_writes_redact_credentials_and_phone(self):
        self.repo.error("a1", "TEST", "token=write-secret phone=+989121234567")
        self.repo.activity("a1", "WARN", "test", "password=activity-secret phone=+989121234567")
        self.repo.ensure_account("a1", last_error="token=account-secret")
        error = self.db.query_one("SELECT * FROM error_logs WHERE code='TEST'")
        activity = self.db.query_one("SELECT * FROM activity_logs WHERE module='test'")
        account = self.db.get("accounts", {"account": "a1"})
        self.assertNotIn("write-secret", error["message"])
        self.assertNotIn("989121234567", error["message"])
        self.assertNotIn("activity-secret", activity["message"])
        self.assertNotIn("989121234567", activity["message"])
        self.assertNotIn("account-secret", account["last_error"])

        plan = self.prepare()
        claimed = self.repo.claim_next("a1", plan["job_id"], "worker")
        self.repo.complete_attempt(
            claimed["attempt_id"],
            DeliveryVerdict(DELIVERY_UNKNOWN, error_code="token=attempt-code-secret",
                            error_text="password=attempt-secret phone=+989121234567",
                            evidence="token=evidence-secret"))
        self.repo.finish_job(plan["job_id"], JOB_STOPPED, "token=job-secret")
        attempt = self.db.get("message_attempts", {"attempt_id": claimed["attempt_id"]})
        state = self.db.get("delivery_states", {
            "account": "a1", "contact_guid": "u1", "campaign_hash": plan["campaign_hash"],
            "kind": KIND_ANNOUNCE})
        job = self.db.get("message_jobs", {"job_id": plan["job_id"]})
        direct_error = self.db.query_one("SELECT * FROM error_logs ORDER BY id DESC LIMIT 1")
        self.assertNotIn("attempt-code-secret", attempt["error_code"])
        self.assertNotIn("attempt-secret", attempt["error_text"])
        self.assertNotIn("989121234567", attempt["error_text"])
        self.assertNotIn("evidence-secret", attempt["evidence"])
        self.assertNotIn("evidence-secret", state["evidence"])
        self.assertNotIn("attempt-secret", direct_error["message"])
        self.assertNotIn("job-secret", job["last_error"])
        with self.assertRaises(ValueError):
            RateLimitManager(self.repo).resolve("a1", "token=not-recovery-evidence")
        with self.assertRaises(ValueError):
            RateLimitManager(self.repo).resolve("a1", "+989121234567")

    def test_campaign_and_attempted_payload_cannot_be_rebound(self):
        plan = self.prepare()
        with self.assertRaises(ValueError):
            self.repo.ensure_campaign(plan["campaign_hash"], "deadbeef", KIND_VERIFY,
                                      plan["campaign_hash"], "hello")
        with self.assertRaises(ValueError):
            self.repo.ensure_campaign(plan["campaign_hash"], "deadbeef", KIND_ANNOUNCE,
                                      "different-message", "hello")
        claimed = self.repo.claim_next("a1", plan["job_id"], "worker")
        self.repo.complete_attempt(claimed["attempt_id"], DeliveryVerdict(DELIVERY_UNKNOWN))
        self.repo.finish_job(plan["job_id"], JOB_STOPPED, "test complete")
        with self.assertRaises(ValueError):
            self.repo.prepare_job(
                "a1", plan["campaign_hash"], "deadbeef", KIND_ANNOUNCE,
                "changed", plan["campaign_hash"], "changed",
                [{"contact_guid": "u1", "eligible": True, "payload": {"text": "changed"}}])
        queue = self.db.get("processing_queue", {
            "account": "a1", "contact_guid": "u1", "campaign_hash": plan["campaign_hash"],
            "kind": KIND_ANNOUNCE})
        self.assertEqual(json.loads(queue["payload"])["text"], "hello")

    def test_legacy_empty_message_identity_cannot_be_rebound(self):
        plan = self.prepare()
        self.db.execute("UPDATE campaigns SET message_hash='' WHERE campaign_key=?",
                        (plan["campaign_hash"],))
        with self.assertRaises(ValueError):
            self.repo.ensure_campaign(plan["campaign_hash"], "deadbeef", KIND_ANNOUNCE,
                                      plan["campaign_hash"], "hello")
        self.db.execute("UPDATE campaigns SET message_hash=? WHERE campaign_key=?",
                        (plan["campaign_hash"], plan["campaign_hash"]))
        self.db.execute("UPDATE message_jobs SET message_text_hash='' WHERE job_id=?",
                        (plan["job_id"],))
        with self.assertRaises(ValueError):
            self.repo.ensure_job("a1", plan["campaign_hash"], KIND_ANNOUNCE,
                                 plan["campaign_hash"])

    def test_archive_does_not_reactivate_or_erase_receipt(self):
        plan = self.prepare()
        claimed = self.repo.claim_next("a1", plan["job_id"], "w")
        self.repo.complete_attempt(claimed["attempt_id"], DeliveryVerdict(DELIVERY_CONFIRMED_SENT, message_id="keep-me"))
        self.db.execute("UPDATE campaigns SET status='archived' WHERE campaign_key=?", (plan["campaign_hash"],))
        self.repo.ensure_campaign(plan["campaign_hash"], "deadbeef", KIND_ANNOUNCE,
                                  plan["campaign_hash"], "hello")
        self.assertEqual(self.db.get("campaigns", {"campaign_key": plan["campaign_hash"]})["status"], "archived")
        with self.assertRaises(RuntimeError):
            self.prepare()
        state = self.db.get("delivery_states", {"account": "a1", "contact_guid": "u1",
                                                 "campaign_hash": plan["campaign_hash"], "kind": KIND_ANNOUNCE})
        self.assertEqual(state["state"], DELIVERY_CONFIRMED_SENT)
        self.assertEqual(state["message_id"], "keep-me")
        self.assertEqual(self.db.count("delivery_receipts"), 1)

    def test_service_expiry_preserves_non_limited_account_status(self):
        plan = self.prepare()
        engine = self.engine(FakeClient())
        self.repo.ensure_account("a2", status="ok")
        verdict = DeliveryVerdict(DELIVERY_RATE_LIMITED, error_code="TOO_REQUESTS")
        engine.rate.record("a1", plan["campaign_hash"], verdict, TooRequests("service global"), scope=SCOPE_SERVICE)
        self.repo.ensure_account("a2", status="ok")
        self.db.execute("UPDATE rate_limit_events SET lift_at=1")
        engine.rate.refresh_due()
        self.assertEqual(self.db.get("accounts", {"account": "a2"})["status"], "ok")

    def test_late_receipt_cannot_replace_confirmed_message_id(self):
        plan = self.prepare()
        first = self.repo.claim_next("a1", plan["job_id"], "worker")
        self.repo.complete_attempt(first["attempt_id"], DeliveryVerdict(DELIVERY_CONFIRMED_SENT, message_id="m1"))
        second_id = self.db.execute(
            """INSERT INTO message_attempts
            (job_id,account,contact_guid,campaign_hash,kind,attempt_no,request_id,result,status,created_at,updated_at)
            VALUES (?,?,?,?,?,2,?,'UNKNOWN','PENDING',?,?)""",
            (plan["job_id"], "a1", "u1", plan["campaign_hash"], KIND_ANNOUNCE,
             first["request_id"], "now", "now")).lastrowid
        self.repo.complete_attempt(second_id, DeliveryVerdict(
            DELIVERY_CONFIRMED_SENT, message_id="m2", conversation_id="conv2", evidence="late response"))
        state = self.db.get("delivery_states", {"account": "a1", "contact_guid": "u1",
                                                 "campaign_hash": plan["campaign_hash"], "kind": KIND_ANNOUNCE})
        self.assertEqual(state["message_id"], "m1")
        receipts = {r["message_id"] for r in self.db.query("SELECT message_id FROM delivery_receipts")}
        self.assertEqual(receipts, {"m1", "m2"})

        third_id = self.db.execute(
            """INSERT INTO message_attempts
            (job_id,account,contact_guid,campaign_hash,kind,attempt_no,request_id,result,status,created_at,updated_at)
            VALUES (?,?,?,?,?,3,?,'UNKNOWN','PENDING',?,?)""",
            (plan["job_id"], "a1", "u1", plan["campaign_hash"], KIND_ANNOUNCE,
             first["request_id"], "now", "now")).lastrowid
        self.repo.complete_attempt(third_id, DeliveryVerdict(DELIVERY_CONFIRMED_SENT))
        self.assertEqual(self.db.get("message_attempts", {"attempt_id": third_id})["result"],
                         DELIVERY_UNKNOWN)
        self.assertEqual(self.db.get("delivery_states", {
            "account": "a1", "contact_guid": "u1", "campaign_hash": plan["campaign_hash"],
            "kind": KIND_ANNOUNCE})["message_id"], "m1")
        self.assertEqual({r["message_id"] for r in self.db.query(
            "SELECT message_id FROM delivery_receipts")}, {"m1", "m2"})

    def test_verification_history_keeps_actual_outcome_and_current_receipt(self):
        plan = self.prepare()
        claimed = self.repo.claim_next("a1", plan["job_id"], "worker")
        self.repo.complete_attempt(claimed["attempt_id"], DeliveryVerdict(DELIVERY_CONFIRMED_SENT, message_id="m1"))
        self.repo.record_verification(claimed, {
            "state": DELIVERY_UNKNOWN, "message_id": "m2", "evidence": "late ambiguous history"})
        state = self.db.get("delivery_states", {"account": "a1", "contact_guid": "u1",
                                                 "campaign_hash": plan["campaign_hash"], "kind": KIND_ANNOUNCE})
        self.assertEqual((state["state"], state["message_id"]), (DELIVERY_CONFIRMED_SENT, "m1"))
        verification = self.db.query_one("SELECT * FROM delivery_verifications")
        self.assertEqual(verification["state"], DELIVERY_UNKNOWN)
        self.assertEqual(verification["message_id"], "m2")
        self.assertEqual(self.db.count("delivery_receipts"), 1)

    def test_opt_out_after_prepare_is_enforced_at_claim(self):
        plan = self.prepare()
        self.repo.set_preference("a1", "u1", consent=CONSENT_DENIED, opted_out=True)
        client = FakeClient()
        self.run_engine(self.engine(client), plan)
        self.assertEqual(client.calls, [])
        queue = self.db.get("processing_queue", {"account": "a1", "contact_guid": "u1",
                                                  "campaign_hash": plan["campaign_hash"], "kind": KIND_ANNOUNCE})
        self.assertEqual(queue["status"], "HOLD_CONSENT")
        self.assertEqual(self.repo.job_row(plan["job_id"])["status"], JOB_STOPPED)

    def test_sent_attempt_completes_with_network_timeline(self):
        plan = self.prepare()
        claimed = self.repo.claim_next("a1", plan["job_id"], "worker")
        attempt_id = claimed["attempt_id"]
        self.assertEqual(self.db.get("message_attempts", {"attempt_id": attempt_id})["transport_attempts"], 0)
        self.repo.mark_attempt_started(attempt_id)
        self.repo.mark_attempt_sent(attempt_id)
        sent = self.db.get("message_attempts", {"attempt_id": attempt_id})
        self.assertEqual(sent["status"], "SENT")
        self.assertEqual(sent["transport_attempts"], 1)
        self.assertIsNotNone(sent["request_sent_at"])
        self.repo.mark_attempt_response(attempt_id)
        self.repo.complete_attempt(attempt_id, DeliveryVerdict(
            DELIVERY_CONFIRMED_SENT, message_id="m-sent", conversation_id="conv-sent"))
        completed = self.db.get("message_attempts", {"attempt_id": attempt_id})
        self.assertEqual(completed["status"], "RECORDED")
        self.assertEqual(completed["result"], DELIVERY_CONFIRMED_SENT)
        self.assertIsNotNone(completed["response_received_at"])
        self.assertIsNotNone(completed["server_accepted_at"])
        self.assertIsNotNone(completed["receipt_received_at"])
        with self.assertRaises(RuntimeError):
            self.repo.mark_attempt_sent(attempt_id)

    def test_dispatched_attempt_without_verdict_is_recovered_as_unknown(self):
        plan = self.prepare()
        claimed = self.repo.claim_next("a1", plan["job_id"], "worker")
        self.repo.mark_attempt_started(claimed["attempt_id"])
        self.repo.mark_attempt_sent(claimed["attempt_id"])
        result = self.repo.recover_interrupted()
        self.assertEqual(result["attempts"], 1)
        attempt = self.db.get("message_attempts", {"attempt_id": claimed["attempt_id"]})
        self.assertEqual(attempt["status"], "RECORDED")
        self.assertEqual(attempt["result"], DELIVERY_UNKNOWN)
        self.assertIsNotNone(attempt["request_sent_at"])

    def test_verification_uses_exact_attempt_not_latest_message(self):
        plan = self.prepare()
        first = self.repo.claim_next("a1", plan["job_id"], "worker")
        self.repo.complete_attempt(first["attempt_id"], DeliveryVerdict(DELIVERY_UNKNOWN))
        intelligence = ContactIntelligence(self.repo)
        intelligence.ingest_messages("a1", "conv-1", "u1", [{
            "message_id": "first-m", "rnd": str(first["rnd"]), "text": "hello", "sender_guid": "me"}])
        second_id = self.db.execute(
            """INSERT INTO message_attempts
            (job_id,account,contact_guid,campaign_hash,kind,attempt_no,request_id,result,status,
             server_msg_id,server_conv_id,created_at,updated_at)
            VALUES (?,?,?,?,?,2,?,'UNKNOWN','RECORDED','latest-m','conv-latest','now','now')""",
            (plan["job_id"], "a1", "u1", plan["campaign_hash"], KIND_ANNOUNCE,
             first["request_id"])).lastrowid
        self.assertNotEqual(int(second_id), int(first["attempt_id"]))
        identity = {"account": "a1", "contact_guid": "u1",
                    "campaign_hash": plan["campaign_hash"], "kind": KIND_ANNOUNCE}
        self.db.execute("UPDATE delivery_states SET message_id='latest-m',conversation_id='conv-latest' WHERE account='a1' AND contact_guid='u1' AND campaign_hash=? AND kind=?",
                        (plan["campaign_hash"], KIND_ANNOUNCE))
        operation = dict(first)
        # Simulate a UI/current-state value from the newer attempt.  It must
        # not replace the exact first attempt's evidence.
        operation.update({"message_id": "latest-m", "conversation_id": "conv-latest"})
        verdict = intelligence.verify_operation("a1", operation)
        self.assertEqual(verdict["state"], DELIVERY_CONFIRMED_SENT)
        self.assertEqual(verdict["message_id"], "first-m")
        self.repo.record_verification(operation, verdict)
        verification = self.db.query_one("SELECT * FROM delivery_verifications")
        self.assertEqual(verification["attempt_id"], first["attempt_id"])
        self.assertEqual(verification["message_id"], "first-m")

    def test_receiptless_confirmed_verdicts_stay_unknown(self):
        plan = self.prepare()
        claimed = self.repo.claim_next("a1", plan["job_id"], "worker")
        self.repo.complete_attempt(
            claimed["attempt_id"], DeliveryVerdict(DELIVERY_CONFIRMED_SENT, evidence="bad"))
        attempt = self.db.get("message_attempts", {"attempt_id": claimed["attempt_id"]})
        identity = {"account": "a1", "contact_guid": "u1",
                    "campaign_hash": plan["campaign_hash"], "kind": KIND_ANNOUNCE}
        state = self.db.get("delivery_states", identity)
        self.assertEqual(attempt["result"], DELIVERY_UNKNOWN)
        self.assertIsNone(attempt["server_msg_id"])
        self.assertEqual(state["state"], DELIVERY_UNKNOWN)
        self.assertEqual(self.db.count("delivery_receipts"), 0)

        self.repo.record_verification(dict(claimed), {"state": DELIVERY_CONFIRMED_SENT})
        verification = self.db.query_one("SELECT * FROM delivery_verifications")
        self.assertEqual(verification["state"], DELIVERY_UNKNOWN)
        self.assertIsNone(verification["message_id"])
        self.assertEqual(self.db.get("delivery_states", identity)["state"], DELIVERY_UNKNOWN)

    def test_verification_rejects_missing_text_and_cross_identity_attempt(self):
        plan = self.prepare()
        claimed = self.repo.claim_next("a1", plan["job_id"], "worker")
        intelligence = ContactIntelligence(self.repo)
        missing_text = dict(claimed)
        missing_text["text"] = ""
        self.assertEqual(intelligence.verify_operation("a1", missing_text)["state"], DELIVERY_UNKNOWN)
        wrong_job = dict(claimed)
        wrong_job["job_id"] = claimed["job_id"] + 1
        self.assertEqual(intelligence.verify_operation("a1", wrong_job)["state"], DELIVERY_UNKNOWN)
        wrong_request = dict(claimed)
        wrong_request["request_id"] = "different-request"
        self.assertEqual(intelligence.verify_operation("a1", wrong_request)["state"], DELIVERY_UNKNOWN)

    def test_new_claim_clears_stale_current_receipt_ids(self):
        plan = self.prepare()
        first = self.repo.claim_next("a1", plan["job_id"], "worker")
        self.repo.complete_attempt(first["attempt_id"], DeliveryVerdict(
            DELIVERY_CONFIRMED_SENT, message_id="old-m", conversation_id="conv-old"))
        identity = {"account": "a1", "contact_guid": "u1",
                    "campaign_hash": plan["campaign_hash"], "kind": KIND_ANNOUNCE}
        self.db.execute("UPDATE delivery_states SET state='CONFIRMED_FAILED' WHERE account='a1' AND contact_guid='u1' AND campaign_hash=? AND kind=?",
                        (plan["campaign_hash"], KIND_ANNOUNCE))
        self.db.execute("UPDATE processing_queue SET status='QUEUED',eligible=1 WHERE account='a1' AND contact_guid='u1' AND campaign_hash=? AND kind=?",
                        (plan["campaign_hash"], KIND_ANNOUNCE))
        second = self.repo.claim_next("a1", plan["job_id"], "worker-2")
        self.assertIsNotNone(second)
        current = self.db.get("delivery_states", identity)
        self.assertEqual(current["state"], DELIVERY_UNKNOWN)
        self.assertIsNone(current["message_id"])
        self.assertIsNone(current["conversation_id"])
        self.assertEqual(self.db.count("delivery_receipts"), 1)

    def test_history_conflicts_preserve_evidence_and_block_verification(self):
        plan = self.prepare()
        claimed = self.repo.claim_next("a1", plan["job_id"], "worker")
        intelligence = ContactIntelligence(self.repo)
        intelligence.ingest_messages("a1", "conv-1", "u1", [{
            "message_id": "m1", "object_guid": "u1", "rnd": str(claimed["rnd"]),
            "text": "hello", "sender_guid": "me"}])
        # A partial refresh may fill missing fields but cannot erase them.
        intelligence.ingest_messages("a1", "conv-1", "u1", [{
            "message_id": "m1", "object_guid": "u1", "text": "hello"}])
        row = self.db.get("conversation_messages", {
            "account": "a1", "conversation_id": "conv-1", "message_id": "m1"})
        self.assertEqual(row["sender_guid"], "me")
        self.assertEqual(row["request_id"], str(claimed["rnd"]))
        intelligence.ingest_messages("a1", "conv-1", "u1", [{
            "message_id": "m1", "object_guid": "u1", "rnd": "different",
            "text": "changed", "sender_guid": "other"}])
        conflict = self.db.get("conversation_messages", {
            "account": "a1", "conversation_id": "conv-1", "message_id": "m1"})
        self.assertEqual(conflict["status"], "CONFLICT")
        self.assertEqual(conflict["sender_guid"], "me")
        self.assertEqual(conflict["request_id"], str(claimed["rnd"]))
        # The original hash, not the conflicting body hash, remains stored.
        self.assertEqual(conflict["text_hash"], row["text_hash"])
        verdict = intelligence.verify_operation("a1", claimed)
        self.assertEqual(verdict["state"], DELIVERY_UNKNOWN)
        before = self.db.count("conversation_messages")
        intelligence.ingest_messages("a1", "conv-1", "u1", [{
            "message_id": "other-peer", "object_guid": "u2", "text": "hello", "sender_guid": "me"}])
        self.assertEqual(self.db.count("conversation_messages"), before)

    def test_user_info_identity_mismatch_is_not_reviewed(self):
        class WrongUser:
            async def get_user_info(self, _guid):
                return {"user": {"user_guid": "somebody-else", "first_name": "Wrong"}}
        intelligence = ContactIntelligence(self.repo)
        self.repo.ensure_contact("a1", {"guid": "u1", "first_name": "Right"})
        import asyncio
        evidence = asyncio.run(intelligence.fetch_history(WrongUser(), "a1", "u1"))
        self.assertEqual(evidence["user_error"], "identity_mismatch")
        self.assertIsNone(self.db.get("contacts", {"account": "a1", "guid": "u1"})["reviewed_at"])

    def test_v1_rate_limit_schema_is_upgraded_without_losing_events(self):
        path = os.path.join(self.root, "old.db")
        con = sqlite3.connect(path)
        con.executescript("""
        CREATE TABLE schema_version (version INTEGER PRIMARY KEY, upgraded_at TEXT NOT NULL);
        INSERT INTO schema_version VALUES (1, 'old');
        CREATE TABLE rate_limit_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT, account TEXT NOT NULL, scope TEXT NOT NULL,
            campaign_hash TEXT, error_code TEXT, error_text TEXT, detected_at TEXT NOT NULL,
            lift_at INTEGER, temporary INTEGER NOT NULL DEFAULT 1,
            status TEXT NOT NULL DEFAULT 'ACTIVE', created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
        INSERT INTO rate_limit_events
        (account,scope,campaign_hash,error_code,error_text,detected_at,lift_at,temporary,status,created_at,updated_at)
        VALUES ('a1','account','c','TOO_REQUESTS','wait','2026-01-01',NULL,1,'ACTIVE','old','old');
        """)
        con.close()
        db = DeliveryDB(path)
        try:
            columns = {r["name"]: r for r in db.query("PRAGMA table_info(rate_limit_events)")}
            self.assertEqual(columns["temporary"]["notnull"], 0)
            self.assertIn("contact_guid", columns)
            self.assertIn("kind", columns)
            self.assertEqual(db.count("rate_limit_events"), 1)
            db.execute("INSERT INTO rate_limit_events (account,scope,detected_at,temporary,created_at,updated_at) VALUES ('a2','account','now',NULL,'now','now')")
            self.assertIsNone(db.query_one("SELECT temporary FROM rate_limit_events WHERE account='a2'")["temporary"])
        finally:
            db.close()

    def test_legacy_short_hash_does_not_merge_kinds_or_accounts(self):
        root = tempfile.mkdtemp(prefix="xart-legacy-collision-")
        self.addCleanup(lambda: shutil.rmtree(root, ignore_errors=True))
        with open(os.path.join(root, "sent_old_abcdef12.txt"), "w", encoding="utf-8") as f:
            f.write("u1\n")
        with open(os.path.join(root, "ver_old_abcdef12.txt"), "w", encoding="utf-8") as f:
            f.write("u1\n")
        db, _, _ = open_engine_db(root)
        self.addCleanup(db.close)
        self.assertEqual(db.count("campaigns"), 2)
        self.assertEqual({r["kind"] for r in db.query("SELECT kind FROM campaigns")}, {KIND_ANNOUNCE, KIND_VERIFY})
        self.assertEqual(db.count("delivery_states"), 2)

    def test_conversation_peer_reassignment_is_rejected(self):
        self.repo.ensure_conversation("a1", "peer-a", "conversation-1", "private")
        with self.assertRaises(ValueError):
            self.repo.ensure_conversation("a1", "peer-b", "conversation-1", "private")
        row = self.repo.db.get("conversations", {"account": "a1", "conversation_id": "conversation-1"})
        self.assertEqual(row["peer_guid"], "peer-a")

    def test_attempt_rows_default_to_zero_transport_attempts(self):
        cursor = self.db.execute(
            """INSERT INTO message_attempts
            (account,contact_guid,campaign_hash,kind,attempt_no,result,created_at,updated_at)
            VALUES ('a1','u1','c1','announce',1,'CONFIRMED_SENT',?,?)""",
            (now_iso(), now_iso()))
        attempt = self.db.get("message_attempts", {"attempt_id": cursor.lastrowid})
        self.assertEqual(attempt["transport_attempts"], 0)

    def test_open_engine_db_backs_up_before_schema_upgrade(self):
        root = tempfile.mkdtemp(prefix="xart-backup-migration-")
        self.addCleanup(lambda: shutil.rmtree(root, ignore_errors=True))
        path = os.path.join(root, "shad.db")
        con = sqlite3.connect(path)
        con.executescript("""
        CREATE TABLE schema_version (version INTEGER PRIMARY KEY, upgraded_at TEXT NOT NULL);
        INSERT INTO schema_version VALUES (1, 'old');
        CREATE TABLE migration_state (name TEXT PRIMARY KEY, status TEXT NOT NULL, payload TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
        INSERT INTO migration_state VALUES ('legacy_v1','done','{}','old','old');
        CREATE TABLE rate_limit_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT, account TEXT NOT NULL, scope TEXT NOT NULL,
            campaign_hash TEXT, error_code TEXT, error_text TEXT, detected_at TEXT NOT NULL,
            lift_at INTEGER, temporary INTEGER NOT NULL DEFAULT 1,
            status TEXT NOT NULL DEFAULT 'ACTIVE', created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
        """)
        con.close()
        db, backup, _ = open_engine_db(root)
        try:
            self.assertIsNotNone(backup)
            self.assertTrue(os.path.isfile(backup["path"]))
            import zipfile
            with zipfile.ZipFile(backup["path"]) as z:
                self.assertIn("shad.db", z.namelist())
                self.assertIsNone(z.testzip())
        finally:
            db.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
