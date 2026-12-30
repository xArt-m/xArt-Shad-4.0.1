import 'dart:async';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import '../core/i18n.dart';
import '../core/state.dart';
import '../design_system/ds.dart';
import '../design_system/motion.dart';
import '../localization/art_strings.dart';
import '../settings/art_settings_page.dart';
import 'art_actions.dart';
import 'art_client.dart';

/// The independent AI tab: a glass chat with Art (Mother AI).
/// Art answers in the language the user writes in, shows the reports of both
/// specialist agents, and asks for confirmation before any sensitive operation.
class ArtChatPage extends StatefulWidget {
  final String initialPrompt;
  const ArtChatPage({super.key, this.initialPrompt = ''});

  @override
  State<ArtChatPage> createState() => _ArtChatPageState();
}

class _ArtChatPageState extends State<ArtChatPage> {
  final List<ArtMessage> _msgs = [];
  final TextEditingController _in = TextEditingController();
  final ScrollController _scroll = ScrollController();
  final FocusNode _focus = FocusNode();
  bool _busy = false;
  String _selectedAccount = '';
  bool _detailsOpen = false;
  ArtMood _mood = ArtMood.idle;
  Timer? _moodTimer;
  int _answerSeq = 0;

  void _setMood(ArtMood m, {Duration hold = const Duration(seconds: 2)}) {
    _moodTimer?.cancel();
    if (!mounted) return;
    setState(() => _mood = m);
    if (m == ArtMood.thinking || m == ArtMood.working) return; // hold until resolved
    _moodTimer = Timer(hold, () {
      if (mounted) setState(() => _mood = ArtMood.idle);
    });
  }

  /// Real suggestions for this user right now (unverified accounts, blocked
  /// accounts, failed or unknown sends, a running operation…). Empty until the
  /// backend answers, so nothing fake is ever shown.
  List<Map<String, dynamic>> _sugg = [];

  Future<void> _loadSuggestions() async {
    try {
      final d = await Bridge.map('art_suggestions');
      final list = ((d['suggestions'] as List?) ?? [])
          .map((e) => (e as Map).cast<String, dynamic>())
          .toList();
      if (!mounted) return;
      setState(() => _sugg = list);
    } catch (_) {}
  }

  @override
  void initState() {
    super.initState();
    app.addListener(_onApp);
    _hello();
    _loadSuggestions();
    if (widget.initialPrompt.isNotEmpty) {
      WidgetsBinding.instance.addPostFrameCallback((_) => _send(widget.initialPrompt));
    }
  }

  @override
  void dispose() {
    _moodTimer?.cancel();
    app.removeListener(_onApp);
    _in.dispose();
    _scroll.dispose();
    _focus.dispose();
    super.dispose();
  }

  void _onApp() {
    if (mounted) setState(() {});
  }

  /// Local greeting — no backend call, no fake data, no raw placeholder.
  void _hello() {
    _msgs.add(ArtMessage(
      text: A.f('greet_hi', [A.safeName(app.userName)]),
      fromArt: true,
      at: DateTime.now().millisecondsSinceEpoch,
    ));
  }

