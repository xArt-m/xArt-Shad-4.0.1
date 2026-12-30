import 'dart:async';
import 'dart:convert';
import 'package:flutter/foundation.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'bridge.dart';
import 'i18n.dart';
import 'state.dart';

/// One chat message. [action] is a pending Art proposal (e.g. a prepared
/// campaign token) that only runs after the user taps confirm.
class ArtMsg {
  String role; // 'user' | 'art'
  String text;
  List<dynamic> reports; // agent report envelopes from the Python core
  Map<String, dynamic>? action;
  bool actionDone;

  ArtMsg(this.role, this.text, {this.reports = const [], this.action, this.actionDone = false});

  Map<String, dynamic> toJson() => {'r': role, 't': text, 'rep': reports, 'act': action, 'done': actionDone};

  factory ArtMsg.fromJson(Map<String, dynamic> j) => ArtMsg(
        (j['r'] ?? 'art').toString(),
        (j['t'] ?? '').toString(),
        reports: (j['rep'] as List?)?.cast<dynamic>() ?? const [],
        action: (j['act'] as Map?)?.cast<String, dynamic>(),
        actionDone: j['done'] == true,
      );
}

/// Art conversation state: short-term memory (current topic, pending
/// question, last proposal) persisted locally on the device. Secrets such as
/// codes/passwords are never stored here — pure-digit user messages are
/// skipped entirely.
class ArtState extends ChangeNotifier {
  List<ArtMsg> msgs = [];
  bool busy = false;
  bool loaded = false;
  Map<String, dynamic>? pending;

  Future<void> load() async {
    if (loaded) return;
    loaded = true;
    try {
      final p = await SharedPreferences.getInstance();
      final raw = p.getString('art_msgs');
      if (raw != null && raw.isNotEmpty) {
        final list = (jsonDecode(raw) as List).cast<dynamic>();
        msgs = list.map((e) => ArtMsg.fromJson((e as Map).cast<String, dynamic>())).toList();
      }
      final pr = p.getString('art_pending');
      if (pr != null && pr.isNotEmpty) pending = (jsonDecode(pr) as Map).cast<String, dynamic>();
    } catch (_) {}
    notifyListeners();
  }

  Future<void> _save() async {
    try {
      final p = await SharedPreferences.getInstance();
      final keep = <Map<String, dynamic>>[];
      for (final m in msgs) {
        // never persist likely secrets (bare codes / digit strings)
        if (m.role == 'user' && RegExp(r'^\d{4,}$').hasMatch(m.text.trim())) continue;
        keep.add(m.toJson());
      }
      await p.setString('art_msgs', jsonEncode(keep.length > 60 ? keep.sublist(keep.length - 60) : keep));
      await p.setString('art_pending', pending == null ? '' : jsonEncode(pending));
    } catch (_) {}
  }

  Map<String, dynamic> _ctx() => {
        'active_account': app.active,
        'lang': app.lang,
        'display_name': app.displayName,
        'memory_enabled': app.artMemory,
        if (pending != null) 'pending': pending,
      };

  Future<void> welcome() async {
    if (msgs.isNotEmpty) return;
    msgs.add(ArtMsg('art', 'art_welcome_home'.trf([app.displayName.isEmpty ? '👋' : app.displayName])));
    notifyListeners();
    unawaited(_save());
  }

  Future<void> send(String text) async {
    final t = text.trim();
    if (t.isEmpty || busy) return;
    msgs.add(ArtMsg('user', t));
    busy = true;
    notifyListeners();
    unawaited(_save());
    try {
      final r = await Bridge.map('art_chat', {'text': t, 'ctx': _ctx()});
      final action = (r['action'] as Map?)?.cast<String, dynamic>();
      pending = (r['pending'] as Map?)?.cast<String, dynamic>();
      msgs.add(ArtMsg('art', (r['text'] ?? '').toString(),
          reports: (r['reports'] as List?)?.cast<dynamic>() ?? const [], action: action));
    } on BridgeError {
      msgs.add(ArtMsg('art', 'art_offline'.tr));
    } catch (_) {
      msgs.add(ArtMsg('art', 'art_offline'.tr));
    } finally {
      busy = false;
      notifyListeners();
      unawaited(_save());
    }
  }

  /// Execute a confirmed proposal. Campaigns go through the same prepared-
  /// token path as the manual flow (prepare -> confirm -> start).
  Future<void> confirmAction(ArtMsg m) async {
    final a = m.action;
    if (a == null || m.actionDone || busy) return;
    busy = true;
    notifyListeners();
    try {
      final type = (a['type'] ?? '').toString();
      if (type == 'confirm_plan') {
        await Bridge.map('art_confirm', {'token': a['token']});
        app.startedJob();
        msgs.add(ArtMsg('art', 'art_started'.tr));
      } else if (type == 'confirm_sync') {
        final acc = (a['account'] ?? app.active).toString();
        msgs.add(ArtMsg('art', 'art_sync_started'.trf([acc])));
        m.actionDone = true;
        unawaited(app.loadContacts(refresh: true));
      }
      m.actionDone = true;
    } on BridgeError catch (e) {
      msgs.add(ArtMsg('art', e.message));
    } finally {
      busy = false;
      notifyListeners();
      unawaited(_save());
    }
  }

  void cancelAction(ArtMsg m) {
    m.actionDone = true;
    notifyListeners();
    unawaited(_save());
  }

  Future<void> clearAll() async {
    msgs = [];
    pending = null;
    notifyListeners();
    try {
      final p = await SharedPreferences.getInstance();
      await p.remove('art_msgs');
      await p.remove('art_pending');
    } catch (_) {}
  }
}

final ArtState art = ArtState();
