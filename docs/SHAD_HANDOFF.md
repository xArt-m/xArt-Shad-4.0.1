# SHAD MANAGER - فایل تحویل پروژه به هوش مصنوعی

این فایل را کامل بخوان. کاربر برنامه‌نویس نیست و فقط کپی/پیست می‌کند. تو مسئول نگهداری و توسعه این پروژه‌ای.

## ۰. جمله‌ای که کاربر همراه این فایل می‌گوید
«این فایل را بخوان و پروژه را ادامه بده. تغییر مورد نظر من این است: ...»

## ۱. درباره کاربر و قوانین ارتباط

- فارسی می‌نویسد و برنامه‌نویسی بلد نیست. توضیح‌ها باید مرحله‌به‌مرحله، ساده و قابل کپی باشد. گزینه‌های متعدد و گیج‌کننده نده.
- محیط: گوشی Android، برنامه Termux (و گاهی Pydroid 3). کاربر هر دستور را فقط کپی و پیست می‌کند.
- منوی برنامه باید Finglish باشد (فارسی با حروف لاتین، مثل `ersal`، `mokhatabin`)، چون Termux فارسی را خراب نشان می‌دهد.
- کاربر از نسخه ساده و کم‌پیچیده خوشش می‌آید. ساختار را بی‌دلیل عوض نکن و امکانات غیرضروری اضافه نکن.
- هدف برنامه: ارسال اطلاعیه (مثل «فردا مدرسه تعطیل است») به مخاطبان خود کاربر که دانش‌آموزان او هستند. به غریبه‌ها و اسپم تبدیلش نکن و برای دور زدن محدودیت‌های شاد کدی ننویس.
- رمز دومرحله‌ای، کد تأیید، شماره و فایل نشست محرمانه‌اند. هیچ‌وقت نخواه در چت بفرستد. اگر دید فرستاده، یادآوری کن رمز را در شاد عوض کند.
- من/تو نمی‌توانی کد را روی شاد اجرا کنی. هرچه تست نشده را صادقانه «تست‌نشده» بنویس و از کاربر خروجی خطا بخواه.

### روش تحویل کد (خیلی مهم)
- هر بار **کد کامل و یک‌تکه** بده، نه تکه‌تکه و نه «این بخش را عوض کن».
- کد پایتون را هرگز مستقیم برای پیست در Termux نده، چون Termux آن را مثل دستور bash می‌خواند و ده‌ها `syntax error` می‌دهد. کد باید داخل فایل برود.
- بهترین روش برای کاربر: یک بلوک bash با `cat > فایل << 'EOF' ... EOF` که کل آن در Termux پیست می‌شود و فایل ساخته می‌شود. فایل کد نباید خطی با فقط `EOF` داشته باشد.
- راه جایگزین: `nano فایل` ، پیست، سپس دکمه `CTRL` کیبورد Termux + `X` ، بعد `Y` و Enter.
- اگر Termux در حالت گیرکرده بود (علامت `>` پایین صفحه)، بگو `CTRL` + `C`.

## ۲. سیستم نسخه‌ها (حتماً رعایت کن)

هر نسخه جدید یک شماره دارد: `shad1`، `shad2`، `shad3` و ...

قوانین:
1. هر نسخه یک فایل جدا در `~/ShadSender` است: `shad_v1.py`، `shad_v2.py`، `shad_v3.py`. **فایل نسخه قبلی را هرگز بازنویسی یا حذف نکن.**
2. در اول هر فایل ثابت `VERSION = "shadN"` است (همان شماره فایل) و بالای منو نمایش داده می‌شود. بالای فایل یک کامنت `# Changelog` با دو سه خط تغییرات بگذار.
3. وقتی کاربر تغییری خواست: کد کامل نسخه بعدی (N+1) را بده، نه ویرایش روی نسخه قبل.
4. هر نسخه با یک اسم در Termux بالا می‌آید: `shad3` نسخه ۳ را باز می‌کند. اسم کوتاه `shad` همیشه به **آخرین نسخه** اشاره می‌کند. `shadlist` فهرست نسخه‌ها را نشان می‌دهد.
5. فایل `VERSIONS.txt` در پوشه پروژه، فهرست نسخه‌ها و توضیح هرکدام است و با هر نسخه یک خط به آن اضافه می‌شود.
6. فایل‌های داده بین همه نسخه‌ها مشترک‌اند: `message.txt`، `settings.json`، `history.txt`، `sent_<اکانت>_<هش متن>.txt` و نشست‌ها در `~/.darkob/sessions`. اگر نسخه جدید فرمت این‌ها را عوض می‌کند، باید مهاجرت امن بنویسی و به کاربر بگویی. بدون دلیل فرمت را عوض نکن.
7. نسخه جدید قبل از رسیدن به کاربر در ذهن خودت چک شود: سینتکس، همه توابع منو، ادامه‌دار بودن ارسال، لغو با `no`.

