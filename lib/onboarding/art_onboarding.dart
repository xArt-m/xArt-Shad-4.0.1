import 'dart:math' as math;
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:shared_preferences/shared_preferences.dart';
import '../core/state.dart';
import '../design_system/ds.dart';
import '../localization/art_strings.dart';

const String kTermsVersion = '2026-12-v1';

/// Cinematic first-entry onboarding.
///
/// One continuous scene with a single character (Art):
///   1. black stage, Art walks in under a soft light
///   2. he raises a board: “What's your name?” (en / fa / ar)
///   3. the name is written on the board, smiling, camera pushes in
///   4. guidance bubbles appear while he takes a few calm steps
///   5. the terms question with a versioned consent
///   6. a cinematic door opens behind him and the camera walks through
///   7. “Welcome home, [Name].”
///
/// Only the first entry runs the full scene; afterwards [quickEntry] is used.
class ArtOnboarding extends StatefulWidget {
  final VoidCallback onDone;
  final bool replay;
  const ArtOnboarding({super.key, required this.onDone, this.replay = false});

  @override
  State<ArtOnboarding> createState() => _ArtOnboardingState();
}

class _ArtOnboardingState extends State<ArtOnboarding> with TickerProviderStateMixin {
  // 0 stage, 1 board, 2 writing, 3 guidance, 4 terms, 5 door, 6 done
  int _stage = 0;
  String _name = '';
  final TextEditingController _nameCtl = TextEditingController();
  final FocusNode _nameFocus = FocusNode();
  bool _nameCommitted = false;

  late final AnimationController _enter = AnimationController(vsync: this, duration: const Duration(milliseconds: 1600));
  late final AnimationController _float = AnimationController(vsync: this, duration: const Duration(seconds: 7))..repeat(reverse: true);
  late final AnimationController _write = AnimationController(vsync: this, duration: const Duration(milliseconds: 1500));
  late final AnimationController _bubble = AnimationController(vsync: this, duration: const Duration(milliseconds: 620));
  late final AnimationController _door = AnimationController(vsync: this, duration: const Duration(milliseconds: 1700));
  late final AnimationController _flash = AnimationController(vsync: this, duration: const Duration(milliseconds: 900));
  /// Continuous camera: one value for the whole scene, never reset between
  /// stages, so the view pushes in instead of cutting.
  late final AnimationController _camera = AnimationController(vsync: this, duration: const Duration(milliseconds: 2400));

  int _guideIndex = 0;
  bool _showTermsText = false;

  @override
  void initState() {
    super.initState();
    _enter.forward();
    _camera.animateTo(0.18, duration: const Duration(milliseconds: 4200), curve: Curves.linear);
    _runScene();
  }

  Future<void> _runScene() async {
    await Future<void>.delayed(const Duration(milliseconds: 1700));
    if (!mounted) return;
    setState(() => _stage = 1);
    await Future<void>.delayed(const Duration(milliseconds: 400));
    if (mounted) _nameFocus.requestFocus();
  }

  @override
  void dispose() {
    _nameCtl.dispose();
    _nameFocus.dispose();
    _enter.dispose();
    _float.dispose();
    _write.dispose();
    _bubble.dispose();
    _door.dispose();
    _flash.dispose();
    _camera.dispose();
    super.dispose();
  }

  Future<void> _commitName() async {
    final v = _nameCtl.text.trim();
    if (v.isEmpty) return;
    HapticFeedback.mediumImpact();
    _nameFocus.unfocus();
    setState(() {
      _name = v.length > 40 ? v.substring(0, 40) : v;
      _nameCommitted = true;
      _stage = 2;
    });
    await app.setUserName(v);
    _write.forward();
    await Future<void>.delayed(const Duration(milliseconds: 2200));
    if (!mounted) return;
    setState(() => _stage = 3);
    _nextBubble();
  }

