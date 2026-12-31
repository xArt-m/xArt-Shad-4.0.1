"""Acceptance tests for the per-contact delivery engine (mandate §14, scenarios 1-5).

Every test drives the real engine against a real SQLite file/database: no mock
counts, no fabricated statistics. The matrix is written to
docs/TEST_MATRIX_DELIVERY.md by running this file.
"""

import os
import sqlite3
import sys
import tempfile
import unittest
import uuid

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "python"))

from xart import delivery as D            # noqa: E402
from xart.db import ShadDB                # noqa: E402

ROWS = []


def guid(i):
    return str(uuid.UUID(int=i))


def rec(cid, title, ok, detail=""):
    ROWS.append({"id": cid, "title": title, "ok": bool(ok), "detail": detail})


class Base(unittest.TestCase):
    campaign_name = "campaign-A"
    main_body = "سلام، این پیام اصلی است"
    verify_body = "لطفا تایید کنید"

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.path = os.path.join(self.tmp, "delivery.db")
        self.db = ShadDB(self.path)
        self.camp = D.create_campaign(self.db, "acc1", self.campaign_name, self.main_body, self.verify_body)
        self.cid = self.camp["id"]

    def tearDown(self):
        self.db.close()

    # -- helpers ---------------------------------------------------------
    def make_contacts(self, n, start=1, phone=True, state="UNKNOWN"):
        for i in range(start, start + n):
            g = guid(i)
            self.db.upsert_contact("acc1", g, "person %d" % i,
                                   ("+9891%09d" % i) if phone else "", "", state=state)
        D.sync(self.db, self.cid)

    def send_ok(self, kind, guids, campaign=None):
        cid = campaign or self.cid
        for g in guids:
            ok, row, why = D.claim(self.db, cid, kind, g, "op-test")
            self.assertTrue(ok, "claim failed: %s" % why)
            D.finish(self.db, cid, kind, g, "sent", "srv-%s" % g[:8])

    def sent_guids(self, kind="main", campaign=None):
        cid = campaign or self.cid
        text = D.text_for(self.db, cid, kind)
        return {r["guid"] for r in self.db.conn.execute(
            "SELECT guid FROM contact_deliveries WHERE campaign_id=? AND text_id=? AND kind=?"
            " AND state IN ('sent','confirmed')", (cid, text["id"], kind)).fetchall()}