  void _scrollDown() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!_scroll.hasClients) return;
      _scroll.animateTo(
        _scroll.position.maxScrollExtent + 120,
        duration: const Duration(milliseconds: 260),
        curve: Curves.easeOutCubic,
      );
    });
  }

  Future<void> _send([String? preset]) async {
    // suggestions follow the state, so they are refreshed with every turn
    Future<void>.microtask(_loadSuggestions);
    final text = (preset ?? _in.text).trim();
    if (text.isEmpty || _busy) return;
    HapticFeedback.selectionClick();
    final seq = ++_answerSeq;
    setState(() {
      _msgs.add(ArtMessage.user(text));
      _in.clear();
      _busy = true;
      _mood = ArtMood.thinking;
    });
    _scrollDown();
    final idx = _msgs.length;
    setState(() => _msgs.add(ArtMessage(
          text: '',
          fromArt: true,
          at: DateTime.now().millisecondsSinceEpoch,
          pending: true,
        )));
    _scrollDown();
    try {
      final ans = await ArtClient.ask(text, account: _selectedAccount);
      if (!mounted || seq != _answerSeq) return; // a cancelled answer must not land
      setState(() {
        _msgs[idx] = ArtMessage.art(ans);
        _busy = false;
      });
      // The reaction is derived from the real result, never random.
      if (ans.plan != null) {
        _setMood(ArtMood.working);
        _showPreview(ans);
      } else if (ans.actionType != null) {
        await _runAction(ans);
      } else if (ans.intent == 'stop_job') {
        await _stopOperation();
      } else if (ans.intent == 'unknown') {
        _setMood(ArtMood.concerned);
      } else if (ans.confidence >= 0.8) {
        _setMood(ArtMood.happy);
      } else {
        _setMood(ArtMood.speaking);
      }
    } catch (e) {
      if (!mounted || seq != _answerSeq) return;
      setState(() {
        _msgs[idx] = ArtMessage(
          text: '${A.t('error_generic')}: ${e.toString()}',
          fromArt: true,
          at: DateTime.now().millisecondsSinceEpoch,
          failed: true,
        );
        _busy = false;
        _mood = ArtMood.concerned;
      });
    }
    _scrollDown();
  }

  /// Applies an action Art requested, through the controlled service layer.
  Future<void> _runAction(ArtAnswer ans) async {
    final action = ans.action!;
    if (ans.requiresConfirmation && ans.confirmToken.isNotEmpty) {
      final go = await _confirmAction(ans);
      if (go != true) {
        setState(() => _msgs.add(ArtMessage(text: A.t('reject'), fromArt: true, at: DateTime.now().millisecondsSinceEpoch)));
        _setMood(ArtMood.idle);
        return;
      }
      await ArtClient.confirm(ans.confirmToken); // one-time token, consumed by the core
    }
    final res = await ArtActionService.apply(action, context: context);
    if (!mounted) return;
    setState(() => _msgs.add(ArtMessage(
          text: res.ok
              ? '${A.t('action_applied')}: ${res.detail}'
              : '${A.t('action_failed')}: ${res.detail}',
          fromArt: true,
          at: DateTime.now().millisecondsSinceEpoch,
          failed: !res.ok,
        )));
    _setMood(res.ok ? ArtMood.happy : ArtMood.concerned);
    _scrollDown();
  }

  Future<bool?> _confirmAction(ArtAnswer ans) {
    return showArtSheet<bool>(
      context: context,
      builder: (ctx) => GlassCard(
        radius: DS.rLg,
        padding: const EdgeInsets.fromLTRB(20, 18, 20, 16),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Row(children: [
              const ArtAvatar(size: 30, speaking: true),
              const SizedBox(width: 10),
              Expanded(child: Text(A.t('requires_confirm'), style: DS.h2)),
            ]),
            const SizedBox(height: 12),
            Text(ans.reply, style: DS.caption),
            const SizedBox(height: 6),
            ArtPill('${ans.actionType} · ${ans.actionValue}', icon: Icons.bolt_rounded),
            const SizedBox(height: 16),
            Row(children: [
              Expanded(child: ArtButton(label: A.t('reject'), ghost: true, onTap: () => Navigator.of(ctx).pop(false))),
              const SizedBox(width: 10),
              Expanded(child: ArtButton(label: A.t('confirm'), icon: Icons.check_rounded, onTap: () => Navigator.of(ctx).pop(true))),
            ]),
          ],
        ),
      ),
    );
  }

  /// Stops waiting for an answer; nothing is applied afterwards.
  void _stopAnswer() {
    HapticFeedback.mediumImpact();
    setState(() {
      _answerSeq++;
      _busy = false;
      _mood = ArtMood.idle;
      if (_msgs.isNotEmpty && _msgs.last.pending) {
        _msgs[_msgs.length - 1] = ArtMessage(
          text: A.t('answer_stopped'),
          fromArt: true,
          at: DateTime.now().millisecondsSinceEpoch,
        );
      }
    });
  }

  /// Operation preview + explicit confirmation (never auto-executes).
  Future<void> _showPreview(ArtAnswer ans) async {
    final plan = ans.plan!;
    final lang = L10n.lang;
    final limits = await ArtClient.limits(lang: lang).catchError((_) => <Map<String, dynamic>>[]);
    if (!mounted) return;
    final mine = limits.where((l) => l['account'] == plan.account).toList();
    final limitText = mine.isEmpty
        ? A.t('no_limits')
        : (mine.first['blocked'] == true
            ? (mine.first['explanation'] ?? 'UNKNOWN').toString()
            : A.t('no_limits'));

    final go = await showArtSheet<bool>(
      context: context,
      builder: (ctx) => GlassCard(
        radius: DS.rLg,
        padding: const EdgeInsets.fromLTRB(20, 18, 20, 16),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Row(children: [
              const ArtAvatar(size: 30, speaking: true),
              const SizedBox(width: 10),
              Expanded(child: Text(A.t('op_preview'), style: DS.h2)),
              ArtPill(plan.account, icon: Icons.person_outline_rounded),
            ]),
            const SizedBox(height: 14),
            _previewRow(A.t('msg_type'), plan.isVerify ? A.t('verify_msg') : A.t('main_msg')),
            _previewRow(A.t('eligible'), '${plan.eligible}'),
            _previewRow(A.t('filtered_out'), '${plan.sentCurrent + plan.sentOther}'),
            _previewRow(A.t('already_done'), '${plan.sentCurrent}'),
            _previewRow(A.t('unknown_state'), '${plan.unknown}'),
            _previewRow(A.t('known_limits'), limitText, wrap: true),
            _previewRow(A.t('possible_errors'),
                plan.isVerify ? 'requires MAIN_SENT · no duplicate verify' : 'duplicate · restriction · session',
                wrap: true),
            const SizedBox(height: 6),
            Text('${A.t('summary')}: ${ans.reply}', style: DS.caption),
            const SizedBox(height: 16),
            Row(children: [
              Expanded(
                child: ArtButton(
                  label: A.t('reject'),
                  ghost: true,
                  onTap: () => Navigator.of(ctx).pop(false),
                ),
              ),
              const SizedBox(width: 10),
              Expanded(
                child: ArtButton(
                  label: A.t('confirm'),
                  icon: Icons.check_rounded,
                  onTap: plan.eligible == 0 ? null : () => Navigator.of(ctx).pop(true),
                ),
              ),
            ]),
          ],
        ),
      ),
    );

    if (go != true) {
      setState(() => _msgs.add(ArtMessage(
            text: A.t('reject'),
            fromArt: true,
            at: DateTime.now().millisecondsSinceEpoch,
          )));
      return;
    }
    try {
      final res = await ArtClient.confirm(plan.confirmToken);
      await ArtClient.auditAdd('campaign_confirmed', 'account=${plan.account} eligible=${plan.eligible}');
      if (!mounted) return;
      setState(() => _msgs.add(ArtMessage(
            text: res['executed'] == true
                ? '${A.t('summary')}: ${res['executed']}'
                : '${A.t('summary')}: ${res['reason'] ?? res['executed'] ?? res}',
            fromArt: true,
            at: DateTime.now().millisecondsSinceEpoch,
          )));
    } catch (e) {
      if (!mounted) return;
      setState(() => _msgs.add(ArtMessage(
            text: '${A.t('error_generic')}: $e',
            fromArt: true,
            at: DateTime.now().millisecondsSinceEpoch,
            failed: true,
          )));
    }
    _scrollDown();
  }

  Widget _previewRow(String label, String value, {bool wrap = false}) => Padding(
        padding: const EdgeInsets.symmetric(vertical: 3),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            SizedBox(width: 132, child: Text(label, style: DS.caption)),
            Expanded(
              child: Text(
                value,
                maxLines: wrap ? 4 : 1,
                overflow: TextOverflow.ellipsis,
                style: TextStyle(fontSize: 12.5, fontWeight: FontWeight.w600, color: DS.fg),
              ),
            ),
          ],
        ),
      );

  Future<void> _stopOperation() async {
    HapticFeedback.mediumImpact();
    try {
      final ans = await ArtClient.ask(
        app.lang == 'fa' ? 'عملیات را متوقف کن' : (app.lang == 'ar' ? 'أوقف العملية' : 'stop the operation'),
        account: _selectedAccount,
      );
      setState(() => _msgs.add(ArtMessage.art(ans)));
      if (ans.isStopRequest && ans.confirmToken.isNotEmpty) {
        await ArtClient.confirm(ans.confirmToken);
        if (!mounted) return;
        setState(() => _msgs.add(ArtMessage(
              text: A.t('stopped'),
              fromArt: true,
              at: DateTime.now().millisecondsSinceEpoch,
            )));
      }
    } catch (e) {
      if (!mounted) return;
      setState(() => _msgs.add(ArtMessage(
            text: '${A.t('error_generic')}: $e',
            fromArt: true,
            at: DateTime.now().millisecondsSinceEpoch,
            failed: true,
          )));
    }
    _scrollDown();
  }

  /// The chat header menu: a real bubble anchored at the touch point.
  Future<void> _openChatMenu(BuildContext anchorCtx, Offset at) async {
    final v = await showArtBubble<String>(
      context: anchorCtx,
      anchor: at,
      tag: 'chat-menu',
      builder: (ctx) => Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          _menuItem(ctx, Icons.stop_rounded, A.t('stop_op'), 'stop'),
          _menuItem(ctx, Icons.psychology_alt_outlined, A.t('memory'), 'memory'),
          _menuItem(ctx, Icons.memory_rounded, A.t('model_status'), 'model'),
          _menuItem(ctx, Icons.cleaning_services_outlined, A.t('clear_chat'), 'clear'),
        ],
      ),
    );
    if (!mounted || v == null) return;
    if (v == 'clear') {
      setState(() {
        _msgs.clear();
        _hello();
        _mood = ArtMood.idle;
      });
    } else if (v == 'memory') {
      Navigator.of(context).push(ArtMotion.pageRoute(const ArtMemoryPage()));
    } else if (v == 'model') {
      Navigator.of(context).push(ArtMotion.pageRoute(const AIModelPage()));
    } else if (v == 'stop') {
      _stopOperation();
    }
  }

  Widget _menuItem(BuildContext ctx, IconData icon, String label, String value) {
    return InkWell(
      onTap: () => Navigator.pop(ctx, value),
      child: Padding(
        padding: const EdgeInsets.symmetric(vertical: 10, horizontal: 4),
        child: Row(children: [
          Icon(icon, size: 18, color: DS.fg2),
          const SizedBox(width: 12),
          Expanded(child: Text(label, style: DS.body)),
        ]),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: DS.bg,
      resizeToAvoidBottomInset: true,
      body: SafeArea(
        bottom: false,
        child: Column(
          children: [
            _header(),
            _accountStrip(),
            Expanded(child: _list()),
            _composer(),
            SizedBox(height: MediaQuery.of(context).padding.bottom + 74),
          ],
        ),
      ),
    );
  }

  /// Human name of the current Art state — derived from the real state machine.
  String get _moodLabel => _moodLabelFor(_mood);

  String _moodLabelFor(ArtMood m) {
    switch (m) {
      case ArtMood.idle:
        return app.userName.isEmpty ? A.t('idle_ready') : '${A.t('idle_ready')} · ${A.safeName(app.userName)}';
      case ArtMood.listening:
        return A.t('listening');
      case ArtMood.thinking:
        return A.t('thinking');
      case ArtMood.speaking:
        return A.t('speaking');
      case ArtMood.working:
        return A.t('working');
      case ArtMood.happy:
        return A.t('done_ok');
      case ArtMood.concerned:
        return A.t('need_help');
    }
  }

  Widget _header() {
    final online = app.connState == 'ok';
    return Container(
      padding: const EdgeInsets.fromLTRB(16, 52, 10, 10),
      decoration: BoxDecoration(
        color: DS.bg,
        border: Border(bottom: BorderSide(color: DS.line, width: 0.7)),
      ),
      child: Row(children: [
        ArtPortrait(mood: _mood, size: 52),
        const SizedBox(width: 10),
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              Text(A.t('art'), style: DS.h2),
              const SizedBox(height: 2),
              AnimatedSwitcher(
                duration: const Duration(milliseconds: 220),
                child: Text(
                  _moodLabel,
                  key: ValueKey('mood-${_mood.name}'),
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: DS.caption,
                ),
              ),
            ],
          ),
        ),
        Column(
          crossAxisAlignment: CrossAxisAlignment.end,
          mainAxisAlignment: MainAxisAlignment.center,
          children: [
            ArtPill(
              online ? A.t('state_online') : A.t('state_offline_ok'),
              icon: online ? Icons.wifi_rounded : Icons.wifi_off_rounded,
              color: online ? DS.ok : DS.fg2,
            ),
            const SizedBox(height: 6),
            // One bubble menu for the whole chat header (stage E3): anchored to
            // the touch, de-duplicated, closes on outside tap and on Back.
            Builder(builder: (btnCtx) => GestureDetector(
              behavior: HitTestBehavior.opaque,
              onTapDown: (d) => _openChatMenu(btnCtx, d.globalPosition),
              child: Padding(
                padding: const EdgeInsets.all(8),
                child: Icon(Icons.more_horiz_rounded, color: DS.fg2, size: 20),
              ),
            )),
          ],
        ),
      ]),
    );
  }

  Widget _list() {
    return ListView.builder(
      controller: _scroll,
      padding: const EdgeInsets.fromLTRB(16, 8, 16, 12),
      itemCount: _msgs.length,
      itemBuilder: (context, i) {
        final m = _msgs[i];
        // Only the newest message animates: history never re-animates on scroll.
        return ArtEnter(animate: i == _msgs.length - 1, child: _bubble(m));
      },
    );
  }

  Widget _bubble(ArtMessage m) {
    final rtl = L10n.rtl;
    final align = m.fromArt
        ? (rtl ? Alignment.centerRight : Alignment.centerLeft)
        : (rtl ? Alignment.centerLeft : Alignment.centerRight);
    final maxW = MediaQuery.of(context).size.width * 0.82;
    return Align(
      alignment: align,
      child: Padding(
        padding: const EdgeInsets.symmetric(vertical: 5),
        child: Column(
          crossAxisAlignment: m.fromArt ? CrossAxisAlignment.start : CrossAxisAlignment.end,
          children: [
            if (m.fromArt)
              Padding(
                padding: const EdgeInsets.only(bottom: 5, left: 2),
                child: Row(mainAxisSize: MainAxisSize.min, children: [
                  const ArtAvatar(size: 20, ring: false),
                  const SizedBox(width: 6),
                  Text(A.t('art'), style: TextStyle(fontSize: 11, fontWeight: FontWeight.w700, color: DS.fg2)),
                ]),
              ),
            ConstrainedBox(
              constraints: BoxConstraints(maxWidth: maxW),
              child: Container(
                padding: EdgeInsets.symmetric(horizontal: 14, vertical: m.pending ? 12 : 11),
                decoration: BoxDecoration(
                  color: m.fromArt
                      ? (DS.light ? Colors.white : const Color(0xFF101014))
                      : DS.fg,
                  borderRadius: BorderRadius.only(
                    topLeft: const Radius.circular(18),
                    topRight: const Radius.circular(18),
                    bottomLeft: Radius.circular(m.fromArt ? 5 : 18),
                    bottomRight: Radius.circular(m.fromArt ? 18 : 5),
                  ),
                  border: Border.all(color: DS.line, width: 0.8),
                  boxShadow: DS.softShadow,
                ),
                child: m.pending
                    ? Row(mainAxisSize: MainAxisSize.min, children: [
                        const TypingDots(),
                        const SizedBox(width: 8),
                        Flexible(child: Text(A.t('thinking'), style: DS.caption)),
                      ])
                    : Text(
                        m.text.isEmpty ? '—' : m.text,
                        style: TextStyle(
                          fontSize: 14,
                          height: 1.45,
                          color: m.fromArt
                              ? (m.failed ? DS.err : DS.fg)
                              : (DS.light ? Colors.white : Colors.black),
                          fontWeight: FontWeight.w500,
                        ),
                      ),
              ),
            ),
            if (m.fromArt && m.steps.isNotEmpty)
              Padding(
                padding: const EdgeInsets.only(top: 6),
                child: Wrap(
                  spacing: 5,
                  runSpacing: 5,
                  children: [
                    for (var i = 0; i < m.steps.length; i++)
                      Container(
                        padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                        decoration: BoxDecoration(
                          color: DS.ok.withValues(alpha: 0.10),
                          borderRadius: BorderRadius.circular(9),
                          border: Border.all(color: DS.ok.withValues(alpha: 0.30), width: 0.6),
                        ),
                        child: Row(mainAxisSize: MainAxisSize.min, children: [
                          Icon(Icons.check_rounded, size: 10, color: DS.ok),
                          const SizedBox(width: 4),
                          ConstrainedBox(
                            constraints: BoxConstraints(maxWidth: maxW * 0.8),
                            child: Text(m.steps[i],
                                maxLines: 1,
                                overflow: TextOverflow.ellipsis,
                                style: TextStyle(fontSize: 10, color: DS.ok, fontWeight: FontWeight.w600)),
                          ),
                        ]),
                      ),
                  ],
                ),
              ),
            if (m.fromArt && m.reports.isNotEmpty)
              Padding(
                padding: const EdgeInsets.only(top: 6),
                child: GestureDetector(
                  onTap: () {
                    HapticFeedback.selectionClick();
                    showArtSheet<void>(
                      context: context,
                      builder: (_) => _ReportsSheet(reports: m.reports),
                    );
                  },
                  child: Row(mainAxisSize: MainAxisSize.min, children: [
                    Icon(Icons.hub_outlined, size: 13, color: DS.fg3),
                    const SizedBox(width: 5),
                    Text('${A.t('reports')} (${m.reports.length}) · ${A.t('details')}',
                        style: TextStyle(fontSize: 11, color: DS.fg3, fontWeight: FontWeight.w600)),
                  ]),
                ),
              ),
          ],
        ),
      ),
    );
  }

  /// In-chat account list: real accounts, real connection state, tap to scope.
  Widget _accountStrip() {
    final accounts = app.accounts;
    if (accounts.isEmpty) {
      return Padding(
        padding: const EdgeInsets.fromLTRB(16, 8, 16, 2),
        child: Row(children: [
          Icon(Icons.info_outline_rounded, size: 13, color: DS.fg3),
          const SizedBox(width: 6),
          Expanded(child: Text(A.t('no_accounts_yet'), style: TextStyle(fontSize: 11, color: DS.fg3))),
        ]),
      );
    }
    return SizedBox(
      height: 40,
      child: ListView.separated(
        scrollDirection: Axis.horizontal,
        padding: const EdgeInsets.fromLTRB(14, 7, 14, 5),
        itemCount: accounts.length + 1,
        separatorBuilder: (_, __) => const SizedBox(width: 6),
        itemBuilder: (_, i) {
          if (i == 0) {
            final on = _selectedAccount.isEmpty;
            return _accountChip(A.t('all_accounts'), on, () => setState(() => _selectedAccount = ''), null);
          }
          final a = accounts[i - 1];
          final name = (a['account'] ?? '').toString();
          final label = ((a['name'] ?? '').toString().isEmpty ? name : a['name'].toString());
          final connected = a['connected'] == true;
          final on = name == _selectedAccount;
          return _accountChip(label, on, () => setState(() => _selectedAccount = on ? '' : name),
              connected ? DS.ok : DS.warn);
        },
      ),
    );
  }

  Widget _accountChip(String label, bool on, VoidCallback onTap, Color? dot) {
    return GestureDetector(
      onTap: () {
        HapticFeedback.selectionClick();
        onTap();
      },
      child: AnimatedContainer(
        duration: const Duration(milliseconds: 160),
        padding: const EdgeInsets.symmetric(horizontal: 10),
        alignment: Alignment.center,
        decoration: BoxDecoration(
          color: on ? DS.fg : Colors.transparent,
          borderRadius: BorderRadius.circular(15),
          border: Border.all(color: on ? DS.fg : DS.line),
        ),
        child: Row(mainAxisSize: MainAxisSize.min, children: [
          if (dot != null) ...[
            Container(width: 6, height: 6, decoration: BoxDecoration(color: dot, shape: BoxShape.circle)),
            const SizedBox(width: 5),
          ],
          Text(
            label,
            style: TextStyle(
              fontSize: 11.5,
              fontWeight: FontWeight.w700,
              color: on ? (DS.light ? Colors.white : Colors.black) : DS.fg2,
            ),
          ),
        ]),
      ),
    );
  }

  /// Composer: input + send. Account scoping lives in the pinned strip above.
  Widget _composer() {
    return Padding(
      padding: const EdgeInsets.fromLTRB(14, 4, 14, 0),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          if (_sugg.isNotEmpty && !_busy)
            Padding(
              padding: const EdgeInsets.only(bottom: 8),
              child: SizedBox(
                height: 34,
                child: ListView.separated(
                  scrollDirection: Axis.horizontal,
                  itemCount: _sugg.length,
                  separatorBuilder: (_, __) => const SizedBox(width: 8),
                  itemBuilder: (_, i) {
                    final sug = _sugg[i];
                    return GestureDetector(
                      onTap: () => _send(sug['text'] as String? ?? ''),
                      child: Container(
                        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 7),
                        decoration: BoxDecoration(
                          color: DS.charcoal,
                          borderRadius: BorderRadius.circular(18),
                          border: Border.all(color: DS.line, width: 0.8),
                        ),
                        child: Row(mainAxisSize: MainAxisSize.min, children: [
                          Icon(Icons.auto_awesome_rounded, size: 13, color: DS.accent),
                          const SizedBox(width: 6),
                          Text(sug['text'] as String? ?? '',
                              style: TextStyle(color: DS.fg, fontSize: 12.5,
                                  fontWeight: FontWeight.w600)),
                        ]),
                      ),
                    );
                  },
                ),
              ),
            ),
          Row(children: [
            Expanded(
              child: Container(
                decoration: BoxDecoration(
                  color: DS.light ? Colors.white : const Color(0xFF121216),
                  borderRadius: BorderRadius.circular(22),
                  border: Border.all(color: DS.line, width: 0.9),
                ),
                padding: const EdgeInsets.symmetric(horizontal: 14),
                child: TextField(
                  controller: _in,
                  focusNode: _focus,
                  minLines: 1,
                  maxLines: 4,
                  textInputAction: TextInputAction.send,
                  onSubmitted: (_) => _send(),
                  style: TextStyle(color: DS.fg, fontSize: 14.5),
                  decoration: InputDecoration(
                    border: InputBorder.none,
                    hintText: A.t('ask_art'),
                    hintStyle: TextStyle(color: DS.fg3, fontSize: 14),
                    isDense: true,
                    contentPadding: const EdgeInsets.symmetric(vertical: 13),
                  ),
                ),
              ),
            ),
            const SizedBox(width: 8),
            GestureDetector(
              onTap: _busy ? null : () => _send(),
              child: AnimatedContainer(
                duration: const Duration(milliseconds: 180),
                width: 46,
                height: 46,
                decoration: BoxDecoration(
                  color: _busy ? DS.charcoal : DS.fg,
                  shape: BoxShape.circle,
                ),
                child: Icon(
                  _busy ? Icons.hourglass_top_rounded : Icons.arrow_upward_rounded,
                  size: 20,
                  color: _busy ? DS.fg3 : (DS.light ? Colors.white : Colors.black),
                ),
              ),
            ),
          ]),
          if (_busy)
            Padding(
              padding: const EdgeInsets.only(top: 6, left: 4),
              child: Row(children: [
                SizedBox(
                  width: 11,
                  height: 11,
                  child: CircularProgressIndicator(strokeWidth: 1.6, color: DS.fg3),
                ),
                const SizedBox(width: 7),
                Text(A.t('working'), style: DS.caption),
                const Spacer(),
                GestureDetector(
                  onTap: _stopAnswer,
                  child: Text(A.t('cancel'), style: TextStyle(fontSize: 12, color: DS.err, fontWeight: FontWeight.w700)),
                ),
              ]),
            ),
        ],
      ),
    );
  }
}