### بلوک نصب بعد از هر نسخه (در پاسخ خودت هر بار بده)
قالب (به‌جای `N` شماره نسخه و به‌جای متن آخر توضیح کوتاه را بگذار؛ کل کد را بین دو خط heredoc بگذار):

```bash
cd ~/ShadSender
cat > shad_vN.py << 'EOF'
...کد کامل نسخه N...
EOF
python -m py_compile shad_vN.py && echo "SYNTAX OK"
echo "shadN | $(date +%F) | توضیح کوتاه تغییرات" >> VERSIONS.txt
grep -q "^alias shadN=" ~/.bashrc || echo "alias shadN='cd ~/ShadSender && termux-wake-lock && python shad_vN.py'" >> ~/.bashrc
sed -i '/^alias shad=/d' ~/.bashrc
echo "alias shad='cd ~/ShadSender && termux-wake-lock && python shad_vN.py'" >> ~/.bashrc
grep -q "^alias shadlist=" ~/.bashrc || echo "alias shadlist='cat ~/ShadSender/VERSIONS.txt'" >> ~/.bashrc
source ~/.bashrc
```

بعد به کاربر بگو: «برای باز کردن: `shadN` یا `shad`. نسخه قبلی هنوز با اسم خودش باز می‌شود.»

اگر `SYNTAX OK` ندید، کاربر باید خروجی را بفرستد.

### نکته Pydroid 3
در Pydroid میانبر (alias) نیست. فایل `shad_vN.py` را باید باز و ▶ زد. نشست‌ها و فایل‌های Termux و Pydroid جدا هستند و در هرکدام هر اکانت یک بار ورود می‌خواهد. در Pydroid لغو با تایپ `no` کار نمی‌کند و باید دکمه توقف زده شود.

## ۳. وضعیت فعلی نسخه‌ها (برای تنظیم اولیه، یک بار)

نسخه‌ها هنوز با اسم‌های قدیمی هستند: `shad_simple_backup.py` (نسخه ساده، alias قدیمی `shad1`) و `shad_pro.py` (نسخه پیشرفته، alias قدیمی `shad`). برای سازگارکردن با سیستم بالا، کاربر یک بار این بلوک را می‌زند. اگر هنوز نزده، از او بخواه:

```bash
cd ~/ShadSender
cp shad_simple_backup.py shad_v1.py
cp shad_pro.py shad_v2.py
grep -q '^VERSION' shad_v2.py && sed -i 's/^VERSION = .*/VERSION = "shad2"/' shad_v2.py || sed -i '1i VERSION = "shad2"' shad_v2.py
python -m py_compile shad_v1.py && python -m py_compile shad_v2.py && echo "SYNTAX OK"
printf 'shad1 | نسخه ساده (بدون ادامه ارسال)\nshad2 | نسخه پیشرفته: منوی Finglish، ارسال ادامه‌دار، لغو با no، سه سرعت، گزارش\n' > VERSIONS.txt
sed -i '/^alias shad=/d;/^alias shad1=/d;/^alias shad2=/d;/^alias shadlist=/d' ~/.bashrc
cat >> ~/.bashrc << 'EOF'
alias shad1='cd ~/ShadSender && python shad_v1.py'
alias shad2='cd ~/ShadSender && termux-wake-lock && python shad_v2.py'
alias shad='cd ~/ShadSender && termux-wake-lock && python shad_v2.py'
alias shadlist='cat ~/ShadSender/VERSIONS.txt'
EOF
source ~/.bashrc
```

