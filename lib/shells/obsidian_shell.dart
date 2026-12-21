import 'dart:math' as math;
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

/// iOS Liquid Glass shell with pure black OLED canvas, subtle animated rain background,
/// compact Dynamic Island pill, and thin floating glass dock.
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
      backgroundColor: Colors.black,
      extendBody: true,
      body: Stack(children: [
        const Positioned.fill(child: _RainBackground()),
        Positioned.fill(
          child: IndexedStack(index: _tab, children: [
            _ObsidianHome(onGo: _go),
            const AccountsPage(),
            const ContactsPage(),
            const MessagingPage(),
            const SettingsPage(),
          ]),
        ),
        // iOS Dynamic Island pill
        SafeArea(
          bottom: false,
          child: Align(
            alignment: Alignment.topCenter,
            child: Padding(
              padding: const EdgeInsets.only(top: 6),
              child: ListenableBuilder(
                listenable: app,
                builder: (context, _) {
                  final ok = app.connState == 'ok';
                  final fail = app.connState == 'fail';
                  final dot = app.jobRunning ? C.cyan : (ok ? const Color(0xFF34D399) : (fail ? const Color(0xFFFF453A) : const Color(0xFFFBBF24)));
                  final text = app.jobRunning
                      ? '${app.jobSent} / ${app.jobTotal}'
                      : (ok ? 'Connected' : (fail ? 'Offline' : 'Connecting'));
                  return GestureDetector(
                    onTap: () => app.checkConnection(),
                    child: AnimatedContainer(
                      duration: const Duration(milliseconds: 280),
                      curve: Curves.easeOutCubic,
                      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 6),
                      decoration: BoxDecoration(
                        color: const Color(0xFF0A0A0C),
                        borderRadius: BorderRadius.circular(20),
                        border: Border.all(color: Colors.white.o(0.16), width: 0.8),
                        boxShadow: [BoxShadow(color: dot.o(0.22), blurRadius: 16, spreadRadius: -4)],
                      ),
                      child: Row(mainAxisSize: MainAxisSize.min, children: [
                        Container(width: 7, height: 7, decoration: BoxDecoration(shape: BoxShape.circle, color: dot)),
                        const SizedBox(width: 8),
                        Text(text, style: const TextStyle(color: Colors.white, fontSize: 11.5, fontWeight: FontWeight.w700)),
                      ]),
                    ),
                  );
                },
              ),
            ),
          ),
        ),
      ]),
      bottomNavigationBar: Padding(
        padding: EdgeInsets.fromLTRB(26, 0, 26, 12 + bottom),
        child: Container(
          height: 54,
          decoration: BoxDecoration(
            color: const Color(0xCC121216),
            borderRadius: BorderRadius.circular(28),
            border: Border.all(color: Colors.white.o(0.14), width: 0.9),
          ),
          child: Row(children: [
            _navIcon(0, Icons.home_outlined, Icons.home_rounded),
            _navIcon(1, Icons.person_outline_rounded, Icons.person_rounded),
            _navIcon(2, Icons.group_outlined, Icons.group_rounded),
            _navIcon(3, Icons.chat_bubble_outline_rounded, Icons.chat_bubble_rounded),
            _navIcon(4, Icons.tune_rounded, Icons.tune_rounded),
          ]),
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
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            AnimatedScale(
              duration: const Duration(milliseconds: 220),
              curve: Curves.easeOutBack,
              scale: active ? 1.14 : 1.0,
              child: Icon(active ? on : off, size: 22, color: active ? Colors.white : const Color(0xFF71717A)),
            ),
            const SizedBox(height: 3),
            AnimatedContainer(
              duration: const Duration(milliseconds: 200),
              width: active ? 14 : 0,
              height: 2,
              decoration: BoxDecoration(color: Colors.white, borderRadius: BorderRadius.circular(2)),
            ),
          ]),
        ),
      ),
    );
  }
}

/// Pure black canvas with subtle animated rain streaks.
class _RainBackground extends StatefulWidget {
  const _RainBackground();
  @override
  State<_RainBackground> createState() => _RainBackgroundState();
}

class _RainBackgroundState extends State<_RainBackground> with SingleTickerProviderStateMixin {
  late final AnimationController _c = AnimationController(vsync: this, duration: const Duration(seconds: 4))..repeat();

  @override
  void dispose() {
    _c.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return ValueListenableBuilder<bool>(
      valueListenable: GlassCfg.liteMode,
      builder: (context, lite, _) {
        if (lite) return const ColoredBox(color: Colors.black);
        return ColoredBox(
          color: Colors.black,
          child: RepaintBoundary(
            child: AnimatedBuilder(
              animation: _c,
              builder: (context, _) => CustomPaint(painter: _RainPainter(_c.value)),
            ),
          ),
        );
      },
    );
  }
}

