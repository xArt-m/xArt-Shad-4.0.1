import 'dart:math' as math;
import 'dart:ui';
import 'package:flutter/material.dart';

class C {
  /// Monochrome (black & white) design tokens. [light] flips the whole app
  /// between the two supported themes: Dark (default) and Light.
  static bool light = false;
  static Color get bg => light ? const Color(0xFFF4F4F4) : const Color(0xFF000000);
  static Color get bg2 => light ? const Color(0xFFFFFFFF) : const Color(0xFF0A0A0A);
  static Color get deep => light ? const Color(0xFFE9E9E9) : const Color(0xFF101010);
  static Color get blue => light ? const Color(0xFF000000) : const Color(0xFFFFFFFF);
  static Color get cyan => light ? const Color(0xFF2B2B2B) : const Color(0xFFCFCFCF);
  static Color get purple => light ? const Color(0xFF7A7A7A) : const Color(0xFF8E8E8E);
  static Color get text => light ? const Color(0xFF111111) : const Color(0xFFFFFFFF);
  static Color get text2 => light ? const Color(0xFF6E6E6E) : const Color(0xFFA8A8A8);
  static Color get fg => light ? const Color(0xFF000000) : const Color(0xFFFFFFFF);
  static Color get onAccent => light ? const Color(0xFFFFFFFF) : const Color(0xFF000000);
  static Color get ok => light ? const Color(0xFF000000) : const Color(0xFFEDEDED);
  static Color get warn => light ? const Color(0xFF8A8A8A) : const Color(0xFF9E9E9E);
  static Color get err => light ? const Color(0xFF000000) : const Color(0xFFFFFFFF);
  static Color get dialog => light ? const Color(0xFFFFFFFF) : const Color(0xFF141414);
  static Color get sheet => light ? const Color(0xCCFFFFFF) : const Color(0xCC0A0A0A);
  static Color get snack => const Color(0xEE161616);
  static Color get snackText => const Color(0xFFFFFFFF);
  static Color get bubbleA => light ? const Color(0xFFE8E8E8) : const Color(0xFF2A2A2A);
  static Color get bubbleB => light ? const Color(0xFFDCDCDC) : const Color(0xFF3D3D3D);
  static Color get island => light ? const Color(0xF4FFFFFF) : const Color(0xF4000000);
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
  final base = C.light ? ThemeData.light(useMaterial3: true) : ThemeData.dark(useMaterial3: true);
  OutlineInputBorder b(Color c, [double w = 1]) =>
      OutlineInputBorder(borderRadius: BorderRadius.circular(16), borderSide: BorderSide(color: c, width: w));
  return base.copyWith(
    scaffoldBackgroundColor: C.bg,
    colorScheme: C.light
        ? ColorScheme.light(primary: C.blue, secondary: C.cyan, tertiary: C.purple, surface: C.bg2, error: C.err)
        : ColorScheme.dark(primary: C.blue, secondary: C.cyan, tertiary: C.purple, surface: C.bg2, error: C.err),
    textTheme: base.textTheme.apply(bodyColor: C.text, displayColor: C.text),
    inputDecorationTheme: InputDecorationTheme(
      filled: true,
      fillColor: C.fg.o(0.06),
      border: b(C.fg.o(0.18)),
      enabledBorder: b(C.fg.o(0.18)),
      focusedBorder: b(C.cyan, 1.4),
      errorBorder: b(C.err),
      focusedErrorBorder: b(C.err, 1.4),
      labelStyle: TextStyle(color: C.text2),
      hintStyle: TextStyle(color: C.text2.o(0.6)),
      contentPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 14),
    ),
    snackBarTheme: SnackBarThemeData(
      behavior: SnackBarBehavior.floating,
      backgroundColor: C.snack,
      contentTextStyle: TextStyle(color: C.snackText),
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
    ),
  );
}

