import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter/services.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'core/i18n.dart';
import 'core/state.dart';
import 'core/theme.dart';
import 'pages/accounts.dart';
import 'pages/contacts.dart';
import 'pages/home.dart';
import 'pages/license_gate.dart';
import 'pages/messaging.dart';
import 'pages/onboarding.dart';
import 'pages/settings.dart';
import 'pages/terms_page.dart';
import 'onboarding/art_onboarding.dart';
import 'shells/obsidian_shell.dart';
import 'widgets/island.dart';

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  ErrorWidget.builder = (FlutterErrorDetails details) => Material(
        color: const Color(0xFF0B1220),
        child: Padding(
          padding: const EdgeInsets.all(16),
          child: Center(
            child: Text(
              details.exceptionAsString(),
              style: const TextStyle(color: Color(0xFFFF647C), fontSize: 12),
              textAlign: TextAlign.center,
            ),
          ),
        ),
      );
  SystemChrome.setSystemUIOverlayStyle(const SystemUiOverlayStyle(
    statusBarColor: Colors.transparent,
    systemNavigationBarColor: Colors.transparent,
    statusBarIconBrightness: Brightness.light,
    systemNavigationBarIconBrightness: Brightness.light,
  ));
  SystemChrome.setEnabledSystemUIMode(SystemUiMode.edgeToEdge);
  app.boot();
  runApp(const XArtShadApp());
}

class XArtShadApp extends StatelessWidget {
  const XArtShadApp({super.key});
  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: Listenable.merge([app.langN, GlassCfg.themeId]),
      builder: (context, _) {
        final lang = app.langN.value;
        final loc = Locale(lang);
        final preset = GlassCfg.current;
        return MaterialApp(
          title: 'xArt Shad',
          debugShowCheckedModeBanner: false,
          theme: buildTheme(preset),
          locale: loc,
          supportedLocales: const [Locale('fa'), Locale('en'), Locale('ar')],
          localizationsDelegates: GlobalMaterialLocalizations.delegates,
          builder: (context, child) => Directionality(
            textDirection: L10n.rtl ? TextDirection.rtl : TextDirection.ltr,
            child: MediaQuery(
              data: MediaQuery.of(context).copyWith(
                textScaler: TextScaler.linear(app.fontScale),
              ),
              child: KeyedSubtree(
                key: ValueKey('lang-$lang'),
                child: child ?? const SizedBox.shrink(),
              ),
            ),
          ),
          home: const _SplashGate(),
        );
      },
    );
  }
}

/// Sleek xArt S-logo splash animation on startup before entering the Shell.
class _SplashGate extends StatefulWidget {
  const _SplashGate();
  @override
  State<_SplashGate> createState() => _SplashGateState();
}

class _SplashGateState extends State<_SplashGate> with SingleTickerProviderStateMixin {
  // 0 = splash, 1 = entry scene, 2 = license, 3 = shell
  int _stage = 0;
  /// Whether the current terms version was accepted (read once at boot and kept
  /// so the entry scene can hand over to the right next stage).
  bool _termsOk = false;
  late final AnimationController _ac = AnimationController(vsync: this, duration: const Duration(milliseconds: 900));
  late final Animation<double> _scale = Tween<double>(begin: 0.72, end: 1.0).animate(CurvedAnimation(parent: _ac, curve: Curves.easeOutBack));
  late final Animation<double> _fade = CurvedAnimation(parent: _ac, curve: Curves.easeOutCubic);

  @override
  void initState() {
    super.initState();
    _ac.forward();
    _decideNext();
  }

  Future<void> _decideNext() async {
    bool onboarded = false;
    try {
      final p = await SharedPreferences.getInstance();
      onboarded = p.getBool('onboarding_done_v5') ?? false;
      _termsOk = p.getBool('terms_accepted_v5') ?? false;
    } catch (_) {}
    // First entry: full cinematic scene. Later entries: short professional gate.
    final wait = onboarded ? 900 : 1100;
    await Future<void>.delayed(Duration(milliseconds: wait));
    if (!mounted) return;
    setState(() {
      if (!onboarded) {
        _stage = 1;
      } else if (!_termsOk) {
        _stage = 2;
      } else {
        _stage = 3;
      }
    });
  }

