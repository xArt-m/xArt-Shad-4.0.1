"""Art AI + segments + anti-duplicate journal self-test (fake darkob, no network)."""
import json, os, sys, tempfile, time, types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "python"))

# ---- fake darkob ----
pkg = types.ModuleType("darkob"); pkg.__version__ = "fake"
mod = types.ModuleType("darkob.TheShad")
SENT = []
class Shad:
    def __init__(self, session=None, **kw):
        self.session = session
    async def start(self, phone_number=None):
        p = os.path.expanduser("~/.darkob/sessions/%s.max" % self.session)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "w").write("x")
    async def get_me(self):
        return {"user": {"user_guid": "u0me", "first_name": "T", "phone": "989120000000"}}
    async def get_contacts(self):
        return {"users": [{"user_guid": "u0%d" % i, "first_name": "C%d" % i,
                           "phone": "98912000%04d" % i, "last_online": 1700000000 + i} for i in range(1, 11)],
                "total": 10}
    async def get_chats(self):
        return [{"user_guid": "u01"}, {"user_guid": "u02"}]
    async def send_message(self, guid, text):
        SENT.append(guid)
    def disconnect(self):
        return None
mod.Shad = Shad; sys.modules["darkob"] = pkg; sys.modules["darkob.TheShad"] = mod

from xart import bridge, store
from xart.util import md5_8, now_s

d = tempfile.mkdtemp()
bridge.init(d + "/home", d + "/data")

def c(m, **a):
    return json.loads(bridge.call(m, json.dumps(a)))

def seed(acc):
    os.makedirs(os.path.join(d, "home", ".darkob", "sessions"), exist_ok=True)
    open(os.path.join(d, "home", ".darkob", "sessions", acc + ".max"), "w").write("x")
    users = []
    for i in range(1, 11):
        users.append({"guid": "u%02d" % i, "first_name": "C%d" % i, "last_name": "", "username": "",
                      "phone": "" if i == 10 else "98912000%04d" % i, "verified": False,
                      "deleted": False, "last_online": 1700000000 + i, "avatar": ""})
    store.jsave("contacts_%s.json" % acc, {"at": now_s(), "users": users})
    store.acc_set(acc, guid="u0me", name="Main", contacts=10, synced_at=now_s())

seed("a1"); seed("a2"); seed("a3")

def chat(text, **ctx):
    r = c("art_chat", text=text, ctx=ctx)
    assert r["ok"], r
    return r["data"]

def wait_job():
    for _ in range(300):
        s = c("job_status")["data"]
        if s["status"] not in ("running", "stopping"):
            return s
        time.sleep(0.2)
    raise AssertionError("job did not finish: %s" % s)

# 1) Persian main-stats read (campaign agent)
r = chat("وضعیت متن اصلی حساب اول رو بده", active_account="a1", lang="fa")
assert r["lang"] == "fa", r
rep = [x for x in r["reports"] if x["task"] == "main_stats"]
assert rep and rep[0]["source_agent"] == "campaign" and rep[0]["result"]["remaining"] == 10, r
assert rep[0]["confidence"] >= 0.8 and rep[0]["request_id"]

# 2) English account status (account agent)
r = chat("check account status", active_account="a1")
rep = [x for x in r["reports"] if x["task"] == "account_status"]
assert rep and rep[0]["source_agent"] == "account" and rep[0]["result"]["has_session"] is True, r

# 3) Memory: learn display name, never a code
r = chat("اسم من سارا است", lang="fa")
m = c("art_memory", op="get")["data"]["memory"]
assert m.get("display_name") == "سارا", m
assert "سارا" in r["text"]

# 4) Build main campaign -> preview only -> confirm -> runs exactly once
r = chat("برای حساب a1 کمپین متن اصلی بساز", lang="fa")
assert r["action"] and r["action"]["type"] == "confirm_plan" and r["action"]["total"] == 10, r
tok = r["action"]["token"]
assert c("art_confirm", token=tok)["ok"]
s = wait_job()
assert s["status"] == "finished" and s["ok"] == 10 and s["op_id"], s
assert len(SENT) == 10
r = chat("آمار متن اصلی", active_account="a1", lang="fa")
rep = [x for x in r["reports"] if x["task"] == "main_stats"][0]
assert rep["result"]["remaining"] == 0 and rep["result"]["already_sent"] == 10, rep

# 5) Verify campaign: only main recipients, only with phone (9), never twice
r = chat("متن تأیید رو برای واجد شرایط آماده کن", active_account="a1", lang="fa")
assert r["action"] and r["action"]["total"] == 9, r
assert c("art_confirm", token=r["action"]["token"])["ok"]
s = wait_job()
assert s["status"] == "finished" and s["ok"] == 9, s
assert "u10" not in SENT[-9:]
p = c("job_prepare", kind="verify", accounts=["a1"])["data"]
assert p["total"] == 0, p  # no duplicate verify possible
assert c("job_prepare", kind="announce", accounts=["a1"])["data"]["total"] == 0

# 6) Journal UNKNOWN: intent without outcome -> excluded + counted, never resent
h = md5_8(store.load_msg())
bridge._journal_append("a2", h, {"phase": "intent", "guid": "u05", "op": "test", "t": int(time.time())})
p = c("job_prepare", kind="announce", accounts=["a2"])["data"]
assert p["total"] == 9 and p["infos"][0]["unknown"] == 1 and p["unknown_total"] == 1, p

# 7) no_pv segment uses cached PV chats honestly
store.jsave("pv_a2.json", {"at": int(time.time()), "guids": ["u01", "u02"]})
p = c("job_prepare", kind="announce", accounts=["a2"], segment="no_pv")["data"]
info = p["infos"][0]
assert info["pv_available"] is True and info["pv_no"] == 7 and p["total"] == 7, p

# 8) Selected limit is honored exactly
p = c("job_prepare", kind="announce", accounts=["a3"], limit=3)["data"]
assert p["total"] == 3, p

# 9) Multi-intent compound request merges both agents
r = chat("وضعیت متن اصلی و تأیید حساب اول رو بررسی کن", active_account="a1", lang="fa")
tasks = {x["task"] for x in r["reports"]}
assert "main_stats" in tasks and "verify_stats" in tasks, r

# 10) Unknown request -> one clarifying question, no fake action
r = chat("xyzzy blorp zzz")
assert r["action"] is None and r["text"], r

# 11) Memory clear
c("art_memory", op="clear")
assert c("art_memory", op="get")["data"]["memory"] == {}

# 12) UNKNOWN listing + manual resolution (sent) via campaigns op
r = c("campaigns", account="a2", op="list_unknown")["data"]
assert any(u["guid"] == "u05" and u["hash"] == h for u in r["unknowns"]), r
c("campaigns", account="a2", op="resolve_unknown", hash=h, guid="u05", outcome="sent", kind="announce")
r = c("campaigns", account="a2", op="list_unknown")["data"]
assert not any(u["guid"] == "u05" for u in r["unknowns"]), r
p = c("job_prepare", kind="announce", accounts=["a2"])["data"]
assert p["infos"][0]["unknown"] == 0 and p["infos"][0]["already"] == 1 and p["total"] == 9, p  # u05 resolved as sent

print("ART SELF-TEST OK")
