import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:shared_preferences/shared_preferences.dart';
import '../ai/art_client.dart';
import '../ai/ai_chat_page.dart';
import '../core/i18n.dart';
import '../core/state.dart';
import '../core/bridge.dart';
import '../design_system/ds.dart';
import '../localization/art_strings.dart';
import '../onboarding/art_onboarding.dart';
import '../pages/accounts.dart';
import '../pages/settings.dart' as legacy;
import '../widgets/common.dart';

/// Rebuilt Settings: only Light/Dark, three languages (default English),
/// and every entry is connected to a real action — nothing decorative.
class ArtSettingsPage extends StatefulWidget {
  final VoidCallback? onOpenAi;
  const ArtSettingsPage({super.key, this.onOpenAi});
  @override
  State<ArtSettingsPage> createState() => _ArtSettingsPageState();
}

class _ArtSettingsPageState extends State<ArtSettingsPage> {
  bool _online = false;

  @override
  void initState() {
    super.initState();
    app.addListener(_sync);
    SharedPreferences.getInstance().then((p) {
      if (mounted) setState(() => _online = p.getBool('ai_online_provider') ?? false);
    });
  }

  void _sync() {
    if (mounted) setState(() {});
  }

  @override
  void dispose() {
    app.removeListener(_sync);
    super.dispose();
  }

  bool get _isLight => app.themeId == 'ios_light';

