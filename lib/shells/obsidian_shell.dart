import 'dart:math' as math;
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import '../ai/ai_chat_page.dart';
import '../core/i18n.dart';
import '../core/state.dart';
import '../core/theme.dart' show AppThemes, GlassCfg, buildTheme;
import '../design_system/ds.dart';
import '../localization/art_strings.dart';
import '../pages/accounts.dart';
import '../pages/contacts.dart';
import '../pages/messaging.dart';
import '../pages/reports.dart';
import '../settings/art_settings_page.dart';
import '../widgets/common.dart';
import '../widgets/insights.dart';
import '../widgets/island.dart';

/// iOS Liquid Glass shell: pure black OLED canvas, compact Dynamic Island,
/// and a thin floating dock with a dedicated **AI** tab for Art.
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

  void _openSettings() {
    Navigator.of(context).push(MaterialPageRoute(
      builder: (_) => ArtSettingsPage(onOpenAi: () {
        Navigator.of(context).pop();
        _go(4);
      }),
    ));
  }

  @override
  Widget build(BuildContext context) {
    final bottom = MediaQuery.of(context).padding.bottom;
    final light = DS.light;
    return Scaffold(
      backgroundColor: DS.bg,
      extendBody: true,
      body: Stack(children: [
        Positioned.fill(child: light ? const ColoredBox(color: Color(0xFFF2F3F7)) : const _RainBackground()),
        Positioned.fill(
          child: IndexedStack(index: _tab, children: [
            _ObsidianHome(onGo: _go, onSettings: _openSettings),
            // Dense console pages keep a fixed dark surface in both themes so
            // logs and tables stay readable; rebuilt surfaces follow Light/Dark.
            _console(const AccountsPage()),
            _console(const ContactsPage()),
            _console(const MessagingPage()),
            const ArtChatPage(),
          ]),
        ),
        // HyperIsland: real status center (connection, active job, limits, AI)
        SafeArea(
          bottom: false,
          child: Align(
            alignment: Alignment.topCenter,
            child: Padding(
              padding: const EdgeInsets.only(top: 6),
              child: IslandBar(onAddAccount: () => _go(1)),
            ),
          ),
        ),
        if (_tab != 4)
          Positioned(
            top: MediaQuery.of(context).padding.top + 8,
            right: 16,
            child: _settingsButton(),
          ),
      ]),
      bottomNavigationBar: Padding(
        padding: EdgeInsets.fromLTRB(18, 0, 18, 12 + bottom),
        child: Container(
          height: 56,
          decoration: BoxDecoration(
            color: light ? const Color(0xE6FFFFFF) : const Color(0xCC101014),
            borderRadius: BorderRadius.circular(28),
            border: Border.all(color: light ? const Color(0x18000000) : const Color(0x24FFFFFF), width: 0.9),
            boxShadow: DS.softShadow,
          ),
          child: Row(children: [
            _navIcon(0, Icons.circle_outlined, Icons.circle, A.t('home')),
            _navIcon(1, Icons.person_outline_rounded, Icons.person_rounded, A.t('accounts')),
            _navIcon(2, Icons.group_outlined, Icons.group_rounded, A.t('contacts')),
            _navIcon(3, Icons.send_outlined, Icons.send_rounded, A.t('messages')),
            _aiTab(),
          ]),
        ),
      ),
    );
  }

  Widget _console(Widget child) => DS.light
      ? ColoredBox(
          color: const Color(0xFF05070C),
          child: Theme(data: buildTheme(AppThemes.byId('obsidian')), child: child),
        )
      : child;

  Widget _settingsButton() {
    return GestureDetector(
      onTap: _openSettings,
      child: Container(
        width: 34,
        height: 34,
        decoration: BoxDecoration(
          color: DS.light ? Colors.white : const Color(0xFF141418),
          shape: BoxShape.circle,
          border: Border.all(color: DS.line),
        ),
        child: Icon(Icons.tune_rounded, size: 17, color: DS.fg2),
      ),
    );
  }

  Widget _navIcon(int i, IconData off, IconData on, String label) {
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
              scale: active ? 1.12 : 1.0,
              child: Icon(active ? on : off, size: 21, color: active ? DS.fg : DS.fg3),
            ),
            const SizedBox(height: 3),
            AnimatedContainer(
              duration: const Duration(milliseconds: 200),
              width: active ? 12 : 0,
              height: 2,
              decoration: BoxDecoration(color: DS.fg, borderRadius: BorderRadius.circular(2)),
            ),
          ]),
        ),
      ),
    );
  }

  /// The AI tab is visually distinct: Art's own avatar, never a generic icon.
  Widget _aiTab() {
    final active = _tab == 4;
    return Expanded(
      child: GestureDetector(
        behavior: HitTestBehavior.opaque,
        onTap: () => _go(4),
        child: Center(
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            AnimatedScale(
              duration: const Duration(milliseconds: 240),
              curve: Curves.easeOutBack,
              scale: active ? 1.10 : 1.0,
              child: ArtAvatar(size: 24, speaking: active),
            ),
            const SizedBox(height: 2),
            Text(
              A.t('ai'),
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: TextStyle(
                fontSize: 8.5,
                fontWeight: FontWeight.w800,
                letterSpacing: 0.4,
                color: active ? DS.fg : DS.fg3,
              ),
            ),
          ]),
        ),
      ),
    );
  }
}

