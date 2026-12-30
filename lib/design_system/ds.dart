import 'dart:ui';
import 'package:flutter/material.dart';
import '../core/theme.dart' show GlassCfg;
import '../localization/art_strings.dart';

/// Single design system for X.Art Shad 5.0.2+.
/// Deep black / charcoal / soft white, glassmorphism, iOS-like motion.
/// Two palettes only: Light and Dark (driven by the active theme preset).
class DS {
  static bool get light => GlassCfg.current.light;

  static Color get bg => light ? const Color(0xFFEDEFF4) : const Color(0xFF000000);
  static Color get bg2 => light ? const Color(0xFFFFFFFF) : const Color(0xFF0A0A0C);
  static Color get charcoal => light ? const Color(0xFFE2E5EC) : const Color(0xFF16161A);
  static Color get fg => light ? const Color(0xFF0A0A0C) : const Color(0xFFF7F7FA);
  static Color get fg2 => light ? const Color(0xFF4A505C) : const Color(0xFF9A9AA5);
  static Color get fg3 => light ? const Color(0xFF6E7480) : const Color(0xFF6B6B76);
  static Color get line => light ? const Color(0x1F000000) : const Color(0x24FFFFFF);
  static Color get glassTop => light ? const Color(0xFFFFFFFF) : const Color(0x14FFFFFF);
  static Color get glassBottom => light ? const Color(0xFFFAFBFD) : const Color(0x0AFFFFFF);
  static Color get accent => light ? const Color(0xFF111114) : const Color(0xFFFFFFFF);
  static Color get ok => light ? const Color(0xFF0F8A5F) : const Color(0xFF35D49A);
  static Color get warn => light ? const Color(0xFFB47200) : const Color(0xFFFFB84D);
  static Color get err => light ? const Color(0xFFC0273D) : const Color(0xFFFF647C);

  static const double rSm = 12;
  static const double rMd = 18;
  static const double rLg = 26;
  static const double gap = 14;

  /// Frosted glass surface. `blur` can be disabled for long lists (perf).
  /// Frosted surface. In Light mode it is nearly opaque so text can never be
  /// washed out by whatever sits behind it; in Dark mode it stays translucent.
  static BoxDecoration glass({double radius = rLg, double alpha = 1}) => BoxDecoration(
        borderRadius: BorderRadius.circular(radius),
        border: Border.all(color: DS.light ? const Color(0x1A000000) : const Color(0x1CFFFFFF), width: 0.9),
        gradient: LinearGradient(
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
          colors: light
              ? [const Color(0xFFFFFFFF).withValues(alpha: alpha), const Color(0xFFFAFBFD).withValues(alpha: alpha)]
              : [Colors.white.withValues(alpha: 0.075 * alpha), const Color(0xFF0C0C10).withValues(alpha: 0.55 * alpha)],
        ),
      );

  static List<BoxShadow> get softShadow => [
        BoxShadow(
          color: light ? const Color(0x14000000) : const Color(0x66000000),
          blurRadius: 24,
          spreadRadius: -6,
          offset: const Offset(0, 10),
        ),
      ];

  static TextStyle get h1 => TextStyle(fontSize: 26, fontWeight: FontWeight.w800, letterSpacing: -0.6, color: fg);
  static TextStyle get h2 => TextStyle(fontSize: 19, fontWeight: FontWeight.w700, letterSpacing: -0.2, color: fg);
  static TextStyle get body => TextStyle(fontSize: 14.5, height: 1.45, color: fg);
  static TextStyle get caption => TextStyle(fontSize: 12, height: 1.35, color: fg2);
  static TextStyle get micro => TextStyle(fontSize: 10.5, fontWeight: FontWeight.w700, letterSpacing: 1.1, color: fg3);
}

/// Bubble-shaped glass dialog (confirmations, quick menus, small settings).
///
/// Stage E3: every popup in the app goes through this one function, so motion,
/// barrier, de-duplication and Back handling are identical everywhere:
/// scale + fade from the touched point (or centre), reverse on close, a `tag`
/// that prevents the same popup from opening twice on rapid taps, and a
/// `anchor` that keeps the bubble inside the safe area next to the finger.
final Set<String> _artPopupTags = <String>{};

bool artPopupOpen(String tag) => _artPopupTags.contains(tag);

