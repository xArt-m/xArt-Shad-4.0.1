import 'dart:async';
import 'dart:convert';
import 'package:flutter/material.dart';
import 'package:shared_preferences/shared_preferences.dart';
import '../core/i18n.dart';
import '../core/state.dart';
import '../core/theme.dart';

const String _artImg = 'assets/art/character.png';
const Color _ink = Color(0xFF0A0A0A);
const Color _paper = Color(0xFFFFFFFF);

enum _Stage { enter, name, welcome, tour, terms, door }

/// Cinematic first-run intro: Art walks onto a black stage, holds up a board
/// ("What's your name?"), writes the welcome on it, guides you through the
/// app in six short steps, asks you to accept the terms, then opens the door
/// into the app. Shown once; replayable from Settings.
class OnboardingPage extends StatefulWidget {
  final VoidCallback onDone;
  const OnboardingPage({super.key, required this.onDone});
  @override
  State<OnboardingPage> createState() => _OnboardingPageState();
}

class _OnboardingPageState extends State<OnboardingPage> {
  _Stage _stage = _Stage.enter;
  final _nameCtrl = TextEditingController();
  int _tour = 0;
  String _typed = '';
  bool _doorOpen = false;
  bool _fadeOut = false;
  final List<Timer> _timers = [];

  static const _tourDx = [-30.0, 34.0, -20.0, 26.0, -14.0, 0.0];

  Timer _after(Duration d, VoidCallback f) {
    final t = Timer(d, f);
    _timers.add(t);
    return t;
  }

  @override
  void initState() {
    super.initState();
    _nameCtrl.text = app.displayName;
    _nameCtrl.addListener(() => setState(() {}));
    _restore();
  }

  Future<void> _restore() async {
    try {
      final p = await SharedPreferences.getInstance();
      final raw = p.getString('ob_progress');
      if (raw == null || raw.isEmpty || !mounted) return;
      final j = (jsonDecode(raw) as Map).cast<String, dynamic>();
      final idx = (j['stage'] as int?) ?? 0;
      if (idx > 0 && idx < _Stage.values.length) {
        setState(() {
          _stage = _Stage.values[idx];
          _tour = (j['tour'] as int?) ?? 0;
          final n = (j['name'] ?? '').toString();
          if (n.isNotEmpty && _nameCtrl.text.isEmpty) _nameCtrl.text = n;
          if (_stage == _Stage.welcome) _typed = 'ob_welcome_board'.trf([_nameCtrl.text]);
          if (_stage == _Stage.door) _doorOpen = true;
        });
        if (_stage == _Stage.tour) _startTourTimer();
        if (_stage == _Stage.door) {
          _after(const Duration(milliseconds: 1300), () {
            if (mounted) widget.onDone();
          });
        }
      }
    } catch (_) {}
  }

  Future<void> _save() async {
    try {
      final p = await SharedPreferences.getInstance();
      await p.setString('ob_progress', jsonEncode({'stage': _stage.index, 'tour': _tour, 'name': _nameCtrl.text}));
    } catch (_) {}
  }

  @override
  void dispose() {
    for (final t in _timers) {
      t.cancel();
    }
    _nameCtrl.dispose();
    super.dispose();
  }

  void _go(_Stage s) {
    if (!mounted) return;
    setState(() => _stage = s);
    unawaited(_save());
    if (s == _Stage.welcome) _startTyping();
    if (s == _Stage.tour) _startTourTimer();
    if (s == _Stage.door) {
      _after(const Duration(milliseconds: 350), () {
        if (mounted) setState(() => _doorOpen = true);
      });
      _after(const Duration(milliseconds: 2100), () {
        if (mounted) setState(() => _fadeOut = true);
      });
      _after(const Duration(milliseconds: 2650), () {
        if (mounted) widget.onDone();
      });
    }
  }

  void _startTyping() {
    final full = 'ob_welcome_board'.trf([_nameCtrl.text.trim()]);
    setState(() => _typed = '');
    var i = 0;
    final t = Timer.periodic(const Duration(milliseconds: 42), (timer) {
      if (!mounted || _stage != _Stage.welcome) {
        timer.cancel();
        return;
      }
      i++;
      setState(() => _typed = i >= full.length ? full : full.substring(0, i));
      if (i >= full.length) timer.cancel();
    });
    _timers.add(t);
  }

