import 'package:flutter/material.dart';

import '../core/bridge.dart';
import '../core/state.dart';
import '../design_system/ds.dart';
import '../localization/art_strings.dart';
import '../widgets/common.dart';

/// The fifteen-step check of one account, with the report it produced (§13, §15).
///
/// Every number comes from `account_check`, which computes it from the per-contact
/// table and — when the client offers a history API — from the service history.
/// When that history is not available the screen says so instead of showing a
/// number that was never verified. Each group opens the real contacts inside it.
class AccountCheckPage extends StatefulWidget {
  const AccountCheckPage({super.key, this.account});

  /// Pre-selected account; when empty the first real account is used.
  final String? account;

  @override
  State<AccountCheckPage> createState() => _AccountCheckPageState();
}

class _AccountCheckPageState extends State<AccountCheckPage> {
  String _acc = '';
  Map<String, dynamic>? _report;
  bool _busy = true;
  String _error = '';

  @override
  void initState() {
    super.initState();
    _boot();
  }

  Future<void> _boot() async {
    if (app.accounts.isEmpty) {
      try {
        await app.refreshAccounts();
      } catch (_) {}
    }
    _acc = (widget.account ?? '').trim();
    if (_acc.isEmpty) {
      _acc = app.accounts.isEmpty ? '' : (app.accounts.first['account'] ?? '').toString();
    }
    await _run();
  }

  Future<void> _run() async {
    if (_acc.isEmpty) {
      if (mounted) {
        setState(() {
          _busy = false;
          _error = A.t('check_no_account');
        });
      }
      return;
    }
    setState(() {
      _busy = true;
      _error = '';
    });
    try {
      final d = await Bridge.map('account_check', {'account': _acc});
      if (!mounted) return;
      setState(() {
        _report = d;
        _busy = false;
      });
    } on BridgeError catch (e) {
      if (!mounted) return;
      setState(() {
        _busy = false;
        _error = e.message;
      });
    }
  }

