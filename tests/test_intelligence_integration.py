import asyncio
import json
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, "python")
from xart import bridge, db as xdb


class FakeClient:
    def __init__(self, fail_guids=None, timeout_guids=None):
        self.sent = []
        self.fail_guids = set(fail_guids or [])
        self.timeout_guids = set(timeout_guids or [])

    async def send_message(self, guid, text):
        await asyncio.sleep(0.001)
        if guid in self.timeout_guids:
            raise asyncio.TimeoutError("simulated network timeout")
        if guid in self.fail_guids:
            raise RuntimeError("simulated send error")
        self.sent.append((guid, text))
        return {"message_id": f"srv-{len(self.sent)}"}


class FakeJob:
    def __init__(self):
        self.ok = 0
        self.fail = 0
        self.skip = 0
        self.processed = 0
        self.stop = False
        self.reason = ""
        self.last_error = ""
        self.logs = []
        self.op_id = "fake-op"
        self.op_ids = {}

    def add_log(self, msg):
        self.logs.append(msg)


class TestSmartDuplicateIntegration(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = os.path.join(self.tmp.name, "home")
        self.data = os.path.join(self.tmp.name, "data")
        os.makedirs(self.home, exist_ok=True)
        os.makedirs(self.data, exist_ok=True)
        bridge._state["ready"] = False
        bridge._state["db"] = None
        bridge.init(self.home, self.data)

    def tearDown(self):
        d = bridge._state.get("db")
        if d is not None:
            d.close()
        bridge._state["db"] = None
        bridge._state["ready"] = False
        self.tmp.cleanup()

    def test_cross_account_persistence_after_reopen(self):
        res1 = json.loads(bridge.call("db_record_send", json.dumps({
            "account": "accA",
            "guid": "u100",
            "kind": "main",
            "body": "سلام وقت بخیر",
            "status": "sent",
            "server_message_id": "msg-100",
        })))
        self.assertTrue(res1["ok"])

        # Close and reopen DB file to simulate full app restart
        bridge._state["db"].close()
        bridge._state["db"] = None

        chk = json.loads(bridge.call("db_cross_account_stats", json.dumps({
            "account": "accB",
            "kind": "main",
            "body": "سلام\u200cوقت بخير",
            "guids": ["u100", "u200"],
        })))
        self.assertTrue(chk["ok"])
        data = chk["data"]
        self.assertEqual(data["sent_by_current"], [])
        self.assertEqual(len(data["sent_by_other"]), 1)
        self.assertEqual(data["sent_by_other"][0]["guid"], "u100")
        self.assertEqual(data["sent_by_other"][0]["account"], "accA")
        self.assertEqual(data["eligible"], ["u200"])

    def test_run_send_skips_cross_account_duplicate_and_logs_timeout_unknown(self):
        # Pre-seed u1 as already sent from accA
        bridge._get_db().record_send_result("accA", "u1", "main", "Test Campaign", "sent", server_message_id="s1")

        client = FakeClient(timeout_guids=["u2"], fail_guids=["u3"])
        job = FakeJob()
        plan = {
            "acc": "accB",
            "kind": "announce",
            "done_file": "done_test.txt",
            "items": [
                ("u1", "Test Campaign"),
                ("u2", "Test Campaign"),
                ("u3", "Test Campaign"),
                ("u4", "Test Campaign"),
            ],
        }
        pkey = next(iter(bridge.PROFILES))
        s = {"profile": pkey, "fail_streak": 10, "auto_slow": False}
        # Override delay to keep test fast
        orig_profile = bridge.PROFILES[pkey]
        bridge.PROFILES[pkey] = (pkey, 1, (0.0, 0.0))
        try:
            asyncio.run(bridge._run_send(job, client, plan, s))
        finally:
            bridge.PROFILES[pkey] = orig_profile

        # u1 must be skipped, u4 sent, u2 unknown, u3 failed
        self.assertEqual([g for g, _ in client.sent], ["u4"])
        self.assertEqual(job.skip, 1)
        self.assertEqual(job.ok, 1)
        self.assertEqual(job.fail, 2)

        stats = bridge._get_db().batch_classify_cross_account("accB", "main", "Test Campaign", ["u1", "u2", "u3", "u4"])
        self.assertEqual(len(stats["sent_by_other"]), 1)
        self.assertEqual(stats["sent_by_current"], ["u4"])
        self.assertEqual(stats["unknown"], ["u2"])
        self.assertEqual(stats["failed"], ["u3"])

    def test_10k_row_benchmark(self):
        db = bridge._get_db()
        cur = db.conn.cursor()
        now = int(time.time())
        h = xdb.content_hash("Benchmark Message")
        rows = [
            ("accA" if i % 2 == 0 else "accB", f"u{i}", None, "main", h, "Benchmark Message", "sent", f"m{i}", "", now)
            for i in range(10000)
        ]
        cur.executemany(
            "INSERT INTO message_history (account, guid, campaign_id, kind, content_hash, body, status, server_message_id, error, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            rows,
        )
        db.conn.commit()

        sample_guids = [f"u{i}" for i in range(0, 500)] + [f"new{i}" for i in range(100)]
        r = db.batch_classify_cross_account("accA", "main", "Benchmark Message", sample_guids)
        self.assertEqual(len(r["sent_by_current"]), 250)
        self.assertEqual(len(r["sent_by_other"]), 250)
        self.assertEqual(len(r["eligible"]), 100)
        self.assertLess(r["elapsed_ms"], 500.0)
        print(f"BENCHMARK_10K_ELAPSED_MS={r['elapsed_ms']}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
