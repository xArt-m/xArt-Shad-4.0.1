import 'dart:async';
import 'package:flutter/foundation.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'bridge.dart';
import 'i18n.dart';
import 'theme.dart';

class Contact {
  final String guid, first, last, username, phone, avatar;
  final bool verified, deleted;
  final int lastOnline;
  Contact(Map<String, dynamic> j)
      : guid = (j['guid'] ?? '').toString(),
        first = (j['first_name'] ?? '').toString(),
        last = (j['last_name'] ?? '').toString(),
        username = (j['username'] ?? '').toString(),
        phone = (j['phone'] ?? '').toString(),
        avatar = (j['avatar'] ?? '').toString(),
        verified = j['verified'] == true,
        deleted = j['deleted'] == true,
        lastOnline = (j['last_online'] ?? 0) as int;
  String get name {
    final n = '$first $last'.trim();
    return n.isEmpty ? '—' : n;
  }
}

class AppState extends ChangeNotifier {
  // ---- preferences
  final ValueNotifier<String> langN = ValueNotifier<String>('fa');
  String lang = 'fa';
  double glass = 0.10;
  /// Text zoom the user chose in settings (0.85 … 1.30). Applied globally.
  double fontScale = 1.0;
  bool notifications = true;
  String themeId = 'midnight';
  /// Display name captured by Art during the cinematic onboarding (non-sensitive).
  String userName = '';
  String shellId = 'prism';
  bool liteMode = false;

  // ---- accounts
  bool booting = true;
  String bootError = '';
  List<Map<String, dynamic>> accounts = [];
  String active = '';
  String connState = 'check'; // check | ok | fail
  String connDetail = '';

  // ---- contacts of the active account
  List<Contact> contacts = [];
  Map<String, dynamic> stats = {};
  String syncedAt = '';
  bool contactsLoading = false;
  String contactsError = '';

  // ---- job
  Map<String, dynamic>? job;
  Timer? _poll;
  String _lastJobStatus = 'idle';

  // ---- activity
  List<String> recent = [];

  Map<String, dynamic>? get activeInfo {
    for (final a in accounts) {
      if (a['account'] == active) return a;
    }
    return null;
  }

  bool get jobRunning => job != null && (job?['status'] == 'running' || job?['status'] == 'stopping');
  int _jobInt(String key) {
    final v = job?[key];
    if (v is int) return v;
    if (v is num) return v.toInt();
    return int.tryParse('${v ?? ''}') ?? 0;
  }
  int get jobSent => _jobInt('ok');
  int get jobFail => _jobInt('fail');
  int get jobSkip => _jobInt('skip');
  int get jobTotal => _jobInt('total');
  int get jobProcessed {
    final p = job?['processed'];
    if (p is int) return p;
    if (p is num) return p.toInt();
    return int.tryParse('${p ?? ''}') ?? (jobSent + jobFail + jobSkip);
  }

  Future<void> boot() async {
    try {
      final p = await SharedPreferences.getInstance();
      lang = p.getString('lang') ?? 'en';
      userName = p.getString('art_user_name') ?? '';
      glass = p.getDouble('glass') ?? 0.10;
      fontScale = (p.getDouble('fontScale') ?? 1.0).clamp(0.85, 1.30).toDouble();
      notifications = p.getBool('notifications') ?? true;
      themeId = p.getString('themeId') ?? 'obsidian';
      shellId = p.getString('shellId') ?? 'prism';
      liteMode = p.getBool('liteMode') ?? false;
      L10n.lang = lang;
      langN.value = lang;
      GlassCfg.level.value = glass;
      GlassCfg.themeId.value = themeId;
      GlassCfg.shell.value = shellId == 'classic' ? ShellStyle.classic : (shellId == 'lite' ? ShellStyle.lite : ShellStyle.prism);
      GlassCfg.liteMode.value = liteMode;
    } catch (_) {}
    notifyListeners();
    await refreshAccounts();
    booting = false;
    notifyListeners();
    unawaited(checkConnection());
    unawaited(_restoreActive());
    unawaited(loadRecent());
  }

  Future<void> setLang(String v) async {
    lang = v;
    L10n.lang = v;
    langN.value = v;
    (await SharedPreferences.getInstance()).setString('lang', v);
    notifyListeners();
  }

  Future<void> setUserName(String v) async {
    userName = v.trim();
    (await SharedPreferences.getInstance()).setString('art_user_name', userName);
    notifyListeners();
  }

  Future<void> setGlass(double v) async {
    glass = v;
    GlassCfg.level.value = v;
    (await SharedPreferences.getInstance()).setDouble('glass', v);
  }

  Future<void> setFontScale(double v) async {
    fontScale = v.clamp(0.85, 1.30).toDouble();
    (await SharedPreferences.getInstance()).setDouble('fontScale', fontScale);
    notifyListeners();
  }

  Future<void> setNotifications(bool v) async {
    notifications = v;
    (await SharedPreferences.getInstance()).setBool('notifications', v);
    notifyListeners();
  }

  Future<void> setTheme(String id) async {
    themeId = id;
    GlassCfg.themeId.value = id;
    (await SharedPreferences.getInstance()).setString('themeId', id);
    notifyListeners();
  }

  Future<void> setShell(ShellStyle style) async {
    shellId = style.name;
    GlassCfg.shell.value = style;
    (await SharedPreferences.getInstance()).setString('shellId', style.name);
    notifyListeners();
  }

