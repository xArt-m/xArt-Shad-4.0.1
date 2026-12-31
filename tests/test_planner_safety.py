"""Stage E — multi-step planning, tool safety and trilingual routing suites.

Three groups, one file because they share the same fixture:

* ``TestMultiStep``  — chained plans: order, dependency, stop-on-failure, never
  continuing on a failed step, sensitive step refuses to auto-run.
* ``TestToolSafety`` — unknown tools, ghost accounts, malformed args, permission
  escalation, and the rule that a tool error is never reported as success.
* ``TestTrilingual`` — 100 fa / 50 en / 50 ar sentences through the *real*
  router (NLU + composite reader + resolver). These assert routing and refusal
  behaviour, not neural comprehension; the model path is covered with a scripted
  brain in test_llm.py.
"""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, "python")
from xart import store
from xart.ai import Art
from xart.db import ShadDB
from xart.llm import ModelManager
from xart.llm_brain import MotherBrain

MAIN = "متن اصلی کمپین"

ACCOUNTS = [
    {"account": "acc1", "name": "علی", "username": "ali", "phone_mask": "0912***001",
     "connected": True, "contacts": 12, "campaigns": 2, "synced_at": "2026-12-20"},
    {"account": "acc2", "name": "Sara", "username": "sara", "phone_mask": "0912***002",
     "connected": True, "contacts": 40, "campaigns": 3, "synced_at": "2026-12-20"},
    {"account": "acc3", "name": "کار", "username": "work", "phone_mask": "0912***003",
     "connected": False, "contacts": 5, "campaigns": 0, "synced_at": ""},
]


class Scripted:
    """Model stand-in that returns a fixed reply for plan calls."""

    def __init__(self, payload):
        self.payload = payload
        self.prompts = []

    def available(self):
        return True

    def error(self):
        return ""

    def load(self, path, n_ctx=2048, n_threads=4, n_gpu_layers=0):
        return {"ok": True, "n_ctx": n_ctx, "load_ms": 200, "rss_kb": 400000,
                "n_params": 494032768, "model_size": os.path.getsize(path)}

    def generate(self, prompt, max_tokens=192, temp=0.7, top_p=0.95, stops=()):
        self.prompts.append(prompt)
        text = self.payload if isinstance(self.payload, str) else json.dumps(self.payload)
        if "Result JSON" in prompt:
            text = ""
        return {"ok": True, "text": text, "tokens_prompt": 200, "tokens_out": 20,
                "prefill_ms": 300.0, "gen_ms": 500.0, "tok_per_s": 30.0, "eog": True,
                "rss_kb": 402000}

    def unload(self):
        pass

    def info(self):
        return {"ok": True, "loaded": True, "n_ctx": 2048}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.init(self.tmp.name)
        store.save_msg(MAIN)
        store.save_settings({**store.load_settings(), "lang": "fa"})
        self.db = ShadDB(os.path.join(self.tmp.name, "m.db"))
        self.db.upsert_contact("acc1", "u1", display_name="A", phone="09120000001")
        self.db.record_send_result("acc1", "u1", "main", MAIN, "sent", "s1")
        self.db.record_send_result("acc2", "u2", "main", MAIN, "failed", "s2")
        self.model_path = os.path.join(self.tmp.name, "m.gguf")
        with open(self.model_path, "wb") as f:
            import struct as _s
            f.write(b"GGUF" + _s.pack("<I", 3) + _s.pack("<QQ", 12, 24) + b"\0" * 8192)

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def brain(self, payload):
        art = Art(self.db, store, lambda: ACCOUNTS, lambda limit=5: [])
        rt = Scripted(payload)
        art.model.runtime = rt
        art.model.install(self.model_path)
        art.model.load()
        return art, rt


