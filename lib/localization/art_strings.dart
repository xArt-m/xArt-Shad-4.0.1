import '../core/i18n.dart';

/// Trilingual strings for the Art / AI surfaces (English, Farsi, Arabic).
///
/// Kept separate from the legacy `L10n` table so new screens never show a raw
/// key: every access falls back to English, then to the key itself.
class A {
  static String get _lang => L10n.lang;
  static String t(String k) {
    final m = _m[_lang] ?? _m['en']!;
    return m[k] ?? _m['en']![k] ?? k;
  }

  /// Formats a localized string. Supports `{0}` (preferred), `%s` (printf style,
  /// replaced in order) and `%1$s` (positional). Any placeholder left over is
  /// removed before the text reaches the UI — a raw `%s` must never be visible.
  static String f(String k, List<Object> args) {
    var s = t(k);
    for (var i = 0; i < args.length; i++) {
      final v = cleanValue(args[i]);
      s = s.replaceAll('{${i + 1}\$s}', v);
      s = s.replaceAll('{$i}', v);
      s = s.replaceAll('{name}', v);
    }
    if (s.contains('%s')) {
      var n = 0;
      s = s.replaceAllMapped(RegExp(r'%s'), (m) {
        final v = n < args.length ? cleanValue(args[n]) : '';
        n++;
        return v;
      });
    }
    return stripPlaceholders(s);
  }

  /// A value is never rendered as an empty hole or as "null".
  static String cleanValue(Object? v) {
    final s = (v ?? '').toString().trim();
    if (s.isEmpty || s == 'null' || s == 'undefined') return '';
    return s;
  }

  /// Belt-and-braces: removes any unresolved placeholder (`%s`, `%1$s`, `{0}`,
  /// `{name}`, `${x}`) so no raw variable can ever be shown to the user.
  static String stripPlaceholders(String s) {
    if (s.isEmpty) return s;
    if (!s.contains('%') && !s.contains('{')) return s;
    var out = s.replaceAll(RegExp(r'%\d+\$s'), '');
    out = out.replaceAll(RegExp(r'%s'), '');
    out = out.replaceAll(RegExp(r'\{\d+\}'), '');
    out = out.replaceAll('{name}', '');
    out = out.replaceAll(RegExp(r'\s{2,}'), ' ');
    return out.trim();
  }

  /// Name fallback used by every greeting, so an empty name never shows a hole.
  static String safeName(String? name) {
    final n = cleanValue(name);
    if (n.isEmpty) return t('friend');
    return n.length > 40 ? n.substring(0, 40) : n;
  }