/// Pure black canvas with subtle animated rain streaks (dark theme only).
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
  final VoidCallback onSettings;
  const _ObsidianHome({required this.onGo, required this.onSettings});

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: app,
      builder: (context, _) {
        final a = app.activeInfo;
        final totalRaw = app.stats['total'] ?? (a == null ? 0 : (a['contacts'] ?? 0));
        final total = int.tryParse('$totalRaw') ?? 0;
        final name = app.userName;

        return SafeArea(
          bottom: false,
          child: ListView(
            padding: const EdgeInsets.fromLTRB(22, 54, 22, 118),
            children: [
              Row(children: [
                const Text('xArt', style: TextStyle(fontSize: 22, fontWeight: FontWeight.w800, letterSpacing: -0.5)),
                const SizedBox(width: 6),
                Container(
                  padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 2),
                  decoration: BoxDecoration(color: DS.fg.withValues(alpha: 0.08), borderRadius: BorderRadius.circular(6)),
                  child: Text(name.isEmpty ? 'AI' : name,
                      style: TextStyle(fontSize: 10.5, fontWeight: FontWeight.w700, color: DS.fg2)),
                ),
                const Spacer(),
              ]),
              const SizedBox(height: 22),
              // Art greets the user on the home screen: one small bubble.
              GestureDetector(
                onTap: () => onGo(4),
                child: GlassCard(
                  padding: const EdgeInsets.all(14),
                  child: Row(children: [
                    const ArtAvatar(size: 38, speaking: true),
                    const SizedBox(width: 12),
                    Expanded(
                      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                        Text(
                          name.isEmpty ? A.t('art') : A.f('welcome_home', [name]),
                          style: TextStyle(fontSize: 13.5, fontWeight: FontWeight.w700, color: DS.fg),
                          maxLines: 2,
                        ),
                        const SizedBox(height: 2),
                        Text(A.t('ask_hint'), style: DS.caption, maxLines: 1, overflow: TextOverflow.ellipsis),
                      ]),
                    ),
                    Icon(Icons.arrow_forward_ios_rounded, size: 13, color: DS.fg3),
                  ]),
                ),
              ),
              const SizedBox(height: 22),
              Text(A.t('contacts').toUpperCase(), style: DS.micro),
              const SizedBox(height: 4),
              Text('$total', style: TextStyle(fontSize: 46, fontWeight: FontWeight.w800, height: 1.0, letterSpacing: -1.5, color: DS.fg)),
              const SizedBox(height: 18),
              const InsightsCard(),
              const SizedBox(height: 18),
              GlassCard(
                padding: EdgeInsets.zero,
                child: Column(children: [
                  _actionRow(Icons.send_rounded, A.t('messages'), A.t('campaign_settings'), () => onGo(3)),
                  const ArtDivider(indent: 52),
                  _actionRow(Icons.group_work_rounded, A.t('contacts'), A.t('g3'), () => onGo(2)),
                  const ArtDivider(indent: 52),
                  _actionRow(Icons.manage_accounts_rounded, A.t('accounts'), A.t('g2'), () => onGo(1)),
                  const ArtDivider(indent: 52),
                  _actionRow(Icons.bar_chart_rounded, A.t('details'), A.t('summary'), () {
                    Navigator.of(context).push(MaterialPageRoute(builder: (_) => const ReportsPage()));
                  }),
                  const ArtDivider(indent: 52),
                  _actionRow(Icons.tune_rounded, A.t('settings'), A.t('appearance'), onSettings),
                ]),
              ),
              const SizedBox(height: 16),
              ArtButton(
                label: a == null ? A.t('accounts') : (app.contactsLoading ? A.t('working') : A.t('contacts')),
                icon: a == null ? Icons.person_add_alt_1_rounded : Icons.sync_rounded,
                onTap: a == null ? () => onGo(1) : () => app.loadContacts(refresh: true),
              ),
            ],
          ),
        );
      },
    );
  }

  Widget _actionRow(IconData icon, String title, String sub, VoidCallback onTap) => GestureDetector(
        behavior: HitTestBehavior.opaque,
        onTap: onTap,
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 14),
          child: Row(children: [
            Icon(icon, color: DS.fg, size: 20),
            const SizedBox(width: 14),
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(title, style: TextStyle(color: DS.fg, fontSize: 14, fontWeight: FontWeight.w600)),
                Text(sub, style: DS.caption, maxLines: 1, overflow: TextOverflow.ellipsis),
              ]),
            ),
            Icon(
              L10n.rtl ? Icons.chevron_left_rounded : Icons.chevron_right_rounded,
              color: DS.fg3,
              size: 20,
            ),
          ]),
        ),
      );
}

/// Helper kept for legacy imports.
void openSupportFromShell() => openSupport();
