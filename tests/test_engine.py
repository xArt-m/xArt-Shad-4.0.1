"""Twenty executable acceptance scenarios for the persistent delivery engine.

All server behavior in this file is a controlled mock.  It is not represented
as a real Shad service test.  Run with: python tests/test_engine.py
"""
import asyncio
import hashlib
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "python"))

from xart.engine.backup import open_engine_db
from xart.engine.constants import *
from xart.engine.contacts import ContactIntelligence
from xart.engine.ids import message_key, public_hash
from xart.engine.repository import DeliveryRepository
from xart.engine.runner import SendEngine
from xart.engine.schema import DeliveryDB
from xart.engine.verdict import DeliveryVerdict, classify_send_attempt


async def no_sleep(_seconds):
    return None


class TooRequests(Exception):
    status_det = "TOO_REQUESTS"
    dev_message = "Too many requests. Try again in 30 seconds"


class InvalidInput(Exception):
    status_det = "INVALID_INPUT"
    dev_message = "invalid recipient"


class FakeClient:
    def __init__(self, behavior=None):
        self.behavior = behavior or (lambda data: {"message_id": "m-" + data["object_guid"],
                                                   "object_guid": data["object_guid"],
                                                   "rnd": data.get("rnd")})
        self.calls = []

    async def request(self, method, input, on_request_sent=None):
        assert method == "sendMessage"
        self.calls.append(dict(input))
        if on_request_sent is not None:
            on_request_sent()
        result = self.behavior(dict(input))
        if hasattr(result, "__await__"):
            result = await result
        return result

    async def get_me(self):
        return {"user": {"user_guid": "me", "first_name": "Me", "phone": "989120000000"}}

    async def get_contacts(self):
        return {"users": [], "total": 0}

    def disconnect(self):
        return None


