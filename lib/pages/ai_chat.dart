import 'dart:async';
import 'package:flutter/material.dart';
import '../core/art_state.dart';
import '../core/bridge.dart';
import '../core/i18n.dart';
import '../core/state.dart';
import '../core/theme.dart';
import '../widgets/common.dart';

Widget artAvatar(double s) => ClipOval(
      child: Image.asset('assets/art/character.png', width: s, height: s, fit: BoxFit.cover, alignment: const Alignment(0, -0.62)),
    );

String _fmtVal(dynamic v) {
  if (v == null) return '—';
  if (v is bool) return v ? '✓' : '✗';
  if (v is num) return v.toString();
  if (v is String) return v.isEmpty ? '—' : v;
  if (v is List) {
    if (v.isEmpty) return '—';
    final parts = <String>[];
    for (final e in v.take(8)) {
      if (e is Map) {
        parts.add(e.entries.map((x) => '${x.key}: ${_fmtVal(x.value)}').join(' • '));
      } else {
        parts.add(_fmtVal(e));
      }
    }
    return parts.join('\n');
  }
  if (v is Map) {
    if (v.isEmpty) return '—';
    return v.entries.map((e) => '${e.key}: ${_fmtVal(e.value)}').join('\n');
  }
  return v.toString();
}

class AiPage extends StatefulWidget {
  const AiPage({super.key});
  @override
  State<AiPage> createState() => _AiPageState();
}

class _AiPageState extends State<AiPage> {
  final _ctrl = TextEditingController();
  final _scroll = ScrollController();

  @override
  void initState() {
    super.initState();
    art.load().then((_) => art.welcome());
    art.addListener(_jump);
  }