Future<T?> showArtBubble<T>({
  required BuildContext context,
  required WidgetBuilder builder,
  Offset? anchor,
  String? tag,
  bool dismissible = true,
  double maxWidth = 380,
}) async {
  if (tag != null) {
    if (_artPopupTags.contains(tag)) return null;
    _artPopupTags.add(tag);
  }
  final media = MediaQuery.of(context);
  try {
    return await showGeneralDialog<T>(
      context: context,
      barrierDismissible: dismissible,
      barrierLabel: 'sheet',
      barrierColor: DS.light ? const Color(0x33000000) : const Color(0x99000000),
      transitionDuration: media.disableAnimations
          ? Duration.zero
          : const Duration(milliseconds: 220),
      pageBuilder: (ctx, _, __) => const SizedBox.shrink(),
      transitionBuilder: (ctx, anim, _, __) {
        final c = CurvedAnimation(parent: anim, curve: Curves.easeOutCubic,
            reverseCurve: Curves.easeInCubic);
        final card = Material(
          type: MaterialType.transparency,
          child: GlassCard(child: builder(ctx)),
        );
        final body = ConstrainedBox(
          constraints: BoxConstraints(
            maxWidth: maxWidth,
            maxHeight: media.size.height * 0.80,
          ),
          child: card,
        );
        if (anchor == null) {
          return FadeTransition(
            opacity: c,
            child: ScaleTransition(
              scale: Tween<double>(begin: 0.94, end: 1).animate(c),
              child: SafeArea(
                child: Center(
                  child: Padding(
                    padding: const EdgeInsets.symmetric(horizontal: 20),
                    child: body,
                  ),
                ),
              ),
            ),
          );
        }
        return FadeTransition(
          opacity: c,
          child: ScaleTransition(
            scale: Tween<double>(begin: 0.90, end: 1).animate(c),
            alignment: _alignFor(anchor, media),
            child: _AnchoredPopup(anchor: anchor, safe: media.padding, child: body),
          ),
        );
      },
    );
  } finally {
    if (tag != null) _artPopupTags.remove(tag);
  }
}

/// Kept for existing call sites: same engine, optional anchor.
Future<T?> showArtSheet<T>({
  required BuildContext context,
  required WidgetBuilder builder,
  bool dismissible = true,
  Offset? anchor,
  String? tag,
}) =>
    showArtBubble<T>(context: context, builder: builder, dismissible: dismissible,
        anchor: anchor, tag: tag);

Alignment _alignFor(Offset anchor, MediaQueryData media) {
  final dx = media.size.width == 0 ? 0.5 : anchor.dx / media.size.width;
  final dy = media.size.height == 0 ? 0.5 : anchor.dy / media.size.height;
  return Alignment(dx * 2 - 1, dy * 2 - 1);
}

class _AnchoredPopup extends StatelessWidget {
  final Offset anchor;
  final EdgeInsets safe;
  final Widget child;
  const _AnchoredPopup({required this.anchor, required this.safe, required this.child});

  @override
  Widget build(BuildContext context) {
    return LayoutBuilder(builder: (context, c) {
      final w = c.maxWidth, h = c.maxHeight;
      double left = anchor.dx + 10;
      double top = anchor.dy + 10;
      const approxW = 320.0, approxH = 220.0;
      if (left + approxW > w - safe.right) left = anchor.dx - approxW - 10;
      if (top + approxH > h - safe.bottom) top = anchor.dy - approxH - 10;
      left = left.clamp(safe.left + 8, (w - safe.right - approxW - 8).clamp(0.0, w));
      top = top.clamp(safe.top + 8, (h - safe.bottom - approxH - 8).clamp(0.0, h));
      return Stack(children: [
        Positioned(left: left, top: top, child: child),
      ]);
    });
  }
}

/// Frosted card with blur, used for all main surfaces.
class GlassCard extends StatelessWidget {
  final Widget child;
  final EdgeInsetsGeometry padding;
  final double radius;
  final Color? tint;
  final VoidCallback? onTap;
  final bool blur;
  const GlassCard({
    super.key,
    required this.child,
    this.padding = const EdgeInsets.all(16),
    this.radius = DS.rLg,
    this.tint,
    this.onTap,
    this.blur = false,
  });