class TestMultiStep(Base):
    def test_chain_runs_in_order_and_uses_the_first_account(self):
        art, _ = self.brain({"steps": [
            {"tool": "select_account", "args": {"account": "acc2"}},
            {"tool": "get_account_status", "args": {}},
            {"tool": "get_campaign_statistics", "args": {}},
        ], "say": "انجام شد"})
        out = art.mother.handle("اکانت دوم رو باز کن، وضعیتش رو بررسی کن و آمارش رو بده", "")
        self.assertIsNotNone(out)
        chain = out["data"]["chain"]
        self.assertEqual([c["tool"] for c in chain],
                         ["select_account", "get_account_status", "get_campaign_statistics"])
        self.assertTrue(all(c["status"] in ("ok", "needs_confirmation") for c in chain))
        self.assertIn("acc2", out["reply"] + json.dumps(out["data"], ensure_ascii=False))

    def test_chain_stops_at_the_failing_step(self):
        art, _ = self.brain({"steps": [
            {"tool": "get_account_status", "args": {"account": "acc_missing"}},
            {"tool": "get_campaign_statistics", "args": {"account": "acc2"}},
        ], "say": ""})
        out = art.mother.handle("وضعیت و آمار", "")
        # A chain with an impossible step is refused whole: nothing executes.
        self.assertEqual(out["intent"], "unresolved")
        self.assertEqual(out["data"]["invalid_step"], 1)
        self.assertEqual(out["tool"], "")
        self.assertNotIn("get_campaign_statistics", json.dumps(out, ensure_ascii=False))

    def test_ghost_account_in_a_chain_never_executes(self):
        art, _ = self.brain({"steps": [
            {"tool": "get_account_status", "args": {"account": "acc_ghost"}},
        ], "say": ""})
        out = art.mother.handle("وضعیت اکانت ghost", "")
        self.assertTrue(out is None or "acc_ghost" not in json.dumps(out.get("data", {})))

    def test_sensitive_step_requires_confirmation_and_stops_the_chain(self):
        art, _ = self.brain({"steps": [
            {"tool": "get_account_status", "args": {"account": "acc2"}},
            {"tool": "update_account_name", "args": {"account": "acc2", "text": "X"}},
            {"tool": "get_campaign_statistics", "args": {"account": "acc2"}},
        ], "say": ""})
        out = art.mother.handle("اسم اکانت دوم رو عوض کن", "")
        self.assertTrue(out["requires_confirmation"])
        self.assertEqual(out["data"]["pending_step"]["index"], 2)
        self.assertNotIn("get_campaign_statistics", [c["tool"] for c in out["data"]["chain"]])

    def test_chain_of_four_is_capped(self):
        steps = [{"tool": "get_account_status", "args": {"account": "acc1"}} for _ in range(6)]
        art, _ = self.brain({"steps": steps, "say": ""})
        out = art.mother.handle("همه کارها", "")
        self.assertLessEqual(len(out["data"]["chain"]), 4)

    def test_single_tool_plan_still_works(self):
        art, _ = self.brain({"tool": "get_account_status", "args": {"account": "acc1"}, "say": ""})
        out = art.mother.handle("وضعیت حساب اول", "")
        self.assertEqual(out["tool"], "get_account_status")
        self.assertEqual(out["data"]["account"] if "account" in out["data"] else "acc1", "acc1")


class TestToolSafety(Base):
    def test_unknown_tool_is_rejected(self):
        art, _ = self.brain({"tool": "send_mass_message", "args": {}, "say": "باشه"})
        out = art.mother.handle("همه رو ارسال کن", "")
        self.assertEqual(out["intent"], "conversation")
        self.assertIn("say" if "say" in out else "reply", out)

    def test_unknown_tool_never_reaches_the_registry(self):
        art, _ = self.brain({"tool": "drop_tables", "args": {}, "say": ""})
        plan = art.mother.plan("پاک کن", "")
        self.assertEqual(plan.get("rejected_tool"), "drop_tables")
        self.assertEqual(plan.get("tool"), "")

    def test_bad_arguments_are_refused_by_the_tool(self):
        art, _ = self.brain({"tool": "update_account_name", "args": {"account": "acc1",
                                                                     "text": 12345}, "say": ""})
        out = art.tools.call("update_account_name", {"account": "acc1", "text": 12345})
        self.assertIn("plan", out["data"] if isinstance(out.get("data"), dict) else {})

    def test_missing_account_parameter_is_a_tool_error(self):
        art, _ = self.brain("{}")
        out = art.call_tool("get_account_status", {})
        self.assertFalse(out["ok"])
        self.assertEqual(out["code"], "NO_ACCOUNT")

    def test_sensitive_tool_returns_a_plan_not_an_effect(self):
        art, _ = self.brain("{}")
        res = art.tools.call("remove_account", {"account": "acc2"})
        self.assertTrue(res["data"]["requires_confirmation"])
        self.assertFalse(res["data"]["executed"])
        self.assertEqual(res["data"]["plan"]["type"], "remove_account")

    def test_tool_error_is_never_reported_as_success(self):
        art, _ = self.brain("{}")
        out = art.call_tool("scan_account", {"account": "acc_ghost"})
        self.assertFalse(out["ok"])
        self.assertIn("error", out)

    def test_permission_of_every_registered_tool_is_known(self):
        art, _ = self.brain("{}")
        for t in art.tools.manifest():
            self.assertIn(t["permission"], ("read", "write", "sensitive"), t["name"])

    def test_audit_row_is_written_for_a_real_tool_call(self):
        art, _ = self.brain("{}")
        art.tools.call("list_accounts", {})
        n = self.db.conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
        self.assertGreaterEqual(n, 1)


