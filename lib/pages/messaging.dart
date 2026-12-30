import 'package:flutter/material.dart';
import '../core/bridge.dart';
import '../core/i18n.dart';
import '../core/state.dart';
import '../core/theme.dart';
import '../widgets/common.dart';
import 'smart_history.dart';

class MessagingPage extends StatefulWidget {
  const MessagingPage({super.key});
  @override
  State<MessagingPage> createState() => _MessagingPageState();
}

class _MessagingPageState extends State<MessagingPage> {
  int tab = 0;
  String targetMode = 'all';
  String sendOrder = 'newest';

  /// The four official audience filters are DB-backed (see ShadDB.audience_filter).
  static const _targetModes = [
    ('all', 'All Contacts'),
    ('main_not_sent', 'Main Not Sent'),
    ('no_pv', 'No PV (no phone)'),
    ('main_sent_no_verify', 'Main Sent • Verify Missing'),
    ('verify_not_sent', 'Verify Not Sent'),
  ];

  static const _orders = [
    ('newest', 'Newest Online'),
    ('oldest', 'Oldest Online'),
    ('no_chat', 'No Interaction First'),
    ('random', 'Random'),
  ];

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: app,
      builder: (context, _) => PageScaffold(
        title: 'nav_msg'.tr,
        children: [
          _mode(0, Icons.campaign_rounded, 'tab_broadcast'.tr, 'send_warn'.tr, C.blue),
          _mode(1, Icons.verified_user_rounded, 'tab_verify'.tr, 'verify_help'.tr, C.cyan),
          _mode(2, Icons.edit_note_rounded, 'tab_texts'.tr, 'msg_title'.tr, C.purple),
          Padding(
            padding: const EdgeInsets.only(bottom: 10),
            child: Glass(
              radius: 18,
              onTap: () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => const SmartHistoryPage())),
              padding: const EdgeInsets.all(12),
              child: const Row(children: [
                Icon(Icons.manage_search_rounded, color: C.cyan, size: 22),
                SizedBox(width: 10),
                Expanded(child: Text('Smart History & Cross-Account Check', style: TextStyle(fontWeight: FontWeight.w700, fontSize: 13.5))),
                Icon(Icons.chevron_right_rounded, color: C.text2),
              ]),
            ),
          ),
          const SizedBox(height: 6),
          if (tab == 0 || tab == 1) ...[
            Glass(
              radius: 20,
              padding: const EdgeInsets.all(14),
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                const Text('Target Audience Filter', style: TextStyle(fontWeight: FontWeight.w800, fontSize: 13.5)),
                const SizedBox(height: 8),
                Wrap(spacing: 7, runSpacing: 7, children: [
                  for (final m in _targetModes)
                    ChipX(label: m.$2, selected: targetMode == m.$1, onTap: () => setState(() => targetMode = m.$1)),
                ]),
                const SizedBox(height: 12),
                const Text('Send Order', style: TextStyle(fontWeight: FontWeight.w800, fontSize: 13.5)),
                const SizedBox(height: 8),
                Wrap(spacing: 7, runSpacing: 7, children: [
                  for (final o in _orders)
                    ChipX(label: o.$2, selected: sendOrder == o.$1, onTap: () => setState(() => sendOrder = o.$1)),
                ]),
              ]),
            ),
            const SizedBox(height: 10),
          ],
          if (app.job != null && app.job?['status'] != 'idle') ...[const JobCard(), const SizedBox(height: 14)],
          if (tab == 0) SendPanel(kind: 'announce', filter: targetMode, order: sendOrder, key: ValueKey('announce-$targetMode-$sendOrder')),
          if (tab == 1) SendPanel(kind: 'verify', filter: targetMode, order: sendOrder, key: ValueKey('verify-$targetMode-$sendOrder')),
          if (tab == 2) const TextsPanel(),
        ],
      ),
    );
  }
}