  @override
  Widget build(BuildContext context) {
    final content = ClipRRect(
      borderRadius: BorderRadius.circular(radius),
      child: Container(
        padding: padding,
        decoration: DS.glass(radius: radius),
        child: child,
      ),
    );
    final box = DecoratedBox(
      decoration: BoxDecoration(borderRadius: BorderRadius.circular(radius), boxShadow: DS.softShadow),
      // Blur is opt-in only: a full-screen stack of BackdropFilters produces the
      // white haze seen on real Android devices, so cards stay flat by default.
      child: blur
          ? ClipRRect(
              borderRadius: BorderRadius.circular(radius),
              child: BackdropFilter(
                filter: ImageFilter.blur(sigmaX: 10, sigmaY: 10),
                child: content,
              ),
            )
          : content,
    );
    if (onTap == null) return box;
    return GestureDetector(behavior: HitTestBehavior.opaque, onTap: onTap, child: box);
  }
}

/// Small translucent pill used for statuses and metadata.
class ArtPill extends StatelessWidget {
  final String text;
  final Color? color;
  final IconData? icon;
  const ArtPill(this.text, {super.key, this.color, this.icon});

  @override
  Widget build(BuildContext context) {
    final c = color ?? DS.fg2;
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 4),
      decoration: BoxDecoration(
        color: c.withValues(alpha: 0.12),
        borderRadius: BorderRadius.circular(20),
        border: Border.all(color: c.withValues(alpha: 0.28), width: 0.7),
      ),
      child: Row(mainAxisSize: MainAxisSize.min, children: [
        if (icon != null) ...[Icon(icon, size: 12, color: c), const SizedBox(width: 4)],
        Text(text, style: TextStyle(color: c, fontSize: 11, fontWeight: FontWeight.w600, height: 1.1)),
      ]),
    );
  }
}

/// Primary action: solid in dark (white on black), inverted in light.
class ArtButton extends StatelessWidget {
  final String label;
  final IconData? icon;
  final VoidCallback? onTap;
  final bool busy;
  final bool ghost;
  final bool danger;
  const ArtButton({
    super.key,
    required this.label,
    this.icon,
    this.onTap,
    this.busy = false,
    this.ghost = false,
    this.danger = false,
  });

  @override
  Widget build(BuildContext context) {
    final enabled = onTap != null && !busy;
    final bgc = ghost ? Colors.transparent : (danger ? DS.err.withValues(alpha: 0.16) : DS.accent);
    final fgc = ghost ? DS.fg : (danger ? DS.err : (DS.light ? Colors.white : Colors.black));
    return Opacity(
      opacity: enabled ? 1 : 0.45,
      child: GestureDetector(
        behavior: HitTestBehavior.opaque,
        onTap: enabled ? onTap : null,
        child: AnimatedContainer(
          duration: const Duration(milliseconds: 180),
          height: 48,
          padding: const EdgeInsets.symmetric(horizontal: 18),
          decoration: BoxDecoration(
            color: bgc,
            borderRadius: BorderRadius.circular(16),
            border: Border.all(color: ghost ? DS.line : Colors.transparent),
          ),
          child: Center(
            child: busy
                ? SizedBox(
                    width: 18,
                    height: 18,
                    child: CircularProgressIndicator(strokeWidth: 2, color: fgc),
                  )
                : Row(mainAxisSize: MainAxisSize.min, children: [
                    if (icon != null) ...[Icon(icon, size: 18, color: fgc), const SizedBox(width: 8)],
                    Flexible(
                      child: Text(
                        label,
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: TextStyle(color: fgc, fontSize: 14, fontWeight: FontWeight.w700),
                      ),
                    ),
                  ]),
          ),
        ),
      ),
    );
  }
}

/// Section header for settings and lists.
class ArtSection extends StatelessWidget {
  final String title;
  final Widget? trailing;
  final List<Widget> children;
  const ArtSection({super.key, required this.title, required this.children, this.trailing});

  @override
  Widget build(BuildContext context) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(6, 20, 6, 10),
          child: Row(children: [
            Expanded(child: Text(title.toUpperCase(), style: DS.micro)),
            if (trailing != null) trailing!,
          ]),
        ),
        ...children,
      ],
    );
  }
}

/// Row inside a settings group.
class ArtRow extends StatelessWidget {
  final IconData icon;
  final String title;
  final String? subtitle;
  final Widget? trailing;
  final VoidCallback? onTap;
  final Color? iconColor;
  const ArtRow({
    super.key,
    required this.icon,
    required this.title,
    this.subtitle,
    this.trailing,
    this.onTap,
    this.iconColor,
  });