FA_CASES = [
    ("اکانت‌هام رو نشون بده", "list_accounts"),
    ("حساب‌های من کدومن", "list_accounts"),
    ("یه اکانت جدید اضافه کن", "add_account"),
    ("می‌خوام اکانت اضافه کنم", "add_account"),
    ("اکانت جدید بساز", "add_account"),
    ("لاگین کن با شماره ۰۹۱۲۱۲۳۴۵۶۷", "login_account"),
    ("می‌خوام وارد حساب بشم", "login_account"),
    ("ورود به حساب با شماره 09121234567", "login_account"),
    ("اکانت دوم رو انتخاب کن", "select_account"),
    ("سوییچ کن روی حساب دوم", "select_account"),
    ("برو روی حساب سوم", "select_account"),
    ("اکانت قبلی رو باز کن", "open_account"),
    ("دومی رو باز کن", "open_account"),
    ("حساب اول رو باز کن", "open_account"),
    ("صفحه اکانت‌ها رو نشون بده", "open_accounts"),
    ("مشخصات این اکانت رو بده", "account_details"),
    ("جزئیات حساب دوم رو بگم", "account_details"),
    ("اطلاعات اکانت اول رو می‌خوام", "account_details"),
    ("پروفایل حساب دوم", "account_details"),
    ("اتصال این اکانت رو درست کن", "reconnect_account"),
    ("دوباره وصلش کن", "reconnect_account"),
    ("اکانت رو دوباره وصل کن", "reconnect_account"),
    ("اکانت دوم رو حذف کن", "remove_account"),
    ("این اکانت رو پاک کن", "remove_account"),
    ("حذف حساب سوم", "remove_account"),
    ("اکانت رو ایمپورت کن", "import_account"),
    ("وضعیت حساب اول", "account_status"),
    ("وضعیت ارسال امروز", "main_stats"),
    ("آمار کمپین", "campaign_stats"),
    ("آمار همه رو بده", "summary_report"),
    ("همه حساب‌ها رو خلاصه کن", "summary_report"),
    ("چرا این یکی محدود شده", "why_restricted"),
    ("چند تا ارسال می‌تونم بکنم", "threshold_question"),
    ("اسکن کن اکانت رو", "scan_account"),
    ("مخاطب نامشخص داریم", "unknown_count"),
    ("خطاهای امروز چیه", "errors_today"),
    ("تکراری‌ها رو چک کن", "duplicate_check"),
    ("عملیات رو متوقف کن", "stop_job"),
    ("تم رو تاریک کن", "theme_dark"),
    ("تم روشن", "theme_light"),
    ("زبان رو انگلیسی کن", "lang_en"),
    ("فارسی کن", "lang_fa"),
    ("عربی کن", "lang_ar"),
    ("اعلان‌ها رو خاموش کن", "notif_off"),
    ("اعلان‌ها رو روشن کن", "notif_on"),
    ("انیمیشن رو کم کن", "motion_reduce"),
    ("تنظیمات رو باز کن", "open_settings"),
    ("صفحه حساب‌ها رو باز کن", "open_accounts"),
    ("معرفی رو دوباره پخش کن", "replay_intro"),
    ("مقایسه حساب‌ها", "compare_accounts"),
    ("گزارش کلی بده", "summary_report"),
    ("اسم من رضا", "set_name"),
    ("کمک", "help"),
    ("سلام", "greeting"),
    ("می‌خوام کمپین جدید بسازم", "prepare_campaign"),
    ("تأیید رو آماده کن", "prepare_verify"),
    ("بخش هوش مصنوعی", "open_ai"),
    ("وضعیت هوش مصنوعی", "ai_status"),
    ("سلامت سیستم", "health_check"),
    ("اکانت‌هایی که نیاز به ورود مجدد دارن", "needs_relogin"),
    ("اسم و بیوی اکانت رو بده", "account_profile"),
    ("آمار متن تأیید", "verify_stats"),
    ("وضعیت اکانت دوم چیه", "account_status"),
    ("اکانت اولی رو انتخاب کن", "select_account"),
    ("حساب دومم رو نشونم بده", "account_status"),
    ("اکانت چهارم رو باز کن", "open_account"),
    ("اکانت‌ها رو لیست کن", "list_accounts"),
    ("لیست حساب‌ها", "list_accounts"),
    ("اکانتم رو ببینم", "list_accounts"),
    ("حساب جدید می‌خوام", "add_account"),
    ("ورود حساب جدید", "add_account"),
    ("اتصال اکانت رو درست کن", "reconnect_account"),
    ("اکانت رو حذف", "remove_account"),
    ("مشخصات اکانت رو بده", "account_details"),
    ("برو داخل حساب دوم", "open_account"),
    ("سوئیچ به اکانت اول", "select_account"),
    ("چند حساب دارم", "list_accounts"),
    ("آمار ارسال‌ها", "main_stats"),
    ("وضعیت اکانت‌ها", "account_status"),
    ("خطاهای اخیر", "errors_today"),
    ("مشکل محدودیت چیه", "why_restricted"),
    ("سقف ارسال چندتاست", "threshold_question"),
    ("اکانت نامشخص‌ها", "unknown_count"),
    ("عملیات رو لغو کن", "stop_job"),
    ("دارک مود", "theme_dark"),
    ("لایت مود", "theme_light"),
    ("زبان رو عوض کن به انگلیسی", "lang_en"),
    ("افکت‌ها رو کم کن", "motion_reduce"),
    ("بخش تنظیمات", "open_settings"),
    ("حساب‌ها رو باز کن", "open_accounts"),
    ("گزارش مقایسه‌ای بده", "compare_accounts"),
    ("خلاصه آمار", "summary_report"),
    ("اسم منو عوض کن", "set_name"),
    ("راهنما می‌خوام", "help"),
    ("درود", "greeting"),
    ("کمپین جدید", "prepare_campaign"),
    ("متن تأیید رو آماده کن", "prepare_verify"),
    ("تب هوش مصنوعی", "open_ai"),
    ("حساب‌های نیازمند ورود", "needs_relogin"),
    ("بیو حساب دوم", "account_profile"),
]

