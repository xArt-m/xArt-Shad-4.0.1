"""
xArt Shad bridge: the only module Kotlin/Flutter talks to.
Entry point:  call(method: str, args_json: str) -> str (JSON)
Every result is  {"ok": true, "data": ...}  or  {"ok": false, "error": "...", "code": "..."}.
No secret (code / password / auth / private key) is stored in logs or returned.
"""
import asyncio, builtins, json, os, queue, random, sys, threading, time, traceback, zipfile, glob

from . import store, VERSION
from .ai import ArtMother
from .ledger import Ledger
from .sending import SendingService, JobState, SendResultError
from .util import *

PLATFORM = "shad_android"
API_VERSION = 6
DCS_URL = "https://shgetdcmess.iranlms.ir/"

_state = {"home": None, "data": None, "ready": False}
LOOP = None
_clients = {}          # acc -> client
_locks = {}            # acc -> asyncio.Lock (created in LOOP)
_logins = {}           # acc -> LoginSession
_job = None            # kept for compatibility; SendingService owns durable jobs
_ledger = None
_sender = None
_ai = None
_init_lock = threading.Lock()


# ------------------------------------------------------------------ init
def init(home_dir, data_dir):
    with _init_lock:
        if _state["ready"]:
            return
        os.makedirs(home_dir, exist_ok=True)
        os.environ["HOME"] = home_dir
        os.environ["USERPROFILE"] = home_dir
        _state.update(home=home_dir, data=data_dir)
        store.init(data_dir)
        global _ledger, _sender, _ai
        _ledger = Ledger(data_dir)
        _install_io_hooks()
        _start_loop()
        _sender = SendingService(
            _ledger,
            client_factory=_get_client,
            lock_factory=_lock,
            schedule=lambda coro: asyncio.run_coroutine_threadsafe(coro, LOOP),
            record=_record,
            history=store.history_add,
        )
        _sender.initialise()
        _ai = ArtMother(sys.modules[__name__], _ledger)
        _state["ready"] = True


def _start_loop():
    global LOOP
    ready = threading.Event()

    def runner():
        global LOOP
        LOOP = asyncio.new_event_loop()
        asyncio.set_event_loop(LOOP)
        ready.set()
        LOOP.run_forever()

    threading.Thread(target=runner, name="xart-loop", daemon=True).start()
    ready.wait(5)


def sessions_dir():
    return os.path.join(_state["home"], ".darkob", "sessions")


def run_async(coro, timeout=180):
    fut = asyncio.run_coroutine_threadsafe(coro, LOOP)
    return fut.result(timeout)


# ------------------------------------------------------------------ io hooks (login thread only)
_tls = threading.local()
_real_input = builtins.input


class _Tee:
    def __init__(self, real):
        self.real = real

    def write(self, s):
        sess = getattr(_tls, "login", None)
        if sess is not None:
            sess.feed(s)
            return len(s)
        try:
            return self.real.write(s)
        except Exception:
            return len(s)

    def flush(self):
        try:
            self.real.flush()
        except Exception:
            pass

    def __getattr__(self, k):
        return getattr(self.real, k)


def _current_login():
    """The login owning this thread; falls back to the one running login (darkob may read input from a helper thread)."""
    sess = getattr(_tls, "login", None)
    if sess is not None:
        return sess
    for x in list(_logins.values()):
        if x.status in ("starting", "need_code", "need_password", "need_input", "working"):
            return x
    return None


def _xart_input(prompt=""):
    sess = _current_login()
    if sess is None:
        # Never block the app on a hidden console prompt.
        raise EOFError("interactive input is not available")
    return sess.ask(str(prompt))


def _xart_getpass(prompt="Password: ", stream=None):
    sess = _current_login()
    if sess is None:
        raise EOFError("interactive input is not available")
    return sess.ask(str(prompt), forced="password")


def _install_io_hooks():
    import getpass
    getpass.getpass = _xart_getpass
    getpass.unix_getpass = _xart_getpass
    builtins.input = _xart_input
    sys.stdout = _Tee(sys.stdout)
    sys.stderr = _Tee(sys.stderr)


# ------------------------------------------------------------------ client helpers
def _new_client(acc):
    import darkob
    if not callable(getattr(darkob, "show_welcome_message", None)):
        def _xart_safe_show_welcome_message(show_welcome=True):
            return None
        darkob.show_welcome_message = _xart_safe_show_welcome_message

    from darkob.TheShad import Shad
    return Shad(session=acc, platform=PLATFORM, api_version=API_VERSION,
                timeout=30, max_retries=5, show_welcome=False)


def _has_session(acc):
    return os.path.exists(os.path.join(sessions_dir(), acc + ".max"))


def _check_acc(acc):
    import re
    if not isinstance(acc, str) or not re.fullmatch(r"[A-Za-z0-9_\-]{1,32}", acc):
        raise ValueError("نام حساب فقط می‌تواند شامل حرف انگلیسی، عدد، _ و - باشد (حداکثر ۳۲ حرف).")
    return acc