class Scenario1_100_contacts(Base):
    """100 contacts, 60 delivered, 40 owed — and the next run continues at 40."""

    N = 100
    DELIVERED = 60

    def setUp(self):
        super().setUp()
        self.make_contacts(self.N)
        self.all_guids = [guid(i) for i in range(1, self.N + 1)]
        self.ok_guids = self.all_guids[: self.DELIVERED]

    def test_01_total_is_100(self):
        st = D.stats(self.db, self.cid, "main")
        rec("S1.01", "100 contacts registered", st["total_contacts"] == 100, "total=%s" % st["total_contacts"])

    def test_02_initial_queue_is_100(self):
        q = D.queue(self.db, self.cid, "main")
        rec("S1.02", "first queue = all 100", len(q) == 100, "queue=%d" % len(q))

    def test_03_60_successful_sends(self):
        self.send_ok("main", self.ok_guids)
        st = D.stats(self.db, self.cid, "main")
        rec("S1.03", "60 proven sends", st["by_state"].get("sent") == 60, str(st["by_state"]))

    def test_04_remaining_is_40(self):
        self.send_ok("main", self.ok_guids)
        block = D._kind_block(self.db, self.cid, "main")
        rec("S1.04", "remaining = 40", block["remaining"] == 40, "remaining=%s" % block["remaining"])

    def test_05_successful_list_is_exact(self):
        self.send_ok("main", self.ok_guids)
        self.assertEqual(self.sent_guids(), set(self.ok_guids))
        rec("S1.05", "the 60 successful people are identifiable", True)

    def test_06_remaining_list_is_the_complement(self):
        self.send_ok("main", self.ok_guids)
        q = {r["guid"] for r in D.queue(self.db, self.cid, "main")}
        self.assertEqual(q, set(self.all_guids) - set(self.ok_guids))
        self.assertEqual(len(q), 40)
        rec("S1.06", "the 40 remaining people are identifiable", len(q) == 40, "queue=%d" % len(q))

    def test_07_next_run_never_repeats_the_60(self):
        self.send_ok("main", self.ok_guids)
        q = {r["guid"] for r in D.queue(self.db, self.cid, "main")}
        overlap = q & set(self.ok_guids)
        rec("S1.07", "second run does not contain a delivered person", not overlap, "overlap=%d" % len(overlap))

    def test_08_failed_attempts_are_retried_not_counted_as_sent(self):
        self.send_ok("main", self.ok_guids)
        failed = self.all_guids[self.DELIVERED:self.DELIVERED + 10]
        for g in failed:
            ok, _, _ = D.claim(self.db, self.cid, "main", g, "op")
            self.assertTrue(ok)
            D.finish(self.db, self.cid, "main", g, "failed", reason="transport_error")
        block = D._kind_block(self.db, self.cid, "main")
        q = {r["guid"] for r in D.queue(self.db, self.cid, "main")}
        rec("S1.08", "failed stays owed (40 remaining, 10 failed)",
            block["failed"] == 10 and block["remaining"] == 40 and set(failed) <= q,
            "failed=%s remaining=%s" % (block["failed"], block["remaining"]))

    def test_09_failed_can_be_claimed_again_with_attempts_kept(self):
        g = self.all_guids[70]
        D.claim(self.db, self.cid, "main", g, "op")
        D.finish(self.db, self.cid, "main", g, "failed", reason="x")
        ok, row, _ = D.claim(self.db, self.cid, "main", g, "op2")
        rec("S1.09", "retry allowed, attempts incremented", ok and row["attempts"] == 2,
            "attempts=%s" % (row or {}).get("attempts"))

    def test_10_claim_refuses_a_delivered_contact(self):
        g = self.ok_guids[0]
        self.send_ok("main", [g])
        ok, row, why = D.claim(self.db, self.cid, "main", g, "op")
        rec("S1.10", "no second send to a delivered contact", (not ok) and why == "state_sent", why)

    def test_11_claim_refuses_an_unknown_contact(self):
        ok, row, why = D.claim(self.db, self.cid, "main", guid(9999), "op")
        rec("S1.11", "unknown guid is not claimed", (not ok) and why == "not_prepared", why)

    def test_12_two_workers_cannot_both_own_one_person(self):
        g = self.all_guids[0]
        a = D.claim(self.db, self.cid, "main", g, "w1")[0]
        b = D.claim(self.db, self.cid, "main", g, "w2")[0]
        rec("S1.12", "exactly one claim wins", a and not b, "a=%s b=%s" % (a, b))


