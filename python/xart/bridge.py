"""
xArt Shad bridge: the only module Kotlin/Flutter talks to.
Entry point:  call(method: str, args_json: str) -> str (JSON)
Every result is  {"ok": true, "data": ...}  or  {"ok": false, "error": "...", "code": "..."}.
No secret (code / password / auth / private key) is stored in logs or returned.
"""
import asyncio, builtins, hashlib, json, os, queue, random, re, sqlite3, sys, threading, time, traceback, zipfile, glob, uuid

from . import store, VERSION
from .util import *
from .engine.backup import open_engine_db
from .engine.constants import SCHEMA_VERSION
from .engine.ids import request_number
from .engine.repository import DeliveryRepository
from .engine.contacts import ContactIntelligence
from .engine.runner import SendEngine

PLATFORM = "shad_android"
API_VERSION = 6
DCS_URL = "https://shgetdcmess.iranlms.ir/"

_state = {"home": None, "data": None, "ready": False}
LOOP = None
_clients = {}          # acc -> client
_locks = {}            # acc -> asyncio.Lock (created in LOOP)
_logins = {}           # acc -> LoginSession
_db = None             # authoritative SQLite connection
_repo = None           # transactional delivery repository
_intel = None          # contact/conversation evidence matcher
_engine = None         # async persistent send engine
_init_lock = threading.Lock()


# ------------------------------------------------------------------ init
def init(home_dir, data_dir):
    global _db, _repo, _intel, _engine
    with _init_lock:
        if _state["ready"]:
            return
        os.makedirs(home_dir, exist_ok=True)
        os.environ["HOME"] = home_dir
        os.environ["USERPROFILE"] = home_dir
        _state.update(home=home_dir, data=data_dir)
        store.init(data_dir)
        # open_engine_db takes and verifies a real backup before the first
        # schema creation or legacy migration.
        _db, _last_backup, _migration_result = open_engine_db(data_dir)
        _repo = DeliveryRepository(_db)
        _intel = ContactIntelligence(_repo)
        _engine = SendEngine(_repo, _get_client, store.load_settings)
        _install_io_hooks()
        _start_loop()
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


# darkob 1.20 accepts these session formats.  Keep the list in one place so
# session detection, login and logout cannot disagree about what exists.
SESSION_EXTENSIONS = (".max", ".darkob", ".rp", ".pyrubi", ".rubka", ".json", ".session")


def session_paths(acc):
    return [os.path.join(sessions_dir(), acc + ext) for ext in SESSION_EXTENSIONS]


def session_account_names():
    if not os.path.isdir(sessions_dir()):
        return set()
    names = set()
    for filename in os.listdir(sessions_dir()):
        for ext in SESSION_EXTENSIONS:
            if filename.endswith(ext) and len(filename) > len(ext):
                names.add(filename[:-len(ext)])
                break
    return names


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
def _new_client(acc, interactive=False):
    import darkob
    if not callable(getattr(darkob, "show_welcome_message", None)):
        def _xart_safe_show_welcome_message(show_welcome=True):
            return None
        darkob.show_welcome_message = _xart_safe_show_welcome_message

    from darkob.TheShad import Shad
    from .engine.transport import SingleAttemptClient
    # Shad 1.20 exposes max_retries but not the newer Retry object.  One
    # attempt is mandatory for every request; send uses SingleAttemptClient
    # to avoid darkob's error-swallowing retry loop as well.
    client = Shad(session=acc, platform=PLATFORM, api_version=API_VERSION,
                  timeout=30, max_retries=1, show_welcome=False,
                  continue_on_error=bool(interactive))
    retry_none = getattr(getattr(darkob, "Retry", None), "none", None)
    if callable(retry_none):
        # Other darkob API methods also get a literal one-attempt budget.  The
        # send path still uses transport.post_single, which cannot swallow an
        # error and turn it into a misleading successful/None result.
        client.retry = retry_none()
    return SingleAttemptClient(client)


def _has_session(acc):
    return any(os.path.isfile(path) for path in session_paths(acc))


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
    except Exception as exc:
        # Cleanup errors are visible structured evidence, never silently lost.
        if _repo:
            _repo.error("", "DISCONNECT_ERROR", redact(exc, 500))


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
    if _repo:
        _repo.ensure_account(acc, status="ok", last_connected_at=now_s(), last_error=None,
                             rate_limited_until=None, rate_limit_reason=None)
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


def _session_items(raw):
    """Extract session dictionaries without exposing credential fields."""
    if isinstance(raw, (list, tuple)):
        items = raw
    elif isinstance(raw, dict):
        items = raw.get("sessions") or raw.get("session") or []
    else:
        items = g(raw, "sessions", []) or []
    if isinstance(items, dict):
        items = list(items.values())
    if not isinstance(items, (list, tuple)):
        return []
    return [item for item in items if isinstance(item, dict) or hasattr(item, "to_dict") or hasattr(item, "__getitem__")]


def _current_session_key(raw):
    """Find only an explicitly marked current session; never guess a key."""
    for item in _session_items(raw):
        marked = any(bool(g(item, key, False)) for key in ("current", "is_current", "current_session"))
        if not marked:
            continue
        for key in ("session_key", "sessionKey", "key"):
            value = g(item, key, "")
            if value:
                return str(value)
    return None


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
        clean = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", raw)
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
        client = _new_client(self.acc, interactive=True)
        try:
            self.status = "starting"
            await client.start(phone_number=self.phone)
            self.status = "working"
            prof = await _me(client)
            store.acc_set(self.acc, guid=prof["guid"], name=(prof["first_name"] + " " + prof["last_name"]).strip(),
                          username=prof["username"], phone_mask=_mask_phone(prof["phone"]),
                          added=store.jload("accounts.json", {}).get(self.acc, {}).get("added", now_s()))
            store.history_add("login acc=%s ok" % self.acc)
            if _repo:
                _repo.ensure_account(self.acc, guid=prof["guid"],
                                     name=(prof["first_name"] + " " + prof["last_name"]).strip(),
                                     username=prof["username"], phone_mask=_mask_phone(prof["phone"]),
                                     status="saved", last_connected_at=now_s())
                _repo.activity(self.acc, "INFO", "login", "login completed")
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
    names = set(reg)
    names |= session_account_names()
    db_accounts = {r["account"]: dict(r) for r in _repo.db.query("SELECT * FROM accounts")} if _repo else {}
    names |= set(db_accounts)
    out = []
    for n in sorted(names):
        r = reg.get(n, {})
        db = db_accounts.get(n, {})
        if db.get("status") == "logged_out" and n not in _clients and not _has_session(n):
            continue
        campaigns = int(_repo.db.query_one(
            """SELECT COUNT(DISTINCT c.campaign_key) AS n FROM campaigns c
            JOIN campaign_accounts ca ON ca.campaign_id=c.campaign_id WHERE ca.account=?""", (n,))["n"]) if _repo else len(store.sent_files(n))
        contacts = int(_repo.db.query_one(
            "SELECT COUNT(*) AS n FROM contacts WHERE account=? AND deleted=0", (n,))["n"]) if _repo else r.get("contacts", 0)
        out.append({"account": n, "name": r.get("name") or db.get("name") or "",
                    "username": r.get("username") or db.get("username") or "",
                    "phone_mask": r.get("phone_mask") or db.get("phone_mask") or "",
                    "guid": r.get("guid") or db.get("guid") or "",
                    "connected": n in _clients, "campaigns": campaigns, "contacts": contacts,
                    "synced_at": r.get("synced_at", ""), "status": db.get("status") or ("ok" if n in _clients else "saved"),
                    "rate_limited_until": db.get("rate_limited_until") or 0,
                    "last_error": db.get("last_error") or ""})
    return {"accounts": out, "last": store.get_state("last_account", "")}


