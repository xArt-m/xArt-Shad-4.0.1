import 'dart:ui';
import 'package:flutter/material.dart';

class C {
  static const bg = Color(0xFF080B14);
  static const bg2 = Color(0xFF101827);
  static const blue = Color(0xFF168CFF);
  static const cyan = Color(0xFF55DFFF);
  static const purple = Color(0xFF866BFF);
  static const text = Color(0xFFFFFFFF);
  static const text2 = Color(0xFFA7B2C5);
  static const ok = Color(0xFF35D49A);
  static const err = Color(0xFFFF647C);
  static const warn = Color(0xFFFFB84D);
}

extension Alpha on Color {
  Color o(double v) => withValues(alpha: v);
}

/// Global glass tuning, changed from Settings.
class GlassCfg {
  static final ValueNotifier<double> level = ValueNotifier<double>(0.10); // surface opacity
  static double get fill => level.value;
  static double get blur => 18 + level.value * 40;
}

ThemeData buildTheme() {
  final base = ThemeData.dark(useMaterial3: true);
  OutlineInputBorder b(Color c, [double w = 1]) =>
      OutlineInputBorder(borderRadius: BorderRadius.circular(16), borderSide: BorderSide(color: c, width: w));
  return base.copyWith(
    scaffoldBackgroundColor: C.bg,
    colorScheme: const ColorScheme.dark(primary: C.blue, secondary: C.cyan, tertiary: C.purple, surface: C.bg2, error: C.err),
    textTheme: base.textTheme.apply(bodyColor: C.text, displayColor: C.text),
    inputDecorationTheme: InputDecorationTheme(
      filled: true,
      fillColor: Colors.white.o(0.06),
      border: b(Colors.white.o(0.18)),
      enabledBorder: b(Colors.white.o(0.18)),
      focusedBorder: b(C.cyan, 1.4),
      errorBorder: b(C.err),
      focusedErrorBorder: b(C.err, 1.4),
      labelStyle: const TextStyle(color: C.text2),
      hintStyle: TextStyle(color: C.text2.o(0.6)),
      contentPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 14),
    ),
    snackBarTheme: SnackBarThemeData(
      behavior: SnackBarBehavior.floating,
      backgroundColor: const Color(0xEE1B2538),
      contentTextStyle: const TextStyle(color: C.text),
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
    ),
  );
}

/// Animated dark background with blue/cyan/purple light that shows through the glass.
class AuroraBackground extends StatelessWidget {
  const AuroraBackground({super.key});
  @override
  Widget build(BuildContext context) {
    return Stack(children: [
      Container(
        decoration: const BoxDecoration(
          gradient: LinearGradient(begin: Alignment.topLeft, end: Alignment.bottomRight, colors: [Color(0xFF0A1330), C.bg, Color(0xFF140F2E)]),
        ),
      ),
      Positioned(top: -140, right: -90, child: _orb(340, C.blue.o(0.38))),
      Positioned(top: 260, left: -150, child: _orb(320, C.purple.o(0.34))),
      Positioned(bottom: -120, right: -60, child: _orb(340, C.cyan.o(0.26))),
      Positioned(bottom: 140, left: 40, child: _orb(200, C.blue.o(0.20))),
    ]);
  }

  Widget _orb(double s, Color c) => Container(
        width: s,
        height: s,
        decoration: BoxDecoration(shape: BoxShape.circle, gradient: RadialGradient(colors: [c, c.o(0)])),
      );
}

/// A real frosted-glass panel: blurs whatever is behind it.
class Glass extends StatelessWidget {
  final Widget child;
  final EdgeInsetsGeometry padding;
  final double radius;
  final Color? tint;
  final VoidCallback? onTap;
  const Glass({super.key, required this.child, this.padding = const EdgeInsets.all(16), this.radius = 22, this.tint, this.onTap});

  @override
  Widget build(BuildContext context) {
    return ValueListenableBuilder<double>(
      valueListenable: GlassCfg.level,
      builder: (context, _, __) {
        final r = BorderRadius.circular(radius);
        final inner = Container(
          padding: padding,
          decoration: BoxDecoration(
            borderRadius: r,
            gradient: LinearGradient(
              begin: Alignment.topLeft,
              end: Alignment.bottomRight,
              colors: [(tint ?? Colors.white).o(GlassCfg.fill + 0.05), (tint ?? Colors.white).o(GlassCfg.fill * 0.5)],
            ),
            border: Border.all(color: Colors.white.o(0.20), width: 1),
          ),
          child: child,
        );
        return ClipRRect(
          borderRadius: r,
          child: BackdropFilter(
            filter: ImageFilter.blur(sigmaX: GlassCfg.blur, sigmaY: GlassCfg.blur),
            child: onTap == null
                ? inner
                : Material(color: Colors.transparent, child: InkWell(onTap: onTap, borderRadius: r, child: inner)),
          ),
        );
      },
    );
  }
}

class GradientButton extends StatelessWidget {
  final String label;
  final IconData? icon;
  final VoidCallback? onPressed;
  final bool busy;
  final List<Color> colors;
  const GradientButton(
      {super.key, required this.label, this.icon, this.onPressed, this.busy = false, this.colors = const [C.blue, C.purple]});

