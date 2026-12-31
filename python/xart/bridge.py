"""
xArt Shad bridge: the only module Kotlin/Flutter talks to.
Entry point:  call(method: str, args_json: str) -> str (JSON)
Every result is  {"ok": true, "data": ...}  or  {"ok": false, "error": "...", "code": "..."}.
No secret (code / password / auth / private key) is stored in logs or returned.
"""
import asyncio, builtins, json, os, queue, random, shutil, sys, threading, time, traceback, uuid, zipfile, glob

from . import store, VERSION
from . import limits as limits_engine
from .util import *

PLATFORM = "shad_android"
API_VERSION = 6
DCS_URL = "https://shgetdcmess.iranlms.ir/"

_state = {"home": None, "data": None, "ready": False}
LOOP = None
_clients = {}          # acc -> client
_locks = {}            # acc -> asyncio.Lock (created in LOOP)
_logins = {}           # acc -> LoginSession
_job = None            # current JobState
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
    home = _state.get("home")
    if not home:
        return ""
    return os.path.join(home, ".darkob", "sessions")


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
        "avatar": str(g(u, "avatar_thumbnail", "") or ""),
        "verified": bool(g(u, "is_verified", False)),
        "deleted": bool(g(u, "is_deleted", False)),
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
            await c.send_message(guid, text)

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
                text = tpl
                for tok in PHONE_TOKENS:
                    text = text.replace(tok, fmt_phone("09123456789", s["phone_fmt"]))
            await c.send_message(g(u, "user_guid"), text)
            return text

    text = run_async(go(), 60)
    _record(acc, "verify_test", True)
    return {"sent": True, "text": text}


# ------------------------------------------------------------------ broadcast jobs
class JobState:
    def __init__(self, plan):
        self.plan = plan                      # list of {acc, kind, items:[(guid,text)], done_file, tag}
        self.status = "running"               # running|stopping|finished|stopped|error
        self.acc_index = 0
        self.cur_acc = ""
        self.cur_tag = ""
        self.total = sum(len(p["items"]) for p in plan)
        self.ok = self.fail = self.processed = 0
        self.skip = 0                          # duplicates refused by the ledger
        self.reason = ""
        self.t0 = time.time()
        self.stop = False
        self.log = []
        self.profile = ""
        self.last_error = ""
        self.op_id = uuid.uuid4().hex          # unique id of this operation
        self.op_ids = {}                        # account -> operation id

    def add_log(self, s):
        self.log.append("%s %s" % (time.strftime("%H:%M:%S"), redact(s, 200)))
        self.log = self.log[-80:]

    def snapshot(self):
        el = max(time.time() - self.t0, 0.1)
        rate = self.processed / el
        left = self.total - self.processed
        eta = int(left / rate / 60) + 1 if rate > 0 and left > 0 and self.status == "running" else 0
        return {"status": self.status, "total": self.total, "ok": self.ok, "fail": self.fail,
                "processed": self.processed, "left": max(left, 0), "rate": round(rate, 2), "eta_min": eta,
                "acc": self.cur_acc, "acc_index": self.acc_index, "acc_count": len(self.plan),
                "tag": self.cur_tag, "reason": self.reason, "profile": self.profile,
                "log": self.log[-25:], "last_error": self.last_error,
                "op_id": self.op_id, "skipped": self.skip}


def _select_targets(users, s, use_filter=True, order=None):
    out = list(users)
    days = int(s.get("only_days", 0) or 0)
    if use_filter and days > 0:
        lim = int(time.time()) - days * 86400
        out = [u for u in out if u["last_online"] >= lim]
    mode = order or s["order"]
    if mode in ("new", "newest"):
        out.sort(key=lambda u: u["last_online"], reverse=True)
    elif mode in ("old", "oldest"):
        out.sort(key=lambda u: (u["last_online"] == 0, u["last_online"]))
    elif mode == "no_chat":
        out.sort(key=lambda u: (u["last_online"] != 0, u["last_online"]))
    elif mode == "random":
        random.shuffle(out)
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


def _apply_db_filter(acc, kind, plan, mode):
    """Restrict a prepared plan with one of the four DB-backed filters."""
    if not mode or mode == "all":
        return plan
    db = _get_db()
    guids = [g for g, _ in plan["items"]]
    main_body = store.load_msg()
    verify_body = store.load_tpl()
    kept, removed, missing_phone = db.audience_filter(acc, mode, guids, main_body, verify_body)
    keep = set(kept)
    items = [(g, t) for g, t in plan["items"] if g in keep]
    info = dict(plan.get("info") or {})
    info["filter"] = mode
    info["filter_removed"] = removed
    info["filter_missing_phone"] = len(missing_phone)
    info["this_run"] = len(items)
    out = dict(plan)
    out["items"] = items
    out["info"] = info
    names = []
    for g, _ in items:
        names.append(plan["names"][guids.index(g)] if g in guids and guids.index(g) < len(plan["names"]) else "")
    out["names"] = names
    return out


def _build_plan_for(acc, kind, limit, audience_hashes, users, order=None):
    s = store.load_settings()
    ex = store.load_exclude()
    style = s["phone_fmt"]
    active = [u for u in users if not u["deleted"]]
    targets = _select_targets(active, s, use_filter=(kind == "announce"), order=order)
    kept = [u for u in targets if not store.is_excluded(u, ex)]
    n_ex = len(targets) - len(kept)
    cap = int(s.get("max_per_run", 0) or 0)
    info = {"acc": acc, "contacts": len(active), "excluded": n_ex}

    if kind == "announce":
        msg = store.load_msg()
        h = store.campaign_register(msg)
        done_file = store.sent_name(acc, msg)
        done = store.read_set(done_file)
        todo = [u for u in kept if u["guid"] not in done]
        info.update(already=len(kept) - len(todo), remaining=len(todo), tag="matn=%s" % h, hash=h)
        text_for = lambda u: _fill_slim(msg, u, style)[0]
    else:
        tpl = store.load_tpl()
        done_file = store.ver_name(acc, tpl)
        done = store.read_set(done_file)
        got = None
        if audience_hashes:
            got = set()
            for h, f in store.sent_files(acc):
                if h in audience_hashes or "all" in audience_hashes:
                    got |= store.read_set(f)
        targets_v = [u for u in kept if (got is None or u["guid"] in got)]
        todo, nophone, asked = [], 0, 0
        for u in targets_v:
            if u["guid"] in done:
                asked += 1; continue
            if not fmt_phone(u.get("phone")):
                nophone += 1; continue
            todo.append(u)
        info.update(already=asked, remaining=len(todo), nophone=nophone, tag="tayid=%s" % md5_8(tpl))
        text_for = lambda u: _fill_slim(tpl, u, style)[0]

    k = len(todo)
    if limit and int(limit) > 0:
        k = min(k, int(limit))
    if cap > 0:
        k = min(k, cap)
    todo = todo[:k]
    items = [(u["guid"], text_for(u)) for u in todo]
    info["this_run"] = len(items)
    return {"acc": acc, "kind": kind, "items": items, "done_file": done_file,
            "tag": info.get("tag", ""), "names": [uname_slim(u) for u in todo], "info": info,
            "hash": info.get("hash")}


def uname_slim(u):
    n = ("%s %s" % (u.get("first_name", ""), u.get("last_name", ""))).strip()
    return n or "(بدون نام)"


_prepared = {}


def m_job_prepare(a):
    """Builds the plan from the CACHED contacts of each account (refresh them first in the UI)."""
    kind = a.get("kind", "announce")
    if kind not in ("announce", "verify"):
        raise ValueError("نوع عملیات نامعتبر")
    accounts = [_check_acc(x) for x in a["accounts"]]
    if not accounts:
        raise ValueError("حداقل یک حساب انتخاب کنید.")
    plans, infos = [], []
    for acc in accounts:
        c = store.jload("contacts_%s.json" % acc, None)
        if not c:
            raise RuntimeError("مخاطبین حساب %s هنوز همگام‌سازی نشده‌اند؛ ابتدا از صفحه مخاطبین بروزرسانی کنید." % acc)
        plan = _build_plan_for(acc, kind, a.get("limit", 0), set(a.get("audience", [])), c["users"],
                               order=str(a.get("order") or ""))
        plan = _apply_db_filter(acc, kind, plan, str(a.get("filter") or "all"))
        if plan["info"].get("filter") and plan["info"]["filter"] != "all":
            _get_db().add_audit("audience_filter",
                                "account=%s mode=%s kept=%d removed=%d" % (
                                    acc, plan["info"]["filter"], len(plan["items"]),
                                    plan["info"].get("filter_removed", 0)), account=acc)
        plans.append(plan); infos.append(plan["info"])
    token = "p%d" % int(time.time() * 1000)
    _prepared.clear()
    _prepared[token] = plans
    s = store.load_settings()
    first = plans[0]
    sample = [{"name": nm, "text": t} for nm, (gd, t) in list(zip(first["names"], first["items"]))[:5]]
    _, conc, dl = PROFILES[s["profile"]]
    est = int(sum(len(p["items"]) for p in plans) * ((dl[0] + dl[1]) / 2.0) / conc / 60) + 1
    return {"token": token, "infos": infos, "total": sum(len(p["items"]) for p in plans), "est_min": est,
            "profile": PROFILES[s["profile"]][0], "profile_id": s["profile"],
            "sample": sample, "message": store.load_msg() if kind == "announce" else store.load_tpl()}


def m_job_start(a):
    global _job
    if _job is not None and _job.status in ("running", "stopping"):
        raise RuntimeError("یک عملیات ارسال در حال اجراست.")
    plans = _prepared.pop(a["token"], None)
    if plans is None:
        raise RuntimeError("پیش‌نمایش منقضی شده؛ دوباره آماده‌سازی کنید.")
    plans = [p for p in plans if p["items"]]
    if not plans:
        raise RuntimeError("چیزی برای ارسال نیست.")
    # Official-limits gate: a restricted account may never start sending.
    db = _get_db()
    for p_ in plans:
        cap = limits_engine.capacity(db, p_["acc"], requested=len(p_["items"]))
        if cap["blocked"]:
            db.add_audit("job_blocked_limit",
                         "account=%s reason=%s wait=%ss" % (p_["acc"], cap["reason"], cap["wait_remaining_s"]),
                         account=p_["acc"])
            raise RuntimeError(limits_engine.explain(cap, store.load_settings().get("lang", "fa")))
    _job = JobState(plans)
    job = _job
    job.profile = PROFILES[store.load_settings()["profile"]][0]
    for p_ in plans:
        key = "%s|%s|%s" % (p_["acc"], p_.get("kind", "main"), p_.get("hash", ""))
        reg = db.start_operation("%s-%s" % (job.op_id, p_["acc"]), "announce",
                                 p_["acc"], key, total=len(p_["items"]))
        if not reg["started"]:
            db.add_audit("job_refused_concurrent",
                         "account=%s key=%s" % (p_["acc"], key), account=p_["acc"])
            _job = None
            raise RuntimeError("یک عملیات دیگر روی همین کمپین در حال اجراست؛ ابتدا آن را تمام یا لغو کنید.")
        job.op_ids[p_["acc"]] = "%s-%s" % (job.op_id, p_["acc"])
    for p_ in plans:
        db.add_audit("job_started",
                     "account=%s kind=%s count=%d" % (p_["acc"], p_.get("kind", "main"), len(p_["items"])),
                     account=p_["acc"])
    asyncio.run_coroutine_threadsafe(_run_job(job), LOOP)
    return {"started": True}


def m_job_status(a):
    if _job is None:
        return {"status": "idle"}
    return _job.snapshot()


