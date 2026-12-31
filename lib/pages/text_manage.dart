import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../core/bridge.dart';
import '../core/i18n.dart';
import '../core/state.dart';
import '../design_system/ds.dart';
import '../localization/art_strings.dart';
import '../widgets/common.dart';

/// Management of the two campaign texts — main and verification — on one screen
/// and behind one real engine (§text management).
///
/// Nothing here is decorative: both cards read `texts_overview`, saving goes
/// through `text_save` (preview first, then an explicit confirmation), the
/// version list comes from `texts_versions` and restoring an old version calls
/// `text_activate`. The main card and the verify card are separate rows in the
/// database (`campaign_texts` per kind), so editing one never touches the other,
/// and every save is a new version that keeps the previous ones and the whole
/// send history intact.
class TextManagePage extends StatefulWidget {
  const TextManagePage({super.key, this.campaignId = 0, this.kind = 'main', this.account = ''});

  /// Campaign to open first; when 0 the newest campaign of the account is used.
  final int campaignId;
  final String kind;
  final String account;

  @override
  State<TextManagePage> createState() => _TextManagePageState();
}

class _TextManagePageState extends State<TextManagePage> {
  List<Map<String, dynamic>> _campaigns = [];
  Map<String, dynamic> _campaign = <String, dynamic>{};
  Map<String, dynamic> _main = <String, dynamic>{};
  Map<String, dynamic> _verify = <String, dynamic>{};
  final Map<String, TextEditingController> _editors = {
    'main': TextEditingController(),
    'verify': TextEditingController(),
  };
  final Map<String, bool> _editing = {'main': false, 'verify': false};
  final Map<String, String> _ok = {'main': '', 'verify': ''};
  final Map<String, String> _err = {'main': '', 'verify': ''};
  final Map<String, bool> _busy = {'main': false, 'verify': false};
  bool _loading = true;
  String _error = '';
  Map<String, dynamic> _status = <String, dynamic>{};
  bool _statusBusy = false;
  String _statusError = '';

  @override
  void initState() {
    super.initState();
    _load(widget.campaignId);
  }

  @override
  void dispose() {
    for (final c in _editors.values) {
      c.dispose();
    }
    super.dispose();
  }

  Map<String, dynamic> _map(Object? v) => (v as Map?)?.cast<String, dynamic>() ?? <String, dynamic>{};
  int _num(Object? v, [int fallback = 0]) => (v as num?)?.toInt() ?? fallback;

  Future<void> _load([int preferId = 0]) async {
    setState(() {
      _loading = true;
      _error = '';
    });
    try {
      final args = <String, dynamic>{};
      final acc = widget.account.trim().isNotEmpty ? widget.account.trim() : app.active;
      if (acc.isNotEmpty) args['account'] = acc;
      final d = await Bridge.map('texts_overview', args);
      final list = ((d['campaigns'] as List?) ?? const []).map(_map).toList();
      if (!mounted) return;
      if (list.isEmpty) {
        setState(() {
          _campaigns = [];
          _campaign = <String, dynamic>{};
          _main = <String, dynamic>{};
          _verify = <String, dynamic>{};
          _loading = false;
        });
        return;
      }
      var pick = list.first;
      final wanted = preferId != 0 ? preferId : widget.campaignId;
      if (wanted != 0) {
        pick = list.firstWhere((c) => _num(c['id']) == wanted, orElse: () => list.first);
      }
      setState(() {
        _campaigns = list;
        _campaign = pick;
        _main = _map(pick['main']);
        _verify = _map(pick['verify']);
        _loading = false;
      });
      for (final k in const ['main', 'verify']) {
        final block = _map(pick[k]);
        if (!(_editing[k] ?? false)) {
          _editors[k]!.text = (block['body'] ?? '').toString();
        }
      }
      await _refreshStatus(showErrors: false);
    } on BridgeError catch (e) {
      if (!mounted) return;
      setState(() {
        _loading = false;
        _error = e.message;
      });
    }
  }

