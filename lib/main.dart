import 'dart:ui';
import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter/services.dart';
import 'core/i18n.dart';
import 'core/state.dart';
import 'core/theme.dart';
import 'pages/accounts.dart';
import 'pages/ai_chat.dart';
import 'pages/contacts.dart';
import 'pages/home.dart';
import 'pages/messaging.dart';
import 'pages/onboarding.dart';
import 'pages/settings.dart';
import 'widgets/island.dart';

void _systemBars(bool light) {
  SystemChrome.setSystemUIOverlayStyle(SystemUiOverlayStyle(
    statusBarColor: Colors.transparent,
    systemNavigationBarColor: Colors.transparent,
    statusBarIconBrightness: light ? Brightness.dark : Brightness.light,
    systemNavigationBarIconBrightness: light ? Brightness.dark : Brightness.light,
  ));
}

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  _systemBars(false);
  SystemChrome.setEnabledSystemUIMode(SystemUiMode.edgeToEdge);
  app.boot();
  runApp(const XArtShadApp());
}

class XArtShadApp extends StatelessWidget {
  const XArtShadApp({super.key});
  @override
  Widget build(BuildContext context) {
    return AnimatedBuilder(
      animation: Listenable.merge([app.langN, app.themeN]),
      builder: (context, _) {
        _systemBars(C.light);
        return MaterialApp(
          key: ValueKey('app-${app.lang}-${app.themeMode}'),
          title: 'xArt Shad',
          debugShowCheckedModeBanner: false,
          theme: buildTheme(),
          locale: Locale(app.lang),
          supportedLocales: const [Locale('fa'), Locale('en'), Locale('ar')],
          localizationsDelegates: GlobalMaterialLocalizations.delegates,
          builder: (context, child) => Directionality(
            textDirection: L10n.rtl ? TextDirection.rtl : TextDirection.ltr,
            child: child ?? const SizedBox.shrink(),
          ),
          home: const RootGate(),
        );
      },
    );
  }
}

/// First launch (or replay from Settings): the cinematic Art intro.
/// Returning users get a short splash and go straight to the app.
class RootGate extends StatefulWidget {
  const RootGate({super.key});
  @override
  State<RootGate> createState() => _RootGateState();
}

class _RootGateState extends State<RootGate> {
  bool _onb = false;
  int _gen = -1;

  @override
  void initState() {
    super.initState();
    app.addListener(_chk);
  }

  @override
  void dispose() {
    app.removeListener(_chk);
    super.dispose();
  }

  void _chk() {
    if (app.booting) return;
    final need = !app.onboarded || (app.replay && app.replayGen != _gen);
    if (need && !_onb) {
      _gen = app.replayGen;
      setState(() => _onb = true);
    }
  }

  @override
  Widget build(BuildContext context) {
    if (app.booting) return const Splash();
    if (_onb) {
      return OnboardingPage(
        onDone: () {
          if (app.replay) app.replay = false;
          setState(() => _onb = false);
        },
      );
    }
    return const Shell();
  }
}

class Splash extends StatelessWidget {
  const Splash({super.key});
  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: C.bg,
      body: Center(
        child: TweenAnimationBuilder<double>(
          tween: Tween(begin: 0, end: 1),
          duration: const Duration(milliseconds: 700),
          curve: Curves.easeOutCubic,
          builder: (context, v, child) => Opacity(opacity: v, child: Transform.translate(offset: Offset(0, 14 * (1 - v)), child: child)),
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            ClipRRect(borderRadius: BorderRadius.circular(24), child: Image.asset('assets/icon/logo.png', width: 88, height: 88)),
            const SizedBox(height: 18),
            const Text('xArt Shad', style: TextStyle(fontSize: 27, fontWeight: FontWeight.w900)),
            const SizedBox(height: 6),
            Text('welcome_sub'.tr, style: TextStyle(color: C.text2, fontSize: 13)),
            const SizedBox(height: 22),
            SizedBox(width: 130, child: LinearProgressIndicator(minHeight: 3, color: C.cyan, backgroundColor: C.fg.o(0.12))),
          ]),
        ),
      ),
    );
  }
}