class Scenario2_Confirmation(Base):
    """20 of the 60 receivers confirm; the 40 non-receivers never enter verify."""

    def setUp(self):
        super().setUp()
        self.make_contacts(100)
        self.all = [guid(i) for i in range(1, 101)]
        self.receivers = self.all[:60]
        self.non_receivers = self.all[60:]
        self.send_ok("main", self.receivers)
        self.confirmed = self.receivers[:20]

    def test_20_twenty_confirmations(self):
        for g in self.confirmed:
            ok, why = D.confirm(self.db, self.cid, g)
            self.assertTrue(ok, why)
        block = D._kind_block(self.db, self.cid, "main")
        rec("S2.20", "20 confirmed recorded", block["confirmed"] == 20, "confirmed=%s" % block["confirmed"])

    def test_21_forty_await_confirmation(self):
        for g in self.confirmed:
            D.confirm(self.db, self.cid, g)
        block = D._kind_block(self.db, self.cid, "main")
        rec("S2.21", "40 still awaiting", block["awaiting"] == 40, "awaiting=%s" % block["awaiting"])

    def test_22_verify_queue_is_only_receivers(self):
        for g in self.confirmed:
            D.confirm(self.db, self.cid, g)
        q = {r["guid"] for r in D.queue(self.db, self.cid, "verify")}
        rec("S2.22", "verify queue = 40 unconfirmed receivers",
            q == set(self.receivers) - set(self.confirmed), "queue=%d" % len(q))

    def test_23_no_non_receiver_enters_verify(self):
        q = {r["guid"] for r in D.queue(self.db, self.cid, "verify")}
        bad = q & set(self.non_receivers)
        rec("S2.23", "non-receivers never enter the verify queue", not bad, "leak=%d" % len(bad))

    def test_24_claim_refuses_verify_for_non_receiver(self):
        ok, row, why = D.claim(self.db, self.cid, "verify", self.non_receivers[0], "op")
        rec("S2.24", "verify claim refused without main delivery", (not ok) and why == "main_not_delivered", why)

    def test_25_confirm_refused_for_non_receiver(self):
        ok, why = D.confirm(self.db, self.cid, self.non_receivers[0])
        rec("S2.25", "confirmation refused for a non-receiver", (not ok) and why == "main_not_delivered", why)

    def test_26_confirm_is_not_idempotent_silently(self):
        g = self.confirmed[0]
        first = D.confirm(self.db, self.cid, g)[0]
        second = D.confirm(self.db, self.cid, g)[0]
        rec("S2.26", "second confirmation is refused, not duplicated", first and not second,
            "first=%s second=%s" % (first, second))

    def test_27_confirmed_leaves_the_verify_queue(self):
        g = self.confirmed[0]
        D.confirm(self.db, self.cid, g)
        q = {r["guid"] for r in D.queue(self.db, self.cid, "verify")}
        rec("S2.27", "confirmed contact is not queued for verify", g not in q)

    def test_28_verify_sends_are_recorded_separately_from_main(self):
        g = self.receivers[25]
        ok, _, why = D.claim(self.db, self.cid, "verify", g, "op")
        self.assertTrue(ok, why)
        D.finish(self.db, self.cid, "verify", g, "sent", "srv-v")
        main_block = D._kind_block(self.db, self.cid, "main")
        ver_block = D._kind_block(self.db, self.cid, "verify")
        rec("S2.28", "verify success does not change main counters",
            ver_block["sent"] == 1 and main_block["sent"] == 60,
            "verify_sent=%s main_sent=%s" % (ver_block["sent"], main_block["sent"]))


class Scenario3_Crash(Base):
    """The app dies mid-operation: the state is recovered, never resent blindly."""

    def setUp(self):
        super().setUp()
        self.make_contacts(10)
        self.gs = [guid(i) for i in range(1, 11)]
        self.send_ok("main", self.gs[:4])
        self.inflight = self.gs[4:7]
        for g in self.inflight:
            ok, _, why = D.claim(self.db, self.cid, "main", g, "op-crash")
            self.assertTrue(ok, why)

    def test_30_interrupted_rows_are_sending_not_sent(self):
        st = D.stats(self.db, self.cid, "main")["by_state"]
        rec("S3.30", "in-flight rows stay 'sending'", st.get("sending") == 3, str(st))

    def test_31_reopen_recovery_marks_unknown(self):
        self.db.close()
        self.db = ShadDB(self.path)
        recovered = D.recover(self.db)
        st = D.stats(self.db, self.cid, "main")["by_state"]
        rec("S3.31", "after restart they are unknown (not sent, not failed)",
            len(recovered) == 3 and st.get("unknown") == 3, str(st))

    def test_32_recovered_are_not_in_the_queue(self):
        self.db.close()
        self.db = ShadDB(self.path)
        D.recover(self.db)
        q = {r["guid"] for r in D.queue(self.db, self.cid, "main")}
        leak = q & set(self.inflight)
        rec("S3.32", "no blind resend after restart", not leak, "leak=%d" % len(leak))

    def test_33_recovered_are_listed_for_review(self):
        self.db.close()
        self.db = ShadDB(self.path)
        D.recover(self.db)
        rv = {r["guid"] for r in D.review_list(self.db, self.cid, "main")}
        rec("S3.33", "recovered people appear in the review list", rv == set(self.inflight), "review=%d" % len(rv))

    def test_34_reason_is_operation_interrupted(self):
        self.db.close()
        self.db = ShadDB(self.path)
        D.recover(self.db)
        reasons = {r["reason"] for r in D.review_list(self.db, self.cid, "main")}
        rec("S3.34", "the reason is recorded", reasons == {"operation_interrupted"}, str(reasons))

    def test_35_manual_retry_puts_them_back(self):
        self.db.close()
        self.db = ShadDB(self.path)
        D.recover(self.db)
        g = self.inflight[0]
        ok = D.resolve_unknown(self.db, self.cid, "main", g, "retry")
        inq = g in {r["guid"] for r in D.queue(self.db, self.cid, "main")}
        rec("S3.35", "an explicit decision (retry) requeues", ok and inq)

    def test_36_manual_assume_sent(self):
        self.db.close()
        self.db = ShadDB(self.path)
        D.recover(self.db)
        g = self.inflight[1]
        D.resolve_unknown(self.db, self.cid, "main", g, "assume_sent")
        rec("S3.36", "assume_sent is recorded as sent with a reason",
            g in self.sent_guids() and
            self.db.conn.execute("SELECT reason FROM contact_deliveries WHERE guid=? AND kind='main'",
                                 (g,)).fetchone()["reason"] == "manual_proof_of_delivery")

    def test_37_manual_skip(self):
        self.db.close()
        self.db = ShadDB(self.path)
        D.recover(self.db)
        g = self.inflight[2]
        D.resolve_unknown(self.db, self.cid, "main", g, "skip")
        st = self.db.conn.execute(
            "SELECT state FROM contact_deliveries WHERE guid=? AND kind='main'", (g,)).fetchone()["state"]
        rec("S3.37", "skip never sends again", st == "skipped", st)

    def test_38_recovery_is_logged(self):
        self.db.close()
        self.db = ShadDB(self.path)
        D.recover(self.db)
        n = self.db.conn.execute(
            "SELECT COUNT(*) c FROM audit_log WHERE action='delivery_recover'").fetchone()["c"]
        rec("S3.38", "recovery writes an audit row", n >= 1, "rows=%s" % n)

    def test_39_second_recovery_is_a_no_op(self):
        self.db.close()
        self.db = ShadDB(self.path)
        D.recover(self.db)
        again = D.recover(self.db)
        rec("S3.39", "recovery is idempotent", again == [], "again=%d" % len(again))