  Future<void> _nextBubble() async {
    for (var i = 0; i < 8; i++) {
      if (!mounted) return;
      setState(() => _guideIndex = i);
      _bubble.forward(from: 0);
      await Future<void>.delayed(const Duration(milliseconds: 2600));
    }
    if (!mounted) return;
    setState(() => _stage = 4);
  }

  Future<void> _acceptTerms() async {
    HapticFeedback.selectionClick();
    final p = await SharedPreferences.getInstance();
    await p.setBool('onboarding_done_v5', true);
    await p.setBool('terms_accepted_v5', true);
    await p.setString('terms_version', kTermsVersion);
    await p.setInt('terms_accepted_at', DateTime.now().millisecondsSinceEpoch ~/ 1000);
    await p.setBool('art_full_intro_seen', true);
    setState(() => _stage = 5);
    _door.forward();
    await Future<void>.delayed(const Duration(milliseconds: 1200));
    _flash.forward();
    await Future<void>.delayed(const Duration(milliseconds: 1500));
    if (!mounted) return;
    setState(() => _stage = 6);
    await Future<void>.delayed(const Duration(milliseconds: 1400));
    if (!mounted) return;
    widget.onDone();
  }

  @override
  Widget build(BuildContext context) {
    final rtl = Directionality.of(context) == TextDirection.rtl;
    return Scaffold(
      backgroundColor: Colors.black,
      body: Stack(children: [
        // ---- ambient lighting
        const Positioned.fill(child: ColoredBox(color: Color(0xFF000000))),
        AnimatedBuilder(
          animation: _float,
          builder: (context, _) {
            final t = _float.value;
            return Positioned(
              top: -MediaQuery.of(context).size.height * 0.22 + 18 * math.sin(t * math.pi * 2),
              left: -60,
              child: Container(
                width: MediaQuery.of(context).size.width * 0.9,
                height: MediaQuery.of(context).size.height * 0.55,
                decoration: BoxDecoration(
                  shape: BoxShape.circle,
                  gradient: RadialGradient(colors: [
                    Colors.white.withValues(alpha: 0.10),
                    Colors.white.withValues(alpha: 0.0),
                  ]),
                ),
              ),
            );
          },
        ),
        // The doorway is part of the same world: it is always mounted once the
        // scene starts, so opening it never cuts to another screen.
        if (_stage >= 4) _doorway(),
        // ---- one continuous camera move around the whole stage
        Positioned.fill(
          child: AnimatedBuilder(
            animation: Listenable.merge([_camera, _door, _enter]),
            builder: (context, child) {
              final t = _camera.value.clamp(0.0, 1.0);
              final push = 1 + 0.05 * t + 0.16 * _door.value;
              final lift = -8 * t - 22 * _door.value;
              return Transform.translate(
                offset: Offset(0, lift),
                child: Transform.scale(scale: push, child: child),
              );
            },
            child: _stageWidget(rtl),
          ),
        ),
        if (_stage == 6) _welcomeHome(),
      ]),
    );
  }

