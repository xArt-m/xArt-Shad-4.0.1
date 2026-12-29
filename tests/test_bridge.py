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
    async def request(self, method, input, on_request_sent=None):
        assert method == "sendMessage"
        # Exercise the same low-level API used by darkob 1.20, including the
        # stable rnd supplied by the persistent engine.
        assert 100000 <= input["rnd"] <= 999999
        if on_request_sent is not None:
            on_request_sent()
        return {"message_id": "msg-" + input["object_guid"],
                "object_guid": input["object_guid"], "rnd": input["rnd"]}
    async def xart_request_once(self, method, input, on_request_sent=None):
        # The production wrapper uses this explicit single-attempt seam; the
        # fake implements it without importing aiohttp/Crypto or doing I/O.
        return await self.request(method, input, on_request_sent=on_request_sent)
    async def send_message(self, guid, text):
        # Fallback compatibility path; None is not proof of sending.
        return {"message_id": "msg-" + guid, "object_guid": guid}
    async def get_my_sessions(self):
        return {"sessions": [{"device_model": "Fake", "current": True,
                              "session_key": "do-not-return", "auth": "do-not-return"}]}
    async def get_chats(self, show_chat_guids=False):
        return {"chats": [{"conversation_id": "conv-u00", "peer_guid": "u00", "type": "User"}]}
    async def get_user_info(self, user=None):
        return {"user": {"user_guid": user or "u00", "first_name": "C"}}
    async def get_chat_messages(self, chat, **kwargs):
        return {"messages": [], "count": 0}
    async def terminate_session(self, session_key):
        assert session_key == "do-not-return"
        return {"status": "OK"}
    def disconnect(self): return None
mod.Shad = Shad; sys.modules["darkob"] = pkg; sys.modules["darkob.TheShad"] = mod

from xart import bridge
d = tempfile.mkdtemp()
bridge.init(d + "/home", d + "/data")
async def _no_sleep(_seconds):
    return None
bridge._engine.sleep = _no_sleep
def c(m, **a):
    r = json.loads(bridge.call(m, json.dumps(a)))
    return r

# The locked dispatcher must sanitize both sides of its response envelope.
bridge.m_audit_payload = lambda _a: {
    "nested": {"auth": "do-not-return", "token": "do-not-return"},
    "message_id": "m-" + ("z" * 40), "text": "x" * 300,
}
audit_payload = c("audit_payload")
assert audit_payload["ok"] and "auth" not in audit_payload["data"]["nested"]
assert "token" not in audit_payload["data"]["nested"]
assert audit_payload["data"]["message_id"] == "m-" + ("z" * 40)
assert audit_payload["data"]["text"] == "x" * 300

def _audit_error(_a):
    raise RuntimeError("token=audit-secret phone=+989121234567")
bridge.m_audit_error = _audit_error
audit_error = c("audit_error")
assert audit_error["ok"] is False
assert "audit-secret" not in audit_error["error"]
assert "989121234567" not in audit_error["error"]
del bridge.m_audit_payload, bridge.m_audit_error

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
# Consent is an explicit user action, never an assumed value.
assert c("grant_consent", account="a1")["data"]["granted"] == 10
p = c("job_prepare", kind="announce", accounts=["a1"])["data"]
assert p["total"] == 10
assert c("job_start", token=p["token"])["ok"]
for _ in range(200):
    s = c("job_status")["data"]
    if s["status"] not in ("running", "stopping"): break
    time.sleep(.2)
