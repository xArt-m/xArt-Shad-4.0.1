import 'dart:async';

import 'package:flutter/material.dart';

import '../core/bridge.dart';
import '../core/state.dart';
import '../core/theme.dart';
import '../design_system/ds.dart';
import '../localization/art_strings.dart';
import '../widgets/common.dart';
import 'text_manage.dart';
import 'smart_history.dart';

/// The sending console.
///
/// It shows exactly two states — **main** and **confirmation** — and every number
/// on this screen comes from the per-contact delivery table in the database
/// (`delivery_stats`), never from a counter kept for display. The status button runs
/// `delivery_refresh`, which re-reads contacts and history and stores the report
/// it returns; the sheet then shows that same report.
class MessagingPage extends StatefulWidget {
  const MessagingPage({super.key});
  @override
  State<MessagingPage> createState() => _MessagingPageState();
}

class _MessagingPageState extends State<MessagingPage> {
  int _campaignId = 0;
  List<Map<String, dynamic>> _campaigns = [];
  Map<String, dynamic>? _stats;
  String _kind = 'main';
  bool _refreshing = false;
  List<Map<String, dynamic>> _contacts = [];
  bool _loading = true;
  bool _loadingContacts = false;
  String _query = '';
  String _stateFilter = '';
  String? _error;