  void _jump() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (_scroll.hasClients) _scroll.jumpTo(_scroll.position.maxScrollExtent);
    });
  }

  @override
  void dispose() {
    art.removeListener(_jump);
    _ctrl.dispose();
    _scroll.dispose();
    super.dispose();
  }

  void _send([String? t]) {
    final v = (t ?? _ctrl.text).trim();
    if (v.isEmpty) return;
    _ctrl.clear();
    unawaited(art.send(v));
    _jump();
  }

  @override
  Widget build(BuildContext context) {
    final top = MediaQuery.of(context).padding.top;
    final bottom = MediaQuery.of(context).padding.bottom;
    return AnimatedBuilder(
      animation: Listenable.merge([art, app]),
      builder: (context, _) {
        final status = art.busy
            ? 'art_thinking'.tr
            : app.jobRunning
                ? 'art_running_op'.tr
                : 'art_online_local'.tr;
        return Column(children: [
          Padding(
            padding: EdgeInsets.fromLTRB(18, top + 42, 12, 6),
            child: Row(children: [
              artAvatar(48),
              const SizedBox(width: 12),
              Expanded(
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  const Text('Art', style: TextStyle(fontSize: 19, fontWeight: FontWeight.w900)),
                  Text(status, style: TextStyle(color: C.text2, fontSize: 12)),
                ]),
              ),
              IconButton(
                tooltip: 'art_memory_clear'.tr,
                onPressed: art.msgs.isEmpty
                    ? null
                    : () async {
                        if (await confirmDialog(context, 'art_memory_clear'.tr, '', color: C.err)) {
                          await art.clearAll();
                          if (mounted) setState(() {});
                        }
                      },
                icon: Icon(Icons.delete_sweep_outlined, color: C.text2),
              ),
            ]),
          ),
          Expanded(
            child: art.msgs.isEmpty && !art.busy
                ? Center(
                    child: Column(mainAxisSize: MainAxisSize.min, children: [
                      artAvatar(110),
                      const SizedBox(height: 14),
                      Text('art_online_local'.tr, style: TextStyle(color: C.text2)),
                    ]),
                  )
                : ListView.builder(
                    controller: _scroll,
                    physics: const AlwaysScrollableScrollPhysics(),
                    padding: const EdgeInsets.fromLTRB(16, 10, 16, 18),
                    itemCount: art.msgs.length + (art.busy ? 1 : 0),
                    itemBuilder: (context, i) {
                      if (i >= art.msgs.length) return const _TypingBubble();
                      final m = art.msgs[i];
                      return m.role == 'user' ? _userBubble(m.text) : _artBubble(m);
                    },
                  ),
          ),
          if (app.jobRunning)
            Padding(
              padding: const EdgeInsets.only(bottom: 8),
              child: GestureDetector(
                onTap: () => Bridge.call('job_cancel').catchError((_) => null),
                child: Container(
                  padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 9),
                  decoration: BoxDecoration(color: C.err.o(0.16), borderRadius: BorderRadius.circular(24), border: Border.all(color: C.err.o(0.55))),
                  child: Row(mainAxisSize: MainAxisSize.min, children: [
                    Icon(Icons.stop_circle_outlined, size: 17, color: C.err),
                    const SizedBox(width: 7),
                    Text('cancel_send'.tr, style: TextStyle(color: C.err, fontWeight: FontWeight.w800, fontSize: 13)),
                  ]),
                ),
              ),
            ),
          SizedBox(
            height: 36,
            child: ListView(scrollDirection: Axis.horizontal, padding: const EdgeInsets.symmetric(horizontal: 14), children: [
              for (final k in const ['art_sug1', 'art_sug2', 'art_sug3', 'art_sug4'])
                Padding(
                  padding: const EdgeInsetsDirectional.only(end: 8),
                  child: ChipX(label: k.tr, selected: false, onTap: () => _send(k.tr)),
                ),
            ]),
          ),
          Padding(
            padding: EdgeInsets.fromLTRB(14, 8, 14, bottom + 92),
            child: Container(
              decoration: BoxDecoration(
                color: C.fg.o(0.07),
                borderRadius: BorderRadius.circular(27),
                border: Border.all(color: C.fg.o(0.18)),
              ),
              child: Row(children: [
                const SizedBox(width: 14),
                Icon(Icons.auto_awesome_rounded, size: 19, color: C.text2),
                const SizedBox(width: 9),
                Expanded(
                  child: TextField(
                    controller: _ctrl,
                    minLines: 1,
                    maxLines: 4,
                    textInputAction: TextInputAction.send,
                    onSubmitted: (_) => _send(),
                    decoration: InputDecoration(border: InputBorder.none, hintText: 'art_hint'.tr),
                  ),
                ),
                const SizedBox(width: 6),
                Pressable(
                  onTap: art.busy ? null : () => _send(),
                  child: Container(
                    width: 44,
                    height: 44,
                    margin: const EdgeInsetsDirectional.only(end: 6),
                    decoration: BoxDecoration(shape: BoxShape.circle, color: C.blue, boxShadow: [BoxShadow(color: C.blue.o(0.4), blurRadius: 14)]),
                    child: Icon(Icons.arrow_upward_rounded, color: C.onAccent, size: 22),
                  ),
                ),
              ]),
            ),
          ),
        ]);
      },
    );
  }

  Widget _userBubble(String text) => Align(
        alignment: AlignmentDirectional.centerEnd,
        child: Container(
          constraints: const BoxConstraints(maxWidth: 320),
          margin: const EdgeInsets.only(bottom: 12),
          padding: const EdgeInsets.fromLTRB(15, 11, 15, 9),
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(20),
            gradient: LinearGradient(colors: [C.bubbleA, C.bubbleB]),
            border: Border.all(color: C.fg.o(0.22)),
          ),
          child: Text(text, style: const TextStyle(height: 1.5)),
        ),
      );

  Widget _artBubble(ArtMsg m) => Padding(
        padding: const EdgeInsets.only(bottom: 14),
        child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
          artAvatar(34),
          const SizedBox(width: 9),
          Expanded(
            child: Container(
              padding: const EdgeInsets.all(14),
              decoration: BoxDecoration(
                color: C.fg.o(0.06),
                borderRadius: BorderRadius.circular(20),
                border: Border.all(color: C.fg.o(0.14)),
              ),
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                if (m.text.isNotEmpty) Text(m.text, style: const TextStyle(height: 1.55)),
                for (final r in m.reports)
                  if (r is Map) _ReportCard((r as Map).cast<String, dynamic>()),
                if (m.action != null) _actionCard(m),
              ]),
            ),
          ),
        ]),
      );

  Widget _actionCard(ArtMsg m) {
    final a = m.action!;
    final type = (a['type'] ?? '').toString();
    if (m.actionDone) {
      return Padding(
        padding: const EdgeInsets.only(top: 10),
        child: Row(children: [
          Icon(Icons.check_circle_rounded, size: 17, color: C.ok),
          const SizedBox(width: 7),
          Text('ok'.tr, style: TextStyle(color: C.text2, fontWeight: FontWeight.w700, fontSize: 12.5)),
        ]),
      );
    }
    String segLabel = '';
    final seg = (a['segment'] ?? '').toString();
    if (seg == 'no_pv') {
      segLabel = 'seg_no_pv'.tr;
    } else if (seg == 'main_no_verify') {
      segLabel = 'seg_main_no_verify'.tr;
    } else if (seg == 'verify_pending') {
      segLabel = 'seg_verify_pending'.tr;
    } else if (seg == 'main_not_sent') {
      segLabel = 'seg_main_not_sent'.tr;
    }
    return Container(
      margin: const EdgeInsets.only(top: 12),
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: C.blue.o(0.10),
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: C.blue.o(0.45)),
      ),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(children: [
          Icon(Icons.pending_actions_rounded, size: 18, color: C.cyan),
          const SizedBox(width: 8),
          Expanded(
            child: Text(
              '${'art_f_account'.tr}: ${a['account'] ?? '—'}${a['total'] != null ? '  •  ${a['total']}' : ''}${segLabel.isEmpty ? '' : '  •  $segLabel'}',
              style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 13),
            ),
          ),
        ]),
        const SizedBox(height: 11),
        Row(children: [
          Expanded(child: GlassButton(label: 'cancel'.tr, icon: Icons.close_rounded, onPressed: () => art.cancelAction(m))),
          const SizedBox(width: 9),
          Expanded(
            child: GradientButton(
              label: 'art_confirm'.tr,
              icon: Icons.play_arrow_rounded,
              busy: art.busy,
              onPressed: type == 'confirm_plan' || type == 'confirm_sync' ? () => art.confirmAction(m) : null,
            ),
          ),
        ]),
      ]),
    );
  }
}

