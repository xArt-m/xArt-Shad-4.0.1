import 'package:flutter/material.dart';
import '../core/bridge.dart';
import '../core/i18n.dart';
import '../core/state.dart';
import '../core/theme.dart';
import '../widgets/common.dart';
import '../widgets/insights.dart';
import 'reports.dart';

class HomePage extends StatelessWidget {
  final ValueChanged<int> onGo;
  const HomePage({super.key, required this.onGo});

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: app,
      builder: (context, _) {
        final a = app.activeInfo;
        final name = a == null ? '' : ((a['name'] ?? '').toString().isEmpty ? a['account'].toString() : a['name'].toString());
        final total = app.stats['total'] ?? (a == null ? 0 : (a['contacts'] ?? 0));
        return PageScaffold(
          title: 'welcome'.tr,
          subtitle: 'welcome_sub'.tr,
          onRefresh: () async {
            await app.refreshAccounts();
            await app.checkConnection();
            await app.loadRecent();
            if (app.active.isNotEmpty) await app.loadContacts(refresh: true);
          },
          action: IconButton(
            tooltip: 'refresh'.tr,
            onPressed: () {
              app.checkConnection();
              app.loadRecent();
              app.refreshAccounts();
            },
            icon: const Icon(Icons.refresh_rounded, color: C.cyan),
          ),
          children: [
            // accounts row (like "stories")
            SizedBox(
              height: 92,
              child: ListView(scrollDirection: Axis.horizontal, children: [
                _storyItem(label: 'add_account'.tr, onTap: () => onGo(2), child: const Icon(Icons.add_rounded, size: 28)),
                for (final x in app.accounts)
                  _storyItem(
                    label: ((x['name'] ?? '').toString().isEmpty ? x['account'] : x['name']).toString(),
                    ring: app.active == x['account'],
                    onTap: () => app.setActive(x['account'] as String),
                    child: Avatar(name: ((x['name'] ?? '').toString().isEmpty ? x['account'] : x['name']).toString(), size: 54),
                  ),
              ]),
            ),
            const SizedBox(height: 12),
            // hero
            ClipRRect(
              borderRadius: BorderRadius.circular(26),
              child: Container(
                padding: const EdgeInsets.all(20),
                decoration: BoxDecoration(
                  borderRadius: BorderRadius.circular(26),
                  border: Border.all(color: C.blue.o(0.35)),
                  gradient: RadialGradient(center: const Alignment(0.9, -0.9), radius: 1.5, colors: [C.blue.o(0.55), const Color(0xFF0A1226), const Color(0xFF05080F)]),
                ),
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text(a == null ? 'no_account'.tr : name, style: const TextStyle(fontSize: 22, fontWeight: FontWeight.w900)),
                  const SizedBox(height: 4),
                  Text('explore_sub'.tr, style: const TextStyle(color: C.text2, fontSize: 13)),
                  const SizedBox(height: 16),
                  Row(children: [
                    _num(int.tryParse('$total') ?? 0, 'contacts'.tr),
                    const SizedBox(width: 22),
                    _num(app.accounts.length, 'isl_accounts'.tr),
                    const SizedBox(width: 22),
                    _num(app.job == null ? 0 : (app.job!['ok'] ?? 0) as int, 'sent_ok'.tr),
                  ]),
                  const SizedBox(height: 18),
                  Align(
                    alignment: AlignmentDirectional.centerEnd,
                    child: SizedBox(
                      width: 200,
                      child: GradientButton(
                        label: 'isl_sync'.tr,
                        icon: Icons.sync_rounded,
                        busy: app.contactsLoading,
                        onPressed: app.active.isEmpty ? null : () => app.loadContacts(refresh: true),
                      ),
                    ),
                  ),
                  if (app.syncedAt.isNotEmpty)
                    Padding(padding: const EdgeInsets.only(top: 8), child: Text('${'last_sync'.tr}: ${app.syncedAt.substring(0, 16)}', style: const TextStyle(color: C.text2, fontSize: 11.5))),
                ]),
              ),
            ),
            const SizedBox(height: 12),
            const InsightsCard(),
            const SizedBox(height: 12),
            GridView.count(
              crossAxisCount: 2,
              shrinkWrap: true,
              physics: const NeverScrollableScrollPhysics(),
              mainAxisSpacing: 12,
              crossAxisSpacing: 12,
              childAspectRatio: 2.0,
              children: [
                _tile(Icons.manage_accounts_rounded, 'nav_accounts'.tr, C.blue, () => onGo(2)),
                _tile(Icons.people_alt_rounded, 'contacts'.tr, C.cyan, () => onGo(3)),
                _tile(Icons.forum_rounded, 'nav_msg'.tr, C.purple, () => onGo(4)),
                _tile(Icons.auto_awesome_rounded, 'nav_ai'.tr, C.cyan, () => onGo(1)),
                _tile(Icons.insights_rounded, 'reports'.tr, C.ok, () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => const ReportsPage()))),
              ],
            ),
            const SizedBox(height: 12),
            Glass(
              onTap: openSupport,
              padding: const EdgeInsets.all(14),
              child: Row(children: [
                const Icon(Icons.workspace_premium_rounded, color: Color(0xFFFFC83D), size: 34),
                const SizedBox(width: 12),
                Expanded(
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Text('isl_support'.tr, style: const TextStyle(fontWeight: FontWeight.w800)),
                    Text('isl_support_sub'.tr, style: const TextStyle(color: C.text2, fontSize: 12)),
                  ]),
                ),
                Icon(L10n.rtl ? Icons.chevron_left_rounded : Icons.chevron_right_rounded, color: C.text2),
              ]),
            ),
            SectionTitle('recent'.tr),
            if (app.recent.isEmpty)
              Glass(child: Text('no_recent'.tr, style: const TextStyle(color: C.text2)))
            else
              Glass(
                padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 6),
                child: Column(children: [
                  for (final r in app.recent)
                    Padding(
                      padding: const EdgeInsets.symmetric(vertical: 8),
                      child: Row(children: [
                        const Icon(Icons.bolt_rounded, size: 16, color: C.cyan),
                        const SizedBox(width: 8),
                        Expanded(child: Directionality(textDirection: TextDirection.ltr, child: Text(r, style: const TextStyle(fontSize: 12.5, color: C.text2), maxLines: 2, overflow: TextOverflow.ellipsis))),
                      ]),
                    ),
                ]),
              ),
            if (app.bootError.isNotEmpty) ...[const SizedBox(height: 12), ErrorBox(app.bootError, onRetry: app.boot)],
          ],
        );
      },
    );
  }

  Widget _num(int v, String l) => Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        CountUp(v, style: const TextStyle(fontSize: 24, fontWeight: FontWeight.w900)),
        Text(l, style: const TextStyle(color: C.text2, fontSize: 11.5)),
      ]);

  Widget _tile(IconData i, String t, Color c, VoidCallback f) => Glass(
        onTap: f,
        padding: const EdgeInsets.symmetric(horizontal: 14),
        child: Row(children: [
          Container(
            padding: const EdgeInsets.all(9),
            decoration: BoxDecoration(color: c.o(0.16), borderRadius: BorderRadius.circular(14)),
            child: Icon(i, color: c, size: 22),
          ),
          const SizedBox(width: 10),
          Expanded(child: Text(t, style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 13.5), maxLines: 2, overflow: TextOverflow.ellipsis)),
        ]),
      );

  Widget _storyItem({required Widget child, required String label, required VoidCallback onTap, bool ring = false}) => Padding(
        padding: const EdgeInsetsDirectional.only(end: 14),
        child: GestureDetector(
          onTap: onTap,
          child: SizedBox(
            width: 66,
            child: Column(children: [
              Container(
                width: 64,
                height: 64,
                alignment: Alignment.center,
                decoration: BoxDecoration(
                  shape: BoxShape.circle,
                  color: Colors.white.o(0.06),
                  border: Border.all(color: ring ? C.blue : Colors.white.o(0.18), width: ring ? 2.4 : 1),
                  boxShadow: ring ? [BoxShadow(color: C.blue.o(0.5), blurRadius: 14)] : null,
                ),
                child: child,
              ),
              const SizedBox(height: 5),
              Text(label, style: const TextStyle(fontSize: 11, color: C.text2), maxLines: 1, overflow: TextOverflow.ellipsis),
            ]),
          ),
        ),
      );
}