  Future<void> _setMode(bool light) async {
    HapticFeedback.selectionClick();
    await app.setTheme(light ? 'ios_light' : 'obsidian');
    setState(() {});
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: DS.bg,
      body: SafeArea(
        bottom: false,
        child: ListView(
          padding: const EdgeInsets.fromLTRB(16, 8, 16, 110),
          children: [
            const SizedBox(height: 8),
            Row(children: [
              Text(A.t('settings'), style: DS.h1),
              const Spacer(),
              const ArtPill('v5.0.2', icon: Icons.verified_outlined),
            ]),
            const SizedBox(height: 6),
            Text(A.t('art_sub'), style: DS.caption),

            // ---------------- appearance (Light / Dark only)
            ArtSection(title: A.t('appearance'), children: [
              GlassCard(
                padding: const EdgeInsets.all(14),
                child: Row(children: [
                  Expanded(child: _modeCard(true, Icons.light_mode_outlined, A.t('light'))),
                  const SizedBox(width: 10),
                  Expanded(child: _modeCard(false, Icons.dark_mode_outlined, A.t('dark'))),
                ]),
              ),
            ]),

            // ---------------- language
            ArtSection(title: A.t('language'), children: [
              GlassCard(
                padding: const EdgeInsets.all(14),
                child: Row(children: [
                  _langChip('en', 'English', 'EN'),
                  const SizedBox(width: 8),
                  _langChip('fa', 'فارسی', 'FA'),
                  const SizedBox(width: 8),
                  _langChip('ar', 'العربية', 'AR'),
                ]),
              ),
            ]),

            // ---------------- accounts & campaigns
            ArtSection(title: A.t('account_mgmt'), children: [
              GlassCard(
                padding: EdgeInsets.zero,
                child: Column(children: [
                  ArtRow(
                    icon: Icons.manage_accounts_outlined,
                    title: A.t('account_mgmt'),
                    subtitle: '${app.accounts.length} ${A.t('accounts')}',
                    onTap: () => Navigator.of(context).push(
                      MaterialPageRoute(builder: (_) => const AccountsPage()),
                    ),
                  ),
                  const ArtDivider(),
                  ArtRow(
                    icon: Icons.shield_outlined,
                    title: A.t('limit_status'),
                    subtitle: A.t('known_limits'),
                    onTap: () => Navigator.of(context).push(
                      MaterialPageRoute(builder: (_) => const LimitsPage()),
                    ),
                  ),
                  const ArtDivider(),
                  ArtRow(
                    icon: Icons.tune_rounded,
                    title: A.t('campaign_settings'),
                    subtitle: L10n.lang == 'fa'
                        ? 'سرعت، سقف هر دور، ترتیب ارسال'
                        : L10n.lang == 'ar'
                            ? 'السرعة، الحد لكل دورة، ترتيب الإرسال'
                            : 'Speed, per-run cap, send order',
                    onTap: () => Navigator.of(context).push(
                      MaterialPageRoute(builder: (_) => const legacy.SettingsPage()),
                    ),
                  ),
                ]),
              ),
            ]),

            // ---------------- AI
            ArtSection(title: A.t('ai_settings'), children: [
              GlassCard(
                padding: EdgeInsets.zero,
                child: Column(children: [
                  ArtRow(
                    icon: Icons.psychology_alt_outlined,
                    title: A.t('ai_memory'),
                    subtitle: A.t('memory'),
                    onTap: () => Navigator.of(context).push(
                      MaterialPageRoute(builder: (_) => const ArtMemoryPage()),
                    ),
                  ),
                  const ArtDivider(),
                  ArtRow(
                    icon: Icons.forum_outlined,
                    title: A.t('ai'),
                    subtitle: A.t('art_sub'),
                    trailing: const Icon(Icons.arrow_forward_ios_rounded, size: 13),
                    onTap: () {
                      if (widget.onOpenAi != null) {
                        widget.onOpenAi!();
                      } else {
                        Navigator.of(context).push(
                          MaterialPageRoute(builder: (_) => const ArtChatPage()),
                        );
                      }
                    },
                  ),
                  const ArtDivider(),
                  ArtRow(
                    icon: Icons.memory_rounded,
                    title: A.t('model_manage'),
                    subtitle: A.t('model_llm'),
                    onTap: () => Navigator.of(context).push(
                      MaterialPageRoute(builder: (_) => const AIModelPage()),
                    ),
                  ),
                  const ArtDivider(),
                  ArtRow(
                    icon: Icons.cloud_off_outlined,
                    title: A.t('ai_online'),
                    subtitle: A.t('ai_online_note'),
                    trailing: Switch.adaptive(
                      value: _online,
                      activeTrackColor: DS.accent,
                      onChanged: (v) async {
                        final p = await SharedPreferences.getInstance();
                        await p.setBool('ai_online_provider', v);
                        setState(() => _online = v);
                        await ArtClient.auditAdd('ai_online_toggled', v ? 'on' : 'off');
                      },
                    ),
                  ),
                  const ArtDivider(),
                  ArtRow(
                    icon: Icons.lock_outline_rounded,
                    title: '${A.t('requires_confirm')} · ${A.t('confirm')}',
                    subtitle: A.t('ai_confirm_note'),
                    trailing: const ArtPill('ALWAYS ON', icon: Icons.check_rounded),
                  ),
                ]),
              ),
            ]),

            // ---------------- general
            ArtSection(title: A.t('privacy_security'), children: [
              GlassCard(
                padding: EdgeInsets.zero,
                child: Column(children: [
                  ArtRow(
                    icon: Icons.notifications_none_rounded,
                    title: A.t('notifications'),
                    subtitle: L10n.lang == 'fa'
                        ? 'اطلاع پایان ارسال و تکمیل عملیات'
                        : L10n.lang == 'ar'
                            ? 'إشعار نهاية الإرسال وإكمال العمليات'
                            : 'Send completion and operation notices',
                    trailing: Switch.adaptive(
                      value: app.notifications,
                      activeTrackColor: DS.accent,
                      onChanged: (v) => app.setNotifications(v),
                    ),
                  ),
                  const ArtDivider(),
                  ArtRow(
                    icon: Icons.receipt_long_outlined,
                    title: A.t('audit_log'),
                    subtitle: A.t('privacy_security'),
                    onTap: () => Navigator.of(context).push(
                      MaterialPageRoute(builder: (_) => const AuditPage()),
                    ),
                  ),
                  const ArtDivider(),
                  ArtRow(
                    icon: Icons.folder_delete_outlined,
                    title: A.t('clear_data'),
                    subtitle: A.t('clear_data_body'),
                    onTap: _clearLocalData,
                  ),
                ]),
              ),
            ]),

            ArtSection(title: A.t('about'), children: [
              GlassCard(
                padding: EdgeInsets.zero,
                child: Column(children: [
                  ArtRow(
                    icon: Icons.replay_rounded,
                    title: A.t('replay_intro'),
                    subtitle: A.t('art'),
                    onTap: () => Navigator.of(context).push(MaterialPageRoute(
                      builder: (_) => ArtOnboardingReplay(onDone: () => Navigator.of(context).pop()),
                    )),
                  ),
                  const ArtDivider(),
                  ArtRow(
                    icon: Icons.description_outlined,
                    title: A.t('terms'),
                    subtitle: 'v$kTermsVersion',
                    onTap: () => showArtSheet<void>(
                      context: context,
                      builder: (_) => GlassCard(
                        child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
                          Text(A.t('terms'), style: DS.h2),
                          const SizedBox(height: 10),
                          ConstrainedBox(
                            constraints: BoxConstraints(maxHeight: MediaQuery.of(context).size.height * 0.55),
                            child: SingleChildScrollView(child: Text(termsBody(app.lang), style: DS.caption)),
                          ),
                          const SizedBox(height: 12),
                          ArtButton(label: A.t('close'), ghost: true, onTap: () => Navigator.of(context).pop()),
                        ]),
                      ),
                    ),
                  ),
                  const ArtDivider(),
                  ArtRow(
                    icon: Icons.support_agent_rounded,
                    title: A.t('support'),
                    subtitle: '@idofss',
                    onTap: openSupport,
                  ),
                  const ArtDivider(),
                  ArtRow(
                    icon: Icons.info_outline_rounded,
                    title: A.t('about'),
                    subtitle: 'X.Art Shad 5.0.2+502 · offline AI core',
                    onTap: () => showArtSheet<void>(
                      context: context,
                      builder: (_) => GlassCard(
                        child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
                          Row(children: [
                            const ArtAvatar(size: 34, speaking: true),
                            const SizedBox(width: 10),
                            Expanded(child: Text('X.Art Shad', style: DS.h2)),
                          ]),
                          const SizedBox(height: 12),
                          Text(
                            L10n.lang == 'fa'
                                ? 'نسخه ۵.۰.۲ (بیلد ۵۰۲). هوش مصنوعی Art به‌صورت محلی اجرا می‌شود؛ هیچ داده‌ای به سرور هوش مصنوعی فرستاده نمی‌شود. کلاینت غیررسمی شاد.'
                                : L10n.lang == 'ar'
                                    ? 'الإصدار 5.0.2 (بناء 502). يعمل Art محلياً؛ لا تُرسل بيانات إلى خادم ذكاء اصطناعي. عميل غير رسمي لشاد.'
                                    : 'Version 5.0.2 (build 502). Art runs locally; no data is sent to any AI server. Unofficial Shad client.',
                            style: DS.caption,
                          ),
                          const SizedBox(height: 12),
                          ArtButton(label: A.t('close'), ghost: true, onTap: () => Navigator.of(context).pop()),
                        ]),
                      ),
                    ),
                  ),
                ]),
              ),
            ]),
            const SizedBox(height: 22),
            Center(child: Text('X.Art Shad · ${A.t('version')} 5.0.2+502', style: DS.micro)),
          ],
        ),
      ),
    );
  }

  Widget _modeCard(bool light, IconData icon, String label) {
    final on = _isLight == light;
    return GestureDetector(
      onTap: () => _setMode(light),
      child: AnimatedContainer(
        duration: const Duration(milliseconds: 220),
        height: 78,
        decoration: BoxDecoration(
          color: light ? const Color(0xFFF4F5F9) : const Color(0xFF0B0B0F),
          borderRadius: BorderRadius.circular(DS.rMd),
          border: Border.all(
            color: on ? DS.accent : (DS.light ? const Color(0x22000000) : const Color(0x22FFFFFF)),
            width: on ? 1.6 : 0.8,
          ),
        ),
        child: Column(mainAxisAlignment: MainAxisAlignment.center, children: [
          Icon(icon, size: 20, color: light ? const Color(0xFF1B1B22) : const Color(0xFFEDEDF2)),
          const SizedBox(height: 6),
          Text(
            label,
            style: TextStyle(
              fontSize: 12.5,
              fontWeight: FontWeight.w700,
              color: light ? const Color(0xFF1B1B22) : const Color(0xFFEDEDF2),
            ),
          ),
          if (on)
            Padding(
              padding: const EdgeInsets.only(top: 3),
              child: Icon(Icons.check_circle_rounded, size: 12, color: DS.accent),
            ),
        ]),
      ),
    );
  }

  Widget _langChip(String code, String label, String short) {
    final on = app.lang == code;
    return Expanded(
      child: GestureDetector(
        onTap: () async {
          HapticFeedback.selectionClick();
          await app.setLang(code);
          await ArtClient.auditAdd('language_changed', code);
        },
        child: AnimatedContainer(
          duration: const Duration(milliseconds: 200),
          height: 46,
          decoration: BoxDecoration(
            color: on ? DS.fg : Colors.transparent,
            borderRadius: BorderRadius.circular(14),
            border: Border.all(color: on ? DS.fg : DS.line),
          ),
          child: Center(
            child: Row(mainAxisSize: MainAxisSize.min, children: [
              Text(
                label,
                style: TextStyle(
                  fontSize: 12.5,
                  fontWeight: FontWeight.w700,
                  color: on ? (DS.light ? Colors.white : Colors.black) : DS.fg2,
                ),
              ),
              if (on) ...[
                const SizedBox(width: 5),
                Text(short,
                    style: TextStyle(
                        fontSize: 9, fontWeight: FontWeight.w800, color: DS.light ? Colors.white70 : Colors.black54)),
              ],
            ]),
          ),
        ),
      ),
    );
  }

  Future<void> _clearLocalData() async {
    final ok = await confirmDialog(
      context,
      A.t('clear_data'),
      A.t('clear_data_body'),
      yes: A.t('delete'),
      no: A.t('cancel'),
    );
    if (!ok) return;
    try {
      await ArtClient.clearMemory();
      await ArtClient.auditAdd('local_data_cleared', 'memory');
      final p = await SharedPreferences.getInstance();
      await p.remove('art_chat_history');
      if (!mounted) return;
      showMsg(context, A.t('clear_data_done'));
    } catch (e) {
      if (!mounted) return;
      showMsg(context, '${A.t('error_generic')}: $e', error: true);
    }
  }
}