class _ReportCard extends StatefulWidget {
  final Map<String, dynamic> report;
  const _ReportCard(this.report);
  @override
  State<_ReportCard> createState() => _ReportCardState();
}

class _ReportCardState extends State<_ReportCard> {
  bool open = false;

  @override
  Widget build(BuildContext context) {
    final r = widget.report;
    final agent = (r['source_agent'] ?? 'art').toString();
    final labelKey = agent == 'campaign' ? 'art_agent_campaign' : agent == 'account' ? 'art_agent_account' : 'art_agent_art';
    final icon = agent == 'campaign' ? Icons.campaign_rounded : agent == 'account' ? Icons.manage_accounts_rounded : Icons.auto_awesome_rounded;
    final conf = ((r['confidence'] as num?) ?? 0).toDouble();
    final result = (r['result'] as Map?)?.cast<String, dynamic>() ?? {};
    final warnings = ((r['warnings'] as List?) ?? const []).map((e) => e.toString()).toList();
    final entries = result.entries.where((e) => e.key != 'token').toList();
    final shown = open ? entries : entries.take(5).toList();
    return Container(
      margin: const EdgeInsets.only(top: 12),
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: C.fg.o(0.05),
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: C.fg.o(0.13)),
      ),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(children: [
          Icon(icon, size: 16, color: C.cyan),
          const SizedBox(width: 7),
          Expanded(child: Text(labelKey.tr, style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 12.5))),
          Text('${'art_confidence'.tr} ${(conf * 100).round()}%', style: TextStyle(color: C.text2, fontSize: 11)),
        ]),
        const SizedBox(height: 7),
        ClipRRect(
          borderRadius: BorderRadius.circular(4),
          child: LinearProgressIndicator(value: conf.clamp(0, 1), minHeight: 5, color: C.cyan, backgroundColor: C.fg.o(0.12)),
        ),
        if ((r['task'] ?? '').toString().isNotEmpty)
          Padding(padding: const EdgeInsets.only(top: 7), child: Text((r['task'] ?? '').toString(), style: TextStyle(color: C.text2, fontSize: 11))),
        for (final e in shown)
          Padding(
            padding: const EdgeInsets.only(top: 6),
            child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
              SizedBox(width: 118, child: Text('art_f_${e.key}'.tr, style: TextStyle(color: C.text2, fontSize: 12))),
              Expanded(child: Directionality(textDirection: TextDirection.ltr, child: Text(_fmtVal(e.value), style: const TextStyle(fontSize: 12.5, height: 1.4)))),
            ]),
          ),
        for (final w in warnings)
          Padding(
            padding: const EdgeInsets.only(top: 7),
            child: Row(children: [
              Icon(Icons.warning_amber_rounded, size: 15, color: C.warn),
              const SizedBox(width: 6),
              Expanded(child: Text(w == 'pv' ? 'warn_pv_unavailable'.tr : w, style: TextStyle(color: C.warn, fontSize: 12))),
            ]),
          ),
        if (entries.length > 5)
          GestureDetector(
            onTap: () => setState(() => open = !open),
            child: Padding(
              padding: const EdgeInsets.only(top: 8),
              child: Row(mainAxisSize: MainAxisSize.min, children: [
                Text('art_details'.tr, style: TextStyle(color: C.cyan, fontSize: 12, fontWeight: FontWeight.w700)),
                Icon(open ? Icons.keyboard_arrow_up_rounded : Icons.keyboard_arrow_down_rounded, size: 17, color: C.cyan),
              ]),
            ),
          ),
      ]),
    );
  }
}