assert s["status"] == "finished" and s["ok"] == 10, s
assert c("job_prepare", kind="announce", accounts=["a1"])["data"]["total"] == 0
# Exercise the remaining native contract methods with safe fake responses.
chats = c("get_chats", account="a1")
assert chats["ok"] and chats["data"]["chats"]
sessions = c("get_sessions", account="a1")["data"]["sessions"]
assert sessions and "session_key" not in sessions[0] and "auth" not in sessions[0]
assert c("smart_review", account="a1", contact_guid="u00", limit=1)["ok"]
assert c("queue", account="a1")["ok"]
assert c("report")["ok"]
operations = c("operations", account="a1")["data"]["items"]
assert operations and operations[0]["attempt_id"] is not None
detail = c("operation_detail", attempt_id=operations[0]["attempt_id"])["data"]
assert "request_sent_at" in detail["attempt"] and "verifications" in detail
campaign = c("campaigns", account="a1")["data"]["campaigns"][0]
# The same campaign can be queued for another account; archive is global and
# must not leave that account's work resumable.
bridge._repo.ensure_account("a2", guid="other-me")
bridge._repo.ensure_contact("a2", {"guid": "a2-u", "first_name": "Other"})
bridge._repo.set_preference("a2", "a2-u", consent=bridge.CONSENT_GRANTED, scope="own_contacts")
a2_prep = bridge._repo.prepare_job(
    "a2", campaign["campaign_key"], campaign["hash"], bridge.KIND_ANNOUNCE,
    bridge.store.load_msg(), campaign["campaign_key"], "preview",
    [{"contact_guid": "a2-u", "eligible": True, "payload": {"text": bridge.store.load_msg()}}])
a2_identity = {"account": "a2", "contact_guid": "a2-u",
               "campaign_hash": campaign["campaign_key"], "kind": bridge.KIND_ANNOUNCE}
archived = c("campaigns", account="a1", op="archive", kind="announce", hash=campaign["hash"])["data"]
assert any(x["hash"] == campaign["hash"] and x["status"] == "archived" for x in archived["campaigns"])
assert bridge._repo.db.get("processing_queue", a2_identity)["status"] == "HOLD"
assert bridge._repo.db.query_one("SELECT status FROM campaign_accounts WHERE account='a2'")["status"] == "archived"
assert c("report")["data"]["ok"] == 10  # archiving never erases delivery evidence
c("campaigns", account="a1", op="unarchive", kind="announce", hash=campaign["hash"])
assert bridge._repo.db.get("campaigns", {"campaign_key": campaign["campaign_key"]})["status"] == "active"
assert bridge._repo.db.get("processing_queue", a2_identity)["status"] == "HOLD"
assert c("set_settings", values={"max_per_run": 0})["ok"]
assert c("send_test", account="a1")["data"]["sent"] is True
assert c("send_verify_test", account="a1")["data"]["sent"] is True
assert c("rate_limit_resolve", account="a1", evidence="offline test evidence")["ok"]
# Attempt ids are identities: a mismatched recipient must not verify another
# operation, while the exact stored attempt remains verifiable offline.
unknown_key = bridge.message_key("unknown audit")
bridge._repo.ensure_contact("a1", {"guid": "audit-u", "first_name": "Audit"})
bridge._repo.set_preference("a1", "audit-u", consent=bridge.CONSENT_GRANTED, scope="own_contacts")
unknown_prep = bridge._repo.prepare_job(
    "a1", unknown_key, "deadbeef", bridge.KIND_ANNOUNCE, "unknown audit", unknown_key, "audit",
    [{"contact_guid": "audit-u", "eligible": True, "payload": {"text": "unknown audit"}}])
unknown_claim = bridge._repo.claim_next("a1", unknown_prep["job_id"], "audit-worker")
bridge._repo.complete_attempt(unknown_claim["attempt_id"], bridge.DeliveryVerdict(bridge.DELIVERY_UNKNOWN))
bridge._repo.finish_job(unknown_prep["job_id"], "STOPPED", "audit fixture")
verification_count = bridge._repo.db.count("delivery_verifications")
bad_identity = c("job_verify", account="a1", contact_guid="wrong", attempt_id=unknown_claim["attempt_id"])
assert bad_identity["ok"] is False
assert bridge._repo.db.count("delivery_verifications") == verification_count
verified = c("job_verify", account="a1", attempt_id=unknown_claim["attempt_id"])
assert verified["ok"] and verified["data"]["state"] == "UNKNOWN"
assert bridge._repo.db.count("delivery_verifications") == verification_count + 1
# A short public hash is not a safe unique campaign identifier.
for key, message_hash in (("collision-a", "message-a"), ("collision-b", "message-b")):
    campaign_id = bridge._repo.ensure_campaign(key, "cafebabe", bridge.KIND_ANNOUNCE, message_hash, key)
    bridge._repo.link_campaign_account(campaign_id, "a1")
