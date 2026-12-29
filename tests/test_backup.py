"""Offline backup/restore security and integrity tests."""
import json
import os
import shutil
import sys
import tempfile
import types
import unittest
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "python"))

from xart import bridge
from xart.engine.backup import backup_data_dir, open_engine_db
from xart.engine.repository import DeliveryRepository
from xart.engine.schema import DeliveryDB


class BackupScenarios(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="xart-backup-test-")
        self.old = (bridge.store.ROOT, bridge._db, bridge._repo, bridge._engine)
        bridge.store.init(self.root)
        self.db = DeliveryDB(os.path.join(self.root, "shad.db"))
        bridge._db = self.db
        bridge._repo = DeliveryRepository(self.db)
        bridge._engine = types.SimpleNamespace(active_run=None)
        self.repo = bridge._repo
        self.repo.ensure_account("a1", name="before")
        with open(os.path.join(self.root, "message.txt"), "w", encoding="utf-8") as f:
            f.write("before restore")
        with open(os.path.join(self.root, "settings.json"), "w", encoding="utf-8") as f:
            json.dump({"profile": "2"}, f)
        # These must never enter a backup.
        with open(os.path.join(self.root, "secret.txt"), "w", encoding="utf-8") as f:
            f.write("do not copy")
        os.makedirs(os.path.join(self.root, "nested"), exist_ok=True)
        with open(os.path.join(self.root, "nested", "session.max"), "w", encoding="utf-8") as f:
            f.write("do not copy")

    def tearDown(self):
        try:
            self.db.close()
        except Exception:
            pass
        bridge.store.ROOT, bridge._db, bridge._repo, bridge._engine = self.old
        shutil.rmtree(self.root, ignore_errors=True)

    def test_round_trip_and_sensitive_exclusion(self):
        result = backup_data_dir(self.root, "manual")
        with zipfile.ZipFile(result["path"]) as z:
            names = z.namelist()
            self.assertIn("shad.db", names)
            self.assertIn("message.txt", names)
            self.assertNotIn("secret.txt", names)
            self.assertFalse(any("session" in n or n.endswith(".max") for n in names))
            self.assertIsNone(z.testzip())
        with open(os.path.join(self.root, "message.txt"), "w", encoding="utf-8") as f:
            f.write("changed after backup")
        self.repo.ensure_account("a1", name="changed")
        restored = bridge.m_backup_restore({"src": result["path"]})
        self.assertTrue(restored["database_restored"])
        self.assertTrue(os.path.isfile(restored["pre_restore_backup"]))
        with open(os.path.join(self.root, "message.txt"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "before restore")
        self.assertEqual(self.db.get("accounts", {"account": "a1"})["name"], "before")

    def test_sent_attempt_forces_backup_and_recovers_unknown(self):
        root = tempfile.mkdtemp(prefix="xart-sent-backup-")
        self.addCleanup(lambda: shutil.rmtree(root, ignore_errors=True))
        db, _, _ = open_engine_db(root)
        repo = DeliveryRepository(db)
        repo.ensure_account("a1", guid="me")
        repo.ensure_contact("a1", {"guid": "u1", "first_name": "U"})
        repo.set_preference("a1", "u1", consent="granted", scope="own_contacts")
        prep = repo.prepare_job(
            "a1", "sent-backup", "deadbeef", "announce", "hello", "sent-backup", "hello",
            [{"contact_guid": "u1", "eligible": True, "payload": {"text": "hello"}}])
        claimed = repo.claim_next("a1", prep["job_id"], "worker")
        repo.mark_attempt_sent(claimed["attempt_id"])
        # Isolate the SENT attempt from the other backup triggers.
        db.execute("UPDATE processing_queue SET status='HOLD_UNKNOWN' WHERE job_id=? AND account='a1' AND contact_guid='u1'",
                   (prep["job_id"],))
        db.execute("UPDATE message_jobs SET status='STOPPED' WHERE job_id=?", (prep["job_id"],))
        db.close()
        db2, backup, recovered = open_engine_db(root)
        try:
            self.assertIsNotNone(backup)
            self.assertTrue(os.path.isfile(backup["path"]))
            self.assertEqual(recovered["attempts"], 1)
            attempt = db2.get("message_attempts", {"attempt_id": claimed["attempt_id"]})
            self.assertEqual(attempt["status"], "RECORDED")
            self.assertEqual(attempt["result"], "UNKNOWN")
        finally:
            db2.close()

    def test_traversal_is_rejected_before_changes(self):
        path = os.path.join(self.root, "bad.zip")
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("message.txt", "must not be restored")
            z.writestr("../escape.txt", "bad")
        with open(os.path.join(self.root, "message.txt"), encoding="utf-8") as f:
            before = f.read()
        with self.assertRaises(ValueError):
            bridge.m_backup_restore({"src": path})
        with open(os.path.join(self.root, "message.txt"), encoding="utf-8") as f:
            self.assertEqual(f.read(), before)
        self.assertFalse(os.path.exists(os.path.join(os.path.dirname(self.root), "escape.txt")))

    def test_manifest_tampering_is_rejected_before_changes(self):
        original = backup_data_dir(self.root, "manual")
        path = os.path.join(self.root, "tampered.zip")
        with zipfile.ZipFile(original["path"]) as source, zipfile.ZipFile(path, "w") as target:
            for info in source.infolist():
                data = source.read(info.filename)
                if info.filename == "message.txt":
                    data = b"tampered"
                target.writestr(info.filename, data)
        with open(os.path.join(self.root, "message.txt"), encoding="utf-8") as f:
            before = f.read()
        with self.assertRaises(ValueError):
            bridge.m_backup_restore({"src": path})
        with open(os.path.join(self.root, "message.txt"), encoding="utf-8") as f:
            self.assertEqual(f.read(), before)


if __name__ == "__main__":
    unittest.main(verbosity=2)