class _RainPainter extends CustomPainter {
  final double t;
  const _RainPainter(this.t);

  @override
  void paint(Canvas canvas, Size size) {
    final p = Paint()
      ..strokeWidth = 1.0
      ..strokeCap = StrokeCap.round;
    final rng = math.Random(42);
    for (var i = 0; i < 36; i++) {
      final x = rng.nextDouble() * size.width;
      final speed = 0.6 + rng.nextDouble() * 1.4;
      final len = 18.0 + rng.nextDouble() * 34.0;
      final phase = (rng.nextDouble() + t * speed) % 1.0;
      final y = phase * (size.height + len) - len;
      p.color = Colors.white.withValues(alpha: 0.04 + rng.nextDouble() * 0.07);
      canvas.drawLine(Offset(x, y), Offset(x - 2, y + len), p);
    }
  }

  @override
  bool shouldRepaint(covariant _RainPainter old) => old.t != t;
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

        return SafeArea(
          bottom: false,
          child: ListView(
            padding: const EdgeInsets.fromLTRB(22, 46, 22, 110),
            children: [
              Row(children: [
                const Text('xArt', style: TextStyle(color: Colors.white, fontSize: 22, fontWeight: FontWeight.w800, letterSpacing: -0.5)),
                const SizedBox(width: 6),
                Container(
                  padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 2),
                  decoration: BoxDecoration(color: Colors.white.o(0.10), borderRadius: BorderRadius.circular(6)),
                  child: const Text('iOS', style: TextStyle(color: Color(0xFFD4D4D8), fontSize: 10.5, fontWeight: FontWeight.w700)),
                ),
                const Spacer(),
                Text(
                  '${app.accounts.length} accounts',
                  style: const TextStyle(color: Color(0xFFA1A1AA), fontSize: 12.5, fontWeight: FontWeight.w600),
                ),
              ]),
              const SizedBox(height: 24),
              const Text('TOTAL CONTACTS', style: TextStyle(color: Color(0xFF71717A), fontSize: 11, fontWeight: FontWeight.w700, letterSpacing: 1.2)),
              const SizedBox(height: 4),
              CountUp(total, style: const TextStyle(color: Colors.white, fontSize: 48, fontWeight: FontWeight.w800, height: 1.0, letterSpacing: -1.5)),
              const SizedBox(height: 20),
              const InsightsCard(),
              const SizedBox(height: 18),
              Container(
                decoration: BoxDecoration(
                  color: Colors.white.o(0.05),
                  borderRadius: BorderRadius.circular(22),
                  border: Border.all(color: Colors.white.o(0.12)),
                ),
                child: Column(children: [
                  _actionRow(Icons.send_rounded, 'Smart Broadcast', 'Send to grouped or inactive contacts', () => onGo(3)),
                  Divider(height: 1, indent: 52, color: Colors.white.o(0.08)),
                  _actionRow(Icons.group_work_rounded, 'Interaction Groups', 'Filter active, offline, and unverified', () => onGo(2)),
                  Divider(height: 1, indent: 52, color: Colors.white.o(0.08)),
                  _actionRow(Icons.manage_accounts_rounded, 'Accounts & Sessions', 'Manage connected Shad accounts', () => onGo(1)),
                  Divider(height: 1, indent: 52, color: Colors.white.o(0.08)),
                  _actionRow(Icons.bar_chart_rounded, 'Reports', 'View campaign history and stats', () {
                    Navigator.of(context).push(MaterialPageRoute(builder: (_) => const ReportsPage()));
                  }),
                ]),
              ),
              const SizedBox(height: 16),
              Pressable(
                onTap: a == null ? () => onGo(1) : () => app.loadContacts(refresh: true),
                child: Container(
                  height: 48,
                  decoration: BoxDecoration(color: Colors.white, borderRadius: BorderRadius.circular(14)),
                  child: Center(
                    child: Text(
                      a == null ? 'Add Shad Account' : (app.contactsLoading ? 'Syncing...' : 'Sync Contacts Now'),
                      style: const TextStyle(color: Colors.black, fontSize: 14, fontWeight: FontWeight.w700),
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
        borderRadius: BorderRadius.circular(20),
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 14),
          child: Row(children: [
            Icon(icon, color: Colors.white, size: 20),
            const SizedBox(width: 14),
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(title, style: const TextStyle(color: Colors.white, fontSize: 14, fontWeight: FontWeight.w600)),
                Text(sub, style: const TextStyle(color: Color(0xFF8E8E93), fontSize: 12)),
              ]),
            ),
            Icon(L10n.rtl ? Icons.chevron_left_rounded : Icons.chevron_right_rounded, color: const Color(0xFF52525B), size: 20),
          ]),
        ),
      );
}