  @override
  void dispose() {
    _ac.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    if (_stage == 1) {
      // Cinematic Art onboarding (name -> guidance -> terms -> door -> home).
      // Consent is never skipped: if the terms of this version are not accepted
      // yet, the gate follows the entry scene instead of being bypassed.
      return ArtOnboarding(onDone: () => setState(() => _stage = _termsOk ? 3 : 2));
    }
    if (_stage == 2) {
      return TermsPage(onAccepted: () => setState(() => _stage = 3));
    }
    if (_stage == 3) {
      return ValueListenableBuilder<ShellStyle>(
        valueListenable: GlassCfg.shell,
        builder: (context, style, _) =>
            style == ShellStyle.classic ? const Shell() : const ObsidianShell(),
      );
    }
    return Scaffold(
      backgroundColor: Colors.black,
      body: Center(
        child: FadeTransition(
          opacity: _fade,
          child: ScaleTransition(
            scale: _scale,
            child: Column(mainAxisSize: MainAxisSize.min, children: [
              Container(
                width: 96,
                height: 96,
                decoration: BoxDecoration(
                  borderRadius: BorderRadius.circular(28),
                  boxShadow: [BoxShadow(color: Colors.white.o(0.22), blurRadius: 36, spreadRadius: -4)],
                ),
                child: ClipRRect(
                  borderRadius: BorderRadius.circular(28),
                  child: Image.asset(
                    app.userName.isEmpty ? 'assets/icon/logo.png' : 'assets/art/art_portrait.png',
                    fit: BoxFit.cover,
                  ),
                ),
              ),
              const SizedBox(height: 18),
              const Text(
                'xArt Shad',
                style: TextStyle(color: Colors.white, fontSize: 22, fontWeight: FontWeight.w900, letterSpacing: 1.2),
              ),
              const SizedBox(height: 4),
              Text(
                'v5.0.2',
                style: TextStyle(color: Colors.white.o(0.55), fontSize: 12, fontWeight: FontWeight.w600, letterSpacing: 1.5),
              ),
            ]),
          ),
        ),
      ),
    );
  }
}

class Shell extends StatefulWidget {
  const Shell({super.key});
  @override
  State<Shell> createState() => _ShellState();
}

class _ShellState extends State<Shell> with SingleTickerProviderStateMixin {
  int tab = 0;
  late final AnimationController _t = AnimationController(vsync: this, duration: const Duration(milliseconds: 480))..value = 1;
  late final Animation<double> _fade = CurvedAnimation(parent: _t, curve: Curves.easeOutCubic);
  late final Animation<Offset> _slide = Tween<Offset>(begin: const Offset(0, 0.025), end: Offset.zero).animate(CurvedAnimation(parent: _t, curve: Curves.easeOutCubic));

  void go(int i) {
    if (i == tab) return;
    HapticFeedback.selectionClick();
    setState(() => tab = i);
    _t.forward(from: 0);
  }

  @override
  void dispose() {
    _t.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      extendBody: true,
      backgroundColor: GlassCfg.current.bg,
      body: Stack(children: [
        const Positioned.fill(child: AuroraBackground()),
        Positioned.fill(
          child: IndexedStack(index: tab, children: [
            HomePage(onGo: go),
            const AccountsPage(),
            const ContactsPage(),
            const MessagingPage(),
            const SettingsPage(),
          ]),
        ),
        SafeArea(
          bottom: false,
          child: Align(
            alignment: Alignment.topCenter,
            child: Padding(
              padding: const EdgeInsets.only(top: 4),
              child: IslandBar(onAddAccount: () => go(1)),
            ),
          ),
        ),
      ]),
      bottomNavigationBar: GlassNavBar(index: tab, onTap: go),
    );
  }
}

/// FlClash / Prism UI inspired unified 5-tab floating glass navigation bar
/// with a smooth sliding spring pill indicator (zero GPU blur-bleed bugs).
class GlassNavBar extends StatelessWidget {
  final int index;
  final ValueChanged<int> onTap;
  const GlassNavBar({super.key, required this.index, required this.onTap});