  Timer? _poll;
  Map<String, dynamic>? _job;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _poll?.cancel();
    super.dispose();
  }

  Map<String, dynamic> _map(Object? v) => (v as Map?)?.cast<String, dynamic>() ?? <String, dynamic>{};

  Future<void> _load() async {
    try {
      final d = await Bridge.map('delivery_list');
      final list = ((d['campaigns'] as List?) ?? []).map(_map).toList();
      if (!mounted) return;
      final keep = list.any((c) => (c['id'] as num?)?.toInt() == _campaignId) ? _campaignId : 0;
      setState(() {
        _campaigns = list;
        _loading = false;
        _campaignId = keep != 0 ? keep : (list.isNotEmpty ? (list.first['id'] as num).toInt() : 0);
      });
      if (_campaignId != 0) await _loadStats();
    } on BridgeError catch (e) {
      if (mounted) setState(() => _loading = false);
      if (mounted) setState(() => _error = e.message);
    }
  }

  Future<void> _loadStats() async {
    if (_campaignId == 0) return;
    try {
      final d = await Bridge.map('delivery_stats', {'campaign_id': _campaignId});
      if (!mounted) return;
      setState(() {
        _stats = d;
        _error = null;
      });
      await _loadContacts();
    } on BridgeError catch (e) {
      if (mounted) setState(() => _error = e.message);
    }
  }

  Future<void> _loadContacts() async {
    if (_campaignId == 0) return;
    setState(() => _loadingContacts = true);
    try {
      final args = <String, dynamic>{
        'campaign_id': _campaignId,
        'kind': _kind,
        'limit': 200,
      };
      if (_stateFilter.isNotEmpty) args['state'] = _stateFilter;
      if (_query.trim().isNotEmpty) args['query'] = _query.trim();
      final d = await Bridge.map('delivery_contacts', args);
      if (!mounted) return;
      setState(() {
        _contacts = ((d['items'] as List?) ?? []).map(_map).toList();
        _loadingContacts = false;
      });
    } on BridgeError catch (e) {
      if (!mounted) return;
      setState(() => _loadingContacts = false);
      showMsg(context, e.message, error: true);
    }
  }

  /// «به‌روزرسانی وضعیت ارسال»: re-reads the real records and never sends.
  Future<void> _refreshStatus() async {
    if (_campaignId == 0) return;
    setState(() => _refreshing = true);
    try {
      final r = await Bridge.map('status_refresh', {'campaign_id': _campaignId, 'source': 'status_button'});
      if (!mounted) return;
      setState(() => _refreshing = false);
      await _loadStats();
      if (!mounted) return;
      await _showStatus(r);
    } on BridgeError catch (e) {
      if (!mounted) return;
      setState(() => _refreshing = false);
      showMsg(context, e.message, error: true);
    }
  }

  Future<void> _showStatus(Map<String, dynamic> r) async {
    final main = _map(r['main']);
    final verify = _map(r['verify']);
    await showArtBubble<void>(
      context: context,
      tag: 'status_report',
      builder: (ctx) => Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text(A.t('tm_status_title'), style: DS.h2),
          const SizedBox(height: 10),
          _statusLines(A.t('st_main'), main, false),
          const SizedBox(height: 12),
          _statusLines(A.t('st_verify'), verify, true),
          const SizedBox(height: 12),
          ArtButton(label: A.t('done_ok'), onTap: () => Navigator.of(ctx).pop()),
        ],
      ),
    );
  }

  Widget _statusLines(String title, Map<String, dynamic> b, bool verifyBlock) {
    Widget line(String label, Object? v, {Color? color}) => Padding(
          padding: const EdgeInsets.symmetric(vertical: 3),
          child: Row(children: [
            Expanded(child: Text(label, style: DS.caption)),
            Text('${(v as num?)?.toInt() ?? 0}',
                style: TextStyle(fontSize: 15, fontWeight: FontWeight.w800, color: color ?? DS.fg)),
          ]),
        );
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Text(title, style: DS.micro),
      const SizedBox(height: 2),
      line(A.t('st_sent'), b['sent'], color: DS.ok),
      line(A.t('st_not_sent'), b['not_sent'], color: DS.warn),
      if (verifyBlock) ...[
        line(A.t('st_awaiting'), b['awaiting']),
        line(A.t('st_not_allowed'), b['not_allowed']),
      ],
      line(A.t('st_unknown'), b['unknown'], color: DS.err),
    ]);
  }

  Future<void> _showReport(Map<String, dynamic> r) async {
    final main = _map(r['main']);
    final verify = _map(r['verify']);
    final reach = _map(r['reach']);
    await showArtBubble<void>(
      context: context,
      tag: 'delivery_report',
      builder: (ctx) => GlassCard(
        padding: const EdgeInsets.all(18),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(A.t('del_report'), style: DS.h2),
            const SizedBox(height: 4),
            Text(
              A.f('del_report_sub', [
                '${r['synced_rows'] ?? 0}',
                '${r['recovered_sending'] ?? 0}',
                '${r['needs_review'] ?? 0}',
              ]),
              style: DS.caption,
            ),
            const SizedBox(height: 14),
            _kv(A.t('del_state_main'), [
              A.t('del_sent'),
              '${main['sent'] ?? 0}',
              A.t('del_remaining'),
              '${main['remaining'] ?? 0}',
              A.t('del_confirmed'),
              '${main['confirmed'] ?? 0}',
              A.t('del_unknown'),
              '${main['unknown'] ?? 0}',
            ]),
            const SizedBox(height: 10),
            _kv(A.t('del_state_verify'), [
              A.t('del_sent'),
              '${verify['sent'] ?? 0}',
              A.t('del_awaiting'),
              '${verify['awaiting'] ?? 0}',
              A.t('del_remaining'),
              '${verify['remaining'] ?? 0}',
            ]),
            const SizedBox(height: 10),
            Text(
              A.f('del_reach_line', [
                '${reach['reachable'] ?? 0}',
                '${reach['no_private_chat'] ?? 0}',
                '${reach['privacy_blocked'] ?? 0}',
                '${reach['invalid_id'] ?? 0}',
                '${reach['official_restriction'] ?? 0}',
              ]),
              style: DS.caption,
            ),
            const SizedBox(height: 6),
            Text(A.f('del_dups_line', ['${r['duplicates'] ?? 0}']), style: DS.caption),
            const SizedBox(height: 16),
            ArtButton(label: A.t('close'), onTap: () => Navigator.of(ctx).pop()),
          ],
        ),
      ),
    );
  }

  Widget _kv(String title, List<String> pairs) {
    final rows = <Widget>[Text(title.toUpperCase(), style: DS.micro)];
    for (var i = 0; i + 1 < pairs.length; i += 2) {
      rows.add(Padding(
        padding: const EdgeInsets.only(top: 6),
        child: Row(children: [
          Expanded(child: Text(pairs[i], style: DS.caption)),
          Text(pairs[i + 1],
              style: TextStyle(color: DS.fg, fontSize: 15, fontWeight: FontWeight.w800)),
        ]),
      ));
    }
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: rows);
  }

  Future<void> _createCampaign() async {
    final acc = app.active;
    if (acc.isEmpty) {
      showMsg(context, A.t('del_need_account'), error: true);
      return;
    }
    // A campaign exists to own the texts; without one the first main text
    // creates it. Nothing is sent from a sample text the user never wrote.
    await Navigator.of(context).push(MaterialPageRoute(
      builder: (_) => TextManagePage(account: acc),
    ));
    if (!mounted) return;
    await _load();
  }

  /// The mandatory entry point: the two campaign texts, edited in their own screen.
  Future<void> _openTexts() async {
    await Navigator.of(context).push(MaterialPageRoute(
      builder: (_) => TextManagePage(
        campaignId: _campaignId,
        kind: _kind,
        account: app.active,
      ),
    ));
    if (!mounted) return;
    await _load();
    if (!mounted) return;
    await _loadStats();
  }

  Future<void> _prepare() async {
    if (_campaignId == 0) return;
    try {
      final p = await Bridge.map('delivery_preview', {'campaign_id': _campaignId, 'kind': _kind});
      if (!mounted) return;
      if ((p['queue'] as num?)?.toInt() == 0) {
        showMsg(context, A.t('del_nothing'), error: true);
        return;
      }
      final start = await showArtBubble<bool>(
        context: context,
        tag: 'delivery_preview',
        builder: (ctx) => _PreviewSheet(preview: p),
      );
      if (start != true || !mounted) return;
      await Bridge.map('delivery_start', {'token': p['token']});
      _startPolling();
    } on BridgeError catch (e) {
      if (mounted) showMsg(context, e.message, error: true);
    }
  }

  void _startPolling() {
    _poll?.cancel();
    _poll = Timer.periodic(const Duration(milliseconds: 900), (t) async {
      try {
        final j = await Bridge.map('delivery_progress', {'campaign_id': _campaignId, 'kind': _kind});
        if (!mounted) return;
        setState(() => _job = j);
        final status = (j['status'] ?? '').toString();
        if (status != 'running' && status != 'stopping' && status != 'idle') {
          t.cancel();
          await _loadStats();
        }
      } catch (_) {
        t.cancel();
      }
    });
  }

  Future<void> _stop() async {
    try {
      await Bridge.map('delivery_stop');
    } catch (_) {}
  }

  Future<void> _resolve(String guid, String decision) async {
    try {
      final d = await Bridge.map('delivery_resolve', {
        'campaign_id': _campaignId,
        'guid': guid,
        'kind': _kind,
        'decision': decision,
      });
      if (!mounted) return;
      showMsg(context, (d['resolved'] == true) ? A.t('del_resolved') : A.t('del_not_resolved'),
          error: d['resolved'] != true);
      await _loadStats();
    } on BridgeError catch (e) {
      if (mounted) showMsg(context, e.message, error: true);
    }
  }

  int _num(Map<String, dynamic>? m, String k) => ((m?[k] as num?) ?? 0).toInt();

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: app,
      builder: (context, _) {
        if (_loading) {
          return const Center(child: CircularProgressIndicator(strokeWidth: 2));
        }
        final main = _map(_stats?['main_block']);
        final verify = _map(_stats?['verify_block']);
        final running = _job != null &&
            ['running', 'stopping'].contains((_job!['status'] ?? '').toString());
        return PageScaffold(
          title: A.t('del_title'),
          subtitle: A.t('del_subtitle'),
          onRefresh: _loadStats,
          children: [
            if (_error != null)
              GlassCard(
                tint: DS.err,
                child: Text(_error!, style: const TextStyle(color: Colors.white, fontSize: 13)),
              ),
            if (_campaigns.isEmpty) ...[
              GlassCard(
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text(A.t('del_no_campaign'), style: DS.h2),
                  const SizedBox(height: 6),
                  Text(A.t('del_no_campaign_sub'), style: DS.caption),
                  const SizedBox(height: 14),
                  ArtButton(label: A.t('del_create'), icon: Icons.add_rounded, onTap: _createCampaign),
                ]),
              ),
            ] else ...[
              _campaignBar(),
              const SizedBox(height: DS.gap),
              Row(children: [
                Expanded(
                  child: _StateCard(
                    title: A.t('del_state_main'),
                    active: _kind == 'main',
                    big: _num(main, 'remaining'),
                    label: A.t('del_remaining'),
                    lines: [
                      '${A.t('del_sent')}: ${_num(main, 'sent')}',
                      '${A.t('del_confirmed')}: ${_num(main, 'confirmed')}',
                      '${A.t('del_unknown')}: ${_num(main, 'unknown')}',
                    ],
                    onTap: () {
                      setState(() {
                        _kind = 'main';
                        _stateFilter = '';
                      });
                      _loadContacts();
                    },
                  ),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: _StateCard(
                    title: A.t('del_state_verify'),
                    active: _kind == 'verify',
                    big: _num(verify, 'awaiting'),
                    label: A.t('del_awaiting'),
                    lines: [
                      '${A.t('del_sent')}: ${_num(verify, 'sent')}',
                      '${A.t('del_remaining')}: ${_num(verify, 'remaining')}',
                      '${A.t('del_unknown')}: ${_num(verify, 'unknown')}',
                    ],
                    onTap: () {
                      setState(() {
                        _kind = 'verify';
                        _stateFilter = '';
                      });
                      _loadContacts();
                    },
                  ),
                ),
              ]),
              const SizedBox(height: DS.gap),
              GlassCard(
                radius: 18,
                padding: const EdgeInsets.all(12),
                onTap: _openTexts,
                child: Row(children: [
                  Icon(Icons.text_fields_rounded, color: DS.fg, size: 20),
                  const SizedBox(width: 10),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Text(A.t('tm_title'),
                            style: TextStyle(
                                fontWeight: FontWeight.w700, fontSize: 13.5, color: DS.fg)),
                        Text(A.t('tm_subtitle'),
                            maxLines: 2,
                            overflow: TextOverflow.ellipsis,
                            style: DS.caption),
                      ],
                    ),
                  ),
                  Icon(Icons.chevron_right_rounded, color: DS.fg2),
                ]),
              ),
              const SizedBox(height: DS.gap),
              ArtButton(
                label: A.t('tm_status_btn'),
                icon: Icons.refresh_rounded,
                busy: _refreshing,
                onTap: _campaignId == 0 ? null : _refreshStatus,
              ),
              const SizedBox(height: 10),
              Row(children: [
                Expanded(
                  child: ArtButton(
                    label: A.t('del_prepare'),
                    icon: Icons.play_arrow_rounded,
                    ghost: true,
                    onTap: running ? null : _prepare,
                  ),
                ),
                if (running) ...[
                  const SizedBox(width: 10),
                  Expanded(
                    child: ArtButton(
                      label: A.t('del_stop'),
                      icon: Icons.stop_rounded,
                      danger: true,
                      onTap: _stop,
                    ),
                  ),
                ],
              ]),
              if (_job != null) _progressCard(),
              _whyZeroCard(),
              const SizedBox(height: 6),
              _filters(),
              if (_loadingContacts)
                const Padding(
                  padding: EdgeInsets.symmetric(vertical: 24),
                  child: Center(child: CircularProgressIndicator(strokeWidth: 2)),
                )
              else if (_contacts.isEmpty)
                Padding(
                  padding: const EdgeInsets.symmetric(vertical: 22),
                  child: Center(child: Text(A.t('del_empty'), style: DS.caption)),
                )
              else
                ..._contacts.map(_contactRow),
              const SizedBox(height: 14),
              GlassCard(
                radius: 18,
                padding: const EdgeInsets.all(12),
                onTap: () => Navigator.of(context).push(
                  MaterialPageRoute(builder: (_) => const SmartHistoryPage()),
                ),
                child: Row(children: [
                  const Icon(Icons.manage_search_rounded, color: C.cyan, size: 22),
                  const SizedBox(width: 10),
                  Expanded(
                    child: Text(A.t('del_history'),
                        style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 13.5)),
                  ),
                  const Icon(Icons.chevron_right_rounded, color: C.text2),
                ]),
              ),
            ],
          ],
        );
      },
    );
  }

  /// A zero is explained from the real rows, never left as a bare number.
  Widget _whyZeroCard() {
    final block = _map(_stats?[_kind == 'main' ? 'main_block' : 'verify_block']);
    if (_num(block, 'remaining') != 0) return const SizedBox.shrink();
    final diag = _map(_map(_stats?['diagnose'])[_kind]);
    final codes = ((diag['reasons'] as List?) ?? const []).map((e) => e.toString()).toList();
    if (codes.isEmpty) return const SizedBox.shrink();
    const map = {
      'no_text': 'why_no_text',
      'no_contacts': 'why_no_contacts',
      'not_synced': 'why_not_synced',
      'already_reached': 'why_already_reached',
      'carried_previous_version': 'why_carried',
      'unreachable_only': 'why_unreachable_only',
      'verify_needs_main': 'why_verify_needs_main',
      'queue_ready': 'why_ready',
      'nothing_queued': 'why_unknown',
      'unknown_campaign': 'why_unknown',
    };
    final showSync = codes.contains('not_synced');
    return Padding(
      padding: const EdgeInsets.only(top: DS.gap),
      child: GlassCard(
        radius: 18,
        padding: const EdgeInsets.all(14),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(children: [
            Icon(Icons.info_outline_rounded, size: 16, color: DS.warn),
            const SizedBox(width: 8),
            Expanded(
              child: Text(A.t('why_zero_title'),
                  style: TextStyle(fontWeight: FontWeight.w700, fontSize: 13.5, color: DS.fg)),
            ),
          ]),
          const SizedBox(height: 8),
          for (final code in codes)
            Padding(
              padding: const EdgeInsets.only(bottom: 5),
              child: Text('• ${A.t(map[code] ?? 'why_unknown')}', style: DS.caption),
            ),
          if (showSync) ...[
            const SizedBox(height: 8),
            ArtButton(
              label: A.t('why_sync'),
              icon: Icons.sync_rounded,
              ghost: true,
              onTap: _syncContacts,
            ),
          ],
        ]),
      ),
    );
  }

  Future<void> _syncContacts() async {
    if (_campaignId == 0) return;
    try {
      final d = await Bridge.map('delivery_sync', {'campaign_id': _campaignId});
      if (!mounted) return;
      showMsg(context, A.f('del_synced', ['${(d['created_contacts'] as num?)?.toInt() ?? 0}']));
      await _loadStats();
    } on BridgeError catch (e) {
      if (mounted) showMsg(context, e.message, error: true);
    }
  }

  Widget _campaignBar() {
    return GlassCard(
      radius: 18,
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
      child: Row(children: [
        Icon(Icons.campaign_rounded, size: 18, color: DS.fg2),
        const SizedBox(width: 10),
        Expanded(
          child: DropdownButtonHideUnderline(
            child: DropdownButton<int>(
              value: _campaignId == 0 ? null : _campaignId,
              isExpanded: true,
              dropdownColor: DS.bg2,
              style: TextStyle(color: DS.fg, fontSize: 13.5, fontWeight: FontWeight.w700),
              items: [
                for (final c in _campaigns)
                  DropdownMenuItem<int>(
                    value: (c['id'] as num).toInt(),
                    child: Text('#${c['id']} · ${c['name']} · ${c['account']}',
                        maxLines: 1, overflow: TextOverflow.ellipsis),
                  ),
              ],
              onChanged: (v) {
                if (v == null) return;
                setState(() {
                  _campaignId = v;
                  _stateFilter = '';
                  _query = '';
                });
                _loadStats();
              },
            ),
          ),
        ),
        IconButton(
          tooltip: A.t('del_create'),
          icon: Icon(Icons.add_rounded, size: 20, color: DS.fg2),
          onPressed: _createCampaign,
        ),
      ]),
    );
  }

  Widget _progressCard() {
    final j = _job!;
    final done = _num(j, 'processed');
    final total = _num(j, 'total');
    final pct = total == 0 ? 0.0 : (done / total).clamp(0.0, 1.0).toDouble();
    return Padding(
      padding: const EdgeInsets.only(top: 10),
      child: GlassCard(
        radius: 18,
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(children: [
            ArtPill((j['status'] ?? '').toString(), icon: Icons.sync_rounded),
            const Spacer(),
            Text('$done / $total', style: DS.caption),
          ]),
          const SizedBox(height: 10),
          ClipRRect(
            borderRadius: BorderRadius.circular(8),
            child: LinearProgressIndicator(value: pct, minHeight: 6, backgroundColor: DS.charcoal),
          ),
          const SizedBox(height: 8),
          Text(
            A.f('del_progress', [
              '${_num(j, 'ok')}',
              '${_num(j, 'fail')}',
              '${_num(j, 'skipped')}',
              '${_num(j, 'left')}',
            ]),
            style: DS.caption,
          ),
        ]),
      ),
    );
  }

  Widget _filters() {
    final chips = <(String, String)>[
      ('', A.t('del_all')),
      ('sent', A.t('del_sent')),
      ('pending', A.t('del_remaining')),
      ('failed', A.t('del_failed')),
      ('unknown', A.t('del_unknown')),
      ('unreachable', A.t('del_unreachable')),
      ('restricted', A.t('del_restricted')),
      ('confirmed', A.t('del_confirmed')),
    ];
    return Padding(
      padding: const EdgeInsets.only(top: 14, bottom: 8),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        TextField(
          style: TextStyle(color: DS.fg, fontSize: 13.5),
          decoration: InputDecoration(
            isDense: true,
            hintText: A.t('del_search'),
            hintStyle: DS.caption,
            prefixIcon: Icon(Icons.search_rounded, size: 18, color: DS.fg3),
            filled: true,
            fillColor: DS.charcoal.withValues(alpha: 0.4),
            border: OutlineInputBorder(borderRadius: BorderRadius.circular(14), borderSide: BorderSide.none),
          ),
          onSubmitted: (v) {
            _query = v;
            _loadContacts();
          },
        ),
        const SizedBox(height: 10),
        Wrap(spacing: 7, runSpacing: 7, children: [
          for (final c in chips)
            GestureDetector(
              onTap: () {
                setState(() => _stateFilter = c.$1);
                _loadContacts();
              },
              child: ArtPill(
                c.$2,
                color: _stateFilter == c.$1 ? DS.accent : DS.fg3,
                icon: _stateFilter == c.$1 ? Icons.check_rounded : null,
              ),
            ),
        ]),
      ]),
    );
  }

  Widget _contactRow(Map<String, dynamic> c) {
    final state = (c['state'] ?? '').toString();
    final reason = (c['reason'] ?? '').toString();
    final attempts = _num(c, 'attempts');
    final name = (c['name'] ?? '').toString();
    final phone = (c['phone'] ?? '').toString();
    final title = name.isNotEmpty ? name : ((c['guid'] ?? '').toString());
    return Padding(
      padding: const EdgeInsets.only(bottom: 8),
      child: GlassCard(
        radius: 16,
        padding: const EdgeInsets.all(12),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(children: [
            Expanded(
              child: Text(title,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(color: DS.fg, fontSize: 13.5, fontWeight: FontWeight.w700)),
            ),
            ArtPill(state, color: _stateColor(state)),
          ]),
          if (phone.isNotEmpty) ...[
            const SizedBox(height: 4),
            Text(phone, style: DS.caption),
          ],
          if (reason.isNotEmpty || attempts > 0) ...[
            const SizedBox(height: 6),
            Text(
              A.f('del_row_meta', ['$attempts', reason.isEmpty ? '—' : reason]),
              style: DS.caption,
            ),
          ],
          if (state == 'unknown') ...[
            const SizedBox(height: 8),
            Wrap(spacing: 8, runSpacing: 8, children: [
              _mini(A.t('del_retry'), () => _resolve((c['guid'] ?? '').toString(), 'retry')),
              _mini(A.t('del_assume_sent'),
                  () => _resolve((c['guid'] ?? '').toString(), 'assume_sent')),
              _mini(A.t('del_skip'), () => _resolve((c['guid'] ?? '').toString(), 'skip')),
            ]),
          ],
        ]),
      ),
    );
  }

  Widget _mini(String label, VoidCallback onTap) {
    return GestureDetector(
      onTap: onTap,
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
        decoration: BoxDecoration(
          color: DS.charcoal,
          borderRadius: BorderRadius.circular(10),
          border: Border.all(color: DS.line),
        ),
        child: Text(label, style: TextStyle(color: DS.fg, fontSize: 11.5, fontWeight: FontWeight.w700)),
      ),
    );
  }

  Color _stateColor(String s) {
    switch (s) {
      case 'sent':
      case 'confirmed':
        return DS.ok;
      case 'failed':
        return DS.err;
      case 'unknown':
        return DS.warn;
      case 'unreachable':
      case 'restricted':
        return DS.err;
      case 'sending':
        return DS.warn;
      default:
        return DS.fg3;
    }
  }
}

