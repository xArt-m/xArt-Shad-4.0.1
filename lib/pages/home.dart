import 'package:flutter/material.dart';
import '../core/bridge.dart';
import '../core/i18n.dart';
import '../core/state.dart';
import '../core/theme.dart';
import '../widgets/common.dart';
import '../widgets/insights.dart';
import 'reports.dart';

/// Brand-new Prism / Liquid Glass Home Console (v5.0.0).
class HomePage extends StatelessWidget {
  final ValueChanged<int> onGo;
  const HomePage({super.key, required this.onGo});

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: app,
      builder: (context, _) {
        final p = GlassCfg.current;
        final a = app.activeInfo;
        final name = a == null ? 'بدون حساب فعال' : ((a['name'] ?? '').toString().isEmpty ? a['account'].toString() : a['name'].toString());
        final totalRaw = app.stats['total'] ?? (a == null ? 0 : (a['contacts'] ?? 0));
        final total = int.tryParse('$totalRaw') ?? 0;

        return PageScaffold(
          title: 'سلام، به xArt Shad خوش آمدی',
          subtitle: a == null ? 'برای شروع، یک حساب شاد اضافه کنید' : 'حساب فعال: $name',
          onRefresh: () async {
            await app.refreshAccounts();
            await app.checkConnection();
            await app.loadRecent();
            if (app.active.isNotEmpty) await app.loadContacts(refresh: true);
          },
          action: Pressable(
            onTap: () {
              app.checkConnection();
              app.loadRecent();
              app.refreshAccounts();
            },
            child: Container(
              width: 38,
              height: 38,
              decoration: BoxDecoration(
                color: p.primary.o(0.16),
                borderRadius: BorderRadius.circular(13),
                border: Border.all(color: p.accent.o(0.32)),
              ),
              child: Icon(Icons.sync_rounded, color: p.accent, size: 20),
            ),
          ),
          children: [
            // 1. Live 3-Column KPI Strip (always crisp & animated)
            Row(children: [
              Expanded(child: _kpiCard('مخاطبین', total, Icons.people_alt_rounded, p.accent, () => onGo(2))),
              const SizedBox(width: 10),
              Expanded(child: _kpiCard('حساب‌ها', app.accounts.length, Icons.manage_accounts_rounded, p.primary, () => onGo(1))),
              const SizedBox(width: 10),
              Expanded(child: _kpiCard('ارسال موفق', app.jobSent, Icons.send_rounded, C.ok, () => onGo(3))),
            ]),
            const SizedBox(height: 12),

            // 2. Smart Analytics Front-and-Center
            const InsightsCard(),
            const SizedBox(height: 12),

            // 3. Primary Quick Action Bar
            Glass(
              radius: 22,
              padding: const EdgeInsets.all(14),
              child: Row(children: [
                Expanded(
                  child: GradientButton(
                    label: a == null ? 'افزودن حساب' : 'همگام‌سازی مخاطبین',
                    icon: a == null ? Icons.person_add_alt_1_rounded : Icons.sync_rounded,
                    busy: app.contactsLoading,
                    colors: [p.primary, p.accent],
                    onPressed: a == null ? () => onGo(1) : () => app.loadContacts(refresh: true),
                  ),
                ),
                const SizedBox(width: 10),
                Pressable(
                  onTap: () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => const ReportsPage())),
                  child: Container(
                    width: 52,
                    height: 52,
                    decoration: BoxDecoration(
                      color: C.ok.o(0.14),
                      borderRadius: BorderRadius.circular(16),
                      border: Border.all(color: C.ok.o(0.35)),
                    ),
                    child: const Icon(Icons.bar_chart_rounded, color: C.ok, size: 22),
                  ),
                ),
              ]),
            ),
            const SizedBox(height: 12),

            // 4. Horizontal Accounts Switcher Pills
            if (app.accounts.isNotEmpty) ...[
              SizedBox(
                height: 44,
                child: ListView(scrollDirection: Axis.horizontal, children: [
                  for (final x in app.accounts)
                    Padding(
                      padding: const EdgeInsetsDirectional.only(end: 8),
                      child: Pressable(
                        onTap: () => app.setActive(x['account'] as String),
                        child: Container(
                          padding: const EdgeInsets.symmetric(horizontal: 12),
                          decoration: BoxDecoration(
                            borderRadius: BorderRadius.circular(14),
                            color: app.active == x['account'] ? p.primary.o(0.24) : Colors.white.o(0.06),
                            border: Border.all(color: app.active == x['account'] ? p.accent : Colors.white.o(0.12)),
                          ),
                          child: Row(mainAxisSize: MainAxisSize.min, children: [
                            Avatar(name: ((x['name'] ?? '').toString().isEmpty ? x['account'] : x['name']).toString(), size: 24),
                            const SizedBox(width: 8),
                            Text(
                              ((x['name'] ?? '').toString().isEmpty ? x['account'] : x['name']).toString(),
                              style: const TextStyle(fontSize: 12.5, fontWeight: FontWeight.w700),
                            ),
                          ]),
                        ),
                      ),
                    ),
                ]),
              ),
              const SizedBox(height: 12),
            ],

            // 5. Recent Activity Timeline (Prism grouped list)
            SectionTitle('فعالیت‌های اخیر'),
            if (app.recent.isEmpty)
              Glass(
                radius: 20,
                child: Row(children: [
                  Icon(Icons.history_rounded, color: p.accent, size: 20),
                  const SizedBox(width: 10),
                  Text('no_recent'.tr, style: const TextStyle(color: C.text2, fontSize: 12.5)),
                ]),
              )
            else
              Glass(
                radius: 20,
                padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 4),
                child: Column(children: [
                  for (var i = 0; i < app.recent.length; i++) ...[
                    Padding(
                      padding: const EdgeInsets.symmetric(vertical: 10),
                      child: Row(children: [
                        Container(
                          width: 28,
                          height: 28,
                          decoration: BoxDecoration(color: p.accent.o(0.14), borderRadius: BorderRadius.circular(9)),
                          child: Icon(Icons.bolt_rounded, size: 16, color: p.accent),
                        ),
                        const SizedBox(width: 10),
                        Expanded(
                          child: Directionality(
                            textDirection: TextDirection.ltr,
                            child: Text(app.recent[i], style: const TextStyle(fontSize: 12.5, color: C.text2), maxLines: 2, overflow: TextOverflow.ellipsis),
                          ),
                        ),
                      ]),
                    ),
                    if (i != app.recent.length - 1) Divider(height: 1, color: Colors.white.o(0.08)),
                  ],
                ]),
              ),
            const SizedBox(height: 12),

