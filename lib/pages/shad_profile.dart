import 'package:flutter/material.dart';

import '../core/bridge.dart';
import '../core/state.dart';
import '../design_system/ds.dart';
import '../design_system/motion.dart';
import '../localization/art_strings.dart';
import '../widgets/common.dart';

/// Shad profile management (mandate §9).
///
/// Reads the real profile of every account from the Shad service, edits first
/// name / last name / bio, and shows a preview before anything is written.
/// Applying sends the change through the official client and then reads the
/// profile back — a row is only marked done when the server returns the new
/// value. Each account has its own result, so one failure never reports the
/// others as changed.
class ShadProfilePage extends StatefulWidget {
  const ShadProfilePage({super.key});

  @override
  State<ShadProfilePage> createState() => _ShadProfilePageState();
}

class _Field {
  final TextEditingController text;
  final String initial;
  _Field(this.text, this.initial);
  bool get changed => text.text.trim() != initial;
}

class _Card {
  final String acc;
  Map<String, dynamic> profile = const {};
  String reason = '';
  bool loading = true;
  final _Field first;
  final _Field last;
  final _Field bio;
  _Card(this.acc, {String first = '', String last = '', String bio = ''})
      : first = _Field(TextEditingController(text: first), first),
        last = _Field(TextEditingController(text: last), last),
        bio = _Field(TextEditingController(text: bio), bio);

  bool get changed => first.changed || last.changed || bio.changed;

  List<MapEntry<String, String>> get changes => [
        if (first.changed) MapEntry('first_name', first.text.text.trim()),
        if (last.changed) MapEntry('last_name', last.text.text.trim()),
        if (bio.changed) MapEntry('bio', bio.text.text.trim()),
      ];

  void dispose() {
    first.text.dispose();
    last.text.dispose();
    bio.text.dispose();
  }
}

class _ShadProfilePageState extends State<ShadProfilePage> {
  final Map<String, _Card> _cards = {};
  final Set<String> _selected = {};
  bool _busy = false;
  String _status = '';

  @override
  void initState() {
    super.initState();
    _boot();
  }

  @override
  void dispose() {
    for (final c in _cards.values) {
      c.dispose();
    }
    super.dispose();
  }

  Future<void> _boot() async {
    if (app.accounts.isEmpty) {
      try {
        await app.refreshAccounts();
      } catch (_) {}
    }
    for (final a in app.accounts) {
      final id = (a['account'] ?? '').toString();
      if (id.isNotEmpty) _cards.putIfAbsent(id, () => _Card(id));
    }
    if (!mounted) return;
    setState(() {});
    await Future.wait([for (final id in _cards.keys) _read(id)]);
  }

  Future<void> _read(String acc) async {
    final card = _cards[acc];
    if (card == null) return;
    try {
      final d = await Bridge.map('shad_profile', {'account': acc});
      final p = (d['profile'] as Map?)?.cast<String, dynamic>() ?? const {};
      if (!mounted) return;
      card.profile = p;
      card.reason = (d['reason'] ?? '').toString();
      card.first.text.text = (p['first_name'] ?? '').toString();
      card.last.text.text = (p['last_name'] ?? '').toString();
      card.bio.text.text = (p['bio'] ?? '').toString();
      setState(() => card.loading = false);
    } on BridgeError catch (e) {
      if (!mounted) return;
      setState(() {
        card.loading = false;
        card.reason = e.message;
      });
    }
  }

  Future<void> _refreshAll() async {
    setState(() {
      _busy = true;
      _status = A.t('prof_reading');
    });
    for (final c in _cards.values) {
      setState(() => c.loading = true);
    }
    await Future.wait([for (final id in _cards.keys) _read(id)]);
    if (!mounted) return;
    setState(() {
      _busy = false;
      _status = '';
    });
  }