  /// The mandatory button: real re-read of the delivery rows, no message sent.
  Future<void> _refreshStatus({bool showErrors = true}) async {
    final cid = _num(_campaign['id']);
    if (cid == 0) {
      if (mounted) setState(() => _status = <String, dynamic>{});
      return;
    }
    setState(() {
      _statusBusy = true;
      if (showErrors) _statusError = '';
    });
    try {
      final d = await Bridge.map('status_refresh', {'campaign_id': cid, 'source': 'status_button'});
      if (!mounted) return;
      setState(() {
        _status = d;
        _statusBusy = false;
        _statusError = '';
      });
    } on BridgeError catch (e) {
      if (!mounted) return;
      setState(() {
        _statusBusy = false;
        _statusError = e.message;
      });
    }
  }

  void _selectCampaign(Map<String, dynamic> c) {
    setState(() {
      _campaign = c;
      _main = _map(c['main']);
      _verify = _map(c['verify']);
      for (final k in const ['main', 'verify']) {
        _editing[k] = false;
        _ok[k] = '';
        _err[k] = '';
        _editors[k]!.text = (_map(c[k])['body'] ?? '').toString();
      }
    });
  }

  void _startEdit(String kind) {
    if (_num(_campaign['id']) == 0 && kind != 'main') {
      setState(() => _err[kind] = A.t('tm_verify_needs_main'));
      return;
    }
    final block = kind == 'main' ? _main : _verify;
    setState(() {
      _editing[kind] = true;
      _ok[kind] = '';
      _err[kind] = '';
      _editors[kind]!.text = (block['body'] ?? '').toString();
    });
  }

  void _cancelEdit(String kind) {
    setState(() {
      _editing[kind] = false;
      _err[kind] = '';
      _editors[kind]!.text = ((kind == 'main' ? _main : _verify)['body'] ?? '').toString();
    });
  }

  Future<void> _save(String kind) async {
    final body = _editors[kind]!.text;
    if (body.trim().isEmpty) {
      setState(() => _err[kind] = A.t('tm_empty'));
      return;
    }
    final cid = _num(_campaign['id']);
    if (cid == 0 && kind != 'main') {
      setState(() => _err[kind] = A.t('tm_verify_needs_main'));
      return;
    }
    final acc = widget.account.trim().isNotEmpty ? widget.account.trim() : app.active;
    setState(() {
      _busy[kind] = true;
      _err[kind] = '';
      _ok[kind] = '';
    });
    try {
      final base = <String, dynamic>{
        'kind': kind,
        'body': body,
        'account': acc,
      };
      if (cid != 0) base['campaign_id'] = cid;
      final p = await Bridge.map('text_save', base);
      if (!mounted) return;
      final preview = _map(p['preview']);
      final same = preview['same_as_current'] == true;
      if (same) {
        setState(() {
          _busy[kind] = false;
          _ok[kind] = A.t('tm_same');
        });
        return;
      }
      final go = await showArtBubble<bool>(
        context: context,
        tag: 'text_preview_$kind',
        builder: (ctx) => _PreviewSheet(
          kind: kind,
          body: (preview['body'] ?? body).toString(),
          chars: _num(preview['chars']),
          nextVersion: _num(preview['next_version'], 1),
          currentVersion: _num(preview['current_version']),
        ),
      );
      if (go != true) {
        if (mounted) setState(() => _busy[kind] = false);
        return;
      }
      final saveArgs = Map<String, dynamic>.from(base)
        ..['dry_run'] = false
        ..['confirm'] = true
        ..['source'] = 'app';
      final r = await Bridge.map('text_save', saveArgs);
      if (!mounted) return;
      final res = _map(r['result']);
      final v = _num(res['version'], _num(preview['next_version'], 1));
      final saved = r['saved'] == true;
      final newCid = _num(res['campaign_id'], cid);
      setState(() {
        _busy[kind] = false;
        _editing[kind] = false;
        _ok[kind] = saved ? A.f('tm_saved', [v]) : '';
        _err[kind] = saved ? '' : A.t('tm_load_fail');
      });
      if (saved) {
        await _load(newCid != 0 ? newCid : cid);
      }
    } on BridgeError catch (e) {
      if (!mounted) return;
      setState(() {
        _busy[kind] = false;
        _err[kind] = e.message;
      });
    }
  }