  @override
  Widget build(BuildContext context) {
    return GestureDetector(
      behavior: HitTestBehavior.opaque,
      onTap: onTap,
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 13),
        child: Row(children: [
          Container(
            width: 32,
            height: 32,
            decoration: BoxDecoration(
              color: (iconColor ?? DS.fg2).withValues(alpha: 0.12),
              borderRadius: BorderRadius.circular(10),
            ),
            child: Icon(icon, size: 17, color: iconColor ?? DS.fg),
          ),
          const SizedBox(width: 12),
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(title, style: TextStyle(fontSize: 14.5, fontWeight: FontWeight.w600, color: DS.fg)),
              if (subtitle != null)
                Padding(
                  padding: const EdgeInsets.only(top: 2),
                  child: Text(subtitle!, style: DS.caption),
                ),
            ]),
          ),
          const SizedBox(width: 8),
          trailing ??
              Icon(
                Directionality.of(context) == TextDirection.rtl
                    ? Icons.chevron_left_rounded
                    : Icons.chevron_right_rounded,
                size: 18,
                color: DS.fg3,
              ),
        ]),
      ),
    );
  }
}

class ArtDivider extends StatelessWidget {
  final double indent;
  const ArtDivider({super.key, this.indent = 60});
  @override
  Widget build(BuildContext context) => Divider(height: 1, thickness: 0.7, indent: indent, color: DS.line);
}

/// Art's portrait avatar — the single visual identity used across the app.
class ArtAvatar extends StatelessWidget {
  final double size;
  final bool ring;
  final bool speaking;
  const ArtAvatar({super.key, this.size = 34, this.ring = true, this.speaking = false});

  @override
  Widget build(BuildContext context) {
    return AnimatedContainer(
      duration: const Duration(milliseconds: 400),
      width: size,
      height: size,
      decoration: BoxDecoration(
        shape: BoxShape.circle,
        border: Border.all(
          color: speaking ? DS.fg : (DS.light ? const Color(0x22000000) : const Color(0x33FFFFFF)),
          width: ring ? 1.2 : 0,
        ),
        boxShadow: speaking ? [BoxShadow(color: DS.fg.withValues(alpha: 0.35), blurRadius: 16)] : null,
      ),
      clipBehavior: Clip.antiAlias,
      child: ClipOval(
        child: Image.asset(
          'assets/art/art_portrait.png',
          fit: BoxFit.cover,
          alignment: const Alignment(0, -0.55),
          errorBuilder: (_, __, ___) => Container(
            color: DS.charcoal,
            child: Center(child: Text('A', style: TextStyle(color: DS.fg, fontWeight: FontWeight.w800))),
          ),
        ),
      ),
    );
  }
}

/// Three-dot typing indicator.
class TypingDots extends StatefulWidget {
  final Color? color;
  const TypingDots({super.key, this.color});
  @override
  State<TypingDots> createState() => _TypingDotsState();
}

class _TypingDotsState extends State<TypingDots> with SingleTickerProviderStateMixin {
  late final AnimationController _c =
      AnimationController(vsync: this, duration: const Duration(milliseconds: 1100))..repeat();

  @override
  void dispose() {
    _c.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final c = widget.color ?? DS.fg2;
    return AnimatedBuilder(
      animation: _c,
      builder: (context, _) => Row(mainAxisSize: MainAxisSize.min, children: [
        for (var i = 0; i < 3; i++)
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: 2.5),
            child: Opacity(
              opacity: 0.25 + 0.75 * (0.5 + 0.5 * _sin((_c.value + i * 0.18) * 6.28318)),
              child: Container(
                width: 6,
                height: 6,
                decoration: BoxDecoration(color: c, shape: BoxShape.circle),
              ),
            ),
          ),
      ]),
    );
  }

  double _sin(double x) {
    final t = x % 6.28318;
    // cheap sine approximation is enough for a 3-dot pulse
    if (t < 3.14159) return (4 / 3.14159) * t - (4 / (3.14159 * 3.14159)) * t * t;
    final u = t - 3.14159;
    return -((4 / 3.14159) * u - (4 / (3.14159 * 3.14159)) * u * u);
  }
}

/// Empty-state block with a quiet icon and a caption.
class ArtEmpty extends StatelessWidget {
  final IconData icon;
  final String text;
  const ArtEmpty({super.key, required this.icon, required this.text});
  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.symmetric(vertical: 26, horizontal: 12),
        child: Column(children: [
          Icon(icon, size: 26, color: DS.fg3),
          const SizedBox(height: 10),
          Text(text, textAlign: TextAlign.center, style: DS.caption),
        ]),
      );
}

/// Trilingual label helper kept here so widgets import a single file.
String dsT(String key) => A.t(key);