/// Official limit state per account — real data from `limits_status`.
class LimitsPage extends StatefulWidget {
  const LimitsPage({super.key});
  @override
  State<LimitsPage> createState() => _LimitsPageState();
}

class _LimitsPageState extends State<LimitsPage> {
  List<Map<String, dynamic>> _rows = [];
  bool _loading = true;
  String _err = '';

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final r = await ArtClient.limits(lang: app.lang);
      if (!mounted) return;
      setState(() {
        _rows = r;
        _loading = false;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _err = e.toString();
        _loading = false;
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: DS.bg,
      appBar: AppBar(
        backgroundColor: DS.bg,
        elevation: 0,
        title: Text(A.t('limit_status'), style: DS.h2),
        actions: [
          IconButton(icon: const Icon(Icons.refresh_rounded), onPressed: _load),
        ],
      ),
      body: _loading
          ? const Center(child: CircularProgressIndicator())
          : ListView(
              padding: const EdgeInsets.fromLTRB(16, 8, 16, 40),
              children: [
                if (_err.isNotEmpty)
                  GlassCard(child: Text('${A.t('error_generic')}: $_err', style: TextStyle(color: DS.err))),
                if (_rows.isEmpty)
                  GlassCard(child: ArtEmpty(icon: Icons.shield_outlined, text: A.t('no_limits'))),
                for (final r in _rows)
                  Padding(
                    padding: const EdgeInsets.only(bottom: 10),
                    child: GlassCard(
                      padding: const EdgeInsets.all(14),
                      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                        Row(children: [
                          Text((r['account'] ?? '').toString(), style: DS.h2),
                          const SizedBox(width: 8),
                          ArtPill(
                            r['blocked'] == true ? 'BLOCKED' : 'OK',
                            color: r['blocked'] == true ? DS.err : DS.ok,
                          ),
                          const Spacer(),
                          if (r['blocked'] == true)
                            GestureDetector(
                              onTap: () async {
                                await ArtClient.clearLimit((r['account'] ?? '').toString());
                                await _load();
                              },
                              child: Text(A.t('limit_clear'),
                                  style: TextStyle(fontSize: 11.5, color: DS.fg2, fontWeight: FontWeight.w700)),
                            ),
                        ]),
                        const SizedBox(height: 6),
                        Text(
                          r['blocked'] == true
                              ? ((r['explanation'] ?? 'UNKNOWN').toString())
                              : A.t('no_limits'),
                          style: DS.caption,
                        ),
                        if (r['blocked'] == true)
                          Padding(
                            padding: const EdgeInsets.only(top: 6),
                            child: Text(
                              r['known'] == true
                                  ? 'wait: ${r['wait_remaining_s']}s'
                                  : 'wait: UNKNOWN',
                              style: TextStyle(fontSize: 11, color: DS.fg3, fontWeight: FontWeight.w700),
                            ),
                          ),
                      ]),
                    ),
                  ),
              ],
            ),
    );
  }
}

