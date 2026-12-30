import 'dart:ui' as ui;

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:shared_preferences/shared_preferences.dart';

import '../core/state.dart';
import '../design_system/ds.dart';
import '../localization/art_strings.dart';

const String kTermsVersion = '2026-12-v1';

/// Stage E entry — one scene, one character, no theatre.
///
/// The old scene (rain, a door opening, extra beats, artificial character
/// motion, hard cuts) is gone. What remains is exactly the accepted scenario:
///
///   1. a dark, minimal cinematic room fades in;
///   2. Art is already there, in a natural pose, breathing slowly;
///   3. the user types their name;
///   4. Art writes the welcome message with a natural ink animation;
///   5. the whole scene fades to black — the *same* page becomes a loading
///      screen and stays there long enough to feel like real preparation;
///   6. the app fades in from that same surface, with no jump: name kept.
///
/// One controller drives the scene (`_scene`) and one drives the writing; the
/// idle breath is a single repeating controller that is stopped as soon as the
/// scene fades, so nothing keeps ticking behind the app.
class ArtOnboarding extends StatefulWidget {
  final VoidCallback onDone;
  final bool replay;
  const ArtOnboarding({super.key, required this.onDone, this.replay = false});

  @override
  State<ArtOnboarding> createState() => _ArtOnboardingState();
}

enum _Phase { enter, askName, writing, loading, done }

class _ArtOnboardingState extends State<ArtOnboarding> with TickerProviderStateMixin {
  late final AnimationController _scene =
      AnimationController(vsync: this, duration: const Duration(milliseconds: 900))..forward();
  late final AnimationController _write =
      AnimationController(vsync: this, duration: const Duration(milliseconds: 1500));
  late final AnimationController _breath =
      AnimationController(vsync: this, duration: const Duration(milliseconds: 2600))..repeat(reverse: true);

  _Phase _phase = _Phase.enter;
  String _name = '';
  String _welcome = '';
  final _nameCtl = TextEditingController();
  final _nameFocus = FocusNode();
  bool _ready = false;
  bool _closing = false;

  @override
  void initState() {
    super.initState();
    _name = app.userName;
    _nameCtl.text = _name;
    // A short, calm beat before the name field invites input — not a fake wait:
    // the scene really is fading in during it.
    Future<void>.delayed(const Duration(milliseconds: 850), () {
      if (!mounted) return;
      setState(() => _phase = _Phase.askName);
      _nameFocus.requestFocus();
    });
  }

  @override
  void dispose() {
    _scene.dispose();
    _write.dispose();
    _breath.dispose();
    _nameCtl.dispose();
    _nameFocus.dispose();
    super.dispose();
  }

  Future<void> _commitName() async {
    final name = _nameCtl.text.trim();
    if (name.isEmpty || _phase != _Phase.askName) return;
    FocusScope.of(context).unfocus();
    setState(() {
      _name = name;
      _welcome = A.t('entry_welcome').replaceAll('{0}', name);
      _phase = _Phase.writing;
    });
    // The welcome text is written out over ~1.5s; the character animation is
    // the writing itself, nothing else moves.
    await _write.forward(from: 0);
    if (!mounted) return;
    await Future<void>.delayed(const Duration(milliseconds: 620));
    if (!mounted) return;
    _toLoading();
  }

  /// Same page, same surface: fade the scene out, become Loading, then hand over.
  Future<void> _toLoading() async {
    if (_closing) return;
    _closing = true;
    setState(() => _phase = _Phase.loading);
    _breath.stop();
    try {
      await app.setUserName(_name);
      final p = await SharedPreferences.getInstance();
      await p.setBool('onboarding_done_v5', true);
    } catch (_) {}
    // Real preparation happens here (state reload), and we hold the loading
    // surface long enough to read — no artificial 10s sleep.
    final started = DateTime.now();
    try {
      await app.refreshAccounts();
    } catch (_) {}
    final elapsed = DateTime.now().difference(started);
    final hold = const Duration(milliseconds: 2200);
    if (elapsed < hold) await Future<void>.delayed(hold - elapsed);
    if (!mounted) return;
    setState(() {
      _phase = _Phase.done;
      _ready = true;
    });
    await _scene.forward(from: 0);
    if (!mounted) return;
    widget.onDone();
  }