  Future<void> setLiteMode(bool v) async {
    liteMode = v;
    GlassCfg.liteMode.value = v;
    (await SharedPreferences.getInstance()).setBool('liteMode', v);
    notifyListeners();
  }

  Future<void> refreshAccounts() async {
    try {
      final d = await Bridge.map('list_accounts');
      accounts = (d['accounts'] as List).map((e) => (e as Map).cast<String, dynamic>()).toList();
      final last = (d['last'] ?? '').toString();
      if (active.isEmpty || !accounts.any((a) => a['account'] == active)) {
        active = accounts.any((a) => a['account'] == last) ? last : (accounts.isNotEmpty ? accounts.first['account'] as String : '');
      }
      bootError = '';
    } on BridgeError catch (e) {
      bootError = e.message;
    }
    notifyListeners();
  }

  Future<void> _restoreActive() async {
    if (active.isEmpty) return;
    try {
      await Bridge.call('restore_session', {'account': active});
      await refreshAccounts();
      await loadContacts();
    } on BridgeError {
      await refreshAccounts();
    }
  }

  String switchingTo = '';
  String switchedFlash = '';

  /// Used by the account island: switch + connect, with visible progress.
  Future<void> switchAccount(String acc) async {
    if (acc == active || switchingTo.isNotEmpty) return;
    switchingTo = acc;
    notifyListeners();
    try {
      await setActive(acc);
      try {
        await Bridge.call('restore_session', {'account': acc});
      } on BridgeError {
        // saved session only; the user can reconnect from Accounts
      }
      await refreshAccounts();
      switchedFlash = acc;
    } finally {
      switchingTo = '';
      notifyListeners();
    }
    Future<void>.delayed(const Duration(milliseconds: 1600), () {
      if (switchedFlash == acc) {
        switchedFlash = '';
        notifyListeners();
      }
    });
  }

  Future<void> setActive(String acc) async {
    active = acc;
    contacts = [];
    stats = {};
    syncedAt = '';
    contactsError = '';
    notifyListeners();
    try {
      await Bridge.call('set_active', {'account': acc});
    } catch (_) {}
    await loadContacts();
  }

  Future<void> checkConnection() async {
    connState = 'check';
    notifyListeners();
    try {
      final d = await Bridge.map('diagnostics');
      final dcs = d['dcs'];
      if (dcs is Map && dcs['status'] != null && (dcs['status'] as int) < 500) {
        connState = 'ok';
        connDetail = '${dcs['ms']} ms';
      } else {
        connState = 'fail';
        connDetail = dcs is Map ? (dcs['error'] ?? '').toString() : '';
      }
    } on BridgeError catch (e) {
      connState = 'fail';
      connDetail = e.message;
    }
    notifyListeners();
  }

  Future<void> loadContacts({bool refresh = false}) async {
    if (active.isEmpty) return;
    contactsLoading = true;
    contactsError = '';
    notifyListeners();
    try {
      final d = await Bridge.map('get_contacts', {'account': active, 'refresh': refresh});
      contacts = (d['users'] as List).map((e) => Contact((e as Map).cast<String, dynamic>())).where((c) => !c.deleted).toList();
      stats = (d['stats'] as Map).cast<String, dynamic>();
      syncedAt = (d['synced_at'] ?? '').toString();
      if (!refresh && contacts.isEmpty && (d['cached'] == true) == false) {
        // empty cache without a fetch -> nothing yet
      }
    } on BridgeError catch (e) {
      contactsError = e.message;
    }
    contactsLoading = false;
    await refreshAccounts();
  }

  Future<void> loadRecent() async {
    try {
      final d = await Bridge.map('report');
      recent = (d['history'] as List).map((e) => e.toString()).take(6).toList();
      notifyListeners();
    } catch (_) {}
  }

  // ---------------- job polling
  void watchJob() {
    _poll?.cancel();
    _poll = Timer.periodic(const Duration(milliseconds: 2500), (_) => _tick());
    _tick();
  }

  Future<void> _tick() async {
    try {
      final d = await Bridge.map('job_status');
      job = d;
      final st = (d['status'] ?? 'idle').toString();
      if (st == 'running' || st == 'stopping') {
        unawaited(Bridge.keepAlive(true, '${d['processed']}/${d['total']}  •  ${d['acc']}'));
      }
      if ((_lastJobStatus == 'running' || _lastJobStatus == 'stopping') && st != 'running' && st != 'stopping') {
        unawaited(Bridge.keepAlive(false));
        if (notifications) {
          unawaited(Bridge.notify('xArt Shad', '${'sent_ok'.tr}: ${d['ok']}  •  ${'sent_fail'.tr}: ${d['fail']}'));
        }
        _poll?.cancel();
        unawaited(loadRecent());
      }
      _lastJobStatus = st;
      notifyListeners();
    } catch (_) {}
  }

  /// Stops the running send job through the core (real cancellation, not a UI flag).
  Future<bool> cancelJob() async {
    try {
      await Bridge.call('job_cancel');
      notifyListeners();
      return true;
    } catch (_) {
      return false;
    }
  }

  void clearJob() {
    job = null;
    notifyListeners();
  }

  void startedJob() {
    _lastJobStatus = 'running';
    watchJob();
  }

  @override
  void dispose() {
    _poll?.cancel();
    super.dispose();
  }
}

final AppState app = AppState();