/// Audit log of important operations (no secrets are ever recorded).
class AuditPage extends StatefulWidget {
  const AuditPage({super.key});
  @override
  State<AuditPage> createState() => _AuditPageState();
}

class _AuditPageState extends State<AuditPage> {
  List<Map<String, dynamic>> _rows = [];
  bool _loading = true;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final r = await ArtClient.audit(limit: 150);
      if (!mounted) return;
      setState(() {
        _rows = r;
        _loading = false;
      });
    } catch (_) {
      if (!mounted) return;
      setState(() => _loading = false);
    }
  }

  String _fmt(int ts) {
    if (ts <= 0) return '—';
    final d = DateTime.fromMillisecondsSinceEpoch(ts * 1000);
    String two(int n) => n.toString().padLeft(2, '0');
    return '${d.year}-${two(d.month)}-${two(d.day)} ${two(d.hour)}:${two(d.minute)}';
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: DS.bg,
      appBar: AppBar(
        backgroundColor: DS.bg,
        elevation: 0,
        title: Text(A.t('audit_log'), style: DS.h2),
        actions: [IconButton(icon: const Icon(Icons.refresh_rounded), onPressed: _load)],
      ),
      body: _loading
          ? const Center(child: CircularProgressIndicator())
          : _rows.isEmpty
              ? Center(child: ArtEmpty(icon: Icons.receipt_long_outlined, text: A.t('no_audit')))
              : ListView.separated(
                  padding: const EdgeInsets.fromLTRB(16, 8, 16, 40),
                  itemCount: _rows.length,
                  separatorBuilder: (_, __) => const SizedBox(height: 8),
                  itemBuilder: (_, i) {
                    final r = _rows[i];
                    return GlassCard(
                      padding: const EdgeInsets.all(12),
                      radius: DS.rMd,
                      child: Row(children: [
                        Expanded(
                          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                            Text((r['action'] ?? '').toString(),
                                style: TextStyle(fontSize: 13, fontWeight: FontWeight.w700, color: DS.fg)),
                            if ((r['detail'] ?? '').toString().isNotEmpty)
                              Text((r['detail'] ?? '').toString(), style: DS.caption),
                          ]),
                        ),
                        Column(crossAxisAlignment: CrossAxisAlignment.end, children: [
                          Text(_fmt((r['created_at'] as num?)?.toInt() ?? 0),
                              style: TextStyle(fontSize: 10.5, color: DS.fg3)),
                          if ((r['account'] ?? '').toString().isNotEmpty)
                            ArtPill((r['account'] ?? '').toString()),
                        ]),
                      ]),
                    );
                  },
                ),
    );
  }
}