  Widget _stageWidget(bool rtl) {
    final h = MediaQuery.of(context).size.height;
    final fade = CurvedAnimation(parent: _enter, curve: Curves.easeOutCubic);
    final artHeight = h * 0.52;
    final art = AnimatedBuilder(
      animation: Listenable.merge([_enter, _float, _bubble]),
      builder: (context, _) {
        final e = fade.value;
        final drift = 6 * math.sin(_float.value * math.pi * 2);
        final stepIn = _stage >= 3 ? 10.0 : 0.0;
        // The stage Art fades out as the doorway Art walks through it.
        final stepFade = _stage >= 5 ? (1 - _door.value).clamp(0.0, 1.0) : 1.0;
        return Opacity(
          opacity: e * stepFade,
          child: Transform.translate(
            offset: Offset((rtl ? -1.0 : 1.0) * (60 * (1 - e) - stepIn), drift),
            child: Transform.scale(
              scale: _stage >= 2 ? 1.0 + 0.04 * _door.value : 0.985 + 0.015 * e,
              child: Transform.translate(
                offset: Offset(0, _stage >= 5 ? 26 * _door.value : 0),
                child: SizedBox(
                  height: artHeight,
                  child: Image.asset(
                    'assets/art/art_portrait.png',
                    height: artHeight,
                    fit: BoxFit.contain,
                    alignment: Alignment.bottomCenter,
                    gaplessPlayback: true,
                    errorBuilder: (_, __, ___) => const _ArtFallback(),
                  ),
                ),
              ),
            ),
          ),
        );
      },
    );

    return Stack(children: [
      Align(alignment: Alignment.bottomCenter, child: art),
      // ---- board (name + welcome)
      if (_stage >= 1 && _stage <= 3)
        Positioned(
          top: h * 0.10,
          left: 22,
          right: 22,
          child: FadeTransition(
            opacity: CurvedAnimation(parent: _enter, curve: const Interval(0.5, 1)),
            child: _board(rtl),
          ),
        ),
      // ---- guidance bubbles
      if (_stage == 3)
        Positioned(
          bottom: h * 0.08,
          left: 22,
          right: 22,
          child: FadeTransition(
            opacity: CurvedAnimation(parent: _bubble, curve: Curves.easeOut),
            child: _bubbleCard(),
          ),
        ),
      // ---- terms
      if (_stage == 4) Positioned.fill(child: _terms(rtl)),
      // ---- skip intro hint while animating
      if (_stage <= 1)
        Positioned(
          bottom: 26,
          left: 0,
          right: 0,
          child: Center(
            child: TextButton(
              onPressed: _acceptTermsQuickly,
              child: Text(A.t('skip'), style: TextStyle(color: Colors.white.withValues(alpha: 0.45), fontSize: 12.5)),
            ),
          ),
        ),
    ]);
  }

  /// Skip only skips the animation, never the terms: it jumps to stage 4.
  Future<void> _acceptTermsQuickly() async {
    if (_name.isNotEmpty) await app.setUserName(_name);
    setState(() {
      _stage = 4;
      _nameCommitted = true;
    });
  }