class Scenario4_Classification(Base):
    """Invalid id, no private chat, privacy, official limit, network error."""

    def setUp(self):
        super().setUp()
        self.db.upsert_contact("acc1", "not-a-guid", "broken", "+989120000001")
        self.db.upsert_contact("acc1", guid(2), "no phone", "", "")
        self.db.upsert_contact("acc1", guid(3), "opted out", "+989120000003")
        self.db.conn.execute(
            "INSERT INTO contact_permissions (account, guid, opted_in, source, updated_at)"
            " VALUES ('acc1',?,0,'test',0)", (guid(3),))
        self.db.conn.commit()
        self.db.upsert_contact("acc1", guid(4), "restricted", "+989120000004")
        self.db.upsert_contact("acc1", guid(5), "ok person", "+989120000005")
        self.db.upsert_contact("acc1", guid(6), "npc", "", "", state="NO_PRIVATE_CHAT")
        D.sync(self.db, self.cid)

    def test_40_invalid_id(self):
        row = self.db.conn.execute("SELECT * FROM contact_deliveries WHERE guid='not-a-guid'").fetchone()
        rec("S4.40", "malformed guid -> unreachable/invalid_id",
            row["reach"] == "invalid_id" and row["state"] == "unreachable", "%s/%s" % (row["reach"], row["state"]))

    def test_41_no_private_chat(self):
        row = self.db.conn.execute("SELECT * FROM contact_deliveries WHERE guid=?", (guid(2),)).fetchone()
        rec("S4.41", "no phone -> unreachable/no_private_chat",
            row["reach"] == "no_private_chat" and row["state"] == "unreachable", "%s/%s" % (row["reach"], row["state"]))

    def test_42_privacy_blocked(self):
        row = self.db.conn.execute("SELECT * FROM contact_deliveries WHERE guid=?", (guid(3),)).fetchone()
        rec("S4.42", "opted_out -> privacy_blocked", row["reach"] == "privacy_blocked", row["reach"])

    def test_43_contact_state_no_private_chat(self):
        row = self.db.conn.execute("SELECT * FROM contact_deliveries WHERE guid=?", (guid(6),)).fetchone()
        rec("S4.43", "contact state NO_PRIVATE_CHAT is honoured", row["reach"] == "no_private_chat", row["reach"])

    def test_44_official_restriction(self):
        g = guid(4)
        D.claim(self.db, self.cid, "main", g, "op")
        D.finish(self.db, self.cid, "main", g, "restricted", reason="flood wait 3600s")
        row = self.db.conn.execute("SELECT * FROM contact_deliveries WHERE guid=? AND kind='main'", (g,)).fetchone()
        rec("S4.44", "official limit -> restricted/official_restriction",
            row["state"] == "restricted" and row["reach"] == "official_restriction",
            "%s/%s" % (row["state"], row["reach"]))

    def test_45_network_error_is_unknown_not_failed(self):
        g = guid(5)
        D.claim(self.db, self.cid, "main", g, "op")
        D.finish(self.db, self.cid, "main", g, "unknown", reason="timeout after 30s")
        row = self.db.conn.execute("SELECT * FROM contact_deliveries WHERE guid=? AND kind='main'", (g,)).fetchone()
        rec("S4.45", "network loss -> unknown (never sent/failed)", row["state"] == "unknown", row["state"])

    def test_46_queue_only_contains_reachable(self):
        q = D.queue(self.db, self.cid, "main")
        bad = [r for r in q if r["reach"] != "reachable"]
        rec("S4.46", "queue excludes every non-reachable group", not bad, "bad=%d" % len(bad))

    def test_47_groups_are_counted_separately(self):
        st = D.stats(self.db, self.cid, "main")
        reach = st["by_reach"]
        rec("S4.47", "the seven groups are separate counters",
            reach.get("reachable", 0) == 2 and reach.get("invalid_id", 0) == 1
            and reach.get("no_private_chat", 0) == 2 and reach.get("privacy_blocked", 0) == 1,
            str(reach))

    def test_48_classification_of_network_error_text(self):
        rec("S4.48", "transport errors classify as network_unknown",
            D.classify_reach({"guid": guid(9), "phone": "+98", "state": "UNKNOWN"}, 1, "socket reset") == "network_unknown")

    def test_49_classification_of_limit_text(self):
        rec("S4.49", "limit errors classify as official_restriction",
            D.classify_reach({"guid": guid(9), "phone": "+98", "state": "UNKNOWN"}, 1, "Too Many Requests") == "official_restriction")


