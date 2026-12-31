"""The detection engine on its own (mandate §16).

No database, no UI, no network: exact strings in, explicit decisions out. Every
case below is one of the situations the user listed — spacing and nim-fasele,
Persian vs Arabic letters, invisible characters, emoji, links, multi-line text,
minor formatting, replies related to the main message, similar-but-unrelated
messages, duplicates, out-of-campaign messages and ambiguous replies.
"""
import sys
import unittest

sys.path.insert(0, "python")
from xart import detect as D

MAIN = "سلام {name}\nاین پیام اصلی کمپین است. لطفاً تایید کنید."
VERIFY = "سلام {name}\nممنون که پیام ما را دیدید. برای نهایی شدن، کلمه «تایید» را بفرستید."


class TestClean(unittest.TestCase):
    def test_nim_fasele_and_spacing_are_the_same(self):
        self.assertEqual(D.skeleton("سلام می‌خوام بیام"), D.skeleton("سلام میخوام  بیام"))

    def test_arabic_and_persian_letters_are_the_same(self):
        self.assertEqual(D.skeleton("كتاب"), D.skeleton("کتاب"))
        self.assertEqual(D.skeleton("مي خواهم"), D.skeleton("می\u200cخواهم"))

    def test_invisible_characters_are_ignored(self):
        dirty = "سلام\u200f\u200e پیام\u200b اصلي\u200c\u00ad"
        self.assertEqual(D.skeleton(dirty), D.skeleton("سلام پیام اصلی"))

    def test_emoji_and_links_are_not_content(self):
        self.assertEqual(D.skeleton("سلام 👍 https://x.ir/a?b=1 خوبی؟"), D.skeleton("سلام خوبی"))

    def test_punctuation_does_not_matter(self):
        self.assertEqual(D.skeleton("سلام، خوبی؟!"), D.skeleton("سلام خوبی"))

    def test_digits_are_unified(self):
        self.assertEqual(D.skeleton("کد ۱۲۳۴"), D.skeleton("کد 1234"))


class TestMatchConfigured(unittest.TestCase):
    def test_exact_text_is_the_main_text(self):
        m = D.match_text(MAIN, MAIN)
        self.assertEqual(m["decision"], "main")
        self.assertEqual(m["confidence"], 1.0)
        self.assertEqual(m["reason"], "exact")

    def test_formatting_only_is_still_the_same_text(self):
        body = MAIN.replace(".", "،").replace("\n", " \n ") + " "
        m = D.match_text(body, MAIN)
        self.assertEqual(m["decision"], "main")
        self.assertGreaterEqual(m["confidence"], 0.9)
        self.assertIn("formatting", m["reason"])

    def test_emoji_and_links_added_by_the_sender_are_tolerated(self):
        body = MAIN.replace("لطفاً", "👍 لطفاً https://example.com/x")
        m = D.match_text(body, MAIN)
        self.assertEqual(m["decision"], "main")
        self.assertIn("emoji", m["reason"])

    def test_multi_line_joined_into_one_line(self):
        m = D.match_text(MAIN.replace("\n", " "), MAIN)
        self.assertEqual(m["decision"], "main")

    def test_one_or_two_typos_still_match(self):
        body = MAIN.replace("کمپین", "کمپين").replace("تایید", "تاييد")
        m = D.match_text(body, MAIN)
        self.assertEqual(m["decision"], "main")
        self.assertGreaterEqual(m["confidence"], 0.85)

    def test_similar_but_unrelated_text_is_not_the_campaign_text(self):
        other = "سلام {name}\nاین پیام یک کمپین دیگر است. لطفاً تایید کنید."
        m = D.match_text(other, MAIN)
        self.assertEqual(m["decision"], "not_matched")
        self.assertIn(m["reason"], ("similar_unrelated", "out_of_campaign"))

    def test_a_different_campaign_is_not_counted(self):
        m = D.match_text("سلام، تخفیف ویژه نوروز را از دست ندهید!", MAIN)
        self.assertEqual(m["decision"], "not_matched")
        self.assertEqual(m["reason"], "out_of_campaign")

    def test_empty_or_missing_config_never_matches(self):
        self.assertEqual(D.match_text("سلام", "")["reason"], "no_config")
        self.assertEqual(D.match_text("", MAIN)["reason"], "empty")

    def test_match_any_prefers_the_real_text(self):
        hit = D.match_any(VERIFY, {"main": MAIN, "verify": VERIFY})
        self.assertEqual(hit["kind"], "verify")
        self.assertEqual(hit["confidence"], 1.0)