  static const _icons = [
    [Icons.space_dashboard_outlined, Icons.space_dashboard_rounded],
    [Icons.manage_accounts_outlined, Icons.manage_accounts_rounded],
    [Icons.people_alt_outlined, Icons.people_alt_rounded],
    [Icons.forum_outlined, Icons.forum_rounded],
    [Icons.settings_outlined, Icons.settings_rounded],
  ];
  static const _keys = ['nav_home', 'nav_accounts', 'nav_contacts', 'nav_msg', 'nav_settings'];

  @override
  Widget build(BuildContext context) {
    final bottom = MediaQuery.of(context).padding.bottom;
    final rtl = Directionality.of(context) == TextDirection.rtl;
    return ListenableBuilder(
      listenable: Listenable.merge([GlassCfg.level, GlassCfg.themeId, GlassCfg.liteMode]),
      builder: (context, _) {
        final p = GlassCfg.current;
        final barBgTop = p.light ? Colors.white.o(0.92) : const Color(0xFF141C2E).o(0.88);
        final barBgBot = p.light ? const Color(0xFFF1F5F9).o(0.90) : const Color(0xFF0B101B).o(0.90);
        final borderCol = (p.light ? Colors.black : Colors.white).o(0.14);
        final activeBg = p.primary.o(p.light ? 0.16 : 0.28);
        final activeFg = p.light ? p.primary : Colors.white;
        final inactiveFg = p.light ? const Color(0xFF64748B) : Colors.white.o(0.62);
        final slot = rtl ? (4 - index) : index;

        return Padding(
          padding: EdgeInsets.fromLTRB(14, 0, 14, 10 + bottom),
          child: Container(
            height: 60,
            decoration: BoxDecoration(
              gradient: LinearGradient(begin: Alignment.topLeft, end: Alignment.bottomRight, colors: [barBgTop, barBgBot]),
              borderRadius: BorderRadius.circular(24),
              border: Border.all(color: borderCol, width: 1.0),
              boxShadow: [
                BoxShadow(
                  color: Colors.black.o(p.light ? 0.10 : 0.45),
                  blurRadius: 20,
                  offset: const Offset(0, 8),
                ),
              ],
            ),
            child: LayoutBuilder(builder: (context, c) {
              final w = c.maxWidth / 5;
              return Stack(children: [
                // Subtle top specular glass sheen
                Positioned(
                  top: 0,
                  left: 24,
                  right: 24,
                  height: 1.2,
                  child: Container(
                    decoration: BoxDecoration(
                      gradient: LinearGradient(colors: [Colors.white.o(0), Colors.white.o(p.light ? 0.8 : 0.35), Colors.white.o(0)]),
                    ),
                  ),
                ),
                // Sliding spring bubble indicator behind the active tab
                AnimatedPositioned(
                  duration: Duration(milliseconds: GlassCfg.liteMode.value ? 180 : 380),
                  curve: Curves.easeOutBack,
                  left: slot * w + 5,
                  top: 6,
                  width: w - 10,
                  height: 48,
                  child: Container(
                    decoration: BoxDecoration(
                      color: activeBg,
                      borderRadius: BorderRadius.circular(18),
                      border: Border.all(color: p.accent.o(p.light ? 0.30 : 0.40), width: 0.9),
                    ),
                  ),
                ),
                Row(
                  children: [
                    for (var i = 0; i < 5; i++)
                      Expanded(
                        child: GestureDetector(
                          behavior: HitTestBehavior.opaque,
                          onTap: () => onTap(i),
                          child: Column(
                            mainAxisAlignment: MainAxisAlignment.center,
                            children: [
                              AnimatedScale(
                                duration: const Duration(milliseconds: 260),
                                curve: Curves.easeOutBack,
                                scale: i == index ? 1.12 : 1.0,
                                child: Icon(
                                  _icons[i][i == index ? 1 : 0],
                                  size: 21,
                                  color: i == index ? activeFg : inactiveFg,
                                ),
                              ),
                              const SizedBox(height: 2),
                              Text(
                                _keys[i].tr,
                                maxLines: 1,
                                overflow: TextOverflow.ellipsis,
                                style: TextStyle(
                                  fontSize: 9.8,
                                  fontWeight: i == index ? FontWeight.w800 : FontWeight.w500,
                                  color: i == index ? activeFg : inactiveFg,
                                ),
                              ),
                            ],
                          ),
                        ),
                      ),
                  ],
                ),
              ]);
            }),
          ),
        );
      },
    );
  }
}