  Widget _board(bool rtl) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 22),
      decoration: BoxDecoration(
        color: const Color(0xFF0C0C0F),
        borderRadius: BorderRadius.circular(10),
        border: Border.all(color: Colors.white.withValues(alpha: 0.16), width: 1.1),
        boxShadow: [
          BoxShadow(color: Colors.white.withValues(alpha: 0.05), blurRadius: 40, spreadRadius: -10),
          const BoxShadow(color: Color(0xCC000000), blurRadius: 30, offset: Offset(0, 14)),
        ],
      ),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          if (_stage <= 1) ...[
            Text(
              A.t('whats_your_name'),
              textAlign: TextAlign.center,
              style: const TextStyle(color: Color(0xFFF2F2F5), fontSize: 21, fontWeight: FontWeight.w700, height: 1.3),
            ),
            const SizedBox(height: 16),
            _glassNameField(),
          ] else ...[
            // The pencil writes the full greeting, character by character.
            _HandwrittenText(
              progress: _write,
              text: '${A.f('welcome_to', [A.safeName(_name)])} ${A.t('my_name_is_art')}',
            ),
          ],
        ],
      ),
    );
  }

  Widget _glassNameField() {
    return Container(
      decoration: BoxDecoration(
        color: Colors.white.withValues(alpha: 0.06),
        borderRadius: BorderRadius.circular(24),
        border: Border.all(color: Colors.white.withValues(alpha: 0.18)),
      ),
      padding: const EdgeInsets.symmetric(horizontal: 16),
      child: TextField(
        controller: _nameCtl,
        focusNode: _nameFocus,
        textAlign: TextAlign.center,
        textInputAction: TextInputAction.done,
        onSubmitted: (_) => _commitName(),
        maxLength: 40,
        style: const TextStyle(color: Colors.white, fontSize: 16, fontWeight: FontWeight.w600),
        decoration: InputDecoration(
          counterText: '',
          border: InputBorder.none,
          hintText: A.t('name_hint'),
          hintStyle: TextStyle(color: Colors.white.withValues(alpha: 0.30), fontSize: 15),
          isDense: true,
          contentPadding: const EdgeInsets.symmetric(vertical: 14),
        ),
      ),
    );
  }

  Widget _bubbleCard() {
    final key = 'g${_guideIndex + 1}';
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 14),
      decoration: BoxDecoration(
        color: Colors.white.withValues(alpha: 0.07),
        borderRadius: BorderRadius.circular(20),
        border: Border.all(color: Colors.white.withValues(alpha: 0.14)),
      ),
      child: Row(children: [
        const ArtAvatar(size: 26, speaking: true),
        const SizedBox(width: 10),
        Expanded(
          child: Text(
            A.t(key),
            style: const TextStyle(color: Color(0xFFEDEDF2), fontSize: 13.5, height: 1.45),
          ),
        ),
      ]),
    );
  }

  Widget _terms(bool rtl) {
    return Container(
      color: Colors.black.withValues(alpha: 0.72),
      padding: const EdgeInsets.symmetric(horizontal: 22),
      child: Center(
        child: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Text(
                A.t('agree_q'),
                textAlign: TextAlign.center,
                style: const TextStyle(color: Colors.white, fontSize: 19, fontWeight: FontWeight.w700, height: 1.4),
              ),
              const SizedBox(height: 8),
              Text('${A.t('terms')} · v$kTermsVersion',
                  style: TextStyle(color: Colors.white.withValues(alpha: 0.45), fontSize: 11)),
              const SizedBox(height: 20),
              if (!_showTermsText) ...[
                Row(children: [
                  Expanded(
                    child: GestureDetector(
                      onTap: () => setState(() => _showTermsText = true),
                      child: Container(
                        height: 48,
                        decoration: BoxDecoration(
                          color: Colors.white.withValues(alpha: 0.08),
                          borderRadius: BorderRadius.circular(16),
                          border: Border.all(color: Colors.white.withValues(alpha: 0.16)),
                        ),
                        child: Center(
                          child: Text(A.t('review_terms'),
                              style: const TextStyle(color: Colors.white, fontSize: 13.5, fontWeight: FontWeight.w600)),
                        ),
                      ),
                    ),
                  ),
                  const SizedBox(width: 10),
                  Expanded(
                    child: GestureDetector(
                      onTap: _acceptTerms,
                      child: Container(
                        height: 48,
                        decoration: BoxDecoration(
                          color: Colors.white,
                          borderRadius: BorderRadius.circular(16),
                        ),
                        child: Center(
                          child: Text(A.t('i_agree'),
                              style: const TextStyle(color: Colors.black, fontSize: 13.5, fontWeight: FontWeight.w800)),
                        ),
                      ),
                    ),
                  ),
                ]),
              ] else ...[
                ConstrainedBox(
                  constraints: const BoxConstraints(maxHeight: 260),
                  child: Container(
                    padding: const EdgeInsets.all(16),
                    decoration: BoxDecoration(
                      color: Colors.white.withValues(alpha: 0.05),
                      borderRadius: BorderRadius.circular(18),
                      border: Border.all(color: Colors.white.withValues(alpha: 0.12)),
                    ),
                    child: SingleChildScrollView(
                      child: Text(
                        termsBody(app.lang),
                        style: TextStyle(color: Colors.white.withValues(alpha: 0.80), fontSize: 12.5, height: 1.6),
                      ),
                    ),
                  ),
                ),
                const SizedBox(height: 14),
                GestureDetector(
                  onTap: _acceptTerms,
                  child: Container(
                    height: 48,
                    decoration: BoxDecoration(color: Colors.white, borderRadius: BorderRadius.circular(16)),
                    child: Center(
                      child: Text(A.t('i_agree'),
                          style: const TextStyle(color: Colors.black, fontSize: 13.5, fontWeight: FontWeight.w800)),
                    ),
                  ),
                ),
              ],
            ],
          ),
        ),
      ),
    );
  }

  /// A real hinged door: two leaves rotate around their outer edges with
  /// perspective, the light behind them grows, and Art walks through.
  Widget _doorway() {
    final size = MediaQuery.of(context).size;
    final w = size.width;
    final h = size.height;
    final doorW = w * 0.62;
    final doorH = h * 0.60;
    return AnimatedBuilder(
      animation: Listenable.merge([_door, _flash, _camera]),
      builder: (context, _) {
        final raw = _door.value.clamp(0.0, 1.0);
        // Slight overshoot then settle: wood with weight, not a linear slide.
        final open = Curves.easeInOutCubic.transform(raw);
        final angle = 1.62 * open;                 // radians, up to ~93°
        final glow = 0.08 + 0.72 * open + 0.20 * _flash.value;
        return Positioned(
          top: h * 0.18,
          left: (w - doorW) / 2,
          width: doorW,
          height: doorH,
          child: Stack(clipBehavior: Clip.none, children: [
            // --- light corridor behind the door (depth, not a flat glow)
            Positioned.fill(
              child: DecoratedBox(
                decoration: BoxDecoration(
                  borderRadius: const BorderRadius.vertical(top: Radius.circular(96)),
                  gradient: RadialGradient(
                    center: const Alignment(0, 0.15),
                    radius: 1.05,
                    colors: [
                      Colors.white.withValues(alpha: glow),
                      const Color(0xFFB9C7FF).withValues(alpha: glow * 0.28),
                      Colors.transparent,
                    ],
                  ),
                  boxShadow: [
                    BoxShadow(
                      color: Colors.white.withValues(alpha: glow * 0.55),
                      blurRadius: 70 + 90 * open,
                      spreadRadius: 8 * open,
                    ),
                  ],
                ),
              ),
            ),
            // --- the frame
            Positioned.fill(
              child: IgnorePointer(
                child: DecoratedBox(
                  decoration: BoxDecoration(
                    borderRadius: const BorderRadius.vertical(top: Radius.circular(96)),
                    border: Border.all(color: Colors.white.withValues(alpha: 0.22), width: 1.6),
                  ),
                ),
              ),
            ),
            // --- hinged leaves (left leaf hinges on the left edge, right on the right)
            Positioned.fill(
              child: Row(children: [
                Expanded(child: _doorLeaf(open: angle, hingeOnLeft: true)),
                Expanded(child: _doorLeaf(open: angle, hingeOnLeft: false)),
              ]),
            ),
            // --- Art steps through the opening, growing as the camera follows
            Positioned(
              left: 0,
              right: 0,
              bottom: -h * 0.02 + 30 * open,
              child: IgnorePointer(
                child: Opacity(
                  opacity: (0.15 + 0.85 * open).clamp(0.0, 1.0),
                  child: Transform.scale(
                    scale: 1 + 0.25 * open,
                    child: SizedBox(
                      height: h * 0.30,
                      child: Image.asset(
                        'assets/art/art_portrait.png',
                        fit: BoxFit.contain,
                        alignment: Alignment.bottomCenter,
                        gaplessPlayback: true,
                        errorBuilder: (_, __, ___) => const SizedBox.shrink(),
                      ),
                    ),
                  ),
                ),
              ),
            ),
          ]),
        );
      },
    );
  }

  /// One door leaf rotating around a real hinge with perspective foreshortening.
  Widget _doorLeaf({required double open, required bool hingeOnLeft}) {
    return Transform(
      alignment: hingeOnLeft ? Alignment.centerLeft : Alignment.centerRight,
      transform: Matrix4.identity()
        ..setEntry(3, 2, 0.0016)
        ..rotateY(hingeOnLeft ? open : -open),
      child: Container(
        decoration: BoxDecoration(
          gradient: const LinearGradient(
            begin: Alignment.topLeft,
            end: Alignment.bottomRight,
            colors: [Color(0xFF121216), Color(0xFF07070A)],
          ),
          border: Border.all(color: Colors.white.withValues(alpha: 0.10), width: 0.8),
          boxShadow: [
            BoxShadow(color: Colors.black.withValues(alpha: 0.65), blurRadius: 24, offset: const Offset(0, 8)),
          ],
        ),
        child: hingeOnLeft
            ? Align(
                alignment: Alignment.centerRight,
                child: Container(width: 1.2, color: Colors.white.withValues(alpha: 0.10)),
              )
            : Align(
                alignment: Alignment.centerLeft,
                child: Container(width: 1.2, color: Colors.white.withValues(alpha: 0.10)),
              ),
      ),
    );
  }

  Widget _welcomeHome() {
    return Positioned.fill(
      child: ColoredBox(
        color: Colors.black,
        child: Center(
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            const ArtAvatar(size: 56, speaking: true),
            const SizedBox(height: 18),
            Text(
              A.f('welcome_home', [A.safeName(_name.isEmpty ? app.userName : _name)]),
              textAlign: TextAlign.center,
              style: const TextStyle(color: Colors.white, fontSize: 20, fontWeight: FontWeight.w700, letterSpacing: -0.2),
            ),
          ]),
        ),
      ),
    );
  }
}

