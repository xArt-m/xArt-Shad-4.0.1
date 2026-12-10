import 'package:flutter/material.dart';
import '../core/i18n.dart';
import '../core/state.dart';
import '../core/theme.dart';
import '../widgets/common.dart';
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
        final connColor = app.connState == 'ok' ? C.ok : (app.connState == 'fail' ? C.err : C.warn);
        final connText = app.connState == 'ok' ? 'conn_ok'.tr : (app.connState == 'fail' ? 'conn_fail'.tr : 'conn_check'.tr);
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
            Glass(
              child: Row(children: [
                ClipRRect(borderRadius: BorderRadius.circular(16), child: Image.asset('assets/icon/logo.png', width: 58, height: 58)),
                const SizedBox(width: 14),
                Expanded(
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Text('active_account'.tr, style: const TextStyle(color: C.text2, fontSize: 12)),
                    const SizedBox(height: 3),
                    Text(a == null ? 'no_account'.tr : name, style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w800), maxLines: 1, overflow: TextOverflow.ellipsis),
                    if (a != null && (a['phone_mask'] ?? '').toString().isNotEmpty)
                      Directionality(textDirection: TextDirection.ltr, child: Text(a['phone_mask'].toString(), style: const TextStyle(color: C.text2, fontSize: 12))),
                  ]),
                ),
                Pill(connText, color: connColor, icon: Icons.circle),
              ]),
            ),
            const SizedBox(height: 12),
            GridView.count(
              crossAxisCount: 2,
              shrinkWrap: true,
              physics: const NeverScrollableScrollPhysics(),
              mainAxisSpacing: 12,
              crossAxisSpacing: 12,
              childAspectRatio: 1.45,
              children: [
                StatTile(icon: Icons.verified_user_rounded, label: 'connected_accounts'.tr, value: '${app.accounts.length}', color: C.blue),
                StatTile(icon: Icons.people_alt_rounded, label: 'contacts'.tr, value: '${app.stats['total'] ?? (a == null ? 0 : (a['contacts'] ?? 0))}', color: C.cyan),
                StatTile(icon: Icons.sync_rounded, label: 'last_sync'.tr, value: app.syncedAt.isEmpty ? 'never'.tr : app.syncedAt.substring(5, 16), color: C.purple),
                StatTile(
                  icon: Icons.send_rounded,
                  label: app.jobRunning ? 'sending'.tr : 'sent_ok'.tr,
                  value: app.job == null ? '0' : '${app.job!['ok'] ?? 0}',
                  color: C.ok,
                ),
              ],
            ),
            SectionTitle('quick'.tr),
            Wrap(spacing: 10, runSpacing: 10, children: [
              GlassButton(label: 'add_account'.tr, icon: Icons.person_add_alt_1_rounded, onPressed: () => onGo(1)),
              GlassButton(label: 'contacts'.tr, icon: Icons.people_alt_rounded, onPressed: () => onGo(2)),
              GlassButton(label: 'nav_msg'.tr, icon: Icons.forum_rounded, onPressed: () => onGo(3), color: C.purple),
              GlassButton(
                  label: 'reports'.tr,
                  icon: Icons.insights_rounded,
                  color: C.blue,
                  onPressed: () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => const ReportsPage()))),
            ]),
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
}