/// Bottom sheet listing the raw reports of the specialist agents.
class _ReportsSheet extends StatelessWidget {
  final List<ArtReport> reports;
  const _ReportsSheet({required this.reports});

  @override
  Widget build(BuildContext context) {
    return GlassCard(
      radius: DS.rLg,
      padding: const EdgeInsets.fromLTRB(18, 16, 18, 18),
      child: ConstrainedBox(
        constraints: BoxConstraints(maxHeight: MediaQuery.of(context).size.height * 0.6),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Row(children: [
              Expanded(child: Text(A.t('reports'), style: DS.h2)),
              IconButton(
                icon: Icon(Icons.close_rounded, size: 18, color: DS.fg2),
                onPressed: () => Navigator.of(context).pop(),
              ),
            ]),
            Flexible(
              child: ListView.separated(
                shrinkWrap: true,
                itemCount: reports.length,
                separatorBuilder: (_, __) => const SizedBox(height: 10),
                itemBuilder: (_, i) {
                  final r = reports[i];
                  return Container(
                    padding: const EdgeInsets.all(12),
                    decoration: BoxDecoration(
                      color: DS.fg.withValues(alpha: DS.light ? 0.04 : 0.05),
                      borderRadius: BorderRadius.circular(DS.rMd),
                      border: Border.all(color: DS.line, width: 0.7),
                    ),
                    child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                      Row(children: [
                        ArtPill(r.agentLabel),
                        const Spacer(),
                        Text('${(r.confidence * 100).round()}% ${A.t('confidence')}',
                            style: TextStyle(fontSize: 10.5, color: DS.fg3, fontWeight: FontWeight.w700)),
                      ]),
                      const SizedBox(height: 8),
                      Text(r.task, style: TextStyle(fontSize: 12.5, fontWeight: FontWeight.w700, color: DS.fg)),
                      const SizedBox(height: 4),
                      Text(_pretty(r.result), style: DS.caption),
                      const SizedBox(height: 6),
                      Text('request_id: ${r.requestId}', style: TextStyle(fontSize: 10, color: DS.fg3)),
                      if (r.warnings.isNotEmpty)
                        Padding(
                          padding: const EdgeInsets.only(top: 6),
                          child: Text('${A.t('warnings')}: ${r.warnings.join(' · ')}',
                              style: TextStyle(fontSize: 11, color: DS.warn)),
                        ),
                      if (r.requiresConfirmation)
                        Padding(
                          padding: const EdgeInsets.only(top: 6),
                          child: ArtPill(A.t('requires_confirm'), color: DS.warn, icon: Icons.lock_clock),
                        ),
                    ]),
                  );
                },
              ),
            ),
          ],
        ),
      ),
    );
  }

  static String _pretty(dynamic v) {
    if (v == null) return 'UNKNOWN';
    if (v is Map) {
      final parts = <String>[];
      v.forEach((k, val) {
        final s = val is Map || val is List ? (val is List ? '${val.length} items' : '{…}') : '$val';
        parts.add('$k: $s');
      });
      return parts.take(8).join(' · ');
    }
    if (v is List) return '${v.length} items';
    return v.toString();
  }
}