/// Near-black background with slowly drifting blue light (so the glass always has something live behind it).
class AuroraBackground extends StatefulWidget {
  const AuroraBackground({super.key});
  @override
  State<AuroraBackground> createState() => _AuroraBackgroundState();
}

class _AuroraBackgroundState extends State<AuroraBackground> with SingleTickerProviderStateMixin {
  late final AnimationController _c = AnimationController(vsync: this, duration: const Duration(seconds: 16))..repeat();

  @override
  void dispose() {
    _c.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return Stack(children: [
      Container(
        decoration: BoxDecoration(
          gradient: LinearGradient(begin: Alignment.topCenter, end: Alignment.bottomCenter, colors: [C.bg2, C.bg, C.deep]),
        ),
      ),
      RepaintBoundary(
        child: AnimatedBuilder(
          animation: _c,
          builder: (context, _) {
            final a = _c.value * 6.2831853;
            return Stack(children: [
              Positioned(top: -170 + 40 * math.sin(a), right: -120 + 30 * math.cos(a), child: _orb(400, C.fg.o(0.16))),
              Positioned(top: 300 + 50 * math.cos(a), left: -200 + 40 * math.sin(a), child: _orb(400, C.fg.o(0.09))),
              Positioned(bottom: 60 + 40 * math.sin(a + 2), right: -160 + 50 * math.cos(a + 1), child: _orb(360, C.fg.o(0.07))),
            ]);
          },
        ),
      ),
      const Positioned.fill(child: RepaintBoundary(child: CustomPaint(painter: _BeamPainter()))),
    ]);
  }

  Widget _orb(double s, Color c) => Container(
        width: s,
        height: s,
        decoration: BoxDecoration(shape: BoxShape.circle, gradient: RadialGradient(colors: [c, c.o(0)])),
      );
}

class _BeamPainter extends CustomPainter {
  const _BeamPainter();
  @override
  void paint(Canvas canvas, Size s) {
    final p = Path()
      ..moveTo(s.width * 0.20, s.height * 1.02)
      ..cubicTo(s.width * 0.55, s.height * 0.86, s.width * 0.75, s.height * 0.70, s.width * 1.05, s.height * 0.56);
    final glow = Paint()
      ..style = PaintingStyle.stroke
      ..strokeWidth = 34
      ..color = C.fg.o(0.12)
      ..maskFilter = const MaskFilter.blur(BlurStyle.normal, 30);
    final core = Paint()
      ..style = PaintingStyle.stroke
      ..strokeWidth = 2.2
      ..color = C.fg.o(0.38)
      ..maskFilter = const MaskFilter.blur(BlurStyle.normal, 1.5);
    canvas.drawPath(p, glow);
    canvas.drawPath(p, core);
  }

  @override
  bool shouldRepaint(covariant CustomPainter oldDelegate) => false;
}

/// Liquid-glass edge: bright specular rim (top-left / bottom-right), soft inner glow and a top sheen.
class GlassRimPainter extends CustomPainter {
  final double radius;
  final Color? accent;
  final double strength;
  const GlassRimPainter(this.radius, {this.accent, this.strength = 1});

  @override
  void paint(Canvas canvas, Size s) {
    if (s.isEmpty) return;
    final acc = accent ?? C.cyan;
    final rect = Offset.zero & s;
    final rr = RRect.fromRectAndRadius(rect, Radius.circular(radius));
    // top sheen
    canvas.save();
    canvas.clipRRect(rr);
    canvas.drawRect(
      Rect.fromLTWH(0, 0, s.width, s.height * 0.55),
      Paint()..shader = LinearGradient(begin: Alignment.topCenter, end: Alignment.bottomCenter, colors: [C.fg.o(0.17 * strength), C.fg.o(0)]).createShader(Rect.fromLTWH(0, 0, s.width, s.height * 0.55)),
    );
    // inner glow along the edge (gives the "thick glass" feel)
    canvas.drawRRect(
      rr.deflate(1.5),
      Paint()
        ..style = PaintingStyle.stroke
        ..strokeWidth = 7
        ..maskFilter = const MaskFilter.blur(BlurStyle.normal, 5)
        ..shader = LinearGradient(begin: Alignment.topLeft, end: Alignment.bottomRight, colors: [C.fg.o(0.20 * strength), C.fg.o(0.0), acc.o(0.16 * strength)], stops: [0, 0.55, 1]).createShader(rect),
    );
    canvas.restore();
    // crisp specular rim
    canvas.drawRRect(
      rr.deflate(0.7),
      Paint()
        ..style = PaintingStyle.stroke
        ..strokeWidth = 1.3
        ..shader = LinearGradient(
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
          colors: [C.fg.o(0.85 * strength), C.fg.o(0.12), C.fg.o(0.06), acc.o(0.55 * strength)],
          stops: const [0, 0.38, 0.66, 1],
        ).createShader(rect),
    );
  }