def m_job_cancel(a):
    if _job is not None and _job.status == "running":
        _job.stop = True
        _job.status = "stopping"
        _job.reason = "لغو توسط شما"
        _job.add_log("لغو شد؛ پیام‌های در حال ارسال کامل می‌شوند…")
    return {}


async def _run_job(job):
    s = store.load_settings()
    try:
        for i, plan in enumerate(job.plan):
            if job.stop:
                break
            job.acc_index = i + 1
            job.cur_acc, job.cur_tag = plan["acc"], plan["tag"]
            job.add_log("حساب %s: %d پیام" % (plan["acc"], len(plan["items"])))
            async with _lock(plan["acc"]):
                try:
                    client = await _get_client(plan["acc"])
                except Exception as e:
                    job.last_error = friendly_error(e)
                    job.reason = job.last_error
                    job.add_log("خطا در اتصال: " + job.last_error)
                    job.stop = True
                    break
                await _run_send(job, client, plan, s)
                _finish_plan_op(job, plan, s)
            if i < len(job.plan) - 1 and not job.stop:
                job.add_log("۱۵ ثانیه تا حساب بعدی…")
                for _ in range(15):
                    if job.stop: break
                    await asyncio.sleep(1)
        job.status = "stopped" if job.stop else "finished"
    except Exception as e:
        job.status = "error"
        job.reason = friendly_error(e)
        job.add_log("خطای غیرمنتظره: " + job.reason)
    finally:
        # No operation may stay "running" after the job ends — otherwise the
        # partial unique index would block every future campaign.
        for p in job.plan:
            op = (getattr(job, "op_ids", None) or {}).get(p["acc"])
            if op and (db_op := _get_db().operation(op)) is not None and \
                    db_op["state"] in ("starting", "running", "stopping"):
                _get_db().finish_operation(
                    op, "cancelled" if job.stop else ("failed" if job.status == "error" else "done"),
                    job.reason)
        left = job.total - job.processed
        store.history_add("send ver=%s %s ok=%d fail=%d baghi=%d %s" %
                          (VERSION, ",".join(p["acc"] for p in job.plan), job.ok, job.fail, left, job.reason))
        for p in job.plan:
            if p.get("hash"):
                store.set_last_run(p["acc"], p["hash"], int(job.t0))


def _finish_plan_op(job, plan, s):
    op = (getattr(job, "op_ids", None) or {}).get(plan["acc"])
    if not op:
        return
    try:
        _get_db().update_operation(op, done=job.processed, ok=job.ok,
                                   failed=job.fail, skipped=job.skip,
                                   total=job.total)
    except Exception:
        pass