async def _close(client):
    try:
        r = client.disconnect()
        if asyncio.iscoroutine(r):
            await r
    except Exception:
        pass


async def _get_client(acc):
    _check_acc(acc)
    c = _clients.get(acc)
    if c is not None:
        return c
    if not _has_session(acc):
        raise RuntimeError("NO_SESSION")
    client = _new_client(acc)
    await client.start()          # existing session -> no prompts
    _clients[acc] = client
    return client


async def _drop_client(acc):
    c = _clients.pop(acc, None)
    if c is not None:
        await _close(c)


def _lock(acc):
    if acc not in _locks:
        _locks[acc] = asyncio.Lock()
    return _locks[acc]


async def _me(client):
    me = await client.get_me()
    u = g(me, "user", {})
    return {
        "guid": g(u, "user_guid", ""),
        "first_name": g(u, "first_name", ""),
        "last_name": g(u, "last_name", ""),
        "username": g(u, "username", ""),
        "phone": fmt_phone(g(u, "phone", "")),
        "bio": g(u, "bio", ""),
    }


def _mask_phone(p):
    return ("****" + p[-4:]) if p and len(p) >= 4 else ""


def _slim_user(u):
    av = g(u, "avatar_thumbnail", None)
    avatar = av if isinstance(av, str) and 0 < len(av) < 8000 else ""
    return {
        "guid": g(u, "user_guid", ""),
        "first_name": str(g(u, "first_name", "") or ""),
        "last_name": str(g(u, "last_name", "") or ""),
        "username": str(g(u, "username", "") or ""),
        "phone": fmt_phone(g(u, "phone", "")),
        "verified": bool(g(u, "is_verified", False)),
        "deleted": bool(g(u, "is_deleted", False)),
        "last_online": last_ts(u),
        "avatar": avatar,
    }


# ------------------------------------------------------------------ login (thread + own loop)
class LoginSession:
    """Runs darkob's interactive start() in its own thread; prompts are routed to the UI."""

    def __init__(self, acc, phone):
        self.acc, self.phone = acc, normalize_phone(phone)
        self.status = "starting"     # starting|need_code|need_password|working|done|error
        self.prompt = ""
        self.kind = ""
        self.info = []
        self.error = ""
        self.profile = None
        self.started = time.time()
        self.code_requested_at = None
        self._q = queue.Queue()
        self._prompt_tail = ''
        self._cancel = False
        self._lock = threading.Lock()

    # called from the login thread
    def feed(self, s):
        import re
        raw = str(s)
        clean = re.sub(r"\\x1b\\[[0-?]*[ -/]*[@-~]", "", raw)
        self._prompt_tail = (self._prompt_tail + clean)[-1000:]
        for line in clean.splitlines():
            line = redact(line.strip(), 200)
            low = line.lower()
            if not line or "y/n" in low or line.endswith(":") or line.endswith("?"):
                continue
            if len(self.info) < 8 and line not in self.info:
                self.info.append(line)

    @staticmethod
    def classify(prompt, forced=None):
        low = prompt.lower()
        if forced:
            return forced
        if any(k in low for k in ("y/n", "(y", "[y", "yes/no", "yes or no", "correct?", "confirm")):
            return "yesno"
        if any(k in low for k in ("pass", "رمز", "2fa", "two-step", "two step", "twostep", "دومرحله", "دو مرحله", "pin")):
            return "password"
        if any(k in low for k in ("code", "کد", "otp", "sms")):
            return "code"
        return "other"

    def ask(self, prompt, forced=None):
        if self._cancel:
            raise EOFError("cancelled")

        actual_prompt = str(prompt or "").strip()
        if not actual_prompt:
            actual_prompt = self._prompt_tail.strip()
        self._prompt_tail = ""

        kind = self.classify(actual_prompt, forced)
        if kind == "yesno":
            return "y"

        with self._lock:
            self.prompt = redact(actual_prompt, 160)
            self.kind = kind
            self.status = {
                "password": "need_password",
                "code": "need_code"
            }.get(kind, "need_input")
            if kind == "code" and self.code_requested_at is None:
                self.code_requested_at = time.time()

        try:
            val = self._q.get(timeout=300)
        except queue.Empty:
            raise TimeoutError("login input timeout")

        if val is None or self._cancel:
            raise EOFError("cancelled")

        with self._lock:
            self.status = "working"

        return norm_digits(val) if kind == "code" else val

    def submit(self, value):
        with self._lock:
            if self.status not in ("need_code", "need_password", "need_input"):
                raise RuntimeError("اکنون ورودی انتظار نمی‌رود.")
            self.status = "working"          # immediately, so the UI never sees the stale prompt
        self._q.put(str(value))

    def cancel(self):
        self._cancel = True
        self._q.put(None)

    def snapshot(self):
        with self._lock:
            return {"status": self.status, "prompt": self.prompt, "kind": self.kind, "info": list(self.info),
                    "error": self.error, "profile": self.profile,
                    "code_requested_at": self.code_requested_at}

    def run(self):
        _tls.login = self
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(self._flow())
        except BaseException as e:      # noqa
            if not self._cancel:
                self.error = friendly_error(e)
                self.status = "error"
            else:
                self.status = "error"
                self.error = "ورود لغو شد."
        finally:
            _tls.login = None
            try:
                loop.close()
            except Exception:
                pass

    async def _flow(self):
        client = _new_client(self.acc)
        try:
            self.status = "starting"
            await client.start(phone_number=self.phone)
            self.status = "working"
            prof = await _me(client)
            store.acc_set(self.acc, guid=prof["guid"], name=(prof["first_name"] + " " + prof["last_name"]).strip(),
                          username=prof["username"], phone_mask=_mask_phone(prof["phone"]),
                          added=store.jload("accounts.json", {}).get(self.acc, {}).get("added", now_s()))
            store.history_add("login acc=%s ok" % self.acc)
            self.profile = {k: prof[k] for k in ("first_name", "last_name", "username")}
            self.status = "done"
        finally:
            await _close(client)