            // 6. Support Card
            Glass(
              radius: 20,
              onTap: openSupport,
              padding: const EdgeInsets.all(14),
              child: Row(children: [
                const Icon(Icons.support_agent_rounded, color: Color(0xFFFFC83D), size: 28),
                const SizedBox(width: 12),
                Expanded(
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Text('isl_support'.tr, style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 13.5)),
                    Text('isl_support_sub'.tr, style: const TextStyle(color: C.text2, fontSize: 11.5)),
                  ]),
                ),
                Icon(L10n.rtl ? Icons.chevron_left_rounded : Icons.chevron_right_rounded, color: C.text2),
              ]),
            ),
            if (app.bootError.isNotEmpty) ...[const SizedBox(height: 12), ErrorBox(app.bootError, onRetry: app.boot)],
          ],
        );
      },
    );
  }

  Widget _kpiCard(String label, int value, IconData icon, Color c, VoidCallback onTap) => Glass(
        radius: 20,
        onTap: onTap,
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 14),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Icon(icon, color: c, size: 19),
          const SizedBox(height: 8),
          CountUp(value, style: const TextStyle(fontSize: 21, fontWeight: FontWeight.w900)),
          const SizedBox(height: 2),
          Text(label, style: const TextStyle(color: C.text2, fontSize: 11), maxLines: 1, overflow: TextOverflow.ellipsis),
        ]),
      );
}