  Future<void> _openGroup(String group, String title) async {
    try {
      final d = await Bridge.map('account_check_contacts', {'account': _acc, 'group': group});
      final items = ((d['items'] as List?) ?? const []).cast<dynamic>();
      if (!mounted) return;
      await showArtBubble<void>(
        context: context,
        tag: 'check_group',
        builder: (ctx) => ConstrainedBox(
          constraints: const BoxConstraints(maxHeight: 460),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Text('$title · ${items.length}', style: DS.h2, maxLines: 1, overflow: TextOverflow.ellipsis),
              const SizedBox(height: 8),
              Flexible(
                child: items.isEmpty
                    ? Padding(
                        padding: const EdgeInsets.symmetric(vertical: 12),
                        child: Text(A.t('check_empty_group'), style: DS.caption),
                      )
                    : ListView(
                        shrinkWrap: true,
                        children: [
                          for (final it in items)
                            Builder(builder: (_) {
                              final m = (it as Map).cast<String, dynamic>();
                              return Padding(
                                padding: const EdgeInsets.symmetric(vertical: 6),
                                child: Row(children: [
                                  Expanded(
                                    child: Text(
                                      (m['name'] ?? '').toString().isEmpty
                                          ? (m['guid'] ?? '').toString()
                                          : m['name'].toString(),
                                      maxLines: 1,
                                      overflow: TextOverflow.ellipsis,
                                      style: TextStyle(color: DS.fg, fontSize: 13),
                                    ),
                                  ),
                                  Text((m['phone'] ?? '').toString(), style: DS.caption),
                                ]),
                              );
                            }),
                        ],
                      ),
              ),
            ],
          ),
        ),
      );
    } on BridgeError catch (e) {
      if (mounted) showMsg(context, e.message, error: true);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: DS.bg,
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
                      Text(A.t('check_title'),
                          maxLines: 1, overflow: TextOverflow.ellipsis, softWrap: false, style: DS.h2),
                      Text(_acc.isEmpty ? '—' : _acc,
                          maxLines: 1, overflow: TextOverflow.ellipsis, softWrap: false, style: DS.caption),
                    ],
                  ),
                ),
                IconButton(
                  tooltip: A.t('check_run'),
                  icon: Icon(Icons.play_arrow_rounded, color: DS.fg2, size: 22),
                  onPressed: _busy ? null : _run,
                ),
              ]),
            ),
            if (app.accounts.length > 1)
              SizedBox(
                height: 34,
                child: ListView(
                  scrollDirection: Axis.horizontal,
                  padding: const EdgeInsets.symmetric(horizontal: 14),
                  children: [
                    for (final a in app.accounts)
                      Padding(
                        padding: const EdgeInsets.only(right: 6),
                        child: GestureDetector(
                          onTap: _busy
                              ? null
                              : () {
                                  setState(() => _acc = (a['account'] ?? '').toString());
                                  _run();
                                },
                          child: Container(
                            padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
                            decoration: BoxDecoration(
                              color: _acc == (a['account'] ?? '').toString()
                                  ? DS.fg.withValues(alpha: 0.10)
                                  : Colors.transparent,
                              borderRadius: BorderRadius.circular(20),
                              border: Border.all(color: DS.line, width: 0.7),
                            ),
                            child: Text(
                              (a['account'] ?? '').toString(),
                              style: TextStyle(
                                color: _acc == (a['account'] ?? '').toString() ? DS.fg : DS.fg3,
                                fontSize: 11.5,
                              ),
                            ),
                          ),
                        ),
                      ),
                  ],
                ),
              ),
            Expanded(child: _body()),
          ],
        ),
      ),
    );
  }

  Widget _body() {
    if (_busy) {
      return const Center(child: SizedBox(width: 22, height: 22, child: CircularProgressIndicator(strokeWidth: 2)));
    }
    if (_error.isNotEmpty) {
      return Center(
        child: Padding(
          padding: const EdgeInsets.all(24),
          child: Text(_error, textAlign: TextAlign.center, style: DS.caption),
        ),
      );
    }
    final r = _report ?? const {};
    final stats = (r['stats'] as Map?)?.cast<String, dynamic>() ?? const {};
    final steps = ((r['steps'] as List?) ?? const []).cast<dynamic>();
    final needs = ((r['needs_check'] as List?) ?? const []).cast<dynamic>();
    final texts = (r['texts'] as Map?)?.cast<String, dynamic>() ?? const {};
    final support = (r['history_support'] ?? '').toString();

    return ListView(
      padding: const EdgeInsets.fromLTRB(14, 6, 14, 24),
      children: [
        if (needs.isNotEmpty)
          Padding(
            padding: const EdgeInsets.only(bottom: 10),
            child: GlassCard(
              padding: const EdgeInsets.all(12),
              child: Row(children: [
                Icon(Icons.info_outline_rounded, size: 16, color: DS.warn),
                const SizedBox(width: 8),
                Expanded(
                  child: Text(
                    support.isEmpty || support == 'not_requested'
                        ? A.t('check_no_history')
                        : A.f('check_history_reason', [support]),
                    style: DS.caption,
                  ),
                ),
              ]),
            ),
          ),
        _statRow(stats),
        const SizedBox(height: 12),
        Text(A.t('check_steps'), style: DS.micro),
        const SizedBox(height: 6),
        GlassCard(
          padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 6),
          child: Column(
            children: [
              for (final s in steps)
                Builder(builder: (_) {
                  final m = (s as Map).cast<String, dynamic>();
                  final key = (m['key'] ?? '').toString();
                  final value = m['value'];
                  final label = A.t('check_step_$key');
                  final isGroup = const {
                    'main_delivered',
                    'non_receivers',
                    'awaiting_confirmation',
                    'confirmed',
                    'failed',
                    'unknown'
                  }.contains(key);
                  return InkWell(
                    onTap: isGroup ? () => _openGroup(key, label) : null,
                    child: Padding(
                      padding: const EdgeInsets.symmetric(vertical: 8),
                      child: Row(children: [
                        SizedBox(
                          width: 22,
                          child: Text('${m['n']}', style: DS.caption),
                        ),
                        Expanded(
                          child: Text(label,
                              maxLines: 1, overflow: TextOverflow.ellipsis,
                              style: TextStyle(color: DS.fg, fontSize: 12.5)),
                        ),
                        Text(
                          value is bool ? (value ? A.t('yes') : A.t('no')) : '$value',
                          style: TextStyle(
                            color: isGroup ? DS.fg : DS.fg2,
                            fontSize: 12.5,
                            fontWeight: FontWeight.w700,
                          ),
                        ),
                        if (isGroup) ...[
                          const SizedBox(width: 6),
                          Icon(Icons.chevron_right_rounded, size: 16, color: DS.fg3),
                        ],
                      ]),
                    ),
                  );
                }),
            ],
          ),
        ),
        const SizedBox(height: 12),
        GlassCard(
          padding: const EdgeInsets.all(12),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(A.t('check_texts'), style: DS.micro),
              const SizedBox(height: 6),
              Text(
                (texts['main'] ?? '').toString().isEmpty ? A.t('check_no_text') : texts['main'].toString(),
                maxLines: 2,
                overflow: TextOverflow.ellipsis,
                style: DS.caption,
              ),
              const SizedBox(height: 4),
              Text(
                (texts['verify'] ?? '').toString().isEmpty ? A.t('check_no_text') : texts['verify'].toString(),
                maxLines: 2,
                overflow: TextOverflow.ellipsis,
                style: DS.caption,
              ),
            ],
          ),
        ),
      ],
    );
  }

  Widget _statRow(Map<String, dynamic> s) {
    Widget cell(String label, String value, Color c) => Expanded(
          child: GlassCard(
            radius: 14,
            padding: const EdgeInsets.all(10),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(label, style: DS.micro, maxLines: 1, overflow: TextOverflow.ellipsis),
                const SizedBox(height: 4),
                Text(value,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: TextStyle(color: c, fontSize: 18, fontWeight: FontWeight.w800)),
              ],
            ),
          ),
        );

    return Column(children: [
      Row(children: [
        cell(A.t('check_total'), '${s['total'] ?? 0}', DS.fg),
        const SizedBox(width: 8),
        cell(A.t('check_delivered'), '${s['main_delivered'] ?? 0}', DS.ok),
        const SizedBox(width: 8),
        cell(A.t('check_remaining'), '${s['main_remaining'] ?? 0}', DS.warn),
      ]),
      const SizedBox(height: 8),
      Row(children: [
        cell(A.t('check_confirmed'), '${s['confirmed'] ?? 0}', DS.ok),
        const SizedBox(width: 8),
        cell(A.t('check_unknown'), '${s['unknown'] ?? 0}', DS.warn),
        const SizedBox(width: 8),
        cell(A.t('check_failed'), '${s['failed'] ?? 0}', DS.err),
      ]),
    ]);
  }
}