/// AI Model Management — reports the real engine and the real disk state.
/// It never pretends a local LLM is installed when it is not.
class AIModelPage extends StatefulWidget {
  const AIModelPage({super.key});
  @override
  State<AIModelPage> createState() => _AIModelPageState();
}

class _AIModelPageState extends State<AIModelPage> {
  Map<String, dynamic> _status = {};
  bool _loading = true;
  String _err = '';

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final d = await Bridge.map('ai_model_status');
      if (!mounted) return;
      setState(() {
        _status = d;
        _loading = false;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _err = e.toString();
        _loading = false;
      });
    }
  }

  String _gb(int bytes) {
    if (bytes <= 0) return '0 MB';
    final gb = bytes / (1024 * 1024 * 1024);
    if (gb >= 1) return '${gb.toStringAsFixed(2)} GB';
    return '${(bytes / (1024 * 1024)).toStringAsFixed(0)} MB';
  }

  @override
  Widget build(BuildContext context) {
    final models = ((_status['models'] as List?) ?? const []).map((e) => (e as Map).cast<String, dynamic>()).toList();
    final present = _status['llm_present'] == true;
    final active = _status['llm_active'] == true;
    return Scaffold(
      backgroundColor: DS.bg,
      appBar: AppBar(
        backgroundColor: DS.bg,
        elevation: 0,
        title: Text(A.t('model_manage'), style: DS.h2),
        actions: [IconButton(icon: const Icon(Icons.refresh_rounded), onPressed: _load)],
      ),
      body: _loading
          ? const Center(child: CircularProgressIndicator())
          : ListView(
              padding: const EdgeInsets.fromLTRB(16, 8, 16, 40),
              children: [
                if (_err.isNotEmpty)
                  GlassCard(child: Text('${A.t('error_generic')}: $_err', style: TextStyle(color: DS.err))),
                GlassCard(
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Row(children: [
                      const ArtAvatar(size: 34, speaking: true),
                      const SizedBox(width: 10),
                      Expanded(child: Text(A.t('model_active'), style: DS.h2)),
                      ArtPill(
                        (_status['engine'] ?? 'nlu_core').toString(),
                        color: DS.ok,
                        icon: Icons.bolt_rounded,
                      ),
                    ]),
                    const SizedBox(height: 10),
                    _line(A.t('model_runtime'), (_status['runtime'] ?? '—').toString()),
                    _line(A.t('model_llm'), present ? (active ? A.t('model_loaded') : A.t('model_absent')) : A.t('model_none'),
                        danger: !present),
                    _line(A.t('model_size'), _gb((_status['used_bytes'] as num?)?.toInt() ?? 0)),
                    _line(
                      A.t('model_storage'),
                      '${_gb((_status['free_bytes'] as num?)?.toInt() ?? 0)} free / ${_gb((_status['total_bytes'] as num?)?.toInt() ?? 0)}',
                    ),
                  ]),
                ),
                const SizedBox(height: 12),
                if (models.isNotEmpty)
                  GlassCard(
                    padding: EdgeInsets.zero,
                    child: Column(children: [
                      for (var i = 0; i < models.length; i++) ...[
                        ArtRow(
                          icon: Icons.insert_drive_file_outlined,
                          title: (models[i]['file'] ?? '').toString(),
                          subtitle: _gb((models[i]['bytes'] as num?)?.toInt() ?? 0),
                        ),
                        if (i != models.length - 1) const ArtDivider(),
                      ],
                    ]),
                  ),
                const SizedBox(height: 12),
                GlassCard(
                  child: Text((_status['llm_note'] ?? A.t('model_note')).toString(), style: DS.caption),
                ),
                const SizedBox(height: 10),
                Text(A.t('model_honest'), style: DS.micro),
              ],
            ),
    );
  }

  Widget _line(String label, String value, {bool danger = false}) => Padding(
        padding: const EdgeInsets.symmetric(vertical: 4),
        child: Row(children: [
          SizedBox(width: 130, child: Text(label, style: DS.caption)),
          Expanded(
            child: Text(
              value,
              style: TextStyle(fontSize: 12.5, fontWeight: FontWeight.w700, color: danger ? DS.warn : DS.fg),
            ),
          ),
        ]),
      );
}
