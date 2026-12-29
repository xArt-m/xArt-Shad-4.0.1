# بررسی اجباری قبل از بازسازی — xArt Shad 5.0.2

تاریخ بررسی: 2026-12-29  
دامنه: تمام فایل‌های tracked منبع، `reference/shad_v4_original.py`, مستندات تحویل، لایه Kotlin/Chaquopy و workflow بیلد.

## نتیجه بررسی

1. **نقطه ورود:** `python/xart/bridge.py` تنها پل Kotlin/Flutter است. قرارداد `call(method, args_json)` و بسته `{ok,data}` / `{ok:false,error,code}` باید بدون تغییر بماند.
2. **حساب‌ها:** نشست‌ها در `home/.darkob/sessions` هستند؛ `accounts.json` فقط metadata است. `SessionVault` نسخه رمزنگاری‌شده نشست را با Android Keystore نگهداری می‌کند و backup نشست را شامل نمی‌شود.
3. **مسیر ارسال:** `m_send_test`, `m_send_verify_test`, `_run_job` و `_run_send` وجود دارند. `_run_send` هر Exception را `fail` می‌کند و `is_restriction` صرفاً substring است؛ بنابراین Timeout، خطای پاسخ و Rate Limit قابل تمایز نیستند.
4. **دیتابیس و تاریخچه:** هیچ SQLite یا `ShadDB` وجود ندارد. `store.py` فقط JSON/text است. `sent_*.txt` و `ver_*.txt` تنها بعد از عدم Exception نوشته می‌شوند و تراکنش/قفل اتمی ندارند.
5. **Smart History:** ماژول یا پیاده‌سازی مستقل وجود ندارد. `get_chats` فقط raw response را برمی‌گرداند؛ هیچ تطبیق شواهد مخاطب/مکالمه وجود ندارد.
6. **db_cross_account_stats / batch_classify_cross_account:** این نام‌ها در repository وجود ندارند و نباید وانمود شود که موجود بوده‌اند. آمار فعلی از `ops.jsonl` و فایل‌های متنی خوانده می‌شود.
7. **مخاطب/مکالمه:** فقط `get_contacts` و cache محلی وجود دارد. تطبیق بر اساس متن به‌تنهایی وجود ندارد و مدل consent/opt-out در دیتابیس نیست.
8. **Rate Limit:** `is_restriction` خطای احراز، محدودیت و سایر خطاها را مخلوط می‌کند. صف و checkpoint پایدار وجود ندارد.
9. **Restart:** `_job` فقط در حافظه است. عملیات `INFLIGHT` پس از crash بازسازی نمی‌شود؛ فایل `sent` ممکن است ناقص بماند.
10. **هم‌زمانی:** یک job سراسری و حلقه sequential بین حساب‌ها وجود دارد. خطای اتصال یک حساب کل job را متوقف می‌کند. قفل‌های asyncio فقط در یک loop هستند.
11. **UI:** پنج صفحه و ظاهر Liquid Glass سالم‌اند و باید حفظ شوند. `ReportsPage` اکنون فقط سه آمار و per-account قدیمی دارد؛ `SettingsPage` متد `set_settings` را فراخوانی می‌کند که در dispatcher فعلی وجود ندارد.
12. **Build:** Flutter/Dart و Android SDK در sandbox نصب نیستند. workflow فعلی فقط `tests/test_bridge.py` را اجرا می‌کند و artifact هنوز 4.1.1 است.

## تصمیم‌های معماری الزامی

- SQLite به‌عنوان منبع یکتای وضعیت ارسال، صف، checkpoint، محدودیت نرخ و آمار عملیاتی استفاده می‌شود. JSON/text برای settings/templates و مهاجرت نگه داشته می‌شوند، نه به‌عنوان سیستم موازی وضعیت ارسال.
- قبل از هر ایجاد/تغییر schema، backup واقعی از data directory ساخته و مسیر آن ثبت می‌شود. نشست‌های ورود و secretها در backup گنجانده نمی‌شوند.
- ورودی‌های legacy `sent/ver` بدون receipt معتبر به `UNKNOWN` مهاجرت می‌شوند؛ به‌عنوان `CONFIRMED_SENT` فرض نمی‌شوند و کورکورانه retry نمی‌شوند.
- هر operation با `(account, contact_guid, campaign_key, kind)` یکتا و قبل از اجرا در DB ثبت می‌شود. `rnd` پایدار برای درخواست واقعی darkob تولید می‌شود.
- چهار verdict مستقل هستند. Exception/Timeout/HTTP/parse error به‌تنهایی `CONFIRMED_FAILED` نمی‌شوند. `UNKNOWN` و `RATE_LIMITED`自动 retry نمی‌شوند.
- Main Message و Phone Confirmation با `kind` جدا و state جدا نگه داشته می‌شوند.
- هر حساب worker/lock/rate-limit/checkpoint مستقل دارد؛ خطای یک حساب سایر حساب‌ها را متوقف نمی‌کند.
- داشبورد فقط از SQLite می‌خواند و خطای ثبت‌شده را با نتیجه ارسال یکی نمی‌کند.

## محدودیت محیطی صادقانه

این بررسی و تست‌های Python با mock darkob در sandbox انجام می‌شوند. هیچ تست واقعی سرویس شاد یا APK در این محیط ادعا نمی‌شود. بیلد نهایی باید در CI/Android انجام شود و در صورت عدم دستیابی، به‌عنوان تکمیل‌نشده گزارش خواهد شد.