extension _ModeCards on _MessagingPageState {
  Widget _mode(int i, IconData ic, String title, String sub, Color c) => Padding(
        padding: const EdgeInsets.only(bottom: 10),
        child: Glass(
          tint: tab == i ? c : null,
          onTap: () => setState(() => tab = i),
          padding: const EdgeInsets.all(12),
          child: Row(children: [
            Container(
              width: 50,
              height: 50,
              decoration: BoxDecoration(borderRadius: BorderRadius.circular(16), gradient: LinearGradient(colors: [c, c.o(0.5)])),
              child: Icon(ic, color: Colors.white, size: 26),
            ),
            const SizedBox(width: 12),
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(title, style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 15.5)),
                const SizedBox(height: 2),
                Text(sub, style: const TextStyle(color: C.text2, fontSize: 12), maxLines: 1, overflow: TextOverflow.ellipsis),
              ]),
            ),
            Icon(tab == i ? Icons.keyboard_arrow_down_rounded : (L10n.rtl ? Icons.chevron_left_rounded : Icons.chevron_right_rounded), color: C.text2),
          ]),
        ),
      );
}

Widget chatBubble(String text) => Align(
      alignment: AlignmentDirectional.centerEnd,
      child: Container(
        constraints: const BoxConstraints(maxWidth: 300),
        padding: const EdgeInsets.fromLTRB(14, 10, 14, 8),
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(18),
          gradient: const LinearGradient(colors: [Color(0xFF0E2A5C), Color(0xFF123D86)]),
          border: Border.all(color: C.blue.o(0.35)),
        ),
        child: Column(crossAxisAlignment: CrossAxisAlignment.end, mainAxisSize: MainAxisSize.min, children: [
          Text(text, style: const TextStyle(height: 1.55)),
          const SizedBox(height: 4),
          const Icon(Icons.done_all_rounded, size: 15, color: C.cyan),
        ]),
      ),
    );

class JobCard extends StatelessWidget {
  const JobCard({super.key});
  @override
  Widget build(BuildContext context) {
    final j = app.job!;
    final st = (j['status'] ?? '').toString();
    final total = (j['total'] ?? 0) as int;
    final done = (j['processed'] ?? 0) as int;
    final running = st == 'running' || st == 'stopping';
    final color = running ? C.cyan : (st == 'finished' ? C.ok : C.warn);
    final label = st == 'running' ? 'sending'.tr : st == 'stopping' ? 'stopping'.tr : st == 'finished' ? 'finished'.tr : 'stopped'.tr;
    final log = ((j['log'] ?? []) as List).map((e) => e.toString()).toList();
    return Glass(
      tint: color,
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(children: [
          Pill(label, color: color, icon: running ? Icons.sync_rounded : Icons.flag_rounded),
          const Spacer(),
          Text('${j['acc'] ?? ''} (${j['acc_index']}/${j['acc_count']})', style: const TextStyle(color: C.text2, fontSize: 12)),
        ]),
        const SizedBox(height: 12),
        ClipRRect(
          borderRadius: BorderRadius.circular(8),
          child: LinearProgressIndicator(value: total == 0 ? 0 : done / total, minHeight: 9, color: color, backgroundColor: Colors.white12),
        ),
        const SizedBox(height: 10),
        Text('$done / $total   •   ${'sent_ok'.tr}: ${j['ok']}   •   ${'sent_fail'.tr}: ${j['fail']}   •   ${'left'.tr}: ${j['left']}', style: const TextStyle(fontSize: 12.5)),
        if (running && (j['eta_min'] ?? 0) > 0) Text('eta'.trf([j['eta_min']]), style: const TextStyle(color: C.text2, fontSize: 12)),
        if ((j['reason'] ?? '').toString().isNotEmpty) ...[
          const SizedBox(height: 8),
          Text('${'reason'.tr}: ${j['reason']}', style: const TextStyle(color: C.warn, fontSize: 12.5)),
        ],
        if (!running && st != 'finished') ...[
          Padding(padding: const EdgeInsets.only(top: 6), child: Text('resume_hint'.tr, style: const TextStyle(color: C.text2, fontSize: 12))),
          const SizedBox(height: 8),
          const SupportButton(),
        ],
        if (log.isNotEmpty) ...[
          const SizedBox(height: 10),
          Directionality(textDirection: TextDirection.ltr, child: Text(log.reversed.take(4).join('\n'), style: const TextStyle(fontSize: 11, color: C.text2, height: 1.4))),
        ],
        const SizedBox(height: 12),
        if (running)
          GlassButton(label: 'cancel_send'.tr, icon: Icons.stop_circle_outlined, color: C.err, onPressed: st == 'stopping' ? null : () => Bridge.call('job_cancel')),
        if (!running) GlassButton(label: 'close'.tr, icon: Icons.close_rounded, onPressed: app.clearJob),
      ]),
    );
  }
}