  Future<void> _copy(String kind) async {
    final body = ((kind == 'main' ? _main : _verify)['body'] ?? '').toString();
    if (body.isEmpty) return;
    await Clipboard.setData(ClipboardData(text: body));
    if (!mounted) return;
    showMsg(context, A.t('tm_copied'));
  }

  Future<void> _versions(String kind) async {
    try {
      final d = await Bridge.map('texts_versions', {
        'campaign_id': _num(_campaign['id']),
        'kind': kind,
      });
      final versions = ((d['versions'] as List?) ?? const []).map(_map).toList();
      final edits = ((d['edits'] as List?) ?? const []).map(_map).toList();
      if (!mounted) return;
      final picked = await showArtBubble<int>(
        context: context,
        tag: 'text_versions_$kind',
        builder: (ctx) => _VersionsSheet(kind: kind, versions: versions, edits: edits),
      );
      if (picked == null || picked <= 0) return;
      await Bridge.map('text_activate', {
        'campaign_id': _num(_campaign['id']),
        'kind': kind,
        'text_id': picked,
      });
      if (!mounted) return;
      showMsg(context, A.t('tm_restored'));
      await _load(_num(_campaign['id']));
    } on BridgeError catch (e) {
      if (mounted) showMsg(context, e.message, error: true);
    }
  }