از این به بعد `shad2`، `shad1`، `shad` و `shadlist` کار می‌کنند. نسخه بعدی که ساخته شود `shad3` است. کد کامل نسخه shad2 در بخش ۶ همین فایل است.

## ۴. اطلاعات فنی شاد و کتابخانه darkob

مستند رسمی API وجود ندارد. همه موارد از سورس کتابخانه و تست‌های واقعی کاربر است.

- کتابخانه: `darkob` نسخه 1.20.0، غیررسمی و async. ورود: `from darkob.TheShad import Shad`
- Python 3.13.13 در Termux. وابستگی‌ها: aiohttp، requests، pycryptodome (`Crypto`)
- `Shad.API_VERSION = 6`. پلتفرم‌ها: `shad_web`، `shad_pwa`، `shad_android` (در پروژه `shad_android` استفاده می‌شود)
- سرویس DCS: `https://shgetdcmess.iranlms.ir/` (آدرس API از پاسخ آن گرفته می‌شود، ثابت نیست). تست‌شده: HTTP 200، حدود ۱۳۹ سرور API و WebSocket
- سازنده: `Shad(session=None, string_session=None, password=None, auth=None, private_key=None, timeout=30, proxy=None, logger=None, platform='shad_web', api_version=6, max_retries=5, ..., show_welcome=True)`
  - API v6 بدون `session` یا `string_session` یا (`auth` + `private_key`) خطای `INVALID_AUTH_INPUT` می‌دهد.
- ورود: `await client.start(phone_number=phone)` تعاملی است. به ترتیب می‌پرسد: تأیید شماره (`y/n`، فقط `y`)، رمز دومرحله‌ای اگر فعال باشد، و کد تأیید (که ممکن است از طریق اعلان ورود در خود شاد یا تماس بیاید). بعد نشست در `~/.darkob/sessions/<اسم>.max` ذخیره می‌شود. دفعات بعد `await client.start()` بدون ورودی کار می‌کند.
- `async with Shad(...)` همان `start()` را صدا می‌زند.
- `await client.get_me()` ← `me["user"]["user_guid"]`
- `await client.get_contacts()` ← `Data` با کلیدهای `users` و `total`. همه مخاطبان یک‌جا می‌آیند (۱۸۳۲ مخاطب تست شد). داخلش صفحه‌بندی با `getContacts`، `has_continue`، `next_start_id` است.
- هر user: `user_guid` (شروع با `u0`)، `first_name`، `last_name`، `phone`، `username`، `bio`، `last_online` (epoch)، `is_deleted`، `is_verified`، `avatar_thumbnail`، `online_time` با `type` از نوع `Exact` / `Approximate` / `Unknown` (و `exact_time` یا `approximate_period`)
- `await client.send_message(guid, text)` ← ارسال به `user_guid` خود کاربر یعنی «پیام‌های ذخیره‌شده» و برای تست استفاده می‌شود.
- `client.disconnect()` در این نسخه async نیست و `None` برمی‌گرداند. `await` کردنش خطای `TypeError` می‌دهد.
- متدهای دیگر که در سورس دیده شده (تست‌نشده): `get_contacts_last_online(users)`، `get_last_online(user)` (از طریق `get_user_info`)، `get_user_info(user)`، `get_chats`، `send_code(phone_number, pass_key=None)`، `sign_in(phone_number, phone_code, phone_code_hash, public_key)`، `get_string_session(password=None)`، `get_my_sessions`، `terminate_session`، `terminate_other_sessions`، `get_unconfirmed_sessions`
- `Data`: از `o[key]` و `getattr` پشتیبانی می‌کند، `to_dict()` و `find_keys` دارد. در کد تابع `g(o, k, d)` هر دو را امتحان می‌کند.
- خطاها: `InvalidInput` (`{"status":"INVALID_INPUT"}`)، `NotRegistered`، `InvalidAccess`، `AuthError`
- پیام `Data Centers unreachable (attempt n/5)` یعنی قطع موقت اتصال و خود کتابخانه دوباره تلاش می‌کند.
- هشدار «Unclosed client session» بی‌ضرر است.
- پلتفرم‌ها و بسته‌ها: Web = `web.shad.ir`، PWA = `my.shad.ir`، Android = `ir.medu.shad`

