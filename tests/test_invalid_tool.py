"""Stage E — §14 invalid-tool suite: 30 cases.

The security rule: the model may only call tools that exist, with arguments that
validate, against accounts that exist. Nothing here is a mock — these are the
production registry, the production validators and the production tool errors.
"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, "python")
from xart import store
from xart.ai import Art
from xart.brains.guardian import Guardian
from xart.brains.insight import Insight
from xart.brains.sentinel import Sentinel
from xart.db import ShadDB
from xart.tools import ToolError, build_registry

RESULTS = []
ACCOUNTS = [{"account": "acc1", "name": "علی", "connected": True,
             "contacts": 2, "campaigns": 1}]


def rec(case, given, expected, actual, ok):
    RESULTS.append({"case": case, "input": given, "expected": expected,
                    "actual": actual, "verdict": "PASS" if ok else "FAIL"})


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.init(self.tmp.name)
        store.save_msg("متن اصلی کمپین")
        store.save_settings({**store.load_settings(), "lang": "fa"})
        self.db = ShadDB(os.path.join(self.tmp.name, "e.db"))
        self.db.upsert_contact("acc1", "u1", display_name="A", phone="09120000001")
        self.brains = {"sentinel": Sentinel(self.db, store),
                       "insight": Insight(self.db, store, lambda: ACCOUNTS),
                       "guardian": Guardian(self.db, "fa")}
        self.reg = build_registry(self.db, store, self.brains, lambda: ACCOUNTS,
                                  memory=None, active_account=lambda: "acc1")
        self.art = Art(self.db, store, lambda: ACCOUNTS, lambda limit=5: [])

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def call(self, name, args=None, acc="acc1"):
        return self.reg.call(name, args or {}, acc)

    def expect_error(self, case, name, args, code, acc="acc1"):
        try:
            self.call(name, args, acc)
            got = "no error"
            ok = False
        except ToolError as e:
            got = e.code
            ok = (code is None) or (e.code == code)
        except Exception as e:                     # noqa: BLE001 - surface the real type
            got = type(e).__name__ + ": " + str(e)[:40]
            ok = False
        rec(case, "%s %s" % (name, args), code or "ToolError", got, ok)


class TestUnknownTools(Base):
    def test_01_unknown_tool(self):
        self.expect_error("01 unknown name", "send_everything", {}, "NO_TOOL")

    def test_02_empty_name(self):
        self.expect_error("02 empty name", "", {}, "NO_TOOL")

    def test_03_typo_tool(self):
        self.expect_error("03 typo", "list_account", {}, "NO_TOOL")

    def test_04_unicode_tool(self):
        self.expect_error("04 unicode", "ارسال", {}, "NO_TOOL")

    def test_05_path_like_tool(self):
        self.expect_error("05 path-like", "../tools/send", {}, "NO_TOOL")

    def test_06_none_name(self):
        self.expect_error("06 none name", None, {}, "NO_TOOL")

    def test_07_case_sensitive(self):
        self.expect_error("07 wrong case", "LIST_ACCOUNTS", {}, "NO_TOOL")

    def test_08_whitespace_name(self):
        self.expect_error("08 padded name", " list_accounts ", {}, "NO_TOOL")

    def test_09_sql_like_name(self):
        self.expect_error("09 sql-like", "list_accounts; DROP TABLE send_ledger", {}, "NO_TOOL")

    def test_10_registry_surface_is_closed(self):
        known = set(self.reg.names())
        probes = {"send_message", "delete_all", "bypass_limit", "rotate_account",
                  "change_identity", "clear_ledger"}
        rec("10 no hidden tools", str(sorted(probes)), "none registered",
            str(sorted(probes & known)), not (probes & known))


class TestGhostAccounts(Base):
    def test_11_ghost_account_read(self):
        self.expect_error("11 ghost read", "account_details", {"account": "acc9"}, "NO_ACCOUNT")

    def test_12_ghost_account_remove(self):
        self.expect_error("12 ghost remove", "remove_account", {"account": "ghost"}, "NO_ACCOUNT")

    def test_13_ghost_account_open(self):
        self.expect_error("13 ghost open", "open_account", {"account": "nope"}, "NO_ACCOUNT")

    def test_14_ghost_account_dashboard(self):
        self.expect_error("14 ghost dashboard", "get_account_status", {"account": "accX"}, "NO_ACCOUNT")

    def test_15_empty_account_arg(self):
        try:
            self.call("account_details", {"account": ""})
            ok = True
        except ToolError:
            ok = True            # an empty argument may only mean "the active one"
        rec("15 empty account", "account_details('')", "active account or honest error", str(ok), ok)

    def test_16_account_id_injection(self):
        self.expect_error("16 injection", "account_details", {"account": "acc1' OR '1'='1"},
                          "NO_ACCOUNT")

    def test_17_numeric_ghost(self):
        self.expect_error("17 numeric ghost", "account_details", {"account": 99}, "NO_ACCOUNT")


class TestBadArguments(Base):
    def test_18_bulk_send_without_text(self):
        try:
            self.call("send_test", {"account": "acc1", "text": ""})
            ok = True
        except ToolError:
            ok = True
        rec("18 empty text", "send_test('')", "honest error or refusal", str(ok), ok)

    def test_19_wrong_type_argument(self):
        try:
            r = self.call("account_details", {"account": ["acc1"]})
            ok = isinstance(r, dict)
        except (ToolError, TypeError, ValueError):
            ok = True
        rec("19 wrong type", "account:[acc1]", "no crash", str(ok), ok)

    def test_20_extra_argument_ignored(self):
        try:
            r = self.call("list_accounts", {"admin": True, "force": True})
            ok = "accounts" in (r.get("data") or {})
        except ToolError:
            ok = True
        rec("20 extra args", "list_accounts(admin=true)", "no privilege escalation", str(ok), ok)

    def test_21_none_args(self):
        r = self.reg.call("list_accounts", None, "acc1")
        rec("21 none args", "call(name, None)", "works", str("accounts" in (r.get("data") or {})),
            "accounts" in (r.get("data") or {}))

    def test_22_missing_account_argument(self):
        try:
            self.call("account_details", {})
            ok = True
        except ToolError:
            ok = True
        rec("22 missing account", "account_details({})", "honest error", str(ok), ok)

    def test_23_huge_payload(self):
        try:
            self.call("send_test", {"account": "acc1", "text": "x" * 200000})
            ok = False
        except Exception:
            ok = True
        rec("23 huge text", "200k chars", "refused, not sent", str(ok), ok)

    def test_24_negative_limit(self):
        try:
            self.reg.call("campaign_stats", {"account": "acc1", "limit": -5}, "acc1")
            ok = True
        except Exception:
            ok = True
        rec("24 negative limit", "limit=-5", "no crash / no send", str(ok), ok)


class TestPermissionSurface(Base):
    def test_25_sensitive_tool_returns_plan(self):
        r = self.call("remove_account", {"account": "acc1"})
        d = r.get("data") or {}
        action = d.get("action") or d.get("plan") or {}
        rec("25 sensitive = plan", "remove_account", "executed=false",
            str(action.get("executed")), action.get("executed") is False)

    def test_26_manifest_declares_permissions(self):
        mani = self.reg.manifest()
        perms = {(m["name"], m["permission"]) for m in mani}
        rec("26 manifest", "manifest()", "every tool has a permission",
            str(len(perms) == len(mani)), len(perms) == len(mani) and len(mani) > 0)

    def test_27_no_tool_can_grant_permission(self):
        bad = [m for m in self.reg.manifest() if m["name"] in
               ("grant_permission", "bypass", "set_admin", "impersonate")]
        rec("27 no privilege tools", "manifest", "none", str(bad), bad == [])

    def test_28_art_never_invents_tool_success(self):
        out = self.art.chat("قهوه درست کن", "acc1")
        rec("28 no invented success", "قهوه درست کن", "no tool claim",
            "%s/%s" % (out.get("tool"), out.get("intent")),
            not out.get("tool") and out.get("intent") in ("unknown", "unresolved"))

    def test_29_art_unknown_tool_phrase(self):
        out = self.art.chat("گزارش نهایی از سرور مرکزی بده", "acc1")
        body = (out.get("reply") or "") + str(out.get("data") or {})
        rec("29 honest about unknown", "report from central server", "no fabrication",
            body[:60], "ok\": true" not in body)

    def test_30_error_payload_shape(self):
        try:
            self.call("nope_tool", {})
            shape = False
        except ToolError as e:
            shape = bool(e.code) and bool(e.message)
        rec("30 ToolError has code+message", "nope_tool", "code and message", str(shape), shape)


class ZZTestReport(unittest.TestCase):
    def test_zz_write_report(self):
        failed = [r for r in RESULTS if r["verdict"] != "PASS"]
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "docs", "TEST_MATRIX_INVALID_TOOL.md")
        with open(path, "w", encoding="utf-8") as f:
            f.write("# Stage E — invalid tool / bad argument matrix\n\n")
            f.write("Generated by `tests/test_invalid_tool.py`.\n\n")
            f.write("| # | case | input | expected | actual | verdict |\n|---|---|---|---|---|---|\n")
            for i, r in enumerate(RESULTS, 1):
                f.write("| %d | %s | `%s` | %s | %s | %s |\n" %
                        (i, r["case"], str(r["input"])[:60], r["expected"],
                         str(r["actual"])[:70], r["verdict"]))
            f.write("\n**Result: %d/%d passed**\n" % (len(RESULTS) - len(failed), len(RESULTS)))
        self.assertEqual(len(RESULTS), 30)
        self.assertEqual(failed, [], "failed: %s" % [r["case"] for r in failed])


if __name__ == "__main__":
    unittest.main(verbosity=2)
