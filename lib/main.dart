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

class _ShellState extends State<Shell> {
  int tab = 0;

  void go(int i) => setState(() => tab = i);

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      extendBody: true,
      body: Stack(children: [
        const Positioned.fill(child: AuroraBackground()),
        IndexedStack(index: tab, children: [
          HomePage(onGo: go),
          const AccountsPage(),
          const ContactsPage(),
          const MessagingPage(),
          const SettingsPage(),
        ]),
        Positioned(
          top: MediaQuery.of(context).padding.top + 6,
          left: 0,
          right: 0,
          child: const Center(child: HyperIsland()),
        ),
      ]),
      bottomNavigationBar: GlassNavBar(index: tab, onTap: go),
    );
  }
}

class GlassNavBar extends StatelessWidget {
  final int index;
  final ValueChanged<int> onTap;
  const GlassNavBar({super.key, required this.index, required this.onTap});

  static const _icons = [
    [Icons.space_dashboard_outlined, Icons.space_dashboard_rounded],
    [Icons.manage_accounts_outlined, Icons.manage_accounts_rounded],
    [Icons.people_alt_outlined, Icons.people_alt_rounded],
    [Icons.forum_outlined, Icons.forum_rounded],
    [Icons.tune_rounded, Icons.tune_rounded],
  ];
  static const _keys = ['nav_home', 'nav_accounts', 'nav_contacts', 'nav_msg', 'nav_settings'];

  @override
  Widget build(BuildContext context) {
    final rtl = Directionality.of(context) == TextDirection.rtl;
    final bottom = MediaQuery.of(context).padding.bottom;
    return Padding(
      padding: EdgeInsets.fromLTRB(16, 0, 16, 12 + bottom),
      child: ValueListenableBuilder<double>(
        valueListenable: GlassCfg.level,
        builder: (context, _, __) => ClipRRect(
          borderRadius: BorderRadius.circular(32),
          child: BackdropFilter(
            filter: ImageFilter.blur(sigmaX: GlassCfg.blur, sigmaY: GlassCfg.blur),
            child: Container(
              height: 70,
              decoration: BoxDecoration(
                borderRadius: BorderRadius.circular(32),
                // very low fill: the aurora and page content stay visible through the bar
                gradient: LinearGradient(
                  begin: Alignment.topCenter,
                  end: Alignment.bottomCenter,
                  colors: [const Color(0xFF0B1630).o(0.28 + GlassCfg.fill), const Color(0xFF04060C).o(0.20 + GlassCfg.fill * 0.6)],
                ),
                border: Border.all(color: C.blue.o(0.35), width: 1),
                boxShadow: [BoxShadow(color: Colors.black.o(0.25), blurRadius: 24, offset: const Offset(0, 8))],
              ),
              child: LayoutBuilder(builder: (context, c) {
                final w = c.maxWidth / 5;
                final slot = rtl ? (4 - index) : index;
                return Stack(children: [
                  AnimatedPositioned(
                    duration: const Duration(milliseconds: 320),
                    curve: Curves.easeOutCubic,
                    left: slot * w + 6,
                    top: 8,
                    width: w - 12,
                    height: 54,
                    child: Container(
                      decoration: BoxDecoration(
                        borderRadius: BorderRadius.circular(22),
                        gradient: LinearGradient(begin: Alignment.topCenter, end: Alignment.bottomCenter, colors: [C.blue.o(0.95), const Color(0xFF0B5FD0).o(0.95)]),
                        border: Border.all(color: Colors.white.o(0.28)),
                        boxShadow: [BoxShadow(color: C.blue.o(0.45), blurRadius: 18)],
                      ),
                    ),
                  ),
                  Row(children: [
                    for (var i = 0; i < 5; i++)
                      Expanded(
                        child: InkWell(
                          onTap: () => onTap(i),
                          borderRadius: BorderRadius.circular(22),
                          child: SizedBox(
                            height: 70,
                            child: Column(mainAxisAlignment: MainAxisAlignment.center, children: [
                              AnimatedScale(
                                duration: const Duration(milliseconds: 250),
                                scale: i == index ? 1.12 : 1,
                                child: Icon(_icons[i][i == index ? 1 : 0], size: 23, color: i == index ? Colors.white : C.text2),
                              ),
                              const SizedBox(height: 3),
                              Text(_keys[i].tr,
                                  maxLines: 1,
                                  overflow: TextOverflow.ellipsis,
                                  style: TextStyle(fontSize: 10.5, fontWeight: i == index ? FontWeight.w800 : FontWeight.w500, color: i == index ? Colors.white : C.text2)),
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
    );
  }
}