class TestHistory(unittest.TestCase):
    def test_duplicates_are_flagged_not_counted_twice(self):
        msgs = [{"id": "1", "text": MAIN}, {"id": "2", "text": MAIN + " "},
                {"id": "3", "text": "سلام"}]
        out = D.detect_messages(msgs, {"main": MAIN})
        self.assertEqual([x["decision"] for x in out], ["main", "duplicate", "not_matched"])
        self.assertEqual(out[1]["reason"], "duplicate")
        self.assertEqual(out[1]["message_id"], "2")

    def test_out_of_campaign_message_in_the_same_chat_is_ignored(self):
        msgs = [{"id": "9", "text": "سلام، ببخشید مزاحم شدم"}]
        out = D.detect_messages(msgs, {"main": MAIN, "verify": VERIFY})
        self.assertEqual(out[0]["decision"], "not_matched")

    def test_every_decision_carries_reason_and_confidence(self):
        out = D.detect_messages([{"text": MAIN}, {"text": "چی؟"}], {"main": MAIN})
        for row in out:
            self.assertIn("reason", row)
            self.assertIn("confidence", row)


class TestReplies(unittest.TestCase):
    def test_explicit_confirmation_after_the_verify_message(self):
        r = D.reply_is_confirmation("تایید", VERIFY)
        self.assertTrue(r["confirmed"])
        self.assertEqual(r["reason"], "explicit_confirmation")
        self.assertGreaterEqual(r["confidence"], 0.9)

    def test_explicit_confirmation_without_a_verify_message_is_not_enough(self):
        r = D.reply_is_confirmation("تایید", VERIFY, has_verify_in_history=False)
        self.assertFalse(r["confirmed"])
        self.assertEqual(r["reason"], "verify_not_in_history")

    def test_bare_ok_is_ambiguous_without_a_link(self):
        r = D.reply_is_confirmation("باشه", VERIFY)
        self.assertFalse(r["confirmed"])
        self.assertEqual(r["reason"], "ambiguous_weak")

    def test_bare_ok_is_enough_when_it_replies_to_the_verify_message(self):
        r = D.reply_is_confirmation("باشه", VERIFY, replied_to_verify=True)
        self.assertTrue(r["confirmed"])
        self.assertEqual(r["reason"], "weak_but_linked")

    def test_negative_reply_is_never_a_confirmation(self):
        for text in ("نمیخوام", "شماره اشتباه", "کی هستی؟", "stop"):
            r = D.reply_is_confirmation(text, VERIFY, replied_to_verify=True)
            self.assertFalse(r["confirmed"], text)
            self.assertEqual(r["reason"], "negative_reply")

    def test_quoted_text_counts_as_receipt(self):
        r = D.reply_is_confirmation(VERIFY, VERIFY)
        self.assertTrue(r["confirmed"])
        self.assertIn(r["reason"], ("quoted_text", "explicit_confirmation"))

    def test_unrelated_talk_is_not_a_confirmation(self):
        r = D.reply_is_confirmation("قیمت چنده؟", VERIFY, replied_to_verify=True)
        self.assertFalse(r["confirmed"])
        self.assertEqual(r["reason"], "unrelated_reply")

    def test_someone_who_never_received_main_cannot_confirm(self):
        r = D.reply_is_confirmation("تایید", VERIFY, has_verify_in_history=False,
                                    main_in_history=False)
        self.assertFalse(r["confirmed"])

    def test_empty_reply(self):
        self.assertEqual(D.reply_is_confirmation("")["reason"], "empty")


class TestMessageIds(unittest.TestCase):
    def test_ids_are_extracted_from_the_formats_clients_use(self):
        self.assertEqual(D.parse_message_id("123456"), "123456")
        self.assertEqual(D.parse_message_id("msg-1234567"), "1234567")
        self.assertEqual(D.parse_message_id(998877), "998877")
        self.assertEqual(D.parse_message_id("abc"), "")


if __name__ == "__main__":
    unittest.main(verbosity=2)
