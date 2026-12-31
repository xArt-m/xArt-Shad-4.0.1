"""Backup restore must never destroy a newer success (mandate §14, §22.4).

Situations covered:

  * a backup made before more people were sent must not roll the sent list back
  * restoring twice changes nothing the second time
  * a legacy zip with no manifest is refused, not trusted
  * a backup from another app version is refused unless forced
  * a plain settings file newer on disk is kept and reported
  * a path inside the zip cannot escape the data directory
  * the per-contact delivery table is not touched by a restore
"""
import io
import json
import os
import sys
import tempfile
import time
import unittest
import uuid
import zipfile

sys.path.insert(0, "python")
from xart import bridge as br
from xart import delivery as D, store

MAIN = "متن اصلی کمپین"


def guid(i):
    return str(uuid.UUID(int=i))


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.init(self.tmp.name)
        br._state["data"] = self.tmp.name
        br._state["db"] = None
        br._state["art"] = None
        self.db = br._get_db()
        store.write_text("sent_acc1_aaaa.txt", "u1\nu2\n")
        store.save_settings({**store.load_settings(), "lang": "fa"})
        self.zip = os.path.join(self.tmp.name, "backup.zip")

    def tearDown(self):
        try:
            br._get_db().close()
        except Exception:
            pass
        br._state["db"] = None
        br._state["art"] = None
        br._state["data"] = None
        self.tmp.cleanup()

    def lines(self, name="sent_acc1_aaaa.txt"):
        return [ln for ln in store.read_text(name, "").splitlines() if ln.strip()]


class TestRestoreMerge(Base):
    def test_a_newer_success_is_never_lost(self):
        br.m_backup_create({"dest": self.zip})
        # After the backup, two more people are sent.
        store.append_line("sent_acc1_aaaa.txt", "u3")
        store.append_line("sent_acc1_aaaa.txt", "u4")
        out = br.m_backup_restore({"src": self.zip})
        self.assertEqual(out["refused"], "")
        self.assertEqual(sorted(self.lines()), ["u1", "u2", "u3", "u4"])
        self.assertIn("merged", out)
        self.assertEqual(out["kept"] + out["merged"] + out["restored"], 2)

    def test_restoring_twice_is_idempotent(self):
        br.m_backup_create({"dest": self.zip})
        store.append_line("sent_acc1_aaaa.txt", "u3")
        br.m_backup_restore({"src": self.zip})
        first = self.lines()
        out = br.m_backup_restore({"src": self.zip})
        self.assertEqual(self.lines(), first)
        self.assertEqual(out["merged"], 0)

    def test_a_restore_never_writes_a_duplicate_line(self):
        br.m_backup_create({"dest": self.zip})
        out = br.m_backup_restore({"src": self.zip})
        self.assertEqual(out["restored"] + out["merged"], 0)
        self.assertEqual(len(self.lines()), len(set(self.lines())))


class TestRefusals(Base):
    def test_a_legacy_zip_without_a_manifest_is_refused(self):
        with zipfile.ZipFile(self.zip, "w") as z:
            z.writestr("sent_acc1_aaaa.txt", "old1\nold2\n")
        out = br.m_backup_restore({"src": self.zip})
        self.assertEqual(out["refused"], "no_manifest")
        self.assertEqual(self.lines(), ["u1", "u2"])

    def test_force_accepts_a_legacy_zip_and_still_merges(self):
        with zipfile.ZipFile(self.zip, "w") as z:
            z.writestr("sent_acc1_aaaa.txt", "old1\n")
        out = br.m_backup_restore({"src": self.zip, "force": True})
        self.assertEqual(out["refused"], "")
        self.assertEqual(sorted(self.lines()), ["old1", "u1", "u2"])

    def test_another_app_version_is_refused(self):
        with zipfile.ZipFile(self.zip, "w") as z:
            z.writestr("backup_manifest.json", json.dumps({"app": "1.0.0", "created_at": int(time.time()),
                                                           "files": {"sent_acc1_aaaa.txt": {}}}))
            z.writestr("sent_acc1_aaaa.txt", "old1\n")
        out = br.m_backup_restore({"src": self.zip})
        self.assertEqual(out["refused"], "version_mismatch")
        self.assertEqual(self.lines(), ["u1", "u2"])

    def test_a_missing_file_is_reported(self):
        with self.assertRaises(ValueError):
            br.m_backup_restore({"src": os.path.join(self.tmp.name, "nope.zip")})


class TestFiles(Base):
    def test_a_newer_settings_file_is_kept_and_reported(self):
        br.m_backup_create({"dest": self.zip})
        time.sleep(1.1)
        fresh = store.load_settings()
        fresh["lang"] = "en"
        store.save_settings(fresh)
        out = br.m_backup_restore({"src": self.zip})
        self.assertEqual(store.load_settings()["lang"], "en")
        kinds = [d["kind"] for d in out["differences"] if d["file"] == "settings.json"]
        self.assertEqual(kinds, ["newer_on_disk"])

    def test_an_older_backup_replaces_a_missing_file(self):
        br.m_backup_create({"dest": self.zip})
        os.remove(store.p("sent_acc1_aaaa.txt"))
        out = br.m_backup_restore({"src": self.zip})
        self.assertGreaterEqual(out["restored"] + out["merged"], 1)
        self.assertEqual(sorted(self.lines()), ["u1", "u2"])

    def test_a_path_inside_the_zip_cannot_escape(self):
        with zipfile.ZipFile(self.zip, "w") as z:
            z.writestr("backup_manifest.json", json.dumps({"app": br.VERSION,
                                                           "created_at": int(time.time()), "files": {}}))
            z.writestr("../evil.txt", "x")
            z.writestr("sub/evil2.txt", "x")
        br.m_backup_restore({"src": self.zip})
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "..", "evil.txt")))

    def test_inspect_explains_the_backup(self):
        br.m_backup_create({"dest": self.zip})
        out = br.m_backup_inspect({"src": self.zip})
        self.assertTrue(out["has_manifest"])
        self.assertTrue(out["compatible"])
        self.assertIn("sent_acc1_aaaa.txt", out["files"])

    def test_inspect_flags_a_legacy_zip(self):
        with zipfile.ZipFile(self.zip, "w") as z:
            z.writestr("sent_acc1_aaaa.txt", "x\n")
        out = br.m_backup_inspect({"src": self.zip})
        self.assertFalse(out["has_manifest"])
        self.assertFalse(out["compatible"])


class TestEngineUntouched(Base):
    def test_restore_does_not_touch_the_per_contact_table(self):
        camp = D.create_campaign(self.db, "acc1", "camp", MAIN, "تایید")
        self.db.upsert_contact("acc1", guid(1), "A", "+989120000001")
        D.sync(self.db, camp["id"])
        D.claim(self.db, camp["id"], "main", guid(1))
        D.finish(self.db, camp["id"], "main", guid(1), "sent", server_message_id="1")
        br.m_backup_create({"dest": self.zip})
        br.m_backup_restore({"src": self.zip})
        row = self.db.conn.execute(
            "SELECT state FROM contact_deliveries WHERE campaign_id=? AND guid=?",
            (camp["id"], guid(1))).fetchone()
        self.assertEqual(row["state"], "sent")


if __name__ == "__main__":
    unittest.main(verbosity=2)