async def _restore(acc):
    async with _lock(acc):
        client = await _get_client(acc)
        prof = await _me(client)
        store.acc_set(acc, guid=prof["guid"], name=(prof["first_name"] + " " + prof["last_name"]).strip(),
                      username=prof["username"], phone_mask=_mask_phone(prof["phone"]))
        if _repo:
            _repo.ensure_account(acc, guid=prof["guid"], name=(prof["first_name"] + " " + prof["last_name"]).strip(),
                                 username=prof["username"], phone_mask=_mask_phone(prof["phone"]),
                                 status="ok", last_connected_at=now_s(), last_error=None)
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


def m_get_profile(a):
    return m_restore_session(a)


def m_logout(a):
    acc = _check_acc(a["account"])

    async def go():
        remote = None
        if a.get("terminate_remote") and _has_session(acc):
            try:
                c = await _get_client(acc)
                raw_sessions = await c.get_my_sessions()
                session_key = _current_session_key(raw_sessions)
                if not session_key:
                    # darkob requires a session_key.  Never terminate an
                    # arbitrary other device just because the response is
                    # ambiguous; local logout can still proceed safely.
                    raise RuntimeError("REMOTE_SESSION_KEY_UNKNOWN")
                r = c.terminate_session(session_key)
                if asyncio.iscoroutine(r):
                    await r
                remote = True
            except Exception as e:
                remote = False
                if _repo:
                    _repo.error(acc, type(e).__name__, redact(e, 500))
        await _drop_client(acc)
        return remote

    remote = run_async(go(), 60)
    n = 0
    for pth in session_paths(acc):
        if os.path.isfile(pth):
            os.remove(pth); n += 1
    # Include quarantined native session files without touching delivery data.
    for pth in glob.glob(os.path.join(sessions_dir(), acc + ".max.corrupt-*")):
        if os.path.isfile(pth):
            os.remove(pth); n += 1
    # Do not delete sent/ver files, contacts or delivery states on logout:
    # they are the permanent evidence required for restart and audit.  The
    # account is hidden from the active registry and marked logged_out in DB.
    store.acc_del(acc)
    if _repo:
        _repo.ensure_account(acc, status="logged_out", last_error=None)
        _repo.activity(acc, "INFO", "account", "logout; permanent delivery evidence preserved")
    store.history_add("logout acc=%s removed=%d remote=%s" % (acc, n, remote))
    return {"removed": n, "remote": remote}


def m_get_sessions(a):
    acc = _check_acc(a["account"])

    async def go():
        async with _lock(acc):
            c = await _get_client(acc)
            raw = await c.get_my_sessions()
            items = _session_items(raw)
            allowed = ("device_model", "app_version", "platform", "ip", "location", "last_active", "time")
            # Whitelist metadata only: never serialize auth/session/key fields.
            return [{k: g(item, k, "") for k in allowed} for item in items]

    return {"sessions": run_async(go(), 60)}


def m_get_chats(a):
    acc = _check_acc(a["account"])

    async def go():
        async with _lock(acc):
            c = await _get_client(acc)
            raw = await c.get_chats(show_chat_guids=True)
            chats = g(raw, "chats", [])
            reviewed = _intel.ingest_chats(acc, chats)
            # Return only stable metadata, never the raw client-bearing response.
            safe = []
            for chat in chats:
                safe.append({"conversation_id": g(chat, "conversation_id", "") or g(chat, "chat_id", "") or g(chat, "id", ""),
                             "peer_guid": g(chat, "peer_guid", "") or g(chat, "object_guid", '') or g(chat, "user_guid", ""),
                             "type": g(chat, "type", "")})
            return {"chats": safe, "review": reviewed}

    return run_async(go(), 120)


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
    # Contacts are live SQLite state.  Legacy contacts_*.json files are read
    # only by the one-time migration/backup, never as a parallel live cache.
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
        # Cache reads never trigger a hidden network request.  An empty cache
        # is a real empty state; the UI must explicitly choose refresh=True.
        rows = _repo.db.query("SELECT * FROM contacts WHERE account=? ORDER BY last_online DESC,guid", (acc,))
        users = [_user_from_row(r) for r in rows]
        reviewed = _intel.review_rows(acc, users)
        synced = max((r["updated_at"] for r in rows), default="")
        return {"users": reviewed, "synced_at": synced, "stats": _stats(reviewed), "cached": True}

    async def go():
        async with _lock(acc):
            users, my_guid, total = await _fetch_users(acc)
            return users, my_guid

    users, my_guid = run_async(go(), 600)
    slim = _intel.sync_users(acc, users, my_guid)
    _cache_contacts(acc, slim)
    reviewed = _intel.review_rows(acc, slim)
    _repo.activity(acc, "INFO", "contacts", "synced contacts=%d" % len(slim))
    store.history_add("sync acc=%s contacts=%d" % (acc, len(slim)))
    return {"users": reviewed, "synced_at": now_s(), "stats": _stats(reviewed), "cached": False}


# ------------------------------------------------------------------ messaging engine
from .engine.backup import backup_data_dir
from .engine.constants import (
    DELIVERY_CONFIRMED_FAILED, DELIVERY_CONFIRMED_SENT, DELIVERY_RATE_LIMITED,
    DELIVERY_UNKNOWN, KIND_ANNOUNCE, KIND_VERIFY, CONSENT_GRANTED,
    CONSENT_DENIED, CONSENT_OPTED_OUT, CONSENT_UNKNOWN,
)
from .engine.contacts import ContactIntelligence, slim_user, text_hash
from .engine.ids import message_key, operation_key, public_hash
from .engine.repository import DeliveryRepository, MAX_FAILED_ATTEMPTS
from .engine.runner import SendEngine
from .engine.verdict import DeliveryVerdict, classify_send_attempt

_prepared = {}
_prepared_lock = threading.RLock()
_PREPARED_TTL_SECONDS = 15 * 60