/// Memory management: what Art remembers, with the ability to delete it.
class ArtMemoryPage extends StatefulWidget {
  const ArtMemoryPage({super.key});
  @override
  State<ArtMemoryPage> createState() => _ArtMemoryPageState();
}

class _ArtMemoryPageState extends State<ArtMemoryPage> {
  Map<String, dynamic> _long = {};
  Map<String, dynamic> _short = {};
  bool _loading = true;
  String _error = '';

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final d = await ArtClient.memory();
      if (!mounted) return;
      setState(() {
        _long = ((d['long'] as Map?) ?? {}).cast<String, dynamic>();
        _short = ((d['short'] as Map?) ?? {}).cast<String, dynamic>();
        _loading = false;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _error = e.toString();
        _loading = false;
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: DS.bg,
      appBar: AppBar(
        backgroundColor: DS.bg,
        elevation: 0,
        title: Text(A.t('memory'), style: DS.h2),
        actions: [
          IconButton(
            tooltip: A.t('clear_all'),
            icon: Icon(Icons.delete_sweep_outlined, color: DS.err),
            onPressed: () async {
              await ArtClient.clearMemory();
              await _load();
            },
          ),
        ],
      ),
      body: _loading
          ? const Center(child: CircularProgressIndicator())
          : ListView(
              padding: const EdgeInsets.fromLTRB(16, 8, 16, 40),
              children: [
                if (_error.isNotEmpty)
                  GlassCard(child: Text('${A.t('error_generic')}: $_error', style: TextStyle(color: DS.err))),
                ArtSection(title: A.t('long_memory'), children: [
                  GlassCard(
                    padding: EdgeInsets.zero,
                    child: _long.isEmpty
                        ? ArtEmpty(icon: Icons.psychology_alt_outlined, text: A.t('no_memory'))
                        : Column(
                            children: [
                              for (var i = 0; i < _long.length; i++) ...[
                                ArtRow(
                                  icon: Icons.bookmark_border_rounded,
                                  title: _long.keys.elementAt(i),
                                  subtitle: _long.values.elementAt(i).toString(),
                                  trailing: IconButton(
                                    icon: Icon(Icons.close_rounded, size: 16, color: DS.fg3),
                                    onPressed: () async {
                                      await ArtClient.setMemory(_long.keys.elementAt(i), null);
                                      await _load();
                                    },
                                  ),
                                ),
                                if (i != _long.length - 1) const ArtDivider(),
                              ],
                            ],
                          ),
                  ),
                ]),
                ArtSection(title: A.t('short_memory'), children: [
                  GlassCard(
                    padding: const EdgeInsets.all(14),
                    child: _short.isEmpty
                        ? ArtEmpty(icon: Icons.timer_outlined, text: A.t('no_memory'))
                        : Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              for (final e in _short.entries)
                                Padding(
                                  padding: const EdgeInsets.symmetric(vertical: 3),
                                  child: Row(children: [
                                    SizedBox(width: 110, child: Text(e.key, style: DS.caption)),
                                    Expanded(
                                      child: Text(
                                        e.value == null || e.value.toString().isEmpty ? '—' : e.value.toString(),
                                        style: TextStyle(fontSize: 12.5, color: DS.fg),
                                        maxLines: 2,
                                        overflow: TextOverflow.ellipsis,
                                      ),
                                    ),
                                  ]),
                                ),
                              const SizedBox(height: 6),
                              Text(A.t('temp'), style: TextStyle(fontSize: 10.5, color: DS.fg3)),
                            ],
                          ),
                  ),
                ]),
                const SizedBox(height: 8),
                Text(A.t('ai_confirm_note'), style: DS.caption),
              ],
            ),
    );
  }
}