  void _startTourTimer() {
    final t = Timer.periodic(const Duration(milliseconds: 3400), (timer) {
      if (!mounted || _stage != _Stage.tour) {
        timer.cancel();
        return;
      }
      if (_tour < 5) {
        setState(() => _tour++);
        unawaited(_save());
      }
    });
    _timers.add(t);
  }

  void _tourNext() {
    if (_tour < 5) {
      setState(() => _tour++);
      unawaited(_save());
    } else {
      _go(_Stage.terms);
    }
  }

  void _submitName() {
    if (_nameCtrl.text.trim().isEmpty) return;
    _go(_Stage.welcome);
  }

  Future<void> _agree() async {
    await app.finishOnboarding(_nameCtrl.text);
    _go(_Stage.door);
  }

  void _showTerms() {
    showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      backgroundColor: Colors.transparent,
      builder: (ctx) => Directionality(
        textDirection: L10n.rtl ? TextDirection.rtl : TextDirection.ltr,
        child: ClipRRect(
          borderRadius: const BorderRadius.vertical(top: Radius.circular(28)),
          child: Container(
            constraints: BoxConstraints(maxHeight: MediaQuery.of(ctx).size.height * 0.86),
            color: const Color(0xFF0D0D0D),
            padding: const EdgeInsets.fromLTRB(22, 14, 22, 24),
            child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
              Center(child: Container(width: 44, height: 4, decoration: BoxDecoration(color: _paper.o(0.3), borderRadius: BorderRadius.circular(4)))),
              const SizedBox(height: 14),
              Row(children: [
                Expanded(child: Text('terms_title'.tr, style: const TextStyle(color: _paper, fontSize: 19, fontWeight: FontWeight.w900))),
                Text('terms_ver'.tr, style: TextStyle(color: _paper.o(0.55), fontSize: 11.5)),
              ]),
              const SizedBox(height: 8),
              Flexible(child: SingleChildScrollView(child: TermsContent(onDark: true))),
              const SizedBox(height: 12),
              SizedBox(
                width: double.infinity,
                child: TextButton(
                  onPressed: () => Navigator.pop(ctx),
                  style: TextButton.styleFrom(foregroundColor: _paper, backgroundColor: _paper.o(0.12), padding: const EdgeInsets.symmetric(vertical: 14)),
                  child: Text('close'.tr, style: const TextStyle(fontWeight: FontWeight.w800)),
                ),
              ),
            ]),
          ),
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final mq = MediaQuery.of(context);
    return Scaffold(
      backgroundColor: Colors.black,
      body: AnimatedOpacity(
        opacity: _fadeOut ? 0 : 1,
        duration: const Duration(milliseconds: 550),
        curve: Curves.easeInOut,
        child: Stack(children: [
          // tap anywhere to advance from the opening beat
          Positioned.fill(
            child: GestureDetector(
              behavior: HitTestBehavior.translucent,
              onTap: _stage == _Stage.enter ? () => _go(_Stage.name) : null,
              child: const SizedBox.expand(),
            ),
          ),
          // soft cinematic spotlight
          Positioned.fill(
            child: IgnorePointer(
              child: Container(
                decoration: BoxDecoration(
                  gradient: RadialGradient(center: const Alignment(0, -0.38), radius: 0.95, colors: [_paper.o(0.17), _paper.o(0.05), const Color(0x00000000)]),
                ),
              ),
            ),
          ),
          if (_stage == _Stage.door) _DoorScene(open: _doorOpen),
          // Art
          Align(
            alignment: Alignment.bottomCenter,
            child: Padding(
              padding: EdgeInsets.only(bottom: mq.padding.bottom + 10),
              child: TweenAnimationBuilder<double>(
                tween: Tween(begin: 0, end: 1),
                duration: const Duration(milliseconds: 1700),
                curve: Curves.easeOutCubic,
                builder: (context, v, child) => Opacity(
                  opacity: v,
                  child: Transform.translate(offset: Offset(0, 46 * (1 - v)), child: child),
                ),
                child: _character(mq.size.height),
              ),
            ),
          ),
          if (_stage == _Stage.enter)
            Positioned(
              bottom: mq.padding.bottom + 36,
              left: 0,
              right: 0,
              child: Center(child: Text('ob_enter_hint'.tr, style: TextStyle(color: _paper.o(0.55), fontSize: 13, letterSpacing: 0.4))),
            ),
          _topBar(mq),
          if (_stage != _Stage.enter && _stage != _Stage.door) _bottomPanel(mq),
        ]),
      ),
    );
  }