def m_login_begin(a):
    acc = _check_acc(a["account"])
    if not valid_phone(a["phone"]):
        raise ValueError("شماره موبایل نامعتبر است (مثل 989123456789 یا 09123456789).")
    old = _logins.get(acc)
    if old and old.status in ("starting", "need_code", "need_password", "working"):
        old.cancel()
        time.sleep(0.3)
    sess = LoginSession(acc, a["phone"])
    _logins[acc] = sess
    threading.Thread(target=sess.run, name="xart-login-" + acc, daemon=True).start()
    return {"started": True}


def m_login_state(a):
    s = _logins.get(a["account"])
    if not s:
        return {"status": "idle"}
    return s.snapshot()


def m_login_submit(a):
    s = _logins.get(a["account"])
    if not s:
        raise RuntimeError("ورودی فعال وجود ندارد.")
    s.submit(a["value"])
    return {"submitted": True}


def m_login_cancel(a):
    s = _logins.pop(a["account"], None)
    if s:
        s.cancel()
    return {}


# ------------------------------------------------------------------ accounts
def m_list_accounts(a):
    reg = store.acc_registry()
    names = set()
    d = sessions_dir()
    if os.path.isdir(d):
        names |= {f[:-4] for f in os.listdir(d) if f.endswith(".max")}
    out = []
    for n in sorted(names):
        r = reg.get(n, {})
        out.append({"account": n, "name": r.get("name", ""), "username": r.get("username", ""),
                    "phone_mask": r.get("phone_mask", ""), "guid": r.get("guid", ""),
                    "connected": n in _clients, "campaigns": len(store.sent_files(n)),
                    "contacts": r.get("contacts", 0), "synced_at": r.get("synced_at", "")})
    return {"accounts": out, "last": store.get_state("last_account", "")}


async def _restore(acc):
    async with _lock(acc):
        client = await _get_client(acc)
        prof = await _me(client)
        store.acc_set(acc, guid=prof["guid"], name=(prof["first_name"] + " " + prof["last_name"]).strip(),
                      username=prof["username"], phone_mask=_mask_phone(prof["phone"]))
        store.set_state("last_account", acc)
        return prof


def m_restore_session(a):
    acc = _check_acc(a["account"])
    try:
        prof = run_async(_restore(acc), 90)
    except RuntimeError as e:
        if str(e) == "NO_SESSION":
            raise RuntimeError("برای این حساب نشست ذخیره‌شده‌ای وجود ندارد؛ دوباره وارد شوید.")
        raise
    prof = dict(prof); prof["phone"] = _mask_phone(prof["phone"])
    return prof


def m_set_active(a):
    store.set_state("last_account", _check_acc(a["account"]))
    return {}


def m_rename_account(a):
    """Rename only the local alias; never claim a remote Shad profile change."""
    acc = _check_acc(a["account"])
    name = str(a.get("name", "")).strip()
    if not name or len(name) > 80:
        raise ValueError("نام محلی باید بین ۱ تا ۸۰ نویسه باشد.")
    if acc not in store.acc_registry():
        raise ValueError("حساب پیدا نشد.")
    store.acc_set(acc, name=name)
    store.history_add("rename_local acc=%s" % acc)
    return {"account": acc, "name": name, "remote_profile_changed": False}


def m_get_profile(a):
    return m_restore_session(a)