class SendPanel extends StatefulWidget {
  final String kind;
  /// One of the four DB-backed audience filters (see ShadDB.audience_filter).
  final String filter;
  /// Send order override applied by the core (newest / oldest / no_chat / random).
  final String order;
  const SendPanel({super.key, required this.kind, this.filter = 'all', this.order = 'newest'});
  @override
  State<SendPanel> createState() => _SendPanelState();
}

class _SendPanelState extends State<SendPanel> {
  final _limit = TextEditingController();
  final Set<String> _accs = {};
  String audience = 'all';
  Map<String, dynamic>? texts;
  Map<String, dynamic>? settings;
  List<Map<String, dynamic>> camps = [];
  final Set<String> _campSel = {};
  bool busy = false;

  bool get verify => widget.kind == 'verify';

  @override
  void initState() {
    super.initState();
    if (app.active.isNotEmpty) _accs.add(app.active);
    _load();
  }

  @override
  void dispose() {
    _limit.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    try {
      texts = await Bridge.map('get_texts');
      settings = await Bridge.map('get_settings');
      if (verify && app.active.isNotEmpty) {
        final c = await Bridge.map('campaigns', {'account': app.active});
        camps = (c['campaigns'] as List).map((e) => (e as Map).cast<String, dynamic>()).toList();
      }
    } catch (_) {}
    if (mounted) setState(() {});
  }

  String get _text => verify ? (texts?['template'] ?? '') : (texts?['message'] ?? '');