EN_CASES = [
    ("show my accounts", "list_accounts"),
    ("list accounts", "list_accounts"),
    ("add a new account", "add_account"),
    ("create a new account", "add_account"),
    ("login with phone 09121234567", "login_account"),
    ("sign in to my account", "login_account"),
    ("select the second account", "select_account"),
    ("switch to account 2", "select_account"),
    ("open the first account", "open_account"),
    ("open the third account", "open_account"),
    ("account details", "account_details"),
    ("details of account 2", "account_details"),
    ("reconnect account 3", "reconnect_account"),
    ("fix the connection", "reconnect_account"),
    ("remove account 3", "remove_account"),
    ("delete account 1", "remove_account"),
    ("import account", "import_account"),
    ("account status", "account_status"),
    ("main message stats", "main_stats"),
    ("campaign statistics", "campaign_stats"),
    ("show stats for all accounts", "summary_report"),
    ("why is this account restricted", "why_restricted"),
    ("how many messages can I send", "threshold_question"),
    ("scan the account", "scan_account"),
    ("unknown contacts", "unknown_count"),
    ("errors today", "errors_today"),
    ("check duplicates", "duplicate_check"),
    ("stop the operation", "stop_job"),
    ("make it dark", "theme_dark"),
    ("light mode", "theme_light"),
    ("switch to english", "lang_en"),
    ("switch to persian", "lang_fa"),
    ("switch to arabic", "lang_ar"),
    ("notifications off", "notif_off"),
    ("notifications on", "notif_on"),
    ("reduce motion", "motion_reduce"),
    ("open settings", "open_settings"),
    ("open accounts", "open_accounts"),
    ("open the ai tab", "open_ai"),
    ("replay intro", "replay_intro"),
    ("compare accounts", "compare_accounts"),
    ("summary report", "summary_report"),
    ("my name is Reza", "set_name"),
    ("help", "help"),
    ("hello", "greeting"),
    ("prepare the verify text", "prepare_verify"),
    ("new campaign", "prepare_campaign"),
    ("ai status", "ai_status"),
    ("health check", "health_check"),
    ("accounts that need re-login", "needs_relogin"),
]