async def _run_send(job, client, plan, s):
    pname, conc, delay = PROFILES[s["profile"]]
    streak_max = max(1, int(s["fail_streak"]))
    auto_slow = bool(s["auto_slow"])
    db = _get_db()
    db_kind = "verify" if plan.get("kind") == "verify" else "main"
    q = asyncio.Queue()
    for it in plan["items"]:
        q.put_nowait(it)
    st = {"streak": 0, "slow": 1.0}
    sf = open(store.p(plan["done_file"]), "a", encoding="utf-8")

    async def worker():
        while not job.stop:
            try:
                guid, text = q.get_nowait()
            except asyncio.QueueEmpty:
                return
            # Per-contact delivery engine: the claim decides who may be sent to.
            # Without it a restart could send twice; with it the database says no.
            dl = plan.get("delivery")
            if dl:
                try:
                    from . import delivery as _dl
                    dl_op = (getattr(job, "op_ids", None) or {}).get(plan["acc"], "")
                    ok, row, why = _dl.claim(db, dl["campaign_id"], dl["kind"], str(guid), dl_op)
                    if not ok:
                        job.skip += 1
                        job.processed += 1
                        job.add_log("موتور ارسال نپذیرفت: %s" % why)
                        continue
                except Exception as e:
                    job.fail += 1
                    job.processed += 1
                    job.last_error = "engine: %s" % friendly_error(e)
                    job.add_log(job.last_error)
                    continue
            # Cross-account Smart Duplicate Intelligence gate before EVERY send
            try:
                chk = db.batch_classify_cross_account(plan["acc"], db_kind, text, [str(guid)])
                if chk["sent_by_current"] or chk["sent_by_other"] or chk["unknown"]:
                    job.skip += 1
                    job.processed += 1
                    continue
            except Exception:
                pass
            # Idempotency claim: one PRIMARY KEY insert decides who may send.
            # Two workers, a retried callback or a second queue lose here.
            op_ids = getattr(job, "op_ids", None) or {}
            op_id = op_ids.get(plan["acc"], getattr(job, "op_id", ""))
            try:
                allowed, ledger = db.reserve_send(plan["acc"], db_kind, text,
                                                  str(guid), operation_id=op_id,
                                                  allow_failed=True)
            except Exception as e:
                job.fail += 1
                job.last_error = "ledger: %s" % friendly_error(e)
                job.add_log("خطای دفترچه ارسال: " + job.last_error)
                job.processed += 1
                continue
            if not allowed:
                job.skip += 1
                job.processed += 1
                job.add_log("تکراری رد شد (%s)" % ((ledger or {}).get("state", "?")))
                continue
            try:
                resp = await client.send_message(guid, text)
                msg_id = ""
                if isinstance(resp, dict):
                    msg_id = str(resp.get("message_id") or resp.get("id") or "")
                job.ok += 1
                st["streak"] = 0
                st["slow"] = max(1.0, st["slow"] * 0.97)
                sf.write(guid + "\n"); sf.flush()
                _record(plan["acc"], plan["kind"], True)
                try:
                    db.record_send_result(plan["acc"], str(guid), db_kind, text, "sent", server_message_id=msg_id)
                    db.finalize_send(plan["acc"], db_kind, text, str(guid), "sent",
                                     server_message_id=msg_id)
                except Exception:
                    pass
                _dl_finish(db, plan, guid, "sent", msg_id, "")
            except asyncio.TimeoutError as e:
                job.fail += 1
                st["streak"] += 1
                job.last_error = "Timeout: " + friendly_error(e)
                _record(plan["acc"], plan["kind"], False, err=job.last_error)
                try:
                    limits_engine.record_error(db, plan["acc"], job.last_error, "send:%s" % db_kind)
                except Exception:
                    pass
                try:
                    db.record_send_result(plan["acc"], str(guid), db_kind, text, "unknown", error=job.last_error)
                    db.finalize_send(plan["acc"], db_kind, text, str(guid), "unknown",
                                     error=job.last_error)
                except Exception:
                    pass
                _dl_finish(db, plan, guid, "unknown", "", job.last_error)
                job.add_log("نامشخص (Timeout): " + job.last_error)
            except Exception as e:
                job.fail += 1
                st["streak"] += 1
                job.last_error = friendly_error(e)
                _record(plan["acc"], plan["kind"], False, err=job.last_error)
                try:
                    db.record_send_result(plan["acc"], str(guid), db_kind, text, "failed", error=job.last_error)
                    db.finalize_send(plan["acc"], db_kind, text, str(guid), "failed",
                                     error=job.last_error)
                except Exception:
                    pass
                low = (job.last_error or "").lower()
                _dl_finish(db, plan, guid,
                           "restricted" if any(t in low for t in ("flood", "limit", "restricted", "too many"))
                           else "failed", "", job.last_error)
                job.add_log("خطا: " + job.last_error)
                info = None
                try:
                    info = limits_engine.record_error(db, plan["acc"], job.last_error, "send:%s" % db_kind)
                except Exception:
                    info = None
                if is_restriction(e):
                    job.stop = True
                    lang = store.load_settings().get("lang", "fa")
                    if info and info.get("restricted"):
                        job.reason = limits_engine.explain(info, lang)
                    else:
                        job.reason = "محدودیت یا مشکل احراز هویت: " + job.last_error
                    job.processed += 1
                    return
                if auto_slow:
                    st["slow"] = min(4.0, st["slow"] * 1.5)
                if st["streak"] >= streak_max:
                    job.stop = True
                    job.reason = "خطاهای پشت‌سرهم"
                    job.processed += 1
                    return
                await asyncio.sleep(10)
            job.processed += 1
            await asyncio.sleep(random.uniform(*delay) * st["slow"])

    try:
        await asyncio.gather(*[worker() for _ in range(conc)])
    finally:
        sf.close()
        job.add_log("حساب %s تمام شد" % plan["acc"])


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
    for k, v in a["values"].items():
        if k in DEFAULTS:
            s[k] = v
    store.save_settings(s)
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
        for h, f in store.sent_files(acc):
            if h == a["hash"]:
                os.remove(store.p(f))
    elif op == "delete_ver":
        for h, f in store.ver_files(acc):
            os.remove(store.p(f))
    return {"campaigns": store.account_campaigns(acc),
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
        per.append({"account": acc, "sent_current": store.count_lines(store.sent_name(acc, msg)),
                    "campaigns": len(store.sent_files(acc)), **accs.get(acc, {"ok": 0, "fail": 0})})
    pending = 0
    if _job is not None and _job.status in ("running", "stopping"):
        pending = max(_job.total - _job.processed, 0)
    errors = [r for r in ops if not r["ok"]][-20:]
    return {"ok": sum(1 for r in ops if r["ok"]), "fail": sum(1 for r in ops if not r["ok"]),
            "pending": pending, "per_account": per, "errors": errors[::-1],
            "history": store.history_tail(60)[::-1], "recent": ops[-30:][::-1],
            "message_hash": md5_8(msg), "version": VERSION}


def m_clear_history(a):
    for n in ("history.txt", "ops.jsonl"):
        try: os.remove(store.p(n))
        except OSError: pass
    return {}


_BACKUP = ("message.txt", "verify_template.txt", "settings.json", "history.txt", "campaigns.json",
           "state.json", "exclude.txt", "ops.jsonl", "message_versions.json", "accounts.json")


_BACKUP_MANIFEST = "backup_manifest.json"


def _sha256_path(path):
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def m_backup_create(a):
    """Create a backup that carries a manifest, so a restore can be checked.

    The manifest records when it was made, the app version, and each file's
    hash, size and line count. Without it a restore cannot tell a newer success
    from an older state — so a legacy zip is refused instead of trusted.
    """
    import re, json as _json
    dest = a["dest"]
    files = {}
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(os.listdir(store.ROOT)):
            if not (f in _BACKUP or re.match(r"^(sent|ver)_.+\.txt$", f)):
                continue
            path = store.p(f)
            if not os.path.isfile(path):
                continue
            with open(path, "rb") as fh:
                data = fh.read()
            z.writestr(f, data)
            files[f] = {"sha256": _sha256_path(path), "bytes": len(data),
                        "lines": len([ln for ln in data.decode("utf-8", "ignore").splitlines() if ln.strip()])}
        z.writestr(_BACKUP_MANIFEST, _json.dumps({
            "app": VERSION, "api": API_VERSION, "created_at": int(time.time()),
            "files": files, "kind": "xart-backup",
        }, ensure_ascii=False))
    return {"files": len(files), "path": dest, "manifest": True,
            "note": "نشست‌های ورود در بکاپ نیستند."}


def m_backup_inspect(a):
    """What a backup contains and whether it is safe to restore — before restoring."""
    import json as _json
    src = str(a.get("src") or "")
    if not src or not os.path.isfile(src):
        raise ValueError("فایل بکاپ پیدا نشد.")
    with zipfile.ZipFile(src) as z:
        names = [n for n in z.namelist() if "/" not in n and "\\" not in n and ".." not in n]
        man = {}
        if _BACKUP_MANIFEST in names:
            try:
                man = _json.loads(z.read(_BACKUP_MANIFEST).decode("utf-8"))
            except Exception:
                man = {}
    age = int(time.time()) - int(man.get("created_at") or 0) if man.get("created_at") else None
    return {"path": src, "has_manifest": bool(man), "app": man.get("app", ""),
            "created_at": man.get("created_at", 0), "age_seconds": age,
            "files": sorted(man.get("files", {}).keys()) if man else names,
            "compatible": bool(man) and str(man.get("app", "")).split(".")[0] == VERSION.split(".")[0]}


def m_backup_restore(a):
    """Restore without ever destroying a newer success.

    Rules:
      * a zip without a manifest is refused (legacy backups cannot be checked),
        unless the caller explicitly passes force=True;
      * an incompatible app version is refused unless force=True;
      * sent/ver lists are merged by union — a line that is already present is
        never lost, and a duplicate is never written twice;
      * a plain file (settings, texts, history) is only replaced when the backup
        is newer than the file on disk and the content really differs;
      * every difference is reported back.
    """
    import re, json as _json
    src = str(a.get("src") or "")
    if not src or not os.path.isfile(src):
        raise ValueError("فایل بکاپ پیدا نشد.")
    force = bool(a.get("force"))
    restored, merged, kept, differences = [], [], [], []
    with zipfile.ZipFile(src) as z:
        names = [n for n in z.namelist() if "/" not in n and "\\" not in n and ".." not in n]
        man = {}
        if _BACKUP_MANIFEST in names:
            try:
                man = _json.loads(z.read(_BACKUP_MANIFEST).decode("utf-8"))
            except Exception:
                man = {}
        if not man and not force:
            return {"restored": 0, "merged": 0, "kept": 0, "refused": "no_manifest",
                    "differences": [],
                    "message": "این بکاپ قدیمی است و فهرست ندارد؛ بازیابی انجام نشد. "
                               "برای اجبار، گزینهٔ force را فعال کن."}
        if man and str(man.get("app", "")).split(".")[0] != VERSION.split(".")[0] and not force:
            return {"restored": 0, "merged": 0, "kept": 0, "refused": "version_mismatch",
                    "backup_version": man.get("app", ""), "app_version": VERSION,
                    "differences": [],
                    "message": "نسخهٔ بکاپ با برنامه هم‌خوان نیست؛ بازیابی انجام نشد."}
        made = int(man.get("created_at") or 0)
        for name in names:
            if not (name in _BACKUP or re.match(r"^(sent|ver)_.+\.txt$", name)):
                continue
            incoming = z.read(name)
            target = store.p(name)
            is_list = bool(re.match(r"^(sent|ver)_.+\.txt$", name))
            if is_list:
                cur = []
                if os.path.isfile(target):
                    with open(target, "r", encoding="utf-8", errors="ignore") as fh:
                        cur = [ln for ln in fh.read().splitlines() if ln.strip()]
                inc = [ln for ln in incoming.decode("utf-8", "ignore").splitlines() if ln.strip()]
                new_lines = [ln for ln in inc if ln not in set(cur)]
                if not new_lines:
                    kept.append(name)
                    continue
                for ln in new_lines:
                    store.append_line(name, ln)
                merged.append(name)
                differences.append({"file": name, "added": len(new_lines),
                                    "kept": len(cur), "kind": "union"})
                continue
            if os.path.isfile(target):
                same = _sha256_path(target) == _sha256_path_bytes(incoming)
                if same:
                    kept.append(name)
                    continue
                mtime = int(os.path.getmtime(target))
                if made and made < mtime:
                    kept.append(name)
                    differences.append({"file": name, "kind": "newer_on_disk",
                                        "disk_time": mtime, "backup_time": made})
                    continue
                differences.append({"file": name, "kind": "replaced",
                                    "disk_time": mtime, "backup_time": made})
            with open(target, "wb") as out:
                out.write(incoming)
            restored.append(name)
    _get_db().add_audit("backup_restored", "restored=%d merged=%d kept=%d" %
                        (len(restored), len(merged), len(kept)))
    return {"restored": len(restored), "merged": len(merged), "kept": len(kept),
            "files": restored + merged, "differences": differences,
            "refused": "", "engine_note": "جدول تحویل هر مخاطب در دیتابیس SQLite است و بازیابی بکاپ به آن دست نمی‌زند."}


def _sha256_path_bytes(data):
    import hashlib
    return hashlib.sha256(data).hexdigest()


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


def m_analyze_interactions(a):
    """Fast, safe classification of contacts by PV message interaction state.

    Expects optional:
      - account: str
      - contacts: list of dicts/guids (if omitted, uses cached contacts)
      - dialogs: dict mapping guid -> list of message texts (or dict with 'texts')
      - main_text: str (optional override; falls back to saved message)
      - verify_text: str (optional override; falls back to saved verify template)
    """
    acc = a.get("account") or ""
    main_text = (a.get("main_text") or "").strip().lower()
    verify_text = (a.get("verify_text") or "").strip().lower()
    if not main_text:
        try:
            main_text = (store.load_message() or "").strip().lower()
        except Exception:
            main_text = ""
    if not verify_text:
        try:
            verify_text = (store.load_template("verify") or "").strip().lower()
        except Exception:
            verify_text = ""

    def _sig(txt):
        if not txt:
            return []
        words = [w for w in txt.replace("\n", " ").split(" ") if len(w) >= 3]
        return words[:6]

    main_sig = _sig(main_text)
    verify_sig = _sig(verify_text)

    dialogs = a.get("dialogs") or {}
    raw_contacts = a.get("contacts")
    if raw_contacts is None:
        raw_contacts = []
        if acc:
            try:
                raw_contacts = store.load_contacts_cache(acc).get("users", [])
            except Exception:
                raw_contacts = []

    buckets = {
        "no_interaction": [],
        "received_main": [],
        "not_received_main": [],
        "received_verify": [],
        "not_received_verify": [],
        "no_verify_with_interaction": [],
        "no_verify_no_interaction": [],
    }

    for item in raw_contacts:
        try:
            if isinstance(item, dict):
                guid = str(item.get("guid") or "")
            else:
                guid = str(item or "")
            if not guid:
                continue
            entry = dialogs.get(guid)
            if isinstance(entry, dict):
                texts = entry.get("texts") or []
            elif isinstance(entry, list):
                texts = entry
            else:
                texts = []

            joined = " ".join(str(t).lower() for t in texts if t is not None).strip()
            has_interaction = bool(joined)
            has_main = bool(main_sig) and all(tok in joined for tok in main_sig[:min(3, len(main_sig))])
            has_verify = bool(verify_sig) and all(tok in joined for tok in verify_sig[:min(3, len(verify_sig))])

            if not has_interaction:
                buckets["no_interaction"].append(guid)
            if has_main:
                buckets["received_main"].append(guid)
            else:
                buckets["not_received_main"].append(guid)
            if has_verify:
                buckets["received_verify"].append(guid)
            else:
                buckets["not_received_verify"].append(guid)
                if has_interaction:
                    buckets["no_verify_with_interaction"].append(guid)
                else:
                    buckets["no_verify_no_interaction"].append(guid)
        except Exception:
            continue

    counts = {k: len(v) for k, v in buckets.items()}
    return {"counts": counts, "buckets": buckets, "total": sum(1 for x in raw_contacts if x)}


def _get_db():
    from .db import ShadDB
    db = _state.get("db")
    if db is None:
        data_dir = _state.get("data") or "."
        db = ShadDB(os.path.join(data_dir, "xart_shad_v5.db"))
        _state["db"] = db
    return db


def m_db_dashboard(a):
    acc = a.get("account") or ""
    return _get_db().get_dashboard_counts(acc)


def m_db_set_permission(a):
    acc = a.get("account") or ""
    guid = str(a.get("guid") or "")
    opted_in = bool(a.get("opted_in"))
    source = str(a.get("source") or "manual")
    _get_db().set_permission(acc, guid, opted_in, source=source)
    return {"ok": True, "guid": guid, "opted_in": opted_in}


def m_db_check_eligibility(a):
    acc = a.get("account") or ""
    guid = str(a.get("guid") or "")
    kind = str(a.get("kind") or "main")
    body = str(a.get("body") or "")
    ok, reason = _get_db().check_send_eligibility(acc, guid, kind, body)
    return {"eligible": ok, "reason": reason}


def m_db_record_send(a):
    acc = a.get("account") or ""
    guid = str(a.get("guid") or "")
    kind = str(a.get("kind") or "main")
    body = str(a.get("body") or "")
    status = str(a.get("status") or "unknown")
    msg_id = str(a.get("server_message_id") or "")
    err = str(a.get("error") or "")
    state = _get_db().record_send_result(acc, guid, kind, body, status, server_message_id=msg_id, error=err)
    return {"state": state}


def m_db_cross_account_stats(a):
    acc = a.get("account") or ""
    kind = str(a.get("kind") or "main")
    body = str(a.get("body") or "")
    guids = [str(g) for g in (a.get("guids") or []) if g]
    return _get_db().batch_classify_cross_account(acc, kind, body, guids)


def m_db_batch_classify(a):
    acc = a.get("account") or ""
    kind = str(a.get("kind") or "main")
    body = str(a.get("body") or "")
    guids = [str(g) for g in (a.get("guids") or []) if g]
    return _get_db().batch_classify_for_message(acc, kind, body, guids)


def m_db_record_scan(a):
    import json as _json
    acc = a.get("account") or ""
    _get_db().record_scan(
        acc,
        int(a.get("scanned_count") or 0),
        int(a.get("total_count") or 0),
        int(a.get("error_count") or 0),
        int(a.get("duplicate_count") or 0),
        str(a.get("status") or "completed"),
        _json.dumps(a.get("summary") or {}, ensure_ascii=False),
    )
    return {"ok": True}


def _get_art():
    from .ai import Art
    art = _state.get("art")
    if art is None:
        def _accounts():
            return m_list_accounts({})["accounts"]

        def _errors(limit=10):
            rows = _get_db().conn.execute(
                "SELECT account, context, message, created_at FROM error_logs "
                "ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
            return [dict(r) for r in rows]

        def _db_health():
            try:
                _get_db().conn.execute("SELECT 1").fetchone()
                return {"ok": True}
            except Exception as e:
                return {"ok": False, "error": friendly_error(e)}

        art = Art(_get_db(), store, _accounts, _errors, _db_health,
                  operation_status=_operation_status)
        _state["art"] = art
    return art


def m_ai_chat(a):
    text = str(a.get("text") or "")
    if not text.strip():
        raise ValueError("متن پیام خالی است.")
    art = _get_art()
    account = str(a.get("account") or "")
    out = art.chat(text, account)
    # Real progress steps: the plan the engine executed for this turn, so the UI
    # can show actual stages instead of invented ones.
    try:
        parsed = art.engine.nlu.parse(text)
        plan = art.engine.planner.plan(out.get("intent") or parsed["intent"], parsed,
                                       account, parsed.get("lang") or art.lang)
        out["steps"] = plan.get("steps") or []
        out["tool"] = plan.get("tool")
        out["engine"] = "xart_local_engine"
    except Exception:
        out["steps"] = []
    return out


# ----------------------------------------------------------------- dashboard
def m_profile_name(a):
    """The name Art greets the user with. Stored locally, never sent anywhere."""
    if "name" in a:
        name = str(a.get("name") or "").strip()
        for ch in name:
            if ord(ch) < 32:
                raise ValueError("نام شامل کاراکتر نامعتبر است.")
        if len(name) > 40:
            name = name[:40]
        store.set_state("user_name", name)
        return {"name": name, "saved": True}
    return {"name": store.get_state("user_name", "") or "", "saved": False}


def m_art_dashboard(a):
    """Everything the AI dashboard shows, computed from real state.

    Each number carries its own source: accounts come from the session files and
    the registry, campaigns from the per-contact delivery table, the model from
    the real GGUF manager. Anything not checked yet says so instead of guessing.
    """
    from . import delivery

    db = _get_db()
    delivery.init(db)
    try:
        accounts = m_list_accounts({}).get("accounts") or []
    except Exception:
        accounts = []
    active = store.get_state("last_account", "") or ""
    connected = [x for x in accounts if x.get("connected")]
    sdir = sessions_dir()
    with_session = [x for x in accounts
                    if sdir and os.path.exists(os.path.join(sdir, "%s.max" % x["account"]))]

    campaigns = []
    totals = {"main_sent": 0, "main_remaining": 0, "main_confirmed": 0, "main_failed": 0,
              "main_unknown": 0, "main_unreachable": 0, "main_restricted": 0,
              "verify_sent": 0, "verify_awaiting": 0}
    for row in db.conn.execute("SELECT id, account, name FROM campaigns ORDER BY id DESC LIMIT 20").fetchall():
        main = delivery._kind_block(db, row["id"], "main")
        ver = delivery._kind_block(db, row["id"], "verify")
        campaigns.append({"id": row["id"], "account": row["account"], "name": row["name"],
                          "main": main, "verify": ver})
        totals["main_sent"] += main["sent"]
        totals["main_remaining"] += main["remaining"]
        totals["main_confirmed"] += main["confirmed"]
        totals["main_failed"] += main["failed"]
        totals["main_unknown"] += main["unknown"]
        totals["main_unreachable"] += main["unreachable"]
        totals["main_restricted"] += main["restricted"]
        totals["verify_sent"] += ver["sent"]
        totals["verify_awaiting"] += ver["awaiting"]

    contacts_total = 0
    scanned = 0
    try:
        contacts_total = int(db.conn.execute("SELECT COUNT(*) c FROM contacts").fetchone()["c"])
        scanned = int(db.conn.execute(
            "SELECT COUNT(DISTINCT account) c FROM contacts").fetchone()["c"])
    except Exception:
        pass

    model = {}
    try:
        st = _get_art().model.status()
        files = st.get("files") or []
        model = {"present": bool(st.get("present")), "active": bool(st.get("active")),
                 "name": (files[0].get("file") if files else ""),
                 "bytes": (files[0].get("bytes") if files else 0),
                 "reason": st.get("reason") or ""}
    except Exception:
        model = {"present": False, "active": False, "name": "", "bytes": 0, "reason": "unavailable"}

    last = db.conn.execute(
        "SELECT MAX(created_at) t FROM campaign_refreshes").fetchone()["t"] or 0
    texts = {"main": (store.load_msg() or "").strip()[:80],
             "verify": (store.load_tpl() or "").strip()[:80],
             "source": "saved_texts"}
    if campaigns:
        # With a campaign, its own texts are what was actually sent, so they win.
        cid = campaigns[0]["id"]
        main_t = delivery.text_for(db, cid, "main") or {}
        ver_t = delivery.text_for(db, cid, "verify") or {}
        texts = {"main": (main_t.get("body") or "").strip()[:80],
                 "verify": (ver_t.get("body") or "").strip()[:80],
                 "campaign_id": cid, "source": "campaign"}

    return {
        "user": {"name": store.get_state("user_name", "") or ""},
        "accounts": {"total": len(accounts), "connected": len(connected),
                     "with_session": len(with_session), "active": active,
                     "items": [{"account": x["account"], "connected": x.get("connected"),
                                "contacts": x.get("contacts", 0), "name": x.get("name", "")}
                               for x in accounts]},
        "contacts": {"total": contacts_total, "accounts_scanned": scanned},
        "campaigns": campaigns,
        "totals": totals,
        "texts": texts,
        "model": model,
        "last_refresh": int(last),
        "data_source": "delivery_engine" if campaigns else "no_campaign",
    }


# --------------------------------------------------------------- file access
# Only files the user explicitly picked through the system picker reach these
# methods: the app never walks /sdcard on its own.
TEXT_EXT = (".txt", ".json", ".csv", ".md", ".log", ".yaml", ".yml", ".ini")


def m_file_import(a):
    """Bring a picked file into Art's context — for real.

    A GGUF is validated and handed to the model manager (install + load). A text
    or data file is decoded, capped and stored as conversation context so the
    next questions can use it. Anything else is refused with a reason instead of
    pretending it was read.
    """
    path = str(a.get("path") or "")
    if not path or not os.path.isfile(path):
        raise ValueError("فایل انتخاب‌شده پیدا نشد.")
    size = os.path.getsize(path)
    name = os.path.basename(path).lower()
    if size <= 0:
        raise ValueError("فایل خالی است.")
    if name.endswith(".gguf"):
        if size < 1024 * 1024:
            raise ValueError("فایل GGUF معتبر نیست (حجم بسیار کم).")
        with open(path, "rb") as f:
            magic = f.read(4)
        if magic != b"GGUF":
            raise ValueError("امضای GGUF در فایل نیست.")
        art = _get_art()
        info = art.model.install(path, copy=True)
        load = art.model.load()
        return {"kind": "gguf", "name": os.path.basename(path), "bytes": size,
                "installed": info, "loaded": load,
                "status": art.model.status(), "chars": 0, "preview": ""}
    if name.endswith(".pdf"):
        text = _pdf_text(path)
        if not text:
            raise ValueError("متن این PDF قابل استخراج نبود.")
    elif name.endswith(TEXT_EXT):
        text = _read_text(path)
    else:
        raise ValueError("این نوع فایل پشتیبانی نمی‌شود؛ TXT/JSON/CSV/PDF یا GGUF انتخاب کن.")
    text = (text or "").strip()
    if not text:
        raise ValueError("محتوای متنی فایل خالی است.")
    capped = text[:200000]
    art = _get_art()
    files = store.jload("art_files.json", {}) or {}
    files[os.path.basename(path)] = {"chars": len(capped), "at": int(time.time()),
                                     "text": capped[:8000]}
    # keep the three most recent files only
    if len(files) > 3:
        for old in sorted(files, key=lambda k: files[k].get("at", 0))[:-3]:
            files.pop(old, None)
    store.jsave("art_files.json", files)
    try:
        art.memory.add_turn("user", "محتوای فایل %s: %s" % (os.path.basename(path), capped[:4000]))
    except Exception:
        pass
    return {"kind": "text", "name": os.path.basename(path), "bytes": size,
            "chars": len(capped), "preview": capped[:400], "truncated": len(text) > len(capped)}


def m_file_context(a):
    """What Art currently has from picked files (for the chat and the UI)."""
    files = store.jload("art_files.json", {}) or {}
    name = str(a.get("name") or "")
    if name:
        return {"name": name, "file": files.get(name)}
    return {"files": [{"name": k, "chars": v.get("chars", 0), "at": v.get("at", 0)}
                      for k, v in files.items()]}


def _read_text(path):
    for enc in ("utf-8", "utf-8-sig", "cp1256", "latin-1"):
        try:
            with open(path, "r", encoding=enc) as f:
                return f.read()
        except UnicodeDecodeError:
            continue
    with open(path, "rb") as f:
        return f.read().decode("utf-8", errors="replace")


def _pdf_text(path):
    """Best-effort PDF text: real extraction when a library exists, else refuse."""
    try:
        from pypdf import PdfReader  # type: ignore

        reader = PdfReader(path)
        return "\n".join((p.extract_text() or "") for p in reader.pages[:50])
    except Exception:
        return ""


# ------------------------------------------------------------------ chat store
def m_chat_new(a):
    from . import delivery
    delivery.init(_get_db())
    return delivery.chat_new_session(_get_db(), str(a.get("title") or ""), str(a.get("account") or ""))


def m_chat_sessions(a):
    from . import delivery
    delivery.init(_get_db())
    return {"sessions": delivery.chat_sessions(_get_db(), int(a.get("limit") or 30))}


def m_chat_list(a):
    from . import delivery
    delivery.init(_get_db())
    sid = str(a.get("session_id") or "")
    if not sid:
        raise ValueError("شناسه مکالمه لازم است.")
    return {"session_id": sid, "messages": delivery.chat_messages(_get_db(), sid)}


def m_chat_append(a):
    from . import delivery
    delivery.init(_get_db())
    return delivery.chat_append(_get_db(), str(a.get("session_id") or ""),
                               str(a.get("role") or "user"), str(a.get("body") or ""),
                               a.get("meta") or {})


def m_chat_search(a):
    from . import delivery
    q = str(a.get("query") or "").strip()
    if not q:
        return {"query": q, "sessions": []}
    db = _get_db()
    delivery.init(db)
    return {"query": q, "sessions": delivery.chat_search(db, q, int(a.get("limit") or 30))}


def m_chat_clear(a):
    from . import delivery
    delivery.init(_get_db())
    return delivery.chat_clear(_get_db(), str(a.get("session_id") or ""))


def m_chat_delete(a):
    from . import delivery
    delivery.init(_get_db())
    return delivery.chat_delete(_get_db(), str(a.get("session_id") or ""))


def m_ai_memory_get(a):
    art = _get_art()
    return {"long": art.memory.get_long(), "short": art.memory.short}


def m_ai_memory_set(a):
    key = str(a.get("key") or "")
    return _get_art().memory.set_long(key, a.get("value"))


def m_ai_memory_clear(a):
    _get_art().memory.clear_long()
    return {}


def m_ai_confirm(a):
    token = str(a.get("token") or "")
    if not token:
        raise ValueError("توکن تأیید لازم است.")
    return _get_art().confirm(token)


def m_limits_status(a):
    """Official limit state per account + trilingual explanation. No invented numbers."""
    db = _get_db()
    lang = str(a.get("lang") or store.load_settings().get("lang", "en"))
    out = []
    known = {x["account"] for x in m_list_accounts({})["accounts"]}
    for row in db.conn.execute(
            "SELECT DISTINCT account FROM send_limits WHERE account<>''").fetchall():
        known.add(row["account"])
    for row in db.conn.execute(
            "SELECT DISTINCT account FROM contacts WHERE account<>''").fetchall():
        known.add(row["account"])
    for acc in sorted(known):
        cap = limits_engine.capacity(db, acc, requested=0)
        lim = cap.get("limit")
        out.append({
            "account": acc,
            "blocked": cap["blocked"],
            "known": cap["known"],
            "wait_remaining_s": cap["wait_remaining_s"],
            "reason": cap["reason"],
            "explanation": limits_engine.explain(lim, lang) if lim else "",
            "limit": lim or {},
        })
    return {"accounts": out, "generated_at": int(time.time())}


def m_audit_log(a):
    db = _get_db()
    rows = db.get_audit(int(a.get("limit") or 100), str(a.get("account") or ""))
    return {"entries": rows}


def m_audit_add(a):
    """UI-facing audit hook for the controlled service layer (never stores secrets)."""
    action = str(a.get("action") or "").strip()
    if not action:
        raise ValueError("action لازم است.")
    low = action.lower()
    for bad in ("password", "otp", "code=", "2fa", "token"):
        if bad in low:
            raise ValueError("این رویداد حاوی اطلاعات حساس است و ثبت نمی‌شود.")
    _get_db().add_audit(action, str(a.get("detail") or ""), str(a.get("account") or ""))
    return {"ok": True}


def m_limits_clear(a):
    acc = str(a.get("account") or "")
    if not acc:
        raise ValueError("حساب مشخص نیست.")
    _get_db().clear_limits(acc)
    _get_db().add_audit("limits_cleared", "manual review by user", account=acc)
    return {"ok": True}


def m_ai_model_status(a):
    """Honest status of the local AI layer (kept for older clients).

    Delegates to the real model manager: GGUF files on disk, the llama.cpp
    runtime state and the load report. `llm_present`/`llm_active` are never true
    unless a real file is installed and actually loaded.
    """
    art = _get_art()
    st = art.model.status()
    files = st.get("files") or []
    try:
        du = shutil.disk_usage(store.ROOT)
        free, total = du.free, du.total
    except Exception:
        free, total = 0, 0
    used = sum(int(f.get("bytes") or 0) for f in files)
    return {
        "engine": "llama.cpp+langgraph-free" if st.get("active") else "nlu_core",
        "runtime": "llama.cpp" if st.get("runtime", {}).get("available") else "deterministic_nlu",
        "llm_present": bool(st.get("present")),
        "llm_active": bool(st.get("active")),
        "llm_note": st.get("note") or "",
        "models": files,
        "used_bytes": used,
        "free_bytes": free,
        "total_bytes": total,
        "reason": st.get("reason"),
        "details": st,
        "brains": [art.sentinel.label, art.insight.label, art.guardian.label],
        "knowledge_base": art.guardian.kb_status(),
    }

def m_ai_account_update(a):
    """Change a real account field through the official client, or say why not.

    Never returns applied=True unless the underlying call succeeded. When the
    installed client library has no profile-editing capability, the reason is
    reported verbatim instead of faking success.
    """
    acc = _check_acc(a.get("account") or "")
    field = str(a.get("field") or "")
    if field not in ("display_name", "bio"):
        raise ValueError("فیلد نامعتبر است.")
    text = str(a.get("text") or "").strip()
    if a.get("use_default"):
        defaults = store.jload("profile_defaults.json", {})
        text = str(defaults.get(field) or "").strip()
    if not text:
        return {"applied": False, "reason": "no_value", "field": field, "account": acc}
    if len(text) > 120:
        return {"applied": False, "reason": "too_long", "field": field, "account": acc}

    async def go():
        client = await _get_client(acc)
        for name in ("update_profile", "set_profile", "edit_profile"):
            fn = getattr(client, name, None)
            if callable(fn):
                try:
                    res = fn(**{field: text})
                except TypeError:
                    try:
                        res = fn({field: text})
                    except Exception as e:
                        return {"applied": False, "reason": "client_error: " + friendly_error(e),
                                "field": field, "account": acc}
                if asyncio.iscoroutine(res):
                    res = await res
                ok = True
                if isinstance(res, dict):
                    ok = res.get("ok", True) is not False and res.get("status") != "error"
                return {"applied": bool(ok), "field": field, "account": acc,
                        "detail": "%s updated via %s" % (field, name)}
        return {"applied": False, "reason": "unsupported_by_client", "field": field, "account": acc}

    try:
        out = run_async(go())
    except RuntimeError as e:
        if "NO_SESSION" in str(e):
            return {"applied": False, "reason": "no_session", "field": field, "account": acc}
        raise
    _get_db().add_audit("account_profile_update", "%s %s -> %s" % (field, acc, "ok" if out.get("applied") else out.get("reason")), account=acc)
    return out


_PROFILE_FIELDS = ("first_name", "last_name", "bio")
_PROFILE_CALLS = ("update_profile", "set_profile", "edit_profile")


def _profile_write(acc, field, text):
    """Write one profile field through whatever the installed client supports.

    The client library is the authority: if it exposes no profile writer, the
    answer is "unsupported_by_client" — never a fabricated success.
    """
    async def go():
        client = await _get_client(acc)
        for name in _PROFILE_CALLS:
            fn = getattr(client, name, None)
            if not callable(fn):
                continue
            try:
                res = fn(**{field: text})
            except TypeError:
                try:
                    res = fn({field: text})
                except Exception as e:
                    return {"ok": False, "reason": "client_error: " + friendly_error(e), "via": name}
            except Exception as e:
                return {"ok": False, "reason": "client_error: " + friendly_error(e), "via": name}
            if asyncio.iscoroutine(res):
                res = await res
            ok = True
            if isinstance(res, dict):
                ok = res.get("ok", True) is not False and res.get("status") != "error"
            return {"ok": bool(ok), "reason": "" if ok else "rejected_by_client", "via": name}
        return {"ok": False, "reason": "unsupported_by_client", "via": ""}

    try:
        return run_async(go())
    except RuntimeError as e:
        if "NO_SESSION" in str(e):
            return {"ok": False, "reason": "no_session", "via": ""}
        raise


def m_shad_profile(a):
    """Read one account's real profile from the Shad service."""
    acc = _check_acc(a.get("account") or "")
    if not _has_session(acc):
        return {"account": acc, "ok": False, "reason": "no_session", "profile": None}

    async def go():
        client = await _get_client(acc)
        return await _me(client)

    try:
        prof = run_async(go())
    except Exception as e:
        return {"account": acc, "ok": False, "reason": friendly_error(e), "profile": None}
    _get_db().add_audit("shad_profile_read", "profile read", account=acc)
    return {"account": acc, "ok": True, "reason": "", "profile": prof}


def m_shad_profile_update(a):
    """Preview or apply a profile change to one or many accounts.

    dry_run defaults to True: the current value is read from the server and the
    caller sees exactly what would be written. Applying requires confirm=True.
    Every account gets its own result; one failure never rewrites the others.
    """
    field = str(a.get("field") or "")
    if field not in _PROFILE_FIELDS:
        raise ValueError("فیلد نامعتبر است.")
    text = str(a.get("text") or "").strip()
    accounts = a.get("accounts")
    if isinstance(accounts, str):
        accounts = [accounts]
    if not isinstance(accounts, list) or not accounts:
        raise ValueError("حسابی انتخاب نشده است.")
    accounts = [_check_acc(str(x)) for x in accounts]
    if field != "bio" and not text:
        raise ValueError("مقدار خالی مجاز نیست.")
    if len(text) > 120:
        raise ValueError("مقدار بیش از حد بلند است (۱۲۰ نویسه).")
    dry = bool(a.get("dry_run", True))
    if not dry and not a.get("confirm"):
        return {"applied": False, "reason": "confirmation_required", "field": field, "results": []}

    results = []
    for acc in accounts:
        if not _has_session(acc):
            results.append({"account": acc, "ok": False, "reason": "no_session", "before": None})
            continue
        before = m_shad_profile({"account": acc})
        current = (before.get("profile") or {}).get(field) if before.get("ok") else None
        if dry:
            results.append({
                "account": acc,
                "ok": bool(before.get("ok")),
                "reason": "" if before.get("ok") else before.get("reason", ""),
                "before": current,
                "after": text,
                "would_change": current != text,
            })
            continue
        w = _profile_write(acc, field, text)
        after = m_shad_profile({"account": acc}) if w.get("ok") else before
        real = (after.get("profile") or {}).get(field) if after.get("ok") else None
        results.append({
            "account": acc,
            "ok": bool(w.get("ok")) and real == text,
            "reason": "" if w.get("ok") and real == text else (w.get("reason") or "not_verified"),
            "via": w.get("via", ""),
            "before": current,
            "after": real,
        })
        _get_db().add_audit(
            "shad_profile_update",
            "%s -> %s (%s)" % (field, "ok" if results[-1]["ok"] else results[-1]["reason"], acc),
            account=acc,
        )
    done = [r for r in results if r.get("ok")]
    return {
        "applied": (not dry) and bool(done),
        "dry_run": dry,
        "field": field,
        "text": text,
        "results": results,
        "changed": len([r for r in done if r.get("before") != r.get("after")]) if not dry else len([r for r in results if r.get("would_change")]),
        "failed": len([r for r in results if not r.get("ok")]),
    }


def m_ai_tools(a):
    """Manifest of the real internal tools Art can use (no fake names)."""
    art = _get_art()
    return {"tools": art.tools.manifest()}


def m_ai_tool_call(a):
    name = str(a.get("name") or "")
    if not name:
        raise ValueError("نام ابزار لازم است.")
    args = a.get("args") if isinstance(a.get("args"), dict) else {}
    return _get_art().call_tool(name, args, str(a.get("account") or ""))


def m_ai_brains(a):
    """Live status of the three brains + knowledge base version."""
    art = _get_art()
    return {
        "brains": [
            {"id": "sentinel", "label": art.sentinel.label,
             "role": "account & message intelligence"},
            {"id": "insight", "label": art.insight.label, "role": "account analytics"},
            {"id": "guardian", "label": art.guardian.label, "role": "platform & policy"},
        ],
        "knowledge_base": art.guardian.kb_status(),
        "engine": "nlu_core",
        "llm_bundled": False,
    }


def _operation_status():
    if _job is None:
        return {"status": "idle", "known": True}
    snap = _job.snapshot()
    snap["known"] = True
    return snap


def m_engine_status(a):
    """Real status of the on-device engine (no network, LLM truth included)."""
    return _get_art().engine.status()


def m_engine_chat(a):
    """Chat through the local engine: plan -> tools -> verification -> answer."""
    text = str(a.get("text") or "").strip()
    if not text:
        raise ValueError("متن پیام خالی است.")
    acc = str(a.get("account") or "")
    if acc:
        acc = _check_acc(acc)
    return _get_art().engine.chat(text, acc)


def m_account_verify(a):
    """Verify one account for real, then store its profile (stage E, §3)."""
    from .account_health import verify_account
    acc = _check_acc(a.get("account") or "")
    rows = m_list_accounts({})["accounts"]
    row = next((r for r in rows if r.get("account") == acc), {})
    probe = _live_probe(acc)
    prof = verify_account(_get_db(), store, acc, probe=probe, registry_row=row)
    _save_profile(prof)
    store.history_add("verify acc=%s level=%s" % (acc, prof["verification"]))
    return prof


def m_accounts_verify(a):
    """Profiles for every registered account, with the verification level."""
    from .account_health import verify_all
    rows = m_list_accounts({})["accounts"]
    probes = {r["account"]: _live_probe(r["account"]) for r in rows
              if a.get("live", True)}
    out = verify_all(_get_db(), store, rows, probes=probes)
    for prof in out["accounts"]:
        _save_profile(prof)
    return out


def m_accounts_profiles(a):
    """Last stored profiles (real data, with the time they were checked)."""
    return {"profiles": store.jload("account_profiles.json", {}),
            "count": len(store.jload("account_profiles.json", {}))}


def _save_profile(prof):
    data = store.jload("account_profiles.json", {})
    data[prof["account"]] = prof
    store.jsave("account_profiles.json", data)
    return prof


def _live_probe(acc):
    """What the service can tell us right now — or nothing, honestly.

    Only an existing, live client is asked. No client means no answer, and the
    profile says which fields are unknown instead of pretending they are fine.
    """
    client = _clients.get(acc)
    if client is None:
        return None
    out = {"connection": True, "session": None, "send_capability": None, "limit": None}

    async def ask():
        me = await client.get_me()
        return me is not None

    try:
        out["session"] = bool(run_async(ask(), 30))
    except Exception as e:
        out["connection"] = False
        out["session"] = False
        out["error"] = redact(str(e), 120)
        return out
    # A real send-capability check would transmit a message; we never do that
    # silently, so it stays unknown until the user explicitly runs a test send.
    out["send_capability"] = None
    try:
        lim = _get_db().active_limit(acc)
        out["limit"] = {"blocked": bool(lim), "known": bool(lim and lim.get("known")),
                        "wait_remaining_s": (lim or {}).get("wait_remaining_s", 0)}
    except Exception:
        out["limit"] = None
    return out


def m_art_suggestions(a):
    """Chat suggestions computed from the real state of the app (§9)."""
    from .account_health import suggestions
    rows = m_list_accounts({})["accounts"]
    stored = store.jload("account_profiles.json", {})
    profiles = [stored[r["account"]] for r in rows if r["account"] in stored]
    job = m_job_status({})
    return {"suggestions": suggestions(_get_db(), store, rows, profiles, job)}


def m_ai_scan_account(a):
    """Trigger a real account scan (read-only toward the platform)."""
    acc = _check_acc(a.get("account") or "")
    return _get_art().call_tool("scan_account", {"account": acc}, acc)


def m_llm_status(a):
    """Real state of the local model + native runtime (never a fake 'active')."""
    art = _get_art()
    st = art.model.status()
    st["mother"] = art.mother.status()
    try:
        st["installed_bundled"] = sorted(
            f for f in os.listdir(os.path.join(store.ROOT, "models")) if f.endswith(".gguf"))
    except Exception:
        st["installed_bundled"] = []
    return st


def m_llm_load(a):
    """Load the GGUF into RAM (idempotent; reports load_ms and RSS)."""
    art = _get_art()
    rep = art.model.load(name=a.get("file") or None,
                         n_ctx=int(a.get("ctx") or 0) or None,
                         n_threads=int(a.get("threads") or 0) or None)
    art.llm_autoload_tried = True
    return {"load": rep, "status": art.model.status()}


def m_llm_unload(a):
    art = _get_art()
    return {"unload": art.model.unload(), "status": art.model.status()}


_downloader = None
DEFAULT_MANIFEST_URL = ("https://github.com/xArt-m/xArt-Shad-4.0.1/releases/download/"
                        "v5.0.2/model-manifest.json")


def _get_downloader():
    global _downloader
    if _downloader is None:
        from .model_download import ModelDownloader
        _downloader = ModelDownloader(_get_art().model.models_dir())
    return _downloader


def _install_if_done(st):
    """After a verified download, register the model — and only then."""
    if not st.get("done") or st.get("installed"):
        return st
    try:
        art = _get_art()
        path = os.path.join(art.model.models_dir(), st["name"])
        rep = art.model.install(path, expected_sha256=st.get("sha256", ""))
        st["install"] = rep
        st["installed"] = bool(rep.get("ok", True))
        st["status"] = art.model.status()
    except Exception as e:
        st["install"] = {"ok": False, "error": str(e)}
        st["installed"] = False
    return st


def m_llm_download(a):
    d = _get_downloader()
    manifest = a.get("manifest")
    if not manifest:
        import json as _json
        import urllib.request as _u
        url = str(a.get("manifest_url") or DEFAULT_MANIFEST_URL)
        with _u.urlopen(url, timeout=30) as r:
            manifest = _json.loads(r.read().decode("utf-8"))
    return {"download": d.start(manifest, in_background=True)}


def m_llm_download_status(a):
    return {"download": _install_if_done(_get_downloader().status())}


def m_llm_download_cancel(a):
    return {"download": _get_downloader().cancel()}


def m_llm_install(a):
    """Install a GGUF that the user picked (GUID path or app storage path)."""
    src = str(a.get("path") or "")
    if not src:
        raise ValueError("مسیر فایل مدل لازم است.")
    if not os.path.exists(src):
        raise ValueError("فایل پیدا نشد: %s" % src)
    if not os.path.isfile(src):
        raise ValueError("این مسیر یک فایل نیست.")
    if not os.access(src, os.R_OK):
        raise ValueError("اجازهٔ خواندن این فایل داده نشده است؛ دسترسی را بده و دوباره انتخاب کن.")
    art = _get_art()
    try:
        rep = art.model.install(src, candidate_id=a.get("candidate_id") or None,
                                expected_sha256=str(a.get("sha256") or ""))
    except Exception as e:
        msg = str(e)
        if "invalid_gguf" in msg:
            raise ValueError("فایل GGUF کامل یا معتبر نیست (%s)." % msg.split(":")[-1].strip())
        if "file_not_found" in msg:
            raise ValueError("فایل پیدا نشد.")
        if "sha256_mismatch" in msg:
            raise ValueError("هش فایل با مقدار مورد انتظار یکی نیست؛ نصب انجام نشد.")
        raise
    db = _get_db()
    db.add_audit("llm_model_installed", "%s bytes=%s sha256=%s" %
                 (rep["installed"], rep["bytes"], rep["sha256"][:16]))
    return {"install": rep, "status": art.model.status()}


def m_llm_remove(a):
    name = str(a.get("file") or "")
    if not name:
        raise ValueError("نام فایل مدل لازم است.")
    art = _get_art()
    out = art.model.remove(name)
    _get_db().add_audit("llm_model_removed", name)
    return {"remove": out, "status": art.model.status()}


def m_llm_benchmark(a):
    """Measure the loaded model on this device: load, 3 languages, tok/s, RSS."""
    art = _get_art()
    model = art.model
    if not model.active():
        return {"ok": False, "reason": "model_not_loaded", "status": model.status()}
    prompts = [
        ("fa", "سلام! در یک جمله بگو چه کارهایی می‌توانی انجام دهی."),
        ("en", "Hello! In one short sentence, what can you do?"),
        ("ar", "مرحباً! في جملة واحدة، ماذا تستطيع أن تفعل؟"),
    ]
    rows = []
    for lang, p in prompts:
        t0 = time.time()
        out = model.generate(p, max_tokens=48, temp=0.2, top_p=0.9,
                             stops=("<|im_end|>",))
        rows.append({"lang": lang, "ok": out.get("ok"),
                     "wall_ms": round((time.time() - t0) * 1000, 1),
                     "gen_ms": out.get("gen_ms"), "tokens_out": out.get("tokens_out"),
                     "tok_per_s": out.get("tok_per_s"), "rss_kb": out.get("rss_kb"),
                     "sample": (out.get("text") or "")[:180]})
    return {"ok": True, "rows": rows, "status": model.status()}


def m_llm_generate(a):
    """Raw generation for diagnostics; refuses when no model is loaded."""
    art = _get_art()
    if not art.model.active():
        return {"ok": False, "error": "model_not_loaded"}
    return art.model.generate(str(a.get("prompt") or ""),
                              max_tokens=int(a.get("max_tokens") or 96),
                              temp=float(a.get("temp") or 0.4),
                              stops=("<|im_end|>",))


# ------------------------------------------------------------ memory layers
# Stage E6: the memory the user can see and manage. Every write goes through
# ArtMemory, which refuses credentials and labels trust, source and expiry.
_memory = None


def _get_memory():
    global _memory
    if _memory is None:
        from .memory import ArtMemory
        _memory = ArtMemory(store)
    return _memory


def m_memory_view(a):
    """Everything memory knows, grouped by layer, with dates and trust."""
    return _get_memory().view()


def m_memory_stats(a):
    return _get_memory().stats()


def m_memory_remember(a):
    layer = a.get("layer", "preference")
    key = str(a.get("key") or "").strip()
    if not key:
        raise ValueError("کلید حافظه مشخص نیست.")
    from .memory import SecretRejected
    try:
        e = _get_memory().put(layer, key, a.get("value", ""),
                              confidence=a.get("confidence", "definite"),
                              source=a.get("source", "user"))
    except SecretRejected:
        # The refusal is the answer: credentials are never stored.
        return {"stored": False, "code": "secret_rejected"}
    return {"stored": True, "entry": e}


def m_memory_delete(a):
    m = _get_memory()
    if a.get("id"):
        return {"deleted": m.drop_id(a["id"])}
    if a.get("layer") and a.get("key"):
        return {"deleted": m.drop(a["layer"], a["key"])}
    if a.get("layer"):
        m.clear_layer(a["layer"])
        return {"deleted": True, "layer": a["layer"]}
    raise ValueError("برای حذف، شناسه یا نام لایه لازم است.")


def m_memory_clear(a):
    """Wipe every layer. Conversation turns go too — this is the user's right."""
    return {"cleared": _get_memory().wipe()}


def m_memory_correction(a):
    """The user corrected Art: the correction is definite and wins later."""
    m = _get_memory()
    r = m.correct(a.get("wrong", ""), a.get("right", ""),
                  layer=a.get("layer", "preference"), key=a.get("key"))
    return {"recorded": True, "entry": r["entry"]}


def m_shutdown(a):
    async def go():
        for acc in list(_clients):
            await _drop_client(acc)
    run_async(go(), 20)
    return {}


# ------------------------------------------------- per-contact delivery engine
def _dl_finish(db, plan, guid, result, msg_id, reason):
    """Write the engine outcome next to the historical one. Never raises: a
    bookkeeping error must not stop a send loop that already moved on."""
    dl = plan.get("delivery")
    if not dl:
        return
    try:
        from . import delivery as _dl
        _dl.finish(db, dl["campaign_id"], dl["kind"], str(guid), result,
                   server_message_id=msg_id or "", reason=reason or "")
    except Exception:
        pass


def _delivery():
    from . import delivery
    db = _get_db()
    delivery.init(db)
    return delivery, db


def _camp(a):
    cid = int(a.get("campaign_id") or 0)
    if not cid:
        raise ValueError("شناسه کمپین لازم است.")
    _, db = _delivery()
    row = db.conn.execute("SELECT * FROM campaigns WHERE id=?", (cid,)).fetchone()
    if not row:
        raise ValueError("کمپین پیدا نشد.")
    return dict(row), db


def m_delivery_create(a):
    """Create the campaign that owns the main and the confirmation text."""
    delivery, db = _delivery()
    account = _check_acc(a["account"])
    camp = delivery.create_campaign(db, account, str(a.get("name") or "کمپین"),
                                    str(a.get("main") or ""), str(a.get("verify") or ""))
    synced = delivery.sync(db, camp["id"])
    return {"campaign_id": camp["id"], "synced": synced["rows"],
            "stats": delivery.stats(db, camp["id"])}


def m_delivery_list(a):
    """Every campaign with its live numbers, straight from the delivery table."""
    delivery, db = _delivery()
    out = []
    for row in db.conn.execute("SELECT * FROM campaigns ORDER BY id DESC LIMIT 50").fetchall():
        c = dict(row)
        st = delivery.stats(db, c["id"])
        out.append({"id": c["id"], "account": c["account"], "name": c["name"],
                    "kind": c["kind"], "created_at": c["created_at"],
                    "main": st["by_kind"].get("main", {}).get("by_state", {}),
                    "verify": st["by_kind"].get("verify", {}).get("by_state", {}),
                    "reach": st["by_reach"], "duplicates": st["duplicates"],
                    "last_refresh": st["last_refresh"]})
    return {"campaigns": out}


_HISTORY_METHODS = ("get_history", "get_chat_history", "get_messages", "load_history")


def _history_support(client):
    for name in _HISTORY_METHODS:
        if callable(getattr(client, name, None)):
            return name
    return ""


async def _fetch_history(acc, guids, limit=40):
    """Read the service history of the given contacts, if the client can.

    Returns (history, support). When the installed client has no history API the
    answer is ("", "unsupported") — the caller must not pretend it checked.
    """
    client = await _get_client(acc)
    name = _history_support(client)
    if not name:
        return {}, "unsupported"
    fn = getattr(client, name)
    history = {}
    for guid in guids:
        try:
            res = fn(guid)
            if asyncio.iscoroutine(res):
                res = await res
        except Exception:
            continue
        msgs = res
        if isinstance(res, dict):
            for key in ("messages", "history", "chats", "items"):
                if isinstance(res.get(key), list):
                    msgs = res[key]
                    break
        if not isinstance(msgs, list):
            continue
        clean_msgs = []
        for m in msgs[-limit:]:
            if not isinstance(m, dict):
                continue
            clean_msgs.append({
                "id": str(m.get("id") or m.get("message_id") or m.get("msg_id") or ""),
                "text": str(m.get("text") or m.get("body") or m.get("content") or ""),
                "out": bool(m.get("out", m.get("is_me", m.get("is_sender", True)))),
                "reply_to": str(m.get("reply_to") or m.get("reply_to_message_id") or ""),
            })
        if clean_msgs:
            history[guid] = clean_msgs
    return history, name


def m_account_check(a):
    """Run the fifteen-step check for one account and save the report (mandate §13).

    When the client offers a history API the check reads it; when it does not, the
    report says `server_history: unsupported` instead of guessing.
    """
    from . import check as check_engine
    acc = _check_acc(a.get("account") or "")
    db = _get_db()
    check_engine.init(db)
    cid = int(a.get("campaign_id") or 0) or None
    if cid is None:
        row = db.conn.execute(
            "SELECT id FROM campaigns WHERE account=? ORDER BY id DESC LIMIT 1", (acc,)
        ).fetchone()
        cid = row["id"] if row else None
    history, support = {}, "not_requested"
    if a.get("fetch_history", True) and cid and _has_session(acc):
        guids = [r["guid"] for r in db.conn.execute(
            "SELECT guid FROM contacts WHERE account=?", (acc,)).fetchall()]
        try:
            history, support = run_async(_fetch_history(acc, guids), 120)
        except Exception as e:
            history, support = {}, "error: " + friendly_error(e)
    report = check_engine.run(db, acc, cid, history=history or None,
                              source="service" if history else "local_db")
    report["history_support"] = support
    if not history:
        report.setdefault("needs_check", [])
        if "server_history" not in report["needs_check"]:
            report["needs_check"].append("server_history")
    db.add_audit("account_check", "steps=%d delivered=%s" % (
        len(report["steps"]), report["stats"]["main_delivered"]), account=acc)
    return report


def m_account_check_last(a):
    from . import check as check_engine
    acc = _check_acc(a.get("account") or "")
    rep = check_engine.last_report(_get_db(), acc)
    return {"account": acc, "report": rep}


def m_account_check_contacts(a):
    """The names behind one group of a saved report — used by the report screen."""
    from . import check as check_engine
    acc = _check_acc(a.get("account") or "")
    group = str(a.get("group") or "")
    rep = check_engine.last_report(_get_db(), acc)
    if not rep:
        return {"account": acc, "group": group, "items": [], "total": 0, "reason": "no_report"}
    guids = set((rep.get("groups") or {}).get(group) or [])
    db = _get_db()
    items = []
    for r in db.conn.execute(
        "SELECT guid, display_name, phone FROM contacts WHERE account=? ORDER BY display_name",
        (acc,)).fetchall():
        if r["guid"] in guids:
            items.append({"guid": r["guid"], "name": r["display_name"] or "",
                          "phone": r["phone"] or ""})
    return {"account": acc, "group": group, "total": len(items), "items": items,
            "report_at": rep.get("created_at")}


TEXT_KINDS = ("main", "verify")
TEXT_MAX_CHARS = 6000


def _text_block(delivery, db, campaign_id, kind):
    """One card's data: the active text, its version and the version count."""
    row = delivery.text_with_version(db, campaign_id, kind)
    versions = delivery.versions(db, campaign_id, kind)
    edits = delivery.text_edits(db, campaign_id, kind, limit=1)
    if not row:
        return {"present": False, "body": "", "chars": 0, "version": 0, "text_id": 0,
                "saved_at": 0, "active": False, "versions": len(versions),
                "lines": 0, "last_change": 0, "last_source": ""}
    return {
        "present": True,
        "text_id": row["id"],
        "body": row["body"],
        "chars": len(row["body"] or ""),
        "lines": len([ln for ln in (row["body"] or "").splitlines() if ln.strip()]),
        "version": row["version"],
        "saved_at": row["created_at"],
        "active": True,
        "versions": len(versions),
        "last_change": (edits[0]["created_at"] if edits else row["created_at"]),
        "last_source": (edits[0]["source"] if edits else "initial"),
    }


def m_texts_overview(a):
    """The two independent texts of every campaign, with real versions.

    This is what the text-management screen and Art both read. Nothing is
    invented: a campaign with no text says `present: false`.
    """
    delivery, db = _delivery()
    delivery.init(db)
    account = str(a.get("account") or "").strip()
    sql = "SELECT * FROM campaigns"
    args = []
    if account:
        sql += " WHERE account=?"
        args.append(account)
    sql += " ORDER BY id DESC LIMIT 50"
    out = []
    for c in db.conn.execute(sql, args).fetchall():
        camp = dict(c)
        out.append({
            "id": camp["id"],
            "name": camp.get("name") or ("#%s" % camp["id"]),
            "account": camp.get("account") or "",
            "kind": camp.get("kind") or "main",
            "main": _text_block(delivery, db, camp["id"], "main"),
            "verify": _text_block(delivery, db, camp["id"], "verify"),
            "edits": len(delivery.text_edits(db, camp["id"], limit=50)),
        })
    return {"campaigns": out, "count": len(out),
            "defaults": {"message": store.load_msg(), "template": store.load_tpl()},
            "limits": {"max_chars": TEXT_MAX_CHARS}}


def m_texts_versions(a):
    delivery, db = _delivery()
    c, db = _camp(a)
    kind = str(a.get("kind") or "main")
    if kind not in TEXT_KINDS:
        raise ValueError("نوع متن نامعتبر است.")
    return {"campaign_id": c["id"], "kind": kind,
            "versions": delivery.versions(db, c["id"], kind),
            "edits": delivery.text_edits(db, c["id"], kind, limit=50)}


def m_text_save(a):
    """Preview (default) or save a new version of main/verify.

    dry_run=True returns exactly what would change; saving needs confirm=True.
    Saving never deletes an earlier version and never re-opens the queue for
    people who already received the older one.

    When the account has no campaign yet, saving the *main* text creates it —
    otherwise a new user has no possible way to enter the first text, because a
    campaign cannot exist without a main body.
    """
    delivery, db = _delivery()
    kind_req = str(a.get("kind") or "main")
    if not a.get("campaign_id"):
        if kind_req != "main":
            raise ValueError("اول متن اصلی را ذخیره کنید؛ کمپین با متن اصلی ساخته می‌شود.")
        account = _check_acc(a.get("account") or "")
        body0 = str(a.get("body") or "").strip()
        if not body0:
            raise ValueError("متن خالی است.")
        if a.get("dry_run", True) or not a.get("confirm"):
            return {"saved": False, "needs_campaign": True,
                    "preview": {"body": body0, "chars": len(body0), "kind": "main",
                                "current_version": 0, "next_version": 1,
                                "same_as_current": False, "would_change": True},
                    "account": account}
        name = "کمپین %s" % time.strftime("%Y-%m-%d", time.localtime())
        camp = delivery.create_campaign(db, account, name, body0, "")
        c = dict(camp)
        a = dict(a, campaign_id=c["id"])
    c, db = _camp(a)
    kind = str(a.get("kind") or "main")
    if kind not in TEXT_KINDS:
        raise ValueError("نوع متن نامعتبر است.")
    body = str(a.get("body") or "")
    if not body.strip():
        raise ValueError("متن خالی است.")
    if len(body) > TEXT_MAX_CHARS:
        raise ValueError("متن بیش از حد بلند است (%s نویسه)." % TEXT_MAX_CHARS)
    dry = bool(a.get("dry_run", True))
    cur = delivery.text_with_version(db, c["id"], kind)
    versions = delivery.versions(db, c["id"], kind)
    same = bool(cur) and cur["body"] == body.strip()
    preview = {
        "campaign_id": c["id"],
        "kind": kind,
        "body": body.strip(),
        "chars": len(body.strip()),
        "lines": len([ln for ln in body.strip().splitlines() if ln.strip()]),
        "next_version": (len(versions) + (0 if same else 1)) if not same else (cur["version"] if cur else 1),
        "current_version": cur["version"] if cur else 0,
        "same_as_current": same,
        "would_change": not same,
    }
    if dry:
        return {"preview": preview, "saved": False, "requires_confirmation": not same,
                "campaign": {"id": c["id"], "name": c.get("name") or "", "account": c.get("account") or ""}}
    if not a.get("confirm"):
        return {"preview": preview, "saved": False, "reason": "confirmation_required"}
    res = delivery.set_text(db, c["id"], kind, body, source=str(a.get("source") or "app"))
    db.add_audit("campaign_text_saved",
                 "campaign=%s kind=%s version=%s changed=%s carried=%s" %
                 (c["id"], kind, res["version"], res["changed"], res["carried"]),
                 account=c.get("account") or "")
    return {"saved": True, "result": res, "preview": preview,
            "text": _text_block(delivery, db, c["id"], kind)}


def m_text_activate(a):
    """Make an older version current again (restore) — additive, never deleting."""
    delivery, db = _delivery()
    c, db = _camp(a)
    kind = str(a.get("kind") or "main")
    text_id = int(a.get("text_id") or 0)
    if not text_id:
        raise ValueError("شناسهٔ نسخه لازم است.")
    res = delivery.activate_text(db, c["id"], kind, text_id)
    db.add_audit("campaign_text_activated",
                 "campaign=%s kind=%s version=%s" % (c["id"], kind, res["version"]),
                 account=c.get("account") or "")
    return {"restored": True, "result": res,
            "text": _text_block(delivery, db, c["id"], kind)}


def m_texts_edits(a):
    delivery, db = _delivery()
    c, db = _camp(a)
    return {"campaign_id": c["id"], "edits": delivery.text_edits(db, c["id"], None, limit=50)}


def m_delivery_stats(a):
    delivery, db = _delivery()
    c, db = _camp(a)
    kind = a.get("kind") or None
    st = delivery.stats(db, c["id"], kind)
    st["main_block"] = delivery._kind_block(db, c["id"], "main")
    st["verify_block"] = delivery._kind_block(db, c["id"], "verify")
    st["diagnose"] = {k: delivery.diagnose(db, c["id"], k) for k in ("main", "verify")}
    st["review"] = len(delivery.review_list(db, c["id"]))
    return st


def m_delivery_refresh(a):
    """The real work behind "به‌روزرسانی وضعیت و آمار با AI".

    Re-reads contacts and history, re-derives every state, stores an audit row,
    and returns the report. It is not a re-display of the previous numbers.
    """
    delivery, db = _delivery()
    if a.get("campaign_id"):
        c, db = _camp(a)
        return delivery.refresh(db, c["id"], source=str(a.get("source") or "ai"))
    reports = []
    for row in db.conn.execute("SELECT id FROM campaigns ORDER BY id DESC LIMIT 20").fetchall():
        reports.append(delivery.refresh(db, row["id"], source="ai"))
    return {"campaigns": reports, "count": len(reports)}


def m_delivery_contacts(a):
    """One group of one campaign, with search and paging — feeds the stats page."""
    delivery, db = _delivery()
    c, db = _camp(a)
    kind = str(a.get("kind") or "main")
    state = a.get("state") or None
    reach = a.get("reach") or None
    q = str(a.get("query") or "").strip()
    limit = min(int(a.get("limit") or 100), 500)
    offset = max(int(a.get("offset") or 0), 0)
    sql = ("SELECT d.*, c.display_name, c.phone FROM contact_deliveries d"
           " LEFT JOIN contacts c ON c.account=d.account AND c.guid=d.guid"
           " WHERE d.campaign_id=? AND d.kind=?")
    args = [c["id"], kind]
    if state:
        sql += " AND d.state=?"
        args.append(state)
    if reach:
        sql += " AND d.reach=?"
        args.append(reach)
    if q:
        sql += " AND (c.display_name LIKE ? OR c.phone LIKE ? OR d.guid LIKE ?)"
        args += ["%%%s%%" % q] * 3
    total = db.conn.execute("SELECT COUNT(*) c FROM (%s)" % sql, args).fetchone()["c"]
    rows = db.conn.execute(sql + " ORDER BY d.id LIMIT ? OFFSET ?", args + [limit, offset]).fetchall()
    return {"total": total, "offset": offset, "limit": limit,
            "items": [{"guid": r["guid"], "name": r["display_name"] or "",
                       "phone": r["phone"] or "", "state": r["state"], "reach": r["reach"],
                       "attempts": r["attempts"], "reason": r["reason"],
                       "server_message_id": r["server_message_id"],
                       "last_attempt_at": r["last_attempt_at"],
                       "last_checked": r["last_checked"]} for r in rows]}


def m_status_refresh(a):
    """«به‌روزرسانی وضعیت ارسال» — re-read the real rows; never sends anything."""
    delivery, db = _delivery()
    c, db = _camp(a)
    rep = delivery.status_report(db, c["id"], source=str(a.get("source") or "status_button"))
    db.add_audit("status_refreshed",
                 "campaign=%s main_sent=%s verify_sent=%s unknown=%s needs_review=%s" % (
                     c["id"], rep["main"]["sent"], rep["verify"]["sent"],
                     rep["main"]["unknown"] + rep["verify"]["unknown"], rep["needs_review"]),
                 account=c.get("account") or "")
    return rep


def m_delivery_sync(a):
    """Import the account's current contacts into the campaign's rows.

    Contacts added after the campaign was created have no row, so they would
    never be queued. This re-materialises them (and re-derives reachability)
    instead of asking the user to rebuild the campaign.
    """
    delivery, db = _delivery()
    c, db = _camp(a)
    delivery.recover(db)
    def _people(kind):
        text = delivery.text_for(db, c["id"], kind)
        if not text:
            return 0
        return db.conn.execute(
            "SELECT COUNT(DISTINCT guid) c FROM contact_deliveries"
            " WHERE campaign_id=? AND kind=? AND text_id=?", (c["id"], kind, text["id"])).fetchone()["c"]
    before = _people("main")
    res = delivery.sync(db, c["id"])
    after = _people("main")
    return {"campaign_id": c["id"], "created": res.get("rows", 0),
            "created_contacts": max(0, after - before),
            "stats": delivery.stats(db, c["id"]),
            "diagnose": {k: delivery.diagnose(db, c["id"], k) for k in ("main", "verify")}}


def m_delivery_preview(a):
    """What the next run would do — computed from the engine queue, not guessed."""
    delivery, db = _delivery()
    c, db = _camp(a)
    kind = str(a.get("kind") or "main")
    limit = int(a.get("limit") or 0)
    # An interrupted attempt must be settled before it can be previewed, otherwise
    # the preview would silently imply it was never attempted.
    delivery.recover(db)
    queue = delivery.queue(db, c["id"], kind, limit=limit)
    block = delivery._kind_block(db, c["id"], kind)
    text = delivery.text_for(db, c["id"], kind)
    cap = {}
    try:
        cap = limits_engine.capacity(db, c["account"], requested=len(queue))
    except Exception:
        cap = {"blocked": False, "reason": "", "wait_remaining_s": 0, "capacity": len(queue)}
    s = store.load_settings()
    pname, conc, delay = PROFILES[s["profile"]]
    est = int(len(queue) * ((delay[0] + delay[1]) / 2.0) / conc / 60) + 1 if queue else 0
    names = {}
    for r in db.conn.execute(
            "SELECT guid, display_name FROM contacts WHERE account=?", (c["account"],)).fetchall():
        names[r["guid"]] = r["display_name"] or ""
    token = "d%d" % int(time.time() * 1000)
    _prepared.clear()
    _prepared[token] = [{
        "acc": c["account"], "kind": "announce" if kind == "main" else "verify",
        "items": [(r["guid"], _render_delivery_text(text["body"], r["guid"], names)) for r in queue],
        "done_file": store.sent_name(c["account"], text["body"]),
        "tag": "campaign=%s" % c["id"],
        "names": [names.get(r["guid"], "") for r in queue],
        "info": {"acc": c["account"], "this_run": len(queue), "campaign_id": c["id"]},
        "delivery": {"campaign_id": c["id"], "kind": kind},
    }]
    return {"token": token, "campaign_id": c["id"], "kind": kind,
            "queue": len(queue), "total_owed": block["remaining"],
            "blocked": bool(cap.get("blocked")), "reason": cap.get("reason", ""),
            "wait_s": cap.get("wait_remaining_s", 0), "capacity": cap.get("capacity", len(queue)),
            "est_min": est, "profile": pname,
            "sample": [{"name": names.get(r["guid"], ""), "guid": r["guid"]}
                       for r in queue[:5]],
            "text": (text or {}).get("body", ""),
            "already": {"sent": block["sent"], "confirmed": block["confirmed"],
                        "failed": block["failed"], "unknown": block["unknown"],
                        "restricted": block["restricted"], "unreachable": block["unreachable"]}}


def _render_delivery_text(body, guid, names):
    """Fill the personal tokens from the stored contact row, never from guesses."""
    u = {"phone": "", "first_name": names.get(guid, "")}
    row = _get_db().conn.execute(
        "SELECT phone, display_name FROM contacts WHERE guid=? LIMIT 1", (guid,)).fetchone()
    if row:
        u["phone"] = row["phone"] or ""
        u["first_name"] = row["display_name"] or u["first_name"]
    text, _ = _fill_slim(body, u, store.load_settings()["phone_fmt"])
    return text


def m_delivery_start(a):
    """The send button. Consumes the engine queue; refuses a blocked account."""
    token = str(a.get("token") or "")
    plans = _prepared.pop(token, None)
    if not plans:
        raise RuntimeError("پیش‌نمایش منقضی شده؛ دوباره آماده‌سازی کنید.")
    delivery, db = _delivery()
    delivery.recover(db)          # a crashed attempt is unknown, never resent
    return m_job_start({"token": _stash(plans)})


def _stash(plans):
    token = "s%d" % int(time.time() * 1000)
    _prepared[token] = plans
    return token


def m_delivery_stop(a):
    return m_job_cancel(a)


def m_delivery_progress(a):
    snap = m_job_status(a)
    delivery, db = _delivery()
    if a.get("campaign_id"):
        c, db = _camp(a)
        snap["engine"] = delivery.stats(db, c["id"], a.get("kind") or None)
    return snap


def m_delivery_report(a):
    """The final report of one campaign, computed from rows (not counters)."""
    delivery, db = _delivery()
    c, db = _camp(a)
    return {"campaign": {"id": c["id"], "name": c["name"], "account": c["account"]},
            "main": delivery._kind_block(db, c["id"], "main"),
            "verify": delivery._kind_block(db, c["id"], "verify"),
            "reach": delivery.stats(db, c["id"])["by_reach"],
            "duplicates": delivery.duplicate_count(db, c["id"]),
            "needs_review": delivery.review_list(db, c["id"]),
            "last_refresh": delivery.stats(db, c["id"], "main")["last_refresh"]}


def m_delivery_review(a):
    delivery, db = _delivery()
    c, db = _camp(a)
    rows = delivery.review_list(db, c["id"], a.get("kind") or None)
    return {"count": len(rows), "items": rows}


def m_delivery_resolve(a):
    """A human decision on an unproven send: retry, assume_sent or skip."""
    delivery, db = _delivery()
    c, db = _camp(a)
    ok = delivery.resolve_unknown(db, c["id"], str(a.get("kind") or "main"),
                                  str(a["guid"]), str(a.get("decision") or ""))
    db.add_audit("delivery_resolve", "campaign=%s guid=%s decision=%s ok=%s"
                 % (c["id"], a.get("guid"), a.get("decision"), ok), account=c["account"])
    return {"resolved": ok}


def m_delivery_confirm(a):
    """Record a real confirmation for someone who really received the main text."""
    delivery, db = _delivery()
    c, db = _camp(a)
    ok, why = delivery.confirm(db, c["id"], str(a["guid"]))
    return {"confirmed": ok, "reason": why}


def m_delivery_confirmed_from_reply(a):
    """A reply is evidence, not proof: the caller must pass what it observed."""
    delivery, db = _delivery()
    c, db = _camp(a)
    text = str(a.get("reply") or "")
    verdict = _classify_reply(text)
    if verdict["confirmation"] and verdict["confidence"] >= 0.6:
        ok, why = delivery.confirm(db, c["id"], str(a["guid"]))
        return {"confirmed": ok, "reason": why, "verdict": verdict}
    return {"confirmed": False, "reason": "not_evidence", "verdict": verdict}


_STOP_WORDS = ("لغو", "توقف", "مزاحم", "اسپم", "stop", "unsubscribe", "إلغاء", "إيقاف")
_CONFIRM_WORDS = ("تایید", "تأیید", "تاییدیه", "بله", "اوکی", "ok", "confirm", "تأكيد", "نعم")
_QUESTION_WORDS = ("؟", "?", "چیه", "چرا", "چطور", "what", "why", "كيف", "لماذا")


def _classify_reply(text):
    """Reply understanding with explicit evidence.

    Deliberately conservative: a stop request wins over everything, a
    confirmation needs a confirmation cue, and anything else is 'unrelated' or
    'ambiguous' so it lands in the review list instead of a guessed state.
    """
    t = (text or "").strip().lower()
    if not t:
        return {"kind": "empty", "confirmation": False, "stop": False, "confidence": 0.0}
    if any(w in t for w in _STOP_WORDS):
        return {"kind": "stop_request", "confirmation": False, "stop": True, "confidence": 0.9}
    hits = [w for w in _CONFIRM_WORDS if w in t]
    if hits:
        return {"kind": "confirmation", "confirmation": True, "stop": False,
                "confidence": min(0.9, 0.55 + 0.1 * len(hits)), "evidence": hits}
    if any(w in t for w in _QUESTION_WORDS):
        return {"kind": "question", "confirmation": False, "stop": False, "confidence": 0.6}
    if len(t.split()) <= 2:
        return {"kind": "ambiguous", "confirmation": False, "stop": False, "confidence": 0.3}
    return {"kind": "unrelated", "confirmation": False, "stop": False, "confidence": 0.4}


# ------------------------------------------------------------------ dispatcher
# The AI layer was removed from the app (executive order §1). These prefixes are
# refused here as well, so nothing in the installed app can reach a chat, model
# or "Art" endpoint even through a stray bridge call. The delivery engine,
# accounts, contacts and stored data are untouched.
_AI_METHOD_PREFIXES = ("ai_", "art_", "engine_", "llm_", "model_")


def call(method, args_json="{}"):
    try:
        a = json.loads(args_json or "{}")
        if any(str(method).startswith(p) for p in _AI_METHOD_PREFIXES):
            return json.dumps({"ok": False, "code": "AI_REMOVED",
                               "error": "این قابلیت هوش مصنوعی از برنامه حذف شده است."},
                              ensure_ascii=False)
        fn = globals().get("m_" + method)
        if fn is None or not callable(fn):
            return json.dumps({"ok": False, "error": "متد ناشناخته: " + method, "code": "NO_METHOD"})
        data = fn(a)
        return json.dumps({"ok": True, "data": to_plain(data)}, ensure_ascii=False)
    except Exception as e:
        code = type(e).__name__
        return json.dumps({"ok": False, "error": friendly_error(e), "code": code}, ensure_ascii=False)
