"""Shad profile management (mandate §9): read, preview, apply, verify.

The bridge is exercised with a stand-in client so the test can prove what the
production code does with each client behaviour:

* a client that really writes → applied only after the value is read back
* a client that silently ignores the write → not applied, "not_verified"
* a client with no profile writer → "unsupported_by_client", nothing claimed
* no session → "no_session", no call attempted
* one failing account never affects the other accounts in the same batch
* dry_run (the default) never writes anything and reports before/after
"""
import asyncio
import os
import sys
import tempfile
import unittest

sys.path.insert(0, "python")
from xart import bridge as br
from xart import store
from xart.db import ShadDB

SESSIONS = {"acc1", "acc2", "acc3"}


class Client:
    """A real async client surface, with configurable write behaviour."""

    def __init__(self, profile, mode="write"):
        self.profile = dict(profile)
        self.mode = mode
        self.calls = []

    async def get_me(self):
        return {"user": dict(self.profile)}

    async def update_profile(self, **kw):
        self.calls.append(dict(kw))
        if self.mode == "write":
            self.profile.update(kw)
            return {"status": "ok"}
        if self.mode == "reject":
            return {"status": "error", "message": "forbidden"}
        return {"status": "ok"}  # "ignore": accepted, never stored


class Env(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.init(self.tmp.name)
        self.db = ShadDB(os.path.join(self.tmp.name, "p.db"))
        # Save every patched hook so the bridge is left exactly as it was found.
        self._saved = {
            "_get_db": br._get_db,
            "_has_session": br._has_session,
            "_get_client": br._get_client,
            "run_async": br.run_async,
        }
        br._get_db = lambda: self.db
        br._has_session = lambda acc: acc in SESSIONS
        self.clients = {
            "acc1": Client({"user_guid": "g1", "first_name": "علی", "last_name": "رضایی",
                            "phone": "09120000001", "bio": "قدیمی"}),
            "acc2": Client({"user_guid": "g2", "first_name": "Sara", "last_name": "A",
                            "phone": "09120000002", "bio": "old"}),
            "acc3": Client({"user_guid": "g3", "first_name": "کاربر", "last_name": "",
                            "phone": "09120000003", "bio": ""}),
        }
        br._get_client = self._client
        br.run_async = self._run

    def tearDown(self):
        for k, v in getattr(self, "_saved", {}).items():
            setattr(br, k, v)
        self.db.close()
        self.tmp.cleanup()

    async def _client(self, acc):
        return self.clients[acc]

    @staticmethod
    def _run(coro, timeout=180):
        loop = asyncio.new_event_loop()
        try:
            return loop.run_until_complete(coro)
        finally:
            loop.close()

    def read(self, acc):
        return br.m_shad_profile({"account": acc})

    def update(self, accounts, field, text, **kw):
        a = {"accounts": accounts, "field": field, "text": text}
        a.update(kw)
        return br.m_shad_profile_update(a)


class TestRead(Env):
    def test_read_returns_the_server_profile(self):
        out = self.read("acc1")
        self.assertTrue(out["ok"])
        self.assertEqual(out["profile"]["first_name"], "علی")
        self.assertEqual(out["profile"]["bio"], "قدیمی")
        self.assertEqual(out["profile"]["guid"], "g1")
        self.assertIn("verified", out["profile"])

    def test_no_session_is_reported_not_invented(self):
        SESSIONS.discard("acc3")
        try:
            out = self.read("acc3")
        finally:
            SESSIONS.add("acc3")
        self.assertFalse(out["ok"])
        self.assertEqual(out["reason"], "no_session")
        self.assertIsNone(out["profile"])

    def test_bad_account_name_is_refused(self):
        with self.assertRaises(ValueError):
            br.m_shad_profile({"account": "../etc"})


class TestPreview(Env):
    def test_dry_run_is_the_default_and_writes_nothing(self):
        out = self.update(["acc1", "acc2"], "bio", "زیست تازه")
        self.assertTrue(out["dry_run"])
        self.assertFalse(out["applied"])
        self.assertEqual(out["results"][0]["before"], "قدیمی")
        self.assertEqual(out["results"][0]["after"], "زیست تازه")
        self.assertTrue(out["results"][0]["would_change"])
        self.assertEqual(out["changed"], 2)
        self.assertEqual(self.clients["acc1"].calls, [])
        self.assertEqual(self.clients["acc2"].calls, [])

    def test_preview_of_an_identical_value_is_not_a_change(self):
        out = self.update(["acc1"], "bio", "قدیمی")
        self.assertFalse(out["results"][0]["would_change"])
        self.assertEqual(out["changed"], 0)

    def test_apply_without_confirmation_is_refused(self):
        out = self.update(["acc1"], "bio", "x", dry_run=False)
        self.assertFalse(out["applied"])
        self.assertEqual(out["reason"], "confirmation_required")
        self.assertEqual(self.clients["acc1"].calls, [])


class TestApply(Env):
    def test_apply_writes_and_verifies_from_the_server(self):
        out = self.update(["acc1"], "bio", "زیست تازه", dry_run=False, confirm=True)
        self.assertTrue(out["applied"])
        r = out["results"][0]
        self.assertTrue(r["ok"])
        self.assertEqual(r["before"], "قدیمی")
        self.assertEqual(r["after"], "زیست تازه")
        self.assertEqual(self.clients["acc1"].calls, [{"bio": "زیست تازه"}])
        self.assertEqual(self.clients["acc1"].profile["bio"], "زیست تازه")

    def test_first_and_last_name_are_supported_fields(self):
        out = self.update(["acc2"], "first_name", "Sara", dry_run=False, confirm=True)
        self.assertEqual(out["results"][0]["after"], "Sara")
        out = self.update(["acc2"], "last_name", "Ahmadi", dry_run=False, confirm=True)
        self.assertTrue(out["applied"])
        self.assertEqual(self.clients["acc2"].profile["last_name"], "Ahmadi")

    def test_client_that_accepts_but_does_not_store_is_not_success(self):
        self.clients["acc1"].mode = "ignore"
        out = self.update(["acc1"], "bio", "تازه", dry_run=False, confirm=True)
        self.assertFalse(out["applied"])
        r = out["results"][0]
        self.assertFalse(r["ok"])
        self.assertEqual(r["reason"], "not_verified")
        self.assertEqual(r["after"], "قدیمی")

    def test_client_rejection_is_reported_verbatim(self):
        self.clients["acc1"].mode = "reject"
        out = self.update(["acc1"], "bio", "تازه", dry_run=False, confirm=True)
        r = out["results"][0]
        self.assertFalse(r["ok"])
        self.assertEqual(r["reason"], "rejected_by_client")

    def test_client_without_a_writer_says_unsupported(self):
        self.clients["acc1"].update_profile = None
        out = self.update(["acc1"], "bio", "تازه", dry_run=False, confirm=True)
        r = out["results"][0]
        self.assertFalse(r["ok"])
        self.assertEqual(r["reason"], "unsupported_by_client")

    def test_one_failure_does_not_misreport_the_others(self):
        self.clients["acc1"].mode = "reject"
        out = self.update(["acc1", "acc2", "acc3"], "bio", "همگانی", dry_run=False, confirm=True)
        self.assertTrue(out["applied"])
        self.assertEqual(out["failed"], 1)
        by = {r["account"]: r for r in out["results"]}
        self.assertFalse(by["acc1"]["ok"])
        self.assertTrue(by["acc2"]["ok"])
        self.assertTrue(by["acc3"]["ok"])
        self.assertEqual(by["acc2"]["after"], "همگانی")
        self.assertEqual(by["acc3"]["after"], "همگانی")

    def test_account_without_session_is_skipped_in_a_batch(self):
        out = self.update(["acc1", "acc2"], "bio", "z", dry_run=False, confirm=True)
        SESSIONS.discard("acc2")
        try:
            out = self.update(["acc1", "acc2"], "bio", "zz", dry_run=False, confirm=True)
        finally:
            SESSIONS.add("acc2")
        by = {r["account"]: r for r in out["results"]}
        self.assertTrue(by["acc1"]["ok"])
        self.assertEqual(by["acc2"]["reason"], "no_session")

    def test_empty_or_oversized_values_are_refused(self):
        with self.assertRaises(ValueError):
            self.update(["acc1"], "first_name", "")
        with self.assertRaises(ValueError):
            self.update(["acc1"], "bio", "x" * 121)
        with self.assertRaises(ValueError):
            self.update([], "bio", "x")
        with self.assertRaises(ValueError):
            self.update(["acc1"], "avatar", "x")

    def test_every_apply_is_audited(self):
        self.update(["acc1"], "bio", "ممیزی", dry_run=False, confirm=True)
        rows = self.db.get_audit(20)
        self.assertTrue(any("shad_profile_update" in str(r) for r in rows))


if __name__ == "__main__":
    unittest.main(verbosity=2)
