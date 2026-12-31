"""Offline acceptance tests for the durable sending ledger and Art Mother tools.

Run with: PYTHONPATH=python python tests/test_send_ledger.py
No network, real account, password, or Shad session is used.
"""
import json
import os
import sys
import tempfile
import time
import types
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "python"))

ROOT = tempfile.mkdtemp(prefix="xart-ledger-test-")

# ---- tiny fake darkob; all results are explicit and deterministic ----
pkg = types.ModuleType("darkob")
pkg.__version__ = "fake"
mod = types.ModuleType("darkob.TheShad")


class FakeData:
    """Minimal darkob Data/Event-like successful response."""
    def __init__(self, value):
        self.value = value

    def to_clean_dict(self):
        return self.value


class Shad:
    fail_guids = set()
    invalid_guids = set()
    unknown_guids = set()
    restricted_guids = set()
    missing_guids = set()
    data_guids = set()
    calls = []

    def __init__(self, session=None, **kw):
        self.session = session

    async def start(self, phone_number=None):
        return None

    async def get_me(self):
        return {"user": {"user_guid": "me", "first_name": "Test", "phone": "989120000000"}}

    async def get_contacts(self):
        return {
            "users": [
                {
                    "user_guid": "u%03d" % i,
                    "first_name": "Contact %03d" % i,
                    "phone": "9891200%04d" % i,
                    "last_online": i,
                }
                for i in range(100)
            ],
            "total": 100,
        }

    async def send_message(self, guid, text):
        self.calls.append((self.session, guid, text))
        if guid in self.restricted_guids:
            raise RuntimeError("Too Many Requests")
        if guid in self.unknown_guids:
            raise RuntimeError("connection timeout")
        if guid in self.missing_guids:
            return None
        if guid in self.invalid_guids:
            raise ValueError("invalid recipient")
        if guid in self.fail_guids:
            raise ValueError("send failed")
        if guid in self.data_guids:
            return FakeData({"message_id": "sdk-message", "object_guid": guid})
        return {"ok": True, "guid": guid, "hash": "fake-message-hash"}

    def disconnect(self):
        return None


mod.Shad = Shad
sys.modules["darkob"] = pkg
sys.modules["darkob.TheShad"] = mod

from xart import bridge, store  # noqa: E402

bridge.PROFILES["1"] = ("test", 1, (0, 0))
bridge.PROFILES["2"] = ("test", 1, (0, 0))
bridge.init(os.path.join(ROOT, "home"), os.path.join(ROOT, "data"))
os.makedirs(bridge.sessions_dir(), exist_ok=True)
for account in ("a", "b"):
    with open(os.path.join(bridge.sessions_dir(), account + ".max"), "w") as handle:
        handle.write("fake-session")
    store.acc_set(account, guid="me", name=account)


def call(method, **args):
    response = json.loads(bridge.call(method, json.dumps(args, ensure_ascii=False)))
    assert response["ok"], (method, response)
    return response["data"]


def wait_job():
    for _ in range(300):
        state = call("job_status")
        if state["status"] not in ("running", "stopping"):
            return state
        time.sleep(0.02)
    raise AssertionError("job did not finish: %s" % state)


call("set_settings", values={"profile": "1", "order": "old", "fail_streak": 100, "auto_slow": False})
call("get_contacts", account="a", refresh=True)
call("get_contacts", account="b", refresh=True)

# Scenario 1: 60 successful main sends, 40 definite failures.
Shad.fail_guids = {"u%03d" % i for i in range(60, 100)}
plan = call("job_prepare", kind="announce", accounts=["a"])
assert plan["total"] == 100
call("job_start", token=plan["token"])
state = wait_job()
assert (state["ok"], state["fail"], state["processed"]) == (60, 40, 100), state
stats = call("campaign_status", account="a")
assert stats["announce_sent"] == 60
assert stats["announce_remaining"] == 40
assert stats["announce_eligible_remaining"] == 40
next_plan = call("job_prepare", kind="announce", accounts=["a"])
assert next_plan["total"] == 40
next_items = bridge._sender._prepared[next_plan["token"]][0]["items"]
assert all(int(item["guid"][1:]) >= 60 for item in next_items)
assert next_plan["infos"][0]["already"] == 60