  @override
  Widget build(BuildContext context) {
    final insets = MediaQuery.of(context).viewInsets.bottom;
    return Scaffold(
      backgroundColor: DS.bg,
      resizeToAvoidBottomInset: true,
      body: SafeArea(
        child: Column(
          children: [
            Padding(
              padding: const EdgeInsets.fromLTRB(4, 6, 8, 4),
              child: Row(children: [
                IconButton(
                  icon: Icon(Icons.arrow_back_rounded, color: DS.fg, size: 20),
                  onPressed: () => Navigator.of(context).maybePop(),
                ),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Text(A.t('tm_title'),
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          softWrap: false,
                          style: DS.h2),
                      Text(
                        _campaign.isEmpty
                            ? A.t('tm_subtitle')
                            : '${(_campaign['name'] ?? '').toString()} · ${A.t('tm_old_versions_kept')}',
                        maxLines: 2,
                        overflow: TextOverflow.ellipsis,
                        style: DS.caption,
                      ),
                    ],
                  ),
                ),
                IconButton(
                  icon: Icon(Icons.refresh_rounded, color: DS.fg2, size: 20),
                  onPressed: _loading ? null : () => _load(_num(_campaign['id'])),
                ),
              ]),
            ),
            Expanded(
              child: _loading
                  ? const Center(child: CircularProgressIndicator(strokeWidth: 2))
                  : ListView(
                      padding: EdgeInsets.fromLTRB(16, 4, 16, 24 + insets),
                      children: [
                        if (_error.isNotEmpty)
                          Padding(
                            padding: const EdgeInsets.only(bottom: DS.gap),
                            child: GlassCard(
                              tint: DS.err,
                              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                                Text(A.t('tm_load_fail'),
                                    style: const TextStyle(
                                        color: Colors.white, fontWeight: FontWeight.w700)),
                                const SizedBox(height: 6),
                                Text(_error,
                                    style: const TextStyle(color: Colors.white70, fontSize: 12.5)),
                                const SizedBox(height: 10),
                                ArtButton(
                                    label: A.t('check_run'),
                                    icon: Icons.refresh_rounded,
                                    ghost: true,
                                    onTap: () => _load(_num(_campaign['id']))),
                              ]),
                            ),
                          ),
                        if (_campaigns.isEmpty)
                          Padding(
                            padding: const EdgeInsets.only(bottom: DS.gap),
                            child: GlassCard(
                              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                                Text(A.t('tm_first_campaign'), style: DS.h2),
                                const SizedBox(height: 6),
                                Text(A.t('tm_first_campaign_sub'), style: DS.caption),
                              ]),
                            ),
                          ),
                        if (_campaigns.length > 1) _campaignPicker(),
                        if (_campaigns.length > 1) const SizedBox(height: DS.gap),
                        if (_campaigns.isNotEmpty) _statusCard(),
                        if (_campaigns.isNotEmpty) const SizedBox(height: DS.gap),
                        for (final kind in const ['main', 'verify']) ...[
                          _card(kind),
                          const SizedBox(height: DS.gap),
                        ],
                      ],
                    ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _statusCard() {
    final main = _map(_status['main']);
    final verify = _map(_status['verify']);
    final checked = _num(_status['checked_at']);
    return GlassCard(
      padding: const EdgeInsets.all(16),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(children: [
          Expanded(child: Text(A.t('tm_status_title'), style: DS.h2)),
          ArtPill(
            checked > 0 ? A.f('st_checked', [_stamp(checked)]) : A.t('st_never'),
            color: checked > 0 ? DS.ok : DS.fg3,
            icon: checked > 0 ? Icons.check_circle_outline_rounded : Icons.schedule_rounded,
          ),
        ]),
        const SizedBox(height: 4),
        Text(A.t('tm_status_note'), style: DS.caption),
        const SizedBox(height: 12),
        ArtButton(
          label: A.t('tm_status_btn'),
          icon: Icons.refresh_rounded,
          busy: _statusBusy,
          onTap: _statusBusy ? null : () => _refreshStatus(),
        ),
        if (_statusError.isNotEmpty)
          Padding(
            padding: const EdgeInsets.only(top: 10),
            child: Text(_statusError, style: TextStyle(fontSize: 12.5, color: DS.err)),
          ),
        if (_status.isNotEmpty) ...[
          const SizedBox(height: 14),
          _statusBlock(A.t('st_main'), main, verifyBlock: false),
          const SizedBox(height: 12),
          _statusBlock(A.t('st_verify'), verify, verifyBlock: true),
          if (_num(_status['needs_review']) > 0 || _num(_status['recovered']) > 0)
            Padding(
              padding: const EdgeInsets.only(top: 10),
              child: Wrap(spacing: 10, runSpacing: 6, children: [
                if (_num(_status['needs_review']) > 0)
                  ArtPill(A.f('st_needs_review', [_num(_status['needs_review'])]),
                      color: DS.warn, icon: Icons.fact_check_outlined),
                if (_num(_status['recovered']) > 0)
                  ArtPill(A.f('st_recovered', [_num(_status['recovered'])]),
                      color: DS.warn, icon: Icons.restart_alt_rounded),
              ]),
            ),
        ],
      ]),
    );
  }

  Widget _statusBlock(String title, Map<String, dynamic> block, {required bool verifyBlock}) {
    Widget line(String label, int value, {Color? color}) => Padding(
          padding: const EdgeInsets.symmetric(vertical: 4),
          child: Row(children: [
            Expanded(child: Text(label, style: DS.caption)),
            Text('$value',
                style: TextStyle(
                    fontSize: 15, fontWeight: FontWeight.w800, color: color ?? DS.fg)),
          ]),
        );
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Text(title, style: DS.micro),
      const SizedBox(height: 4),
      line(A.t('st_sent'), _num(block['sent']), color: DS.ok),
      line(A.t('st_not_sent'), _num(block['not_sent']), color: DS.warn),
      if (verifyBlock) ...[
        line(A.t('st_awaiting'), _num(block['awaiting'])),
        line(A.t('st_not_allowed'), _num(block['not_allowed'])),
        const SizedBox(height: 4),
        Text(A.t('st_verify_blocked'), style: DS.caption),
      ],
      line(A.t('st_unknown'), _num(block['unknown']),
          color: _num(block['unknown']) > 0 ? DS.err : DS.fg3),
    ]);
  }

  Widget _campaignPicker() {
    return SizedBox(
      height: 38,
      child: ListView.separated(
        scrollDirection: Axis.horizontal,
        itemCount: _campaigns.length,
        separatorBuilder: (_, __) => const SizedBox(width: 8),
        itemBuilder: (_, i) {
          final c = _campaigns[i];
          final selected = _num(c['id']) == _num(_campaign['id']);
          return GestureDetector(
            onTap: () => _selectCampaign(c),
            behavior: HitTestBehavior.opaque,
            child: Container(
              padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 8),
              decoration: BoxDecoration(
                color: selected ? DS.fg.withValues(alpha: 0.12) : Colors.transparent,
                borderRadius: BorderRadius.circular(30),
                border: Border.all(color: selected ? DS.fg.withValues(alpha: 0.4) : DS.line),
              ),
              child: Center(
                child: Text(
                  (c['name'] ?? '').toString(),
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(
                      fontSize: 12.5,
                      fontWeight: selected ? FontWeight.w700 : FontWeight.w500,
                      color: selected ? DS.fg : DS.fg2),
                ),
              ),
            ),
          );
        },
      ),
    );
  }

  static String _two(int v) => v < 10 ? '0$v' : '$v';

  /// Jalali date for «آخرین تغییر»; falls back to a plain date when it fails.
  static String _stamp(int epochSeconds) {
    if (epochSeconds <= 0) return '—';
    final d = DateTime.fromMillisecondsSinceEpoch(epochSeconds * 1000).toLocal();
    int jy, jm, jd;
    try {
      final gy = d.year, gm = d.month, gd = d.day;
      const gdm = [0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334];
      final gy2 = gy - 1600;
      var dayNo = 365 * gy2 + ((gy2 + 3) ~/ 4) - ((gy2 + 99) ~/ 100) + ((gy2 + 399) ~/ 400);
      dayNo += gdm[gm - 1] + gd - 1;
      if (gm > 2 && ((gy % 4 == 0 && gy % 100 != 0) || gy % 400 == 0)) dayNo += 1;
      var jDay = dayNo - 79;
      final jNp = jDay ~/ 12053;
      jDay %= 12053;
      jy = 979 + 33 * jNp + 4 * (jDay ~/ 1461);
      jDay %= 1461;
      if (jDay >= 366) {
        jy += (jDay - 1) ~/ 365;
        jDay = (jDay - 1) % 365;
      }
      if (jDay < 186) {
        jm = 1 + jDay ~/ 31;
        jd = 1 + jDay % 31;
      } else {
        jm = 7 + (jDay - 186) ~/ 30;
        jd = 1 + (jDay - 186) % 30;
      }
    } catch (_) {
      return '${d.year}/${_two(d.month)}/${_two(d.day)} ${_two(d.hour)}:${_two(d.minute)}';
    }
    return '$jy/${_two(jm)}/${_two(jd)} ${_two(d.hour)}:${_two(d.minute)}';
  }

  Widget _card(String kind) {
    final block = kind == 'main' ? _main : _verify;
    final present = block['present'] == true;
    final editing = _editing[kind] ?? false;
    final version = _num(block['version']);
    final versions = _num(block['versions']);
    final last = _num(block['last_change'], _num(block['saved_at']));
    final source = (block['last_source'] ?? '').toString();
    final body = (block['body'] ?? '').toString();
    final chars = _num(block['chars'], body.length);
    final label = kind == 'main' ? A.t('tm_main') : A.t('tm_verify');
    final hint = kind == 'main' ? A.t('tm_main_sub') : A.t('tm_verify_sub');
    final rtl = L10n.lang != 'en';

    return GlassCard(
      padding: const EdgeInsets.all(16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(children: [
            Expanded(
              child: Text(label, style: DS.h2, maxLines: 1, overflow: TextOverflow.ellipsis),
            ),
            ArtPill(
              present ? A.f('tm_version', [version]) : A.t('tm_not_present'),
              color: present ? DS.ok : DS.fg3,
              icon: present ? Icons.check_circle_outline_rounded : Icons.remove_circle_outline,
            ),
          ]),
          const SizedBox(height: 4),
          Text(hint, style: DS.caption),
          const SizedBox(height: 10),
          if (editing) ...[
            Container(
              decoration: BoxDecoration(
                color: DS.fg.withValues(alpha: 0.04),
                borderRadius: BorderRadius.circular(DS.rMd),
                border: Border.all(color: DS.line),
              ),
              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 4),
              child: TextField(
                controller: _editors[kind],
                minLines: 6,
                maxLines: 14,
                keyboardType: TextInputType.multiline,
                textInputAction: TextInputAction.newline,
                textDirection: rtl ? TextDirection.rtl : TextDirection.ltr,
                textAlign: rtl ? TextAlign.right : TextAlign.left,
                style: TextStyle(fontSize: 15, height: 1.75, color: DS.fg),
                decoration: InputDecoration(
                  border: InputBorder.none,
                  hintText: A.t('tm_editor_hint'),
                  hintStyle: TextStyle(fontSize: 13.5, color: DS.fg3),
                ),
                onChanged: (_) => setState(() {}),
              ),
            ),
            const SizedBox(height: 6),
            Row(children: [
              Text(
                '${A.f('tm_chars', [_editors[kind]!.text.length])} · ${A.t('tm_dirty')}',
                style: DS.caption,
              ),
              const Spacer(),
              Text(A.t('tm_old_versions_kept'), style: DS.micro, maxLines: 1),
            ]),
            const SizedBox(height: 12),
            Row(children: [
              Expanded(
                child: ArtButton(
                  label: A.t('tm_save'),
                  icon: Icons.save_rounded,
                  busy: _busy[kind] ?? false,
                  onTap: (_busy[kind] ?? false) ? null : () => _save(kind),
                ),
              ),
              const SizedBox(width: 10),
              Expanded(
                child: ArtButton(
                  label: A.t('tm_cancel'),
                  ghost: true,
                  onTap: (_busy[kind] ?? false) ? null : () => _cancelEdit(kind),
                ),
              ),
            ]),
          ] else ...[
            Container(
              width: double.infinity,
              constraints: const BoxConstraints(minHeight: 96, maxHeight: 320),
              padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
              decoration: BoxDecoration(
                color: DS.fg.withValues(alpha: 0.04),
                borderRadius: BorderRadius.circular(DS.rMd),
                border: Border.all(color: DS.line),
              ),
              child: SingleChildScrollView(
                child: SelectableText(
                  present && body.isNotEmpty ? body : A.t('tm_empty'),
                  textDirection: rtl ? TextDirection.rtl : TextDirection.ltr,
                  textAlign: rtl ? TextAlign.right : TextAlign.left,
                  style: TextStyle(
                    fontSize: 15,
                    height: 1.8,
                    color: present && body.isNotEmpty ? DS.fg : DS.fg3,
                  ),
                ),
              ),
            ),
            const SizedBox(height: 8),
            Wrap(spacing: 10, runSpacing: 6, crossAxisAlignment: WrapCrossAlignment.center, children: [
              Text(A.f('tm_chars', [chars]), style: DS.caption),
              Text('·', style: DS.caption),
              Text(
                  last > 0
                      ? A.f('tm_last_change', [_stamp(last)])
                      : A.t('tm_never'),
                  style: DS.caption),
              if (source == 'art') ArtPill(A.t('tm_added_from_art'), color: DS.warn, icon: Icons.auto_awesome),
            ]),
            const SizedBox(height: 12),
            Row(children: [
              Expanded(
                child: ArtButton(
                  label: A.t('tm_edit'),
                  icon: Icons.edit_rounded,
                  onTap: () => _startEdit(kind),
                ),
              ),
              const SizedBox(width: 10),
              _smallAction(Icons.copy_rounded, A.t('tm_copy'), () => _copy(kind), enabled: present),
              const SizedBox(width: 8),
              _smallAction(Icons.history_rounded, A.t('tm_versions'), () => _versions(kind),
                  enabled: versions > 0),
            ]),
          ],
          if ((_ok[kind] ?? '').isNotEmpty)
            Padding(
              padding: const EdgeInsets.only(top: 10),
              child: Row(children: [
                Icon(Icons.check_circle_rounded, size: 16, color: DS.ok),
                const SizedBox(width: 6),
                Expanded(
                  child: Text(_ok[kind]!,
                      style: TextStyle(fontSize: 12.5, color: DS.ok, height: 1.4)),
                ),
              ]),
            ),
          if ((_err[kind] ?? '').isNotEmpty)
            Padding(
              padding: const EdgeInsets.only(top: 10),
              child: Row(children: [
                Icon(Icons.error_outline_rounded, size: 16, color: DS.err),
                const SizedBox(width: 6),
                Expanded(
                  child: Text(_err[kind]!,
                      style: TextStyle(fontSize: 12.5, color: DS.err, height: 1.4)),
                ),
              ]),
            ),
        ],
      ),
    );
  }

  Widget _smallAction(IconData icon, String label, VoidCallback onTap, {bool enabled = true}) {
    return Opacity(
      opacity: enabled ? 1 : 0.4,
      child: GestureDetector(
        onTap: enabled ? onTap : null,
        behavior: HitTestBehavior.opaque,
        child: Container(
          height: 48,
          padding: const EdgeInsets.symmetric(horizontal: 14),
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(16),
            border: Border.all(color: DS.line),
          ),
          child: Row(mainAxisSize: MainAxisSize.min, children: [
            Icon(icon, size: 18, color: DS.fg),
            const SizedBox(width: 6),
            Text(label, style: TextStyle(fontSize: 13, fontWeight: FontWeight.w600, color: DS.fg)),
          ]),
        ),
      ),
    );
  }
}