class _StateCard extends StatelessWidget {
  final String title;
  final String label;
  final int big;
  final List<String> lines;
  final bool active;
  final VoidCallback onTap;
  const _StateCard({
    required this.title,
    required this.label,
    required this.big,
    required this.lines,
    required this.active,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    return GestureDetector(
      onTap: onTap,
      behavior: HitTestBehavior.opaque,
      child: AnimatedContainer(
        duration: const Duration(milliseconds: 180),
        padding: const EdgeInsets.all(14),
        decoration: BoxDecoration(
          color: active ? DS.charcoal : DS.charcoal.withValues(alpha: 0.35),
          borderRadius: BorderRadius.circular(DS.rMd),
          border: Border.all(color: active ? DS.fg.withValues(alpha: 0.28) : DS.line),
        ),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(title, style: DS.micro),
          const SizedBox(height: 8),
          Text('$big',
              style: TextStyle(color: DS.fg, fontSize: 30, fontWeight: FontWeight.w800, height: 1)),
          Text(label, style: DS.caption),
          const SizedBox(height: 8),
          for (final l in lines) Text(l, style: DS.caption),
        ]),
      ),
    );
  }
}

class _PreviewSheet extends StatelessWidget {
  final Map<String, dynamic> preview;
  const _PreviewSheet({required this.preview});

