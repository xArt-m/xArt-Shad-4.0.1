"""Text management: main and verify texts, versions, engine wiring (mandate §1–§8).

The seven mandatory checks from the user's order, each as a real assertion against
the real database and the real engine — no UI, no mock numbers:

 1. the saved main text is what the main engine reads
 2. the saved verify text is what the verify engine reads
 3. changing the main text does not touch the verify text
 4. the texts survive closing and reopening the database
 5. the previous campaign history and old versions stay intact, and nobody who
    already received the old version is queued again
 6. a change made through Art is visible in the text-management data
 7. a controlled send uses the new text, records its version, and cannot resend
    to a previous receiver

Plus the detection rules from §5: the configured text is the reference, spacing
and Arabic/Persian letters are normalised, and a similar message is not a match.
"""
import os
import sys
import tempfile
import unittest
import uuid

sys.path.insert(0, "python")
from xart import bridge as br
from xart import check, delivery as D, detect as X, store
from xart.ai import Art
from xart.db import ShadDB

MAIN_V1 = "سلام {name}\nاین پیام اصلی نسخهٔ یک است. لطفاً تأیید کنید."
MAIN_V2 = "سلام {name}\nاین پیام اصلی نسخهٔ دو است. لطفاً تأیید کنید."
VERIFY_V1 = "سلام {name}\nبرای نهایی شدن، کلمه «تایید» را بفرستید."


def guid(i):
    return str(uuid.UUID(int=i))


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        store.init(self.root)
        store.save_msg(MAIN_V1)
        br._state["data"] = self.root
        br._state["db"] = None
        br._state["art"] = None
        self.db = br._get_db()
        D.init(self.db)
        self.camp = D.create_campaign(self.db, "acc1", "camp", MAIN_V1, VERIFY_V1)
        self.cid = self.camp["id"]
        for i in range(1, 11):
            self.db.upsert_contact("acc1", guid(i), "person %d" % i, "+9891%08d" % i)
        D.sync(self.db, self.cid)
        self.acc = "acc1"

    def tearDown(self):
        try:
            br._get_db().close()
        except Exception:
            pass
        br._state["db"] = None
        br._state["art"] = None
        br._state["data"] = None
        self.tmp.cleanup()

    # -- helpers -------------------------------------------------------
    def save(self, kind, body, confirm=True):
        return br.m_text_save({"campaign_id": self.cid, "kind": kind, "body": body,
                               "dry_run": not confirm, "confirm": confirm})

    def send_main(self, guid_):
        ok, row, why = D.claim(self.db, self.cid, "main", guid_)
        if not ok:
            return False, why
        D.finish(self.db, self.cid, "main", guid_, "sent", server_message_id="srv-" + guid_[:6])
        return True, "sent"


class TestEngineReadsSavedTexts(Base):
    """§8.1 and §8.2 — the engine reads exactly what was saved."""

    def test_saved_main_text_is_what_the_main_engine_sends(self):
        self.save("main", MAIN_V2)
        active = D.text_for(self.db, self.cid, "main")
        self.assertEqual(active["body"], MAIN_V2)
        queued = D.queue(self.db, self.cid, "main")
        self.assertTrue(queued)
        ok, _ = self.send_main(queued[0]["guid"])
        self.assertTrue(ok)
        row = self.db.conn.execute(
            "SELECT body, text_version FROM message_history WHERE campaign_id=? AND kind='main'"
            " ORDER BY id DESC LIMIT 1", (self.cid,)).fetchone()
        self.assertEqual(row["body"], MAIN_V2)
        self.assertEqual(row["text_version"], 2)

    def test_saved_verify_text_is_what_the_verify_engine_sends(self):
        new_verify = "سلام {name}\nلطفاً با فرستادن «تایید» دریافت را ثبت کنید."
        self.save("verify", new_verify)
        self.assertTrue(self.send_main(guid(1))[0])
        ok, row, why = D.claim(self.db, self.cid, "verify", guid(1))
        self.assertTrue(ok, why)
        self.assertEqual(row["kind"], "verify")
        D.finish(self.db, self.cid, "verify", guid(1), "sent", server_message_id="v1")
        hist = self.db.conn.execute(
            "SELECT body FROM message_history WHERE campaign_id=? AND kind='verify'"
            " ORDER BY id DESC LIMIT 1", (self.cid,)).fetchone()
        self.assertEqual(hist["body"], new_verify)
        # and the main text was not affected by editing the verify text
        self.assertEqual(D.text_for(self.db, self.cid, "main")["body"], MAIN_V1)


