"""CI self-test of the Python layer against a tiny fake darkob (no network, no secrets)."""
import json, os, sys, tempfile, time, types, asyncio

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "python"))

# ---- fake darkob ----
pkg = types.ModuleType("darkob"); pkg.__version__ = "fake"
mod = types.ModuleType("darkob.TheShad")
class Shad:
    def __init__(self, session=None, **kw):
        self.path = os.path.expanduser("~/.darkob/sessions/%s.max" % session)
    async def start(self, phone_number=None):
        if os.path.exists(self.path): return
        assert input("Confirm number (y/n): ") == "y"
        import getpass
        assert getpass.getpass("Account protected: ") == "pw"
        print("code sent")
        code = input("Enter code: ")
        if code != "12345": raise RuntimeError("Code is incorrect")
        os.makedirs(os.path.dirname(self.path), exist_ok=True); open(self.path, "w").write("x")
    async def get_me(self): return {"user": {"user_guid": "u0me", "first_name": "T", "phone": "989120000000"}}
    async def get_contacts(self):
        return {"users": [{"user_guid": "u0%d" % i, "first_name": "C%d" % i, "phone": "98912000%04d" % i,
                           "last_online": 1700000000 + i} for i in range(10)], "total": 10}
    async def get_chats(self):
        return {"chats": [{"chat_type": "private", "peer_user_guid": "u0%d" % i} for i in range(4)]}
    async def send_message(self, guid, text): pass
    def disconnect(self): return None
mod.Shad = Shad; sys.modules["darkob"] = pkg; sys.modules["darkob.TheShad"] = mod

from xart import bridge, store
d = tempfile.mkdtemp()
bridge.init(d + "/home", d + "/data")
def c(m, **a):
    r = json.loads(bridge.call(m, json.dumps(a)))
    return r

assert c("restore_session", account="a1")["ok"] is False
assert c("login_begin", account="a1", phone="09120000000")["ok"]
for _ in range(60):
    st = c("login_state", account="a1")["data"]
    if st["status"] == "need_password": break
    time.sleep(.1)
assert st["status"] == "need_password", st
c("login_submit", account="a1", value="pw")
assert c("login_state", account="a1")["data"]["status"] == "working"
for _ in range(60):
    st = c("login_state", account="a1")["data"]
    if st["status"] == "need_code": break
    time.sleep(.1)
assert st["status"] == "need_code", st
assert not any("y/n" in l.lower() or l.endswith(":") for l in st["info"]), st
c("login_submit", account="a1", value="۱۲۳۴۵")
for _ in range(60):
    st = c("login_state", account="a1")["data"]
    if st["status"] in ("done", "error"): break
    time.sleep(.1)
assert st["status"] == "done", st
assert len(c("get_contacts", account="a1", refresh=True)["data"]["users"]) == 10
chats = c("get_chats", account="a1")["data"]
assert chats["private_chat_count"] == 4 and chats["chat_index_available"]
p = c("job_prepare", kind="announce", accounts=["a1"], audience=["no_chat"])["data"]
assert p["total"] == 6 and p["infos"][0]["existing_chat"] == 4 and p["infos"][0]["no_chat"] == 6
assert c("job_start", token=p["token"])["ok"]
for _ in range(200):
    s = c("job_status")["data"]
    if s["status"] not in ("running", "stopping"): break
    time.sleep(.2)
assert s["status"] == "finished" and s["ok"] == 6, s
# A normal pass selects the four people with a prior DM; cross-account overlaps are planned once.
store.acc_set("a2", name="Second account")
store.jsave("contacts_a2.json", {"at": "now", "users": c("get_contacts", account="a1")["data"]["users"]})
p = c("job_prepare", kind="announce", accounts=["a1", "a2"])["data"]
assert p["total"] == 4 and p["infos"][1]["duplicate_accounts"] == 4
assert c("job_start", token=p["token"])["ok"]
for _ in range(200):
    s = c("job_status")["data"]
    if s["status"] not in ("running", "stopping"): break
    time.sleep(.2)
assert s["status"] == "finished" and s["ok"] == 4, s
assert c("job_prepare", kind="announce", accounts=["a1"])["data"]["total"] == 0
# Recipient history is campaign-wide, not only tied to the account used to send it.
assert c("job_prepare", kind="announce", accounts=["a2"])["data"]["total"] == 0
assert c("login_begin", account="bad name", phone="1")["ok"] is False
print("PYTHON SELF-TEST OK")
