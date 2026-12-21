import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import '../core/i18n.dart';
import '../core/state.dart';
import '../core/theme.dart';
import '../pages/accounts.dart';
import '../pages/contacts.dart';
import '../pages/messaging.dart';
import '../pages/reports.dart';
import '../pages/settings.dart';
import '../widgets/common.dart';
import '../widgets/insights.dart';

/// Completely separate, ultra-minimalist Obsidian shell inspired by Linear & Apple Wallet.
/// Matte #09090B canvas, generous whitespace, hairline borders, and thin icon dock.
class ObsidianShell extends StatefulWidget {
  const ObsidianShell({super.key});
  @override
  State<ObsidianShell> createState() => _ObsidianShellState();
}

class _ObsidianShellState extends State<ObsidianShell> {
  int _tab = 0;

  void _go(int i) {
    if (i == _tab) return;
    HapticFeedback.selectionClick();
    setState(() => _tab = i);
  }

  @override
  Widget build(BuildContext context) {
    final bottom = MediaQuery.of(context).padding.bottom;
    return Scaffold(
      backgroundColor: const Color(0xFF09090B),
      extendBody: true,
      body: IndexedStack(index: _tab, children: [
        _ObsidianHome(onGo: _go),
        const AccountsPage(),
        const ContactsPage(),
        const MessagingPage(),
        const SettingsPage(),
      ]),
      bottomNavigationBar: Padding(
        padding: EdgeInsets.fromLTRB(28, 0, 28, 12 + bottom),
        child: Container(
          height: 54,
          decoration: BoxDecoration(
            color: const Color(0xE8141417),
            borderRadius: BorderRadius.circular(28),
            border: Border.all(color: Colors.white.o(0.10), width: 0.8),
          ),
          child: Row(
            children: [
              _navIcon(0, Icons.home_outlined, Icons.home_rounded),
              _navIcon(1, Icons.person_outline_rounded, Icons.person_rounded),
              _navIcon(2, Icons.group_outlined, Icons.group_rounded),
              _navIcon(3, Icons.chat_bubble_outline_rounded, Icons.chat_bubble_rounded),
              _navIcon(4, Icons.tune_rounded, Icons.tune_rounded),
            ],
          ),
        ),
      ),
    );
  }

