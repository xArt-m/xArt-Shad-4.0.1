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
  static final ThemeData _theme = buildTheme();
  @override
  Widget build(BuildContext context) {
    return ValueListenableBuilder<String>(
      valueListenable: app.langN,
      builder: (context, lang, _) {
        final loc = Locale(lang);
        return MaterialApp(
          key: ValueKey('app-$lang'),
          title: 'xArt Shad',
          debugShowCheckedModeBanner: false,
          theme: _theme,
          locale: loc,
          supportedLocales: const [Locale('fa'), Locale('en'), Locale('ar')],
          localizationsDelegates: GlobalMaterialLocalizations.delegates,
          builder: (context, child) => Directionality(
            textDirection: L10n.rtl ? TextDirection.rtl : TextDirection.ltr,
            child: child ?? const SizedBox.shrink(),
          ),
          home: const Shell(),
        );
      },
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
              const AiChatPage(bottomInset: 92),
              const AccountsPage(),
              const ContactsPage(),
              const MessagingPage(),
              const SettingsPage(),
            ]),
          ),
        ),
        Positioned(
          top: top > 14 ? top - 12 : 2,
          left: 0,
          right: 0,
          child: Center(child: IslandBar(onAddAccount: () => go(2))),
        ),
      ]),
      bottomNavigationBar: GlassNavBar(index: tab, onTap: go),
    );
  }
}

/// Floating liquid-glass dock: 5 main destinations in a pill + Settings as its own round glass button.
class GlassNavBar extends StatelessWidget {
  final int index;
  final ValueChanged<int> onTap;
  const GlassNavBar({super.key, required this.index, required this.onTap});

  static const _icons = [
    [Icons.space_dashboard_outlined, Icons.space_dashboard_rounded],
    [Icons.auto_awesome_outlined, Icons.auto_awesome_rounded],
    [Icons.manage_accounts_outlined, Icons.manage_accounts_rounded],
    [Icons.people_alt_outlined, Icons.people_alt_rounded],
    [Icons.forum_outlined, Icons.forum_rounded],
  ];
  static const _keys = ['nav_home', 'nav_ai', 'nav_accounts', 'nav_contacts', 'nav_msg'];

  BoxDecoration _glass(double radius, {bool active = false}) => BoxDecoration(
        borderRadius: BorderRadius.circular(radius),
        gradient: LinearGradient(
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
          colors: active
              ? [C.blue.o(0.85), C.purple.o(0.75)]
              : [Colors.white.o(0.14 + GlassCfg.fill * 0.3), Colors.white.o(0.02 + GlassCfg.fill * 0.15)],
        ),
        boxShadow: active ? [BoxShadow(color: C.blue.o(0.55), blurRadius: 26, offset: const Offset(0, 6))] : null,
      );

  Widget _shine(double radius) => Positioned(
        top: 1,
        left: radius * 0.8,
        right: radius * 0.8,
        height: 1.6,
        child: Container(
          decoration: BoxDecoration(
            gradient: LinearGradient(colors: [Colors.white.o(0), Colors.white.o(0.85), Colors.white.o(0)]),
          ),
        ),
      );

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
                              gradient: LinearGradient(begin: Alignment.topCenter, end: Alignment.bottomCenter, colors: [C.blue.o(0.95), C.purple.o(0.90)]),
                              border: Border.all(color: Colors.white.o(0.38)),
                              boxShadow: [BoxShadow(color: C.blue.o(0.55), blurRadius: 22, spreadRadius: -2)],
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
                                child: Column(mainAxisAlignment: MainAxisAlignment.center, children: [
                                  AnimatedSlide(
                                    duration: const Duration(milliseconds: 380),
                                    curve: Curves.easeOutBack,
                                    offset: Offset(0, i == index ? -0.06 : 0),
                                    child: AnimatedScale(
                                      duration: const Duration(milliseconds: 420),
                                      curve: Curves.easeOutBack,
                                      scale: i == index ? 1.18 : 1,
                                      child: Icon(_icons[i][i == index ? 1 : 0], size: 24, color: i == index ? Colors.white : Colors.white.o(0.72)),
                                    ),
                                  ),
                                  const SizedBox(height: 3),
                                  AnimatedDefaultTextStyle(
                                    duration: const Duration(milliseconds: 250),
                                    style: TextStyle(fontSize: 10.5, fontWeight: i == index ? FontWeight.w800 : FontWeight.w500, color: i == index ? Colors.white : Colors.white.o(0.66)),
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
                        child: Icon(Icons.settings_rounded, size: 26, color: settingsOn ? Colors.white : Colors.white.o(0.78)),
                      ),
                      const SizedBox(height: 2),
                      Text('nav_settings'.tr, maxLines: 1, overflow: TextOverflow.ellipsis, style: TextStyle(fontSize: 10, fontWeight: settingsOn ? FontWeight.w800 : FontWeight.w500, color: settingsOn ? Colors.white : Colors.white.o(0.66))),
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
