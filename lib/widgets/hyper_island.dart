import 'dart:async';
import 'package:flutter/material.dart';
import '../ai/art_client.dart';
import '../core/state.dart';
import '../design_system/ds.dart';
import '../localization/art_strings.dart';

/// HyperIsland — the live status centre.
///
/// Every chip is bound to real state: the local engine (offline + LLM truth),
/// the active account and its connection, the running operation with its real
/// counters, and the last real error. Nothing here is decorative: if a value is
/// unknown it says so instead of showing a fabricated one.
class HyperIsland extends StatefulWidget {
  final VoidCallback onOpenArt;
  final VoidCallback onOpenAccounts;
  const HyperIsland({super.key, required this.onOpenArt, required this.onOpenAccounts});

  @override
  State<HyperIsland> createState() => _HyperIslandState();
}

class _HyperIslandState extends State<HyperIsland> {
  Map<String, dynamic>? _engine;
  String _engineError = '';
  bool _expanded = false;
  Timer? _poll;
  bool _loading = false;

  @override
  void initState() {
    super.initState();
    _loadEngine();
    _poll = Timer.periodic(const Duration(seconds: 12), (_) => _loadEngine());
  }

  @override
  void dispose() {
    _poll?.cancel();
    super.dispose();
  }

  Future<void> _loadEngine() async {
    if (_loading) return;
    _loading = true;
    try {
      final s = await ArtClient.engineStatus();
      if (!mounted) return;
      setState(() {
        _engine = s;
        _engineError = '';
      });
    } catch (e) {
      if (!mounted) return;
      setState(() => _engineError = e.toString());
    } finally {
      _loading = false;
    }
  }

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: app,
      builder: (context, _) {
        final llm = (_engine?['llm'] as Map?)?.cast<String, dynamic>();
        final llmActive = llm?['active'] == true;
        final job = app.job;
        final running = job != null && (job['status'] == 'running' || job['status'] == 'stopping');
        final err = app.bootError.isNotEmpty ? app.bootError : (job?['last_error'] ?? '').toString();

        return GlassCard(
          radius: DS.rMd,
          padding: const EdgeInsets.fromLTRB(12, 10, 12, 10),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Row(children: [
                _dot(_engineError.isNotEmpty ? DS.err : (llmActive ? DS.ok : DS.fg2)),
                const SizedBox(width: 7),
                Expanded(
                  child: Text(
                    _engineError.isNotEmpty
                        ? A.t('last_error')
                        : (llmActive ? A.t('engine_llm') : A.t('engine_ready')),
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: TextStyle(
                      fontSize: 11.5,
                      fontWeight: FontWeight.w700,
                      color: _engineError.isNotEmpty ? DS.err : DS.fg2,
                    ),
                  ),
                ),
                if (running)
                  ArtPill(
                    '${(job['processed'] ?? 0)}/${(job['total'] ?? 0)}',
                    color: DS.warn,
                    icon: Icons.bolt_rounded,
                  ),
                const SizedBox(width: 6),
                GestureDetector(
                  onTap: () {
                    setState(() => _expanded = !_expanded);
                    if (_expanded) _loadEngine();
                  },
                  behavior: HitTestBehavior.opaque,
                  child: Icon(
                    _expanded ? Icons.keyboard_arrow_up_rounded : Icons.keyboard_arrow_down_rounded,
                    size: 18,
                    color: DS.fg3,
                  ),
                ),
              ]),
              const SizedBox(height: 8),
              SingleChildScrollView(
                scrollDirection: Axis.horizontal,
                child: Row(children: [
                  ArtPill(
                    '${app.accounts.length} ${A.t('accounts')}',
                    icon: Icons.manage_accounts_rounded,
                    color: app.accounts.isEmpty ? DS.warn : DS.fg2,
                  ),
                  const SizedBox(width: 6),
                  ArtPill(
                    app.connState == 'ok' ? A.t('state_online') : A.t('state_offline_ok'),
                    icon: app.connState == 'ok' ? Icons.wifi_rounded : Icons.wifi_off_rounded,
                    color: app.connState == 'ok' ? DS.ok : DS.fg2,
                  ),
                  const SizedBox(width: 6),
                  ArtPill(
                    llmActive ? A.t('model_loaded') : A.t('model_absent'),
                    icon: Icons.memory_rounded,
                    color: llmActive ? DS.ok : DS.warn,
                  ),
                ]),
              ),
              if (_expanded) ...[
                const SizedBox(height: 10),
                _details(llm, running, err),
              ],
            ],
          ),
        );
      },
    );
  }

  Widget _details(Map<String, dynamic>? llm, bool running, String err) {
    final mem = (_engine?['memory'] as Map?)?.cast<String, dynamic>();
    final kb = (_engine?['knowledge_base'] as Map?)?.cast<String, dynamic>();
    final job = app.job;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        _row(Icons.hub_outlined, A.t('local_engine'),
            _engine?['engine']?.toString() ?? (_engineError.isEmpty ? '—' : _engineError)),
        _row(Icons.memory_rounded, A.t('model_llm'),
            llm == null ? '—' : '${llm['file'] ?? '—'} · ${llm['present'] == true ? A.t('model_loaded') : A.t('model_absent')}'),
        _row(Icons.menu_book_rounded, 'KB',
            kb == null ? '—' : 'v${kb['version']} · ${kb['entries']}'),
        _row(Icons.psychology_alt_outlined, A.t('memory'),
            mem == null ? '—' : '${mem['short_turns']} · ${mem['long_facts']}'),
        if (running)
          _row(Icons.play_circle_outline_rounded, A.t('running_op'),
              '${job?['ok'] ?? 0} ✓ · ${job?['fail'] ?? 0} ✕ · ${job?['left'] ?? 0}'),
        if (err.isNotEmpty) _row(Icons.error_outline_rounded, A.t('last_error'), err, color: DS.err),
        const SizedBox(height: 8),
        Row(children: [
          Expanded(child: ArtButton(label: A.t('open_art'), icon: Icons.auto_awesome_rounded, onTap: widget.onOpenArt)),
          const SizedBox(width: 8),
          Expanded(child: ArtButton(label: A.t('accounts'), icon: Icons.person_outline_rounded, ghost: true, onTap: widget.onOpenAccounts)),
        ]),
      ],
    );
  }

  Widget _row(IconData icon, String label, String value, {Color? color}) => Padding(
        padding: const EdgeInsets.symmetric(vertical: 3),
        child: Row(children: [
          Icon(icon, size: 13, color: color ?? DS.fg3),
          const SizedBox(width: 7),
          Expanded(
            flex: 4,
            child: Text(label, maxLines: 1, overflow: TextOverflow.ellipsis, style: TextStyle(fontSize: 11, color: DS.fg3)),
          ),
          Expanded(
            flex: 5,
            child: Text(
              value,
              textAlign: TextAlign.end,
              maxLines: 2,
              overflow: TextOverflow.ellipsis,
              style: TextStyle(fontSize: 11, fontWeight: FontWeight.w600, color: color ?? DS.fg2),
            ),
          ),
        ]),
      );

  Widget _dot(Color c) => Container(
        width: 8,
        height: 8,
        decoration: BoxDecoration(color: c, shape: BoxShape.circle),
      );
}