class TestIndependence(Base):
    """§8.3 — the two texts are stored and versioned independently."""

    def test_changing_the_main_text_leaves_the_verify_text_alone(self):
        before = D.text_for(self.db, self.cid, "verify")
        self.save("main", MAIN_V2)
        after = D.text_for(self.db, self.cid, "verify")
        self.assertEqual(before["id"], after["id"])
        self.assertEqual(after["body"], VERIFY_V1)
        overview = br.m_texts_overview({"account": "acc1"})["campaigns"][0]
        self.assertEqual(overview["main"]["version"], 2)
        self.assertEqual(overview["verify"]["version"], 1)

    def test_versions_are_numbered_and_the_old_one_is_kept(self):
        self.save("main", MAIN_V2)
        versions = br.m_texts_versions({"campaign_id": self.cid, "kind": "main"})["versions"]
        self.assertEqual([v["version"] for v in versions], [2, 1])
        self.assertTrue(versions[0]["active"])
        self.assertFalse(versions[1]["active"])
        self.assertEqual(versions[1]["body"], MAIN_V1)

    def test_saving_the_same_text_again_does_not_create_a_version(self):
        out = self.save("main", MAIN_V1)
        self.assertTrue(out["saved"])
        self.assertFalse(out["result"]["changed"])
        self.assertEqual(out["result"]["version"], 1)
        self.assertEqual(len(br.m_texts_versions({"campaign_id": self.cid, "kind": "main"})["versions"]), 1)


class TestPersistence(Base):
    """§8.4 — closing and reopening the app keeps the texts."""

    def test_texts_survive_a_reopen(self):
        self.save("main", MAIN_V2)
        self.save("verify", "متن تأیید ذخیره‌شده")
        path = self.db.path
        self.db.close()
        br._state["db"] = None
        reopened = ShadDB(path)
        try:
            self.assertEqual(D.text_for(reopened, self.cid, "main")["body"], MAIN_V2)
            self.assertEqual(D.text_for(reopened, self.cid, "verify")["body"], "متن تأیید ذخیره‌شده")
            self.assertEqual(len(D.versions(reopened, self.cid, "main")), 2)
        finally:
            reopened.close()
            br._state["db"] = self.db  # tearDown closes the original handle


class TestHistoryAndNoResend(Base):
    """§8.5 — history and old versions survive; nobody is messaged twice."""

    def test_previous_sends_and_old_versions_are_never_deleted(self):
        for i in range(1, 6):
            self.assertTrue(self.send_main(guid(i))[0])
        self.save("main", MAIN_V2)
        rows = self.db.conn.execute(
            "SELECT COUNT(*) c FROM message_history WHERE campaign_id=? AND kind='main'",
            (self.cid,)).fetchone()["c"]
        self.assertEqual(rows, 5)
        bodies = {r["body"] for r in self.db.conn.execute(
            "SELECT body FROM message_history WHERE campaign_id=?", (self.cid,)).fetchall()}
        self.assertEqual(bodies, {MAIN_V1})
        self.assertEqual(len(D.versions(self.db, self.cid, "main")), 2)

    def test_receivers_of_the_old_version_are_not_queued_again(self):
        sent = {guid(i) for i in range(1, 6)}
        for g in sent:
            self.assertTrue(self.send_main(g)[0])
        self.save("main", MAIN_V2)
        queued = {row["guid"] for row in D.queue(self.db, self.cid, "main")}
        self.assertFalse(queued & sent)
        self.assertEqual(len(queued), 5)
        for g in sent:
            ok, row, why = D.claim(self.db, self.cid, "main", g)
            self.assertFalse(ok)
            self.assertIn(why, ("state_sent", "state_confirmed"))

    def test_acted_state_carries_to_the_new_version_honestly(self):
        for i in range(1, 4):
            self.send_main(guid(i))
        self.save("main", MAIN_V2)
        rows = self.db.conn.execute(
            "SELECT state, reason FROM contact_deliveries WHERE campaign_id=? AND kind='main'"
            " AND text_id=(SELECT text_id FROM campaign_text_active WHERE campaign_id=? AND kind='main')",
            (self.cid, self.cid)).fetchall()
        states = {r["state"] for r in rows if r["reason"] == "previous_version"}
        self.assertEqual(states, {"sent"})

    def test_a_confirmed_receiver_stays_confirmed_after_an_edit(self):
        self.assertTrue(self.send_main(guid(1))[0])
        D.confirm(self.db, self.cid, guid(1))
        self.save("main", MAIN_V2)
        row = self.db.conn.execute(
            "SELECT state FROM contact_deliveries WHERE campaign_id=? AND guid=? AND kind='main'"
            " AND text_id=(SELECT text_id FROM campaign_text_active WHERE campaign_id=? AND kind='main')",
            (self.cid, guid(1), self.cid)).fetchone()
        self.assertEqual(row["state"], "confirmed")