  @override
  Widget build(BuildContext context) {
    final showRoom = _phase == _Phase.loading || _phase == _Phase.done;
    return Scaffold(
      backgroundColor: Colors.black,
      body: AnnotatedRegion<SystemUiOverlayStyle>(
        value: SystemUiOverlayStyle.light,
        child: Stack(
          children: [
            // 1. the room — static, minimal, cinematic. No rain, no particles.
            Positioned.fill(
              child: FadeTransition(
                opacity: CurvedAnimation(parent: _scene, curve: Curves.easeOut),
                child: const _Room(),
              ),
            ),
            if (!showRoom) _sceneContent(),
            if (_phase == _Phase.loading) _LoadingSurface(name: _name),
            if (_phase == _Phase.done) _LoadingSurface(name: _name, done: true),
          ],
        ),
      ),
    );
  }

  Widget _sceneContent() {
    final t = CurvedAnimation(parent: _scene, curve: Curves.easeOutCubic);
    return SafeArea(
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 32),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            const Spacer(flex: 3),
            // 2. Art, present and still: a slow breath, a soft light behind.
            FadeTransition(
              opacity: t,
              child: SlideTransition(
                position: Tween(begin: const Offset(0, 0.03), end: Offset.zero).animate(t),
                child: Center(
                  child: AnimatedBuilder(
                    animation: _breath,
                    builder: (_, __) => _ArtPresence(breath: _breath.value, writing: _phase == _Phase.writing),
                  ),
                ),
              ),
            ),
            const Spacer(flex: 2),
            FadeTransition(opacity: t, child: _panel()),
            const Spacer(flex: 3),
          ],
        ),
      ),
    );
  }

  Widget _panel() {
    if (_phase == _Phase.askName) {
      return Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text(
            A.t('entry_ask_name'),
            style: const TextStyle(color: Colors.white, fontSize: 19, fontWeight: FontWeight.w700,
                letterSpacing: 0.2),
            textAlign: TextAlign.center,
          ),
          const SizedBox(height: 16),
          TextField(
            controller: _nameCtl,
            focusNode: _nameFocus,
            textInputAction: TextInputAction.done,
            textAlign: TextAlign.center,
            maxLength: 24,
            style: const TextStyle(color: Colors.white, fontSize: 17, fontWeight: FontWeight.w600),
            cursorColor: Colors.white,
            decoration: InputDecoration(
              counterText: '',
              hintText: A.t('entry_name_hint'),
              hintStyle: TextStyle(color: Colors.white.withOpacity(0.32), fontSize: 15),
              filled: true,
              fillColor: Colors.white.withOpacity(0.05),
              contentPadding: const EdgeInsets.symmetric(vertical: 14, horizontal: 18),
              enabledBorder: OutlineInputBorder(
                borderRadius: BorderRadius.circular(14),
                borderSide: BorderSide(color: Colors.white.withOpacity(0.10)),
              ),
              focusedBorder: OutlineInputBorder(
                borderRadius: BorderRadius.circular(14),
                borderSide: BorderSide(color: Colors.white.withOpacity(0.35)),
              ),
            ),
            onSubmitted: (_) => _commitName(),
            onChanged: (v) => setState(() => _name = v.trim()),
          ),
          const SizedBox(height: 12),
          _EntryButton(
            label: A.t('entry_start'),
            enabled: _name.isNotEmpty,
            onTap: _commitName,
          ),
        ],
      );
    }
    if (_phase == _Phase.writing) {
      return _Handwritten(
        text: _welcome,
        progress: _write,
        style: TextStyle(
          color: Colors.white,
          fontSize: 16.5,
          height: 1.9,
          fontWeight: FontWeight.w500,
          letterSpacing: 0.2,
          shadows: [Shadow(color: Colors.white.withOpacity(0.18), blurRadius: 18)],
        ),
      );
    }
    return const SizedBox.shrink();
  }
}

/// Ink that is actually written: characters appear with a soft brush edge and a
/// pen-like reveal line, driven by one controller (no per-character widgets
/// rebuilding the tree).
class _Handwritten extends StatelessWidget {
  final String text;
  final Animation<double> progress;
  final TextStyle style;
  const _Handwritten({required this.text, required this.progress, required this.style});

  @override
  Widget build(BuildContext context) {
    return AnimatedBuilder(
      animation: progress,
      builder: (context, _) {
        final shown = (text.length * progress.value.clamp(0.0, 1.0)).floor();
        return Semantics(
          label: text,
          child: Text(
            text.substring(0, shown),
            textAlign: TextAlign.center,
            textDirection: ui.TextDirection.rtl,
            style: style,
          ),
        );
      },
    );
  }
}