# Scenario 2: verification can only contain main-message recipients.
verify = call("job_prepare", kind="verify", accounts=["a"], audience=[], audience_mode="all")
assert verify["total"] == 60, verify["infos"]
verify_items = bridge._sender._prepared[verify["token"]][0]["items"]
assert all(int(item["guid"][1:]) < 60 for item in verify_items)
call("job_start", token=verify["token"])
assert wait_job()["ok"] == 60
stats = call("campaign_status", account="a")
assert stats["verify_sent"] == 60
campaign_id = stats["campaign"]["id"]
for i in range(20):
    result = call(
        "ai_apply_reply",
        account="a",
        campaign_id=campaign_id,
        recipient="u%03d" % i,
        text="بله، تأیید می‌کنم",
        confirmed=True,
    )
    assert result["applied"] is True, result
stats = call("campaign_status", account="a")
assert stats["announce_confirmed"] == 20
assert stats["waiting_confirmation"] == 40
not_announced = call(
    "ai_apply_reply",
    account="a",
    campaign_id=campaign_id,
    recipient="u099",
    text="بله",
    confirmed=True,
)
assert not_announced["applied"] is False

# Scenario 3: a second main run retries only the 40 remaining eligible rows.
Shad.fail_guids = set()
before = len(Shad.calls)
second = call("job_prepare", kind="announce", accounts=["a"])
assert second["total"] == 40
call("job_start", token=second["token"])
assert wait_job()["ok"] == 40
assert len(Shad.calls) - before == 40
assert call("job_prepare", kind="announce", accounts=["a"])["total"] == 0

# Scenario 4: an ambiguous network result is Unknown and is not blindly retried.
Shad.unknown_guids = {"u001"}
unknown_plan = call("job_prepare", kind="announce", accounts=["b"], limit=1)
call("job_start", token=unknown_plan["token"])
unknown_state = wait_job()
assert unknown_state["unknown"] == 1, unknown_state
unknown_stats = call("campaign_status", account="b")
assert unknown_stats["announce_counts"]["Unknown"] == 1
remaining_unknown = call("job_prepare", kind="announce", accounts=["b"])
assert remaining_unknown["total"] == 99
assert all(item["guid"] != "u001" for item in bridge._sender._prepared[remaining_unknown["token"]][0]["items"])
Shad.unknown_guids = set()

# A missing/empty API acknowledgement is Unknown, while a darkob Data-like
# success is accepted.  This guards both false Sent and real-SDK compatibility.
store.acc_set("c", guid="me", name="c")
with open(os.path.join(bridge.sessions_dir(), "c.max"), "w", encoding="utf-8") as handle:
    handle.write("fake-session")
call("get_contacts", account="c", refresh=True)
missing_plan = call("job_prepare", kind="announce", accounts=["c"], limit=1)
missing_guid = bridge._sender._prepared[missing_plan["token"]][0]["items"][0]["guid"]
Shad.missing_guids = {missing_guid}
call("job_start", token=missing_plan["token"])
missing_state = wait_job()
assert missing_state["unknown"] == 1, missing_state
missing_stats = call("campaign_status", account="c")
assert missing_stats["announce_counts"]["Unknown"] == 1
next_missing = call("job_prepare", kind="announce", accounts=["c"])
assert next_missing["total"] == 99
assert all(item["guid"] != missing_guid for item in bridge._sender._prepared[next_missing["token"]][0]["items"])
Shad.missing_guids = set()
data_plan = call("job_prepare", kind="announce", accounts=["c"], limit=1)
data_guid = bridge._sender._prepared[data_plan["token"]][0]["items"][0]["guid"]
Shad.data_guids = {data_guid}
call("job_start", token=data_plan["token"])
assert wait_job()["ok"] == 1
assert call("campaign_status", account="c")["announce_sent"] == 1
Shad.data_guids = set()

