import 'package:flutter/material.dart';
import '../core/art_state.dart';
import '../core/bridge.dart';
import '../core/i18n.dart';
import '../core/state.dart';
import '../core/theme.dart';
import '../widgets/common.dart';
import 'onboarding.dart';
import 'reports.dart';

class SettingsPage extends StatefulWidget {
  final ValueChanged<int>? onGo;
  const SettingsPage({super.key, this.onGo});
  @override
  State<SettingsPage> createState() => _SettingsPageState();
}

class _SettingsPageState extends State<SettingsPage> {
  Map<String, dynamic> s = {};
  Map<String, dynamic>? diag;
  bool diagBusy = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      s = await Bridge.map('get_settings');
    } catch (_) {}
    if (mounted) setState(() {});
  }

  Future<void> _set(String k, dynamic v) async {
    try {
      s = await Bridge.map('set_settings', {'values': {k: v}});
      if (mounted) setState(() {});
    } on BridgeError catch (e) {
      if (mounted) showMsg(context, e.message, error: true);
    }
  }

  Widget _num(String k, String label) {
    final v = (s[k] ?? 0) as int;
    return Row(children: [
      Expanded(child: Text(label, style: const TextStyle(fontSize: 13.5))),
      IconButton(onPressed: v > 0 ? () => _set(k, v - 1) : null, icon: const Icon(Icons.remove_circle_outline)),
      SizedBox(width: 34, child: Text('$v', textAlign: TextAlign.center, style: const TextStyle(fontWeight: FontWeight.w800))),
      IconButton(onPressed: () => _set(k, v + 1), icon: Icon(Icons.add_circle_outline, color: C.cyan)),
    ]);
  }

  Future<void> _backup() async {
    try {
      final dir = await Bridge.cacheDir();
      final path = '$dir/xart-backup.zip';
      final r = await Bridge.map('backup_create', {'dest': path});
      final saved = await Bridge.saveBackup(path);
      if (mounted) showMsg(context, '${'backup_done'.trf([saved ?? path])} (${r['files']})');
    } on BridgeError catch (e) {
      if (mounted) showMsg(context, e.message, error: true);
    } catch (e) {
      if (mounted) showMsg(context, e.toString(), error: true);
    }
  }

  Future<void> _restore() async {
    try {
      final p = await Bridge.pickBackup();
      if (p == null) return;
      final r = await Bridge.map('backup_restore', {'src': p});
      await _load();
      if (mounted) showMsg(context, 'restore_done'.trf([r['files']]));
    } on BridgeError catch (e) {
      if (mounted) showMsg(context, e.message, error: true);
    } catch (e) {
      if (mounted) showMsg(context, e.toString(), error: true);
    }
  }

  Future<void> _viewMemory() async {
    Map<String, dynamic> mem = {};
    try {
      final d = await Bridge.map('art_memory', {'op': 'get'});
      mem = (d['memory'] as Map?)?.cast<String, dynamic>() ?? {};
    } catch (_) {}
    if (!mounted) return;
    final lines = <String>[];
    final dn = (mem['display_name'] ?? app.displayName).toString();
    if (dn.isNotEmpty) lines.add('${'art_f_label'.tr}: $dn');
    final lg = (mem['lang'] ?? app.lang).toString();
    if (lg.isNotEmpty) lines.add('${'language'.tr}: $lg');
    final la = (mem['last_account'] ?? '').toString();
    if (la.isNotEmpty) lines.add('${'art_f_account'.tr}: $la');
    final labels = (mem['labels'] as Map?)?.cast<String, dynamic>() ?? {};
    labels.forEach((k, v) => lines.add('$k: $v'));
    await showGlassSheet(
      context,
      title: 'art_memory_title'.tr,
      child: lines.isEmpty
          ? Text('art_memory_empty'.tr, style: TextStyle(color: C.text2))
          : Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              for (final l in lines) Padding(padding: const EdgeInsets.only(bottom: 8), child: Text(l)),
            ]),
    );
  }

  Future<void> _clearArt() async {
    if (!await confirmDialog(context, 'art_memory_clear'.tr, '', color: C.err)) return;
    try {
      await Bridge.call('art_memory', {'op': 'clear'});
    } catch (_) {}
    await art.clearAll();
    if (mounted) showMsg(context, 'saved_ok'.tr);
  }

  Future<void> _runDiag() async {
    setState(() => diagBusy = true);
    try {
      diag = await Bridge.map('diagnostics');
    } on BridgeError catch (e) {
      diag = {'error': e.message};
    }
    if (mounted) setState(() => diagBusy = false);
  }

  @override
  Widget build(BuildContext context) {
    final profiles = (s['profiles'] as Map?)?.cast<String, dynamic>() ?? {};
    return ListenableBuilder(
      listenable: app,
      builder: (context, _) => PageScaffold(
        title: 'nav_settings'.tr,
        children: [
          Glass(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text('language'.tr, style: const TextStyle(fontWeight: FontWeight.w800)),
              const SizedBox(height: 10),
              Wrap(spacing: 8, children: [
                ChipX(label: 'فارسی', selected: app.lang == 'fa', onTap: () => app.setLang('fa')),
                ChipX(label: 'English', selected: app.lang == 'en', onTap: () => app.setLang('en')),
                ChipX(label: 'العربية', selected: app.lang == 'ar', onTap: () => app.setLang('ar')),
              ]),
              const SizedBox(height: 16),
              Text('${'glass'.tr}  (${(app.glass * 100).round()}%)', style: const TextStyle(fontWeight: FontWeight.w800)),
              Slider(value: app.glass, min: 0.04, max: 0.30, activeColor: C.cyan, onChanged: (v) {
                app.setGlass(v);
                setState(() {});
              }),
              SwitchListTile(
                contentPadding: EdgeInsets.zero,
                value: app.notifications,
                onChanged: app.setNotifications,
                title: Text('notif'.tr),
                subtitle: Text('notif_sub'.tr, style: TextStyle(color: C.text2, fontSize: 12)),
                activeColor: C.cyan,
              ),
              const SizedBox(height: 4),
              Text('appearance'.tr, style: const TextStyle(fontWeight: FontWeight.w800)),
              const SizedBox(height: 10),
              Wrap(spacing: 8, children: [
                ChipX(label: '🌙 ${'theme_dark'.tr}', selected: app.themeMode == 'dark', onTap: () => app.setTheme('dark')),
                ChipX(label: '☀ ${'theme_light'.tr}', selected: app.themeMode == 'light', onTap: () => app.setTheme('light')),
              ]),
            ]),
          ),
          SectionTitle('ai_settings'.tr),
          Glass(
            child: Column(children: [
              SwitchListTile(
                contentPadding: EdgeInsets.zero,
                value: app.artMemory,
                onChanged: app.setArtMemory,
                title: Text('art_memory_on'.tr),
                subtitle: Text('art_memory_on_sub'.tr, style: TextStyle(color: C.text2, fontSize: 12)),
                activeColor: C.cyan,
              ),
              _nav(Icons.psychology_rounded, 'art_memory_view'.tr, _viewMemory),
              _nav(Icons.auto_awesome_rounded, 'nav_ai'.tr, () => widget.onGo?.call(2)),
              _nav(Icons.manage_accounts_rounded, 'nav_accounts'.tr, () => widget.onGo?.call(1)),
              _nav(Icons.replay_circle_filled_rounded, 'art_replay'.tr, () => app.replayIntro()),
              _nav(Icons.description_rounded, 'terms_title'.tr, () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => const TermsPage()))),
              _nav(Icons.delete_sweep_rounded, 'art_memory_clear'.tr, _clearArt),
            ]),
          ),
          SectionTitle('send_settings'.tr),
          Glass(
            child: s.isEmpty
                ? Center(child: CircularProgressIndicator(color: C.cyan))
                : Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Text('profile'.tr, style: const TextStyle(fontWeight: FontWeight.w800)),
                    const SizedBox(height: 8),
                    Wrap(spacing: 8, children: [
                      for (final e in profiles.entries)
                        ChipX(label: 'p${e.key}'.tr, selected: s['profile'] == e.key, onTap: () => _set('profile', e.key)),
                    ]),
                    const SizedBox(height: 14),
                    Text('order'.tr, style: const TextStyle(fontWeight: FontWeight.w800)),
                    const SizedBox(height: 8),
                    Wrap(spacing: 8, children: [
                      ChipX(label: 'order_new'.tr, selected: s['order'] == 'new', onTap: () => _set('order', 'new')),
                      ChipX(label: 'order_old'.tr, selected: s['order'] == 'old', onTap: () => _set('order', 'old')),
                    ]),
                    const SizedBox(height: 8),
                    _num('only_days', 'only_days'.tr),
                    _num('max_per_run', 'max_run'.tr),
                    _num('fail_streak', 'fail_streak'.tr),
                    SwitchListTile(
                      contentPadding: EdgeInsets.zero,
                      value: s['auto_slow'] == true,
                      onChanged: (v) => _set('auto_slow', v),
                      title: Text('auto_slow'.tr, style: const TextStyle(fontSize: 13.5)),
                      activeColor: C.cyan,
                    ),
                    Text('phone_fmt'.tr, style: const TextStyle(fontWeight: FontWeight.w800)),
                    const SizedBox(height: 8),
                    Wrap(spacing: 8, children: [
                      ChipX(label: '09...', selected: s['phone_fmt'] == '09', onTap: () => _set('phone_fmt', '09')),
                      ChipX(label: '+98...', selected: s['phone_fmt'] == '+98', onTap: () => _set('phone_fmt', '+98')),
                    ]),
                  ]),
          ),
          SectionTitle('data'.tr),
          Glass(
            child: Column(children: [
              _nav(Icons.insights_rounded, 'reports'.tr, () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => const ReportsPage()))),
              _nav(Icons.block_rounded, 'exclude'.tr, () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => const ExcludePage()))),
              _nav(Icons.backup_rounded, 'backup'.tr, _backup),
              _nav(Icons.settings_backup_restore_rounded, 'restore'.tr, _restore),
              Padding(padding: EdgeInsets.fromLTRB(4, 4, 4, 0), child: Text('backup_note'.tr, style: TextStyle(color: C.text2, fontSize: 11.5))),
            ]),
          ),
          SectionTitle('diag'.tr),
          Glass(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              GlassButton(label: 'run_diag'.tr, icon: Icons.network_check_rounded, onPressed: diagBusy ? null : _runDiag),
              if (diagBusy) Padding(padding: EdgeInsets.only(top: 12), child: LinearProgressIndicator(color: C.cyan)),
              if (diag != null) ...[
                const SizedBox(height: 12),
                Directionality(
                  textDirection: TextDirection.ltr,
                  child: Text(diag!.entries.map((e) => '${e.key}: ${e.value}').join('\n'), style: TextStyle(fontSize: 12, color: C.text2, height: 1.6)),
                ),
              ],
            ]),
          ),
          const SizedBox(height: 10),
          Center(child: Text('support_hint'.tr, style: TextStyle(color: C.text2, fontSize: 12))),
          const SizedBox(height: 8),
          const Center(child: SupportButton()),
          SectionTitle('privacy'.tr),
          Glass(child: Text('privacy_text'.tr, style: TextStyle(color: C.text2, height: 1.6, fontSize: 13))),
          SectionTitle('about'.tr),
          Glass(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Row(children: [
                ClipRRect(borderRadius: BorderRadius.circular(14), child: Image.asset('assets/icon/logo.png', width: 52, height: 52)),
                const SizedBox(width: 12),
                const Expanded(child: Text('xArt Shad', style: TextStyle(fontSize: 19, fontWeight: FontWeight.w900))),
                Pill('5.0.0 (500)', color: C.cyan),
              ]),
              const SizedBox(height: 12),
              Text('about_text'.tr, style: TextStyle(color: C.text2, height: 1.6, fontSize: 13)),
              const SizedBox(height: 10),
              Text('${'update_info'.tr}: ${'update_text'.tr}', style: TextStyle(color: C.text2, height: 1.6, fontSize: 12.5)),
              const SizedBox(height: 12),
              const SupportButton(),
            ]),
          ),
        ],
      ),
    );
  }

  Widget _nav(IconData i, String t, VoidCallback f) => ListTile(
        contentPadding: EdgeInsets.zero,
        leading: Icon(i, color: C.cyan),
        title: Text(t),
        trailing: Icon(L10n.rtl ? Icons.chevron_left_rounded : Icons.chevron_right_rounded, color: C.text2),
        onTap: f,
      );
}

