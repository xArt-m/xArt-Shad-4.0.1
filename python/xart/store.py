"""Local persistent data (ported from ShadSender data files, one JSON per kind)."""
import json, os, re, threading
from .util import *

_lock = threading.RLock()
ROOT = None  # set by bridge.init

def init(root):
    global ROOT
    ROOT = root
    os.makedirs(root, exist_ok=True)

def p(name):
    return os.path.join(ROOT, name)

def jload(name, default):
    try:
        with open(p(name), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default

def jsave(name, data):
    with _lock:
        tmp = p(name) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, p(name))

def read_text(name, default):
    try:
        with open(p(name), encoding="utf-8") as f:
            t = f.read().strip()
        if t:
            return t
    except Exception:
        pass
    return default

def write_text(name, t):
    with _lock, open(p(name), "w", encoding="utf-8") as f:
        f.write(t.strip())

def read_set(name):
    try:
        with open(p(name), encoding="utf-8") as f:
            return set(x.strip() for x in f if x.strip())
    except Exception:
        return set()

def append_line(name, line):
    """Append one non-empty line, always starting on a fresh line.

    Older writers produced files without a trailing newline; appending to those
    used to glue two values together ("u2" + "u3"), which could hide a contact id
    from the duplicate check. The boundary is repaired here, once.
    """
    if not str(line).strip():
        return
    path = p(name)
    needs_newline = False
    try:
        if os.path.getsize(path) > 0:
            with open(path, "rb") as f:
                f.seek(-1, os.SEEK_END)
                needs_newline = f.read(1) not in (b"\n", b"\r")
    except OSError:
        needs_newline = False
    with _lock, open(path, "a", encoding="utf-8") as f:
        if needs_newline:
            f.write("\n")
        f.write(str(line).rstrip("\n") + "\n")

def count_lines(name):
    return len(read_set(name))

# ---- settings / templates ----
def load_settings():
    s = dict(DEFAULTS)
    d = jload("settings.json", {})
    if isinstance(d, dict):
        s.update(d)
    if s["profile"] not in PROFILES: s["profile"] = "2"
    if s["order"] not in ("new", "old"): s["order"] = "new"
    if s["phone_fmt"] not in ("09", "+98"): s["phone_fmt"] = "09"
    return s

def save_settings(s):
    jsave("settings.json", s)

def load_msg():  return read_text("message.txt", DEFAULT_MSG)
def load_tpl():  return read_text("verify_template.txt", DEFAULT_TPL)

def save_msg(t):
    old = read_text("message.txt", "")
    if old and old != t.strip():
        hist = jload("message_versions.json", [])
        hist.append({"text": old, "hash": md5_8(old), "at": now_s()})
        jsave("message_versions.json", hist[-20:])
    write_text("message.txt", t)

def restore_prev_msg():
    hist = jload("message_versions.json", [])
    if not hist:
        return None
    last = hist.pop()
    jsave("message_versions.json", hist)
    write_text("message.txt", last["text"])
    return last["text"]

# ---- paths ----
def sent_name(acc, msg):  return "sent_%s_%s.txt" % (acc, md5_8(msg))
def ver_name(acc, tpl):   return "ver_%s_%s.txt" % (acc, md5_8(tpl))

def _files(prefix, acc):
    pat = re.compile(r"^%s_%s_([0-9a-f]{8})\.txt$" % (prefix, re.escape(acc)))
    out = []
    for f in sorted(os.listdir(ROOT)):
        m = pat.match(f)
        if m:
            out.append((m.group(1), f))
    return out

def sent_files(acc): return _files("sent", acc)
def ver_files(acc):  return _files("ver", acc)

def campaign_register(msg):
    h = md5_8(msg)
    c = jload("campaigns.json", {})
    if h not in c:
        c[h] = {"preview": msg.replace("\n", " ")[:50], "created": now_s()}
        jsave("campaigns.json", c)
    return h

def account_campaigns(acc):
    meta = jload("campaigns.json", {})
    return [{"hash": h, "count": count_lines(f),
             "preview": meta.get(h, {}).get("preview", "(متن ناشناخته)"), "file": f}
            for h, f in sent_files(acc)]

def get_last_run(acc, h):  return jload("state.json", {}).get("%s|%s" % (acc, h))
def set_last_run(acc, h, ts):
    st = jload("state.json", {}); st["%s|%s" % (acc, h)] = ts; jsave("state.json", st)
def get_state(k, d=None):  return jload("state.json", {}).get(k, d)
def set_state(k, v):
    st = jload("state.json", {}); st[k] = v; jsave("state.json", st)

# ---- exclude list ----
def load_exclude():
    ex = set()
    for x in read_text("exclude.txt", "").splitlines():
        x = x.strip().lower()
        if not x: continue
        ex.add(x)
        if re.fullmatch(r"[+\d\s\-]+", x):
            ex.add(fmt_phone(x))
    return ex

def is_excluded(u, ex):
    guid = str(g(u, "user_guid", "") or g(u, "guid", "")).lower()
    un = str(g(u, "username", "") or "").lower()
    ph = fmt_phone(g(u, "phone"))
    return guid in ex or bool(un and un in ex) or bool(ph and ph in ex)

def history_add(line):
    append_line("history.txt", "%s | %s" % (now_s(), line))

def history_tail(n=60):
    try:
        with open(p("history.txt"), encoding="utf-8") as f:
            return f.read().strip().splitlines()[-n:]
    except Exception:
        return []

# ---- accounts registry (names only; no secrets) ----
def acc_registry():
    return jload("accounts.json", {})

def acc_set(acc, **kw):
    r = acc_registry(); r.setdefault(acc, {}).update(kw); jsave("accounts.json", r)

def acc_del(name):
    r = acc_registry(); r.pop(name, None); jsave("accounts.json", r)