  Widget _character(double screenH) {
    final dx = _stage == _Stage.door ? (L10n.rtl ? 110.0 : -110.0) : (_stage == _Stage.tour ? _tourDx[_tour] : 0.0);
    final sc = _stage == _Stage.welcome ? 1.13 : 1.0;
    final boardText = _stage == _Stage.name
        ? 'ob_name_q'.tr
        : (_stage == _Stage.welcome || _stage == _Stage.tour) ? _typed : '';
    return AnimatedContainer(
      duration: Duration(milliseconds: _stage == _Stage.door ? 1500 : 850),
      curve: Curves.easeInOutCubic,
      transformAlignment: const Alignment(0, -0.42),
      transform: Matrix4.translationValues(dx, 0, 0)..scale(sc),
      child: SizedBox(
        height: screenH * 0.68,
        child: AspectRatio(
          aspectRatio: 1024 / 1536,
          child: LayoutBuilder(builder: (context, box) {
            final w = box.maxWidth;
            return Stack(fit: StackFit.expand, children: [
              Image.asset(_artImg, fit: BoxFit.cover),
              if (boardText.isNotEmpty)
                Positioned(
                  left: w * 0.305,
                  top: box.maxHeight * 0.205,
                  width: w * 0.39,
                  height: box.maxHeight * 0.15,
                  child: Center(
                    child: Text(
                      boardText,
                      textAlign: TextAlign.center,
                      style: TextStyle(color: _ink, fontSize: w * (_stage == _Stage.name ? 0.115 : 0.098), fontWeight: FontWeight.w800, height: 1.25),
                    ),
                  ),
                ),
            ]);
          }),
        ),
      ),
    );
  }

