import 'package:flutter/material.dart';
import 'package:shared_preferences/shared_preferences.dart';
import '../core/theme.dart';

class _SlideData {
  final String title;
  final String subtitle;
  final String badge;
  final IconData? icon;
  final Color accent;
  final bool useLogo;
  const _SlideData({
    required this.title,
    required this.subtitle,
    required this.badge,
    this.icon,
    required this.accent,
    this.useLogo = false,
  });
}

/// 5-slide Telegram-style animated onboarding flow for xArt Shad 5.0.0.
class OnboardingPage extends StatefulWidget {
  final VoidCallback onDone;
  const OnboardingPage({super.key, required this.onDone});
  @override
  State<OnboardingPage> createState() => _OnboardingPageState();
}

class _OnboardingPageState extends State<OnboardingPage> {
  final PageController _pc = PageController();
  int _idx = 0;

  static const _slides = [
    _SlideData(
      badge: 'XART SHAD 5.0',
      title: 'Welcome to xArt Shad',
      subtitle: 'A next-generation Shad management console crafted with ultra-smooth liquid glass design and instant responsiveness.',
      accent: Color(0xFFFFFFFF),
      useLogo: true,
    ),
    _SlideData(
      badge: 'INFRASTRUCTURE',
      title: 'Connected to xArt Core',
      subtitle: 'Engineered on xArt infrastructure with strict local session encryption and zero data leaks to third parties.',
      icon: Icons.verified_user_rounded,
      accent: Color(0xFF35D49A),
    ),
    _SlideData(
      badge: 'ANALYTICS',
      title: 'Sub-Second Smart Insights',
      subtitle: 'Instantly analyze contact activity, peak online hours, and interaction groups right after signing in.',
      icon: Icons.auto_graph_rounded,
      accent: Color(0xFF55DFFF),
    ),
    _SlideData(
      badge: 'MESSAGING',
      title: 'Precision Multi-Account Sending',
      subtitle: 'Target inactive, verified, or unverified contacts with customizable order and live progress in the Hyper Island.',
      icon: Icons.send_rounded,
      accent: Color(0xFF866BFF),
    ),
    _SlideData(
      badge: 'EXPERIENCE',
      title: 'Prism Glass & 10 Themes',
      subtitle: 'Switch seamlessly between 10 curated themes, 3 UI shells, and Lightweight Mode for smooth 60fps on every device.',
      icon: Icons.layers_rounded,
      accent: Color(0xFF168CFF),
    ),
  ];

  @override
  void dispose() {
    _pc.dispose();
    super.dispose();
  }

  Future<void> _finish() async {
    try {
      final p = await SharedPreferences.getInstance();
      await p.setBool('onboarding_done_v5', true);
    } catch (_) {}
    widget.onDone();
  }

  void _next() {
    if (_idx >= _slides.length - 1) {
      _finish();
    } else {
      _pc.nextPage(duration: const Duration(milliseconds: 420), curve: Curves.easeOutCubic);
    }
  }