# Explicit platform restriction stops the job; a definite bad identifier is
# Unreachable.  Neither status is silently converted into Sent or retried.
restricted_plan = call("job_prepare", kind="announce", accounts=["c"], limit=1)
restricted_guid = bridge._sender._prepared[restricted_plan["token"]][0]["items"][0]["guid"]
Shad.restricted_guids = {restricted_guid}
call("job_start", token=restricted_plan["token"])
assert wait_job()["status"] == "stopped"
assert call("campaign_status", account="c")["announce_counts"]["Restricted"] == 1
Shad.restricted_guids = set()
invalid_plan = call("job_prepare", kind="announce", accounts=["c"], limit=1)
invalid_guid = bridge._sender._prepared[invalid_plan["token"]][0]["items"][0]["guid"]
Shad.invalid_guids = {invalid_guid}
call("job_start", token=invalid_plan["token"])
assert wait_job()["fail"] == 1
invalid_stats = call("campaign_status", account="c")
assert invalid_stats["announce_counts"]["Unreachable"] == 1
Shad.invalid_guids = set()
final_plan = call("job_prepare", kind="announce", accounts=["c"])
final_guids = {item["guid"] for item in bridge._sender._prepared[final_plan["token"]][0]["items"]}
assert not final_guids.intersection({missing_guid, data_guid, restricted_guid, invalid_guid})

# A process death while Sending is recovered as Unknown, never guessed Sent.
campaign_b = bridge._ledger.ensure_campaign("b", "announce", store.load_msg(), bridge.md5_8(store.load_msg()))
row = bridge._ledger.ensure_recipient(campaign_b, "u002")
claim = bridge._ledger.begin_attempt(campaign_b, "u002")
assert claim["allowed"]
bridge._ledger.recover_interrupted()
assert bridge._ledger.get_delivery(row["idempotency_key"])["status"] == "Unknown"
assert not bridge._ledger.begin_attempt(campaign_b, "u002")["allowed"]

# Scenario 5: a different text has a different identity and cannot inherit Sent.
old_message = store.load_msg()
call("save_message", text="متن کاملاً جدید برای آزمون")
new_plan = call("job_prepare", kind="announce", accounts=["b"])
assert new_plan["total"] == 100
assert new_plan["infos"][0]["campaign_id"] != campaign_b["id"]
call("save_message", text=old_message)

# Art Mother: casual chat does not call tools; real account tools do.
casual = call("ai_chat", message="خوبی؟")
assert casual["tools"] == []
accounts = call("ai_command", command="accounts.list")
assert "a" in accounts["reply"] and "b" in accounts["reply"]
sensitive = call("ai_chat", message="password=do-not-store-this")
assert sensitive["stored"] is False
assert "do-not-store-this" not in open(store.p("ai_conversations.json"), encoding="utf-8").read()

# Selected files are validated; GGUF is never falsely reported as loaded.
txt = os.path.join(ROOT, "note.txt")
with open(txt, "w", encoding="utf-8") as handle:
    handle.write("real selected text")
registered = call("file_register", path=txt, kind="txt", user_selected=True)
assert registered["status"] == "indexed"
gguf = os.path.join(ROOT, "model.gguf")
with open(gguf, "wb") as handle:
    handle.write(b"GGUF" + b"\0" * 2048)
model = call("file_register", path=gguf, kind="gguf", user_selected=True)
assert model["status"] == "validated_not_loaded"
assert call("ai_status")["model_loaded"] is False

# Legacy sent files are imported losslessly, even when their old text is gone.
store.acc_set("old", guid="old-me")
with open(store.p("sent_old_deadbeef.txt"), "w", encoding="utf-8") as handle:
    handle.write("old-guid\n")
bridge._sender.migrate_legacy()
legacy_campaigns = bridge._ledger.list_campaigns("old", "announce")
assert any(c["legacy_hash"] == "deadbeef" for c in legacy_campaigns)
legacy_campaign = next(c for c in legacy_campaigns if c["legacy_hash"] == "deadbeef")
assert bridge._ledger.delivery_for(legacy_campaign, "old-guid")["status"] == "Sent"

# Boundary cases: eligibility skips, legacy reconciliation, late attempts, and
# the two different kinds of confirmation must not leak into one another.
boundary = "boundary"
store.acc_set(boundary, guid="me", name="boundary")
ledger = bridge._ledger
skip_campaign = ledger.ensure_campaign(boundary, "verify", "boundary verify {phone}")
skip_parent = ledger.ensure_campaign(boundary, "announce", "boundary primary")
ledger.mark_skipped(skip_campaign, "skip-guid", "announce_not_received",
                    operation="verify", parent_campaign_id=skip_parent["id"])