// Tab indices: 0 home, 1 accounts, 2 AI (Art), 3 contacts, 4 messaging, 5 settings.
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
              const AiPage(),
              const ContactsPage(),
              const MessagingPage(),
              SettingsPage(onGo: go),
            ]),
          ),
        ),
        Positioned(
          top: top > 14 ? top - 12 : 2,
          left: 0,
          right: 0,
          child: Center(child: IslandBar(onAddAccount: () => go(1), onOpenJobs: () => go(4))),
        ),
      ]),
      bottomNavigationBar: GlassNavBar(index: tab, onTap: go),
    );
  }
}

/// Floating glass dock: 5 destinations in a pill (AI in the raised centre
/// with Art's portrait) + Settings as its own round glass button.
class GlassNavBar extends StatelessWidget {
  final int index;
  final ValueChanged<int> onTap;
  const GlassNavBar({super.key, required this.index, required this.onTap});

  static const _icons = [
    [Icons.space_dashboard_outlined, Icons.space_dashboard_rounded],
    [Icons.manage_accounts_outlined, Icons.manage_accounts_rounded],
    [Icons.auto_awesome_outlined, Icons.auto_awesome_rounded],
    [Icons.people_alt_outlined, Icons.people_alt_rounded],
    [Icons.forum_outlined, Icons.forum_rounded],
  ];
  static const _keys = ['nav_home', 'nav_accounts', 'nav_ai', 'nav_contacts', 'nav_msg'];

  BoxDecoration _glass(double radius, {bool active = false}) => BoxDecoration(
        borderRadius: BorderRadius.circular(radius),
        gradient: LinearGradient(
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
          colors: active
              ? [C.blue.o(0.90), C.cyan.o(0.80)]
              : [C.fg.o(0.14 + GlassCfg.fill * 0.3), C.fg.o(0.02 + GlassCfg.fill * 0.15)],
        ),
        boxShadow: active ? [BoxShadow(color: C.blue.o(0.45), blurRadius: 26, offset: const Offset(0, 6))] : null,
      );

  Widget _shine(double radius) => Positioned(
        top: 1,
        left: radius * 0.8,
        right: radius * 0.8,
        height: 1.6,
        child: Container(
          decoration: BoxDecoration(
            gradient: LinearGradient(colors: [C.fg.o(0), C.fg.o(0.85), C.fg.o(0)]),
          ),
        ),
      );

  Widget _aiButton(bool active) => Column(mainAxisAlignment: MainAxisAlignment.center, children: [
        AnimatedScale(
          duration: const Duration(milliseconds: 420),
          curve: Curves.easeOutBack,
          scale: active ? 1.12 : 1,
          child: Container(
            width: 42,
            height: 42,
            decoration: BoxDecoration(
              shape: BoxShape.circle,
              border: Border.all(color: active ? C.onAccent : C.fg.o(0.35), width: active ? 2.2 : 1.2),
              boxShadow: active ? [BoxShadow(color: C.fg.o(0.35), blurRadius: 16)] : null,
            ),
            child: ClipOval(
              child: Image.asset('assets/art/character.png', fit: BoxFit.cover, alignment: const Alignment(0, -0.55)),
            ),
          ),
        ),
        const SizedBox(height: 3),
        AnimatedDefaultTextStyle(
          duration: const Duration(milliseconds: 250),
          style: TextStyle(fontSize: 10.5, fontWeight: active ? FontWeight.w800 : FontWeight.w500, color: active ? C.onAccent : C.fg.o(0.66)),
          child: Text(_keys[2].tr, maxLines: 1, overflow: TextOverflow.ellipsis),
        ),
      ]);