/// Handwriting by a real pencil: characters are inked one by one, a graphite
/// stroke follows the pen, and the pencil itself tracks the current position.
class _HandwrittenText extends StatelessWidget {
  final Animation<double> progress;
  final String text;
  const _HandwrittenText({required this.progress, required this.text});

  @override
  Widget build(BuildContext context) {
    return AnimatedBuilder(
      animation: progress,
      builder: (context, _) {
        final t = progress.value.clamp(0.0, 1.0);
        final n = (text.length * t).floor().clamp(0, text.length);
        return LayoutBuilder(builder: (context, c) {
          final width = c.maxWidth;
          // Roughly how far along the visible line the pen has travelled.
          final lineShare = (text.length * t) % 12 / 12;
          final penX = (width - 18) * lineShare;
          final wobble = math.sin(t * math.pi * 26) * 1.6 * (t < 0.99 ? 1 : 0);
          return Stack(clipBehavior: Clip.none, children: [
            Padding(
              padding: const EdgeInsets.only(right: 0),
              child: CustomPaint(
                foregroundPainter: _InkUnderlinePainter(progress: t, color: Colors.white.withValues(alpha: 0.55)),
                child: Text(
                  text.substring(0, n),
                  style: const TextStyle(
                    color: Colors.white,
                    fontSize: 20,
                    fontWeight: FontWeight.w700,
                    height: 1.42,
                    letterSpacing: -0.2,
                  ),
                ),
              ),
            ),
            if (n < text.length)
              Positioned(
                left: penX.clamp(0.0, width),
                bottom: -2 + wobble,
                child: Transform.rotate(
                  angle: 0.42 + wobble * 0.02,
                  child: const _Pencil(size: 20),
                ),
              ),
          ]);
        });
      },
    );
  }
}