/// Art's visual states. Every state is driven by real system meaning, never random.
enum ArtMood { idle, listening, thinking, speaking, working, happy, concerned }

/// Large portrait with a breathing state animation. One controller, cheap paint.
class ArtPortrait extends StatefulWidget {
  final ArtMood mood;
  final double size;
  final String? caption;
  const ArtPortrait({super.key, required this.mood, this.size = 62, this.caption});

  @override
  State<ArtPortrait> createState() => _ArtPortraitState();
}

class _ArtPortraitState extends State<ArtPortrait> with SingleTickerProviderStateMixin {
  late final AnimationController _c =
      AnimationController(vsync: this, duration: const Duration(milliseconds: 2600))..repeat(reverse: true);

  @override
  void dispose() {
    _c.dispose();
    super.dispose();
  }

  Color get _glow {
    switch (widget.mood) {
      case ArtMood.happy:
        return DS.ok;
      case ArtMood.concerned:
        return DS.err;
      case ArtMood.working:
        return DS.warn;
      case ArtMood.thinking:
      case ArtMood.listening:
        return DS.light ? const Color(0xFF3B4A63) : const Color(0xFF8FB4FF);
      case ArtMood.speaking:
      case ArtMood.idle:
        return DS.fg;
    }
  }

  String? get _defaultCaption {
    switch (widget.mood) {
      case ArtMood.thinking:
        return A.t('thinking');
      case ArtMood.working:
        return A.t('working');
      case ArtMood.listening:
        return A.t('listening');
      case ArtMood.happy:
        return A.t('done_ok');
      case ArtMood.concerned:
        return A.t('need_help');
      case ArtMood.speaking:
        return A.t('speaking');
      case ArtMood.idle:
        return A.t('idle_ready');
    }
  }

  @override
  Widget build(BuildContext context) {
    final s = widget.size;
    return AnimatedBuilder(
      animation: _c,
      builder: (context, _) {
        final t = _c.value;
        final pulse = widget.mood == ArtMood.idle ? 0.0 : 0.5 + 0.5 * t;
        final scale = 1 + (widget.mood == ArtMood.thinking ? 0.012 : 0.006) * t;
        return Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Transform.scale(
              scale: scale,
              child: Container(
                width: s,
                height: s,
                decoration: BoxDecoration(
                  shape: BoxShape.circle,
                  border: Border.all(color: _glow.withValues(alpha: 0.35 + 0.45 * pulse), width: 1.4),
                  boxShadow: [
                    BoxShadow(
                      color: _glow.withValues(alpha: 0.10 + 0.22 * pulse),
                      blurRadius: 14 + 8 * pulse,
                      spreadRadius: ifNegative(1),
                    ),
                  ],
                ),
                clipBehavior: Clip.antiAlias,
                child: Image.asset(
                  'assets/art/art_portrait.png',
                  fit: BoxFit.cover,
                  alignment: const Alignment(0, -0.52),
                  gaplessPlayback: true,
                  errorBuilder: (_, __, ___) => Container(
                    color: DS.charcoal,
                    child: Center(
                      child: Text('A', style: TextStyle(color: DS.fg, fontSize: s * 0.42, fontWeight: FontWeight.w800)),
                    ),
                  ),
                ),
              ),
            ),
            if ((widget.caption ?? _defaultCaption) != null)
              Padding(
                padding: const EdgeInsetsDirectional.only(start: 12),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Text(
                      widget.caption ?? _defaultCaption ?? '',
                      style: TextStyle(fontSize: 12, fontWeight: FontWeight.w700, color: _glow),
                    ),
                    const SizedBox(height: 2),
                    Text(A.t('local_engine'), style: DS.caption),
                  ],
                ),
              ),
          ],
        );
      },
    );
  }

  double ifNegative(double v) => v < 0 ? 0 : v;
}

/// Fade + rise entrance used by chat bubbles and list items.
class ArtEnter extends StatelessWidget {
  final Widget child;
  final bool animate;
  final int index;
  const ArtEnter({super.key, required this.child, this.animate = true, this.index = 0});

  @override
  Widget build(BuildContext context) {
    if (!animate) return child;
    return TweenAnimationBuilder<double>(
      tween: Tween(begin: 0, end: 1),
      duration: const Duration(milliseconds: 320),
      curve: Curves.easeOutCubic,
      builder: (context, v, ch) => Opacity(
        opacity: v,
        child: Transform.translate(offset: Offset(0, 10 * (1 - v)), child: ch),
      ),
      child: child,
    );
  }
}