  @override
  Widget build(BuildContext context) {
    final s = _slides[_idx];
    final isLast = _idx == _slides.length - 1;
    return Scaffold(
      backgroundColor: const Color(0xFF04060C),
      body: Stack(children: [
        const Positioned.fill(child: AuroraBackground()),
        SafeArea(
          child: Column(children: [
            Padding(
              padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 10),
              child: Row(children: [
                Text(
                  '${_idx + 1} / ${_slides.length}',
                  style: TextStyle(color: Colors.white.o(0.55), fontWeight: FontWeight.w700, fontSize: 12.5),
                ),
                const Spacer(),
                if (!isLast)
                  TextButton(
                    onPressed: _finish,
                    child: Text('Skip', style: TextStyle(color: Colors.white.o(0.70), fontWeight: FontWeight.w600)),
                  ),
              ]),
            ),
            // Single persistent hero emblem that morphs smoothly as you swipe slides (Telegram-style)
            const SizedBox(height: 18),
            AnimatedContainer(
              duration: const Duration(milliseconds: 420),
              curve: Curves.easeOutBack,
              width: 124,
              height: 124,
              decoration: BoxDecoration(
                borderRadius: BorderRadius.circular(s.useLogo ? 34 : 62),
                color: s.useLogo ? Colors.black : s.accent.o(0.14),
                border: Border.all(color: s.accent.o(0.45), width: 1.3),
                boxShadow: [BoxShadow(color: s.accent.o(0.28), blurRadius: 42, spreadRadius: -6)],
              ),
              child: AnimatedSwitcher(
                duration: const Duration(milliseconds: 360),
                switchInCurve: Curves.easeOutBack,
                switchOutCurve: Curves.easeInCubic,
                transitionBuilder: (child, anim) => FadeTransition(
                  opacity: anim,
                  child: ScaleTransition(
                    scale: Tween<double>(begin: 0.65, end: 1.0).animate(anim),
                    child: RotationTransition(turns: Tween<double>(begin: -0.06, end: 0.0).animate(anim), child: child),
                  ),
                ),
                child: s.useLogo
                    ? ClipRRect(
                        key: const ValueKey('logo'),
                        borderRadius: BorderRadius.circular(32),
                        child: Image.asset('assets/icon/logo.png', fit: BoxFit.cover),
                      )
                    : Icon(s.icon, key: ValueKey('icon-$_idx'), size: 54, color: s.accent),
              ),
            ),
            const SizedBox(height: 18),
            Expanded(
              child: PageView.builder(
                controller: _pc,
                itemCount: _slides.length,
                onPageChanged: (i) => setState(() => _idx = i),
                itemBuilder: (context, i) {
                  final item = _slides[i];
                  return Padding(
                    padding: const EdgeInsets.symmetric(horizontal: 28),
                    child: Column(mainAxisAlignment: MainAxisAlignment.start, children: [
                      const SizedBox(height: 8),
                      Container(
                        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 5),
                        decoration: BoxDecoration(
                          borderRadius: BorderRadius.circular(20),
                          color: item.accent.o(0.12),
                          border: Border.all(color: item.accent.o(0.32)),
                        ),
                        child: Text(
                          item.badge,
                          style: TextStyle(color: item.accent, fontSize: 10.5, fontWeight: FontWeight.w800, letterSpacing: 1.4),
                        ),
                      ),
                      const SizedBox(height: 16),
                      Text(
                        item.title,
                        textAlign: TextAlign.center,
                        style: const TextStyle(color: Colors.white, fontSize: 26, fontWeight: FontWeight.w900, height: 1.15),
                      ),
                      const SizedBox(height: 12),
                      Text(
                        item.subtitle,
                        textAlign: TextAlign.center,
                        style: const TextStyle(color: C.text2, fontSize: 14, height: 1.55),
                      ),
                    ]),
                  );
                },
              ),
            ),
            // Animated pill page indicator
            Row(mainAxisAlignment: MainAxisAlignment.center, children: [
              for (var i = 0; i < _slides.length; i++)
                AnimatedContainer(
                  duration: const Duration(milliseconds: 280),
                  curve: Curves.easeOutCubic,
                  margin: const EdgeInsets.symmetric(horizontal: 4),
                  width: i == _idx ? 24 : 7,
                  height: 7,
                  decoration: BoxDecoration(
                    borderRadius: BorderRadius.circular(4),
                    color: i == _idx ? s.accent : Colors.white.o(0.24),
                  ),
                ),
            ]),
            const SizedBox(height: 22),
            Padding(
              padding: const EdgeInsets.fromLTRB(24, 0, 24, 24),
              child: GradientButton(
                label: isLast ? 'Get Started' : 'Next',
                icon: isLast ? Icons.arrow_forward_rounded : Icons.chevron_right_rounded,
                colors: [s.useLogo ? C.blue : s.accent, C.purple],
                onPressed: _next,
              ),
            ),
          ]),
        ),
      ]),
    );
  }
}
