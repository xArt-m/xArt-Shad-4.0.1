import 'package:flutter/material.dart';
import '../core/bridge.dart';
import '../core/i18n.dart';
import '../core/state.dart';
import '../core/theme.dart';
import '../widgets/common.dart';
import 'reports.dart';

class SettingsPage extends StatefulWidget {
  const SettingsPage({super.key});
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
      IconButton(onPressed: () => _set(k, v + 1), icon: const Icon(Icons.add_circle_outline, color: C.cyan)),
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
                subtitle: Text('notif_sub'.tr, style: const TextStyle(color: C.text2, fontSize: 12)),
                activeColor: C.cyan,
              ),
              const SizedBox(height: 12),
              const Text('تم ظاهری (۱۰ تم)', style: TextStyle(fontWeight: FontWeight.w800)),
              const SizedBox(height: 8),
              Wrap(spacing: 8, runSpacing: 8, children: [
                for (final t in AppThemes.all)
                  Pressable(
                    onTap: () => app.setTheme(t.id),
                    child: Container(
                      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 7),
                      decoration: BoxDecoration(
                        borderRadius: BorderRadius.circular(14),
                        color: app.themeId == t.id ? t.primary.o(0.26) : Colors.white.o(0.06),
                        border: Border.all(color: app.themeId == t.id ? t.accent : Colors.white.o(0.14), width: app.themeId == t.id ? 1.5 : 1),
                      ),
                      child: Row(mainAxisSize: MainAxisSize.min, children: [
                        Container(width: 12, height: 12, decoration: BoxDecoration(shape: BoxShape.circle, gradient: LinearGradient(colors: [t.primary, t.accent]))),
                        const SizedBox(width: 6),
                        Text(app.lang == 'en' ? t.nameEn : t.nameFa, style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w600)),
                      ]),
                    ),
                  ),
              ]),
              const SizedBox(height: 14),
              const Text('App Interface (iOS / Android)', style: TextStyle(fontWeight: FontWeight.w800)),
              const SizedBox(height: 10),
              Row(children: [
                Expanded(
                  child: Pressable(
                    onTap: () => app.setShell(ShellStyle.prism),
                    child: AnimatedContainer(
                      duration: const Duration(milliseconds: 240),
                      padding: const EdgeInsets.all(12),
                      decoration: BoxDecoration(
                        borderRadius: BorderRadius.circular(18),
                        color: app.shellId != 'classic' ? Colors.white.o(0.12) : Colors.white.o(0.04),
                        border: Border.all(
                          color: app.shellId != 'classic' ? Colors.white : Colors.white.o(0.12),
                          width: app.shellId != 'classic' ? 1.5 : 1,
                        ),
                      ),
                      child: Column(children: [
                        Container(
                          height: 62,
                          decoration: BoxDecoration(
                            color: Colors.black,
                            borderRadius: BorderRadius.circular(12),
                            border: Border.all(color: Colors.white.o(0.18)),
                          ),
                          child: const Center(child: Icon(Icons.phone_iphone_rounded, color: Colors.white, size: 28)),
                        ),
                        const SizedBox(height: 8),
                        const Text('iOS Liquid Glass', style: TextStyle(fontWeight: FontWeight.w800, fontSize: 12.5)),
                        const SizedBox(height: 2),
                        const Text('OLED Rain • Island', style: TextStyle(color: C.text2, fontSize: 10.5)),
                      ]),
                    ),
                  ),
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: Pressable(
                    onTap: () => app.setShell(ShellStyle.classic),
                    child: AnimatedContainer(
                      duration: const Duration(milliseconds: 240),
                      padding: const EdgeInsets.all(12),
                      decoration: BoxDecoration(
                        borderRadius: BorderRadius.circular(18),
                        color: app.shellId == 'classic' ? C.blue.o(0.20) : Colors.white.o(0.04),
                        border: Border.all(
                          color: app.shellId == 'classic' ? C.cyan : Colors.white.o(0.12),
                          width: app.shellId == 'classic' ? 1.5 : 1,
                        ),
                      ),
                      child: Column(children: [
                        Container(
                          height: 62,
                          decoration: BoxDecoration(
                            gradient: const LinearGradient(colors: [Color(0xFF0A1428), Color(0xFF0F294A)]),
                            borderRadius: BorderRadius.circular(12),
                            border: Border.all(color: C.cyan.o(0.35)),
                          ),
                          child: const Center(child: Icon(Icons.android_rounded, color: C.cyan, size: 28)),
                        ),
                        const SizedBox(height: 8),
                        const Text('Android Classic', style: TextStyle(fontWeight: FontWeight.w800, fontSize: 12.5)),
                        const SizedBox(height: 2),
                        const Text('Aurora • FlClash Dock', style: TextStyle(color: C.text2, fontSize: 10.5)),
                      ]),
                    ),
                  ),
                ),
              ]),
              const SizedBox(height: 8),
              SwitchListTile(
                contentPadding: EdgeInsets.zero,
                value: app.liteMode,
                onChanged: app.setLiteMode,
                title: const Text('حالت سبک (گوشی‌های ضعیف)'),
                subtitle: const Text('کاهش افکت بلور و انیمیشن پس‌زمینه برای اجرای روان و بدون لگ', style: TextStyle(color: C.text2, fontSize: 12)),
                activeColor: C.cyan,
              ),
              ListTile(contentPadding: EdgeInsets.zero, leading: const Icon(Icons.dark_mode_rounded, color: C.purple), title: Text('dark'.tr), trailing: const Icon(Icons.check_circle, color: C.ok)),
            ]),
          ),
          SectionTitle('send_settings'.tr),
          Glass(
            child: s.isEmpty
                ? const Center(child: CircularProgressIndicator(color: C.cyan))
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
              Padding(padding: const EdgeInsets.fromLTRB(4, 4, 4, 0), child: Text('backup_note'.tr, style: const TextStyle(color: C.text2, fontSize: 11.5))),
            ]),
          ),
          SectionTitle('diag'.tr),
          Glass(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              GlassButton(label: 'run_diag'.tr, icon: Icons.network_check_rounded, onPressed: diagBusy ? null : _runDiag),
              if (diagBusy) const Padding(padding: EdgeInsets.only(top: 12), child: LinearProgressIndicator(color: C.cyan)),
              if (diag != null) ...[
                const SizedBox(height: 12),
                Directionality(
                  textDirection: TextDirection.ltr,
                  child: Text(diag!.entries.map((e) => '${e.key}: ${e.value}').join('\n'), style: const TextStyle(fontSize: 12, color: C.text2, height: 1.6)),
                ),
              ],
            ]),
          ),
          const SizedBox(height: 10),
          Center(child: Text('support_hint'.tr, style: const TextStyle(color: C.text2, fontSize: 12))),
          const SizedBox(height: 8),
          const Center(child: SupportButton()),
          SectionTitle('privacy'.tr),
          Glass(child: Text('privacy_text'.tr, style: const TextStyle(color: C.text2, height: 1.6, fontSize: 13))),
          SectionTitle('about'.tr),
          Glass(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Row(children: [
                ClipRRect(borderRadius: BorderRadius.circular(14), child: Image.asset('assets/icon/logo.png', width: 52, height: 52)),
                const SizedBox(width: 12),
                const Expanded(child: Text('xArt Shad', style: TextStyle(fontSize: 19, fontWeight: FontWeight.w900))),
                const Pill('4.1.1 (411)', color: C.cyan),
              ]),
              const SizedBox(height: 12),
              Text('about_text'.tr, style: const TextStyle(color: C.text2, height: 1.6, fontSize: 13)),
              const SizedBox(height: 10),
              Text('${'update_info'.tr}: ${'update_text'.tr}', style: const TextStyle(color: C.text2, height: 1.6, fontSize: 12.5)),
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