assert ledger.delivery_for(skip_campaign, "skip-guid", "verify")["status"] == "Skipped"
# A metadata refresh alone is not permission to send; a fresh eligible plan is.
assert ledger.ensure_recipient(skip_campaign, "skip-guid", operation="verify",
                               parent_campaign_id=skip_parent["id"])["status"] == "Skipped"
assert ledger.ensure_recipient(skip_campaign, "skip-guid", operation="verify",
                               parent_campaign_id=skip_parent["id"],
                               reopen_skipped=True)["status"] == "Pending"
unknown_row = ledger.ensure_recipient(skip_parent, "unknown-guid")
unknown_claim = ledger.begin_attempt(skip_parent, "unknown-guid")
assert unknown_claim["allowed"]
ledger.finish_attempt(unknown_claim["key"], "Unknown", attempt_no=unknown_claim["attempt_no"])
assert ledger.ensure_recipient(skip_parent, "unknown-guid", reopen_skipped=True)["status"] == "Unknown"

# The planner itself must reopen only contacts which are eligible in this fresh
# preview (here: the main announcement is now present and the phone exists).
planner_users = [
    {"user_guid": "plan-a", "first_name": "A", "phone": "989120000001", "last_online": 2, "deleted": False},
    {"user_guid": "plan-b", "first_name": "B", "phone": "989120000002", "last_online": 1, "deleted": False},
]
store.jsave("contacts_%s.json" % boundary, {"users": planner_users})
first_verify_plan = bridge._sender._build_plan_for(boundary, "verify", 0, set(), planner_users)
assert first_verify_plan["items"] == []
planner_parent = ledger.ensure_campaign(boundary, "announce", store.load_msg(), bridge.md5_8(store.load_msg()))
ledger.ensure_recipient(planner_parent, "plan-a")
planner_claim = ledger.begin_attempt(planner_parent, "plan-a")
assert planner_claim["allowed"]
ledger.finish_attempt(planner_claim["key"], "Sent", attempt_no=planner_claim["attempt_no"])
second_verify_plan = bridge._sender._build_plan_for(boundary, "verify", 0, set(), planner_users)
assert [item["guid"] for item in second_verify_plan["items"]] == ["plan-a"]

# Exercise the real legacy-file migration path.  Positive old evidence resolves
# Skipped/Unknown, but does not erase a definite Restricted result.
legacy_hash = "deadc0de"
legacy_campaign = ledger.ensure_legacy_campaign(boundary, "announce", legacy_hash)
ledger.mark_skipped(legacy_campaign, "legacy-skip", "audience_excluded")
legacy_unknown = ledger.ensure_recipient(legacy_campaign, "legacy-unknown")
legacy_unknown_claim = ledger.begin_attempt(legacy_campaign, "legacy-unknown")
assert legacy_unknown_claim["allowed"]
ledger.finish_attempt(legacy_unknown_claim["key"], "Unknown",
                      attempt_no=legacy_unknown_claim["attempt_no"])
legacy_restricted = ledger.ensure_recipient(legacy_campaign, "legacy-restricted")
legacy_restricted_claim = ledger.begin_attempt(legacy_campaign, "legacy-restricted")
assert legacy_restricted_claim["allowed"]
ledger.finish_attempt(legacy_restricted_claim["key"], "Restricted",
                      attempt_no=legacy_restricted_claim["attempt_no"])
with open(store.p("sent_%s_%s.txt" % (boundary, legacy_hash)), "w", encoding="utf-8") as handle:
    handle.write("legacy-skip\nlegacy-unknown\nlegacy-restricted\n")
bridge._sender.migrate_legacy()
assert ledger.delivery_for(legacy_campaign, "legacy-skip")["status"] == "Sent"
assert ledger.delivery_for(legacy_campaign, "legacy-unknown")["status"] == "Sent"
assert ledger.delivery_for(legacy_campaign, "legacy-restricted")["status"] == "Restricted"

# A late result is written to its own attempt, never to the newer attempt's row.
late_campaign = ledger.ensure_campaign(boundary, "announce", "late primary")
ledger.ensure_recipient(late_campaign, "late-guid")
first = ledger.begin_attempt(late_campaign, "late-guid")
assert first["allowed"]
ledger.finish_attempt(first["key"], "Failed", attempt_no=first["attempt_no"])
second = ledger.begin_attempt(late_campaign, "late-guid")
assert second["allowed"]
ledger.finish_attempt(first["key"], "Sent", attempt_no=first["attempt_no"])
late_row = ledger.get_delivery(first["key"])
assert late_row["status"] == "Sending"
late_attempts = ledger.attempts(first["key"])
assert [(a["attempt_no"], a["status"]) for a in late_attempts] == [(1, "Sent"), (2, "Sending")]
ledger.finish_attempt(second["key"], "Sent", attempt_no=second["attempt_no"])
assert ledger.get_delivery(first["key"])["status"] == "Sent"

