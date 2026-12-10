# Changelog
# shad4: tayid shomare: har mokhatab shomare-ye khodash (09... ya +98), entekhab-e mokhatab (ghabli-ha ya hame),
#        "dry" = nemayesh bedun ersal, tashkhis-e moshkel (chand nafar bedun shomare),
#        list-e mostasna, ersal be chand account pey-dar-pey, {name}, noskhe-ye menu va tanzimat-e bishtar
# shad3: menu-ye goruh-bandi, campaign-ha, backup, kond-shodan khodkar, eslah-e bug-e file-haye account-haye hamnam
VERSION = "shad4"
import fa

import asyncio
import hashlib
import json
import os
import random
import re
import select
import shutil
import sys
import time

try:
    from darkob.TheShad import Shad
except ImportError:
    print("darkob nasbe nist. Aval: pip install darkob")
    sys.exit(1)

BASE = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.getcwd()
MSG_FILE = os.path.join(BASE, "message.txt")
TPL_FILE = os.path.join(BASE, "verify_template.txt")
SET_FILE = os.path.join(BASE, "settings.json")
HIST_FILE = os.path.join(BASE, "history.txt")
CAMP_FILE = os.path.join(BASE, "campaigns.json")
STATE_FILE = os.path.join(BASE, "state.json")
EX_FILE = os.path.join(BASE, "exclude.txt")
VER_FILE = os.path.join(BASE, "VERSIONS.txt")
SESS_DIR = os.path.expanduser("~/.darkob/sessions")
PLATFORM = "shad_android"

# profile: (esm, tedad hamzaman, takhir bein payam-ha)
PROFILES = {
    "1": ("aman", 1, (3.0, 6.0)),
    "2": ("motevaset", 2, (1.0, 2.0)),
    "3": ("sari (risk)", 4, (0.4, 0.8)),
}

DEFAULTS = {
    "profile": "2",
    "report_every": 15,
    "order": "new",
    "only_days": 0,
    "max_per_run": 0,
    "fail_streak": 6,
    "auto_slow": True,
    "phone_fmt": "09",
}

DEFAULT_MSG = "سلام دانش‌آموزان عزیز\nفردا مدرسه تعطیل است. لطفاً هیچ‌کس مدرسه نیاید."
DEFAULT_TPL = "شماره ثبت شده شما\n({phone})\nدرست است؟"
PHONE_TOKENS = ("{phone}", "{shomare}", "شماره اکانت شاد مخاطب")
NO_POLL = False
STOP_ALL = False


# ================= abzar-haye payeh =================
def g(o, k, d=None):
    try:
        v = o[k]
    except Exception:
        v = getattr(o, k, d)
    return d if v is None else v


def last_ts(u):
    ts = g(u, "last_online")
    if not ts:
        ts = g(g(u, "online_time", {}), "exact_time", 0)
    try:
        return int(ts or 0)
    except Exception:
        return 0


def fmt(ts):
    if not ts:
        return "namalum"
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(ts))


def now_s():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def uname(u):
    return (str(g(u, "first_name", "")) + " " + str(g(u, "last_name", ""))).strip() or "(bedun esm)"


def fmt_phone(p, style="09"):
    d = re.sub(r"\D", "", str(p or ""))
    if d.startswith("0098"):
        d = "98" + d[4:]
    if d.startswith("98") and len(d) == 12:
        d = "0" + d[2:]
    elif len(d) == 10 and d.startswith("9"):
        d = "0" + d
    if style == "+98" and d.startswith("09") and len(d) == 11:
        return "+98" + d[1:]
    return d


def fill(text, u, style="09"):
    """Jaygozin-e shomare va esm-e hamin mokhatab dar matn."""
    ph = fmt_phone(g(u, "phone"), style)
    out = text
    for tok in PHONE_TOKENS:
        out = out.replace(tok, ph)
    out = out.replace("{name}", str(g(u, "first_name", "") or "").strip())
    return out, ph