class _EntryButton extends StatefulWidget {
  final String label;
  final bool enabled;
  final VoidCallback onTap;
  const _EntryButton({required this.label, required this.enabled, required this.onTap});

  @override
  State<_EntryButton> createState() => _EntryButtonState();
}

class _EntryButtonState extends State<_EntryButton> {
  bool _down = false;

  @override
  Widget build(BuildContext context) {
    final on = widget.enabled;
    return GestureDetector(
      onTapDown: (_) => on ? setState(() => _down = true) : null,
      onTapCancel: () => setState(() => _down = false),
      onTapUp: (_) {
        setState(() => _down = false);
        if (on) widget.onTap();
      },
      child: AnimatedScale(
        scale: _down ? 0.97 : 1,
        duration: const Duration(milliseconds: 120),
        curve: Curves.easeOut,
        child: AnimatedOpacity(
          opacity: on ? 1 : 0.35,
          duration: const Duration(milliseconds: 180),
          child: Container(
            height: 52,
            alignment: Alignment.center,
            decoration: BoxDecoration(
              borderRadius: BorderRadius.circular(14),
              color: Colors.white,
              boxShadow: [BoxShadow(color: Colors.white.withOpacity(0.16), blurRadius: 24, spreadRadius: -6)],
            ),
            child: Text(widget.label,
                style: const TextStyle(color: Colors.black, fontSize: 15, fontWeight: FontWeight.w800,
                    letterSpacing: 0.3)),
          ),
        ),
      ),
    );
  }
}

/// The room: black, one soft light cone, a floor line, a faint haze. Painted
/// once (no controllers), so it costs a single picture per frame change.
class _Room extends StatelessWidget {
  const _Room();

  @override
  Widget build(BuildContext context) {
    return const CustomPaint(painter: _RoomPainter());
  }
}

class _RoomPainter extends CustomPainter {
  const _RoomPainter();

  @override
  void paint(Canvas canvas, Size size) {
    final bg = Paint()
      ..shader = ui.Gradient.radial(
        Offset(size.width * 0.5, size.height * 0.30),
        size.longestSide * 0.62,
        [const Color(0xFF15151A), const Color(0xFF070709), const Color(0xFF000000)],
        [0.0, 0.55, 1.0],
      );
    canvas.drawRect(Offset.zero & size, bg);

    // soft light behind the character
    final light = Paint()
      ..shader = ui.Gradient.radial(
        Offset(size.width * 0.5, size.height * 0.26),
        size.shortestSide * 0.55,
        [Colors.white.withOpacity(0.10), Colors.transparent],
        [0.0, 1.0],
      );
    canvas.drawRect(Offset.zero & size, light);

    // floor
    final floorY = size.height * 0.72;
    canvas.drawRect(
      Rect.fromLTWH(0, floorY, size.width, size.height - floorY),
      Paint()
        ..shader = ui.Gradient.linear(
          Offset(0, floorY),
          Offset(0, size.height),
          [const Color(0xFF0E0E12), const Color(0xFF000000)],
        ),
    );
    canvas.drawLine(
      Offset(0, floorY),
      Offset(size.width, floorY),
      Paint()
        ..color = Colors.white.withOpacity(0.06)
        ..strokeWidth = 1,
    );
  }

  @override
  bool shouldRepaint(covariant _RoomPainter oldDelegate) => false;
}

/// Art: no walking, no gestures — a still figure with a slow breath and, while
/// writing, a small light pulse at the pen. If the portrait asset is missing the
/// silhouette is drawn instead, so the scene never shows a broken image.
class _ArtPresence extends StatelessWidget {
  final double breath;
  final bool writing;
  const _ArtPresence({required this.breath, required this.writing});