# Recovery is conservative: even a late API acknowledgement is audited without
# silently turning an Unknown delivery into a confirmed/sent state.
recover_campaign = ledger.ensure_campaign(boundary, "announce", "recover primary")
ledger.ensure_recipient(recover_campaign, "recover-guid")
recovered = ledger.begin_attempt(recover_campaign, "recover-guid")
assert recovered["allowed"]
ledger.recover_interrupted()
ledger.finish_attempt(recovered["key"], "Sent", attempt_no=recovered["attempt_no"])
assert ledger.get_delivery(recovered["key"])["status"] == "Unknown"
assert ledger.attempts(recovered["key"])[0]["status"] == "Sent"

# Confirming the second message closes only the verify delivery.  Confirming the
# primary message later has its own independent confirmation record.
confirm_parent = ledger.ensure_campaign(boundary, "announce", "confirm primary")
confirm_verify = ledger.ensure_campaign(boundary, "verify", "confirm verify {phone}")
for campaign, recipient, operation, parent in (
    (confirm_parent, "confirm-guid", "announce", None),
    (confirm_verify, "confirm-guid", "verify", confirm_parent["id"]),
):
    ledger.ensure_recipient(campaign, recipient, operation=operation, parent_campaign_id=parent)
    claim = ledger.begin_attempt(campaign, recipient, operation=operation, parent_campaign_id=parent)
    assert claim["allowed"]
    ledger.finish_attempt(claim["key"], "Sent", attempt_no=claim["attempt_no"])
verify_confirmation = call(
    "ai_apply_reply", account=boundary, campaign_id=confirm_parent["id"],
    recipient="confirm-guid", text="بله، تأیید می‌کنم", confirmed=True,
    operation="verify", verify_campaign_id=confirm_verify["id"],
)
assert verify_confirmation["applied"] is True, verify_confirmation
assert ledger.delivery_for(confirm_parent, "confirm-guid")["status"] == "Sent"
assert ledger.delivery_for(confirm_verify, "confirm-guid", "verify")["status"] == "Confirmed"
confirm_stats = bridge._sender.campaign_status(
    boundary, campaign_id=confirm_parent["id"],
    users=[{"user_guid": "confirm-guid", "first_name": "Boundary"}],
)
assert confirm_stats["announce_confirmed"] == 0
assert confirm_stats["verify_confirmed"] == 1
assert confirm_stats["waiting_confirmation"] == 1
primary_confirmation = call(
    "ai_apply_reply", account=boundary, campaign_id=confirm_parent["id"],
    recipient="confirm-guid", text="بله، تأیید می‌کنم", confirmed=True,
    operation="announce",
)
assert primary_confirmation["applied"] is True, primary_confirmation
assert ledger.delivery_for(confirm_parent, "confirm-guid")["status"] == "Confirmed"
assert ledger.delivery_for(confirm_verify, "confirm-guid", "verify")["status"] == "Confirmed"
confirm_stats = bridge._sender.campaign_status(
    boundary, campaign_id=confirm_parent["id"],
    users=[{"user_guid": "confirm-guid", "first_name": "Boundary"}],
)
assert confirm_stats["announce_confirmed"] == 1
assert confirm_stats["verify_confirmed"] == 1
assert confirm_stats["waiting_confirmation"] == 0

# Backup contains a consistent DB and restores both JSON and ledger state.
backup = os.path.join(ROOT, "backup.zip")
created = call("backup_create", dest=backup)
assert created["database"] is True
with zipfile.ZipFile(backup) as archive:
    assert "xart_ledger.sqlite3" in archive.namelist()
call("save_message", text="temporary change")
restored = call("backup_restore", src=backup)
assert restored["database_restored"] is True
assert store.load_msg() == old_message

print("SEND LEDGER + ART MOTHER ACCEPTANCE TESTS OK")