def m_logout(a):
    acc = _check_acc(a["account"])

    async def go():
        remote = None
        if a.get("terminate_remote") and _has_session(acc):
            try:
                c = await _get_client(acc)
                r = c.terminate_session()
                if asyncio.iscoroutine(r):
                    await r
                remote = True
            except Exception as e:
                remote = False
        await _drop_client(acc)
        return remote

    remote = run_async(go(), 60)
    n = 0
    for ext in (".max", ".session"):
        pth = os.path.join(sessions_dir(), acc + ext)
        if os.path.exists(pth):
            os.remove(pth); n += 1
    for _, f in store.sent_files(acc) + store.ver_files(acc):
        try: os.remove(store.p(f))
        except OSError: pass
    store.acc_del(acc)
    for f in glob.glob(store.p("contacts_%s.json" % acc)):
        try: os.remove(f)
        except OSError: pass
    store.history_add("logout acc=%s removed=%d remote=%s" % (acc, n, remote))
    return {"removed": n, "remote": remote}


def m_get_sessions(a):
    acc = _check_acc(a["account"])

    async def go():
        async with _lock(acc):
            c = await _get_client(acc)
            return to_plain(await c.get_my_sessions())

    return {"sessions": run_async(go(), 60)}


def m_get_chats(a):
    acc = _check_acc(a["account"])

    async def go():
        async with _lock(acc):
            c = await _get_client(acc)
            return to_plain(await c.get_chats())

    return {"chats": run_async(go(), 120)}


# ------------------------------------------------------------------ contacts
async def _fetch_users(acc, my_guid_hint=None):
    client = await _get_client(acc)
    if not my_guid_hint:
        my_guid_hint = (await _me(client))["guid"]
    res = await client.get_contacts()
    users = []
    for u in g(res, "users", []):
        guid = g(u, "user_guid")
        if not guid or guid == my_guid_hint:
            continue
        users.append(u)
    users.sort(key=last_ts, reverse=True)
    return users, my_guid_hint, g(res, "total", len(users))


def _cache_contacts(acc, slim):
    store.jsave("contacts_%s.json" % acc, {"at": now_s(), "ts": int(time.time()), "users": slim})
    store.acc_set(acc, contacts=len([u for u in slim if not u["deleted"]]), synced_at=now_s())


def _stats(users):
    today = int(time.time()) // 86400 * 86400
    act = [u for u in users if not u["deleted"]]
    return {"total": len(act),
            "today": sum(1 for u in act if u["last_online"] >= today),
            "d30": sum(1 for u in act if today - 30 * 86400 <= u["last_online"] < today),
            "old": sum(1 for u in act if 0 < u["last_online"] < today - 30 * 86400),
            "unknown": sum(1 for u in act if u["last_online"] == 0),
            "no_phone": sum(1 for u in act if not u["phone"])}


def m_get_contacts(a):
    acc = _check_acc(a["account"])
    if not a.get("refresh"):
        c = store.jload("contacts_%s.json" % acc, None)
        if c:
            return {"users": c["users"], "synced_at": c["at"], "stats": _stats(c["users"]), "cached": True}

    async def go():
        async with _lock(acc):
            users, _, total = await _fetch_users(acc)
            return users

    users = run_async(go(), 600)
    slim = [_slim_user(u) for u in users]
    _cache_contacts(acc, slim)
    store.history_add("sync acc=%s contacts=%d" % (acc, len(slim)))
    return {"users": slim, "synced_at": now_s(), "stats": _stats(slim), "cached": False}


def m_contact_capability(a):
    """Read-only capability probe with conservative Unknown semantics.

    darkob's get_user_info is not documented as a send-permission check.  A
    successful profile lookup therefore never becomes a guaranteed Send state.
    """
    acc = _check_acc(a["account"])
    guid = str(a.get("guid", "")).strip()
    if not guid:
        return {"status": "Unreachable", "reason": "شناسهٔ مخاطب معتبر نیست", "api_verified": False}

    async def go():
        async with _lock(acc):
            client = await _get_client(acc)
            method = getattr(client, "get_user_info", None)
            if not callable(method):
                return {"status": "Unknown", "api_verified": False,
                        "reason": "متد read-only دسترسی در darkob موجود/تأیید نشده است."}
            try:
                raw = await method(guid)
            except Exception as exc:
                low = (type(exc).__name__ + " " + str(exc)).lower()
                missing = any(x in low for x in ("not found", "not_registered", "invalid guid", "peer not found", "user not found"))
                return {"status": "Unreachable" if missing else "Unknown", "api_verified": True,
                        "error": friendly_error(exc)}
            plain = to_plain(raw)
            return {"status": "Unknown", "api_verified": True, "profile_found": bool(plain),
                    "reason": "پروفایل خوانده شد، اما این متد مجوز ارسال یا دسترسی گفت‌وگو را اثبات نمی‌کند."}

    result = run_async(go(), 60)
    result["checked_at"] = now_s()
    result["account"] = acc
    result["guid"] = guid
    store.history_add("capability acc=%s guid=%s status=%s" % (acc, guid, result["status"]))
    return result


# ------------------------------------------------------------------ messaging
def _own_guid(acc):
    r = store.acc_registry().get(acc, {})
    return r.get("guid", "")