def jload(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def jsave(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)


def read_text(path, default):
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            t = f.read().strip()
        if t:
            return t
    return default


def write_text(path, t):
    with open(path, "w", encoding="utf-8") as f:
        f.write(t.strip())


def count_lines(p):
    try:
        with open(p, encoding="utf-8") as f:
            return sum(1 for x in f if x.strip())
    except Exception:
        return 0


def read_set(p):
    try:
        with open(p, encoding="utf-8") as f:
            return set(x.strip() for x in f if x.strip())
    except Exception:
        return set()


def md5_8(t):
    return hashlib.md5(t.encode("utf-8")).hexdigest()[:8]


def log_history(line):
    with open(HIST_FILE, "a", encoding="utf-8") as f:
        f.write("%s | %s\n" % (now_s(), line))


# ================= tanzimat =================
def load_settings():
    s = dict(DEFAULTS)
    d = jload(SET_FILE, {})
    if isinstance(d, dict):
        s.update(d)
    if s["profile"] not in PROFILES:
        s["profile"] = "2"
    if s["order"] not in ("new", "old"):
        s["order"] = "new"
    if s["phone_fmt"] not in ("09", "+98"):
        s["phone_fmt"] = "09"
    return s


def save_settings(s):
    jsave(SET_FILE, s)


def load_msg():
    return read_text(MSG_FILE, DEFAULT_MSG)


def load_tpl():
    return read_text(TPL_FILE, DEFAULT_TPL)


# ================= list-e mostasna =================
def load_exclude():
    ex = set()
    try:
        with open(EX_FILE, encoding="utf-8") as f:
            for x in f:
                x = x.strip().lower()
                if not x:
                    continue
                ex.add(x)
                if re.fullmatch(r"[+\d\s\-]+", x):
                    ex.add(fmt_phone(x))
    except Exception:
        pass
    return ex


def is_excluded(u, ex):
    guid = str(g(u, "user_guid", "")).lower()
    un = str(g(u, "username", "") or "").lower()
    ph = fmt_phone(g(u, "phone"))
    return guid in ex or (un and un in ex) or (ph and ph in ex)


def apply_exclude(users):
    ex = load_exclude()
    if not ex:
        return users, 0
    keep = [u for u in users if not is_excluded(u, ex)]
    return keep, len(users) - len(keep)


def exclude_menu():
    while True:
        print("\n--- List-e mostasna (be in-ha payam nemirad) ---")
        print("Tedad:", count_lines(EX_FILE))
        print("1) Ezafe kardan (shomare, username ya shenase; ba virgool jodakonid)")
        print("2) Namayesh")
        print("3) Pak kardan hame")
        print("0) Bargasht")
        ch = input("Adad: ").strip()
        if ch == "0":
            return
        if ch == "1":
            v = input("Mored-ha: ").strip()
            items = [x for x in re.split(r"[,\s]+", v) if x]
            if items:
                with open(EX_FILE, "a", encoding="utf-8") as f:
                    for x in items:
                        f.write(x + "\n")
                print("%d mored ezafe shod." % len(items))
        elif ch == "2":
            if os.path.exists(EX_FILE):
                print(read_text(EX_FILE, "(khali)"))
            else:
                print("(khali)")
        elif ch == "3":
            if input("Hame pak shavad? (yes): ").strip() == "yes" and os.path.exists(EX_FILE):
                os.remove(EX_FILE)
                print("Pak shod.")


# ================= campaign-ha va list-haye ersal =================
def sent_path(acc, msg):
    return os.path.join(BASE, "sent_%s_%s.txt" % (acc, md5_8(msg)))


def load_sent(acc, msg):
    return read_set(sent_path(acc, msg))


def _files(prefix, acc):
    pat = re.compile(r"^%s_%s_([0-9a-f]{8})\.txt$" % (prefix, re.escape(acc)))
    out = []
    for f in sorted(os.listdir(BASE)):
        m = pat.match(f)
        if m:
            out.append((m.group(1), os.path.join(BASE, f)))
    return out


def sent_files(acc):
    return _files("sent", acc)


def ver_files(acc):
    return _files("ver", acc)


def campaign_register(msg):
    h = md5_8(msg)
    c = jload(CAMP_FILE, {})
    if h not in c:
        c[h] = {"preview": msg.replace("\n", " ")[:50], "created": now_s()}
        jsave(CAMP_FILE, c)
    return h


def account_campaigns(acc):
    meta = jload(CAMP_FILE, {})
    out = []
    for h, p in sent_files(acc):
        pv = meta.get(h, {}).get("preview", "(matn nashenakhte)")
        out.append((h, count_lines(p), pv, p))
    return out


def get_last_run(acc, h):
    return jload(STATE_FILE, {}).get("%s|%s" % (acc, h))


def set_last_run(acc, h, ts):
    st = jload(STATE_FILE, {})
    st["%s|%s" % (acc, h)] = ts
    jsave(STATE_FILE, st)


# ================= account-ha =================
def list_sessions():
    if not os.path.isdir(SESS_DIR):
        return []
    return sorted(f[:-4] for f in os.listdir(SESS_DIR) if f.endswith(".max"))


def pick_account():
    s = list_sessions()
    last = jload(STATE_FILE, {}).get("last_account", "")
    if s:
        print("Account-haye vared-shode:")
        for i, n in enumerate(s, 1):
            print("  %d) %s%s" % (i, n, "   <-- akharin" if n == last else ""))
        extra = (" | Enter = %s" % last) if last in s else ""
        print("Adad ya esm jadid (mesl acc2) bezanid" + extra)
    else:
        print("Hanuz accounti nist. Yek esm bezanid (mesl acc1)")
    v = input("Account: ").strip()
    if not v and last in s:
        v = last
    if v.isdigit() and 1 <= int(v) <= len(s):
        v = s[int(v) - 1]
    if not v:
        return ""
    if not re.fullmatch(r"[A-Za-z0-9_\-]+", v):
        print("Esm faghat harf-e englisi, adad, _ va - bashad.")
        return ""
    st = jload(STATE_FILE, {})
    st["last_account"] = v
    jsave(STATE_FILE, st)
    return v


def new_client(acc):
    return Shad(session=acc, platform=PLATFORM, show_welcome=False)


async def close(client):
    try:
        r = client.disconnect()
        if asyncio.iscoroutine(r):
            await r
    except Exception:
        pass


async def fetch_users(client, my_guid):
    res = await client.get_contacts()
    users = []
    for u in g(res, "users", []):
        guid = g(u, "user_guid")
        if not guid or guid == my_guid or g(u, "is_deleted", False):
            continue
        users.append(u)
    users.sort(key=last_ts, reverse=True)
    return users


async def start_client(acc):
    client = new_client(acc)
    await client.start()
    me = await client.get_me()
    my_guid = g(g(me, "user", {}), "user_guid")
    return client, my_guid, me


def select_targets(users, s, use_filter=True):
    out = list(users)
    days = int(s.get("only_days", 0) or 0)
    if use_filter and days > 0:
        lim = int(time.time()) - days * 86400
        out = [u for u in out if last_ts(u) >= lim]
    if s["order"] == "new":
        out.sort(key=last_ts, reverse=True)
    else:
        out.sort(key=lambda u: (last_ts(u) == 0, last_ts(u)))
    return out


def run(fn, *args):
    """True = ok (ya khata), False = Ctrl+C"""
    try:
        asyncio.run(fn(*args))
    except KeyboardInterrupt:
        print("\nMotevaghef shod.")
        return False
    except Exception as e:
        print("Khata:", type(e).__name__, str(e)[:300])
    return True


# ================= lagh-v ba 'no' =================
def poll_cancel():
    global NO_POLL
    if NO_POLL:
        return False
    try:
        r, _, _ = select.select([sys.stdin], [], [], 0)
        if r:
            line = sys.stdin.readline().strip().lower()
            return line in ("no", "n", "cancel", "stop")
    except Exception:
        NO_POLL = True
        print("(Dar in mohit 'no' kar nemikone; baraye tavaghof dokme stop ya Ctrl+C)")
    return False


# ================= moteor-e ersal (moshtarak) =================
async def run_send(client, acc, items, done_path, tag, s):
    """items: list of (guid, text). Har ersal-e movafagh dar done_path sabt mishavad."""
    pname, conc, delay = PROFILES[s["profile"]]
    every = max(1, int(s["report_every"]))
    streak_max = max(1, int(s["fail_streak"]))
    auto_slow = bool(s["auto_slow"])
    total = len(items)

    q = asyncio.Queue()
    for it in items:
        q.put_nowait(it)
    st = {"ok": 0, "fail": 0, "processed": 0, "stop": False, "streak": 0,
          "reason": "", "t0": time.time(), "slow": 1.0}
    sf = open(done_path, "a", encoding="utf-8")

    def report():
        el = max(time.time() - st["t0"], 0.1)
        rate = st["processed"] / el
        left = total - st["processed"]
        eta = int(left / rate / 60) + 1 if rate > 0 and left > 0 else 0
        print("[%s] %d/%d | movafagh %d | namovafagh %d | %.1f/sanie | baghi %d | ~%d daghighe"
              % (time.strftime("%H:%M:%S"), st["processed"], total, st["ok"],
                 st["fail"], rate, left, eta))

    async def worker():
        while not st["stop"]:
            try:
                guid, text = q.get_nowait()
            except asyncio.QueueEmpty:
                return
            try:
                await client.send_message(guid, text)
                st["ok"] += 1
                st["streak"] = 0
                st["slow"] = max(1.0, st["slow"] * 0.97)
                sf.write(guid + "\n")
                sf.flush()
            except Exception as e:
                st["fail"] += 1
                st["streak"] += 1
                if auto_slow:
                    st["slow"] = min(4.0, st["slow"] * 1.5)
                print("Khata:", type(e).__name__, str(e)[:100])
                if st["streak"] >= streak_max:
                    st["stop"] = True
                    st["reason"] = "khata-ye pey-dar-pey"
                    return
                await asyncio.sleep(10)
            st["processed"] += 1
            if st["processed"] % every == 0:
                report()
            await asyncio.sleep(random.uniform(*delay) * st["slow"])

    async def watcher():
        global STOP_ALL
        while not st["stop"]:
            if poll_cancel():
                st["stop"] = True
                st["reason"] = "laghv tavasot shoma"
                STOP_ALL = True
                print(">>> Laghv shod. Montazer tamam shodan payam-haye dar-hal-ersal...")
                return
            await asyncio.sleep(0.3)

    print("Sor'at: %s (hamzaman %d) | Baraye laghv benevisid: no  (va Enter)" % (pname, conc))
    wt = asyncio.create_task(watcher())
    try:
        await asyncio.gather(*[worker() for _ in range(conc)])
    finally:
        st["stop"] = True
        wt.cancel()
        sf.close()
        left = q.qsize()
        report()
        print("Payan. Movafagh: %d | Namovafagh: %d | Ersal-nashode: %d"
              % (st["ok"], st["fail"], left))
        if st["reason"]:
            print("Dalil tavaghof:", st["reason"])
        if left or st["fail"]:
            print("Dafe-ye bad hamin amaliyat ro bezanid; faghat baghi-mande-ha mirand.")
        log_history("ver=%s acc=%s %s ok=%d fail=%d baghi=%d %s"
                    % (VERSION, acc, tag, st["ok"], st["fail"], left, st["reason"]))
    return st


def ask_limit(n, s):
    cap = int(s.get("max_per_run", 0) or 0)
    lim = input("Chand nafar? (Enter = hame%s): " % (", sagf tanzimat %d" % cap if cap else "")).strip()
    k = n
    if lim.isdigit() and int(lim) > 0:
        k = min(n, int(lim))
    if cap > 0:
        k = min(k, cap)
    return k


def preview(users, items, n=5):
    print("--- nemune %d payam avval (ersal nemishavad) ---" % min(n, len(items)))
    for u, (guid, text) in list(zip(users, items))[:n]:
        print("[%s]" % uname(u))
        print(text)
        print("..........")


# ================= ersal hamegani =================
async def do_send(acc, auto=False):
    s = load_settings()
    msg = load_msg()
    h = campaign_register(msg)
    style = s["phone_fmt"]
    t_start = int(time.time())
    client, my_guid, _ = await start_client(acc)
    try:
        allu = await fetch_users(client, my_guid)
        users = select_targets(allu, s)
        users, nex = apply_exclude(users)
        done = load_sent(acc, msg)
        todo = [u for u in users if g(u, "user_guid") not in done]
        print("Kol mokhatabin:", len(allu))
        if len(users) + nex != len(allu):
            print("Ba filter 'faghat %d ruz akhir':" % int(s["only_days"]), len(users) + nex)
        if nex:
            print("Dar list-e mostasna:", nex)
        print("Ghablan ersal shode (baraye in matn):", len(users) - len(todo))
        print("Baghi-mande:", len(todo))
        last = get_last_run(acc, h)
        if last and todo:
            newly = sum(1 for u in todo if last_ts(u) > last)
            print("Az akharin ejra (%s) in tedad az baghi-mande-ha online shodan: %d"
                  % (fmt(last), newly))
        if not todo:
            print("Hame ersal shode. Baraye matn jadid, matn ro avaz konid.")
            return
        cap = int(s.get("max_per_run", 0) or 0)
        if auto:
            k = min(len(todo), cap) if cap > 0 else len(todo)
        else:
            k = ask_limit(len(todo), s)
        todo = todo[:k]
        items = [(g(u, "user_guid"), fill(msg, u, style)[0]) for u in todo]
        if not auto:
            print("------ matn ------")
            print(msg)
            print("------------------")
            print("Tedad in dor:", len(todo), "| tartib:",
                  "jadid-tarin avval" if s["order"] == "new" else "ghadim-tarin avval")
            ans = input("yes = shoroo | dry = nemayesh bedun ersal : ").strip().lower()
            if ans == "dry":
                preview(todo, items)
                return
            if ans != "yes":
                print("Laghv shod.")
                return
        await run_send(client, acc, items, sent_path(acc, msg), "matn=%s" % h, s)
        set_last_run(acc, h, t_start)
    finally:
        await close(client)


def multi_send():
    global STOP_ALL
    ss = list_sessions()
    if len(ss) < 2:
        print("Hadeaghal 2 account vared-shode lazem ast.")
        return
    for i, n in enumerate(ss, 1):
        print("  %d) %s" % (i, n))
    v = input("Shomare-ye account-ha ba virgool (mesl 1,3) ya all: ").strip().lower()
    chosen = []
    if v == "all":
        chosen = list(ss)
    else:
        for x in re.split(r"[,\s]+", v):
            if x.isdigit() and 1 <= int(x) <= len(ss) and ss[int(x) - 1] not in chosen:
                chosen.append(ss[int(x) - 1])
    if not chosen:
        print("Chizi entekhab nashod.")
        return
    s = load_settings()
    print("\nAccount-ha:", ", ".join(chosen))
    print("------ matn ------")
    print(load_msg())
    print("------------------")
    print("Sor'at: %s | hadd har account: %s" %
          (PROFILES[s["profile"]][0], s["max_per_run"] or "bedun mahdudiat"))
    print("Har account faghat be mokhatabin-e khodash mifrestad va list ersal-e jodagane darad.")
    if input("Baraye shoroo benevisid yes: ").strip() != "yes":
        print("Laghv shod.")
        return
    STOP_ALL = False
    for i, acc in enumerate(chosen, 1):
        print("\n===== Account %d/%d: %s =====" % (i, len(chosen), acc))
        ok = run(do_send, acc, True)
        if ok is False or STOP_ALL:
            print("Laghv shod; account-haye baghi-mande ejra nashodand.")
            break
        if i < len(chosen):
            print("15 sanie sabr (Ctrl+C = tavaghof)...")
            try:
                time.sleep(15)
            except KeyboardInterrupt:
                print("Tavaghof.")
                break


# ================= tayid shomare =================
async def do_verify(acc):
    s = load_settings()
    tpl = load_tpl()
    style = s["phone_fmt"]
    print("Be chi kasani?")
    print("  1) Kasani ke ghablan etelaiye gereftand")
    print("  2) Hame mokhatabin")
    aud = input("Adad: ").strip()
    got = None
    if aud == "1":
        camps = account_campaigns(acc)
        if not camps:
            print("Baraye in account ersal hamegani-i sabt nashode. Gozine 2 (hame mokhatabin) ra bezanid.")
            return
        print("Ersal-haye ghabli in account:")
        for i, (h, n, pv, p) in enumerate(camps, 1):
            print("  %d) %d nafar | %s" % (i, n, pv))
        print("  0) hame-ye ersal-ha")
        ch = input("Adad: ").strip()
        if ch == "0":
            paths = [c[3] for c in camps]
        elif ch.isdigit() and 1 <= int(ch) <= len(camps):
            paths = [camps[int(ch) - 1][3]]
        else:
            print("Adad na-motabar.")
       
            return
        got = set()
        for p in paths:
            got |= read_set(p)
    elif aud != "2":
        print("Adad na-motabar.")
        return

    client, my_guid, _ = await start_client(acc)
    try:
        allu = await fetch_users(client, my_guid)
        users = select_targets(allu, s, use_filter=False)
        users, nex = apply_exclude(users)
        cand = users if got is None else [u for u in users if g(u, "user_guid") in got]
        done_path = os.path.join(BASE, "ver_%s_%s.txt" % (acc, md5_8(tpl)))
        done = read_set(done_path)
        items = []
        targets = []
        nophone = 0
        asked = 0
        for u in cand:
            guid = g(u, "user_guid")
            if guid in done:
                asked += 1
                continue
            text, ph = fill(tpl, u, style)
            if not ph:
                nophone += 1
                continue
            items.append((guid, text))
            targets.append(u)
        print("Kol mokhatabin:", len(allu))
        if got is not None:
            print("Kasani ke etelaiye gereftand:", len(got))
        print("Mokhatab-haye entekhab-shode:", len(cand))
        print("Ghablan payam tayid gerefte-and:", asked)
        print("Bedun shomare (rad mishavand):", nophone)
        if nex:
            print("Dar list-e mostasna:", nex)
        print("Baraye ersal:", len(items))
        if cand and nophone == len(cand):
            print("!!! Shad shomare-ye mokhatabin ra dar in account nemidahad. Be man khabar dahid.")
        if not items:
            print("Chizi baraye ersal nist.")
            return
        k = ask_limit(len(items), s)
        items = items[:k]
        targets = targets[:k]
        print("Tedad in dor:", len(items))
        ans = input("yes = shoroo | dry = nemayesh bedun ersal : ").strip().lower()
        if ans == "dry":
            preview(targets, items)
            return
        if ans != "yes":
            print("Laghv shod.")
            return
        await run_send(client, acc, items, done_path, "tayid-shomare=%s" % md5_8(tpl), s)
    finally:
        await close(client)


async def do_verify_test(acc):
    s = load_settings()
    tpl = load_tpl()
    client, my_guid, me = await start_client(acc)
    try:
        u = g(me, "user", {})
        text, ph = fill(tpl, u, s["phone_fmt"])
        if not ph:
            text = tpl
            for tok in PHONE_TOKENS:
                text = text.replace(tok, fmt_phone("09123456789", s["phone_fmt"]))
        await client.send_message(my_guid, text)
        print("Nemune payam tayid be Saved Messages khodetan raft:")
        print(text)
    finally:
        await close(client)


async def do_test(acc):
    client, my_guid, _ = await start_client(acc)
    try:
        await client.send_message(my_guid, load_msg())
        print("Payam test be Saved Messages ersal shod. Shad ro check konid.")
    finally:
        await close(client)


async def do_info(acc):
    client, my_guid, me = await start_client(acc)
    try:
        u = g(me, "user", {})
        ph = fmt_phone(g(u, "phone"))
        print("Esm:", uname(u))
        print("Username:", g(u, "username", "-"))
        print(("Shomare: ****" + ph[-4:]) if ph else "Shomare: -")
        users = await fetch_users(client, my_guid)
        print("Tedad mokhatabin:", len(users))
        print("Bedun shomare dar mokhatabin:", sum(1 for x in users if not fmt_phone(g(x, "phone"))))
    finally:
        await close(client)


async def do_login(acc):
    phone = input("Shomare (mesl 989123456789): ").strip()
    client = new_client(acc)
    try:
        await client.start(phone_number=phone)
        await client.get_me()
        print("Account %s vasl shod va neshast zakhire shod." % acc)
    finally:
        await close(client)


def view_rows(users, mode, q=""):
    today = int(time.time()) // 86400 * 86400
    if mode == "1":
        return sorted(users, key=last_ts, reverse=True), "Jadid-tarin bazdid"
    if mode == "2":
        return sorted([u for u in users if last_ts(u) > 0], key=last_ts), "Ghadim-tarin bazdid"
    if mode == "3":
        return sorted([u for u in users if last_ts(u) >= today], key=last_ts, reverse=True), "Emruz"
    if mode == "4":
        r = [u for u in users if today - 30 * 86400 <= last_ts(u) < today]
        return sorted(r, key=last_ts, reverse=True), "30 ruz akhir"
    if mode == "5":
        r = [u for u in users if 0 < last_ts(u) < today - 30 * 86400]
        return sorted(r, key=last_ts, reverse=True), "Ghadimi"
    if mode == "6":
        return [u for u in users if last_ts(u) == 0], "Namalum"
    ql = q.lower()
    qd = re.sub(r"\D", "", q)
    r = []
    for u in users:
        if ql and ql in uname(u).lower():
            r.append(u)
        elif qd and qd in re.sub(r"\D", "", str(g(u, "phone", ""))):
            r.append(u)
    return r, "Jostojo"


def show_page(rows, label):
    print("%s: %d nafar" % (label, len(rows)))
    i = 0
    while i < len(rows):
        for u in rows[i:i + 20]:
            print("  ", uname(u), "|", fmt(last_ts(u)))
        i += 20
        if i >= len(rows):
            break
        if input("Enter = 20 ta-ye badi, q = bargasht: ").strip().lower() == "q":
            break


async def do_contacts(acc):
    client, my_guid, _ = await start_client(acc)
    try:
        users = await fetch_users(client, my_guid)
    finally:
        await close(client)
    today = int(time.time()) // 86400 * 86400
    print("Tedad kol mokhatabin:", len(users))
    print("Emruz:", sum(1 for u in users if last_ts(u) >= today),
          "| 30 ruz akhir:", sum(1 for u in users if today - 30 * 86400 <= last_ts(u) < today),
          "| ghadimi:", sum(1 for u in users if 0 < last_ts(u) < today - 30 * 86400),
          "| namalum:", sum(1 for u in users if last_ts(u) == 0))
    while True:
        print("\n1) Jadid-tarin bazdid   2) Ghadim-tarin bazdid   3) Emruz")
        print("4) 30 ruz akhir   5) Ghadimi   6) Namalum   7) Jostojo (esm/shomare)   0) Bargasht")
        ch = input("Adad: ").strip()
        if ch == "0":
            return
        if ch not in ("1", "2", "3", "4", "5", "6", "7"):
            print("Adad na-motabar.")
            continue
        q = ""
        if ch == "7":
            q = input("Esm ya ghesmati az shomare: ").strip()
            if not q:
                continue
        rows, label = view_rows(users, ch, q)
        show_page(rows, label)


def edit_text(path, title, default, need=None):
    cur = read_text(path, default)
    print("%s feli:\n%s" % (title, cur))
    if need:
        print("\n(Be-jaye shomare hatman benevisid: {phone} )")
    print("\nMatn jadid ro benevisid. Har khat ba Enter.")
    print("Vaghti tamam shod yek khat khali (faghat Enter) bezanid.")
    lines = []
    while True:
        x = input()
        if x.strip() == "":
            break
        lines.append(x)
    if not lines:
        print("Chizi vared nashod; matn ghabli mimanad.")
        return
    t = "\n".join(lines)
    if need and not any(tok in t for tok in need):
        print("{phone} dar matn nabud; taghir zakhire nashod.")
        return
    write_text(path, t)
    print("Zakhire shod.")


def texts_menu():
    while True:
        print("\n--- Matn-ha ---")
        print("1) Matn etelaiye (ersal hamegani; {name} = esm mokhatab)")
        print("2) Matn tayid shomare (be-jaye shomare {phone} benevisid)")
        print("3) Didan-e har do")
        print("4) Bazgardandan matn tayid be halat pishfarz")
        print("0) Bargasht")
        ch = input("Adad: ").strip()
        if ch == "0":
            return
        if ch == "1":
            edit_text(MSG_FILE, "Matn etelaiye", DEFAULT_MSG)
            print("(Matn jadid = ersal jadid; be hame mifrestad.)")
        elif ch == "2":
            edit_text(TPL_FILE, "Matn tayid", DEFAULT_TPL, PHONE_TOKENS)
        elif ch == "3":
            print("\n[Etelaiye]\n" + load_msg())
            print("\n[Tayid shomare]\n" + load_tpl())
        elif ch == "4":
            write_text(TPL_FILE, DEFAULT_TPL)
            print("Matn tayid pishfarz shod:\n" + DEFAULT_TPL)


def do_report():
    msg = load_msg()
    s = load_settings()
    print("Noskhe:", VERSION)
    print("Matn feli etelaiye (kod %s):" % md5_8(msg))
    print(msg)
    print("\nVaziat ersal baraye in matn:")
    accs = list_sessions()
    if not accs:
        print("  account-i nist.")
    for a in accs:
        print("  %s: %d nafar ersal shode | %d campaign" % (a, len(load_sent(a, msg)), len(sent_files(a))))
    print("\nSor'at:", PROFILES[s["profile"]][0], "| gozaresh har", s["report_every"], "nafar",
          "| tartib:", s["order"], "| filter ruz:", s["only_days"],
          "| sagf:", s["max_per_run"], "| kond-shodan:", "roshan" if s["auto_slow"] else "khamoosh",
          "| shomare:", s["phone_fmt"])


def history_view():
    if not os.path.exists(HIST_FILE):
        print("Hanuz chizi nist.")
        return
    with open(HIST_FILE, encoding="utf-8") as f:
        for line in f.read().strip().splitlines()[-40:]:
            print("  ", line)


def campaigns_menu():
    acc = pick_account()
    if not acc:
        return
    while True:
        camps = account_campaigns(acc)
        vers = ver_files(acc)
        print("\n--- Campaign-haye %s ---" % acc)
        if not camps:
            print("  (ersal hamegani-i nist)")
        for i, (h, n, pv, p) in enumerate(camps, 1):
            print("  %d) %d nafar | %s" % (i, n, pv))
        for h, p in vers:
            print("  v) payam tayid (kod %s): %d nafar" % (h, count_lines(p)))
        print("Adad = pak kardan list an campaign | v = pak kardan list-haye tayid | 0 = bargasht")
        ch = input("Entekhab: ").strip().lower()
        if ch == "0":
            return
        if ch == "v":
            if vers and input("List-haye tayid pak shavad? (yes): ").strip() == "yes":
                for h, p in vers:
                    os.remove(p)
                print("Pak shod.")
        elif ch.isdigit() and 1 <= int(ch) <= len(camps):
            c = camps[int(ch) - 1]
            if input("List ersal-shode-ha pak shavad? (yes): ").strip() == "yes":
                os.remove(c[3])
                print("Pak shod. Ersal badi az aval ast.")


def report_menu():
    while True:
        print("\n--- Gozaresh ---")
        print("1) Vaziat koli")
        print("2) Campaign-ha va pak kardan list ersal")
        print("3) Tarikhche (40 mored akhir)")
        print("0) Bargasht")
        ch = input("Adad: ").strip()
        if ch == "0":
            return
        if ch == "1":
            do_report()
        elif ch == "2":
            campaigns_menu()
        elif ch == "3":
            history_view()


def settings_menu():
    while True:
        s = load_settings()
        print("\n--- Tanzimat ---")
        print("1) Sor'at ersal: %s" % PROFILES[s["profile"]][0])
        print("2) Gozaresh har %d nafar" % int(s["report_every"]))
        print("3) Tartib: %s" % ("jadid-tarin bazdid avval" if s["order"] == "new" else "ghadim-tarin bazdid avval"))
        print("4) Filter: faghat online dar N ruz akhir (0 = hame): %d" % int(s["only_days"]))
        print("5) Sagf har dor (0 = bedun mahdudiat): %d" % int(s["max_per_run"]))
        print("6) Tavaghof ba N khata-ye pey-dar-pey: %d" % int(s["fail_streak"]))
        print("7) Kond-shodan khodkar ba khata: %s" % ("roshan" if s["auto_slow"] else "khamoosh"))
        print("8) Ghalab-e shomare dar payam tayid: %s" % ("09..." if s["phone_fmt"] == "09" else "+98..."))
        print("0) Bargasht")
        ch = input("Adad: ").strip()
        if ch == "0":
            return
        if ch == "1":
            for k, (n, c, d) in PROFILES.items():
                print("  %s) %s (hamzaman %d, takhir %.1f-%.1f sanie)" % (k, n, c, d[0], d[1]))
            v = input("Adad: ").strip()
            if v in PROFILES:
                s["profile"] = v
        elif ch == "2":
            v = input("Adad: ").strip()
            if v.isdigit() and int(v) > 0:
                s["report_every"] = int(v)
        elif ch == "3":
            s["order"] = "old" if s["order"] == "new" else "new"
        elif ch == "4":
            v = input("Tedad ruz (0 = hame): ").strip()
            if v.isdigit():
                s["only_days"] = int(v)
        elif ch == "5":
            v = input("Sagf (0 = bedun mahdudiat): ").strip()
            if v.isdigit():
                s["max_per_run"] = int(v)
        elif ch == "6":
            v = input("Adad: ").strip()
            if v.isdigit() and int(v) > 0:
                s["fail_streak"] = int(v)
        elif ch == "7":
            s["auto_slow"] = not s["auto_slow"]
        elif ch == "8":
            s["phone_fmt"] = "+98" if s["phone_fmt"] == "09" else "09"
        else:
            print("Adad na-motabar.")
            continue
        save_settings(s)
        print("Zakhire shod.")


def logout(acc):
    if input("Neshast %s pak shavad? (yes): " % acc).strip() != "yes":
        print("Laghv shod.")
        return
    n = 0
    for ext in (".max", ".session"):
        p = os.path.join(SESS_DIR, acc + ext)
        if os.path.exists(p):
            os.remove(p)
            n += 1
    for h, p in sent_files(acc) + ver_files(acc):
        os.remove(p)
    print("Khorooj anjam shod." if n else "Neshasti peida nashod.")


def acc_menu():
    while True:
        print("\n--- Account-ha ---")
        print("1) Fehrest")
        print("2) Etelaat account")
        print("3) Vorud be account jadid")
        print("4) Khorooj az account (hazf neshast)")
        print("5) Test ersal (be khodam)")
        print("0) Bargasht")
        ch = input("Adad: ").strip()
        if ch == "0":
            return
        if ch == "1":
            ss = list_sessions()
            if not ss:
                print("Account-i nist.")
            for a in ss:
                print("  %s | %d campaign" % (a, len(sent_files(a))))
            continue
        if ch not in ("2", "3", "4", "5"):
            print("Adad na-motabar.")
            continue
        acc = pick_account()
        if not acc:
            continue
        if ch == "2":
            run(do_info, acc)
        elif ch == "3":
            run(do_login, acc)
        elif ch == "4":
            logout(acc)
        elif ch == "5":
            run(do_test, acc)


def backup():
    d = os.path.join(BASE, "backup_" + time.strftime("%Y%m%d_%H%M%S"))
    os.makedirs(d, exist_ok=True)
    names = ["message.txt", "verify_template.txt", "settings.json", "history.txt",
             "campaigns.json", "state.json", "exclude.txt", "VERSIONS.txt"]
    n = 0
    for f in sorted(os.listdir(BASE)):
        if f in names or re.match(r"^(sent|ver)_.+\.txt$", f):
            shutil.copy2(os.path.join(BASE, f), os.path.join(d, f))
            n += 1
    print("%d file bekap shod dar: %s" % (n, d))
    print("(Neshast-haye login dar bekap nistand; mahramaneh-and.)")


def tools_menu():
    while True:
        print("\n--- Abzar ---")
        print("1) Bekap az list-ha va tanzimat")
        print("2) Fehrest-e noskhe-ha (VERSIONS.txt)")
        print("3) Pak kardan tarikhche")
        print("4) List-e mostasna (be in-ha payam nemirad)")
        print("0) Bargasht")
        ch = input("Adad: ").strip()
        if ch == "0":
            return
        if ch == "1":
            backup()
        elif ch == "2":
            print(read_text(VER_FILE, "(VERSIONS.txt nist)"))
        elif ch == "3":
            if input("Tarikhche pak shavad? (yes): ").strip() == "yes" and os.path.exists(HIST_FILE):
                os.remove(HIST_FILE)
                print("Pak shod.")
        elif ch == "4":
            exclude_menu()


def menu():
    print("\n========== SHAD MANAGER (%s) ==========" % VERSION)
    last = jload(STATE_FILE, {}).get("last_account", "")
    if last:
        print("Akharin account: %s | etelaiye feli: %d nafar ersal shode"
              % (last, len(load_sent(last, load_msg()))))
    print("1) Account-ha (vorud, khorooj, etelaat, test)")
    print("2) Mokhatabin (namayesh va jostojo)")
    print("3) Ersal hamegani")
    print("4) Tayid shomare (payam be mokhatabin ba shomare-ye khodeshan)")
    print("5) Matn-ha (etelaiye va matn tayid)")
    print("6) Gozaresh va campaign-ha")
    print("7) Tanzimat")
    print("8) Abzar (bekap, list mostasna, noskhe-ha)")
    print("0) Bastan")
    return input("Adad: ").strip()


def main():
    print("Pooshe barname:", BASE)
    while True:
        try:
            ch = menu()
            if ch == "0":
                break
            if ch == "1":
                acc_menu()
            elif ch == "2":
                acc = pick_account()
                if acc:
                    run(do_contacts, acc)
            elif ch == "3":
                print("\n1) Ersal be yek account")
                print("2) Ersal be chand account pey-dar-pey")
                sub = input("Adad: ").strip()
                if sub == "1":
                    acc = pick_account()
                    if acc:
                        run(do_send, acc)
                elif sub == "2":
                    multi_send()
            elif ch == "4":
                print("\n1) Ersal payam tayid shomare")
                print("2) Nemune payam tayid be khodam (test)")
                sub = input("Adad: ").strip()
                if sub in ("1", "2"):
                    acc = pick_account()
                    if acc:
                        run(do_verify if sub == "1" else do_verify_test, acc)
            elif ch == "5":
                texts_menu()
            elif ch == "6":
                report_menu()
            elif ch == "7":
                settings_menu()
            elif ch == "8":
                tools_menu()
            else:
                print("Adad na-motabar.")
        except (EOFError, KeyboardInterrupt):
            print("\nBastan.")
            break


main()
