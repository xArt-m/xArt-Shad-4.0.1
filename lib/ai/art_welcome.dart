import 'package:flutter/material.dart';

import '../core/bridge.dart';
import '../core/state.dart';
import '../design_system/ds.dart';
import '../design_system/motion.dart';
import '../localization/art_strings.dart';
import '../pages/account_check.dart';
import '../pages/accounts.dart';
import '../pages/contacts.dart';
import '../widgets/common.dart';

/// Entry view of the AI space.
///
/// First visit: Art introduces itself, asks for a name, stores it, greets the user
/// by that name and shows the local date and time.
/// Later visits: a short greeting with the saved name, the date, and the live
/// dashboard — the long introduction is not repeated.
///
/// Every number on the dashboard is read from `art_dashboard` (accounts, the
/// per-contact delivery table, the real model manager). A value that has not been
/// checked is shown as "needs a check" instead of a guess.
class ArtEntryView extends StatefulWidget {
  final Future<void> Function(String) onAsk;
  final VoidCallback onOpenChat;
  const ArtEntryView({super.key, required this.onAsk, required this.onOpenChat});

  @override
  State<ArtEntryView> createState() => _ArtEntryViewState();
}

class _ArtEntryViewState extends State<ArtEntryView> {
  final _name = TextEditingController();
  Map<String, dynamic> _d = const {};
  bool _loading = true;
  bool _saving = false;
  String? _error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _name.dispose();
    super.dispose();
  }

  Map<String, dynamic> _m(Object? v) => (v as Map?)?.cast<String, dynamic>() ?? const {};

  Future<void> _load() async {
    try {
      final d = await Bridge.map('art_dashboard');
      if (!mounted) return;
      setState(() {
        _d = d;
        _loading = false;
      });
    } on BridgeError catch (e) {
      if (!mounted) return;
      setState(() {
        _error = e.message;
        _loading = false;
      });
    }
  }

  Future<void> _saveName() async {
    final v = _name.text.trim();
    if (v.isEmpty || _saving) return;
    setState(() => _saving = true);
    try {
      await Bridge.map('profile_name', {'name': v});
      await _load();
    } on BridgeError catch (e) {
      if (mounted) showMsg(context, e.message, error: true);
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  String get _who => (_m(_d['user'])['name'] ?? '').toString();

  void _open(Widget page) {
    if (page is AccountsPage) app.refreshAccounts();
    Navigator.of(context).push(ArtMotion.pageRoute(page, name: 'welcome'));
  }

  String _now() {
    final n = DateTime.now();
    String two(int x) => x.toString().padLeft(2, '0');
    return '${n.year}-${two(n.month)}-${two(n.day)}  ${two(n.hour)}:${two(n.minute)}';
  }

  @override
  Widget build(BuildContext context) {
    if (_loading) {
      return const Center(child: SizedBox(width: 22, height: 22, child: CircularProgressIndicator(strokeWidth: 2)));
    }
    final first = _who.isEmpty;
    return ListView(
      padding: const EdgeInsets.fromLTRB(18, 18, 18, 140),
      children: [
        if (_error != null)
          Padding(
            padding: const EdgeInsets.only(bottom: 10),
            child: GlassCard(child: Text(_error!, style: TextStyle(color: DS.err, fontSize: 12.5))),
          ),
        _intro(first),
        const SizedBox(height: 16),
        if (first) _nameCard(),
        if (!first) _greeting(),
        const SizedBox(height: 6),
        _dashboard(),
        const SizedBox(height: 14),
        ArtButton(
          label: A.t('chat_open'),
          icon: Icons.chat_bubble_outline_rounded,
          onTap: widget.onOpenChat,
        ),
        const SizedBox(height: 10),
        for (final key in const ['cmd_check_main', 'cmd_check_verify', 'cmd_refresh_stats'])
          Padding(
            padding: const EdgeInsets.only(bottom: 8),
            child: GlassCard(
              radius: 16,
              padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
              onTap: () => widget.onAsk(A.t(key)),
              child: Row(children: [
                Expanded(child: Text(A.t(key), style: TextStyle(color: DS.fg, fontSize: 13.5))),
                Icon(Icons.north_east_rounded, size: 15, color: DS.fg3),
              ]),
            ),
          ),
      ],
    );
  }

  Widget _intro(bool first) {
    return GlassCard(
      padding: const EdgeInsets.all(16),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const ArtPortrait(mood: ArtMood.idle, size: 54),
          const SizedBox(width: 14),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(A.t('art_name'), style: DS.h2),
                const SizedBox(height: 4),
                Text(first ? A.t('art_intro') : A.t('art_intro_short'), style: DS.caption),
              ],
            ),
          ),
        ],
      ),
    );
  }

  Widget _nameCard() {
    return Padding(
      padding: const EdgeInsets.only(bottom: 10),
      child: GlassCard(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(A.t('art_ask_name'), style: TextStyle(color: DS.fg, fontSize: 14, fontWeight: FontWeight.w700)),
            const SizedBox(height: 10),
            TextField(
              controller: _name,
              textInputAction: TextInputAction.done,
              onSubmitted: (_) => _saveName(),
              style: TextStyle(color: DS.fg, fontSize: 14.5),
              decoration: InputDecoration(
                isDense: true,
                hintText: A.t('art_name_hint'),
                hintStyle: DS.caption,
                filled: true,
                fillColor: DS.charcoal.withValues(alpha: 0.5),
                prefixIcon: Icon(Icons.person_outline_rounded, size: 18, color: DS.fg3),
                border: OutlineInputBorder(
                  borderRadius: BorderRadius.circular(14),
                  borderSide: BorderSide.none,
                ),
              ),
            ),
            const SizedBox(height: 10),
            ArtButton(label: A.t('art_save_name'), busy: _saving, onTap: _saveName),
          ],
        ),
      ),
    );
  }

  Widget _greeting() {
    return Padding(
      padding: const EdgeInsets.only(bottom: 10),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(A.f('art_hello', [_who]), style: DS.h1),
          const SizedBox(height: 2),
          Row(children: [
            Icon(Icons.schedule_rounded, size: 13, color: DS.fg3),
            const SizedBox(width: 6),
            Text(_now(), style: DS.caption),
          ]),
        ],
      ),
    );
  }

  Widget _stat(String label, String value, {Color? color, VoidCallback? onTap, String? note}) {
    return Expanded(
      child: GlassCard(
        radius: 16,
        padding: const EdgeInsets.all(12),
        onTap: onTap,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(label, style: DS.micro, maxLines: 2),
            const SizedBox(height: 6),
            Text(
              value,
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: TextStyle(color: color ?? DS.fg, fontSize: 21, fontWeight: FontWeight.w800, height: 1.1),
            ),
            if (note != null) ...[
              const SizedBox(height: 2),
              Text(note, style: DS.caption, maxLines: 1, overflow: TextOverflow.ellipsis),
            ],
          ],
        ),
      ),
    );
  }

  Widget _row(List<Widget> cells) {
    final out = <Widget>[];
    for (var i = 0; i < cells.length; i++) {
      if (i > 0) out.add(const SizedBox(width: 10));
      out.add(cells[i]);
    }
    return Padding(
      padding: const EdgeInsets.only(bottom: 10),
      child: Row(crossAxisAlignment: CrossAxisAlignment.stretch, children: out),
    );
  }

  /// The dashboard. A zero with no campaign behind it is not shown as a result:
  /// the card says "needs a check" instead.
  Widget _dashboard() {
    final acc = _m(_d['accounts']);
    final contacts = _m(_d['contacts']);
    final totals = _m(_d['totals']);
    final model = _m(_d['model']);
    final texts = _m(_d['texts']);
    final campaigns = (_d['campaigns'] as List?) ?? const [];
    final checked = campaigns.isNotEmpty;
    final unknownLabel = checked ? '${totals['main_unknown'] ?? 0}' : A.t('needs_check');
    final modelName = (model['name'] ?? '').toString();
    final last = (_d['last_refresh'] as num?)?.toInt() ?? 0;

    String when(int ts) {
      if (ts <= 0) return A.t('needs_check');
      final d = DateTime.fromMillisecondsSinceEpoch(ts * 1000);
      String two(int x) => x.toString().padLeft(2, '0');
      return '${two(d.hour)}:${two(d.minute)} · ${two(d.day)}/${two(d.month)}';
    }

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        _row([
          _stat(A.t('dash_accounts'), '${acc['total'] ?? 0}',
              onTap: () => _open(const AccountsPage()),
              note: '${acc['connected'] ?? 0} ${A.t('chat_connected')} · ${acc['with_session'] ?? 0} ${A.t('dash_session')}'),
          _stat(A.t('dash_contacts'), '${contacts['total'] ?? 0}',
              onTap: () => _open(const ContactsPage()),
              note: '${contacts['accounts_scanned'] ?? 0} ${A.t('dash_scanned')}'),
        ]),
        _row([
          _stat(A.t('del_sent'), checked ? '${totals['main_sent'] ?? 0}' : '—',
              color: DS.ok, note: A.t('del_state_main'),
              onTap: () => _open(AccountCheckPage(account: app.active))),
          _stat(A.t('del_remaining'), checked ? '${totals['main_remaining'] ?? 0}' : '—',
              color: DS.warn, note: A.t('del_state_main'),
              onTap: () => _open(AccountCheckPage(account: app.active))),
        ]),
        _row([
          _stat(A.t('del_sent'), checked ? '${totals['verify_sent'] ?? 0}' : '—', note: A.t('del_state_verify')),
          _stat(A.t('del_awaiting'), checked ? '${totals['verify_awaiting'] ?? 0}' : '—',
              color: DS.warn, note: A.t('del_state_verify')),
        ]),
        _row([
          _stat(A.t('del_unknown'), unknownLabel, color: DS.warn,
              onTap: () => _open(AccountCheckPage(account: app.active))),
          _stat(A.t('del_failed'), checked ? '${totals['main_failed'] ?? 0}' : '—', color: DS.err,
              onTap: () => _open(AccountCheckPage(account: app.active))),
        ]),
        GlassCard(
          radius: 16,
          padding: const EdgeInsets.all(12),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(children: [
                Icon(Icons.memory_rounded, size: 15, color: DS.fg2),
                const SizedBox(width: 8),
                Expanded(
                  child: Text(
                    modelName.isEmpty ? A.t('chat_no_model') : modelName,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: TextStyle(color: DS.fg, fontSize: 12.5, fontWeight: FontWeight.w700),
                  ),
                ),
                ArtPill(
                  model['active'] == true ? A.t('chat_loaded') : A.t('chat_not_loaded'),
                  color: model['active'] == true ? DS.ok : DS.fg3,
                ),
              ]),
              const SizedBox(height: 8),
              Text(
                A.f('dash_texts', [
                  (texts['main'] ?? '').toString().isEmpty ? '—' : (texts['main'] ?? '').toString(),
                  (texts['verify'] ?? '').toString().isEmpty ? '—' : (texts['verify'] ?? '').toString(),
                ]),
                style: DS.caption,
                maxLines: 3,
                overflow: TextOverflow.ellipsis,
              ),
              const SizedBox(height: 6),
              Text(A.f('dash_updated', [when(last)]), style: DS.caption),
            ],
          ),
        ),
      ],
    );
  }
}