def _record(acc, kind, ok, text="", err=""):
    rec = {"t": now_s(), "acc": acc, "kind": kind, "ok": bool(ok), "err": redact(err, 160)}
    store.append_line("ops.jsonl", json.dumps(rec, ensure_ascii=False))


def m_send_test(a):
    acc = _check_acc(a["account"])
    text = a.get("text") or store.load_msg()
    if not text.strip():
        raise ValueError("متن پیام خالی است.")

    async def go():
        async with _lock(acc):
            c = await _get_client(acc)
            guid = (await _me(c))["guid"]
            result = await c.send_message(guid, text)
            SendingService.checked_send_result(result)

    try:
        run_async(go(), 60)
        _record(acc, "test", True)
        store.history_add("test acc=%s ok" % acc)
    except Exception as e:
        _record(acc, "test", False, err=friendly_error(e))
        raise
    return {"sent": True}


def m_send_verify_test(a):
    acc = _check_acc(a["account"])
    s = store.load_settings()
    tpl = store.load_tpl()

    async def go():
        async with _lock(acc):
            c = await _get_client(acc)
            me = await c.get_me()
            u = g(me, "user", {})
            text, ph = fill(tpl, u, s["phone_fmt"])
            if not ph:
                raise ValueError("شمارهٔ حساب برای ساختن متن تأیید در دسترس نیست؛ متن ارسال نشد.")
            result = await c.send_message(g(u, "user_guid"), text)
            SendingService.checked_send_result(result)
            return text

    text = run_async(go(), 60)
    _record(acc, "verify_test", True)
    return {"sent": True, "text": text}


# ------------------------------------------------------------------ broadcast jobs
# ------------------------------------------------------------------ durable sending jobs
def _sending() -> SendingService:
    if _sender is None:
        raise RuntimeError("موتور ارسال هنوز آماده نشده است.")
    return _sender


def m_job_prepare(a):
    """Return a real dry-run plan; no network send happens in this method."""
    return _sending().prepare(
        [str(x) for x in a.get("accounts", [])],
        a.get("kind", "announce"),
        int(a.get("limit", 0) or 0),
        [str(x) for x in (a.get("audience") or [])],
        a.get("audience_mode", "all" if not a.get("audience") else "prev"),
    )


def m_job_start(a):
    return _sending().start(str(a["token"]))


def m_job_status(a):
    return _sending().status()


def m_job_cancel(a):
    return _sending().cancel()


def m_job_resume(a):
    """Prepare a resume preview, or start it only after explicit confirmation."""
    return _sending().resume(a.get("job_id") or a.get("token"), bool(a.get("confirm", False)))


def m_recovery_status(a):
    unknown = 0
    for acc in store.acc_registry():
        unknown += len(_ledger.list_deliveries(acc, status="Unknown", limit=50000))
    return {
        "recovery": _sending().recovery,
        "unknown": unknown,
        "interrupted": [j["id"] for j in _ledger.jobs_by_status(("interrupted",))],
        "note": "Unknown و Sending پس از راه‌اندازی مجدد به‌صورت خودکار ارسال نمی‌شوند.",
    }


def _status_campaign(account, a):
    if a.get("campaign_id"):
        return str(a["campaign_id"])
    text = a.get("text") or store.load_msg()
    requested_hash = a.get("legacy_hash") or a.get("hash")
    if requested_hash:
        for campaign in _ledger.list_campaigns(account, "announce"):
            if requested_hash in (campaign["id"], campaign["text_id"], campaign.get("legacy_hash")):
                return campaign["id"]
        if md5_8(text) != requested_hash:
            raise ValueError("متن این کمپین در دسترس نیست؛ برای آمار دقیق متن اصلی را انتخاب کنید.")
    return _ledger.ensure_campaign(account, "announce", text, md5_8(text))["id"]


def m_campaign_status(a):
    acc = _check_acc(a["account"])
    if a.get("refresh"):
        # This is a real darkob refresh, not a recalculation of cached numbers.
        m_get_contacts({"account": acc, "refresh": True})
    cached = store.jload("contacts_%s.json" % acc, None)
    cid = _status_campaign(acc, a)
    result = _sending().campaign_status(acc, campaign_id=cid, users=(cached or {}).get("users", []))
    result["legacy_campaigns"] = store.account_campaigns(acc)
    return result


def m_ai_refresh(a):
    """AI statistics action: refresh real contacts, then reconcile durable rows."""
    acc = _check_acc(a["account"])
    refresh = bool(a.get("refresh", True))
    if refresh:
        m_get_contacts({"account": acc, "refresh": True})
    cached = store.jload("contacts_%s.json" % acc, None)
    cid = _status_campaign(acc, a)
    result = _sending().campaign_status(acc, campaign_id=cid, users=(cached or {}).get("users", []))
    result["refreshed_from_network"] = refresh
    result["reconciled_at"] = now_s()
    store.history_add("ai_stats acc=%s campaign=%s sent=%d remaining=%d" %
                      (acc, cid, result["announce_sent"], result["announce_remaining"]))
    return result