  static const Map<String, Map<String, String>> _m = {
    'en': {
      'greet_hi': 'Hi {0}, I am Art.', 'state_online': 'online', 'state_offline_ok': 'offline · core ready',
      'answer_stopped': 'Stopped listening.', 'model_loaded': 'Loaded', 'model_absent': 'Not installed',
      'model_storage': 'Storage', 'model_runtime': 'Runtime', 'model_honest': 'This screen shows the real state only.',
      'listening': 'Listening…', 'speaking': 'Speaking', 'idle_ready': 'Ready · offline',
      'done_ok': 'Done', 'need_help': 'Needs attention', 'local_engine': 'local AI core · no internet',
      'model_inactive': 'Installed · not loaded', 'model_runtime_missing': 'libxart_llama.so not loaded',
      'model_context': 'Context', 'model_load_time': 'Load time', 'model_ram': 'RAM (RSS)',
      'llm_load': 'Load model', 'llm_unload': 'Unload model', 'llm_bench': 'Benchmark',
      'llm_bench_result': 'Real measurements (this device)', 'llm_install': 'Install a model file',
      'llm_install_hint': 'Pick a .gguf file already on this device (downloaded separately).',
      'llm_install_action': 'Install from path', 'llm_remove': 'Remove model',
      'llm_no_model': 'No GGUF model installed. Art answers with the offline NLU + knowledge base; install a model to enable free conversation.',
          'llm_download_title': 'Model bundle',
    'llm_download_note': 'The base app ships without weights. Download the verified GGUF here (resumable, SHA-256 checked).',
    'llm_download': 'Download model',
    'llm_download_stop': 'Stop download',
    'llm_download_state': 'Download',
    'llm_download_done': 'Downloaded and verified',
    'llm_download_resumed': 'Resumed from where it stopped',
    'entry_ask_name': 'What should I call you?',
    'entry_name_hint': 'Your name',
    'entry_start': 'Continue',
    'entry_welcome': 'Welcome, {0}. Everything is ready — shall we start?',
    'entry_loading': 'Preparing your workspace',
    'verify': 'Verify',
    'verify_complete': 'Verified',
    'verify_partial': 'Partly verified',
    'verify_none': 'Not verified',
    'verify_done': 'Check finished: {0} ({1} fields unknown)',
'all_accounts': 'All accounts', 'no_accounts_yet': 'No account yet — add one from Accounts.',
      'engine_ready': 'engine ready', 'engine_llm': 'local model active', 'hyper_island': 'Live status',
      'running_op': 'Running', 'last_error': 'Last error', 'open_art': 'Ask Art', 'new_campaign': 'New campaign',
      'model_status': 'AI model', 'model_active': 'Active engine', 'model_llm': 'On-device LLM',
      'model_none': 'No local LLM installed', 'model_size': 'Model size on disk',
      'model_check': 'Device compatibility', 'model_manage': 'Model management',
      'model_free': 'Release resources', 'model_note': 'Art currently answers with the built-in offline NLU engine (intent + memory + app services). A GGUF model is optional and not bundled.',
      'action_applied': 'Applied', 'action_failed': 'Not applied',
      'ai': 'AI', 'art': 'Art', 'friend': 'friend', 'art_sub': 'Mother AI · Central orchestrator',
      'home': 'Home', 'accounts': 'Accounts', 'contacts': 'Contacts', 'messages': 'Messages', 'settings': 'Settings',
      'welcome': 'Welcome', 'sent_ok': 'Delivered', 'recent_activity': 'Recent activity',
      'no_recent': 'No activity recorded yet.', 'messaging': 'Messaging',
      'ask_art': 'Ask Art…', 'ask_hint': 'Accounts, campaigns, stats, errors — in your language',
      'send': 'Send', 'thinking': 'Art is thinking…', 'working': 'Running operation…',
      'cancel': 'Cancel', 'details': 'Details', 'close': 'Close', 'confirm': 'Confirm & run', 'reject': 'Cancel',
      'reports': 'Agent reports', 'no_reports': 'No agent report for this reply',
      'campaign_agent': 'Campaign Intelligence', 'account_agent': 'Account & System Intelligence',
      'orchestrator': 'Art · Orchestrator', 'confidence': 'Confidence', 'warnings': 'Warnings',
      'requires_confirm': 'Needs your confirmation',
      'op_preview': 'Operation preview', 'account': 'Account', 'msg_type': 'Message type',
      'main_msg': 'Main message', 'verify_msg': 'Phone confirmation',
      'eligible': 'Eligible contacts', 'filtered_out': 'Excluded by filters',
      'already_done': 'Already processed', 'unknown_state': 'Unknown state',
      'known_limits': 'Known official limits', 'no_limits': 'No active official limit',
      'possible_errors': 'Possible errors', 'summary': 'Summary',
      'stop_op': 'Stop operation', 'stopped': 'Stop requested',
      'clear_chat': 'Clear chat', 'chat_cleared': 'Chat cleared',
      'error_generic': 'Something went wrong', 'retry': 'Retry', 'offline_ok': 'Works offline',
      'memory': 'Art memory', 'short_memory': 'Current context', 'long_memory': 'Saved preferences',
      'no_memory': 'Nothing saved yet', 'delete': 'Delete', 'clear_all': 'Clear all',
      'fact': 'Confirmed fact', 'temp': 'Temporary', 'suggestion': 'Suggestion',
      // onboarding
      'whats_your_name': "What's your name?", 'name_hint': 'Your name',
      'welcome_to': 'Welcome to X.Art, {0}.', 'my_name_is_art': 'My name is Art.',
      'agree_q': 'Do you agree to the terms and conditions?', 'i_agree': 'I agree', 'review_terms': 'Review terms',
      'welcome_home': 'Welcome home, {0}.', 'skip': 'Skip', 'continue_': 'Continue',
      'g1': 'I am Art. I run X.Art Shad for you.',
      'g2': 'Your Shad accounts stay yours — I only use the ones you allow.',
      'g3': 'Contacts are analysed locally to find who is eligible.',
      'g4': 'Campaigns always run in two stages: main message, then phone confirmation.',
      'g5': 'I work offline. Statistics, filters and duplicate checks never need internet.',
      'g6': 'Your session is protected by Android Keystore. No code or password is ever stored.',
      'g7': 'Mass sending is your responsibility. Official Shad limits are always respected.',
      'g8': 'You can stop any operation at any moment, per account.',
      // settings
      'appearance': 'Appearance', 'light': 'Light', 'dark': 'Dark',
      'language': 'Language', 'english': 'English', 'farsi': 'فارسی', 'arabic': 'العربية',
      'account_mgmt': 'Account management', 'ai_settings': 'AI settings', 'ai_memory': 'AI memory',
      'campaign_settings': 'Campaign settings', 'notifications': 'Notifications',
      'privacy_security': 'Privacy & security', 'data_mgmt': 'Data management',
      'about': 'About X.Art', 'terms': 'Terms & conditions', 'support': 'Support',
      'replay_intro': 'Replay Art introduction', 'design_system': 'Design system',
      'audit_log': 'Audit log', 'no_audit': 'No audit entries yet',
      'limit_status': 'Official limits', 'limit_clear': 'Mark as reviewed',
      'clear_data': 'Clear local data', 'clear_data_body': 'Removes local caches, chat and analysis. Sessions and settings are kept.',
      'clear_data_done': 'Local data cleared',
      'danger': 'Danger zone', 'full_reset': 'Sign out of all accounts',
      'ai_online': 'Online provider', 'ai_online_note': 'Off by default. Everything you see works fully offline; no sensitive data is ever sent to a model.',
      'ai_confirm_note': 'Confirmation before sensitive operations is always on and cannot be disabled.',
      'ai_lang_note': 'Art answers in the language you write in.',
      'version': 'Version', 'build': 'Build',
    },
    'fa': {
      'greet_hi': 'سلام {0}، من Art هستم.', 'state_online': 'آنلاین', 'state_offline_ok': 'آفلاین · هسته آماده',
      'answer_stopped': 'پاسخ متوقف شد.', 'model_loaded': 'بارگذاری‌شده', 'model_absent': 'نصب نشده',
      'model_storage': 'فضای ذخیره‌سازی', 'model_runtime': 'زمان اجرا', 'model_honest': 'این صفحه فقط وضعیت واقعی را نشان می‌دهد.',
      'listening': 'در حال شنیدن…', 'speaking': 'در حال صحبت', 'idle_ready': 'آماده · آفلاین',
      'done_ok': 'انجام شد', 'need_help': 'نیاز به بررسی', 'local_engine': 'هسته هوش محلی · بدون اینترنت',
      'model_inactive': 'نصب‌شده · بارگذاری نشده', 'model_runtime_missing': 'کتابخانه libxart_llama.so بارگذاری نشد',
      'model_context': 'پنجره متن', 'model_load_time': 'زمان بارگذاری', 'model_ram': 'رم مصرفی (RSS)',
      'llm_load': 'بارگذاری مدل', 'llm_unload': 'خروج مدل از حافظه', 'llm_bench': 'سنجش سرعت',
      'llm_bench_result': 'اندازه‌گیری واقعی (همین دستگاه)', 'llm_install': 'نصب فایل مدل',
      'llm_install_hint': 'یک فایل gguf که از قبل روی دستگاه دانلود کرده‌اید انتخاب کنید.',
      'llm_install_action': 'نصب از مسیر', 'llm_remove': 'حذف مدل',
      'llm_no_model': 'هیچ مدل GGUF نصب نیست. Art با موتور NLU و پایگاه دانش آفلاین پاسخ می‌دهد؛ برای مکالمه آزاد مدل را نصب کنید.',
          'llm_download_title': 'بستهٔ مدل',
    'llm_download_note': 'برنامهٔ پایه بدون وزن\u200cها نصب می\u200cشود. فایل GGUF تأییدشده را از همین\u200cجا بگیرید (قابل ادامه و با بررسی SHA-256).',
    'llm_download': 'دانلود مدل',
    'llm_download_stop': 'توقف دانلود',
    'llm_download_state': 'دانلود',
    'llm_download_done': 'دانلود و تأیید شد',
    'llm_download_resumed': 'از همان\u200cجا که مانده بود ادامه یافت',
    'entry_ask_name': 'شما را چه بنامم؟',
    'entry_name_hint': 'نام شما',
    'entry_start': 'ادامه',
    'entry_welcome': 'خوش آمدی {0}. همه چیز آماده است — شروع کنیم؟',
    'entry_loading': 'آماده‌سازی فضای کار',
    'verify': 'بررسی',
    'verify_complete': 'کامل بررسی شد',
    'verify_partial': 'بررسی ناقص',
    'verify_none': 'بررسی نشده',
    'verify_done': 'بررسی انجام شد: {0} ({1} مورد نامشخص)',
'all_accounts': 'همه حساب‌ها', 'no_accounts_yet': 'هنوز حسابی نیست — از صفحه حساب‌ها اضافه کنید.',
      'engine_ready': 'هسته آماده', 'engine_llm': 'مدل محلی فعال', 'hyper_island': 'وضعیت زنده',
      'running_op': 'در حال اجرا', 'last_error': 'آخرین خطا', 'open_art': 'پرسش از Art', 'new_campaign': 'کمپین جدید',
      'model_status': 'مدل هوش مصنوعی', 'model_active': 'موتور فعال', 'model_llm': 'مدل زبانی روی دستگاه',
      'model_none': 'مدل زبانی محلی نصب نشده', 'model_size': 'حجم مدل روی دیسک',
      'model_check': 'سازگاری دستگاه', 'model_manage': 'مدیریت مدل',
      'model_free': 'آزادسازی منابع', 'model_note': 'Art در حال حاضر با موتور NLU داخلی و آفلاین پاسخ می‌دهد (تشخیص منظور + حافظه + سرویس‌های اپ). مدل GGUF اختیاری است و همراه برنامه ارائه نمی‌شود.',
      'action_applied': 'اعمال شد', 'action_failed': 'اعمال نشد',
      'ai': 'هوش مصنوعی', 'art': 'Art', 'friend': 'دوست من', 'art_sub': 'هوش مصنوعی مادر · هماهنگ‌کننده مرکزی',
      'home': 'خانه', 'accounts': 'حساب‌ها', 'contacts': 'مخاطبین', 'messages': 'پیام‌ها', 'settings': 'تنظیمات',
      'welcome': 'خوش آمدی', 'sent_ok': 'ارسال موفق', 'recent_activity': 'فعالیت اخیر',
      'no_recent': 'هنوز فعالیتی ثبت نشده است.', 'messaging': 'ارسال پیام',
      'ask_art': 'به Art بگویید…', 'ask_hint': 'حساب‌ها، کمپین، آمار، خطاها — به زبان خودتان',
      'send': 'ارسال', 'thinking': 'Art در حال فکر کردن…', 'working': 'در حال اجرای عملیات…',
      'cancel': 'لغو', 'details': 'جزئیات', 'close': 'بستن', 'confirm': 'تأیید و اجرا', 'reject': 'انصراف',
      'reports': 'گزارش دستیارها', 'no_reports': 'برای این پاسخ گزارشی ثبت نشده',
      'campaign_agent': 'هوش کمپین', 'account_agent': 'هوش حساب و سیستم',
      'orchestrator': 'Art · هماهنگ‌کننده', 'confidence': 'اطمینان', 'warnings': 'هشدارها',
      'requires_confirm': 'نیازمند تأیید شما',
      'op_preview': 'پیش‌نمایش عملیات', 'account': 'حساب', 'msg_type': 'نوع پیام',
      'main_msg': 'متن اصلی', 'verify_msg': 'تأیید شماره',
      'eligible': 'مخاطبین واجد شرایط', 'filtered_out': 'حذف‌شده با فیلتر',
      'already_done': 'قبلاً پردازش‌شده', 'unknown_state': 'وضعیت نامشخص',
      'known_limits': 'محدودیت رسمی فعال', 'no_limits': 'محدودیت رسمی فعالی نیست',
      'possible_errors': 'خطاهای احتمالی', 'summary': 'خلاصه',
      'stop_op': 'توقف عملیات', 'stopped': 'درخواست توقف ثبت شد',
      'clear_chat': 'پاک کردن گفتگو', 'chat_cleared': 'گفتگو پاک شد',
      'error_generic': 'مشکلی پیش آمد', 'retry': 'تلاش مجدد', 'offline_ok': 'بدون اینترنت کار می‌کند',
      'memory': 'حافظه Art', 'short_memory': 'زمینه فعلی', 'long_memory': 'ترجیحات ذخیره‌شده',
      'no_memory': 'هنوز چیزی ذخیره نشده', 'delete': 'حذف', 'clear_all': 'پاک کردن همه',
      'fact': 'واقعیت قطعی', 'temp': 'موقت', 'suggestion': 'پیشنهاد',
      'whats_your_name': 'اسمت چیه؟', 'name_hint': 'نام شما',
      'welcome_to': 'به X.Art خوش اومدی {0}.', 'my_name_is_art': 'من Art هستم.',
      'agree_q': 'آیا با قوانین و شرایط موافقید؟', 'i_agree': 'موافقم', 'review_terms': 'مشاهده قوانین',
      'welcome_home': 'خوش اومدی خونه، {0}.', 'skip': 'رد شدن', 'continue_': 'ادامه',
      'g1': 'من Art هستم. X.Art Shad را برای شما مدیریت می‌کنم.',
      'g2': 'حساب‌های شاد شما مال خودتان است — فقط از حساب‌هایی استفاده می‌کنم که اجازه بدهید.',
      'g3': 'مخاطبین به‌صورت محلی تحلیل می‌شوند تا واجد شرایط‌ها پیدا شوند.',
      'g4': 'کمپین همیشه دو مرحله‌ای است: متن اصلی، سپس تأیید شماره.',
      'g5': 'من آفلاین کار می‌کنم. آمار، فیلترها و بررسی تکراری‌ها اینترنت نمی‌خواهند.',
      'g6': 'نشست شما با Android Keystore محافظت می‌شود. هیچ کد یا رمزی ذخیره نمی‌شود.',
      'g7': 'ارسال انبوه مسئولیت شماست. محدودیت‌های رسمی شاد همیشه رعایت می‌شود.',
      'g8': 'هر عملیات را در هر لحظه و برای هر حساب می‌توانید متوقف کنید.',
      'appearance': 'ظاهر', 'light': 'روشن', 'dark': 'تیره',
      'language': 'زبان', 'english': 'English', 'farsi': 'فارسی', 'arabic': 'العربية',
      'account_mgmt': 'مدیریت حساب‌ها', 'ai_settings': 'تنظیمات هوش مصنوعی', 'ai_memory': 'حافظه هوش مصنوعی',
      'campaign_settings': 'تنظیمات کمپین', 'notifications': 'اعلان‌ها',
      'privacy_security': 'حریم خصوصی و امنیت', 'data_mgmt': 'مدیریت داده',
      'about': 'درباره X.Art', 'terms': 'قوانین و شرایط', 'support': 'پشتیبانی',
      'replay_intro': 'پخش دوباره معرفی Art', 'design_system': 'سیستم طراحی',
      'audit_log': 'گزارش رویدادها', 'no_audit': 'رویدادی ثبت نشده',
      'limit_status': 'محدودیت‌های رسمی', 'limit_clear': 'بررسی شد',
      'clear_data': 'پاک کردن داده‌های محلی', 'clear_data_body': 'حافظه موقت، گفتگو و تحلیل‌ها پاک می‌شود. نشست‌ها و تنظیمات می‌مانند.',
      'clear_data_done': 'داده‌های محلی پاک شد',
      'danger': 'ناحیه حساس', 'full_reset': 'خروج از همه حساب‌ها',
      'ai_online': 'سرویس آنلاین', 'ai_online_note': 'به‌صورت پیش‌فرض خاموش است. همه‌چیز کاملاً آفلاین کار می‌کند و هیچ داده حساسی به مدل ارسال نمی‌شود.',
      'ai_confirm_note': 'تأیید پیش از عملیات حساس همیشه روشن است و خاموش نمی‌شود.',
      'ai_lang_note': 'Art به همان زبانی پاسخ می‌دهد که می‌نویسید.',
      'version': 'نسخه', 'build': 'بیلد',
    },
    'ar': {
      'greet_hi': 'مرحباً {0}، أنا Art.', 'state_online': 'متصل', 'state_offline_ok': 'دون إنترنت · النواة جاهزة',
      'answer_stopped': 'تم إيقاف الاستجابة.', 'model_loaded': 'محمّل', 'model_absent': 'غير مثبت',
      'model_storage': 'التخزين', 'model_runtime': 'بيئة التشغيل', 'model_honest': 'تعرض هذه الشاشة الحالة الحقيقية فقط.',
      'listening': 'يستمع…', 'speaking': 'يتحدث', 'idle_ready': 'جاهز · دون إنترنت',
      'done_ok': 'تم', 'need_help': 'يحتاج مراجعة', 'local_engine': 'نواة الذكاء المحلية · بلا إنترنت',
      'model_inactive': 'مثبت · غير محمّل', 'model_runtime_missing': 'لم يتم تحميل libxart_llama.so',
      'model_context': 'سياق النص', 'model_load_time': 'زمن التحميل', 'model_ram': 'الذاكرة (RSS)',
      'llm_load': 'تحميل النموذج', 'llm_unload': 'إخراج النموذج', 'llm_bench': 'قياس السرعة',
      'llm_bench_result': 'قياسات حقيقية (هذا الجهاز)', 'llm_install': 'تثبيت ملف نموذج',
      'llm_install_hint': 'اختر ملف gguf موجوداً مسبقاً على الجهاز.',
      'llm_install_action': 'تثبيت من المسار', 'llm_remove': 'حذف النموذج',
      'llm_no_model': 'لا يوجد نموذج GGUF مثبت. يجيب Art بمحرك NLU وقاعدة المعرفة؛ ثبّت نموذجاً للمحادثة الحرة.',
          'llm_download_title': 'حزمة النموذج',
    'llm_download_note': 'يأتي التطبيق الأساسي بدون الأوزان. نزّل ملف GGUF الموثّق من هنا (قابل للاستئناف مع تحقق SHA-256).',
    'llm_download': 'تنزيل النموذج',
    'llm_download_stop': 'إيقاف التنزيل',
    'llm_download_state': 'التنزيل',
    'llm_download_done': 'تم التنزيل والتحقق',
    'llm_download_resumed': 'استُكمل من حيث توقف',
    'entry_ask_name': 'بماذا أناديك؟',
    'entry_name_hint': 'اسمك',
    'entry_start': 'متابعة',
    'entry_welcome': 'أهلاً {0}. كل شيء جاهز — نبدأ؟',
    'entry_loading': 'جارٍ تجهيز مساحتك',
    'verify': 'تحقّق',
    'verify_complete': 'تم التحقّق',
    'verify_partial': 'تحقّق جزئي',
    'verify_none': 'لم يتم التحقّق',
    'verify_done': 'انتهى التحقّق: {0} ({1} حقل غير معروف)',
'all_accounts': 'كل الحسابات', 'no_accounts_yet': 'لا يوجد حساب بعد — أضف واحداً من صفحة الحسابات.',
      'engine_ready': 'المحرك جاهز', 'engine_llm': 'نموذج محلي نشط', 'hyper_island': 'الحالة المباشرة',
      'running_op': 'قيد التنفيذ', 'last_error': 'آخر خطأ', 'open_art': 'اسأل Art', 'new_campaign': 'حملة جديدة',
      'model_status': 'نموذج الذكاء', 'model_active': 'المحرك النشط', 'model_llm': 'نموذج لغوي على الجهاز',
      'model_none': 'لا يوجد نموذج محلي مثبت', 'model_size': 'حجم النموذج على القرص',
      'model_check': 'توافق الجهاز', 'model_manage': 'إدارة النموذج',
      'model_free': 'تحرير الموارد', 'model_note': 'يجيب Art حالياً بمحرك NLU محلي (نية + ذاكرة + خدمات التطبيق). نموذج GGUF اختياري وغير مضمّن.',
      'action_applied': 'تم التطبيق', 'action_failed': 'لم يتم التطبيق',
      'ai': 'الذكاء الاصطناعي', 'art': 'Art', 'friend': 'صديقي', 'art_sub': 'الذكاء الأم · المنسق المركزي',
      'home': 'الرئيسية', 'accounts': 'الحسابات', 'contacts': 'جهات الاتصال', 'messages': 'الرسائل', 'settings': 'الإعدادات',
      'welcome': 'مرحباً', 'sent_ok': 'أُرسلت', 'recent_activity': 'النشاط الأخير',
      'no_recent': 'لا يوجد نشاط مسجل بعد.', 'messaging': 'المراسلة',
      'ask_art': 'اكتب إلى Art…', 'ask_hint': 'الحسابات والحملات والإحصاءات والأخطاء — بلغتك',
      'send': 'إرسال', 'thinking': 'Art يفكر…', 'working': 'جارٍ تنفيذ العملية…',
      'cancel': 'إلغاء', 'details': 'التفاصيل', 'close': 'إغلاق', 'confirm': 'تأكيد وتنفيذ', 'reject': 'تراجع',
      'reports': 'تقارير الوكلاء', 'no_reports': 'لا يوجد تقرير لهذا الرد',
      'campaign_agent': 'ذكاء الحملات', 'account_agent': 'ذكاء الحساب والنظام',
      'orchestrator': 'Art · المنسق', 'confidence': 'الثقة', 'warnings': 'تحذيرات',
      'requires_confirm': 'يحتاج تأكيدك',
      'op_preview': 'معاينة العملية', 'account': 'الحساب', 'msg_type': 'نوع الرسالة',
      'main_msg': 'الرسالة الرئيسية', 'verify_msg': 'تأكيد الرقم',
      'eligible': 'جهات مؤهلة', 'filtered_out': 'مستبعدة بالفلاتر',
      'already_done': 'تمت معالجتها سابقاً', 'unknown_state': 'حالة غير معروفة',
      'known_limits': 'حدود رسمية نشطة', 'no_limits': 'لا يوجد حد رسمي نشط',
      'possible_errors': 'أخطاء محتملة', 'summary': 'الملخص',
      'stop_op': 'إيقاف العملية', 'stopped': 'تم طلب الإيقاف',
      'clear_chat': 'مسح المحادثة', 'chat_cleared': 'تم مسح المحادثة',
      'error_generic': 'حدث خطأ', 'retry': 'إعادة المحاولة', 'offline_ok': 'يعمل دون إنترنت',
      'memory': 'ذاكرة Art', 'short_memory': 'السياق الحالي', 'long_memory': 'التفضيلات المحفوظة',
      'no_memory': 'لا يوجد شيء محفوظ', 'delete': 'حذف', 'clear_all': 'مسح الكل',
      'fact': 'حقيقة مؤكدة', 'temp': 'مؤقت', 'suggestion': 'اقتراح',
      'whats_your_name': 'ما اسمك؟', 'name_hint': 'اسمك',
      'welcome_to': 'أهلاً بك في X.Art، {0}.', 'my_name_is_art': 'اسمي Art.',
      'agree_q': 'هل توافق على الشروط والأحكام؟', 'i_agree': 'أوافق', 'review_terms': 'مراجعة الشروط',
      'welcome_home': 'أهلاً بك في بيتك، {0}.', 'skip': 'تخطي', 'continue_': 'متابعة',
      'g1': 'أنا Art. أدير X.Art Shad من أجلك.',
      'g2': 'حساباتك في شاد تبقى لك — أستخدم فقط ما تسمح به.',
      'g3': 'يتم تحليل جهات الاتصال محلياً لإيجاد المؤهلين.',
      'g4': 'الحملة دائماً بمرحلتين: الرسالة الرئيسية ثم تأكيد الرقم.',
      'g5': 'أعمل دون إنترنت. الإحصاءات والفلاتر وفحص التكرار لا تحتاج شبكة.',
      'g6': 'جلستك محمية بـ Android Keystore. لا يتم تخزين أي رمز أو كلمة مرور.',
      'g7': 'الإرسال الجماعي مسؤوليتك. حدود شاد الرسمية تُحترم دائماً.',
      'g8': 'يمكنك إيقاف أي عملية في أي لحظة ولكل حساب.',
      'appearance': 'المظهر', 'light': 'فاتح', 'dark': 'داكن',
      'language': 'اللغة', 'english': 'English', 'farsi': 'فارسی', 'arabic': 'العربية',
      'account_mgmt': 'إدارة الحسابات', 'ai_settings': 'إعدادات الذكاء', 'ai_memory': 'ذاكرة الذكاء',
      'campaign_settings': 'إعدادات الحملة', 'notifications': 'الإشعارات',
      'privacy_security': 'الخصوصية والأمان', 'data_mgmt': 'إدارة البيانات',
      'about': 'حول X.Art', 'terms': 'الشروط والأحكام', 'support': 'الدعم',
      'replay_intro': 'إعادة مقدمة Art', 'design_system': 'نظام التصميم',
      'audit_log': 'سجل الأحداث', 'no_audit': 'لا توجد أحداث',
      'limit_status': 'الحدود الرسمية', 'limit_clear': 'تمت المراجعة',
      'clear_data': 'مسح البيانات المحلية', 'clear_data_body': 'يمسح الذاكرة المؤقتة والمحادثة والتحليلات. تبقى الجلسات والإعدادات.',
      'clear_data_done': 'تم مسح البيانات المحلية',
      'danger': 'منطقة حساسة', 'full_reset': 'تسجيل الخروج من كل الحسابات',
      'ai_online': 'مزود متصل', 'ai_online_note': 'متوقف افتراضياً. كل شيء يعمل محلياً ولا تُرسل أي بيانات حساسة إلى نموذج.',
      'ai_confirm_note': 'التأكيد قبل العمليات الحساسة مفعّل دائماً ولا يمكن إيقافه.',
      'ai_lang_note': 'يجيب Art باللغة التي تكتب بها.',
      'version': 'الإصدار', 'build': 'البناء',
    },
  };
}