  Widget _topBar(MediaQueryData mq) {
    return Positioned(
      top: mq.padding.top + 10,
      left: 14,
      right: 14,
      child: Row(children: [
        if (app.replay && _stage != _Stage.door)
          IconButton(
            onPressed: widget.onDone,
            icon: const Icon(Icons.close_rounded, color: _paper),
            tooltip: 'close'.tr,
          )
        else
          const SizedBox(width: 44),
        const Spacer(),
        for (final l in const ['en', 'fa', 'ar'])
          Padding(
            padding: const EdgeInsetsDirectional.only(start: 7),
            child: GestureDetector(
              onTap: () => app.setLang(l),
              child: Container(
                padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 7),
                decoration: BoxDecoration(
                  color: app.lang == l ? _paper : _paper.o(0.10),
                  borderRadius: BorderRadius.circular(20),
                  border: Border.all(color: _paper.o(app.lang == l ? 0 : 0.28)),
                ),
                child: Text(l == 'en' ? 'English' : l == 'fa' ? 'فارسی' : 'العربية',
                    style: TextStyle(color: app.lang == l ? Colors.black : _paper, fontSize: 12, fontWeight: FontWeight.w700)),
              ),
            ),
          ),
      ]),
    );
  }

  Widget _bubble({required Widget child}) => Container(
        constraints: const BoxConstraints(maxWidth: 460),
        padding: const EdgeInsets.all(16),
        decoration: BoxDecoration(
          color: _paper.o(0.09),
          borderRadius: BorderRadius.circular(24),
          border: Border.all(color: _paper.o(0.22)),
        ),
        child: child,
      );

  Widget _primaryBtn(String label, VoidCallback? onTap, {IconData? icon}) => GestureDetector(
        onTap: onTap,
        child: AnimatedOpacity(
          opacity: onTap == null ? 0.45 : 1,
          duration: const Duration(milliseconds: 200),
          child: Container(
            padding: const EdgeInsets.symmetric(horizontal: 22, vertical: 14),
            decoration: BoxDecoration(color: _paper, borderRadius: BorderRadius.circular(20)),
            child: Row(mainAxisSize: MainAxisSize.min, children: [
              if (icon != null) ...[Icon(icon, size: 18, color: Colors.black), const SizedBox(width: 8)],
              Text(label, style: const TextStyle(color: Colors.black, fontWeight: FontWeight.w800, fontSize: 15)),
            ]),
          ),
        ),
      );

  Widget _ghostBtn(String label, VoidCallback? onTap) => GestureDetector(
        onTap: onTap,
        child: Container(
          padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 14),
          decoration: BoxDecoration(color: _paper.o(0.08), borderRadius: BorderRadius.circular(20), border: Border.all(color: _paper.o(0.30))),
          child: Text(label, style: const TextStyle(color: _paper, fontWeight: FontWeight.w700, fontSize: 15)),
        ),
      );

  Widget _bottomPanel(MediaQueryData mq) {
    final Widget panel;
    switch (_stage) {
      case _Stage.name:
        panel = _bubble(
          child: Row(children: [
            Expanded(
              child: TextField(
                controller: _nameCtrl,
                style: const TextStyle(color: _paper, fontSize: 17),
                cursorColor: _paper,
                textInputAction: TextInputAction.done,
                onSubmitted: (_) => _submitName(),
                decoration: InputDecoration(border: InputBorder.none, hintText: 'ob_name_hint'.tr, hintStyle: TextStyle(color: _paper.o(0.45))),
              ),
            ),
            const SizedBox(width: 10),
            _primaryBtn('ob_start'.tr, _nameCtrl.text.trim().isEmpty ? null : _submitName, icon: Icons.arrow_forward_rounded),
          ]),
        );
        break;
      case _Stage.welcome:
        panel = _bubble(
          child: Row(children: [
            Expanded(child: Text('ob_im_art'.tr, style: const TextStyle(color: _paper, fontSize: 17, fontWeight: FontWeight.w800))),
            const SizedBox(width: 10),
            _primaryBtn('ob_next'.tr, () => _go(_Stage.tour)),
          ]),
        );
        break;
      case _Stage.tour:
        panel = _bubble(
          child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
            AnimatedSwitcher(
              duration: const Duration(milliseconds: 450),
              transitionBuilder: (w, a) => FadeTransition(opacity: a, child: SlideTransition(position: Tween<Offset>(begin: const Offset(0, 0.15), end: Offset.zero).animate(a), child: w)),
              child: Text('ob_t${_tour + 1}'.tr, key: ValueKey(_tour), style: const TextStyle(color: _paper, fontSize: 15.5, height: 1.55)),
            ),
            const SizedBox(height: 14),
            Row(children: [
              for (var i = 0; i < 6; i++)
                AnimatedContainer(
                  duration: const Duration(milliseconds: 300),
                  width: i == _tour ? 22 : 7,
                  height: 7,
                  margin: const EdgeInsetsDirectional.only(end: 6),
                  decoration: BoxDecoration(color: i == _tour ? _paper : _paper.o(0.35), borderRadius: BorderRadius.circular(4)),
                ),
              const Spacer(),
              _ghostBtn('ob_skip'.tr, () => _go(_Stage.terms)),
              const SizedBox(width: 10),
              _primaryBtn('ob_next'.tr, _tourNext),
            ]),
          ]),
        );
        break;
      case _Stage.terms:
        panel = _bubble(
          child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            Text('ob_terms_q'.tr, textAlign: TextAlign.center, style: const TextStyle(color: _paper, fontSize: 17, fontWeight: FontWeight.w800, height: 1.4)),
            const SizedBox(height: 16),
            Row(children: [
              Expanded(child: _ghostBtn('ob_review'.tr, _showTerms)),
              const SizedBox(width: 10),
              Expanded(child: _primaryBtn('ob_agree'.tr, _agree)),
            ]),
          ]),
        );
        break;
      default:
        panel = const SizedBox.shrink();
    }
    return Positioned(
      left: 16,
      right: 16,
      bottom: mq.padding.bottom + 14,
      child: Center(
        child: AnimatedSwitcher(
          duration: const Duration(milliseconds: 420),
          transitionBuilder: (w, a) => FadeTransition(opacity: a, child: SlideTransition(position: Tween<Offset>(begin: const Offset(0, 0.08), end: Offset.zero).animate(a), child: w)),
          child: KeyedSubtree(key: ValueKey(_stage), child: panel),
        ),
      ),
    );
  }
}

/// The glowing door behind Art that opens into the app.
class _DoorScene extends StatelessWidget {
  final bool open;
  const _DoorScene({this.open = false});