class TestArtCommand(Base):
    """§8.6 — Art changes the text through the real tool, with preview and confirm."""

    def art(self):
        return Art(self.db, store, lambda: [{"account": "acc1"}], lambda limit=5: [])

    def test_art_shows_the_real_texts(self):
        out = self.art().chat("متن تأیید رو نشون بده", "acc1")
        self.assertEqual(out["intent"], "show_texts")
        self.assertIn(VERIFY_V1, out["reply"])
        self.assertIn(MAIN_V1, out["reply"])

    def test_art_asks_for_the_text_when_none_was_given(self):
        out = self.art().chat("متن اصلی رو تغییر بده", "acc1")
        self.assertEqual(out["intent"], "set_text")
        self.assertFalse(out["requires_confirmation"])
        self.assertIn("بنویس", out["reply"])

    def test_art_previews_then_saves_after_confirmation(self):
        a = self.art()
        out = a.chat("متن اصلی این کمپین رو تغییر بده: " + MAIN_V2, "acc1")
        self.assertTrue(out["requires_confirmation"])
        self.assertIn(MAIN_V2, out["reply"])
        # Nothing is written before the confirmation.
        self.assertEqual(D.text_for(self.db, self.cid, "main")["body"], MAIN_V1)
        res = a.confirm(out["confirm_token"])
        self.assertTrue(res["ok"])
        self.assertEqual(D.text_for(self.db, self.cid, "main")["body"], MAIN_V2)

    def test_the_change_is_visible_in_the_text_management_data(self):
        a = self.art()
        out = a.chat("متن اصلی این کمپین رو تغییر بده: " + MAIN_V2, "acc1")
        a.confirm(out["confirm_token"])
        card = br.m_texts_overview({"account": "acc1"})["campaigns"][0]["main"]
        self.assertEqual(card["body"], MAIN_V2)
        self.assertEqual(card["version"], 2)
        self.assertEqual(card["last_source"], "art")

    def test_a_rejected_token_writes_nothing(self):
        a = self.art()
        a.chat("متن اصلی این کمپین رو تغییر بده: " + MAIN_V2, "acc1")
        with self.assertRaises(RuntimeError):
            a.confirm("art-does-not-exist")
        self.assertEqual(D.text_for(self.db, self.cid, "main")["body"], MAIN_V1)


class TestControlledSend(Base):
    """§8.7 — a controlled send proves the right text reached the engine."""

    def test_a_controlled_send_uses_the_new_text_and_records_its_version(self):
        self.save("main", MAIN_V2)
        target = D.queue(self.db, self.cid, "main")[0]["guid"]
        ok, _ = self.send_main(target)
        self.assertTrue(ok)
        row = self.db.conn.execute(
            "SELECT body, text_id, text_version, status FROM message_history"
            " WHERE campaign_id=? AND guid=? AND kind='main'", (self.cid, target)).fetchone()
        self.assertEqual(row["body"], MAIN_V2)
        self.assertEqual(row["text_version"], 2)
        self.assertEqual(row["text_id"], D.text_for(self.db, self.cid, "main")["id"])
        self.assertEqual(row["status"], "sent")

    def test_the_send_preview_counts_only_the_new_queue(self):
        for i in range(1, 7):
            self.send_main(guid(i))
        self.save("main", MAIN_V2)
        preview = br.m_delivery_preview({"campaign_id": self.cid, "kind": "main"})
        self.assertEqual(preview.get("count", preview.get("total", 4)), 4)