  @override
  Widget build(BuildContext context) {
    final blocked = preview['blocked'] == true;
    final sample = ((preview['sample'] as List?) ?? []).map((e) => (e as Map)).toList();
    return GlassCard(
      padding: const EdgeInsets.all(18),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text(A.t('del_preview'), style: DS.h2),
          const SizedBox(height: 10),
          Text(
            A.f('del_preview_line', [
              '${preview['queue'] ?? 0}',
              '${preview['total_owed'] ?? 0}',
              '${preview['est_min'] ?? 0}',
            ]),
            style: DS.body,
          ),
          if (blocked) ...[
            const SizedBox(height: 8),
            ArtPill(A.t('del_blocked'), color: DS.err, icon: Icons.block_rounded),
            if ((preview['reason'] ?? '').toString().isNotEmpty)
              Padding(
                padding: const EdgeInsets.only(top: 6),
                child: Text((preview['reason'] ?? '').toString(), style: DS.caption),
              ),
          ],
          const SizedBox(height: 10),
          for (final s in sample.take(5))
            Padding(
              padding: const EdgeInsets.only(bottom: 4),
              child: Text('• ${s['name'] ?? s['guid'] ?? ''}', style: DS.caption),
            ),
          const SizedBox(height: 14),
          Row(children: [
            Expanded(
              child: ArtButton(
                label: A.t('cancel'),
                ghost: true,
                onTap: () => Navigator.of(context).pop(false),
              ),
            ),
            const SizedBox(width: 10),
            Expanded(
              child: ArtButton(
                label: A.t('del_start'),
                icon: Icons.send_rounded,
                onTap: blocked ? null : () => Navigator.of(context).pop(true),
              ),
            ),
          ]),
        ],
      ),
    );
  }
}
