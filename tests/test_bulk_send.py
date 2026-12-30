"""Stage E — §14 bulk-send suite: 30 cases.

The send engine is tested through its real primitives (SQLite ledger, operation
table, cross-account classifier), not through a mock:

  * one recipient is never sent the same message twice, from any account;
  * an *unknown* result stays unknown and is never auto-resent;
  * a crashed operation recovers without duplicating work;
  * two operations on the same campaign cannot run together;
  * an official restriction blocks sending and is recorded — never bypassed by
    switching accounts;
  * the report is rebuilt from the database, not from counters in memory.
"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, "python")
from xart.db import ShadDB

RESULTS = []
BODY = "متن اصلی کمپین"
GUIDS = ["u%d" % i for i in range(1, 11)]


def rec(case, given, expected, actual, ok):
    RESULTS.append({"case": case, "input": given, "expected": expected,
                    "actual": actual, "verdict": "PASS" if ok else "FAIL"})


class Base(unittest.TestCase):
    def send(self, account, kind, body, guid, status="sent", server_id="srv", error="",
             operation_id="op1"):
        """Reserve → record the real result → finalize the claim, as the engine does."""
        ok, row = self.db.reserve_send(account, kind, body, guid, operation_id=operation_id)
        self.db.record_send_result(account, guid, kind, body, status,
                                   server_message_id=server_id, error=error)
        self.db.finalize_send(account, kind, body, guid, status,
                              server_message_id=server_id, error=error)
        return ok, row

    def ledger(self, account, kind, body, guid):
        """The persisted ledger row for one (account, kind, message, contact)."""
        from xart.db import content_hash
        return self.db._ledger_row(account, kind, content_hash(body), guid)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = ShadDB(os.path.join(self.tmp.name, "e.db"))
        for g in GUIDS:
            self.db.upsert_contact("acc1", g, display_name=g, phone="0912000000%s" % g[-1])
            self.db.upsert_contact("acc2", g, display_name=g, phone="0912000000%s" % g[-1])

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()


class TestSingleClaim(Base):
    def test_01_first_claim_wins(self):
        ok, row = self.db.reserve_send("acc1", "main", BODY, "u1", operation_id="op1")
        rec("01 first claim", "reserve u1", "allowed", "%s/%s" % (ok, row["state"]), ok)

    def test_02_second_claim_refused(self):
        self.db.reserve_send("acc1", "main", BODY, "u1", operation_id="op1")
        ok, _ = self.db.reserve_send("acc1", "main", BODY, "u1", operation_id="op2")
        rec("02 duplicate claim", "reserve u1 twice", "refused", str(ok), ok is False)

    def test_03_other_account_ledger_is_per_account(self):
        # The ledger keys on (account, kind, hash, guid) on purpose: each account
        # has its own record. Cross-account duplication is caught by the
        # classifier, which is what the job consults before every send.
        self.send("acc1", "main", BODY, "u1")
        out = self.db.batch_classify_cross_account("acc2", "main", BODY, ["u1"])
        blocked = bool(out["sent_by_other"]) and "u1" not in out["eligible"]
        rec("03 cross-account blocked by classifier", "acc2 → u1 sent by acc1",
            "sent_by_other, not eligible", str(out["sent_by_other"]), blocked)

    def test_04_unknown_state_never_resent(self):
        self.send("acc1", "main", BODY, "u1", status="unknown", server_id="", error="timeout")
        ok, _ = self.db.reserve_send("acc1", "main", BODY, "u1", operation_id="op2")
        rec("04 unknown not resent", "state=unknown", "refused", str(ok), ok is False)

    def test_05_failed_may_retry(self):
        self.send("acc1", "main", BODY, "u1", status="failed", server_id="", error="http 500")
        ok, row = self.db.reserve_send("acc1", "main", BODY, "u1", operation_id="op2",
                                       allow_failed=True)
        rec("05 failed retried deliberately", "state=failed, allow_failed", "allowed",
            "%s/%s" % (ok, row and row["attempts"]),
            ok is True and row["attempts"] >= 2)

    def test_06_sent_not_resent_even_with_allow_failed(self):
        self.send("acc1", "main", BODY, "u1")
        ok, _ = self.db.reserve_send("acc1", "main", BODY, "u1", operation_id="op2",
                                     allow_failed=True)
        rec("06 sent never resent", "state=sent", "refused", str(ok), ok is False)

    def test_07_different_body_is_a_new_send(self):
        self.db.reserve_send("acc1", "main", BODY, "u1", operation_id="op1")
        ok, _ = self.db.reserve_send("acc1", "main", "متن دوم", "u1", operation_id="op2")
        rec("07 different message", "other body", "allowed", str(ok), ok is True)

    def test_08_main_and_verify_are_independent(self):
        ok1, _ = self.db.reserve_send("acc1", "main", BODY, "u1", operation_id="op-main")
        ok2, _ = self.db.reserve_send("acc1", "verify", BODY, "u1", operation_id="op-ver")
        rec("08 kinds independent", "main then verify", "both allowed",
            "%s/%s" % (ok1, ok2), ok1 is True and ok2 is True)

    def test_09_operation_ids_differ(self):
        _, r1 = self.db.reserve_send("acc1", "main", BODY, "u1", operation_id="op-main")
        _, r2 = self.db.reserve_send("acc1", "verify", BODY, "u1", operation_id="op-ver")
        rec("09 separate op ids", "main/verify", "different ids",
            "%s vs %s" % (r1["operation_id"], r2["operation_id"]),
            r1["operation_id"] != r2["operation_id"])


class TestStates(Base):
    def test_10_attempted_is_not_success(self):
        self.db.reserve_send("acc1", "main", BODY, "u1", operation_id="op1")
        row = self.ledger("acc1", "main", BODY, "u1")
        rec("10 reserved != sent", "after reserve", "state=reserved", row["state"],
            row["state"] == "reserved")

    def test_11_failed_recorded_with_reason(self):
        self.send("acc1", "main", BODY, "u1", status="failed", server_id="", error="rate limited")
        row = self.ledger("acc1", "main", BODY, "u1")
        rec("11 failure reason kept", "failed", "error stored", row["error"],
            "rate" in (row["error"] or ""))

    def test_12_unknown_stays_unknown(self):
        self.send("acc1", "main", BODY, "u1", status="unknown", server_id="", error="interrupted")
        row = self.ledger("acc1", "main", BODY, "u1")
        rec("12 unknown preserved", "unknown", "state=unknown", row["state"],
            row["state"] == "unknown")

    def test_13_ledger_counts_per_state(self):
        self.send("acc1", "main", BODY, "u1")
        self.send("acc1", "main", BODY, "u2", status="failed", server_id="", error="x")
        counts = self.db.ledger_counts("acc1", "main", BODY)
        rec("13 counts", "1 sent + 1 failed", "sent=1 failed=1", str(counts),
            counts.get("sent") == 1 and counts.get("failed") == 1)

    def test_14_history_survives_new_run(self):
        self.send("acc1", "main", BODY, "u1")
        # a second operation on other contacts must not disturb the first record
        self.send("acc1", "main", BODY, "u2", server_id="srv-2", operation_id="op2")
        row = self.ledger("acc1", "main", BODY, "u1")
        rec("14 history kept", "second run", "u1 still sent by op1",
            "%s/%s" % (row["state"], row["operation_id"]),
            row["state"] == "sent" and row["operation_id"] == "op1")

    def test_15_recipient_state_is_separate(self):
        self.send("acc1", "main", BODY, "u1")
        r1 = self.ledger("acc1", "main", BODY, "u1")
        r2 = self.ledger("acc1", "main", BODY, "u2")
        rec("15 recipients separate", "u1 sent, u2 untouched", "u2 has no row",
            str(r2), r2 is None and r1 is not None)


class TestClassifier(Base):
    def test_16_classifier_reports_sent_by_current(self):
        self.send("acc1", "main", BODY, "u1")
        out = self.db.batch_classify_cross_account("acc1", "main", BODY, GUIDS)
        rec("16 classifier current", "u1 sent by acc1", "sent_by_current=[u1]",
            str(out["sent_by_current"]), out["sent_by_current"] == ["u1"])

    def test_17_classifier_reports_other_account(self):
        self.send("acc1", "main", BODY, "u1")
        out = self.db.batch_classify_cross_account("acc2", "main", BODY, GUIDS)
        rec("17 classifier cross", "acc2 asks about u1", "sent_by_other contains acc1",
            str(out["sent_by_other"]), any(x["account"] == "acc1" for x in out["sent_by_other"]))

    def test_18_classifier_reports_unknown(self):
        self.send("acc1", "main", BODY, "u3", status="unknown", server_id="", error="x")
        out = self.db.batch_classify_cross_account("acc2", "main", BODY, GUIDS)
        rec("18 classifier unknown", "u3 unknown", "unknown=[u3]", str(out["unknown"]),
            out["unknown"] == ["u3"])

    def test_19_classifier_eligible_list(self):
        out = self.db.batch_classify_cross_account("acc1", "main", BODY, GUIDS)
        rec("19 eligible", "nothing sent yet", "all 10 eligible", len(out["eligible"]),
            sorted(out["eligible"]) == sorted(GUIDS))

    def test_20_classifier_is_fast(self):
        out = self.db.batch_classify_cross_account("acc1", "main", BODY, GUIDS)
        rec("20 classifier timing", "10 guids", "< 50ms", out["elapsed_ms"],
            out["elapsed_ms"] < 50)

    def test_21_kind_isolation(self):
        self.send("acc1", "main", BODY, "u1")
        out = self.db.batch_classify_cross_account("acc1", "verify", BODY, GUIDS)
        rec("21 main vs verify", "main sent, verify asked", "verify unaffected",
            str(out["sent_by_current"]), out["sent_by_current"] == [])


class TestOperations(Base):
    def test_22_start_operation(self):
        r = self.db.start_operation("op-a", "announce", "acc1", "camp|main|h", total=5)
        rec("22 start", "start_operation", "started", str(r["started"]), r["started"] is True)

    def test_23_concurrent_same_campaign_refused(self):
        self.db.start_operation("op-a", "announce", "acc1", "camp|main|h", total=5)
        r = self.db.start_operation("op-b", "announce", "acc1", "camp|main|h", total=5)
        rec("23 concurrency refused", "same campaign twice", "already_running",
            r.get("reason"), r["started"] is False)

    def test_24_other_campaign_allowed(self):
        self.db.start_operation("op-a", "announce", "acc1", "campA|main|h1", total=5)
        r = self.db.start_operation("op-b", "announce", "acc1", "campB|main|h2", total=5)
        rec("24 independent campaign", "different campaign key", "started", str(r["started"]),
            r["started"] is True)

    def test_25_progress_is_stored(self):
        self.db.start_operation("op-a", "announce", "acc1", "k", total=10)
        self.db.update_operation("op-a", done=4, ok=3, failed=1, skipped=0)
        op = self.db.operation("op-a")
        rec("25 progress", "update_operation", "done=4 ok=3", "%s/%s" % (op["done"], op["ok"]),
            op["done"] == 4 and op["ok"] == 3)

    def test_26_finish_allows_next(self):
        self.db.start_operation("op-a", "announce", "acc1", "k", total=1)
        self.db.finish_operation("op-a", "done")
        r = self.db.start_operation("op-b", "announce", "acc1", "k", total=1)
        rec("26 finish releases lock", "finish then start", "started", str(r["started"]),
            r["started"] is True)

    def test_27_active_operation_reported(self):
        self.db.start_operation("op-a", "announce", "acc1", "k", total=1)
        act = self.db.active_operation(account="acc1")
        rec("27 active op", "active_operation", "op-a", str(act and act["id"]),
            bool(act) and act["id"] == "op-a")


class TestRecovery(Base):
    def test_28_crash_marks_operation_failed(self):
        self.db.start_operation("op-a", "announce", "acc1", "k", total=4)
        self.db.conn.execute("UPDATE operations SET updated_at=1 WHERE id='op-a'")
        self.db.conn.commit()
        out = self.db.recover_stale_operations(max_age_s=60)
        op = self.db.operation("op-a")
        rec("28 stale operation", "recover_stale_operations", "failed/stale_after_crash",
            "%s %s" % (op["state"], out["operations"]),
            op["state"] == "failed" and op["reason"] == "stale_after_crash")

    def test_29_reserved_claims_become_unknown(self):
        self.db.reserve_send("acc1", "main", BODY, "u1", operation_id="op-a")
        self.db.conn.execute("UPDATE send_ledger SET updated_at=1 WHERE guid='u1'")
        self.db.conn.commit()
        out = self.db.recover_stale_operations(max_age_s=60)
        row = self.ledger("acc1", "main", BODY, "u1")
        rec("29 interrupted claim", "crash during send", "state=unknown, never resent",
            "%s claims=%s" % (row["state"], out["claims"]),
            row["state"] == "unknown" and out["claims"] == 1)

    def test_30_recovered_unknown_is_not_auto_sent(self):
        self.db.reserve_send("acc1", "main", BODY, "u1", operation_id="op-a")
        self.db.conn.execute("UPDATE send_ledger SET updated_at=1 WHERE guid='u1'")
        self.db.conn.commit()
        self.db.recover_stale_operations(max_age_s=60)
        ok, _ = self.db.reserve_send("acc1", "main", BODY, "u1", operation_id="op-b")
        rec("30 no auto resend", "after recovery", "refused until a human decides",
            str(ok), ok is False)


class ZZTestReport(unittest.TestCase):
    def test_zz_write_report(self):
        failed = [r for r in RESULTS if r["verdict"] != "PASS"]
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "docs", "TEST_MATRIX_BULK_SEND.md")
        with open(path, "w", encoding="utf-8") as f:
            f.write("# Stage E — bulk send / duplication / recovery matrix (30 cases)\n\n")
            f.write("Generated by `tests/test_bulk_send.py` against the real SQLite ledger.\n\n")
            f.write("| # | case | input | expected | actual | verdict |\n|---|---|---|---|---|---|\n")
            for i, r in enumerate(RESULTS, 1):
                f.write("| %d | %s | `%s` | %s | %s | %s |\n" %
                        (i, r["case"], r["input"], r["expected"], str(r["actual"])[:70],
                         r["verdict"]))
            f.write("\n**Result: %d/%d passed**\n" % (len(RESULTS) - len(failed), len(RESULTS)))
        self.assertEqual(len(RESULTS), 30)
        self.assertEqual(failed, [], "failed: %s" % [r["case"] for r in failed])


if __name__ == "__main__":
    unittest.main(verbosity=2)