/// The exact preview shown before anything is written.
class _PreviewSheet extends StatelessWidget {
  final String kind;
  final String body;
  final int chars;
  final int nextVersion;
  final int currentVersion;

  const _PreviewSheet({
    required this.kind,
    required this.body,
    required this.chars,
    required this.nextVersion,
    required this.currentVersion,
  });

  @override
  Widget build(BuildContext context) {
    final rtl = L10n.lang != 'en';
    final label = kind == 'main' ? A.t('tm_main') : A.t('tm_verify');
    return Column(
      mainAxisSize: MainAxisSize.min,
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Row(children: [
          Expanded(child: Text(A.t('tm_preview_title'), style: DS.h2)),
          ArtPill('$label · ${A.f('tm_version', [nextVersion])}', color: DS.ok),
        ]),
        const SizedBox(height: 10),
        ConstrainedBox(
          constraints: const BoxConstraints(maxHeight: 300),
          child: Container(
            padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
            decoration: BoxDecoration(
              color: DS.fg.withValues(alpha: 0.04),
              borderRadius: BorderRadius.circular(DS.rMd),
              border: Border.all(color: DS.line),
            ),
            child: SingleChildScrollView(
              child: SelectableText(
                body,
                textDirection: rtl ? TextDirection.rtl : TextDirection.ltr,
                textAlign: rtl ? TextAlign.right : TextAlign.left,
                style: TextStyle(fontSize: 15, height: 1.8, color: DS.fg),
              ),
            ),
          ),
        ),
        const SizedBox(height: 8),
        Text('${A.f('tm_chars', [chars])} · ${A.t('tm_confirm_hint')}', style: DS.caption),
        const SizedBox(height: 16),
        ArtButton(
          label: A.f('tm_confirm_save', [nextVersion]),
          icon: Icons.check_rounded,
          onTap: () => Navigator.of(context).pop(true),
        ),
        const SizedBox(height: 8),
        ArtButton(
          label: A.t('tm_cancel'),
          ghost: true,
          onTap: () => Navigator.of(context).pop(false),
        ),
      ],
    );
  }
}