  /// Preview → confirm → apply → re-read, for one account or many.
  Future<void> _commit(List<String> accounts) async {
    final targets = [
      for (final id in accounts)
        if (_cards[id] != null && _cards[id]!.changed) _cards[id]!,
    ];
    if (targets.isEmpty) {
      showMsg(context, A.t('prof_nothing_changed'));
      return;
    }
    setState(() {
      _busy = true;
      _status = A.t('prof_previewing');
    });
    final rows = <_Preview>[];
    try {
      for (final c in targets) {
        for (final ch in c.changes) {
          final d = await Bridge.map('shad_profile_update', {
            'accounts': [c.acc],
            'field': ch.key,
            'text': ch.value,
          });
          final r = ((d['results'] as List?) ?? const []).cast<dynamic>();
          final one = r.isEmpty ? null : (r.first as Map).cast<String, dynamic>();
          rows.add(_Preview(c.acc, ch.key, (one?['before'] ?? '').toString(), ch.value,
              one?['would_change'] == true, (one?['reason'] ?? '').toString()));
        }
      }
    } on BridgeError catch (e) {
      if (!mounted) return;
      setState(() {
        _busy = false;
        _status = '';
      });
      showMsg(context, e.message, error: true);
      return;
    }
    if (!mounted) return;
    setState(() {
      _busy = false;
      _status = '';
    });
    final go = await showArtBubble<bool>(
      context: context,
      tag: 'prof_preview',
      builder: (ctx) => ConstrainedBox(
          constraints: const BoxConstraints(maxHeight: 460),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Text(A.t('prof_preview'), style: DS.h2),
              const SizedBox(height: 4),
              Text(A.t('prof_preview_note'), style: DS.caption),
              const SizedBox(height: 10),
              Flexible(
                child: ListView(
                  shrinkWrap: true,
                  children: [
                    for (final r in rows)
                      Padding(
                        padding: const EdgeInsets.only(bottom: 10),
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text('${r.acc} · ${A.t('prof_${r.field}')}'.trim(),
                                style: TextStyle(color: DS.fg, fontSize: 12.5, fontWeight: FontWeight.w700)),
                            const SizedBox(height: 2),
                            Text(
                              r.reason.isNotEmpty && !r.change
                                  ? r.reason
                                  : '${r.before.isEmpty ? '—' : r.before}  →  ${r.after.isEmpty ? A.t('prof_empty') : r.after}',
                              style: DS.caption,
                            ),
                          ],
                        ),
                      ),
                  ],
                ),
              ),
              const SizedBox(height: 10),
              Row(children: [
                Expanded(
                  child: ArtButton(
                    label: A.t('cancel'),
                    ghost: true,
                    onTap: () => Navigator.of(ctx).pop(false),
                  ),
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: ArtButton(
                    label: A.t('prof_apply'),
                    icon: Icons.check_rounded,
                    onTap: () => Navigator.of(ctx).pop(true),
                  ),
                ),
              ]),
            ],
          ),
        ),
    );
    if (go != true) return;
    await _apply(rows);
  }

  Future<void> _apply(List<_Preview> rows) async {
    setState(() {
      _busy = true;
      _status = A.t('prof_applying');
    });
    final byAccount = <String, List<String>>{};
    for (final r in rows) {
      byAccount.putIfAbsent(r.acc, () => []).add(r.field);
    }
    var ok = 0;
    var failed = 0;
    for (final e in byAccount.entries) {
      for (final field in e.value) {
        final card = _cards[e.key];
        if (card == null) continue;
        final change = card.changes.firstWhere((c) => c.key == field, orElse: () => const MapEntry('', ''));
        if (change.key.isEmpty) continue;
        try {
          final d = await Bridge.map('shad_profile_update', {
            'accounts': [e.key],
            'field': field,
            'text': change.value,
            'dry_run': false,
            'confirm': true,
          });
          final list = ((d['results'] as List?) ?? const []).cast<dynamic>();
          final one = list.isEmpty ? null : (list.first as Map).cast<String, dynamic>();
          final done = one?['ok'] == true;
          if (done) {
            ok++;
            if (field == 'first_name') card.first.text.text = (one?['after'] ?? '').toString();
            if (field == 'last_name') card.last.text.text = (one?['after'] ?? '').toString();
            if (field == 'bio') card.bio.text.text = (one?['after'] ?? '').toString();
          } else {
            failed++;
          }
        } on BridgeError {
          failed++;
        }
      }
      await _read(e.key);
    }
    if (!mounted) return;
    setState(() {
      _busy = false;
      _status = '';
    });
    showMsg(
      context,
      A.f('prof_result', ['$ok', '$failed']),
      error: failed > 0,
    );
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
                  child: Text(A.t('prof_title'),
                      maxLines: 1, overflow: TextOverflow.ellipsis, softWrap: false, style: DS.h2),
                ),
                IconButton(
                  tooltip: A.t('prof_read'),
                  icon: Icon(Icons.refresh_rounded, color: DS.fg2, size: 20),
                  onPressed: _busy ? null : _refreshAll,
                ),
              ]),
            ),
            if (_busy || _status.isNotEmpty)
              Padding(
                padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 4),
                child: Row(children: [
                  const SizedBox(width: 14, height: 14, child: CircularProgressIndicator(strokeWidth: 2)),
                  const SizedBox(width: 10),
                  Expanded(child: Text(_status, style: DS.caption, maxLines: 1, overflow: TextOverflow.ellipsis)),
                ]),
              ),
            Expanded(
              child: _cards.isEmpty
                  ? Center(child: Text(A.t('prof_no_accounts'), style: DS.caption))
                  : ListView(
                      padding: const EdgeInsets.fromLTRB(14, 6, 14, 24),
                      children: [
                        for (final c in _cards.values) _cardWidget(c),
                      ],
                    ),
            ),
            _bottomBar(),
          ],
        ),
      ),
    );
  }

  Widget _cardWidget(_Card c) {
    final busy = c.loading;
    final sel = _selected.contains(c.acc);
    final name = [c.first.text.text, c.last.text.text].where((e) => e.trim().isNotEmpty).join(' ');
    return Padding(
      padding: const EdgeInsets.only(bottom: 10),
      child: GlassCard(
        padding: const EdgeInsets.all(14),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Row(children: [
              Avatar(name: name.isEmpty ? c.acc : name, data: (c.profile['avatar'] ?? '').toString(), size: 42),
              const SizedBox(width: 12),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(c.acc, maxLines: 1, overflow: TextOverflow.ellipsis,
                        style: TextStyle(color: DS.fg, fontSize: 13.5, fontWeight: FontWeight.w700)),
                    Text(
                      c.reason.isEmpty ? (c.profile['phone'] ?? '').toString() : c.reason,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: DS.caption,
                    ),
                  ],
                ),
              ),
              Checkbox(
                value: sel,
                onChanged: busy
                    ? null
                    : (v) => setState(() {
                          if (v == true) {
                            _selected.add(c.acc);
                          } else {
                            _selected.remove(c.acc);
                          }
                        }),
              ),
            ]),
            const SizedBox(height: 8),
            if (busy)
              const Center(child: SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2)))
            else ...[
              _input(c.first, A.t('prof_first_name')),
              const SizedBox(height: 8),
              _input(c.last, A.t('prof_last_name')),
              const SizedBox(height: 8),
              _input(c.bio, A.t('prof_bio'), maxLines: 3),
              const SizedBox(height: 10),
              ArtButton(
                label: A.t('prof_review'),
                icon: Icons.visibility_outlined,
                ghost: true,
                onTap: _busy || !c.changed ? null : () => _commit([c.acc]),
              ),
            ],
          ],
        ),
      ),
    );
  }

  Widget _input(_Field f, String label, {int maxLines = 1}) {
    return TextField(
      controller: f.text,
      maxLines: maxLines,
      minLines: 1,
      maxLength: 120,
      style: TextStyle(color: DS.fg, fontSize: 13.5),
      onChanged: (_) => setState(() {}),
      decoration: InputDecoration(
        isDense: true,
        labelText: label,
        labelStyle: DS.caption,
        counterText: '',
        filled: true,
        fillColor: DS.charcoal.withValues(alpha: 0.55),
        border: OutlineInputBorder(borderRadius: BorderRadius.circular(12), borderSide: BorderSide.none),
      ),
    );
  }

  Widget _bottomBar() {
    final count = _selected.length;
    return Padding(
      padding: const EdgeInsets.fromLTRB(14, 6, 14, 14),
      child: ArtButton(
        label: count == 0 ? A.t('prof_select_hint') : A.f('prof_apply_selected', ['$count']),
        icon: Icons.edit_outlined,
        busy: _busy,
        onTap: _busy || count == 0 ? null : () => _commit(_selected.toList()),
      ),
    );
  }
}

class _Preview {
  final String acc;
  final String field;
  final String before;
  final String after;
  final bool change;
  final String reason;
  _Preview(this.acc, this.field, this.before, this.after, this.change, this.reason);
}

/// Route helper so the `+` menu and the settings entry open the same screen.
Route<void> shadProfileRoute() => ArtMotion.pageRoute(const ShadProfilePage(), name: 'shad_profile');