/// A small graphite pencil drawn with primitives (no extra asset required).
class _Pencil extends StatelessWidget {
  final double size;
  const _Pencil({this.size = 20});

  @override
  Widget build(BuildContext context) {
    return SizedBox(
      width: size * 0.42,
      height: size,
      child: Column(mainAxisSize: MainAxisSize.min, children: [
        Container(
          width: size * 0.42,
          height: size * 0.62,
          decoration: BoxDecoration(
            color: const Color(0xFFE8C08A),
            borderRadius: BorderRadius.circular(2),
            border: Border.all(color: Colors.white.withValues(alpha: 0.25), width: 0.6),
          ),
        ),
        ClipPath(
          clipper: _PencilTipClipper(),
          child: Container(width: size * 0.42, height: size * 0.22, color: const Color(0xFF2A2A2E)),
        ),
      ]),
    );
  }
}

class _PencilTipClipper extends CustomClipper<Path> {
  @override
  Path getClip(Size size) => Path()
    ..moveTo(0, 0)
    ..lineTo(size.width, 0)
    ..lineTo(size.width / 2, size.height)
    ..close();

  @override
  bool shouldReclip(covariant CustomClipper<Path> oldClipper) => false;
}

/// Graphite stroke that grows with the writing and fades at the nib.
class _InkUnderlinePainter extends CustomPainter {
  final double progress;
  final Color color;
  _InkUnderlinePainter({required this.progress, required this.color});