# ------------------------------------------------------------------ texts / settings / reports / tools
def m_get_texts(a):
    return {"message": store.load_msg(), "message_hash": md5_8(store.load_msg()),
            "template": store.load_tpl(), "template_hash": md5_8(store.load_tpl()),
            "has_previous": bool(store.jload("message_versions.json", [])),
            "default_message": DEFAULT_MSG, "default_template": DEFAULT_TPL}


def m_save_message(a):
    t = (a.get("text") or "").strip()
    if not t:
        raise ValueError("متن خالی است.")
    store.save_msg(t)
    return m_get_texts({})


def m_save_template(a):
    t = (a.get("text") or "").strip()
    if not any(tok in t for tok in PHONE_TOKENS):
        raise ValueError("در متن تأیید حتماً {phone} بنویسید.")
    store.write_text("verify_template.txt", t)
    return m_get_texts({})


def m_reset_template(a):
    store.write_text("verify_template.txt", DEFAULT_TPL)
    return m_get_texts({})


def m_restore_message(a):
    if store.restore_prev_msg() is None:
        raise RuntimeError("نسخه قبلی وجود ندارد.")
    return m_get_texts({})


def m_get_settings(a):
    s = store.load_settings()
    s["profiles"] = {k: {"name": v[0], "concurrency": v[1], "delay": list(v[2])} for k, v in PROFILES.items()}
    return s


def m_set_settings(a):
    s = store.load_settings()
    values = dict(s)
    for k, v in a["values"].items():
        if k not in DEFAULTS:
            continue
        if k == "profile" and str(v) not in PROFILES:
            raise ValueError("نمایهٔ سرعت نامعتبر است.")
        if k == "order" and v not in ("new", "old"):
            raise ValueError("ترتیب مخاطبان نامعتبر است.")
        if k == "phone_fmt" and v not in ("09", "+98"):
            raise ValueError("قالب شماره نامعتبر است.")
        if k in ("report_every", "only_days", "max_per_run", "fail_streak"):
            v = int(v)
            if v < 0 or (k == "fail_streak" and v == 0):
                raise ValueError("مقدار عددی تنظیمات نامعتبر است.")
        if k == "auto_slow":
            v = bool(v)
        values[k] = v
    store.save_settings(values)
    return m_get_settings({})


def m_exclude(a):
    op = a.get("op", "list")
    if op == "add":
        import re
        items = [x for x in re.split(r"[,\s]+", a.get("value", "")) if x]
        for x in items:
            store.append_line("exclude.txt", x)
    elif op == "clear":
        try: os.remove(store.p("exclude.txt"))
        except OSError: pass
    return {"items": [x for x in store.read_text("exclude.txt", "").splitlines() if x.strip()]}


def m_campaigns(a):
    acc = _check_acc(a["account"])
    op = a.get("op", "list")
    if op == "delete_sent":
        # Legacy files can be removed for compatibility, but the durable ledger
        # is never silently erased; this prevents an accidental resend.
        for h, f in store.sent_files(acc):
            if h == a["hash"]:
                try: os.remove(store.p(f))
                except OSError: pass
    elif op == "delete_ver":
        for h, f in store.ver_files(acc):
            try: os.remove(store.p(f))
            except OSError: pass
    legacy = store.account_campaigns(acc)
    known = {str(x.get("hash", "")) for x in legacy}
    campaigns = []
    for item in legacy:
        item = dict(item)
        match = next((c for c in _ledger.list_campaigns(acc, "announce") if c.get("legacy_hash") == item.get("hash")), None)
        item["campaign_id"] = match["id"] if match else item.get("hash")
        campaigns.append(item)
    for campaign in _ledger.list_campaigns(acc, "announce"):
        alias = campaign.get("legacy_hash") or campaign["id"]
        if alias in known or campaign["id"] in known:
            continue
        rows = _ledger.list_deliveries(acc, campaign_id=campaign["id"], operation="announce", limit=50000)
        campaigns.append({
            "hash": alias, "campaign_id": campaign["id"], "text_id": campaign["text_id"],
            "preview": campaign.get("text", "").replace("\n", " ")[:50],
            "count": sum(1 for r in rows if r["status"] in ("Sent", "Confirmed")),
            "file": "",
        })
    return {"campaigns": campaigns,
            "verify": [{"hash": h, "count": store.count_lines(f)} for h, f in store.ver_files(acc)]}