try:
    bridge._audience_guids("a1", {"cafebabe"})
    raise AssertionError("ambiguous public hash was accepted")
except RuntimeError:
    pass
collision = c("campaigns", account="a1", op="archive", kind="announce", hash="cafebabe")
assert collision["ok"] is False
assert all(bridge._repo.db.get("campaigns", {"campaign_key": key})["status"] == "active"
           for key in ("collision-a", "collision-b"))
# Exclusion changes after preview are rechecked before job_start can dispatch.
exclude_key = bridge.message_key("exclude audit")
bridge._repo.ensure_contact("a1", {"guid": "exclude-u", "first_name": "Excluded"})
bridge._repo.set_preference("a1", "exclude-u", consent=bridge.CONSENT_GRANTED, scope="own_contacts")
exclude_prep = bridge._repo.prepare_job(
    "a1", exclude_key, "abcdef12", bridge.KIND_ANNOUNCE, "exclude audit", exclude_key, "audit",
    [{"contact_guid": "exclude-u", "eligible": True, "payload": {"text": "exclude audit"}}])
old_exclude = bridge.store.read_text("exclude.txt", "")
bridge.store.append_line("exclude.txt", "exclude-u")
with bridge._prepared_lock:
    bridge._prepared["exclude-token"] = {
        "plans": [{"job_id": exclude_prep["job_id"], "total": 1}],
        "kind": bridge.KIND_ANNOUNCE,
        "fingerprint": bridge._preview_fingerprint(bridge.KIND_ANNOUNCE),
        "expires_at": time.time() + 300,
    }
newly_excluded = c("job_start", token="exclude-token")
assert newly_excluded["ok"] is False
assert bridge._repo.db.get("processing_queue", {
    "account": "a1", "contact_guid": "exclude-u", "campaign_hash": exclude_key,
    "kind": bridge.KIND_ANNOUNCE})["status"] == "HOLD_CONSENT"
# Preview tokens are single-use, expire, and are invalidated by config/text
# changes; none of these invalid tokens may dispatch queued work.
with bridge._prepared_lock:
    bridge._prepared["expired-token"] = {
        "plans": [{"job_id": exclude_prep["job_id"], "total": 1}],
        "kind": bridge.KIND_ANNOUNCE,
        "fingerprint": bridge._preview_fingerprint(bridge.KIND_ANNOUNCE),
        "expires_at": time.time() - 1,
    }
assert c("job_start", token="expired-token")["ok"] is False
with bridge._prepared_lock:
    bridge._prepared["stale-token"] = {
        "plans": [{"job_id": exclude_prep["job_id"], "total": 1}],
        "kind": bridge.KIND_ANNOUNCE, "fingerprint": "0" * 64,
        "expires_at": time.time() + 300,
    }
assert c("job_start", token="stale-token")["ok"] is False
old_message = bridge.store.load_msg()
with bridge._prepared_lock:
    bridge._prepared["changed-message-token"] = {
        "plans": [{"job_id": exclude_prep["job_id"], "total": 1}],
        "kind": bridge.KIND_ANNOUNCE,
        "fingerprint": bridge._preview_fingerprint(bridge.KIND_ANNOUNCE),
        "expires_at": time.time() + 300,
    }
try:
    bridge.store.write_text("message.txt", "changed after preview")
    assert c("job_start", token="changed-message-token")["ok"] is False
finally:
    bridge.store.write_text("message.txt", old_message)
assert c("job_start", token=p["token"])["ok"] is False
bridge.store.write_text("exclude.txt", old_exclude)
assert c("login_begin", account="bad name", phone="1")["ok"] is False
logout = c("logout", account="a1", terminate_remote=True)
assert logout["ok"] and logout["data"]["remote"] is True
assert all(x["account"] != "a1" for x in c("list_accounts")["data"]["accounts"])
print("PYTHON SELF-TEST OK")