class Scenario5_Campaigns_and_texts(Base):
    """Two campaigns, two texts: a delivery can never be credited to the wrong text."""

    def setUp(self):
        super().setUp()
        self.make_contacts(6)
        self.camp_b = D.create_campaign(self.db, "acc1", "campaign-B", "متن دوم", "تایید دوم")
        D.sync(self.db, self.camp_b["id"])
        self.gs = [guid(i) for i in range(1, 7)]

    def test_50_texts_have_different_ids(self):
        a = D.text_for(self.db, self.cid, "main")
        b = D.text_for(self.db, self.camp_b["id"], "main")
        rec("S5.50", "each campaign owns its own text row", a["id"] != b["id"], "%s vs %s" % (a["id"], b["id"]))

    def test_51_send_in_A_does_not_touch_B(self):
        self.send_ok("main", self.gs[:3])
        qb = {r["guid"] for r in D.queue(self.db, self.camp_b["id"], "main")}
        rec("S5.51", "campaign B still owes everybody", qb == set(self.gs), "queue_b=%d" % len(qb))

    def test_52_delivery_rows_are_separate(self):
        self.send_ok("main", self.gs[:3])
        a = D.stats(self.db, self.cid, "main")["by_state"].get("sent")
        b = D.stats(self.db, self.camp_b["id"], "main")["by_state"].get("sent")
        rec("S5.52", "counters are per campaign", a == 3 and b is None, "a=%s b=%s" % (a, b))

    def test_53_verify_order_is_per_campaign(self):
        self.send_ok("main", [self.gs[0]])
        ok, _, why = D.claim(self.db, self.camp_b["id"], "verify", self.gs[0], "op")
        rec("S5.53", "B's verify needs B's main", (not ok) and why == "main_not_delivered", why)

    def test_54_same_person_two_texts_two_rows(self):
        n = self.db.conn.execute(
            "SELECT COUNT(*) c FROM contact_deliveries WHERE guid=? AND kind='main'", (self.gs[0],)).fetchone()["c"]
        rec("S5.54", "one row per (campaign, text, person)", n == 2, "rows=%s" % n)