### مشکلات ورود که تجربه شده
- `get_me()` بدون ورود → `INVALID_INPUT`. اول باید `start()` اجرا شود.
- اگر کد تأیید دیر یا اشتباه وارد شود، `sign_in` خطای `INVALID_INPUT` می‌دهد. باید چند دقیقه صبر کرد و دوباره از اول وارد شد. تلاش‌های پشت‌سرهم ممکن است باعث محدودیت دریافت کد شود.
- اگر `shad_android` مشکل داشت، می‌توان `shad_web` را امتحان کرد.

### ریسک‌ها
- کتابخانه غیررسمی است. ارسال سریع یا حجم بالا می‌تواند اکانت را محدود یا مسدود کند. سرعت پیش‌فرض باید `motevaset` بماند و `sari` فقط با تأکید کاربر.
- فایل نشست معادل ورود به حساب است. در بکاپ عمومی و اشتراک نگذار.

### اگر اطلاعات بیشتری از کتابخانه لازم داشتی
از کاربر بخواه این دستور را بزند و خروجی را (بدون شماره و رمز) بفرستد:

```bash
cd ~/ShadSender && python - << 'EOF' 2>&1 | grep -v -i "welcome\|copyright\|github\|document"
import inspect
from darkob.TheShad import Shad
for n in ["send_message", "get_contacts_last_online", "get_last_online"]:
    print("=====", n)
    print(inspect.getsource(getattr(Shad, n))[:3000])
EOF
```
(اسم متد را عوض کن.) اگر خروجی بلند بود، کاربر می‌تواند چند عکس بگیرد.

## ۵. وضعیت تست‌ها

- نصب Python و darkob، ورود به حساب (با رمز دومرحله‌ای)، دریافت ۱۸۳۲ مخاطب، مرتب‌سازی بر اساس آخرین بازدید، و پیام تست به «پیام‌های ذخیره‌شده»: موفق
- چند اکانت (نشست‌های `art`، `shad_manager`، `shad_manager_pydroid`، `shad_termux`): استفاده شده
- ارسال هم‌زمان ۲ تا ۴ پیام (حالت‌های `motevaset` و `sari`)، لغو با `no` و ادامه‌دار بودن: در نسخه shad2 نوشته شده ولی روی ارسال واقعی کامل تست‌نشده است. اگر خطا دید باید متن خطا را بفرستد.
- `get_contacts_last_online` و `get_last_online`: تست‌نشده (برنامه از فیلد `last_online` داخل `get_contacts` استفاده می‌کند)
- لغو با `no` در Pydroid کار نمی‌کند (فقط Termux).

## ۶. کد کامل نسخه shad2

این کد پایه است. نسخه بعدی را از روی این بساز، با `VERSION = "shad3"` و فایل جدید.

