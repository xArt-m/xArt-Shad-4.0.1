"""Duplicate-send prevention: ledger, operations, concurrency, crash recovery.

These tests exercise the real code paths in `xart.db` and `xart.bridge._run_send`,
not mocks of the guarantee.
"""
import asyncio
import os
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, "python")
from xart import bridge
from xart.db import ShadDB

MAIN = "متن کمپین یکتا"
VERIFY = "کد شما {phone}"


class TestSendLedger(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = ShadDB(os.path.join(self.tmp.name, "ledger.db"))

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def test_second_claim_is_refused(self):
        ok1, r1 = self.db.reserve_send("acc", "main", MAIN, "u1", "op1")
        ok2, r2 = self.db.reserve_send("acc", "main", MAIN, "u1", "op2")
        self.assertTrue(ok1)
        self.assertFalse(ok2)
        self.assertEqual(r2["operation_id"], "op1")
        self.assertEqual(r2["state"], "reserved")

    def test_sent_stays_claimed_forever(self):
        self.db.reserve_send("acc", "main", MAIN, "u1", "op1")
        self.db.finalize_send("acc", "main", MAIN, "u1", "sent", "srv-9")
        for attempt in range(3):
            ok, row = self.db.reserve_send("acc", "main", MAIN, "u1", "op%d" % attempt)
            self.assertFalse(ok)
            self.assertEqual(row["state"], "sent")
            self.assertEqual(row["server_message_id"], "srv-9")

    def test_unknown_is_not_retried_automatically(self):
        self.db.reserve_send("acc", "main", MAIN, "u1", "op1")
        self.db.finalize_send("acc", "main", MAIN, "u1", "unknown", error="Timeout")
        ok, row = self.db.reserve_send("acc", "main", MAIN, "u1", "op2", allow_failed=True)
        self.assertFalse(ok)
        self.assertEqual(row["state"], "unknown")

    def test_failed_can_be_retried_only_when_explicitly_allowed(self):
        self.db.reserve_send("acc", "main", MAIN, "u1", "op1")
        self.db.finalize_send("acc", "main", MAIN, "u1", "failed", error="Flood")
        ok, _ = self.db.reserve_send("acc", "main", MAIN, "u1", "op2")
        self.assertFalse(ok)
        ok, row = self.db.reserve_send("acc", "main", MAIN, "u1", "op3", allow_failed=True)
        self.assertTrue(ok)
        self.assertEqual(row["attempts"], 2)

    def test_concurrent_workers_only_one_wins(self):
        """16 threads race for the same claim; exactly one must obtain it."""
        results = []
        barrier = threading.Barrier(16)

        def worker(i):
            db = ShadDB(os.path.join(self.tmp.name, "ledger.db"))
            barrier.wait()
            ok, _ = db.reserve_send("acc", "main", MAIN, "u1", "op%d" % i)
            results.append(ok)
            db.close()

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(16)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(results.count(True), 1, results)

    def test_different_texts_are_independent(self):
        self.assertTrue(self.db.reserve_send("acc", "main", MAIN, "u1", "op1")[0])
        self.assertTrue(self.db.reserve_send("acc", "main", MAIN + " ۲", "u1", "op2")[0])
        self.assertTrue(self.db.reserve_send("acc", "verify", MAIN, "u1", "op3")[0])

    def test_accounts_are_isolated(self):
        self.assertTrue(self.db.reserve_send("acc1", "main", MAIN, "u1", "op1")[0])
        self.assertTrue(self.db.reserve_send("acc2", "main", MAIN, "u1", "op2")[0])

    def test_release_only_frees_untransmitted_claims(self):
        self.db.reserve_send("acc", "main", MAIN, "u1", "op1")
        self.db.release_send("acc", "main", MAIN, "u1")
        self.assertTrue(self.db.reserve_send("acc", "main", MAIN, "u1", "op2")[0])
        self.db.finalize_send("acc", "main", MAIN, "u1", "sent")
        self.db.release_send("acc", "main", MAIN, "u1")
        self.assertFalse(self.db.reserve_send("acc", "main", MAIN, "u1", "op3")[0])


class TestOperations(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = ShadDB(os.path.join(self.tmp.name, "ops.db"))

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def test_two_concurrent_operations_on_one_campaign_are_refused(self):
        a = self.db.start_operation("op1", "announce", "acc", "acc|main|h")
        b = self.db.start_operation("op2", "announce", "acc", "acc|main|h")
        self.assertTrue(a["started"])
        self.assertFalse(b["started"])
        self.assertEqual(b["reason"], "already_running")
        self.assertEqual(b["active"]["id"], "op1")

    def test_finished_operation_frees_the_campaign(self):
        self.db.start_operation("op1", "announce", "acc", "acc|main|h")
        self.db.finish_operation("op1", "done")
        self.assertTrue(self.db.start_operation("op2", "announce", "acc", "acc|main|h")["started"])

    def test_different_campaigns_run_in_parallel(self):
        self.assertTrue(self.db.start_operation("op1", "announce", "acc", "acc|main|h1")["started"])
        self.assertTrue(self.db.start_operation("op2", "announce", "acc", "acc|verify|h2")["started"])

    def test_crash_recovery_never_leaves_silent_reservations(self):
        self.db.start_operation("op1", "announce", "acc", "acc|main|h")
        self.db.reserve_send("acc", "main", MAIN, "u1", "op1")
        self.db.conn.execute("UPDATE operations SET updated_at=1")
        self.db.conn.execute("UPDATE send_ledger SET updated_at=1")
        self.db.conn.commit()
        out = self.db.recover_stale_operations(60)
        self.assertEqual(out["operations"], 1)
        self.assertEqual(out["claims"], 1)
        self.assertEqual(self.db.operation("op1")["state"], "failed")
        ok, row = self.db.reserve_send("acc", "main", MAIN, "u1", "op2", allow_failed=True)
        self.assertFalse(ok)                       # interrupted ⇒ unknown, not retried
        self.assertEqual(row["state"], "unknown")
        self.assertTrue(self.db.start_operation("op2", "announce", "acc", "acc|main|h")["started"])


class _Client:
    """Deterministic client: counts every real transmission per (guid, text)."""

    def __init__(self, fail_first_unknown=False):
        self.sent = []
        self.fail_first_unknown = fail_first_unknown

    async def send_message(self, guid, text):
        if self.fail_first_unknown and (guid, text) not in self.sent:
            self.sent.append((guid, text))
            raise asyncio.TimeoutError("no answer")
        self.sent.append((guid, text))
        return {"message_id": "srv-%s" % guid}


class TestRunSendDuplicates(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = ShadDB(os.path.join(self.tmp.name, "run.db"))
        bridge._state["db"] = self.db
        bridge.store.init(os.path.join(self.tmp.name, "home"))
        bridge.store.save_msg(MAIN)
        bridge.store.save_settings({**bridge.store.load_settings(), "profile": "balanced"})

    def tearDown(self):
        bridge._state["db"] = None
        self.db.close()
        self.tmp.cleanup()

    def _job(self, items):
        job = bridge.JobState([{
            "acc": "acc", "kind": "announce", "items": items,
            "done_file": "done_test.txt", "tag": "t", "hash": "h",
        }])
        job.op_ids = {"acc": job.op_id}
        return job

    def test_duplicate_items_in_one_queue_are_sent_once(self):
        job = self._job([("u1", MAIN), ("u1", MAIN), ("u2", MAIN)])
        client = _Client()
        asyncio.new_event_loop().run_until_complete(bridge._run_send(job, client, job.plan[0], bridge.store.load_settings()))
        self.assertEqual(sorted(g for g, _ in client.sent), ["u1", "u2"])
        self.assertEqual(job.skip, 1)
        self.assertEqual(job.ok, 2)

    def test_second_run_of_same_operation_transmits_nothing(self):
        for _ in range(2):
            job = self._job([("u1", MAIN), ("u2", MAIN)])
            client = _Client()
            asyncio.new_event_loop().run_until_complete(
                bridge._run_send(job, client, job.plan[0], bridge.store.load_settings()))
            if _ == 0:
                self.assertEqual(len(client.sent), 2)
                self.first = list(client.sent)
        self.assertEqual(len(client.sent), 0)
        self.assertEqual(self.db.ledger_counts("acc", "main", MAIN), {"sent": 2})

    def test_timeout_marks_unknown_and_blocks_retry(self):
        job = self._job([("u1", MAIN)])
        client = _Client(fail_first_unknown=True)
        asyncio.new_event_loop().run_until_complete(
            bridge._run_send(job, client, job.plan[0], bridge.store.load_settings()))
        self.assertEqual(self.db.ledger_counts("acc", "main", MAIN), {"unknown": 1})
        job2 = self._job([("u1", MAIN)])
        client2 = _Client()
        asyncio.new_event_loop().run_until_complete(
            bridge._run_send(job2, client2, job2.plan[0], bridge.store.load_settings()))
        self.assertEqual(client2.sent, [])


class TestRecipientStateAfterSend(unittest.TestCase):
    def test_main_sent_state_and_verify_gate(self):
        tmp = tempfile.TemporaryDirectory()
        db = ShadDB(os.path.join(tmp.name, "s.db"))
        db.upsert_contact("acc", "u1", phone="09120000001")
        db.upsert_contact("acc", "u2", phone="09120000002")
        db.record_send_result("acc", "u1", "main", MAIN, "sent", "m1")
        kept, _, _ = db.audience_filter("acc", "main_sent_no_verify", ["u1", "u2"], MAIN, VERIFY)
        self.assertEqual(kept, ["u1"])   # stage 2 never starts on its own
        db.close()
        tmp.cleanup()


if __name__ == "__main__":
    unittest.main(verbosity=2)