  @override
  Widget build(BuildContext context) {
    final rtl = Directionality.of(context) == TextDirection.rtl;
    final bottom = MediaQuery.of(context).padding.bottom;
    const h = 72.0;
    final settingsOn = index == 5;
    return Padding(
      padding: EdgeInsets.fromLTRB(14, 0, 14, 10 + bottom),
      child: ValueListenableBuilder<double>(
        valueListenable: GlassCfg.level,
        builder: (context, _, __) => Row(children: [
          Expanded(
            child: ClipRRect(
              borderRadius: BorderRadius.circular(36),
              child: BackdropFilter(
                filter: ImageFilter.blur(sigmaX: GlassCfg.blur, sigmaY: GlassCfg.blur),
                child: CustomPaint(
                  foregroundPainter: const GlassRimPainter(36),
                  child: Container(
                    height: h,
                    decoration: _glass(36),
                    child: LayoutBuilder(builder: (context, c) {
                      final w = c.maxWidth / 5;
                      final slot = index > 4 ? -1 : (rtl ? (4 - index) : index);
                      return Stack(children: [
                        _shine(36),
                        AnimatedPositioned(
                          duration: const Duration(milliseconds: 520),
                          curve: Curves.easeOutBack,
                          left: (slot < 0 ? (rtl ? 4 : 0) : slot) * w + 6,
                          top: 7,
                          width: w - 12,
                          height: h - 14,
                          child: AnimatedOpacity(
                            duration: const Duration(milliseconds: 300),
                            opacity: slot < 0 ? 0 : 1,
                            child: Container(
                              decoration: BoxDecoration(
                                borderRadius: BorderRadius.circular(28),
                                gradient: LinearGradient(begin: Alignment.topCenter, end: Alignment.bottomCenter, colors: [C.blue.o(0.95), C.cyan.o(0.95)]),
                                border: Border.all(color: C.fg.o(0.38)),
                                boxShadow: [BoxShadow(color: C.blue.o(0.5), blurRadius: 22, spreadRadius: -2)],
                              ),
                            ),
                          ),
                        ),
                        Row(children: [
                          for (var i = 0; i < 5; i++)
                            Expanded(
                              child: Pressable(
                                onTap: () => onTap(i),
                                child: SizedBox(
                                  height: h,
                                  child: i == 2
                                      ? _aiButton(index == 2)
                                      : Column(mainAxisAlignment: MainAxisAlignment.center, children: [
                                          AnimatedSlide(
                                            duration: const Duration(milliseconds: 380),
                                            curve: Curves.easeOutBack,
                                            offset: Offset(0, i == index ? -0.06 : 0),
                                            child: AnimatedScale(
                                              duration: const Duration(milliseconds: 420),
                                              curve: Curves.easeOutBack,
                                              scale: i == index ? 1.18 : 1,
                                              child: Icon(_icons[i][i == index ? 1 : 0], size: 24, color: i == index ? C.onAccent : C.fg.o(0.72)),
                                            ),
                                          ),
                                          const SizedBox(height: 3),
                                          AnimatedDefaultTextStyle(
                                            duration: const Duration(milliseconds: 250),
                                            style: TextStyle(fontSize: 10.5, fontWeight: i == index ? FontWeight.w800 : FontWeight.w500, color: i == index ? C.onAccent : C.fg.o(0.66)),
                                            child: Text(_keys[i].tr, maxLines: 1, overflow: TextOverflow.ellipsis),
                                          ),
                                        ]),
                                ),
                              ),
                            ),
                        ]),
                      ]);
                    }),
                  ),
                ),
              ),
            ),
          ),
          const SizedBox(width: 12),
          // Settings: its own round glass button, separated from the other destinations
          Pressable(
            onTap: () => onTap(5),
            child: ClipRRect(
              borderRadius: BorderRadius.circular(36),
              child: BackdropFilter(
                filter: ImageFilter.blur(sigmaX: GlassCfg.blur, sigmaY: GlassCfg.blur),
                child: CustomPaint(
                  foregroundPainter: const GlassRimPainter(36),
                  child: AnimatedContainer(
                    duration: const Duration(milliseconds: 420),
                    curve: Curves.easeOutCubic,
                    width: h,
                    height: h,
                    decoration: _glass(36, active: settingsOn),
                    child: Stack(alignment: Alignment.center, children: [
                      _shine(30),
                      Column(mainAxisAlignment: MainAxisAlignment.center, children: [
                        AnimatedRotation(
                          turns: settingsOn ? 0.5 : 0,
                          duration: const Duration(milliseconds: 700),
                          curve: Curves.easeOutBack,
                          child: Icon(Icons.settings_rounded, size: 26, color: settingsOn ? C.onAccent : C.fg.o(0.78)),
                        ),
                        const SizedBox(height: 2),
                        Text('nav_settings'.tr, maxLines: 1, overflow: TextOverflow.ellipsis, style: TextStyle(fontSize: 10, fontWeight: settingsOn ? FontWeight.w800 : FontWeight.w500, color: settingsOn ? C.onAccent : C.fg.o(0.66))),
                      ]),
                    ]),
                  ),
                ),
              ),
            ),
          ),
        ]),
      ),
    );
  }
}