  @override
  Widget build(BuildContext context) {
    final enabled = onPressed != null && !busy;
    return Opacity(
      opacity: enabled ? 1 : 0.5,
      child: Material(
        color: Colors.transparent,
        child: InkWell(
          onTap: enabled ? onPressed : null,
          borderRadius: BorderRadius.circular(16),
          child: Ink(
            height: 52,
            decoration: BoxDecoration(
              borderRadius: BorderRadius.circular(16),
              gradient: LinearGradient(colors: colors),
              boxShadow: [BoxShadow(color: colors.last.o(0.35), blurRadius: 18, offset: const Offset(0, 6))],
              border: Border.all(color: Colors.white.o(0.25)),
            ),
            child: Center(
              child: busy
                  ? const SizedBox(width: 22, height: 22, child: CircularProgressIndicator(strokeWidth: 2.4, color: Colors.white))
                  : Row(mainAxisSize: MainAxisSize.min, children: [
                      if (icon != null) ...[Icon(icon, size: 20, color: Colors.white), const SizedBox(width: 8)],
                      Flexible(child: Text(label, style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 15, color: Colors.white))),
                    ]),
            ),
          ),
        ),
      ),
    );
  }
}

class GlassButton extends StatelessWidget {
  final String label;
  final IconData? icon;
  final VoidCallback? onPressed;
  final Color? color;
  const GlassButton({super.key, required this.label, this.icon, this.onPressed, this.color});

  @override
  Widget build(BuildContext context) {
    final c = color ?? C.cyan;
    return Opacity(
      opacity: onPressed == null ? 0.45 : 1,
      child: Material(
        color: Colors.transparent,
        child: InkWell(
          onTap: onPressed,
          borderRadius: BorderRadius.circular(14),
          child: Ink(
            padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
            decoration: BoxDecoration(
              borderRadius: BorderRadius.circular(14),
              color: c.o(0.12),
              border: Border.all(color: c.o(0.45)),
            ),
            child: Row(mainAxisSize: MainAxisSize.min, children: [
              if (icon != null) ...[Icon(icon, size: 18, color: c), const SizedBox(width: 7)],
              Flexible(child: Text(label, style: TextStyle(color: c, fontWeight: FontWeight.w600, fontSize: 13.5))),
            ]),
          ),
        ),
      ),
    );
  }
}

class SectionTitle extends StatelessWidget {
  final String text;
  final Widget? trailing;
  const SectionTitle(this.text, {super.key, this.trailing});
  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.fromLTRB(4, 18, 4, 10),
        child: Row(children: [
          Expanded(child: Text(text, style: const TextStyle(fontSize: 15.5, fontWeight: FontWeight.w800, letterSpacing: 0.2))),
          if (trailing != null) trailing!,
        ]),
      );
}

class Pill extends StatelessWidget {
  final String text;
  final Color color;
  final IconData? icon;
  const Pill(this.text, {super.key, this.color = C.cyan, this.icon});
  @override
  Widget build(BuildContext context) => Container(
        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
        decoration: BoxDecoration(color: color.o(0.14), borderRadius: BorderRadius.circular(30), border: Border.all(color: color.o(0.4))),
        child: Row(mainAxisSize: MainAxisSize.min, children: [
          if (icon != null) ...[Icon(icon, size: 13, color: color), const SizedBox(width: 5)],
          Flexible(child: Text(text, style: TextStyle(color: color, fontSize: 11.5, fontWeight: FontWeight.w700))),
        ]),
      );
}

class PageScaffold extends StatelessWidget {
  final String title;
  final String? subtitle;
  final List<Widget> children;
  final Future<void> Function()? onRefresh;
  final Widget? action;
  const PageScaffold({super.key, required this.title, this.subtitle, required this.children, this.onRefresh, this.action});

  @override
  Widget build(BuildContext context) {
    final list = ListView(
      physics: const AlwaysScrollableScrollPhysics(),
      padding: EdgeInsets.fromLTRB(18, MediaQuery.of(context).padding.top + 14, 18, 130),
      children: [
        Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(title, style: const TextStyle(fontSize: 27, fontWeight: FontWeight.w900)),
              if (subtitle != null) Padding(padding: const EdgeInsets.only(top: 4), child: Text(subtitle!, style: const TextStyle(color: C.text2, fontSize: 13))),
            ]),
          ),
          if (action != null) action!,
        ]),
        const SizedBox(height: 16),
        ...children,
      ],
    );
    if (onRefresh == null) return list;
    return RefreshIndicator(color: C.cyan, backgroundColor: C.bg2, onRefresh: onRefresh!, child: list);
  }
}

String two(int n) => n.toString().padLeft(2, '0');
String fmtTs(int ts) {
  if (ts <= 0) return '—';
  final d = DateTime.fromMillisecondsSinceEpoch(ts * 1000);
  return '${d.year}-${two(d.month)}-${two(d.day)} ${two(d.hour)}:${two(d.minute)}';
}

/// Lightweight glass for long lists (no backdrop blur => smooth scrolling).
class GlassLite extends StatelessWidget {
  final Widget child;
  final EdgeInsetsGeometry padding;
  final double radius;
  final Color? border;
  const GlassLite({super.key, required this.child, this.padding = const EdgeInsets.all(12), this.radius = 18, this.border});
  @override
  Widget build(BuildContext context) => ValueListenableBuilder<double>(
        valueListenable: GlassCfg.level,
        builder: (context, _, __) => Container(
          padding: padding,
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(radius),
            gradient: LinearGradient(colors: [Colors.white.o(GlassCfg.fill + 0.04), Colors.white.o(GlassCfg.fill * 0.6)]),
            border: Border.all(color: border ?? Colors.white.o(0.16)),
          ),
          child: child,
        ),
      );
}
