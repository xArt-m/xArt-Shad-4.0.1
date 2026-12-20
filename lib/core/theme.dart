import 'dart:math' as math;
import 'dart:ui';
import 'package:flutter/material.dart';

class C {
  static const bg = Color(0xFF04060C);
  static const bg2 = Color(0xFF0B1220);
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

/// 10 built-in themes + 3 global UI shells + lightweight mode for low-end phones.
class ThemePreset {
  final String id;
  final String nameFa;
  final String nameEn;
  final Color bg;
  final Color bg2;
  final Color primary;
  final Color accent;
  final Color tertiary;
  final bool light;
  const ThemePreset({
    required this.id,
    required this.nameFa,
    required this.nameEn,
    required this.bg,
    required this.bg2,
    required this.primary,
    required this.accent,
    required this.tertiary,
    this.light = false,
  });
}

enum ShellStyle { classic, prism, lite }

class AppThemes {
  static const List<ThemePreset> all = [
    ThemePreset(id: 'midnight', nameFa: 'نیمه‌شب مایع', nameEn: 'Liquid Midnight', bg: Color(0xFF04060C), bg2: Color(0xFF0B1220), primary: Color(0xFF168CFF), accent: Color(0xFF55DFFF), tertiary: Color(0xFF866BFF)),
    ThemePreset(id: 'oled', nameFa: 'کربن OLED', nameEn: 'OLED Carbon', bg: Color(0xFF000000), bg2: Color(0xFF0A0A0D), primary: Color(0xFFFFFFFF), accent: Color(0xFFD1D5DB), tertiary: Color(0xFF6B7280)),
    ThemePreset(id: 'prism_ice', nameFa: 'یخ پریزم', nameEn: 'Prism Ice', bg: Color(0xFFF3F6FC), bg2: Color(0xFFFFFFFF), primary: Color(0xFF2563EB), accent: Color(0xFF06B6D4), tertiary: Color(0xFF7C3AED), light: true),
    ThemePreset(id: 'ocean', nameFa: 'اقیانوس شیشه‌ای', nameEn: 'Ocean Glass', bg: Color(0xFF03131E), bg2: Color(0xFF082334), primary: Color(0xFF0EA5E9), accent: Color(0xFF2DD4BF), tertiary: Color(0xFF38BDF8)),
    ThemePreset(id: 'emerald', nameFa: 'زمرد پالس', nameEn: 'Emerald Pulse', bg: Color(0xFF03140E), bg2: Color(0xFF08241A), primary: Color(0xFF10B981), accent: Color(0xFF34D399), tertiary: Color(0xFF22D3EE)),
    ThemePreset(id: 'sunset', nameFa: 'غروب درخشان', nameEn: 'Sunset Glow', bg: Color(0xFF14070B), bg2: Color(0xFF240E16), primary: Color(0xFFF97316), accent: Color(0xFFFB7185), tertiary: Color(0xFFFACC15)),
    ThemePreset(id: 'violet', nameFa: 'بنفش رویال', nameEn: 'Royal Violet', bg: Color(0xFF0B0618), bg2: Color(0xFF160D2C), primary: Color(0xFF8B5CF6), accent: Color(0xFFC084FC), tertiary: Color(0xFF38BDF8)),
    ThemePreset(id: 'rose', nameFa: 'رز کوارتز', nameEn: 'Rose Quartz', bg: Color(0xFF14060E), bg2: Color(0xFF250D1A), primary: Color(0xFFEC4899), accent: Color(0xFFF472B6), tertiary: Color(0xFFA78BFA)),
    ThemePreset(id: 'amber', nameFa: 'کهربا طلایی', nameEn: 'Amber Gold', bg: Color(0xFF120D04), bg2: Color(0xFF211808), primary: Color(0xFFF59E0B), accent: Color(0xFFFBBF24), tertiary: Color(0xFFFB7185)),
    ThemePreset(id: 'slate', nameFa: 'سربی مونو', nameEn: 'Slate Mono', bg: Color(0xFF0B0E14), bg2: Color(0xFF141923), primary: Color(0xFF94A3B8), accent: Color(0xFFE2E8F0), tertiary: Color(0xFF64748B)),
  ];