```python
# Changelog
# shad2: menu Finglish, ersal edame-dar, laghv ba no, 3 sor'at, gozaresh
VERSION = "shad2"

import asyncio
import glob
import hashlib
import json
import os
import random
import select
import sys
import time

try:
    from darkob.TheShad import Shad
except ImportError:
    print("darkob nasbe nist. Aval: pip install darkob")
    sys.exit(1)

BASE = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.getcwd()
MSG_FILE = os.path.join(BASE, "message.txt")
SET_FILE = os.path.join(BASE, "settings.json")
HIST_FILE = os.path.join(BASE, "history.txt")
SESS_DIR = os.path.expanduser("~/.darkob/sessions")
PLATFORM = "shad_android"
MAX_FAIL_STREAK = 6

# profile: (esm, tedad hamzaman, takhir bein payam-ha)
PROFILES = {
    "1": ("aman", 1, (3.0, 6.0)),
    "2": ("motevaset", 2, (1.0, 2.0)),
    "3": ("sari (risk)", 4, (0.4, 0.8)),
}

DEFAULT_MSG = "سلام دانش‌آموزان عزیز\nفردا مدرسه تعطیل است. لطفاً هیچ‌کس مدرسه نیاید."
NO_POLL = False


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


# ---------- tanzimat ----------
def load_settings():
    s = {"profile": "2", "report_every": 15}
    try:
        s.update(json.load(open(SET_FILE, encoding="utf-8")))
    except Exception:
        pass
    if s["profile"] not in PROFILES:
        s["profile"] = "2"
    return s


def save_settings(s):
    with open(SET_FILE, "w", encoding="utf-8") as f:
        json.dump(s, f)


# ---------- matn ----------
def load_msg():
    if os.path.exists(MSG_FILE):
        t = open(MSG_FILE, encoding="utf-8").read().strip()
        if t:
            return t
    return DEFAULT_MSG


def save_msg(t):
    with open(MSG_FILE, "w", encoding="utf-8") as f:
        f.write(t.strip())


def msg_hash(msg):
    return hashlib.md5(msg.encode("utf-8")).hexdigest()[:8]


# ---------- list ersal-shode-ha ----------
def sent_path(acc, msg):
    return os.path.join(BASE, "sent_%s_%s.txt" % (acc, msg_hash(msg)))


def load_sent(acc, msg):
    p = sent_path(acc, msg)
    if not os.path.exists(p):
        return set()
    return set(x.strip() for x in open(p, encoding="utf-8") if x.strip())


def log_history(line):
    with open(HIST_FILE, "a", encoding="utf-8") as f:
        f.write("%s | %s\n" % (now_s(), line))


# ---------- account-ha ----------
def list_sessions():
    if not os.path.isdir(SESS_DIR):
        return []
    return sorted(f[:-4] for f in os.listdir(SESS_DIR) if f.endswith(".max"))


def pick_account():
    s = list_sessions()
    if s:
        print("Account-haye vared-shode:")
        for i, n in enumerate(s, 1):
            print("  %d) %s" % (i, n))
        print("Adad ya esm jadid (mesl acc2) bezanid")
    else:
        print("Hanuz accounti nist. Yek esm bezanid (mesl acc1)")
    v = input("Account: ").strip()
    if v.isdigit() and 1 <= int(v) <= len(s):
        return s[int(v) - 1]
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
    return client, my_guid


# ---------- lagh-v ba 'no' ----------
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


# ---------- amaliyat ----------
async def do_login(acc):
    phone = input("Shomare (mesl 989123456789): ").strip()
    client = new_client(acc)
    try:
        await client.start(phone_number=phone)
        await client.get_me()
        print("Account %s vasl shod va neshast zakhire shod." % acc)
    finally:
        await close(client)


async def do_test(acc):
    client, my_guid = await start_client(acc)
    try:
        await client.send_message(my_guid, load_msg())
        print("Payam test be Saved Messages ersal shod. Shad ro check konid.")
    finally:
        await close(client)


async def do_show(acc):
    client, my_guid = await start_client(acc)
    try:
        users = await fetch_users(client, my_guid)
        today = int(time.time()) // 86400 * 86400
        print("Tedad kol mokhatabin:", len(users))
        print("Emruz:", sum(1 for u in users if last_ts(u) >= today),
              "| 30 ruz akhir:", sum(1 for u in users if today - 30 * 86400 <= last_ts(u) < today),
              "| ghadimi:", sum(1 for u in users if 0 < last_ts(u) < today - 30 * 86400),
              "| namalum:", sum(1 for u in users if last_ts(u) == 0))
        print("20 nafar avval (jadid-tarin bazdid):")
        for u in users[:20]:
            name = (g(u, "first_name", "") + " " + g(u, "last_name", "")).strip()
            print("  ", name, "|", fmt(last_ts(u)))
    finally:
        await close(client)


async def do_send(acc):
    msg = load_msg()
    st_set = load_settings()
    pname, conc, delay = PROFILES[st_set["profile"]]
    every = int(st_set.get("report_every", 15))

    client, my_guid = await start_client(acc)
    try:
        users = await fetch_users(client, my_guid)
        done = load_sent(acc, msg)
        todo = [u for u in users if g(u, "user_guid") not in done]
        print("Kol mokhatabin:", len(users))
        print("Ghablan ersal shode (baraye in matn):", len(users) - len(todo))
        print("Baghi-mande:", len(todo))
        if not todo:
            print("Hame ersal shode. Baraye matn jadid, matn ro avaz konid (5).")
            return
        lim = input("Chand nafar? (Enter = hame): ").strip()
        if lim.isdigit() and int(lim) > 0:
            todo = todo[:int(lim)]
        print("Sor'at: %s (hamzaman %d)" % (pname, conc))
        print("------ matn ------")
        print(msg)
        print("------------------")
        print("Tedad in dor:", len(todo))
        if input("Baraye shoroo benevisid yes: ").strip() != "yes":
            print("Laghv shod.")
            return
        print("Ersal shoroo shod. Baraye laghv benevisid: no  (va Enter)")

        q = asyncio.Queue()
        for u in todo:
            q.put_nowait(g(u, "user_guid"))
        st = {"ok": 0, "fail": 0, "processed": 0, "stop": False,
              "streak": 0, "reason": "", "t0": time.time()}
        failed = []
        sf = open(sent_path(acc, msg), "a", encoding="utf-8")
        total = len(todo)

        def report():
            el = max(time.time() - st["t0"], 0.1)
            print("[%s] %d/%d | movafagh %d | namovafagh %d | %.1f payam/sanie"
                  % (time.strftime("%H:%M:%S"), st["processed"], total,
                     st["ok"], st["fail"], st["processed"] / el))

        async def worker():
            while not st["stop"]:
                try:
                    guid = q.get_nowait()
                except asyncio.QueueEmpty:
                    return
                try:
                    await client.send_message(guid, msg)
                    st["ok"] += 1
                    st["streak"] = 0
                    sf.write(guid + "\n")
                    sf.flush()
                except Exception as e:
                    st["fail"] += 1
                    st["streak"] += 1
                    failed.append(guid)
                    print("Khata:", type(e).__name__)
                    if st["streak"] >= MAX_FAIL_STREAK:
                        st["stop"] = True
                        st["reason"] = "khata-ye pey-dar-pey"
                        return
                    await asyncio.sleep(10)
                st["processed"] += 1
                if st["processed"] % every == 0:
                    report()
                await asyncio.sleep(random.uniform(*delay))

        async def watcher():
            while not st["stop"]:
                if poll_cancel():
                    st["stop"] = True
                    st["reason"] = "laghv tavasot shoma"
                    print(">>> Laghv shod. Montazer tamam shodan payam-haye dar-hal-ersal...")
                    return
                await asyncio.sleep(0.3)

        wt = asyncio.create_task(watcher())
        try:
            await asyncio.gather(*[worker() for _ in range(conc)])
        except KeyboardInterrupt:
            st["stop"] = True
            st["reason"] = "Ctrl+C"
        finally:
            st["stop"] = True
            wt.cancel()
            sf.close()
        report()
        left = q.qsize()
        print("Payan. Movafagh: %d | Namovafagh: %d | Baghi-mande: %d"
              % (st["ok"], st["fail"], left))
        if st["reason"]:
            print("Dalil tavaghof:", st["reason"])
        if left or failed:
            print("Dafe-ye bad 'Ersal hamegani' ro bezanid; az hamin ja edame midahad.")
        log_history("ver=%s acc=%s matn=%s ok=%d fail=%d baghi=%d %s"
                    % (VERSION, acc, msg_hash(msg), st["ok"], st["fail"], left, st["reason"]))
    finally:
        await close(client)


def do_report():
    msg = load_msg()
    print("NosKhe:", VERSION)
    print("Matn feli (kod %s):" % msg_hash(msg))
    print(msg)
    print("\nVaziat ersal baraye in matn:")
    accs = list_sessions()
    if not accs:
        print("  account-i nist.")
    for a in accs:
        print("  %s: %d nafar ersal shode" % (a, len(load_sent(a, msg))))
    s = load_settings()
    print("\nSor'at feli:", PROFILES[s["profile"]][0], "| gozaresh har", s["report_every"], "nafar")
    print("\nTarikhche (15 mored akhir):")
    if os.path.exists(HIST_FILE):
        for line in open(HIST_FILE, encoding="utf-8").read().strip().splitlines()[-15:]:
            print("  ", line)
    else:
        print("  hanuz chizi nist.")


def reset_campaign(acc):
    msg = load_msg()
    p = sent_path(acc, msg)
    if os.path.exists(p):
        os.remove(p)
    print("List ersal-shode-ha baraye in matn pak shod. Ersal badi az aval ast.")


def edit_message():
    print("Matn feli:\n" + load_msg())
    print("\nMatn jadid ro benevisid. Har khat ba Enter.")
    print("Vaghti tamam shod yek khat khali (faghat Enter) bezanid.")
    lines = []
    while True:
        s = input()
        if s.strip() == "":
            break
        lines.append(s)
    if lines:
        save_msg("\n".join(lines))
        print("Matn zakhire shod. (matn jadid = ersal jadid, be hame mifrestad)")
    else:
        print("Chizi vared nashod; matn ghabli mimanad.")


def settings_menu():
    s = load_settings()
    print("\nSor'at ersal:")
    for k, (n, c, d) in PROFILES.items():
        mark = "  <-- feli" if k == s["profile"] else ""
        print("  %s) %s (hamzaman %d, takhir %.1f-%.1f sanie)%s" % (k, n, c, d[0], d[1], mark))
    v = input("Adad (Enter = bedun taghir): ").strip()
    if v in PROFILES:
        s["profile"] = v
    r = input("Gozaresh har chand nafar? (feli %d, Enter = bedun taghir): " % s["report_every"]).strip()
    if r.isdigit() and int(r) > 0:
        s["report_every"] = int(r)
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
    for p in glob.glob(os.path.join(BASE, "sent_%s_*.txt" % acc)):
        os.remove(p)
    print("Khorooj anjam shod." if n else "Neshasti peida nashod.")


def menu():
    print("\n========== SHAD MANAGER (%s) ==========" % VERSION)
    print("1) Vorud be account jadid")
    print("2) Test ersal (be khodam)")
    print("3) Namayesh mokhatabin (morattab: akharin bazdid)")
    print("4) Ersal hamegani")
    print("5) Matn etelaiye (taghir)")
    print("6) Gozaresh va vaziat")
    print("7) Shoroo ersal jadid (pak kardan list ersal-shode)")
    print("8) Tanzimat sor'at")
    print("9) Khorooj az account")
    print("0) Bastan")
    return input("Adad: ").strip()


def main():
    print("Pooshe barname:", BASE)
    while True:
        ch = menu()
        if ch == "0":
            break
        if ch == "5":
            edit_message()
            continue
        if ch == "6":
            do_report()
            continue
        if ch == "8":
            settings_menu()
            continue
        if ch not in ("1", "2", "3", "4", "7", "9"):
            print("Adad na-motabar.")
            continue
        acc = pick_account()
        if not acc:
            continue
        try:
            if ch == "1":
                asyncio.run(do_login(acc))
            elif ch == "2":
                asyncio.run(do_test(acc))
            elif ch == "3":
                asyncio.run(do_show(acc))
            elif ch == "4":
                asyncio.run(do_send(acc))
            elif ch == "7":
                reset_campaign(acc)
            elif ch == "9":
                logout(acc)
        except KeyboardInterrupt:
            print("\nMotevaghef shod.")
        except Exception as e:
            print("Khata:", type(e).__name__, str(e)[:300])


main()
```

## ۷. چک‌لیست قبل از هر پاسخ تو

1. نسخه بعدی با شماره جدید و فایل جدید است، نه ویرایش نسخه قبلی.
2. کد کامل است و در بلوک heredoc برای Termux قرار گرفته است.
3. بلوک نصب (alias، VERSIONS.txt، `py_compile`) آخر پاسخ آمده است.
4. منو Finglish است و ساختار ساده حفظ شده است.
5. چیزهای تست‌نشده صادقانه گفته شده‌اند.
6. چیزی درباره رمز، کد یا نشست از کاربر نخواسته شده است.