  @override
  void paint(Canvas canvas, Size size) {
    if (progress <= 0) return;
    final paint = Paint()
      ..color = color.withValues(alpha: 0.28)
      ..strokeWidth = 1.1
      ..style = PaintingStyle.stroke
      ..strokeCap = StrokeCap.round;
    final path = Path();
    final w = size.width * progress.clamp(0.0, 1.0);
    path.moveTo(0, size.height - 3);
    var x = 0.0;
    var up = true;
    while (x < w) {
      x += 9;
      path.lineTo(x.clamp(0.0, w), size.height - 3 + (up ? -0.9 : 0.9));
      up = !up;
    }
    canvas.drawPath(path, paint);
  }

  @override
  bool shouldRepaint(covariant _InkUnderlinePainter old) =>
      old.progress != progress || old.color != color;
}

/// Short, professional entry for every later launch (no full cinematic scene).
class ArtQuickEntry extends StatefulWidget {
  final VoidCallback onDone;
  const ArtQuickEntry({super.key, required this.onDone});
  @override
  State<ArtQuickEntry> createState() => _ArtQuickEntryState();
}

class _ArtQuickEntryState extends State<ArtQuickEntry> with SingleTickerProviderStateMixin {
  late final AnimationController _c =
      AnimationController(vsync: this, duration: const Duration(milliseconds: 1100))..forward();

  @override
  void dispose() {
    _c.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final fade = CurvedAnimation(parent: _c, curve: Curves.easeOutCubic);
    return Scaffold(
      backgroundColor: Colors.black,
      body: Center(
        child: FadeTransition(
          opacity: fade,
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            Container(
              width: 108,
              height: 108,
              decoration: BoxDecoration(
                shape: BoxShape.circle,
                border: Border.all(color: Colors.white.withValues(alpha: 0.14)),
              ),
              clipBehavior: Clip.antiAlias,
              child: Image.asset(
                'assets/art/art_portrait.png',
                fit: BoxFit.cover,
                alignment: const Alignment(0, -0.5),
                errorBuilder: (_, __, ___) => const Icon(Icons.person_rounded, color: Colors.white24, size: 44),
              ),
            ),
            const SizedBox(height: 16),
            Text(
              app.userName.isEmpty ? 'xArt Shad' : A.f('welcome_home', [A.safeName(app.userName)]),
              textAlign: TextAlign.center,
              style: const TextStyle(color: Colors.white, fontSize: 17, fontWeight: FontWeight.w700),
            ),
            const SizedBox(height: 6),
            Text('v5.0.2', style: TextStyle(color: Colors.white.withValues(alpha: 0.45), fontSize: 11.5, letterSpacing: 1.2)),
            const SizedBox(height: 22),
            SizedBox(
              width: 26,
              height: 26,
              child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white.withValues(alpha: 0.7)),
            ),
          ]),
        ),
      ),
    );
  }
}

