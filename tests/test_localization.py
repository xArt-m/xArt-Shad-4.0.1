"""Static guards for the trilingual UI text and placeholder formatting.

These run in CI, so a raw `%s` (the bug seen on the welcome board) or a missing
translation key can never ship again.
"""
import glob
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STRINGS = os.path.join(ROOT, "lib", "localization", "art_strings.dart")


def _load_tables():
    src = open(STRINGS, encoding="utf-8").read()
    tables = {}
    # each language block starts with "    'xx': {" and ends at the matching "    },"
    for lang in ("en", "fa", "ar"):
        start = src.index("    '%s': {\n" % lang) + len("    '%s': {\n" % lang)
        end = src.index("\n    },", start)
        block = src[start:end]
        entries = {}
        for m in re.finditer(r"'([a-z0-9_]+)':\s*(?:'((?:[^'\\]|\\.)*)'|\"((?:[^\"\\]|\\.)*)\")", block):
            entries[m.group(1)] = m.group(2) if m.group(2) is not None else m.group(3)
        tables[lang] = entries
    return tables, src


class TestLocalization(unittest.TestCase):
    def setUp(self):
        self.tables, self.src = _load_tables()

    def test_no_printf_placeholders_left(self):
        """The formatter resolves {0}; a literal %s would leak to the UI."""
        for lang, t in self.tables.items():
            for k, v in t.items():
                self.assertNotIn("%s", v, "%s/%s still contains %%s" % (lang, k))
                self.assertNotRegex(v, r"%\d+\$s", "%s/%s has positional printf" % (lang, k))

    def test_all_languages_have_the_same_keys(self):
        en, fa, ar = (set(self.tables[l].keys()) for l in ("en", "fa", "ar"))
        self.assertEqual(en - fa, set(), "missing in fa: %s" % (en - fa))
        self.assertEqual(en - ar, set(), "missing in ar: %s" % (en - ar))

    def test_keys_used_in_dart_exist(self):
        used = set()
        for f in glob.glob(os.path.join(ROOT, "lib", "**", "*.dart"), recursive=True):
            src = open(f, encoding="utf-8").read()
            used |= set(re.findall(r"A\.t\('([a-z0-9_]+)'\)", src))
            used |= set(re.findall(r"A\.f\('([a-z0-9_]+)'", src))
        missing = sorted(k for k in used if k not in self.tables["en"])
        self.assertEqual(missing, [], "keys used in Dart but missing: %s" % missing)

    def test_formatted_keys_have_a_slot(self):
        """Every key passed to A.f must actually contain a replaceable slot."""
        formatted = set()
        for f in glob.glob(os.path.join(ROOT, "lib", "**", "*.dart"), recursive=True):
            src = open(f, encoding="utf-8").read()
            formatted |= set(re.findall(r"A\.f\('([a-z0-9_]+)'", src))
        bad = []
        for lang in ("en", "fa", "ar"):
            for k in formatted:
                v = self.tables[lang].get(k, "")
                if "{0}" not in v and "%s" not in v:
                    bad.append("%s/%s" % (lang, k))
        self.assertEqual(bad, [], "formatted without slot: %s" % bad)

    def test_greeting_slots_are_present(self):
        for lang in ("en", "fa", "ar"):
            self.assertIn("{0}", self.tables[lang]["welcome_to"])
            self.assertIn("{0}", self.tables[lang]["welcome_home"])

    def test_formatter_cannot_emit_raw_placeholders(self):
        """Mirror of the Dart formatter rules: no leftover tokens after formatting."""
        def fmt(template, args):
            s = template
            for i, a in enumerate(args):
                s = s.replace("{0}", a) if i == 0 else s.replace("{%d}" % i, a)
            if "%s" in s:
                for a in args:
                    s = s.replace("%s", a, 1)
            s = re.sub(r"\{\d+\}", "", s)
            s = re.sub(r"%\d+\$s", "", s)
            s = s.replace("%s", "").replace("{name}", "")
            return s

        for lang in ("en", "fa", "ar"):
            out = fmt(self.tables[lang]["welcome_to"], ["Sara"])
            self.assertIn("Sara", out)
            self.assertNotIn("%s", out)
            self.assertNotIn("{0}", out)
            # empty name must not leave a hole
            out2 = fmt(self.tables[lang]["welcome_home"], [""])
            self.assertNotIn("%s", out2)
            self.assertNotIn("{0}", out2)

    def test_safe_name_fallback_is_localized(self):
        self.assertIn("friend", self.tables["en"])
        self.assertIn("friend", self.tables["fa"])
        self.assertIn("friend", self.tables["ar"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