  @override
  bool shouldRepaint(covariant GlassRimPainter o) => o.radius != radius || o.accent != accent || o.strength != strength;
}

/// A real frosted liquid-glass panel: blurs whatever is behind it, then adds light on top.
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
        final inner = CustomPaint(
          foregroundPainter: GlassRimPainter(radius, accent: tint ?? C.cyan),
          child: Container(
            padding: padding,
            decoration: BoxDecoration(
              borderRadius: r,
              gradient: LinearGradient(
                begin: Alignment.topLeft,
                end: Alignment.bottomRight,
                colors: tint == null
                    ? [C.fg.o(0.07 + GlassCfg.fill * 0.5), C.deep.o(0.08 + GlassCfg.fill * 0.8)]
                    : [tint!.o(0.18), C.deep.o(0.14 + GlassCfg.fill * 0.6)],
              ),
            ),
            child: child,
          ),
        );
        return ClipRRect(
          borderRadius: r,
          child: BackdropFilter(
            filter: ImageFilter.blur(sigmaX: GlassCfg.blur, sigmaY: GlassCfg.blur),
            child: onTap == null ? inner : Pressable(onTap: onTap, child: inner),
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
  final List<Color>? colors;
  const GradientButton(
      {super.key, required this.label, this.icon, this.onPressed, this.busy = false, this.colors});

  @override
  Widget build(BuildContext context) {
    final enabled = onPressed != null && !busy;
    final cols = colors ?? [C.blue, C.purple];
    return Opacity(
      opacity: enabled ? 1 : 0.5,
      child: Pressable(
          onTap: enabled ? onPressed : null,
          child: Container(
            height: 52,
            decoration: BoxDecoration(
              borderRadius: BorderRadius.circular(16),
              gradient: LinearGradient(colors: cols),
              boxShadow: [BoxShadow(color: cols.last.o(0.35), blurRadius: 18, offset: const Offset(0, 6))],
              border: Border.all(color: C.onAccent.o(0.25)),
            ),
            child: Center(
              child: busy
                  ? SizedBox(width: 22, height: 22, child: CircularProgressIndicator(strokeWidth: 2.4, color: C.onAccent))
                  : Row(mainAxisSize: MainAxisSize.min, children: [
                      if (icon != null) ...[Icon(icon, size: 20, color: C.onAccent), SizedBox(width: 8)],
                      Flexible(child: Text(label, style: TextStyle(fontWeight: FontWeight.w700, fontSize: 15, color: C.onAccent))),
                    ]),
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
      child: Pressable(
          onTap: onPressed,
          child: Container(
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
  final Color? color;
  final IconData? icon;
  const Pill(this.text, {super.key, this.color, this.icon});
  @override
  Widget build(BuildContext context) {
    final c = color ?? C.cyan;
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
      decoration: BoxDecoration(color: c.o(0.14), borderRadius: BorderRadius.circular(30), border: Border.all(color: c.o(0.4))),
      child: Row(mainAxisSize: MainAxisSize.min, children: [
        if (icon != null) ...[Icon(icon, size: 13, color: c), const SizedBox(width: 5)],
        Flexible(child: Text(text, style: TextStyle(color: c, fontSize: 11.5, fontWeight: FontWeight.w700))),
      ]),
    );
  }
}

class BrandMark extends StatelessWidget {
  const BrandMark({super.key});
  @override
  Widget build(BuildContext context) => Row(mainAxisSize: MainAxisSize.min, children: [
        ClipRRect(borderRadius: BorderRadius.circular(10), child: Image.asset('assets/icon/logo.png', width: 34, height: 34)),
        const SizedBox(width: 8),
        const Text('xArt', style: TextStyle(fontSize: 18, fontWeight: FontWeight.w800)),
        const SizedBox(width: 4),
        Icon(Icons.verified_rounded, size: 16, color: C.blue),
      ]);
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
      padding: EdgeInsets.fromLTRB(18, MediaQuery.of(context).padding.top + 34, 18, 130),
      children: [
        SizedBox(height: 40, child: Row(children: [const BrandMark(), const Spacer(), if (action != null) action!])),
        const SizedBox(height: 14),
        Text(title, style: const TextStyle(fontSize: 24, fontWeight: FontWeight.w900)),
        if (subtitle != null) Padding(padding: EdgeInsets.only(top: 3), child: Text(subtitle!, style: TextStyle(color: C.text2, fontSize: 12.5))),
        const SizedBox(height: 14),
        for (var i = 0; i < children.length; i++) FadeSlideIn(delay: Duration(milliseconds: 60 * (i > 9 ? 9 : i)), child: children[i]),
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
        builder: (context, _, __) => CustomPaint(
          foregroundPainter: GlassRimPainter(radius, accent: border ?? C.cyan, strength: 0.7),
          child: Container(
            padding: padding,
            decoration: BoxDecoration(
              borderRadius: BorderRadius.circular(radius),
              gradient: LinearGradient(colors: [C.fg.o(0.05 + GlassCfg.fill * 0.5), C.deep.o(0.10 + GlassCfg.fill * 0.8)]),
            ),
            child: child,
          ),
        ),
      );
}

/// Press feedback: smooth scale-down + spring back.
class Pressable extends StatefulWidget {
  final Widget child;
  final VoidCallback? onTap;
  const Pressable({super.key, required this.child, this.onTap});
  @override
  State<Pressable> createState() => _PressableState();
}

class _PressableState extends State<Pressable> {
  bool down = false;
  @override
  Widget build(BuildContext context) => GestureDetector(
        behavior: HitTestBehavior.opaque,
        onTapDown: widget.onTap == null ? null : (_) => setState(() => down = true),
        onTapCancel: () => setState(() => down = false),
        onTapUp: (_) => setState(() => down = false),
        onTap: widget.onTap,
        child: AnimatedScale(
          scale: down ? 0.96 : 1,
          duration: Duration(milliseconds: down ? 90 : 320),
          curve: down ? Curves.easeOut : Curves.elasticOut,
          child: AnimatedOpacity(opacity: down ? 0.85 : 1, duration: const Duration(milliseconds: 120), child: widget.child),
        ),
      );
}

/// Soft entrance: fade + rise (+ tiny scale).
class FadeSlideIn extends StatelessWidget {
  final Widget child;
  final Duration delay;
  const FadeSlideIn({super.key, required this.child, this.delay = Duration.zero});
  @override
  Widget build(BuildContext context) => TweenAnimationBuilder<double>(
        tween: Tween(begin: 0, end: 1),
        duration: Duration(milliseconds: 520) + delay,
        curve: Interval(delay.inMilliseconds / (520 + delay.inMilliseconds), 1, curve: Curves.easeOutCubic),
        builder: (context, v, ch) => Opacity(
          opacity: v,
          child: Transform.translate(offset: Offset(0, 22 * (1 - v)), child: Transform.scale(scale: 0.97 + 0.03 * v, child: ch)),
        ),
        child: child,
      );
}