  Widget _navIcon(int i, IconData off, IconData on) {
    final active = _tab == i;
    return Expanded(
      child: GestureDetector(
        behavior: HitTestBehavior.opaque,
        onTap: () => _go(i),
        child: Center(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              AnimatedScale(
                duration: const Duration(milliseconds: 220),
                curve: Curves.easeOutBack,
                scale: active ? 1.12 : 1.0,
                child: Icon(active ? on : off, size: 22, color: active ? Colors.white : const Color(0xFF71717A)),
              ),
              const SizedBox(height: 3),
              AnimatedContainer(
                duration: const Duration(milliseconds: 200),
                width: active ? 14 : 0,
                height: 2,
                decoration: BoxDecoration(color: Colors.white, borderRadius: BorderRadius.circular(2)),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _ObsidianHome extends StatelessWidget {
  final ValueChanged<int> onGo;
  const _ObsidianHome({required this.onGo});

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: app,
      builder: (context, _) {
        final a = app.activeInfo;
        final totalRaw = app.stats['total'] ?? (a == null ? 0 : (a['contacts'] ?? 0));
        final total = int.tryParse('$totalRaw') ?? 0;
        final connColor = app.connState == 'ok' ? const Color(0xFF34D399) : (app.connState == 'fail' ? const Color(0xFFFF453A) : const Color(0xFFFBBF24));

        return SafeArea(
          bottom: false,
          child: ListView(
            padding: const EdgeInsets.fromLTRB(22, 16, 22, 110),
            children: [
              // Minimal top header
              Row(children: [
                const Text('xArt', style: TextStyle(color: Colors.white, fontSize: 22, fontWeight: FontWeight.w800, letterSpacing: -0.5)),
                const SizedBox(width: 6),
                Container(
                  padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 2),
                  decoration: BoxDecoration(color: Colors.white.o(0.08), borderRadius: BorderRadius.circular(6)),
                  child: const Text('5.0', style: TextStyle(color: Color(0xFFA1A1AA), fontSize: 10.5, fontWeight: FontWeight.w700)),
                ),
                const Spacer(),
                GestureDetector(
                  onTap: () => app.checkConnection(),
                  child: Container(
                    padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
                    decoration: BoxDecoration(
                      color: const Color(0xFF141417),
                      borderRadius: BorderRadius.circular(20),
                      border: Border.all(color: Colors.white.o(0.08)),
                    ),
                    child: Row(mainAxisSize: MainAxisSize.min, children: [
                      Container(width: 7, height: 7, decoration: BoxDecoration(shape: BoxShape.circle, color: connColor)),
                      const SizedBox(width: 6),
                      Text(
                        app.connState == 'ok' ? 'Connected' : (app.connState == 'fail' ? 'Offline' : 'Syncing'),
                        style: const TextStyle(color: Color(0xFFD4D4D8), fontSize: 11.5, fontWeight: FontWeight.w600),
                      ),
                    ]),
                  ),
                ),
              ]),
              const SizedBox(height: 30),

              // Hero single metric
              const Text('TOTAL CONTACTS', style: TextStyle(color: Color(0xFF71717A), fontSize: 11, fontWeight: FontWeight.w700, letterSpacing: 1.2)),
              const SizedBox(height: 4),
              Row(crossAxisAlignment: CrossAxisAlignment.end, children: [
                CountUp(total, style: const TextStyle(color: Colors.white, fontSize: 48, fontWeight: FontWeight.w800, height: 1.0, letterSpacing: -1.5)),
                const Spacer(),
                Text(
                  '${app.accounts.length} accounts',
                  style: const TextStyle(color: Color(0xFFA1A1AA), fontSize: 13, fontWeight: FontWeight.w500),
                ),
              ]),
              if (app.jobRunning) ...[
                const SizedBox(height: 12),
                Container(
                  padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
                  decoration: BoxDecoration(color: const Color(0xFF141417), borderRadius: BorderRadius.circular(14), border: Border.all(color: Colors.white.o(0.08))),
                  child: Row(children: [
                    const SizedBox(width: 14, height: 14, child: CircularProgressIndicator(strokeWidth: 1.8, color: Colors.white)),
                    const SizedBox(width: 10),
                    Text('Sending live: ${app.jobSent} / ${app.jobTotal}', style: const TextStyle(color: Colors.white, fontSize: 12.5, fontWeight: FontWeight.w600)),
                  ]),
                ),
              ],
              const SizedBox(height: 22),

              // Smart Analytics Card
              const InsightsCard(),
              const SizedBox(height: 20),

              // Clean grouped actions (Apple Wallet / Linear style)
              Container(
                decoration: BoxDecoration(
                  color: const Color(0xFF111114),
                  borderRadius: BorderRadius.circular(20),
                  border: Border.all(color: Colors.white.o(0.08)),
                ),
                child: Column(children: [
                  _actionRow(Icons.send_rounded, 'Smart Broadcast', 'Send to grouped or inactive contacts', () => onGo(3)),
                  Divider(height: 1, indent: 52, color: Colors.white.o(0.06)),
                  _actionRow(Icons.group_work_rounded, 'Interaction Groups', 'Filter active, offline, and unverified', () => onGo(2)),
                  Divider(height: 1, indent: 52, color: Colors.white.o(0.06)),
                  _actionRow(Icons.manage_accounts_rounded, 'Accounts & Sessions', 'Manage connected Shad accounts', () => onGo(1)),
                  Divider(height: 1, indent: 52, color: Colors.white.o(0.06)),
                  _actionRow(Icons.bar_chart_rounded, 'Reports', 'View campaign history and stats', () {
                    Navigator.of(context).push(MaterialPageRoute(builder: (_) => const ReportsPage()));
                  }),
                ]),
              ),
              const SizedBox(height: 16),

              // Subtle sync button
              Pressable(
                onTap: a == null ? () => onGo(1) : () => app.loadContacts(refresh: true),
                child: Container(
                  height: 48,
                  decoration: BoxDecoration(
                    color: Colors.white,
                    borderRadius: BorderRadius.circular(14),
                  ),
                  child: Center(
                    child: Text(
                      a == null ? 'Add Shad Account' : (app.contactsLoading ? 'Syncing...' : 'Sync Contacts Now'),
                      style: const TextStyle(color: Color(0xFF09090B), fontSize: 14, fontWeight: FontWeight.w700),
                    ),
                  ),
                ),
              ),
            ],
          ),
        );
      },
    );
  }

  Widget _actionRow(IconData icon, String title, String sub, VoidCallback onTap) => InkWell(
        onTap: onTap,
        borderRadius: BorderRadius.circular(18),
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 14),
          child: Row(children: [
            Icon(icon, color: Colors.white, size: 20),
            const SizedBox(width: 14),
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(title, style: const TextStyle(color: Colors.white, fontSize: 14, fontWeight: FontWeight.w600)),
                Text(sub, style: const TextStyle(color: Color(0xFF71717A), fontSize: 12)),
              ]),
            ),
            Icon(L10n.rtl ? Icons.chevron_left_rounded : Icons.chevron_right_rounded, color: const Color(0xFF52525B), size: 20),
          ]),
        ),
      );
}