class _TypingBubble extends StatefulWidget {
  const _TypingBubble();
  @override
  State<_TypingBubble> createState() => _TypingBubbleState();
}

class _TypingBubbleState extends State<_TypingBubble> with SingleTickerProviderStateMixin {
  late final AnimationController _c = AnimationController(vsync: this, duration: const Duration(milliseconds: 950))..repeat();

  @override
  void dispose() {
    _c.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 14),
      child: Row(children: [
        artAvatar(34),
        const SizedBox(width: 9),
        Container(
          padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 13),
          decoration: BoxDecoration(color: C.fg.o(0.06), borderRadius: BorderRadius.circular(20), border: Border.all(color: C.fg.o(0.14))),
          child: AnimatedBuilder(
            animation: _c,
            builder: (context, _) {
              final v = _c.value;
              return Row(mainAxisSize: MainAxisSize.min, children: [
                for (var i = 0; i < 3; i++)
                  Padding(
                    padding: EdgeInsetsDirectional.only(end: i == 2 ? 0 : 6),
                    child: Opacity(
                      opacity: 0.35 + 0.65 * (0.5 + 0.5 * _sin(6.28318 * (v - i * 0.16))),
                      child: Container(width: 8, height: 8, decoration: BoxDecoration(shape: BoxShape.circle, color: C.text2)),
                    ),
                  ),
              ]);
            },
          ),
        ),
      ]),
    );
  }

  double _sin(double x) {
    // tiny local sine to avoid importing dart:math just for the dots
    var r = x % 6.28318530718;
    if (r > 3.14159265359) r -= 6.28318530718;
    return r - r * r * r / 6 + r * r * r * r * r / 120;
  }
}
