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
  final ValueNotifier<String> langN = ValueNotifier<String>('en');
  String lang = 'en';
  final ValueNotifier<String> themeN = ValueNotifier<String>('dark');
  String themeMode = 'dark'; // dark (default) | light — the only two themes
  double glass = 0.10;
  bool notifications = true;

  // ---- onboarding / Art preferences
  bool onboarded = false;
  bool replay = false;
  int replayGen = 0;
  String termsVersion = '';
  String displayName = '';
  bool artMemory = true;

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

  bool get jobRunning => job != null && (job!['status'] == 'running' || job!['status'] == 'stopping');

  Future<void> boot() async {
    try {
      final p = await SharedPreferences.getInstance();
      lang = p.getString('lang') ?? 'en';
      themeMode = p.getString('theme') ?? 'dark';
      glass = p.getDouble('glass') ?? 0.10;
      notifications = p.getBool('notifications') ?? true;
      onboarded = p.getBool('onboarded') ?? false;
      termsVersion = p.getString('terms_version') ?? '';
      displayName = p.getString('display_name') ?? '';
      artMemory = p.getBool('art_memory') ?? true;
      L10n.lang = lang;
      langN.value = lang;
      C.light = themeMode == 'light';
      themeN.value = themeMode;
      GlassCfg.level.value = glass;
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

  Future<void> setGlass(double v) async {
    glass = v;
    GlassCfg.level.value = v;
    (await SharedPreferences.getInstance()).setDouble('glass', v);
  }

  Future<void> setNotifications(bool v) async {
    notifications = v;
    (await SharedPreferences.getInstance()).setBool('notifications', v);
    notifyListeners();
  }

  Future<void> setTheme(String v) async {
    themeMode = v == 'light' ? 'light' : 'dark';
    C.light = themeMode == 'light';
    themeN.value = themeMode;
    (await SharedPreferences.getInstance()).setString('theme', themeMode);
    notifyListeners();
  }

  Future<void> setArtMemory(bool v) async {
    artMemory = v;
    (await SharedPreferences.getInstance()).setBool('art_memory', v);
    notifyListeners();
  }

  /// Persisted acceptance of the cinematic intro + the current terms version.
  Future<void> finishOnboarding(String name) async {
    onboarded = true;
    replay = false;
    termsVersion = '1.0';
    if (name.trim().isNotEmpty) displayName = name.trim();
    final p = await SharedPreferences.getInstance();
    await p.setBool('onboarded', true);
    await p.setString('terms_version', termsVersion);
    if (displayName.isNotEmpty) await p.setString('display_name', displayName);
    notifyListeners();
    unawaited(Bridge.map('art_memory', {'op': 'remember', 'display_name': displayName, 'lang': lang}).catchError((_) => <String, dynamic>{}));
  }

  /// Re-watch the Art intro from Settings (does not clear terms acceptance).
  void replayIntro() {
    replay = true;
    replayGen++;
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
    _poll = Timer.periodic(const Duration(milliseconds: 1200), (_) => _tick());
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