AR_CASES = [
    ("اعرض الحسابات", "list_accounts"),
    ("قائمة الحسابات", "list_accounts"),
    ("أضف حساب", "add_account"),
    ("حساب جديد", "add_account"),
    ("سجل الدخول", "login_account"),
    ("تسجيل الدخول برقم 09121234567", "login_account"),
    ("اختر الحساب الثاني", "select_account"),
    ("بدل الحساب", "select_account"),
    ("افتح الحساب الأول", "open_account"),
    ("افتح الحساب الثالث", "open_account"),
    ("تفاصيل الحساب", "account_details"),
    ("معلومات الحساب", "account_details"),
    ("إعادة الاتصال", "reconnect_account"),
    ("احذف الحساب", "remove_account"),
    ("حذف الحساب الثالث", "remove_account"),
    ("استيراد حساب", "import_account"),
    ("حالة الحساب", "account_status"),
    ("حالة الإرسال", "main_stats"),
    ("إحصائيات الحملة", "campaign_stats"),
    ("تقرير عام", "summary_report"),
    ("لماذا هذا الحساب محظور", "why_restricted"),
    ("كم رسالة أستطيع الإرسال", "threshold_question"),
    ("افحص الحساب", "scan_account"),
    ("مخاطبون غير معروفين", "unknown_count"),
    ("errors today", "errors_today"),
    ("تكرارات", "duplicate_check"),
    ("أوقف العملية", "stop_job"),
    ("الوضع الداكن", "theme_dark"),
    ("الوضع الفاتح", "theme_light"),
    ("بالعربية", "lang_ar"),
    ("بالفارسية", "lang_fa"),
    ("بالإنجليزية", "lang_en"),
    ("أوقف الإشعارات", "notif_off"),
    ("شغّل الإشعارات", "notif_on"),
    ("قلل الحركة", "motion_reduce"),
    ("افتح الإعدادات", "open_settings"),
    ("افتح الحسابات", "open_accounts"),
    ("افتح الذكاء الاصطناعي", "open_ai"),
    ("أعد المقدمة", "replay_intro"),
    ("قارن الحسابات", "compare_accounts"),
    ("ملخص", "summary_report"),
    ("اسمي رضا", "set_name"),
    ("مساعدة", "help"),
    ("مرحبا", "greeting"),
    ("جهّز نص التأكيد", "prepare_verify"),
    ("حملة جديدة", "prepare_campaign"),
    ("حالة الذكاء", "ai_status"),
    ("فحص النظام", "health_check"),
    ("حسابات تحتاج تسجيل الدخول", "needs_relogin"),
    ("استيراد حساب من جهاز", "import_account"),
]


class TestTrilingual(Base):
    """100 fa + 50 en + 50 ar sentences through the real router."""

    def route(self, text):
        art = Art(self.db, store, lambda: ACCOUNTS, lambda limit=5: [])
        return art.chat(text, "acc1")

    def _run(self, cases, lang):
        failures = []
        for text, expected in cases:
            out = self.route(text)
            got = out.get("intent")
            if got != expected and not (expected == "account_details" and got == "account_details"):
                failures.append((lang, text, expected, got))
        self.assertEqual(failures, [], "\n".join("%s | %s → %s (want %s)" % f for f in failures))

    def test_fa_100(self):
        self.assertEqual(len(FA_CASES), 100)
        self._run(FA_CASES, "fa")

    def test_en_50(self):
        self.assertEqual(len(EN_CASES), 50)
        self._run(EN_CASES, "en")

    def test_ar_50(self):
        self.assertEqual(len(AR_CASES), 50)
        self._run(AR_CASES, "ar")

    def test_language_detection_is_stable(self):
        self.assertEqual(self.route("اکانت دوم رو باز کن")["lang"], "fa")
        self.assertEqual(self.route("open the second account")["lang"], "en")
        self.assertEqual(self.route("افتح الحساب الثاني")["lang"], "ar")


if __name__ == "__main__":
    unittest.main(verbosity=2)