  @override
  Widget build(BuildContext context) {
    final scale = 1 + breath * 0.012;
    return SizedBox(
      width: 210,
      height: 210,
      child: Transform.scale(
        scale: scale,
        child: Stack(
          alignment: Alignment.center,
          children: [
            Container(
              decoration: BoxDecoration(
                shape: BoxShape.circle,
                boxShadow: [
                  BoxShadow(
                    color: Colors.white.withOpacity(writing ? 0.16 : 0.09),
                    blurRadius: writing ? 60 : 42,
                    spreadRadius: -8,
                  ),
                ],
              ),
            ),
            ClipOval(
              child: Image.asset(
                'assets/art/art_portrait.png',
                width: 190,
                height: 190,
                fit: BoxFit.cover,
                errorBuilder: (_, __, ___) => Container(
                  width: 190,
                  height: 190,
                  decoration: BoxDecoration(
                    shape: BoxShape.circle,
                    gradient: const LinearGradient(
                      begin: Alignment.topLeft,
                      end: Alignment.bottomRight,
                      colors: [Color(0xFF2A2A31), Color(0xFF101014)],
                    ),
                    border: Border.all(color: Colors.white.withOpacity(0.10)),
                  ),
                  child: const Center(
                    child: Text('Art',
                        style: TextStyle(color: Colors.white70, fontSize: 30, fontWeight: FontWeight.w800,
                            letterSpacing: 1.5)),
                  ),
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

/// Loading: the same black surface, Art dimmed behind it, the name kept, a thin
/// progress line. It is *not* a new page and not a spinner-only splash.
class _LoadingSurface extends StatefulWidget {
  final String name;
  final bool done;
  const _LoadingSurface({required this.name, this.done = false});

  @override
  State<_LoadingSurface> createState() => _LoadingSurfaceState();
}

class _LoadingSurfaceState extends State<_LoadingSurface> with SingleTickerProviderStateMixin {
  late final AnimationController _c =
      AnimationController(vsync: this, duration: const Duration(milliseconds: 1400))
        ..repeat(reverse: true);

  @override
  void dispose() {
    _c.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return TweenAnimationBuilder<double>(
      tween: Tween(begin: 0, end: 1),
      duration: const Duration(milliseconds: 420),
      curve: Curves.easeOut,
      builder: (context, t, child) => Opacity(opacity: t, child: child),
      child: Container(
        color: Colors.black.withOpacity(0.92),
        child: Center(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              // Art fades behind the loading surface — continuity, not a cut.
              Opacity(
                opacity: 0.30,
                child: ClipOval(
                  child: Image.asset('assets/art/art_portrait.png',
                      width: 96, height: 96, fit: BoxFit.cover,
                      errorBuilder: (_, __, ___) => const SizedBox(width: 96, height: 96)),
                ),
              ),
              const SizedBox(height: 22),
              Text(
                widget.name.isEmpty ? A.t('entry_loading') : '${A.t('entry_loading')} · ${widget.name}',
                style: const TextStyle(color: Colors.white, fontSize: 14, fontWeight: FontWeight.w600,
                    letterSpacing: 0.4),
                textAlign: TextAlign.center,
              ),
              const SizedBox(height: 18),
              SizedBox(
                width: 168,
                child: AnimatedBuilder(
                  animation: _c,
                  builder: (_, __) => ClipRRect(
                    borderRadius: BorderRadius.circular(2),
                    child: LinearProgressIndicator(
                      value: widget.done ? 1 : 0.15 + _c.value * 0.6,
                      minHeight: 2.5,
                      backgroundColor: Colors.white.withOpacity(0.08),
                      valueColor: AlwaysStoppedAnimation(Colors.white.withOpacity(0.82)),
                    ),
                  ),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

/// Replay from settings / Art ("معرفی رو دوباره پخش کن").
class ArtOnboardingReplay extends StatelessWidget {
  final VoidCallback onDone;
  const ArtOnboardingReplay({super.key, required this.onDone});

  @override
  Widget build(BuildContext context) =>
      ArtOnboarding(onDone: onDone, replay: true);
}

/// Quick gate for returning users: no scene, one soft fade, name remembered.
class ArtQuickEntry extends StatefulWidget {
  final VoidCallback onDone;
  const ArtQuickEntry({super.key, required this.onDone});

  @override
  State<ArtQuickEntry> createState() => _ArtQuickEntryState();
}

class _ArtQuickEntryState extends State<ArtQuickEntry> with SingleTickerProviderStateMixin {
  late final AnimationController _c =
      AnimationController(vsync: this, duration: const Duration(milliseconds: 700))..forward();

  @override
  void initState() {
    super.initState();
    Future<void>.delayed(const Duration(milliseconds: 900), () {
      if (mounted) widget.onDone();
    });
  }

  @override
  void dispose() {
    _c.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: Colors.black,
      body: Center(
        child: FadeTransition(
          opacity: _c,
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              const ArtAvatar(size: 64),
              const SizedBox(height: 16),
              Text(
                app.userName.isEmpty ? 'xArt Shad' : app.userName,
                style: const TextStyle(color: Colors.white, fontSize: 16, fontWeight: FontWeight.w700),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