def m_report(a):
    ops = []
    try:
        with open(store.p("ops.jsonl"), encoding="utf-8") as f:
            ops = [json.loads(x) for x in f if x.strip()]
    except Exception:
        pass
    accs = {}
    for r in ops:
        d = accs.setdefault(r["acc"], {"ok": 0, "fail": 0})
        d["ok" if r["ok"] else "fail"] += 1
    msg = store.load_msg()
    per = []
    for acc in sorted(set(list(accs) + [x["account"] for x in m_list_accounts({})["accounts"]])):
        current_id = _status_campaign(acc, {})
        current_rows = _ledger.list_deliveries(acc, campaign_id=current_id, operation="announce", limit=50000)
        per.append({"account": acc, "sent_current": store.count_lines(store.sent_name(acc, msg)),
                    "ledger_sent_current": sum(1 for r in current_rows if r["status"] in ("Sent", "Confirmed")),
                    "ledger_unknown_current": sum(1 for r in current_rows if r["status"] == "Unknown"),
                    "campaigns": len(store.sent_files(acc)), **accs.get(acc, {"ok": 0, "fail": 0})})
    job = _sending().status()
    pending = int(job.get("left", 0)) if job.get("status") in ("running", "stopping") else 0
    unknown = int(job.get("unknown", 0)) if job else 0
    errors = [r for r in ops if not r["ok"]][-20:]
    return {"ok": sum(1 for r in ops if r["ok"]), "fail": sum(1 for r in ops if not r["ok"]),
            "unknown": unknown, "pending": pending, "per_account": per, "errors": errors[::-1],
            "history": store.history_tail(60)[::-1], "recent": ops[-30:][::-1],
            "message_hash": md5_8(msg), "version": VERSION}


def m_clear_history(a):
    for n in ("history.txt", "ops.jsonl"):
        try: os.remove(store.p(n))
        except OSError: pass
    return {}


_BACKUP = ("message.txt", "verify_template.txt", "settings.json", "history.txt", "campaigns.json",
           "state.json", "exclude.txt", "ops.jsonl", "message_versions.json", "accounts.json",
           "ai_conversations.json", "ai_files.json")


def _backup_name(name):
    import re
    return (name in _BACKUP or name == "xart_ledger.sqlite3" or
            re.match(r"^(sent|ver)_.+\.txt$", name) or
            re.match(r"^contacts_.+\.json$", name))


def m_backup_create(a):
    import tempfile
    dest = a["dest"]
    fd, database_tmp = tempfile.mkstemp(prefix="xart-backup-", suffix=".sqlite3")
    os.close(fd)
    count = 0
    try:
        # SQLite online backup includes committed WAL pages and is consistent
        # even while the UI is open.
        _ledger.backup_to(database_tmp)
        with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
            for f in sorted(os.listdir(store.ROOT)):
                if _backup_name(f) and f != "xart_ledger.sqlite3":
                    z.write(store.p(f), f)
                    count += 1
            z.write(database_tmp, "xart_ledger.sqlite3")
            count += 1
    finally:
        try: os.remove(database_tmp)
        except OSError: pass
    return {"files": count, "path": dest, "database": True,
            "note": "نشست‌های ورود و کلیدهای احراز هویت در بکاپ نیستند."}


def m_backup_restore(a):
    import tempfile
    if _sender is not None and _sender.status().get("status") in ("running", "stopping"):
        raise RuntimeError("قبل از بازیابی پشتیبان، عملیات ارسال را متوقف کنید.")
    count = 0
    database_restored = False
    with zipfile.ZipFile(a["src"]) as z:
        names = []
        for name in z.namelist():
            if "/" in name or "\\" in name or ".." in name or not _backup_name(name):
                continue
            names.append(name)
        if "xart_ledger.sqlite3" in names:
            fd, tmp = tempfile.mkstemp(prefix="xart-restore-", suffix=".sqlite3")
            os.close(fd)
            try:
                with z.open("xart_ledger.sqlite3") as src, open(tmp, "wb") as out:
                    out.write(src.read())
                conn = __import__("sqlite3").connect(tmp)
                try:
                    integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
                finally:
                    conn.close()
                if integrity != "ok":
                    raise ValueError("دیتابیس درون بکاپ سالم نیست.")
                _ledger.restore_from(tmp)
                database_restored = True
                count += 1
            finally:
                try: os.remove(tmp)
                except OSError: pass
        for name in names:
            if name == "xart_ledger.sqlite3":
                continue
            raw = z.read(name)
            if name.endswith(".json"):
                try: json.loads(raw.decode("utf-8"))
                except Exception as exc: raise ValueError("فایل JSON در بکاپ معتبر نیست: %s" % name) from exc
            # Write beside the destination and atomically replace it.
            fd, tmp = tempfile.mkstemp(prefix=".restore-", dir=store.ROOT)
            try:
                with os.fdopen(fd, "wb") as out:
                    out.write(raw)
                os.replace(tmp, store.p(name))
            finally:
                try: os.remove(tmp)
                except OSError: pass
            count += 1
    if database_restored and _sender is not None:
        _sender._prepared.clear()
        _sender._job = None
    return {"files": count, "database_restored": database_restored}