  static ThemePreset byId(String id) {
    for (final t in all) {
      if (t.id == id) return t;
    }
    return all.first;
  }
}

/// Global glass tuning, changed from Settings.
class GlassCfg {
  static final ValueNotifier<double> level = ValueNotifier<double>(0.10); // surface opacity
  static final ValueNotifier<String> themeId = ValueNotifier<String>('midnight');
  static final ValueNotifier<ShellStyle> shell = ValueNotifier<ShellStyle>(ShellStyle.prism);
  static final ValueNotifier<bool> liteMode = ValueNotifier<bool>(false);
  static double get fill => liteMode.value ? 0.14 : level.value;
  static double get blur => liteMode.value ? 0 : (16 + level.value * 36);
  static ThemePreset get current => AppThemes.byId(themeId.value);
}

/// Smooth spring bubble popup dialog inspired by Prism UI / FlClash.
Future<T?> showBubbleDialog<T>({
  required BuildContext context,
  required WidgetBuilder builder,
  bool barrierDismissible = true,
}) {
  return showGeneralDialog<T>(
    context: context,
    barrierDismissible: barrierDismissible,
    barrierLabel: 'Dismiss',
    barrierColor: Colors.black.withValues(alpha: 0.45),
    transitionDuration: const Duration(milliseconds: 280),
    pageBuilder: (ctx, a1, a2) => Center(
      child: Material(type: MaterialType.transparency, child: builder(ctx)),
    ),
    transitionBuilder: (ctx, anim, sec, child) {
      final curved = CurvedAnimation(parent: anim, curve: Curves.easeOutBack, reverseCurve: Curves.easeInCubic);
      return FadeTransition(
        opacity: anim,
        child: ScaleTransition(
          scale: Tween<double>(begin: 0.86, end: 1.0).animate(curved),
          child: child,
        ),
      );
    },
  );
}

ThemeData buildTheme([ThemePreset? preset]) {
  final p = preset ?? GlassCfg.current;
  final base = p.light ? ThemeData.light(useMaterial3: true) : ThemeData.dark(useMaterial3: true);
  final fg = p.light ? const Color(0xFF0F172A) : C.text;
  final fg2 = p.light ? const Color(0xFF475569) : C.text2;
  OutlineInputBorder b(Color c, [double w = 1]) =>
      OutlineInputBorder(borderRadius: BorderRadius.circular(16), borderSide: BorderSide(color: c, width: w));
  return base.copyWith(
    scaffoldBackgroundColor: p.bg,
    colorScheme: p.light
        ? ColorScheme.light(primary: p.primary, secondary: p.accent, tertiary: p.tertiary, surface: p.bg2, error: C.err)
        : ColorScheme.dark(primary: p.primary, secondary: p.accent, tertiary: p.tertiary, surface: p.bg2, error: C.err),
    textTheme: base.textTheme.apply(bodyColor: fg, displayColor: fg),
    inputDecorationTheme: InputDecorationTheme(
      filled: true,
      fillColor: (p.light ? Colors.black : Colors.white).o(0.06),
      border: b((p.light ? Colors.black : Colors.white).o(0.16)),
      enabledBorder: b((p.light ? Colors.black : Colors.white).o(0.16)),
      focusedBorder: b(p.accent, 1.4),
      errorBorder: b(C.err),
      focusedErrorBorder: b(C.err, 1.4),
      labelStyle: TextStyle(color: fg2),
      hintStyle: TextStyle(color: fg2.o(0.65)),
      contentPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 14),
    ),
    snackBarTheme: SnackBarThemeData(
      behavior: SnackBarBehavior.floating,
      backgroundColor: p.light ? const Color(0xEEFFFFFF) : const Color(0xEE1B2538),
      contentTextStyle: TextStyle(color: fg),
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
    return ValueListenableBuilder<String>(
      valueListenable: GlassCfg.themeId,
      builder: (context, _, __) {
        final p = GlassCfg.current;
        return ValueListenableBuilder<bool>(
          valueListenable: GlassCfg.liteMode,
          builder: (context, lite, __) {
            return Stack(children: [
              Container(
                decoration: BoxDecoration(
                  gradient: LinearGradient(
                    begin: Alignment.topCenter,
                    end: Alignment.bottomCenter,
                    colors: [p.bg2, p.bg, p.light ? const Color(0xFFE8EEF7) : const Color(0xFF020408)],
                  ),
                ),
              ),
              if (!lite)
                RepaintBoundary(
                  child: AnimatedBuilder(
                    animation: _c,
                    builder: (context, _) {
                      final a = _c.value * 6.2831853;
                      return Stack(children: [
                        Positioned(top: -170 + 40 * math.sin(a), right: -120 + 30 * math.cos(a), child: _orb(400, p.primary.o(p.light ? 0.16 : 0.30))),
                        Positioned(top: 300 + 50 * math.cos(a), left: -200 + 40 * math.sin(a), child: _orb(400, p.tertiary.o(p.light ? 0.12 : 0.18))),
                        Positioned(bottom: 60 + 40 * math.sin(a + 2), right: -160 + 50 * math.cos(a + 1), child: _orb(360, p.accent.o(p.light ? 0.10 : 0.14))),
                      ]);
                    },
                  ),
                ),
              if (!lite && !p.light) const Positioned.fill(child: RepaintBoundary(child: CustomPaint(painter: _BeamPainter()))),
            ]);
          },
        );
      },
    );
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
      ..color = C.blue.o(0.20)
      ..maskFilter = const MaskFilter.blur(BlurStyle.normal, 30);
    final core = Paint()
      ..style = PaintingStyle.stroke
      ..strokeWidth = 2.2
      ..color = C.cyan.o(0.55)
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
  final Color accent;
  final double strength;
  const GlassRimPainter(this.radius, {this.accent = C.cyan, this.strength = 1});

  @override
  void paint(Canvas canvas, Size s) {
    if (s.isEmpty) return;
    final rect = Offset.zero & s;
    final rr = RRect.fromRectAndRadius(rect, Radius.circular(radius));
    // top sheen
    canvas.save();
    canvas.clipRRect(rr);
    canvas.drawRect(
      Rect.fromLTWH(0, 0, s.width, s.height * 0.55),
      Paint()..shader = LinearGradient(begin: Alignment.topCenter, end: Alignment.bottomCenter, colors: [Colors.white.o(0.17 * strength), Colors.white.o(0)]).createShader(Rect.fromLTWH(0, 0, s.width, s.height * 0.55)),
    );
    // inner glow along the edge (gives the "thick glass" feel)
    canvas.drawRRect(
      rr.deflate(1.5),
      Paint()
        ..style = PaintingStyle.stroke
        ..strokeWidth = 7
        ..maskFilter = const MaskFilter.blur(BlurStyle.normal, 5)
        ..shader = LinearGradient(begin: Alignment.topLeft, end: Alignment.bottomRight, colors: [Colors.white.o(0.20 * strength), Colors.white.o(0.0), accent.o(0.16 * strength)], stops: const [0, 0.55, 1]).createShader(rect),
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
          colors: [Colors.white.o(0.85 * strength), Colors.white.o(0.12), Colors.white.o(0.06), accent.o(0.55 * strength)],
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
    return ListenableBuilder(
      listenable: Listenable.merge([GlassCfg.level, GlassCfg.themeId, GlassCfg.shell, GlassCfg.liteMode]),
      builder: (context, _) {
        final p = GlassCfg.current;
        final lite = GlassCfg.liteMode.value || GlassCfg.shell.value == ShellStyle.lite;
        final isPrism = GlassCfg.shell.value == ShellStyle.prism;
        final effRadius = isPrism ? radius + 2 : radius;
        final r = BorderRadius.circular(effRadius);
        final surfaceTop = p.light ? Colors.white.o(0.72) : Colors.white.o(0.06 + GlassCfg.fill * 0.45);
        final surfaceBot = p.light ? Colors.white.o(0.48) : const Color(0xFF0A1226).o(0.10 + GlassCfg.fill * 0.72);
        final inner = CustomPaint(
          foregroundPainter: lite ? null : GlassRimPainter(effRadius, accent: tint ?? p.accent, strength: isPrism ? 1.15 : 0.85),
          child: Container(
            padding: padding,
            decoration: BoxDecoration(
              borderRadius: r,
              border: lite ? Border.all(color: (p.light ? Colors.black : Colors.white).o(0.10)) : null,
              gradient: LinearGradient(
                begin: Alignment.topLeft,
                end: Alignment.bottomRight,
                colors: tint == null ? [surfaceTop, surfaceBot] : [tint!.o(0.20), surfaceBot],
              ),
            ),
            child: child,
          ),
        );
        return ClipRRect(
          borderRadius: r,
          child: lite
              ? (onTap == null ? inner : Pressable(onTap: onTap, child: inner))
              : BackdropFilter(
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
  final List<Color> colors;
  const GradientButton(
      {super.key, required this.label, this.icon, this.onPressed, this.busy = false, this.colors = const [C.blue, C.purple]});

  @override
  Widget build(BuildContext context) {
    final enabled = onPressed != null && !busy;
    return Opacity(
      opacity: enabled ? 1 : 0.5,
      child: Pressable(
          onTap: enabled ? onPressed : null,
          child: Container(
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

class BrandMark extends StatelessWidget {
  const BrandMark({super.key});
  @override
  Widget build(BuildContext context) => Row(mainAxisSize: MainAxisSize.min, children: [
        ClipRRect(borderRadius: BorderRadius.circular(10), child: Image.asset('assets/icon/logo.png', width: 34, height: 34)),
        const SizedBox(width: 8),
        const Text('xArt', style: TextStyle(fontSize: 18, fontWeight: FontWeight.w800)),
        const SizedBox(width: 4),
        const Icon(Icons.verified_rounded, size: 16, color: C.blue),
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
        if (subtitle != null) Padding(padding: const EdgeInsets.only(top: 3), child: Text(subtitle!, style: const TextStyle(color: C.text2, fontSize: 12.5))),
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
              gradient: LinearGradient(colors: [Colors.white.o(0.05 + GlassCfg.fill * 0.5), const Color(0xFF0A1226).o(0.10 + GlassCfg.fill * 0.8)]),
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
