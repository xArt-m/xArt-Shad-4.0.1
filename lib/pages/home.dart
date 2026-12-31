import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import '../core/state.dart';
import '../design_system/ds.dart';
import '../localization/art_strings.dart';
import '../widgets/hyper_island.dart';
import 'reports.dart';
import 'text_manage.dart';

/// The start screen: a real-state command surface.
///
/// Every element is bound to actual state — accounts and their sessions, the
/// local engine, a running operation with its real counters, the last error and
/// today's activity. There is no sample data and no decorative dead button.
class HomePage extends StatefulWidget {
  final ValueChanged<int> onGo;
  const HomePage({super.key, required this.onGo});

  @override
  State<HomePage> createState() => _HomePageState();
}

class _HomePageState extends State<HomePage> {
  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) => _refresh());
  }

  Future<void> _refresh() async {
    try {
      await app.refreshAccounts();
      await app.checkConnection();
      await app.loadRecent();
      if (app.active.isNotEmpty) await app.loadContacts();
    } catch (_) {
      // app.bootError surfaces the real failure; never swallow it silently.
    }
  }

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: app,
      builder: (context, _) {
        final a = app.activeInfo;
        final name = app.userName.trim();
        final total = int.tryParse('${app.stats['total'] ?? 0}') ?? 0;
        final sent = app.jobSent;
        final running = app.job != null &&
            (app.job!['status'] == 'running' || app.job!['status'] == 'stopping');

        return RefreshIndicator(
          color: DS.fg2,
          backgroundColor: DS.bg2,
          onRefresh: _refresh,
          child: ListView(
            physics: const AlwaysScrollableScrollPhysics(),
            padding: EdgeInsets.fromLTRB(16, MediaQuery.of(context).padding.top + 14, 16, 120),
            children: [
              _hero(name, a, running),
              const SizedBox(height: 12),
              HyperIsland(onOpenAccounts: () => widget.onGo(1)),
              const SizedBox(height: 12),
              if (app.bootError.isNotEmpty) _errorBox(app.bootError),
              Row(children: [
                Expanded(child: _kpi(A.t('contacts'), total, Icons.people_alt_rounded, () => widget.onGo(2))),
                const SizedBox(width: 10),
                Expanded(child: _kpi(A.t('accounts'), app.accounts.length, Icons.manage_accounts_rounded, () => widget.onGo(1))),
                const SizedBox(width: 10),
                Expanded(child: _kpi(A.t('sent_ok'), sent, Icons.send_rounded, () => widget.onGo(3))),
              ]),
              const SizedBox(height: 12),
              _actions(a),
              const SizedBox(height: 14),
              if (app.accounts.isNotEmpty) ...[
                _label(A.t('accounts')),
                const SizedBox(height: 8),
                SizedBox(
                  height: 46,
                  child: ListView.separated(
                    scrollDirection: Axis.horizontal,
                    itemCount: app.accounts.length,
                    separatorBuilder: (_, __) => const SizedBox(width: 8),
                    itemBuilder: (_, i) {
                      final x = app.accounts[i];
                      final acc = (x['account'] ?? '').toString();
                      final label = (x['name'] ?? '').toString().isEmpty ? acc : x['name'].toString();
                      final on = acc == app.active;
                      final conn = x['connected'] == true;
                      return GestureDetector(
                        onTap: () {
                          HapticFeedback.selectionClick();
                          app.setActive(acc);
                        },
                        child: AnimatedContainer(
                          duration: const Duration(milliseconds: 180),
                          padding: const EdgeInsets.symmetric(horizontal: 12),
                          decoration: BoxDecoration(
                            color: on ? DS.fg : Colors.transparent,
                            borderRadius: BorderRadius.circular(15),
                            border: Border.all(color: on ? DS.fg : DS.line),
                          ),
                          child: Row(mainAxisSize: MainAxisSize.min, children: [
                            Icon(Icons.person_rounded,
                                size: 16,
                                color: on ? (DS.light ? Colors.white : Colors.black) : DS.fg2),
                            const SizedBox(width: 7),
                            Text(label,
                                style: TextStyle(
                                  fontSize: 12.5,
                                  fontWeight: FontWeight.w700,
                                  color: on ? (DS.light ? Colors.white : Colors.black) : DS.fg,
                                )),
                            const SizedBox(width: 6),
                            Container(
                              width: 6,
                              height: 6,
                              decoration: BoxDecoration(
                                shape: BoxShape.circle,
                                color: conn ? DS.ok : DS.warn,
                              ),
                            ),
                          ]),
                        ),
                      );
                    },
                  ),
                ),
                const SizedBox(height: 14),
              ],
              _label(A.t('recent_activity')),
              const SizedBox(height: 8),
              if (app.recent.isEmpty)
                GlassCard(
                  padding: const EdgeInsets.all(14),
                  child: Row(children: [
                    Icon(Icons.history_rounded, size: 16, color: DS.fg3),
                    const SizedBox(width: 8),
                    Expanded(child: Text(A.t('no_recent'), style: DS.caption)),
                  ]),
                )
              else
                GlassCard(
                  padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 4),
                  child: Column(children: [
                    for (var i = 0; i < app.recent.length && i < 6; i++) ...[
                      Padding(
                        padding: const EdgeInsets.symmetric(vertical: 9),
                        child: Row(children: [
                          Container(
                            width: 26,
                            height: 26,
                            decoration: BoxDecoration(
                              color: DS.fg.withValues(alpha: 0.06),
                              borderRadius: BorderRadius.circular(8),
                            ),
                            child: Icon(Icons.bolt_rounded, size: 14, color: DS.fg2),
                          ),
                          const SizedBox(width: 9),
                          Expanded(
                            child: Text(
                              app.recent[i],
                              maxLines: 2,
                              overflow: TextOverflow.ellipsis,
                              style: TextStyle(fontSize: 12, color: DS.fg2, height: 1.35),
                            ),
                          ),
                        ]),
                      ),
                      if (i != app.recent.length - 1 && i != 5) Divider(height: 1, color: DS.line),
                    ],
                  ]),
                ),
            ],
          ),
        );
      },
    );
  }

  Widget _hero(String name, Map<String, dynamic>? a, bool running) {
    final accountLabel = a == null
        ? A.t('no_accounts_yet')
        : ((a['name'] ?? '').toString().isEmpty ? a['account'].toString() : a['name'].toString());
    return GlassCard(
      padding: const EdgeInsets.fromLTRB(16, 16, 16, 14),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(children: [
          const ArtPortrait(mood: ArtMood.idle, size: 52),
          const SizedBox(width: 12),
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(
                name.isEmpty ? A.t('welcome') : A.f('greet_hi', [A.safeName(name)]),
                maxLines: 2,
                overflow: TextOverflow.ellipsis,
                style: DS.h2,
              ),
              const SizedBox(height: 3),
              Text(
                A.t('art_sub'),
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: TextStyle(fontSize: 11.5, color: DS.fg3),
              ),
            ]),
          ),
        ]),
        const SizedBox(height: 12),
        Text(accountLabel, maxLines: 1, overflow: TextOverflow.ellipsis, style: DS.caption),
        const SizedBox(height: 10),
        Row(children: [
          Expanded(
            child: ArtButton(
              label: running ? A.t('running_op') : A.t('tm_title'),
              icon: running ? Icons.bolt_rounded : Icons.text_fields_rounded,
              onTap: () {
                HapticFeedback.selectionClick();
                Navigator.of(context).push(MaterialPageRoute(
                  builder: (_) => TextManagePage(account: app.active),
                ));
              },
            ),
          ),
          const SizedBox(width: 8),
          ArtPill(
            app.connState == 'ok' ? A.t('state_online') : A.t('state_offline_ok'),
            icon: app.connState == 'ok' ? Icons.wifi_rounded : Icons.wifi_off_rounded,
            color: app.connState == 'ok' ? DS.ok : DS.fg2,
          ),
        ]),
      ]),
    );
  }

  Widget _actions(Map<String, dynamic>? a) {
    return Row(children: [
      Expanded(
        child: GlassCard(
          padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 12),
          onTap: () => widget.onGo(3),
          child: Row(children: [
            Icon(Icons.campaign_rounded, size: 18, color: DS.fg2),
            const SizedBox(width: 9),
            Expanded(child: Text(A.t('messaging'), maxLines: 1, overflow: TextOverflow.ellipsis, style: DS.caption)),
          ]),
        ),
      ),
      const SizedBox(width: 8),
      Expanded(
        child: GlassCard(
          padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 12),
          onTap: () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => const ReportsPage())),
          child: Row(children: [
            Icon(Icons.insights_rounded, size: 18, color: DS.fg2),
            const SizedBox(width: 9),
            Expanded(child: Text(A.t('reports'), maxLines: 1, overflow: TextOverflow.ellipsis, style: DS.caption)),
          ]),
        ),
      ),
    ]);
  }

  Widget _kpi(String label, int value, IconData icon, VoidCallback onTap) {
    return GlassCard(
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 12),
      onTap: onTap,
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Icon(icon, size: 16, color: DS.fg3),
        const SizedBox(height: 7),
        AnimatedSwitcher(
          duration: const Duration(milliseconds: 220),
          child: Text(
            '$value',
            key: ValueKey('$label-$value'),
            style: const TextStyle(fontSize: 20, fontWeight: FontWeight.w800, height: 1.1),
          ),
        ),
        const SizedBox(height: 1),
        Text(label, maxLines: 1, overflow: TextOverflow.ellipsis, style: TextStyle(fontSize: 10.5, color: DS.fg3)),
      ]),
    );
  }

  Widget _label(String text) => Text(text, style: DS.micro);

  Widget _errorBox(String error) => Padding(
        padding: const EdgeInsets.only(bottom: 12),
        child: GlassCard(
          padding: const EdgeInsets.all(12),
          child: Row(children: [
            Icon(Icons.error_outline_rounded, size: 16, color: DS.err),
            const SizedBox(width: 8),
            Expanded(
              child: Text(error, maxLines: 3, overflow: TextOverflow.ellipsis,
                  style: TextStyle(fontSize: 11.5, color: DS.err, height: 1.35)),
            ),
            const SizedBox(width: 8),
            GestureDetector(
              onTap: app.boot,
              child: Text(A.t('retry'), style: TextStyle(fontSize: 11.5, fontWeight: FontWeight.w700, color: DS.err)),
            ),
          ]),
        ),
      );
}