class EngineScenarios(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="xart-engine-test-")
        self.db, self.backup, _ = open_engine_db(self.root)
        self.repo = DeliveryRepository(self.db)
        self.repo.ensure_account("a1", guid="me")
        self.repo.ensure_account("a2", guid="other-me")

    def tearDown(self):
        try:
            self.db.close()
        except Exception:
            pass
        shutil.rmtree(self.root, ignore_errors=True)

    def prepare(self, account="a1", contacts=("u1",), kind=KIND_ANNOUNCE, text="hello"):
        key = message_key(text)
        candidates = []
        for guid in contacts:
            self.repo.ensure_contact(account, {"guid": guid, "first_name": guid, "phone": "989120000001"})
            self.repo.set_preference(account, guid, consent=CONSENT_GRANTED, scope="own_contacts")
            candidates.append({"contact_guid": guid, "eligible": True, "payload": {"text": text}})
        prep = self.repo.prepare_job(account, key, public_hash(text), kind, text, key, text, candidates)
        return {"job_id": prep["job_id"], "account": account, "campaign_hash": key,
                "kind": kind, "tag": kind, "total": prep["total"]}

    def engine(self, clients=None, timeout=0.2):
        clients = clients or {}
        async def provider(account):
            value = clients.get(account, FakeClient())
            if isinstance(value, BaseException):
                raise value
            return value
        return SendEngine(self.repo, provider, lambda: {"profile": "1", "fail_streak": 6},
                          sleep=no_sleep, request_timeout=timeout)

    def run_engine(self, engine, plans):
        async def go():
            await engine.start(plans, "1")
            await engine.wait()
            return engine.last_run.snapshot()
        return asyncio.run(go())

    def test_01_successful_response_is_confirmed(self):
        client = FakeClient()
        plan = self.prepare()
        snap = self.run_engine(self.engine({"a1": client}), [plan])
        self.assertEqual(snap["ok"], 1)
        state = self.db.get("delivery_states", {"account": "a1", "contact_guid": "u1",
                                                 "campaign_hash": plan["campaign_hash"], "kind": KIND_ANNOUNCE})
        self.assertEqual(state["state"], DELIVERY_CONFIRMED_SENT)
        self.assertEqual(state["message_id"], "m-u1")

    def test_02_accepted_but_response_lost_is_unknown(self):
        def lost(_data):
            raise ConnectionError("response connection lost after request")
        plan = self.prepare()
        self.run_engine(self.engine({"a1": FakeClient(lost)}), [plan])
        state = self.db.get("delivery_states", {"account": "a1", "contact_guid": "u1",
                                                 "campaign_hash": plan["campaign_hash"], "kind": KIND_ANNOUNCE})
        self.assertEqual(state["state"], DELIVERY_UNKNOWN)
        self.assertEqual(len(self.db.query("SELECT * FROM message_attempts")), 1)

    def test_03_incomplete_success_response_is_unknown(self):
        plan = self.prepare()
        self.run_engine(self.engine({"a1": FakeClient(lambda _data: {"status": "OK"})}), [plan])
        state = self.db.get("delivery_states", {"account": "a1", "contact_guid": "u1",
                                                 "campaign_hash": plan["campaign_hash"], "kind": KIND_ANNOUNCE})
        self.assertEqual(state["state"], DELIVERY_UNKNOWN)

    def test_04_timeout_is_not_definitive_failure(self):
        async def slow(_data):
            await asyncio.sleep(1)
        plan = self.prepare()
        self.run_engine(self.engine({"a1": FakeClient(slow)}, timeout=0.05), [plan])
        state = self.db.get("delivery_states", {"account": "a1", "contact_guid": "u1",
                                                 "campaign_hash": plan["campaign_hash"], "kind": KIND_ANNOUNCE})
        self.assertEqual(state["state"], DELIVERY_UNKNOWN)
        self.assertNotEqual(state["state"], DELIVERY_CONFIRMED_FAILED)

    def test_05_rate_limit_is_independent_state(self):
        plan = self.prepare()
        self.run_engine(self.engine({"a1": FakeClient(lambda _data: (_ for _ in ()).throw(TooRequests()))}), [plan])
        state = self.db.get("delivery_states", {"account": "a1", "contact_guid": "u1",
                                                 "campaign_hash": plan["campaign_hash"], "kind": KIND_ANNOUNCE})
        self.assertEqual(state["state"], DELIVERY_RATE_LIMITED)
        self.assertNotEqual(state["state"], DELIVERY_CONFIRMED_FAILED)
        self.assertEqual(self.db.count("rate_limit_events"), 1)

    def test_06_rate_limit_with_receipt_keeps_acceptance_evidence(self):
        class AcceptedLimit(TooRequests):
            def __init__(self):
                super().__init__("limited")
                self.response = {"message_id": "accepted-1", "status_det": "TOO_REQUESTS"}
        def accepted_limit(data):
            error = AcceptedLimit()
            error.response.update({"object_guid": data["object_guid"], "rnd": data["rnd"]})
            raise error
        plan = self.prepare()
        self.run_engine(self.engine({"a1": FakeClient(accepted_limit)}), [plan])
        state = self.db.get("delivery_states", {"account": "a1", "contact_guid": "u1",
                                                 "campaign_hash": plan["campaign_hash"], "kind": KIND_ANNOUNCE})
        self.assertEqual(state["state"], DELIVERY_CONFIRMED_SENT)
        self.assertEqual(state["message_id"], "accepted-1")
        self.assertEqual(self.db.count("rate_limit_events"), 1)

    def test_07_explicit_pre_acceptance_rejection_is_failed(self):
        plan = self.prepare()
        self.run_engine(self.engine({"a1": FakeClient(lambda _data: (_ for _ in ()).throw(InvalidInput()))}), [plan])
        state = self.db.get("delivery_states", {"account": "a1", "contact_guid": "u1",
                                                 "campaign_hash": plan["campaign_hash"], "kind": KIND_ANNOUNCE})
        self.assertEqual(state["state"], DELIVERY_CONFIRMED_FAILED)

    def test_08_internet_loss_is_unknown(self):
        plan = self.prepare()
        self.run_engine(self.engine({"a1": FakeClient(lambda _data: (_ for _ in ()).throw(OSError("network unreachable")))}), [plan])
        state = self.db.get("delivery_states", {"account": "a1", "contact_guid": "u1",
                                                 "campaign_hash": plan["campaign_hash"], "kind": KIND_ANNOUNCE})
        self.assertEqual(state["state"], DELIVERY_UNKNOWN)

    def test_09_forced_close_makes_inflight_unknown(self):
        plan = self.prepare()
        claimed = self.repo.claim_next("a1", plan["job_id"], "worker-crash")
        self.assertIsNotNone(claimed)
        result = self.repo.recover_interrupted()
        self.assertEqual(result["queue"], 1)
        state = self.db.get("delivery_states", {"account": "a1", "contact_guid": "u1",
                                                 "campaign_hash": plan["campaign_hash"], "kind": KIND_ANNOUNCE})
        self.assertEqual(state["state"], DELIVERY_UNKNOWN)
        queue = self.db.get("processing_queue", {"account": "a1", "contact_guid": "u1",
                                                  "campaign_hash": plan["campaign_hash"], "kind": KIND_ANNOUNCE})
        self.assertEqual(queue["status"], "HOLD_UNKNOWN")
        self.assertEqual(queue["eligible"], 0)

    def test_10_restart_mid_campaign_preserves_checkpoint_and_holds_unknown(self):
        plan = self.prepare(contacts=("u1", "u2"))
        first = self.repo.claim_next("a1", plan["job_id"], "w1")
        self.repo.complete_attempt(first["attempt_id"], DeliveryVerdict(DELIVERY_CONFIRMED_SENT, message_id="m1"))
        second = self.repo.claim_next("a1", plan["job_id"], "w1")
        self.repo.complete_attempt(second["attempt_id"], DeliveryVerdict(DELIVERY_UNKNOWN))
        self.db.close()
        self.db = DeliveryDB(os.path.join(self.root, "shad.db"))
        self.repo = DeliveryRepository(self.db)
        recovered = self.repo.recover_interrupted()
        self.assertEqual(recovered["jobs"], 1)
        self.assertEqual(self.repo.job_row(plan["job_id"])["status"], "INTERRUPTED")
        again = self.prepare(contacts=("u1", "u2"))
        self.assertEqual(again["total"], 0)
        self.assertEqual(self.db.count("campaign_checkpoints"), 2)

    def test_11_rerun_never_resends_confirmed(self):
        client = FakeClient()
        plan = self.prepare()
        self.run_engine(self.engine({"a1": client}), [plan])
        again = self.prepare()
        self.assertEqual(again["total"], 0)
        self.assertEqual(len(client.calls), 1)

    def test_12_two_workers_cannot_claim_same_operation(self):
        plan = self.prepare()
        results = []
        barrier = threading.Barrier(2)
        def worker(name):
            barrier.wait()
            results.append(self.repo.claim_next("a1", plan["job_id"], name))
        threads = [threading.Thread(target=worker, args=("w1",)), threading.Thread(target=worker, args=("w2",))]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(sum(x is not None for x in results), 1)
        self.assertEqual(self.db.count("message_attempts"), 1)

    def test_13_multiple_accounts_run_independently(self):
        p1, p2 = self.prepare("a1", ("u1",)), self.prepare("a2", ("u2",))
        c1, c2 = FakeClient(), FakeClient()
        snap = self.run_engine(self.engine({"a1": c1, "a2": c2}), [p1, p2])
        self.assertEqual(snap["ok"], 2)
        self.assertEqual(len(c1.calls), 1)
        self.assertEqual(len(c2.calls), 1)

    def test_duplicate_account_plan_is_rejected(self):
        first = self.prepare("a1", ("u1",), text="first")
        second = self.prepare("a1", ("u2",), text="second")
        with self.assertRaises(RuntimeError):
            asyncio.run(self.engine().start([first, second], "1"))
        self.assertEqual(self.repo.job_row(first["job_id"])["status"], JOB_PENDING)
        self.assertEqual(self.repo.job_row(second["job_id"])["status"], JOB_PENDING)

    def test_14_one_account_failure_does_not_stop_other(self):
        p1, p2 = self.prepare("a1", ("u1",)), self.prepare("a2", ("u2",))
        good = FakeClient()
        snap = self.run_engine(self.engine({"a1": RuntimeError("account connect failed"), "a2": good}), [p1, p2])
        self.assertEqual(snap["ok"], 1)
        self.assertEqual(len(good.calls), 1)
        self.assertEqual(self.repo.job_row(p1["job_id"])["status"], JOB_STOPPED)
        self.assertEqual(self.repo.job_row(p2["job_id"])["status"], JOB_FINISHED)

    def test_15_database_reopens_with_real_state(self):
        plan = self.prepare()
        claimed = self.repo.claim_next("a1", plan["job_id"], "w")
        self.repo.complete_attempt(claimed["attempt_id"], DeliveryVerdict(DELIVERY_CONFIRMED_SENT, message_id="persisted"))
        self.db.close()
        self.db = DeliveryDB(os.path.join(self.root, "shad.db"))
        self.repo = DeliveryRepository(self.db)
        state = self.db.get("delivery_states", {"account": "a1", "contact_guid": "u1",
                                                 "campaign_hash": plan["campaign_hash"], "kind": KIND_ANNOUNCE})
        self.assertEqual(state["state"], DELIVERY_CONFIRMED_SENT)
        self.assertEqual(self.repo.report()["ok"], 1)

    def test_16_legacy_migration_backs_up_and_does_not_invent_receipt(self):
        self.db.close()
        legacy = tempfile.mkdtemp(prefix="xart-legacy-")
        self.addCleanup(lambda: shutil.rmtree(legacy, ignore_errors=True))
        short = hashlib.md5(b"old message").hexdigest()[:8]
        with open(os.path.join(legacy, "accounts.json"), "w", encoding="utf-8") as f:
            json.dump({"old": {"name": "Old"}}, f)
        with open(os.path.join(legacy, "contacts_old.json"), "w", encoding="utf-8") as f:
            json.dump({"users": [{"guid": "old-u", "first_name": "Old"}]}, f)
        with open(os.path.join(legacy, "campaigns.json"), "w", encoding="utf-8") as f:
            json.dump({short: {"preview": "old"}}, f)
        with open(os.path.join(legacy, "sent_old_%s.txt" % short), "w", encoding="utf-8") as f:
            f.write("old-u\n")
        db, backup, counts = open_engine_db(legacy)
        self.addCleanup(db.close)
        self.assertTrue(os.path.exists(backup["path"]))
        with zipfile.ZipFile(backup["path"]) as z:
            self.assertIsNone(z.testzip())
        state = db.get("delivery_states", {"account": "old", "contact_guid": "old-u"})
        self.assertEqual(state["state"], DELIVERY_UNKNOWN)
        self.assertEqual(counts["operations"], 1)

    def test_17_duplicate_contact_is_rejected_by_unique_constraint(self):
        self.repo.ensure_contact("a1", {"guid": "same", "first_name": "One"})
        self.repo.ensure_contact("a1", {"guid": "same", "first_name": "Two"})
        self.assertEqual(self.db.count("contacts", {"account": "a1", "guid": "same"}), 1)
        self.assertEqual(self.db.get("contacts", {"account": "a1", "guid": "same"})["first_name"], "Two")

    def test_18_main_message_and_confirmation_are_independent(self):
        announce = self.prepare(kind=KIND_ANNOUNCE, text="announcement")
        verify = self.prepare(kind=KIND_VERIFY, text="phone {phone}")
        first = self.repo.claim_next("a1", announce["job_id"], "w")
        self.repo.complete_attempt(first["attempt_id"], DeliveryVerdict(DELIVERY_CONFIRMED_SENT, message_id="main-1"))
        astate = self.db.get("delivery_states", {"account": "a1", "contact_guid": "u1",
                                                  "campaign_hash": announce["campaign_hash"], "kind": KIND_ANNOUNCE})
        vstate = self.db.get("delivery_states", {"account": "a1", "contact_guid": "u1",
                                                  "campaign_hash": verify["campaign_hash"], "kind": KIND_VERIFY})
        self.assertEqual(astate["state"], DELIVERY_CONFIRMED_SENT)
        self.assertIsNone(vstate)
        self.assertEqual(self.repo.job_snapshot(verify["job_id"])["remaining"], 1)

    def test_19_unknown_can_be_verified_with_stable_evidence_not_text_alone(self):
        plan = self.prepare()
        claimed = self.repo.claim_next("a1", plan["job_id"], "w")
        self.repo.complete_attempt(claimed["attempt_id"], DeliveryVerdict(DELIVERY_UNKNOWN))
        intelligence = ContactIntelligence(self.repo)
        intelligence.ingest_messages("a1", "conv-1", "u1", [{
            "message_id": "server-1", "rnd": str(claimed["rnd"]), "text": "hello", "sender_guid": "me"}])
        operation = dict(claimed)
        verdict = intelligence.verify_operation("a1", operation)
        self.assertEqual(verdict["state"], DELIVERY_CONFIRMED_SENT)
        self.repo.record_verification(operation, verdict)
        self.assertEqual(self.repo.report()["ok"], 1)
        # A text-only message without rnd/message-id evidence stays UNKNOWN.
        other = dict(claimed, request_id="different", rnd="different")
        self.assertEqual(intelligence.verify_operation("a1", other)["state"], DELIVERY_UNKNOWN)

    def test_shutdown_marks_inflight_unknown_and_preserves_queued_work(self):
        class SlowClient(FakeClient):
            async def request(self, method, input, on_request_sent=None):
                self.calls.append(dict(input))
                if on_request_sent is not None:
                    on_request_sent()
                await asyncio.sleep(30)

        plan = self.prepare(contacts=("u1", "u2"))
        client = SlowClient()
        engine = self.engine({"a1": client}, timeout=5)
        engine.shutdown_timeout = 0.05

        async def go():
            await engine.start([plan], "1")
            await asyncio.sleep(0.05)
            await engine.shutdown()

        asyncio.run(go())
        first = self.db.get("delivery_states", {"account": "a1", "contact_guid": "u1",
                                                 "campaign_hash": plan["campaign_hash"], "kind": KIND_ANNOUNCE})
        second = self.db.get("processing_queue", {"account": "a1", "contact_guid": "u2",
                                                   "campaign_hash": plan["campaign_hash"], "kind": KIND_ANNOUNCE})
        self.assertEqual(first["state"], DELIVERY_UNKNOWN)
        self.assertEqual(second["status"], QUEUED)
        self.assertEqual(self.repo.job_row(plan["job_id"])["status"], JOB_STOPPED)
        self.assertEqual(len(client.calls), 1)

    def test_20_dashboard_reads_real_states_and_separates_errors(self):
        plan = self.prepare(contacts=("u1", "u2", "u3", "u4"))
        expected = [DELIVERY_CONFIRMED_SENT, DELIVERY_CONFIRMED_FAILED, DELIVERY_UNKNOWN, DELIVERY_RATE_LIMITED]
        for guid, state in zip(("u1", "u2", "u3", "u4"), expected):
            claimed = self.repo.claim_next("a1", plan["job_id"], "w")
            self.assertEqual(claimed["contact_guid"], guid)
            verdict = DeliveryVerdict(state, message_id="m-" + guid if state == DELIVERY_CONFIRMED_SENT else None,
                                      error_code="E" if state != DELIVERY_CONFIRMED_SENT else None,
                                      error_text="error evidence" if state != DELIVERY_CONFIRMED_SENT else "")
            if state == DELIVERY_RATE_LIMITED:
                self.engine().rate.record("a1", plan["campaign_hash"], verdict)
            self.repo.complete_attempt(claimed["attempt_id"], verdict)
        report = self.repo.report()
        self.assertEqual((report["ok"], report["fail"], report["unknown"], report["rate_limited"]), (1, 1, 1, 1))
        self.assertGreaterEqual(len(report["errors"]), 3)
        self.assertEqual(report["per_account"][0]["ok"], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