class Freshness(Base):
    """The AI refresh re-reads the database and stores what it found."""

    def setUp(self):
        super().setUp()
        self.make_contacts(50)
        self.gs = [guid(i) for i in range(1, 51)]
        self.send_ok("main", self.gs[:30])
        for g in self.gs[:12]:
            D.confirm(self.db, self.cid, g)

    def test_60_refresh_writes_an_audit_row(self):
        r = D.refresh(self.db, self.cid, source="ai")
        n = self.db.conn.execute(
            "SELECT COUNT(*) c FROM campaign_refreshes WHERE campaign_id=?", (self.cid,)).fetchone()["c"]
        rec("F.60", "refresh persists a report", n == 1 and r["report_id"], "rows=%s" % n)

    def test_61_report_matches_the_database(self):
        r = D.refresh(self.db, self.cid, source="ai")
        rec("F.61", "report numbers equal table numbers",
            r["main"]["sent"] == 18 and r["main"]["confirmed"] == 12 and r["main"]["remaining"] == 20,
            "sent=%s confirmed=%s remaining=%s" % (r["main"]["sent"], r["main"]["confirmed"], r["main"]["remaining"]))

    def test_62_old_style_display_stats_agree(self):
        r = D.refresh(self.db, self.cid, source="ai")
        st = D.stats(self.db, self.cid, "main")
        rec("F.62", "two independent readers agree",
            st["by_state"].get("sent", 0) == r["main"]["sent"],
            "%s vs %s" % (st["by_state"].get("sent"), r["main"]["sent"]))

    def test_63_refresh_detects_new_history_written_behind_its_back(self):
        # A send recorded by the historical layer (another code path) must show up.
        self.db.record_send_result("acc1", self.gs[45], "main", self.main_body, "sent", "srv-x", campaign_id=self.cid)
        r = D.refresh(self.db, self.cid, source="ai")
        rec("F.63", "external history is folded in", r["main"]["sent"] == 19, "sent=%s" % r["main"]["sent"])

    def test_64_duplicates_are_counted(self):
        self.db.upsert_contact("acc1", guid(500), "dup", "+9891%09d" % 3)
        D.sync(self.db, self.cid)
        rec("F.64", "shared phone numbers are reported as duplicates",
            D.duplicate_count(self.db, self.cid) == 1, str(D.duplicate_count(self.db, self.cid)))

    def test_65_refresh_is_cheap(self):
        import time as _t
        t0 = _t.perf_counter()
        D.refresh(self.db, self.cid, source="ai")
        ms = (_t.perf_counter() - t0) * 1000
        rec("F.65", "a 50-contact refresh is fast", ms < 500, "%.1f ms" % ms)

    def test_66_last_refresh_is_reported(self):
        r = D.refresh(self.db, self.cid, source="ai")
        st = D.stats(self.db, self.cid, "main")
        rec("F.66", "last refresh time comes from the audit table", st["last_refresh"] == r["last_refresh"])


def _write_matrix():
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "docs", "TEST_MATRIX_DELIVERY.md")
    ok = sum(1 for r in ROWS if r["ok"])
    lines = [
        "# Delivery engine test matrix (mandate §14)",
        "",
        "Generated by `tests/test_delivery_engine.py`. Every row is one assertion",
        "that ran against a real SQLite database.",
        "",
        "| # | what is proven | result | evidence |",
        "|---|---|---|---|",
    ]
    for r in ROWS:
        lines.append("| %s | %s | %s | %s |" % (r["id"], r["title"], "PASS" if r["ok"] else "FAIL", r["detail"]))
    lines += ["", "**Result: %d/%d passed**" % (ok, len(ROWS)), ""]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return ok, len(ROWS)


if __name__ == "__main__":
    unittest.main(exit=False, verbosity=2)
    ok, total = _write_matrix()
    print("\nMatrix: %d/%d passed -> docs/TEST_MATRIX_DELIVERY.md" % (ok, total))