def _preview_fingerprint(kind):
    """Bind a preview to the exact settings and text that produced it."""
    settings = store.load_settings()
    text = store.load_msg() if kind == KIND_ANNOUNCE else store.load_tpl()
    raw = json.dumps({"kind": kind, "settings": settings, "text": text},
                     sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _take_prepared(token):
    """Consume one valid preview token; stale tokens cannot authorize a send."""
    with _prepared_lock:
        entry = _prepared.get(token)
        if not isinstance(entry, dict) or "plans" not in entry:
            _prepared.pop(token, None)
            return None
        try:
            expired = time.time() >= float(entry["expires_at"])
            fresh = entry["fingerprint"] == _preview_fingerprint(entry["kind"])
        except (KeyError, TypeError, ValueError, OverflowError):
            expired = fresh = False
        _prepared.pop(token, None)
        if expired or not fresh:
            return None
        return entry["plans"]


def _ensure_engine_idle():
    if _engine.active_run is not None and not _engine.active_run.done:
        raise RuntimeError("یک عملیات ارسال در حال اجراست.")


def _own_guid(acc):
    row = _repo.db.get("accounts", {"account": acc}) if _repo else None
    return (row["guid"] if row else "") or store.acc_registry().get(acc, {}).get("guid", "")


def _record(acc, kind, ok, text="", err=""):
    # Kept as a compatibility helper, but it writes only the structured DB log;
    # it never serves as a delivery verdict or dashboard counter.
    if _repo:
        _repo.activity(acc, "INFO" if ok else "WARN", "legacy_api",
                       "kind=%s ok=%s %s" % (kind, ok, redact(text or err, 180)))


def _select_targets(users, s, use_filter=True):
    out = list(users)
    days = int(s.get("only_days", 0) or 0)
    if use_filter and days > 0:
        lim = int(time.time()) - days * 86400
        out = [u for u in out if u["last_online"] >= lim]
    if s["order"] == "new":
        out.sort(key=lambda u: u["last_online"], reverse=True)
    else:
        out.sort(key=lambda u: (u["last_online"] == 0, u["last_online"]))
    return out


def _fill_slim(text, u, style):
    ph = fmt_phone(u.get("phone"), style)
    out = text
    for tok in PHONE_TOKENS:
        out = out.replace(tok, ph)
    out = out.replace("{name}", (u.get("first_name") or "").strip())
    return out, ph


def uname_slim(u):
    n = ("%s %s" % (u.get("first_name", ""), u.get("last_name", ""))).strip()
    return n or "(بدون نام)"


def _user_from_row(row):
    return {"guid": row["guid"], "first_name": row["first_name"] or "",
            "last_name": row["last_name"] or "", "username": row["username"] or "",
            "phone": row["phone"] or "", "verified": bool(row["verified"]),
            "deleted": bool(row["deleted"]), "last_online": int(row["last_online"] or 0),
            "avatar": ""}


def _cached_users(acc):
    rows = _repo.db.query("SELECT * FROM contacts WHERE account=? ORDER BY last_online DESC,guid", (acc,))
    if rows:
        return [_user_from_row(r) for r in rows]
    # Legacy JSON was imported by open_engine_db before this point.  Do not
    # read it as a second live source after initialization.
    return []


def _state_for(acc, guid, campaign_key, kind):
    return _repo.db.get("delivery_states", {"account": acc, "contact_guid": guid,
                                             "campaign_hash": campaign_key, "kind": kind})


def _has_active_limit(acc, campaign_key, guid=None, kind=None):
    return bool(_repo.active_rate_limit(acc, campaign_key, guid, kind))


def _eligible_state(acc, guid, campaign_key, kind):
    state = _state_for(acc, guid, campaign_key, kind)
    if not state:
        return True
    value = state["state"]
    if value == DELIVERY_CONFIRMED_SENT or value == DELIVERY_UNKNOWN:
        return False
    if value == DELIVERY_RATE_LIMITED:
        if _has_active_limit(acc, campaign_key, guid, kind):
            return False
        return _repo.db.get("rate_limit_recoveries", {
            "account": acc, "contact_guid": guid, "campaign_hash": campaign_key, "kind": kind}) is not None
    if value == DELIVERY_CONFIRMED_FAILED:
        return int(state["attempt_count"] or 0) < MAX_FAILED_ATTEMPTS
    return False


def _audience_guids(acc, audience_hashes):
    if not audience_hashes:
        return None
    if "all" in audience_hashes:
        rows = _repo.db.query(
            """SELECT DISTINCT contact_guid FROM delivery_states
            WHERE account=? AND kind='announce' AND state='CONFIRMED_SENT'""", (acc,))
        return {r["contact_guid"] for r in rows}
    keys = set()
    for h in audience_hashes:
        matches = _repo.db.query("SELECT campaign_key FROM campaigns WHERE hash=? AND kind='announce'", (str(h),))
        matched_keys = {row["campaign_key"] for row in matches}
        if len(matched_keys) > 1:
            raise RuntimeError("ambiguous legacy campaign hash; use a full campaign key")
        keys.update(matched_keys)
    if not keys:
        return set()
    marks = ",".join("?" for _ in keys)
    rows = _repo.db.query(
        "SELECT DISTINCT contact_guid FROM delivery_states WHERE account=? AND kind='announce' AND state='CONFIRMED_SENT' AND campaign_hash IN (%s)" % marks,
        (acc, *keys))
    return {r["contact_guid"] for r in rows}


def _build_plan_for(acc, kind, limit, audience_hashes, users):
    s = store.load_settings()
    ex = store.load_exclude()
    style = s["phone_fmt"]
    active = [u for u in users if not u["deleted"]]
    targets = _select_targets(active, s, use_filter=(kind == KIND_ANNOUNCE))
    text = store.load_msg() if kind == KIND_ANNOUNCE else store.load_tpl()
    campaign_key = message_key(text)
    short_hash = public_hash(text)
    audience = _audience_guids(acc, set(audience_hashes or [])) if kind == KIND_VERIFY else None
    candidates = []
    eligible_users = []
    n_ex = nophone = consent_ex = 0
    already = 0
    for u in targets:
        guid = u["guid"]
        if not guid:
            # Never collapse multiple unstable/missing identities into one
            # operation key.  Such a row needs a fresh contact sync/review.
            n_ex += 1
            continue
        if kind == KIND_VERIFY and audience is not None and guid not in audience:
            continue
        if store.is_excluded(u, ex):
            n_ex += 1
            continue
        review = _intel.review_row(acc, u)
        if not review["eligible"]:
            consent_ex += 1
        if kind == KIND_VERIFY and not fmt_phone(u.get("phone")):
            nophone += 1
            continue
        state = _state_for(acc, guid, campaign_key, kind)
        if state and state["state"] == DELIVERY_CONFIRMED_SENT:
            already += 1
        base_eligible = bool(review["eligible"]) and _eligible_state(acc, guid, campaign_key, kind)
        if base_eligible:
            eligible_users.append(u)
        rendered, _ = _fill_slim(text, u, style)
        candidates.append({"contact_guid": guid, "eligible": base_eligible,
                           "hold_status": "HOLD_CONSENT" if not review["eligible"] else "HOLD",
                           "payload": {"text": rendered, "name": uname_slim(u), "contact": u}})
    cap = int(s.get("max_per_run", 0) or 0)
    k = len(eligible_users)
    if limit and int(limit) > 0:
        k = min(k, int(limit))
    if cap > 0:
        k = min(k, cap)
    selected = eligible_users[:k]
    selected_guids = {u["guid"] for u in selected}
    for candidate in candidates:
        if candidate["eligible"] and candidate["contact_guid"] not in selected_guids:
            candidate["eligible"] = False
            candidate["hold_status"] = "HOLD"
    prep = _repo.prepare_job(acc, campaign_key, short_hash, kind, text, campaign_key,
                             text.replace("\n", " ")[:80], candidates)
    items = [(u["guid"], _fill_slim(text, u, style)[0]) for u in selected]
    info = {"acc": acc, "contacts": len(active), "excluded": n_ex,
            "already": already, "remaining": len(eligible_users), "this_run": len(items),
            "nophone": nophone, "consent_excluded": consent_ex,
            "campaign_key": campaign_key, "hash": short_hash,
            "tag": ("matn=%s" % short_hash) if kind == KIND_ANNOUNCE else ("tayid=%s" % short_hash)}
    plan = {"acc": acc, "account": acc, "kind": kind, "campaign_hash": campaign_key,
            "hash": short_hash, "tag": info["tag"], "job_id": prep["job_id"],
            "total": prep["total"], "items": items, "names": [uname_slim(u) for u in selected],
            "info": info}
    return plan, info


def m_job_prepare(a):
    kind = a.get("kind", KIND_ANNOUNCE)
    if kind not in (KIND_ANNOUNCE, KIND_VERIFY):
        raise ValueError("نوع عملیات نامعتبر")
    accounts = [_check_acc(x) for x in a["accounts"]]
    if not accounts:
        raise ValueError("حداقل یک حساب انتخاب کنید.")
    if len(set(accounts)) != len(accounts):
        raise ValueError("هر حساب فقط یکبار انتخاب شود.")
    plans, infos = [], []
    for acc in accounts:
        users = _cached_users(acc)
        if not users:
            raise RuntimeError("مخاطبین حساب %s هنوز همگام‌سازی نشده‌اند؛ ابتدا از صفحه مخاطبین بروزرسانی کنید." % acc)
        plan, info = _build_plan_for(acc, kind, a.get("limit", 0), set(a.get("audience", [])), users)
        plans.append(plan)
        infos.append(info)
    token = "p" + uuid.uuid4().hex
    with _prepared_lock:
        _prepared.clear()
        _prepared[token] = {
            "plans": plans, "kind": kind, "fingerprint": _preview_fingerprint(kind),
            "expires_at": time.time() + _PREPARED_TTL_SECONDS,
        }
    s = store.load_settings()
    first = plans[0]
    sample = [{"name": nm, "text": t} for nm, (_, t) in list(zip(first["names"], first["items"]))[:5]]
    total = sum(int(p["total"]) for p in plans)
    _, _, dl = PROFILES[s["profile"]]
    # One worker per account: estimate the slowest account, not a fake global rate.
    per_account = [int(p["total"]) * ((dl[0] + dl[1]) / 2.0) / 60.0 for p in plans]
    est = int(max(per_account or [0])) + (1 if total else 0)
    return {"token": token, "infos": infos, "total": total, "est_min": est,
            "profile": PROFILES[s["profile"]][0], "profile_id": s["profile"],
            "sample": sample, "message": store.load_msg() if kind == KIND_ANNOUNCE else store.load_tpl()}


def _revalidate_queued_exclusions(plans):
    """Re-check the current exclusion list before a durable queue is claimed."""
    excluded = store.load_exclude()
    if not excluded:
        return
    for plan in plans:
        rows = _repo.db.query(
            "SELECT * FROM processing_queue WHERE job_id=? AND status='QUEUED' AND eligible=1",
            (int(plan["job_id"]),))
        for row in rows:
            try:
                payload = json.loads(row["payload"])
            except Exception:
                payload = {}
            contact = payload.get("contact") if isinstance(payload, dict) else None
            if not isinstance(contact, dict):
                contact_row = _repo.db.get("contacts", {"account": row["account"], "guid": row["contact_guid"]})
                contact = _user_from_row(contact_row) if contact_row else {"guid": row["contact_guid"]}
            else:
                contact = dict(contact)
                contact.setdefault("guid", row["contact_guid"])
            if store.is_excluded(contact, excluded):
                _repo.db.execute(
                    "UPDATE processing_queue SET status='HOLD_CONSENT',eligible=0,updated_at=? WHERE id=?",
                    (now_s(), row["id"]))
                _repo.activity(row["account"], "WARN", "consent",
                               "queued recipient newly excluded: %s" % row["contact_guid"],
                               campaign_hash=row["campaign_hash"])
        _repo._refresh_job_counters(int(plan["job_id"]))


def _has_eligible_work(plan):
    return _repo.db.query_one(
        "SELECT 1 FROM processing_queue WHERE job_id=? AND status='QUEUED' AND eligible=1 LIMIT 1",
        (int(plan["job_id"]),)) is not None


def m_job_start(a):
    _ensure_engine_idle()
    plans = _take_prepared(a["token"])
    if plans is None:
        raise RuntimeError("پیش‌نمایش منقضی یا تغییر یافته است؛ دوباره آماده‌سازی کنید.")
    _revalidate_queued_exclusions(plans)
    plans = [p for p in plans if int(p.get("total") or 0) > 0 and _has_eligible_work(p)]
    if not plans:
        raise RuntimeError("چیزی برای ارسال نیست.")
    profile = store.load_settings()["profile"]
    # Wait only for worker registration, not for the sends themselves.
    run_async(_engine.start(plans, profile), 15)
    return {"started": True}


def m_job_status(a):
    return _engine.snapshot()


def m_job_resume(a):
    _ensure_engine_idle()
    ids = a.get("job_ids")
    if ids is not None and (not isinstance(ids, list) or not all(isinstance(x, int) for x in ids)):
        raise ValueError("job_ids must be a list of integers")
    plans = _engine.resumable_plans(ids)
    _revalidate_queued_exclusions(plans)
    plans = _engine.resumable_plans(ids)
    if not plans:
        raise RuntimeError("هیچ عملیات آمادهٔ ادامه‌ای پس از بازبینی فهرست حذف وجود ندارد.")
    result = run_async(_engine.resume(ids), 15)
    return {"started": True, "run_id": result.get("run_id"), "jobs": plans}


def m_job_cancel(a):
    run_async(_engine.cancel(), 15)
    return {}


def _operation_from_args(a):
    acc = _check_acc(a["account"])
    guid = a.get("contact_guid") or a.get("guid")
    campaign = a.get("campaign_hash")
    requested_kind = a.get("kind")
    attempt_id = a.get("attempt_id")
    row = None
    exact_attempt = None
    if attempt_id is not None:
        if not isinstance(attempt_id, int) or isinstance(attempt_id, bool):
            raise ValueError("attempt_id must be an integer")
        attempt = _repo.db.get("message_attempts", {"attempt_id": attempt_id})
        if attempt is None:
            raise RuntimeError("عملیات نامشخص پیدا نشد")
        # An attempt id is an identity, not a hint.  Never let mismatched UI
        # arguments select a different account, recipient, campaign or kind.
        for column, expected in (("account", acc), ("contact_guid", guid),
                                 ("campaign_hash", campaign), ("kind", requested_kind)):
            if expected is not None and str(attempt[column]) != str(expected):
                raise RuntimeError("attempt identity does not match the requested operation")
        exact_attempt = attempt
        row = dict(attempt)
        identity = {"account": acc, "contact_guid": attempt["contact_guid"],
                    "campaign_hash": attempt["campaign_hash"], "kind": attempt["kind"]}
        queued = _repo.db.get("processing_queue", identity)
        if queued:
            row["payload"] = queued["payload"]
        current = _repo.db.get("delivery_states", identity)
        if current:
            # The current verdict controls whether verification is allowed;
            # receipt identifiers always come from the exact attempt below.
            row["state"] = current["state"]
    else:
        kind = requested_kind or KIND_ANNOUNCE
        if not guid:
            raise RuntimeError("contact_guid or attempt_id is required")
        sql = """SELECT d.*,q.payload,q.job_id FROM delivery_states d
        LEFT JOIN processing_queue q ON q.account=d.account AND q.contact_guid=d.contact_guid
          AND q.campaign_hash=d.campaign_hash AND q.kind=d.kind
        WHERE d.account=? AND d.contact_guid=? AND d.kind=?"""
        params = [acc, guid, kind]
        if campaign:
            sql += " AND d.campaign_hash=?"
            params.append(campaign)
        sql += " ORDER BY d.updated_at DESC LIMIT 1"
        row = _repo.db.query_one(sql, tuple(params))
    if not row:
        raise RuntimeError("عملیات نامشخص پیدا نشد")
    if exact_attempt is None:
        # The no-attempt-id UI flow still verifies one durable attempt, not an
        # arbitrary latest message or a receipt left by an earlier campaign.
        exact_attempt = _repo.db.query_one(
            """SELECT * FROM message_attempts
            WHERE account=? AND contact_guid=? AND campaign_hash=? AND kind=?
            ORDER BY attempt_no DESC,attempt_id DESC LIMIT 1""",
            (acc, row["contact_guid"], row["campaign_hash"], row["kind"]))
    keys = row.keys()
    try:
        raw_payload = row["payload"] if "payload" in keys else ""
        payload = json.loads(raw_payload) if raw_payload else {}
    except Exception:
        payload = {}
    job_id = row["job_id"] if "job_id" in keys else None
    if job_id is None:
        job = _repo.db.get("message_jobs", {"account": acc, "campaign_hash": row["campaign_hash"], "kind": row["kind"]})
        job_id = job["job_id"] if job else None
    request_id = (exact_attempt["request_id"] if exact_attempt is not None
                  else row["request_id"] if "request_id" in keys else "")
    if exact_attempt is not None:
        conversation_id = exact_attempt["server_conv_id"] or ""
        message_id = exact_attempt["server_msg_id"] or ""
    else:
        # Legacy rows without an attempt have no exact receipt to verify.  An
        # explicitly supplied id can still be correlated by ContactIntelligence.
        conversation_id = row["conversation_id"] if "conversation_id" in keys else ""
        message_id = a.get("message_id", "")
    return {"account": acc, "contact_guid": row["contact_guid"], "campaign_hash": row["campaign_hash"],
            "kind": row["kind"], "job_id": job_id, "request_id": request_id,
            "state": (row["state"] if "state" in keys else
                      (row["result"] if "result" in keys else DELIVERY_UNKNOWN)),
            "rnd": request_number(request_id) if request_id else "",
            "conversation_id": conversation_id or "",
            "attempt_id": int(exact_attempt["attempt_id"]) if exact_attempt is not None else None,
            "text": payload.get("text", a.get("text", "")),
            "message_id": message_id or ""}


def _verify_operation(operation):
    state = operation.get("state")
    if state not in (DELIVERY_UNKNOWN, DELIVERY_RATE_LIMITED):
        raise RuntimeError("فقط عملیات UNKNOWN یا RATE_LIMITED نیاز به بررسی دارند")
    result = run_async(_engine.verify_unknown(operation), 180)
    if hasattr(result, "to_dict"):
        result = result.to_dict()
    result.update({"account": operation["account"], "contact_guid": operation["contact_guid"],
                   "campaign_hash": operation["campaign_hash"], "kind": operation["kind"]})
    return result


def m_job_verify(a):
    return _verify_operation(_operation_from_args(a))


def m_verify_next_unknown(a):
    acc = _check_acc(a["account"]) if a.get("account") else None
    sql = """SELECT d.account,d.contact_guid,d.campaign_hash,d.kind,d.state
             FROM delivery_states d JOIN processing_queue q
               ON q.account=d.account AND q.contact_guid=d.contact_guid
              AND q.campaign_hash=d.campaign_hash AND q.kind=d.kind
             WHERE d.state IN ('UNKNOWN','RATE_LIMITED') AND q.status IN ('HOLD_UNKNOWN','RATE_LIMITED')"""
    params = []
    if acc:
        sql += " AND d.account=?"
        params.append(acc)
    sql += " ORDER BY d.updated_at DESC LIMIT 1"
    row = _repo.db.query_one(sql, tuple(params))
    if row is None:
        raise RuntimeError("عملیات نامشخصی برای بررسی وجود ندارد")
    operation = _operation_from_args(dict(row))
    return _verify_operation(operation)


def m_smart_review(a):
    acc = _check_acc(a["account"])
    users = _cached_users(acc)
    guid = a.get("contact_guid")
    if guid:
        users = [u for u in users if u["guid"] == guid]
    limit = max(1, min(int(a.get("limit", 10) or 10), 50))
    users = users[:limit]
    async def go():
        client = await _get_client(acc)
        out = []
        for user in users:
            evidence = await _intel.fetch_history(client, acc, user["guid"])
            out.append({"user": _intel.review_row(acc, user), "evidence": evidence})
        return out
    return {"reviews": run_async(go(), 300)}


def m_set_consent(a):
    acc = _check_acc(a["account"])
    guid = str(a.get("contact_guid") or a.get("guid") or "")
    if not _repo.db.get("contacts", {"account": acc, "guid": guid}):
        raise RuntimeError("مخاطب پیدا نشد")
    consent = a.get("consent", CONSENT_UNKNOWN)
    if consent not in (CONSENT_GRANTED, CONSENT_DENIED, CONSENT_OPTED_OUT, CONSENT_UNKNOWN):
        raise ValueError("وضعیت رضایت نامعتبر")
    scope = a.get("scope", "own_contacts")
    _repo.set_preference(acc, guid, consent=consent, opted_out=(consent == CONSENT_OPTED_OUT), scope=scope)
    _repo.activity(acc, "INFO", "consent", "contact=%s consent=%s scope=%s" % (guid, consent, scope))
    return {"consent": consent, "scope": scope}


def m_grant_consent(a):
    """Explicit user action for the current own-contacts scope; never automatic."""
    acc = _check_acc(a["account"])
    scope = a.get("scope", "own_contacts")
    if scope not in ("own_contacts", "students", "announcements"):
        raise ValueError("scope مجاز نیست")
    count = 0
    for row in _repo.db.query("SELECT guid FROM contacts WHERE account=? AND deleted=0", (acc,)):
        _repo.set_preference(acc, row["guid"], consent=CONSENT_GRANTED, opted_out=False, scope=scope)
        count += 1
    _repo.activity(acc, "INFO", "consent", "own contacts granted by explicit user action: %d" % count)
    return {"granted": count, "scope": scope}


def m_rate_limit_resolve(a):
    acc = _check_acc(a["account"])
    campaign_hash = a.get("campaign_hash")
    contact_guid = a.get("contact_guid")
    kind = a.get("kind")
    count = _engine.rate.resolve(
        acc, a.get("evidence", ""), a.get("scope"),
        campaign_hash=campaign_hash, contact_guid=contact_guid, kind=kind)
    recovery = None
    if campaign_hash is not None and contact_guid is not None and kind is not None:
        recovery = _repo.db.get("rate_limit_recoveries", {
            "account": acc, "contact_guid": contact_guid,
            "campaign_hash": campaign_hash, "kind": kind})
    return {"resolved": count, "recovery_recorded": recovery is not None}


def m_queue(a):
    acc = _check_acc(a["account"]) if a.get("account") else None
    sql = """SELECT q.account,q.contact_guid,q.campaign_hash,q.kind,q.status,q.eligible,
             q.locked_by,q.updated_at,d.state,d.evidence,d.message_id
             FROM processing_queue q LEFT JOIN delivery_states d
             ON d.account=q.account AND d.contact_guid=q.contact_guid
             AND d.campaign_hash=q.campaign_hash AND d.kind=q.kind"""
    params = []
    if acc:
        sql += " WHERE q.account=?"
        params.append(acc)
    sql += " ORDER BY q.updated_at DESC LIMIT 200"
    return {"items": [dict(r) for r in _repo.db.query(sql, tuple(params))]}


def m_operations(a):
    """Real per-operation dashboard rows with separate error evidence."""
    acc = _check_acc(a["account"]) if a.get("account") else None
    sql = """SELECT q.account,q.contact_guid,q.campaign_hash,q.kind,q.status AS queue_status,
             q.eligible,q.locked_by,q.updated_at,d.state,d.evidence,d.message_id,
             d.conversation_id,d.request_id,d.attempt_count
             FROM processing_queue q LEFT JOIN delivery_states d
             ON d.account=q.account AND d.contact_guid=q.contact_guid
             AND d.campaign_hash=q.campaign_hash AND d.kind=q.kind"""
    params = []
    if acc:
        sql += " WHERE q.account=?"
        params.append(acc)
    sql += " ORDER BY q.updated_at DESC,q.id DESC LIMIT 200"
    items = []
    for row in _repo.db.query(sql, tuple(params)):
        item = dict(row)
        attempt = _repo.db.query_one(
            """SELECT * FROM message_attempts
            WHERE account=? AND contact_guid=? AND campaign_hash=? AND kind=?
            ORDER BY attempt_no DESC,attempt_id DESC LIMIT 1""",
            (item["account"], item["contact_guid"], item["campaign_hash"], item["kind"]))
        item["attempt"] = dict(attempt) if attempt else None
        item["attempt_id"] = int(attempt["attempt_id"]) if attempt else None
        item["errors"] = [dict(e) for e in _repo.db.query(
            """SELECT id,ts,code,message,status FROM error_logs
            WHERE account=? AND contact_guid=? AND campaign_hash=? AND kind=?
            ORDER BY ts DESC,id DESC LIMIT 5""",
            (item["account"], item["contact_guid"], item["campaign_hash"], item["kind"]))]
        items.append(item)
    return {"items": items}


def m_operation_detail(a):
    attempt_id = a.get("attempt_id")
    if not isinstance(attempt_id, int):
        raise ValueError("attempt_id is required")
    attempt = _repo.db.get("message_attempts", {"attempt_id": attempt_id})
    if attempt is None:
        raise RuntimeError("attempt not found")
    identity = (attempt["account"], attempt["contact_guid"], attempt["campaign_hash"], attempt["kind"])
    return {
        "attempt": dict(attempt),
        "attempts": [dict(r) for r in _repo.db.query(
            """SELECT * FROM message_attempts WHERE account=? AND contact_guid=?
               AND campaign_hash=? AND kind=? ORDER BY attempt_no,attempt_id""", identity)],
        "verifications": [dict(r) for r in _repo.db.query(
            """SELECT * FROM delivery_verifications WHERE account=? AND contact_guid=?
               AND campaign_hash=? AND kind=? ORDER BY id DESC""", identity)],
        "receipts": [dict(r) for r in _repo.db.query(
            """SELECT * FROM delivery_receipts WHERE account=? AND contact_guid=?
               AND campaign_hash=? AND kind=? ORDER BY id DESC""", identity)],
        "errors": [dict(r) for r in _repo.db.query(
            """SELECT * FROM error_logs WHERE account=? AND contact_guid=?
               AND campaign_hash=? AND kind=? ORDER BY ts DESC,id DESC""", identity)],
    }


async def _self_test_send(acc, verify=False):
    client = await _get_client(acc)
    me = await _me(client)
    guid = me["guid"]
    if not guid:
        raise RuntimeError("شناسه حساب نامشخص است")
    if verify:
        s = store.load_settings()
        text = _fill_slim(store.load_tpl(), {"phone": me["phone"], "first_name": me["first_name"]}, s["phone_fmt"])[0]
        if not fmt_phone(me["phone"]):
            text = store.load_tpl()
            for tok in PHONE_TOKENS:
                text = text.replace(tok, fmt_phone("09123456789", s["phone_fmt"]))
    else:
        text = store.load_msg()
    if not text.strip():
        raise ValueError("متن پیام خالی است")
    _repo.ensure_contact(acc, {"guid": guid, "first_name": me["first_name"],
                               "last_name": me["last_name"], "username": me["username"], "phone": me["phone"]})
    # Sending a test is itself an explicit user action; record consent for the
    # saved-messages recipient just as for any other explicitly reviewed send.
    _repo.set_preference(acc, guid, consent=CONSENT_GRANTED, scope="own_contacts")
    kind = KIND_VERIFY if verify else KIND_ANNOUNCE
    campaign_key = "self-test:" + message_key(acc + "\x1f" + text)
    _repo.prepare_job(acc, campaign_key, public_hash(text), kind, text, campaign_key,
                      "self test", [{"contact_guid": guid, "eligible": True,
                                     "payload": {"text": text, "name": "Saved Messages"}}])
    claimed = _repo.claim_next(acc, _repo.db.get("message_jobs", {
        "account": acc, "campaign_hash": campaign_key, "kind": kind})["job_id"], "self-test")
    if not claimed:
        raise RuntimeError("عملیات تست در صف ثبت نشد")
    returned = None
    error = None
    _repo.mark_attempt_started(claimed["attempt_id"])
    try:
        returned = await asyncio.wait_for(
            _engine._invoke(client, claimed,
                            on_request_sent=lambda: _repo.mark_attempt_sent(claimed["attempt_id"])),
            timeout=_engine.request_timeout)
        if returned is not None:
            _repo.mark_attempt_response(claimed["attempt_id"])
        verdict = classify_send_attempt(
            returned=returned, request_id=claimed["request_id"],
            expected_rnd=str(claimed.get("rnd") or ""), expected_contact_guid=claimed["contact_guid"])
    except Exception as exc:
        error = exc
        if _engine._has_response(exc):
            _repo.mark_attempt_response(claimed["attempt_id"])
        verdict = classify_send_attempt(
            error=exc, request_id=claimed["request_id"],
            expected_rnd=str(claimed.get("rnd") or ""), expected_contact_guid=claimed["contact_guid"])
    if verdict.state == DELIVERY_RATE_LIMITED or verdict.rate_limited:
        _engine.rate.record(acc, campaign_key, verdict, error,
                            contact_guid=claimed["contact_guid"], kind=claimed["kind"])
    _repo.complete_attempt(claimed["attempt_id"], verdict)
    _repo.finish_job(claimed["job_id"], "FINISHED" if verdict.is_sent else "STOPPED",
                     "" if verdict.is_sent else verdict.evidence)
    return verdict


def m_send_test(a):
    acc = _check_acc(a["account"])
    verdict = run_async(_self_test_send(acc, False), 90)
    return {"sent": verdict.is_sent, "state": verdict.state, "message_id": verdict.message_id,
            "evidence": verdict.evidence}


def m_send_verify_test(a):
    acc = _check_acc(a["account"])
    verdict = run_async(_self_test_send(acc, True), 90)
    return {"sent": verdict.is_sent, "state": verdict.state, "message_id": verdict.message_id,
            "evidence": verdict.evidence, "text": store.load_tpl()}


# ------------------------------------------------------------------ texts / settings / reports / tools
def m_get_texts(a):
    msg, tpl = store.load_msg(), store.load_tpl()
    return {"message": msg, "message_hash": public_hash(msg), "message_key": message_key(msg),
            "template": tpl, "template_hash": public_hash(tpl), "template_key": message_key(tpl),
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
    for k, v in (a.get("values") or {}).items():
        if k not in DEFAULTS:
            continue
        if k in ("profile", "order", "phone_fmt"):
            allowed = {"profile": set(PROFILES), "order": {"new", "old"}, "phone_fmt": {"09", "+98"}}[k]
            if str(v) not in allowed:
                raise ValueError("مقدار %s نامعتبر است" % k)
            s[k] = str(v)
        elif k in ("only_days", "max_per_run", "fail_streak", "report_every"):
            s[k] = max(0, int(v))
        elif k == "auto_slow":
            s[k] = bool(v)
    store.save_settings(s)
    return m_get_settings({})


def m_exclude(a):
    op = a.get("op", "list")
    if op == "add":
        import re
        items = [x for x in re.split(r"[,\s]+", a.get("value", "")) if x]
        for x in items:
            store.append_line("exclude.txt", x)
            low = x.lower()
            for row in _repo.db.query("SELECT account,guid,username,phone FROM contacts"):
                if low in (str(row["guid"]).lower(), str(row["username"] or "").lower(), str(row["phone"] or "").lower()):
                    _repo.set_preference(row["account"], row["guid"], consent=CONSENT_DENIED,
                                         opted_out=True, scope="exclude")
    elif op == "clear":
        try:
            os.remove(store.p("exclude.txt"))
        except OSError:
            pass
        for row in _repo.db.query("SELECT account,guid FROM recipient_preferences WHERE scope IN ('exclude','legacy-exclude')"):
            _repo.set_preference(row["account"], row["guid"], consent=CONSENT_UNKNOWN,
                                 opted_out=False, scope="")
    return {"items": [x for x in store.read_text("exclude.txt", "").splitlines() if x.strip()]}


def _campaign_rows(acc, kind):
    rows = _repo.db.query(
        """SELECT c.*,ca.status AS account_status FROM campaigns c
        JOIN campaign_accounts ca ON ca.campaign_id=c.campaign_id
        WHERE ca.account=? AND c.kind=? ORDER BY c.updated_at DESC""", (acc, kind))
    out = []
    for c in rows:
        counts = {r["state"]: int(r["n"]) for r in _repo.db.query(
            "SELECT state,COUNT(*) AS n FROM delivery_states WHERE account=? AND campaign_hash=? AND kind=? GROUP BY state",
            (acc, c["campaign_key"], kind))}
        recorded = sum(counts.values())
        out.append({"hash": c["hash"], "campaign_key": c["campaign_key"], "preview": c["preview"] or "",
                    "count": counts.get(DELIVERY_CONFIRMED_SENT, 0), "recorded": recorded,
                    "ok": counts.get(DELIVERY_CONFIRMED_SENT, 0), "fail": counts.get(DELIVERY_CONFIRMED_FAILED, 0),
                    "unknown": counts.get(DELIVERY_UNKNOWN, 0), "rate_limited": counts.get(DELIVERY_RATE_LIMITED, 0),
                    "status": c["account_status"] or c["status"],
                    "file": store.sent_name(acc, store.load_msg()) if kind == KIND_ANNOUNCE else store.ver_name(acc, store.load_tpl())})
    return out


def m_campaigns(a):
    acc = _check_acc(a["account"])
    op = a.get("op", "list")
    if op in ("archive", "unarchive", "delete_sent", "delete_ver"):
        # The old delete_* method names remain as compatibility aliases, but
        # their semantics are archival: receipts and delivery states survive.
        kind = a.get("kind") or (KIND_VERIFY if op == "delete_ver" else KIND_ANNOUNCE)
        if kind not in (KIND_ANNOUNCE, KIND_VERIFY):
            raise ValueError("invalid campaign kind")
        target = a.get("hash") or a.get("campaign_key")
        if not target:
            raise ValueError("campaign hash is required")
        rows = _repo.db.query("SELECT campaign_key FROM campaigns WHERE kind=? AND (campaign_key=? OR hash=?)", (kind, target, target))
        if not rows:
            raise RuntimeError("campaign not found")
        status = "active" if op == "unarchive" else "archived"
        if len({row["campaign_key"] for row in rows}) > 1:
            raise RuntimeError("ambiguous legacy campaign hash; refusing to archive multiple campaigns")
        with _repo.db.transaction():
            for row in rows:
                key = row["campaign_key"]
                if status == "archived":
                    active = _repo.db.query_one(
                        "SELECT 1 FROM message_jobs WHERE campaign_hash=? AND status IN ('RUNNING','STOPPING') LIMIT 1",
                        (key,))
                    if active:
                        raise RuntimeError("cancel the active campaign before archiving it")
                _repo.db.execute("UPDATE campaigns SET status=?,updated_at=? WHERE campaign_key=?", (status, now_s(), key))
                # Campaign status is shared by all accounts.  Do not leave another
                # account with a queued operation that can bypass the archive.
                _repo.db.execute("UPDATE campaign_accounts SET status=?,updated_at=? WHERE campaign_id=(SELECT campaign_id FROM campaigns WHERE campaign_key=?)",
                                 ("pending" if status == "active" else "archived", now_s(), key))
                if status == "archived":
                    # Only queued work is held.  DONE/FAILED/UNKNOWN/RATE_LIMITED
                    # statuses and all receipt/verification evidence remain intact.
                    _repo.db.execute("UPDATE processing_queue SET status='HOLD',eligible=0,updated_at=? WHERE campaign_hash=? AND status='QUEUED'",
                                     (now_s(), key))
        _repo.activity(acc, "INFO" if status == "active" else "WARN", "campaign",
                       "%s campaign=%s; receipts preserved" % (status, target))
    return {"campaigns": _campaign_rows(acc, KIND_ANNOUNCE),
            "verify": _campaign_rows(acc, KIND_VERIFY)}


def m_report(a):
    data = _repo.report()
    msg = store.load_msg()
    for p in data["per_account"]:
        p["sent_current"] = int(_repo.db.query_one(
            "SELECT COUNT(*) AS n FROM delivery_states WHERE account=? AND campaign_hash=? AND kind='announce' AND state='CONFIRMED_SENT'",
            (p["account"], message_key(msg)))["n"])
    # The bridge applies field-aware redaction to errors, history and
    # per-account diagnostics; do not truncate them here a second time.
    data.update({"message_hash": public_hash(msg), "message_key": message_key(msg), "version": VERSION})
    return data


def m_clear_history(a):
    # Clear logs only; delivery states, receipts and checkpoints are permanent.
    _repo.db.execute("DELETE FROM activity_logs")
    _repo.db.execute("DELETE FROM error_logs")
    for name in ("history.txt", "ops.jsonl"):
        try:
            os.remove(store.p(name))
        except OSError:
            pass
    return {"cleared": True, "delivery_states_preserved": True}


_BACKUP = ("message.txt", "verify_template.txt", "settings.json", "history.txt", "campaigns.json",
           "state.json", "exclude.txt", "ops.jsonl", "message_versions.json", "accounts.json",
           "VERSIONS.txt", "shad.db")


def m_backup_create(a):
    import shutil
    result = backup_data_dir(store.ROOT, "manual")
    dest = a.get("dest")
    if dest and os.path.abspath(dest) != os.path.abspath(result["path"]):
        os.makedirs(os.path.dirname(os.path.abspath(dest)) or ".", exist_ok=True)
        shutil.copyfile(result["path"], dest)
        result["path"] = dest
    result["note"] = "نشست‌های ورود و secretها در بکاپ نیستند."
    return result


def _restore_member_name(name):
    """Return True only for a safe, flat backup member name."""
    if not isinstance(name, str) or not name or "\x00" in name:
        return False
    if name in (".", "..") or os.path.isabs(name) or "/" in name or "\\" in name:
        return False
    if ".." in name.split("/"):
        return False
    if not _safe_backup_name(name):
        return False
    if name in _BACKUP:
        return True
    if re.fullmatch(r"contacts_[A-Za-z0-9_-]+\.json", name):
        return True
    if re.fullmatch(r"(?:sent|ver)_[A-Za-z0-9_-]+_[0-9a-fA-F]{8}\.txt", name):
        return True
    return False


def _restore_manifest(z, members):
    """Validate manifest hashes when a manifest is present."""
    if "manifest.json" not in z.namelist():
        return
    try:
        manifest = json.loads(z.read("manifest.json").decode("utf-8"))
        entries = manifest["files"]
        if not isinstance(entries, list):
            raise ValueError("invalid backup manifest")
        listed = {}
        for entry in entries:
            name = entry["name"]
            if name in listed or not _restore_member_name(name):
                raise ValueError("unsafe or duplicate backup manifest entry")
            listed[name] = entry
        if set(listed) != set(members):
            raise ValueError("backup manifest does not match archive contents")
        for name, entry in listed.items():
            data = z.read(name)
            if hashlib.sha256(data).hexdigest() != entry["sha256"]:
                raise ValueError("backup hash mismatch: " + name)
            if int(entry["size"]) != len(data):
                raise ValueError("backup size mismatch: " + name)
    except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        raise ValueError("invalid or unsafe backup manifest") from exc


def m_backup_restore(a):
    import shutil
    import tempfile
    if _engine.active_run is not None and not _engine.active_run.done:
        raise RuntimeError("در حین ارسال، بازیابی دیتابیس مجاز نیست")
    src = a.get("src")
    if not src or not os.path.isfile(src):
        raise ValueError("فایل بکاپ پیدا نشد")
    count = 0
    with tempfile.TemporaryDirectory(prefix="xart-restore-") as tmp:
        staged = {}
        with zipfile.ZipFile(src) as z:
            if z.testzip():
                raise ValueError("backup CRC validation failed")
            infos = [i for i in z.infolist() if not i.is_dir() and i.filename != "manifest.json"]
            if len(infos) > 10000:
                raise ValueError("backup contains too many files")
            for info in infos:
                name = info.filename
                if not _restore_member_name(name):
                    raise ValueError("unsafe or unsupported backup member")
                if name in staged:
                    raise ValueError("duplicate backup member")
                if info.file_size > 512 * 1024 * 1024:
                    raise ValueError("backup member is too large")
                target = os.path.join(tmp, name)
                with z.open(info) as source, open(target, "wb") as out:
                    shutil.copyfileobj(source, out)
                staged[name] = target
            _restore_manifest(z, set(staged))
        if not staged:
            raise ValueError("backup contains no restorable files")
        db_snapshot = staged.get("shad.db")
        if db_snapshot:
            # Validate the SQLite image before touching the live database.
            probe = sqlite3.connect(db_snapshot)
            try:
                result = probe.execute("PRAGMA integrity_check").fetchone()
                if not result or result[0] != "ok":
                    raise ValueError("SQLite backup integrity check failed")
            finally:
                probe.close()
        # This is a real, verified backup of the current data directory.  It is
        # taken only after the incoming archive has passed all validation.
        pre_restore = backup_data_dir(store.ROOT, "pre_restore")
        for name, source in staged.items():
            if name == "shad.db":
                continue
            target = store.p(name)
            with open(source, "rb") as src_file, open(target + ".restore", "wb") as out:
                shutil.copyfileobj(src_file, out)
            os.replace(target + ".restore", target)
            count += 1
        if db_snapshot:
            _db.restore_from(db_snapshot)
            _repo.recover_interrupted()
            count += 1
        with _prepared_lock:
            _prepared.clear()
    return {"files": count, "backup_created": True, "database_restored": bool(db_snapshot),
            "pre_restore_backup": pre_restore["path"], "pre_restore_sha256": pre_restore["sha256"]}


def _safe_backup_name(name):
    low = name.lower()
    return not any(x in low for x in ("password", "private_key", "secret", "token", "auth", ".max", ".session"))


async def _dcs_probe():
    import aiohttp
    t0 = time.time()
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=12)) as s:
        async with s.get(DCS_URL) as r:
            body = await r.read()
            return {"status": r.status, "ms": int((time.time() - t0) * 1000), "bytes": len(body)}