  Future<Map<String, dynamic>?> _prepare() async {
    if (app.jobRunning) {
      showMsg(context, 'busy_job'.tr, error: true);
      return null;
    }
    if (_accs.isEmpty) {
      showMsg(context, 'need_account'.tr, error: true);
      return null;
    }
    setState(() => busy = true);
    try {
      for (final a in _accs) {
        await Bridge.call('get_contacts', {'account': a, 'refresh': false});
      }
      final lim = int.tryParse(_limit.text.trim()) ?? 0;
      final aud = verify ? (audience == 'all' ? <String>[] : _campSel.toList()) : <String>[];
      if (verify && audience == 'prev' && aud.isEmpty) aud.add('all');
      return await Bridge.map('job_prepare', {
        'kind': widget.kind,
        'accounts': _accs.toList(),
        'limit': lim,
        'audience': aud,
        'filter': widget.filter,
        'order': widget.order,
      });
    } on BridgeError catch (e) {
      if (mounted) showMsg(context, e.message, error: true);
      return null;
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  Widget _summary(Map<String, dynamic> p) {
    final infos = (p['infos'] as List).map((e) => (e as Map).cast<String, dynamic>()).toList();
    final sample = (p['sample'] as List).map((e) => (e as Map).cast<String, dynamic>()).toList();
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      for (final i in infos)
        Padding(
          padding: const EdgeInsets.only(bottom: 8),
          child: GlassLite(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text('${i['acc']}', style: const TextStyle(fontWeight: FontWeight.w800)),
              const SizedBox(height: 4),
              Text('${'contacts'.tr}: ${i['contacts']}  •  ${'excluded'.tr}: ${i['excluded']}  •  ${'already'.tr}: ${i['already']}\n'
                  '${'remaining'.tr}: ${i['remaining']}  •  ${'this_run'.tr}: ${i['this_run']}${i['nophone'] != null ? '  •  ${'nophone'.tr}: ${i['nophone']}' : ''}',
                  style: const TextStyle(color: C.text2, fontSize: 12.5, height: 1.5)),
            ]),
          ),
        ),
      SectionTitle('sample'.tr),
      for (final s in sample)
        Padding(
          padding: const EdgeInsets.only(bottom: 8),
          child: GlassLite(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text('${s['name']}', style: const TextStyle(color: C.cyan, fontSize: 12, fontWeight: FontWeight.w700)),
            const SizedBox(height: 4),
            Text('${s['text']}', style: const TextStyle(height: 1.5)),
          ])),
        ),
    ]);
  }

  Future<void> _dry() async {
    final p = await _prepare();
    if (p == null || !mounted) return;
    await showGlassSheet(context, title: 'dry'.tr, child: _summary(p));
  }

  Future<void> _start() async {
    final p = await _prepare();
    if (p == null || !mounted) return;
    final total = p['total'] as int;
    if (total == 0) {
      showMsg(context, 'remaining'.tr + ': 0', error: true);
      return;
    }
    final fast = p['profile_id'] == '3';
    final ok = await confirmDialog(
      context,
      'confirm_send'.tr,
      '${'will_send'.trf([total])}\n${'speed'.tr}: ${p['profile']}  •  ${'est_time'.tr}: ~${p['est_min']} ${'min'.tr}\n\n${'send_warn'.tr}${fast ? '\n${'fast_warn'.tr}' : ''}',
      yes: 'start_send'.tr,
      color: fast ? C.err : C.cyan,
      extra: GlassLite(child: Text(p['message'].toString(), style: const TextStyle(fontSize: 13, height: 1.5))),
    );
    if (!ok || !mounted) return;
    try {
      await Bridge.call('job_start', {'token': p['token']});
      app.startedJob();
    } on BridgeError catch (e) {
      if (mounted) showMsg(context, e.message, error: true);
    }
  }

  Future<void> _selfTest() async {
    if (app.active.isEmpty) {
      showMsg(context, 'need_account'.tr, error: true);
      return;
    }
    setState(() => busy = true);
    try {
      await Bridge.call(verify ? 'send_verify_test' : 'send_test', {'account': app.active});
      if (mounted) showMsg(context, 'test_sent'.tr);
    } on BridgeError catch (e) {
      if (mounted) showMsg(context, e.message, error: true);
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    if (app.accounts.isEmpty) return Glass(child: Text('need_account'.tr, style: const TextStyle(color: C.text2)));
    final prof = settings == null ? '' : (settings!['profiles'][settings!['profile']]['name'] ?? '').toString();
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Glass(
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text('choose_accounts'.tr, style: const TextStyle(fontWeight: FontWeight.w800)),
          const SizedBox(height: 10),
          Wrap(spacing: 8, runSpacing: 8, children: [
            for (final a in app.accounts)
              ChipX(
                label: a['account'].toString(),
                selected: _accs.contains(a['account']),
                onTap: () => setState(() => _accs.contains(a['account']) ? _accs.remove(a['account']) : _accs.add(a['account'] as String)),
              ),
          ]),
          const SizedBox(height: 14),
          TextField(controller: _limit, keyboardType: TextInputType.number, decoration: InputDecoration(labelText: 'limit'.tr, prefixIcon: const Icon(Icons.filter_list_rounded))),
          if (verify) ...[
            const SizedBox(height: 14),
            Text('audience'.tr, style: const TextStyle(fontWeight: FontWeight.w800)),
            const SizedBox(height: 8),
            Wrap(spacing: 8, children: [
              ChipX(label: 'aud_all'.tr, selected: audience == 'all', onTap: () => setState(() => audience = 'all')),
              ChipX(label: 'aud_prev'.tr, selected: audience == 'prev', onTap: () => setState(() => audience = 'prev')),
            ]),
            if (audience == 'prev')
              for (final c in camps)
                CheckboxListTile(
                  contentPadding: EdgeInsets.zero,
                  dense: true,
                  value: _campSel.contains(c['hash']),
                  onChanged: (v) => setState(() => v == true ? _campSel.add(c['hash'] as String) : _campSel.remove(c['hash'])),
                  title: Text('${c['preview']}', maxLines: 1, overflow: TextOverflow.ellipsis, style: const TextStyle(fontSize: 13)),
                  subtitle: Text('sent_to'.trf([c['count']]), style: const TextStyle(fontSize: 11.5, color: C.text2)),
                ),
            const SizedBox(height: 6),
            Text('verify_help'.tr, style: const TextStyle(color: C.text2, fontSize: 12)),
          ],
        ]),
      ),
      const SizedBox(height: 12),
      Glass(
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(children: [
            Text(verify ? 'tpl_title'.tr : 'current_message'.tr, style: const TextStyle(fontWeight: FontWeight.w800)),
            const Spacer(),
            if (prof.isNotEmpty) Pill('${'speed'.tr}: $prof', color: settings!['profile'] == '3' ? C.err : C.purple),
          ]),
          const SizedBox(height: 10),
          Text(_text, style: const TextStyle(height: 1.6, color: C.text2)),
        ]),
      ),
      const SizedBox(height: 14),
      GradientButton(label: 'start_send'.tr, icon: Icons.send_rounded, busy: busy, onPressed: _start),
      const SizedBox(height: 10),
      Row(children: [
        Expanded(child: GlassButton(label: 'dry'.tr, icon: Icons.visibility_outlined, onPressed: busy ? null : _dry)),
        const SizedBox(width: 10),
        Expanded(child: GlassButton(label: verify ? 'verify_test'.tr : 'send_test'.tr, icon: Icons.bookmark_outline_rounded, color: C.ok, onPressed: busy ? null : _selfTest)),
      ]),
    ]);
  }
}