/// Terms body per language (versioned). Kept factual: responsibilities and limits.
String termsBody(String lang) {
  if (lang == 'fa') {
    return '۱) X.Art Shad یک کلاینت غیررسمی برای شاد است و ارتباط رسمی با شاد ندارد.\n'
        '۲) ورود به حساب فقط از مسیر رسمی شاد انجام می‌شود. کد ورود و رمز دومرحله‌ای هرگز ذخیره نمی‌شود.\n'
        '۳) ارسال انبوه مسئولیت کاربر است. فقط به مخاطبینی پیام بدهید که اجازه دارند.\n'
        '۴) محدودیت‌های رسمی سرویس همیشه رعایت می‌شوند و دور زده نمی‌شوند.\n'
        '۵) هیچ پیام تکراری ارسال نمی‌شود؛ سوابق ارسال برای همین منظور نگه‌دای می‌شود.\n'
        '۶) عملیات حساس تنها پس از تأیید صریح شما اجرا می‌شود.\n'
        '۷) داده‌های محلی (مخاطبین، آمار، حافظه Art) روی همین دستگاه می‌مانند.\n'
        '۸) شما می‌توانید هر زمان داده‌های محلی را پاک کنید یا از حساب خارج شوید.\n'
        'نسخه قوانین: v$kTermsVersion';
  }
  if (lang == 'ar') {
    return '١) X.Art Shad عميل غير رسمي لشاد وليس تابعاً له.\n'
        '٢) تسجيل الدخول يتم عبر مسار شاد الرسمي فقط. لا يتم تخزين رمز الدخول أو كلمة المرور.\n'
        '٣) الإرسال الجماعي مسؤوليتك؛ أرسل فقط لمن يسمح بذلك.\n'
        '٤) تُحترم حدود الخدمة الرسمية ولا يتم تجاوزها.\n'
        '٥) لا تُرسل رسائل مكررة؛ يُحفظ سجل الإرسال لهذا الغرض.\n'
        '٦) العمليات الحساسة تُنفذ فقط بعد تأكيدك الصريح.\n'
        '٧) البيانات المحلية (جهات الاتصال، الإحصاءات، ذاكرة Art) تبقى على جهازك.\n'
        '٨) يمكنك مسح البيانات المحلية أو تسجيل الخروج في أي وقت.\n'
        'نسخة الشروط: v$kTermsVersion';
  }
  return '1) X.Art Shad is an unofficial Shad client and is not affiliated with Shad.\n'
      '2) Sign-in only uses the official Shad path. Login codes and two-step passwords are never stored.\n'
      '3) Mass sending is your responsibility; message only people who allow it.\n'
      '4) Official service limits are always respected and never bypassed.\n'
      '5) No duplicate message is sent; send history exists for exactly that reason.\n'
      '6) Sensitive operations run only after your explicit confirmation.\n'
      '7) Local data (contacts, stats, Art memory) stays on this device.\n'
      '8) You can clear local data or sign out at any time.\n'
      'Terms version: v$kTermsVersion';
}

/// Replays the full cinematic scene from Settings (no state is reset).
class ArtOnboardingReplay extends StatelessWidget {
  final VoidCallback onDone;
  const ArtOnboardingReplay({super.key, required this.onDone});
  @override
  Widget build(BuildContext context) => ArtOnboarding(replay: true, onDone: onDone);
}


/// Shown if the portrait asset fails to decode — the stage never goes blank.
class _ArtFallback extends StatelessWidget {
  const _ArtFallback();

  @override
  Widget build(BuildContext context) {
    return Center(
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          Container(
            width: 128,
            height: 128,
            decoration: BoxDecoration(
              shape: BoxShape.circle,
              gradient: const LinearGradient(colors: [Color(0xFF1A1A20), Color(0xFF0A0A0C)]),
              border: Border.all(color: Colors.white.withValues(alpha: 0.16)),
            ),
            child: const Center(
              child: Text('A', style: TextStyle(color: Colors.white, fontSize: 52, fontWeight: FontWeight.w800)),
            ),
          ),
          const SizedBox(height: 12),
          Text('Art', style: TextStyle(color: Colors.white.withValues(alpha: 0.7), fontSize: 14, fontWeight: FontWeight.w700)),
        ],
      ),
    );
  }
}