async def _dcs_probe():
    import aiohttp
    t0 = time.time()
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=12)) as s:
        async with s.get(DCS_URL) as r:
            body = await r.read()
            return {"status": r.status, "ms": int((time.time() - t0) * 1000), "bytes": len(body)}


def m_diagnostics(a):
    out = {"app": VERSION, "python": sys.version.split()[0], "platform": PLATFORM, "api": API_VERSION,
           "sessions": len([f for f in os.listdir(sessions_dir())]) if os.path.isdir(sessions_dir()) else 0}
    try:
        import darkob
        out["darkob"] = str(getattr(darkob, "__version__", "?"))
        from darkob.TheShad import Shad  # noqa
        out["darkob_import"] = "OK"
    except Exception as e:
        out["darkob_import"] = "ERROR: " + redact(e, 160)
    try:
        import Crypto  # noqa
        out["crypto"] = "OK"
    except Exception as e:
        out["crypto"] = "ERROR: " + redact(e, 100)
    try:
        out["dcs"] = run_async(_dcs_probe(), 20)
    except Exception as e:
        out["dcs"] = {"error": friendly_error(e)}
    return out


def m_methods(a):
    import inspect
    from darkob.TheShad import Shad
    keys = ("send", "contact", "sign", "code", "start", "connect", "get_me", "chat", "session", "online", "info")
    res = []
    for n in sorted(dir(Shad)):
        if n.startswith("_") or not callable(getattr(Shad, n)):
            continue
        if any(k in n.lower() for k in keys):
            try: sig = str(inspect.signature(getattr(Shad, n)))
            except Exception: sig = "(?)"
            res.append(n + sig)
    return {"methods": res}


def m_shutdown(a):
    if _sender is not None:
        _sender.interrupt()
    async def go():
        for acc in list(_clients):
            await _drop_client(acc)
    run_async(go(), 20)
    return {}


# ------------------------------------------------------------------ Art Mother / selected files
def _art() -> ArtMother:
    if _ai is None:
        raise RuntimeError("Art Mother هنوز آماده نشده است.")
    return _ai


def m_ai_chat(a):
    return _art().chat(
        a.get("message", ""), a.get("conversation_id"), a.get("account", ""), a.get("command", "")
    )


def m_ai_command(a):
    return _art().chat(
        a.get("message", ""), a.get("conversation_id"), a.get("account", ""),
        a.get("command") or a.get("command_id") or "",
    )


def m_ai_conversations(a):
    return {"conversations": _art().list_conversations()}


def m_ai_conversation(a):
    return _art().conversation(a.get("conversation_id"), a.get("account", ""))


def m_ai_new_conversation(a):
    return _art().new_conversation(a.get("account", ""))


def m_ai_clear_conversation(a):
    return _art().clear_conversation(str(a["conversation_id"]))


def m_ai_confirm(a):
    return _art().confirm(str(a["conversation_id"]), str(a["action_id"]), bool(a.get("confirmed", True)))


def m_ai_status(a):
    return _art().status()


def m_ai_quick_commands(a):
    return {"commands": _art().quick_commands()}


def m_ai_memory(a):
    return _art().memory(a.get("conversation_id"), a.get("account", ""))


def m_ai_analyze_reply(a):
    return _art().analyze_reply(a.get("text", ""), a.get("recipient", ""), a.get("campaign_id", ""))


def m_ai_apply_reply(a):
    if not a.get("account"):
        raise ValueError("حساب کمپین لازم است.")
    return _art().apply_reply(
        a.get("text", ""), a.get("recipient", ""), a.get("campaign_id", ""),
        bool(a.get("confirmed", False)), account=a.get("account", ""),
        operation=a.get("operation", "announce"),
        verify_campaign_id=a.get("verify_campaign_id", ""), text_id=a.get("text_id", ""),
    )


def m_file_register(a):
    # The native SAF picker is the only intended entry point.  Requiring this
    # flag prevents a chat command from scanning arbitrary phone paths.
    if not a.get("user_selected"):
        raise ValueError("انتخاب فایل باید از file picker تأیید شود.")
    return _art().register_file(str(a["path"]), a.get("kind", ""))


def m_file_read(a):
    return _art().read_selected_file(str(a["file_id"]), a.get("query", ""))


def m_model_status(a):
    return _art().status()


# ------------------------------------------------------------------ dispatcher
def call(method, args_json="{}"):
    try:
        a = json.loads(args_json or "{}")
        fn = globals().get("m_" + method)
        if fn is None or not callable(fn):
            return json.dumps({"ok": False, "error": "متد ناشناخته: " + method, "code": "NO_METHOD"})
        data = fn(a)
        return json.dumps({"ok": True, "data": to_plain(data)}, ensure_ascii=False)
    except Exception as e:
        code = type(e).__name__
        return json.dumps({"ok": False, "error": friendly_error(e), "code": code}, ensure_ascii=False)