class TextsPanel extends StatefulWidget {
  const TextsPanel({super.key});
  @override
  State<TextsPanel> createState() => _TextsPanelState();
}

class _TextsPanelState extends State<TextsPanel> {
  final _msg = TextEditingController();
  final _tpl = TextEditingController();
  Map<String, dynamic>? t;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _msg.dispose();
    _tpl.dispose();
    super.dispose();
  }

  void _apply(Map<String, dynamic> d) {
    t = d;
    _msg.text = d['message'].toString();
    _tpl.text = d['template'].toString();
  }

  Future<void> _load() async {
    try {
      _apply(await Bridge.map('get_texts'));
    } catch (_) {}
    if (mounted) setState(() {});
  }

  Future<void> _do(String m, Map<String, dynamic> a) async {
    try {
      final d = await Bridge.map(m, a);
      if (!mounted) return;
      setState(() => _apply(d));
      showMsg(context, 'saved_ok'.tr);
    } on BridgeError catch (e) {
      if (mounted) showMsg(context, e.message, error: true);
    }
  }

  @override
  Widget build(BuildContext context) {
    if (t == null) return const Center(child: CircularProgressIndicator(color: C.cyan));
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Glass(
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Row(children: [
            Text('msg_title'.tr, style: const TextStyle(fontWeight: FontWeight.w800)),
            const Spacer(),
            Pill('${'hash'.tr}: ${t!['message_hash']}', color: C.purple),
          ]),
          const SizedBox(height: 10),
          TextField(controller: _msg, minLines: 4, maxLines: 10, keyboardType: TextInputType.multiline, onChanged: (_) => setState(() {})),
          const SizedBox(height: 10),
          Text('preview'.tr, style: const TextStyle(color: C.cyan, fontSize: 12, fontWeight: FontWeight.w700)),
          const SizedBox(height: 6),
          chatBubble(_msg.text),
          const SizedBox(height: 12),
          Row(children: [
            Expanded(child: GradientButton(label: 'save'.tr, icon: Icons.save_rounded, onPressed: () => _do('save_message', {'text': _msg.text}))),
            const SizedBox(width: 10),
            Expanded(child: GlassButton(label: 'restore_prev'.tr, icon: Icons.history_rounded, onPressed: t!['has_previous'] == true ? () => _do('restore_message', {}) : null)),
          ]),
        ]),
      ),
      const SizedBox(height: 14),
      Glass(
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Row(children: [
            Text('tpl_title'.tr, style: const TextStyle(fontWeight: FontWeight.w800)),
            const Spacer(),
            Pill('${'hash'.tr}: ${t!['template_hash']}', color: C.purple),
          ]),
          const SizedBox(height: 6),
          Text('tpl_help'.tr, style: const TextStyle(color: C.text2, fontSize: 12)),
          const SizedBox(height: 10),
          TextField(controller: _tpl, minLines: 3, maxLines: 8, keyboardType: TextInputType.multiline, onChanged: (_) => setState(() {})),
          const SizedBox(height: 10),
          chatBubble(_tpl.text.replaceAll('{phone}', '09123456789')),
          const SizedBox(height: 12),
          Row(children: [
            Expanded(child: GradientButton(label: 'save'.tr, icon: Icons.save_rounded, onPressed: () => _do('save_template', {'text': _tpl.text}))),
            const SizedBox(width: 10),
            Expanded(child: GlassButton(label: 'reset_default'.tr, icon: Icons.restart_alt_rounded, onPressed: () => _do('reset_template', {}))),
          ]),
        ]),
      ),
    ]);
  }
}