  @override
  Widget build(BuildContext context) {
    final mq = MediaQuery.of(context);
    final w = (mq.size.width * 0.74).clamp(220.0, 340.0);
    final h = mq.size.height * 0.64;
    return Align(
      alignment: Alignment.bottomCenter,
      child: Padding(
        padding: EdgeInsets.only(bottom: mq.padding.bottom + 6),
        child: SizedBox(
          width: w,
          height: h,
          child: Stack(children: [
            // light inside
            Container(
              decoration: BoxDecoration(
                borderRadius: const BorderRadius.vertical(top: Radius.circular(170), bottom: Radius.circular(14)),
                gradient: LinearGradient(begin: Alignment.topCenter, end: Alignment.bottomCenter, colors: [_paper.o(0.95), _paper.o(0.55), _paper.o(0.25)]),
                boxShadow: [BoxShadow(color: _paper.o(open ? 0.5 : 0.18), blurRadius: open ? 90 : 40, spreadRadius: 6)],
              ),
            ),
            // panels
            AnimatedPositioned(
              duration: const Duration(milliseconds: 1500),
              curve: Curves.easeInOutCubic,
              left: open ? -w * 0.52 : 0,
              top: 0,
              bottom: 0,
              width: w / 2,
              child: _panel(true),
            ),
            AnimatedPositioned(
              duration: const Duration(milliseconds: 1500),
              curve: Curves.easeInOutCubic,
              right: open ? -w * 0.52 : 0,
              top: 0,
              bottom: 0,
              width: w / 2,
              child: _panel(false),
            ),
            // frame rim
            Container(
              decoration: BoxDecoration(
                borderRadius: const BorderRadius.vertical(top: Radius.circular(170), bottom: Radius.circular(14)),
                border: Border.all(color: _paper.o(0.4), width: 1.4),
              ),
            ),
          ]),
        ),
      ),
    );
  }

  Widget _panel(bool leftSide) => Container(
        decoration: BoxDecoration(
          color: const Color(0xFF111111),
          borderRadius: BorderRadius.only(
            topLeft: Radius.circular(leftSide ? 170 : 0),
            topRight: Radius.circular(leftSide ? 0 : 170),
            bottomLeft: const Radius.circular(14),
            bottomRight: const Radius.circular(14),
          ),
          border: Border.all(color: _paper.o(0.28)),
          boxShadow: const [BoxShadow(color: Color(0xAA000000), blurRadius: 24, offset: Offset(0, 8))],
        ),
        child: Align(
          alignment: Alignment(leftSide ? 0.72 : -0.72, 0.25),
          child: Container(
            width: 10,
            height: 10,
            margin: const EdgeInsets.all(14),
            decoration: BoxDecoration(shape: BoxShape.circle, color: _paper.o(0.85), boxShadow: [BoxShadow(color: _paper.o(0.7), blurRadius: 10)]),
          ),
        ),
      );
}

/// Terms & conditions text (shared by the onboarding sheet and Settings).
class TermsContent extends StatelessWidget {
  final bool onDark;
  const TermsContent({super.key, this.onDark = false});

  @override
  Widget build(BuildContext context) {
    final body = onDark ? _paper : C.text;
    final dim = onDark ? _paper.o(0.72) : C.text2;
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Text('terms_ver'.tr, style: TextStyle(color: dim, fontSize: 12, fontWeight: FontWeight.w700)),
      const SizedBox(height: 10),
      Text('terms_body'.tr, style: TextStyle(color: body, fontSize: 14, height: 1.85)),
    ]);
  }
}

/// Full-screen terms page (Settings -> Terms & Conditions).
class TermsPage extends StatelessWidget {
  const TermsPage({super.key});

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: Stack(children: [
        const Positioned.fill(child: AuroraBackground()),
        SafeArea(
          child: ListView(padding: const EdgeInsets.all(18), children: [
            Row(children: [
              IconButton(onPressed: () => Navigator.pop(context), icon: const Icon(Icons.arrow_back_rounded)),
              Expanded(child: Text('terms_title'.tr, style: const TextStyle(fontSize: 22, fontWeight: FontWeight.w900))),
            ]),
            const SizedBox(height: 10),
            Glass(child: TermsContent()),
            const SizedBox(height: 30),
          ]),
        ),
      ]),
    );
  }
}