class ExcludePage extends StatefulWidget {
  const ExcludePage({super.key});
  @override
  State<ExcludePage> createState() => _ExcludePageState();
}

class _ExcludePageState extends State<ExcludePage> {
  final _c = TextEditingController();
  List<String> items = [];

  @override
  void initState() {
    super.initState();
    _op('list');
  }

  Future<void> _op(String op, [String v = '']) async {
    try {
      final d = await Bridge.map('exclude', {'op': op, 'value': v});
      items = (d['items'] as List).map((e) => e.toString()).toList();
    } on BridgeError catch (e) {
      if (mounted) showMsg(context, e.message, error: true);
    }
    if (mounted) setState(() {});
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: Stack(children: [
        const Positioned.fill(child: AuroraBackground()),
        SafeArea(
          child: ListView(padding: const EdgeInsets.all(18), children: [
            Row(children: [
              IconButton(onPressed: () => Navigator.pop(context), icon: const Icon(Icons.arrow_back_rounded)),
              Expanded(child: Text('exclude'.tr, style: const TextStyle(fontSize: 22, fontWeight: FontWeight.w900))),
            ]),
            const SizedBox(height: 10),
            Glass(
              child: Column(children: [
                TextField(controller: _c, textDirection: TextDirection.ltr, decoration: InputDecoration(hintText: 'exclude_help'.tr)),
                const SizedBox(height: 12),
                Row(children: [
                  Expanded(child: GradientButton(label: 'add'.tr, icon: Icons.add_rounded, onPressed: () {
                    final v = _c.text.trim();
                    if (v.isEmpty) return;
                    _c.clear();
                    _op('add', v);
                  })),
                  const SizedBox(width: 10),
                  GlassButton(label: 'clear_all'.tr, icon: Icons.delete_sweep_rounded, color: C.err, onPressed: items.isEmpty ? null : () async {
                    if (await confirmDialog(context, 'clear_all'.tr, '${items.length}', color: C.err)) _op('clear');
                  }),
                ]),
              ]),
            ),
            const SizedBox(height: 12),
            for (final x in items) Padding(padding: const EdgeInsets.only(bottom: 6), child: GlassLite(child: Directionality(textDirection: TextDirection.ltr, child: Text(x)))),
          ]),
        ),
      ]),
    );
  }
}
