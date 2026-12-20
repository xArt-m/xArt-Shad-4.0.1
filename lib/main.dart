import 'dart:ui';
import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter/services.dart';
import 'core/i18n.dart';
import 'core/state.dart';
import 'core/theme.dart';
import 'pages/accounts.dart';
import 'pages/contacts.dart';
import 'pages/home.dart';
import 'pages/messaging.dart';
import 'pages/settings.dart';
import 'widgets/island.dart';

void main() {
  WidgetsFlutterBinding.ensureInitialized();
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
            child: child ?? const SizedBox.shrink(),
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
  bool _done = false;
  late final AnimationController _ac = AnimationController(vsync: this, duration: const Duration(milliseconds: 950));
  late final Animation<double> _scale = Tween<double>(begin: 0.72, end: 1.0).animate(CurvedAnimation(parent: _ac, curve: Curves.easeOutBack));
  late final Animation<double> _fade = CurvedAnimation(parent: _ac, curve: Curves.easeOutCubic);

  @override
  void initState() {
    super.initState();
    _ac.forward();
    Future<void>.delayed(const Duration(milliseconds: 1150), () {
      if (mounted) setState(() => _done = true);
    });
  }

  @override
  void dispose() {
    _ac.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    if (_done) return const Shell();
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
                  child: Image.asset('assets/icon/logo.png', fit: BoxFit.cover),
                ),
              ),
              const SizedBox(height: 18),
              const Text(
                'xArt Shad',
                style: TextStyle(color: Colors.white, fontSize: 22, fontWeight: FontWeight.w900, letterSpacing: 1.2),
              ),
              const SizedBox(height: 4),
              Text(
                'v4.1.3',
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
    final top = MediaQuery.of(context).padding.top;
    return Scaffold(
      extendBody: true,
      body: Stack(children: [
        const Positioned.fill(child: AuroraBackground()),
        FadeTransition(
          opacity: _fade,
          child: SlideTransition(
            position: _slide,
            child: IndexedStack(index: tab, children: [
              HomePage(onGo: go),
              const AccountsPage(),
              const ContactsPage(),
              const MessagingPage(),
              const SettingsPage(),
            ]),
          ),
        ),
        Positioned(
          top: top > 20 ? top - 28 : 4,
          left: 0,
          right: 0,
          child: Center(child: IslandBar(onAddAccount: () => go(1))),
        ),
      ]),
      bottomNavigationBar: GlassNavBar(index: tab, onTap: go),
    );
  }
}

/// FlClash / Prism UI inspired unified 5-tab floating navigation bar.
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
    return ListenableBuilder(
      listenable: Listenable.merge([GlassCfg.level, GlassCfg.themeId, GlassCfg.liteMode]),
      builder: (context, _) {
        final p = GlassCfg.current;
        final lite = GlassCfg.liteMode.value;
        final blur = lite ? 0.0 : 18.0;
        final barBg = p.light
            ? Colors.white.o(0.86)
            : const Color(0xFF0E131F).o(lite ? 0.96 : 0.78);
        final borderCol = (p.light ? Colors.black : Colors.white).o(0.10);
        final activeBg = p.primary.o(p.light ? 0.14 : 0.22);
        final activeFg = p.light ? p.primary : Colors.white;
        final inactiveFg = p.light ? const Color(0xFF64748B) : Colors.white.o(0.62);

        final bar = Container(
          height: 60,
          padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 4),
          decoration: BoxDecoration(
            color: barBg,
            borderRadius: BorderRadius.circular(22),
            border: Border.all(color: borderCol, width: 0.9),
            boxShadow: [
              BoxShadow(
                color: Colors.black.o(p.light ? 0.08 : 0.35),
                blurRadius: 18,
                offset: const Offset(0, 6),
              ),
            ],
          ),
          child: Row(
            children: [
              for (var i = 0; i < 5; i++)
                Expanded(
                  child: GestureDetector(
                    behavior: HitTestBehavior.opaque,
                    onTap: () => onTap(i),
                    child: Column(
                      mainAxisAlignment: MainAxisAlignment.center,
                      children: [
                        AnimatedContainer(
                          duration: const Duration(milliseconds: 220),
                          curve: Curves.easeOutCubic,
                          padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 4),
                          decoration: BoxDecoration(
                            color: i == index ? activeBg : Colors.transparent,
                            borderRadius: BorderRadius.circular(14),
                          ),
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
                            fontWeight: i == index ? FontWeight.w700 : FontWeight.w500,
                            color: i == index ? activeFg : inactiveFg,
                          ),
                        ),
                      ],
                    ),
                  ),
                ),
            ],
          ),
        );

        return Padding(
          padding: EdgeInsets.fromLTRB(14, 0, 14, 10 + bottom),
          child: ClipRRect(
            borderRadius: BorderRadius.circular(22),
            child: blur > 0.1
                ? BackdropFilter(filter: ImageFilter.blur(sigmaX: blur, sigmaY: blur), child: bar)
                : bar,
          ),
        );
      },
    );
  }
}