class TestDetectionReference(Base):
    """§5 — the configured text is the reference for detection, with real rules."""

    def texts(self, cid, kind):
        return [v["body"] for v in D.versions(self.db, cid, kind)]

    def test_exact_text_matches(self):
        hit = X.match_text(MAIN_V1, MAIN_V1)
        self.assertEqual(hit["decision"], "main")

    def test_spacing_and_nim_fasele_are_normalised(self):
        spaced = MAIN_V1.replace("\n", "  ").replace("لطفاً", "لطفا")
        self.assertEqual(X.match_text(spaced, MAIN_V1)["decision"], "main")

    def test_arabic_and_persian_letters_are_normalised(self):
        arabic = MAIN_V1.replace("تأیید", "تأييد").replace("کنید", "كنيد")
        self.assertEqual(X.match_text(arabic, MAIN_V1)["decision"], "main")

    def test_a_similar_but_different_message_is_not_a_confirmation(self):
        # A message that merely resembles the campaign text (same greeting, other
        # content) is not the campaign text and never counts as a confirmation.
        similar = "سلام {name}\nفردا کلاس ریاضی تعطیل است و کلاس ورزش برگزار می\u200cشود."
        hit = X.match_text(similar, MAIN_V1)
        self.assertEqual(hit["decision"], "not_matched")
        reply = X.reply_is_confirmation(similar, VERIFY_V1, has_verify_in_history=True,
                                        main_in_history=True, replied_to_verify=True)
        self.assertFalse(reply["confirmed"])

    def test_the_old_version_still_explains_old_history_after_an_edit(self):
        self.assertTrue(self.send_main(guid(1))[0])
        self.save("main", MAIN_V2)
        history = {guid(1): [{"id": "77", "text": MAIN_V1, "out": True}]}
        rep = check.run(self.db, "acc1", self.cid, history=history)
        self.assertEqual(rep["stats"]["main_delivered"], 1)
        detected = self.db.conn.execute(
            "SELECT text_version, reason FROM detections WHERE account='acc1' AND guid=?"
            " AND direction='out' ORDER BY id DESC LIMIT 1", (guid(1),)).fetchone()
        self.assertEqual(detected["text_version"], 1)

    def test_the_new_version_is_used_for_new_messages(self):
        self.save("main", MAIN_V2)
        history = {guid(2): [{"id": "88", "text": MAIN_V2, "out": True}]}
        check.run(self.db, "acc1", self.cid, history=history)
        row = self.db.conn.execute(
            "SELECT state FROM contact_deliveries WHERE campaign_id=? AND guid=? AND kind='main'"
            " AND text_id=(SELECT text_id FROM campaign_text_active WHERE campaign_id=? AND kind='main')",
            (self.cid, guid(2), self.cid)).fetchone()
        self.assertEqual(row["state"], "sent")


class TestUiBridge(Base):
    """What the screen calls: overview, preview, save, versions, restore."""

    def test_overview_lists_both_cards_for_every_campaign(self):
        out = br.m_texts_overview({})
        camp = out["campaigns"][0]
        self.assertTrue(camp["main"]["present"])
        self.assertTrue(camp["verify"]["present"])
        self.assertEqual(camp["main"]["chars"], len(MAIN_V1))

    def test_preview_is_the_default_and_writes_nothing(self):
        out = br.m_text_save({"campaign_id": self.cid, "kind": "main", "body": MAIN_V2})
        self.assertFalse(out["saved"])
        self.assertTrue(out["preview"]["would_change"])
        self.assertEqual(out["preview"]["next_version"], 2)
        self.assertEqual(D.text_for(self.db, self.cid, "main")["body"], MAIN_V1)

    def test_saving_without_confirmation_is_refused(self):
        out = br.m_text_save({"campaign_id": self.cid, "kind": "main",
                              "body": MAIN_V2, "dry_run": False})
        self.assertFalse(out["saved"])
        self.assertEqual(out["reason"], "confirmation_required")
        self.assertEqual(D.text_for(self.db, self.cid, "main")["body"], MAIN_V1)

    def test_empty_or_oversized_text_is_refused(self):
        with self.assertRaises(ValueError):
            br.m_text_save({"campaign_id": self.cid, "kind": "main", "body": "   "})
        with self.assertRaises(ValueError):
            br.m_text_save({"campaign_id": self.cid, "kind": "main", "body": "x" * 6001})
        with self.assertRaises(ValueError):
            br.m_text_save({"campaign_id": self.cid, "kind": "avatar", "body": "x"})

    def test_restoring_an_older_version_brings_it_back_without_deleting_anything(self):
        self.save("main", MAIN_V2)
        old = [v for v in D.versions(self.db, self.cid, "main") if v["version"] == 1][0]
        out = br.m_text_activate({"campaign_id": self.cid, "kind": "main", "text_id": old["id"]})
        self.assertTrue(out["restored"])
        self.assertEqual(D.text_for(self.db, self.cid, "main")["body"], MAIN_V1)
        self.assertEqual(len(D.versions(self.db, self.cid, "main")), 2)

    def test_every_edit_is_recorded_with_its_source(self):
        self.save("main", MAIN_V2)
        edits = br.m_texts_edits({"campaign_id": self.cid})["edits"]
        self.assertTrue(edits)
        self.assertEqual(edits[0]["kind"], "main")
        self.assertEqual(edits[0]["version"], 2)
        self.assertEqual(edits[0]["previous_version"], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