def m_diagnostics(a):
    out = {"app": VERSION, "python": sys.version.split()[0], "platform": PLATFORM, "api": API_VERSION,
           "sessions": len([f for f in os.listdir(sessions_dir())]) if os.path.isdir(sessions_dir()) else 0,
           "database": os.path.basename(_db.path) if _db else "", "schema_version": SCHEMA_VERSION}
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
    if a.get("probe") is True:
        # A network probe is explicit user action (Settings or the connection
        # island), never an implicit consequence of opening the app.
        try:
            out["dcs"] = run_async(_dcs_probe(), 20)
        except Exception as e:
            out["dcs"] = {"error": friendly_error(e)}
    else:
        out["dcs"] = {"status": "not_requested"}
    if _repo:
        out["queue"] = _repo.report()["queue"]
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
            try:
                sig = str(inspect.signature(getattr(Shad, n)))
            except Exception:
                sig = "(?)"
            res.append(n + sig)
    return {"methods": res}


async def _shutdown_engine():
    await _engine.shutdown()
    for acc in list(_clients):
        await _drop_client(acc)


def m_shutdown(a):
    run_async(_shutdown_engine(), 20)
    return {}


# ------------------------------------------------------------------ dispatcher
def call(method, args_json="{}"):
    try:
        a = json.loads(args_json or "{}")
        fn = globals().get("m_" + method)
        if fn is None or not callable(fn):
            safe_method = redact_public_text(method, mask_phone=True, mask_tokens=True)
            return json.dumps({"ok": False, "error": "متد ناشناخته: " + safe_method, "code": "NO_METHOD"},
                              ensure_ascii=False)
        data = fn(a)
        safe_data = public_data(data, allow_preview_token=(method == "job_prepare"))
        return json.dumps({"ok": True, "data": safe_data}, ensure_ascii=False)
    except Exception as e:
        code = type(e).__name__
        safe_error = redact_public_text(friendly_error(e), mask_phone=True, mask_tokens=True)
        return json.dumps({"ok": False, "error": safe_error, "code": code}, ensure_ascii=False)