/// All stored versions plus the change log; picking an old one restores it.
class _VersionsSheet extends StatelessWidget {
  final String kind;
  final List<Map<String, dynamic>> versions;
  final List<Map<String, dynamic>> edits;

  const _VersionsSheet({required this.kind, required this.versions, required this.edits});

  @override
  Widget build(BuildContext context) {
    final label = kind == 'main' ? A.t('tm_main') : A.t('tm_verify');
    return Column(
      mainAxisSize: MainAxisSize.min,
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Text('${A.t('tm_versions')} · $label', style: DS.h2, maxLines: 1, overflow: TextOverflow.ellipsis),
        const SizedBox(height: 10),
        Flexible(
          child: ListView(
            shrinkWrap: true,
            children: [
              for (final v in versions)
                Builder(builder: (ctx) {
                  final active = v['active'] == true;
                  final stamp = _TextManagePageState._stamp(((v['created_at'] as num?)?.toInt()) ?? 0);
                  return Padding(
                    padding: const EdgeInsets.only(bottom: 10),
                    child: Container(
                      padding: const EdgeInsets.all(12),
                      decoration: BoxDecoration(
                        borderRadius: BorderRadius.circular(DS.rMd),
                        border: Border.all(color: active ? DS.ok.withValues(alpha: 0.5) : DS.line),
                      ),
                      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                        Row(children: [
                          ArtPill(A.f('tm_version', [v['version'] ?? 0]),
                              color: active ? DS.ok : DS.fg3),
                          const SizedBox(width: 8),
                          if (active) ArtPill(A.t('tm_active'), color: DS.ok, icon: Icons.check_rounded),
                          const Spacer(),
                          Text(stamp, style: DS.caption),
                        ]),
                        const SizedBox(height: 8),
                        Text(
                          (v['body'] ?? '').toString(),
                          maxLines: 4,
                          overflow: TextOverflow.ellipsis,
                          style: TextStyle(fontSize: 13, height: 1.6, color: DS.fg),
                        ),
                        if (!active) ...[
                          const SizedBox(height: 8),
                          Align(
                            alignment: AlignmentDirectional.centerEnd,
                            child: GestureDetector(
                              onTap: () => Navigator.of(context).pop((v['id'] as num?)?.toInt() ?? 0),
                              behavior: HitTestBehavior.opaque,
                              child: Padding(
                                padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 6),
                                child: Text(A.t('tm_activate'),
                                    style: TextStyle(
                                        fontSize: 12.5,
                                        fontWeight: FontWeight.w700,
                                        color: DS.ok)),
                              ),
                            ),
                          ),
                        ],
                      ]),
                    ),
                  );
                }),
            ],
          ),
        ),
        const SizedBox(height: 6),
        Text(A.t('tm_edits'), style: DS.micro),
        const SizedBox(height: 4),
        ConstrainedBox(
          constraints: const BoxConstraints(maxHeight: 120),
          child: ListView(
            shrinkWrap: true,
            children: [
              for (final e in edits)
                Padding(
                  padding: const EdgeInsets.symmetric(vertical: 3),
                  child: Text(
                    '${_TextManagePageState._stamp(((e['created_at'] as num?)?.toInt()) ?? 0)} · '
                    '${A.f('tm_version', [e['version'] ?? 0])} · ${(e['source'] ?? '').toString()}',
                    style: DS.caption,
                  ),
                ),
            ],
          ),
        ),
        const SizedBox(height: 12),
        ArtButton(
          label: A.t('tm_cancel'),
          ghost: true,
          onTap: () => Navigator.of(context).pop(0),
        ),
      ],
    );
  }
}
