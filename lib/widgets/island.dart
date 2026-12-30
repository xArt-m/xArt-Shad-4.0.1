import 'dart:async';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import '../core/art_state.dart';
import '../core/i18n.dart';
import '../core/state.dart';
import '../core/theme.dart';
import 'common.dart';

/// Two Dynamic-Island style pills side by side:
///  * connection island  – tap: expands, re-checks the Shad servers, shows result, shrinks back
///  * account island     – tap: expands into an account switcher, pick an account, it connects and shrinks back
/// Opening one squeezes the other into a small bubble (liquid morph).
class IslandBar extends StatefulWidget {
  final VoidCallback onAddAccount;
  final VoidCallback? onOpenJobs;
  const IslandBar({super.key, required this.onAddAccount, this.onOpenJobs});
  @override
  State<IslandBar> createState() => _IslandBarState();
}

class _IslandBarState extends State<IslandBar> {
  String open = ''; // '' | 'conn' | 'acc'
  Timer? _t;

  @override
  void dispose() {
    _t?.cancel();
    super.dispose();
  }

  void _close() {
    _t?.cancel();
    if (open.isNotEmpty && mounted) setState(() => open = '');
  }

  Future<void> _tapConn() async {
    if (open == 'conn') return _close();
    _t?.cancel();
    setState(() => open = 'conn');
    await Future<void>.delayed(const Duration(milliseconds: 380));
    await app.checkConnection();
    _t = Timer(const Duration(milliseconds: 2800), _close);
  }

  void _tapAcc() {
    _t?.cancel();
    if (open == 'acc') return _close();
    HapticFeedback.selectionClick();
    setState(() => open = 'acc');
    app.refreshAccounts();
  }

  @override
  Widget build(BuildContext context) {
    final sw = MediaQuery.of(context).size.width;
    final full = sw - 32 - 8 - 46;
    return TapRegion(
      onTapOutside: (_) => _close(),
      child: AnimatedBuilder(
        animation: Listenable.merge([app, art]),
        builder: (context, _) {
          final accItems = app.accounts.length;
          final accH = 70.0 + 52.0 * (accItems.clamp(0, 4)) + 52.0;
          final openH = app.jobRunning ? 182.0 : 122.0;
          return Row(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
            _connIsland(open == 'conn' ? full : (open == 'acc' ? 46 : 112), open == 'conn' ? openH : 34, open == 'acc'),
            const SizedBox(width: 8),
            _accIsland(open == 'acc' ? full : (open == 'conn' ? 46 : 128), open == 'acc' ? accH : 34, open == 'conn', accH),
          ]);
        },
      ),
    );
  }

  // ------------------------------------------------------------------ shared pill shell
  Widget _shell({required double w, required double h, required Color accent, required bool big, required VoidCallback onTap, required Widget child, required double innerW, required double innerH}) {
    final radius = big ? 30.0 : h / 2;
    return GestureDetector(
      onTap: onTap,
      child: AnimatedContainer(
        duration: const Duration(milliseconds: 560),
        curve: Curves.easeOutQuint,
        width: w,
        height: h,
        decoration: BoxDecoration(
          color: C.island,
          borderRadius: BorderRadius.circular(radius),
          boxShadow: [BoxShadow(color: accent.o(big ? 0.34 : 0.20), blurRadius: big ? 34 : 14, spreadRadius: -2)],
        ),
        child: ClipRRect(
          borderRadius: BorderRadius.circular(radius),
          child: CustomPaint(
            foregroundPainter: GlassRimPainter(radius, accent: accent, strength: 0.8),
            child: OverflowBox(
              alignment: Alignment.topCenter,
              minWidth: 0,
              maxWidth: innerW,
              minHeight: 0,
              maxHeight: innerH,
              child: SizedBox(width: innerW, height: innerH, child: child),
            ),
          ),
        ),
      ),
    );
  }

  // ------------------------------------------------------------------ connection island
  Widget _connIsland(double w, double h, bool mini) {
    final st = app.connState;
    final col = st == 'ok' ? C.ok : (st == 'fail' ? C.err : C.warn);
    final label = st == 'ok' ? 'isl_ok'.tr : (st == 'fail' ? 'isl_fail'.tr : 'isl_connecting'.tr);
    final isOpen = open == 'conn';
    final a = app.activeInfo;
    // HyperIsland doubles as the app status centre: live job progress and Art state win the collapsed pill.
    final job = app.job;
    final running = job != null && (job['status'] == 'running' || job['status'] == 'stopping');
    final jdone = running ? ((job!['processed'] ?? 0) as int) : 0;
    final jtotal = running ? ((job!['total'] ?? 0) as int) : 0;
    final jpct = jtotal == 0 ? 0 : (100 * jdone ~/ jtotal);
    final artBusy = art.busy;
    final shownLabel = running ? '${'isl_job'.tr} $jpct%' : (artBusy ? 'isl_art'.tr : label);
    final shownCol = running ? C.cyan : (artBusy ? C.purple : col);
    final Widget content;
    if (isOpen) {
      content = Padding(
        key: const ValueKey('conn-open'),
        padding: const EdgeInsets.fromLTRB(16, 14, 16, 12),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisAlignment: MainAxisAlignment.center, children: [
          Row(children: [
            _dot(col, st == 'check', 16),
            const SizedBox(width: 10),
            Expanded(child: Text('isl_title'.tr, style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 15), maxLines: 1)),
            Text(label, style: TextStyle(color: col, fontWeight: FontWeight.w800, fontSize: 13)),
          ]),
          const SizedBox(height: 10),
          ClipRRect(
            borderRadius: BorderRadius.circular(6),
            child: LinearProgressIndicator(value: running ? (jtotal == 0 ? 0.0 : jdone / jtotal) : (st == 'check' ? null : 1), minHeight: 5, color: running ? C.cyan : col, backgroundColor: C.fg.o(0.12)),
          ),
          const SizedBox(height: 10),
          Directionality(
            textDirection: TextDirection.ltr,
            child: Text('shgetdcmess.iranlms.ir${app.connDetail.isEmpty || st == 'check' ? '' : '  •  ${app.connDetail}'}', style: TextStyle(color: C.text2, fontSize: 11.5), maxLines: 1, overflow: TextOverflow.ellipsis),
          ),
          if (a != null) Padding(padding: EdgeInsets.only(top: 3), child: Text('${'active_account'.tr}: ${a['account']}', style: TextStyle(color: C.text2, fontSize: 11.5), maxLines: 1)),
          if (running) ...[
            const SizedBox(height: 10),
            GestureDetector(
              onTap: () {
                _close();
                widget.onOpenJobs?.call();
              },
              child: Row(children: [
                Icon(Icons.sync_rounded, size: 16, color: C.cyan),
                const SizedBox(width: 8),
                Expanded(
                    child: Text('${'sending'.tr}: $jdone/$jtotal  •  ${'sent_ok'.tr}: ${job!['ok']}  •  ${'sent_fail'.tr}: ${job!['fail']}',
                        style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w700), maxLines: 1, overflow: TextOverflow.ellipsis)),
                Icon(L10n.rtl ? Icons.chevron_left_rounded : Icons.chevron_right_rounded, size: 16, color: C.text2),
              ]),
            ),
          ],
        ]),
      );
    } else if (mini) {
      content = Center(key: const ValueKey('conn-mini'), child: _dot(shownCol, st == 'check' && !running && !artBusy, 12));
    } else {
      content = Row(key: ValueKey('conn-c-$shownLabel'), mainAxisAlignment: MainAxisAlignment.center, children: [
        _dot(shownCol, st == 'check' && !running && !artBusy, 11),
        const SizedBox(width: 8),
        Flexible(child: Text(shownLabel, style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w700), maxLines: 1, overflow: TextOverflow.ellipsis)),
      ]);
    }
    return _shell(
      w: w,
      h: h,
      accent: shownCol,
      big: isOpen,
      onTap: _tapConn,
      innerW: w < 60 ? 46 : (isOpen ? w : 112),
      innerH: isOpen ? (running ? 182 : 122) : 34,
      child: AnimatedSwitcher(duration: const Duration(milliseconds: 280), child: content),
    );
  }

  // ------------------------------------------------------------------ account island
  Widget _accIsland(double w, double h, bool mini, double fullH) {
    final isOpen = open == 'acc';
    final a = app.activeInfo;
    final label = a == null ? 'isl_noacc'.tr : ((a['name'] ?? '').toString().isEmpty ? a['account'].toString() : a['name'].toString());
    final busy = app.switchingTo.isNotEmpty;
    final flash = app.switchedFlash.isNotEmpty;
    final Widget content;
    if (isOpen) {
      content = Padding(
        key: const ValueKey('acc-open'),
        padding: const EdgeInsets.fromLTRB(12, 12, 12, 10),
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Row(children: [
            Icon(Icons.swap_horiz_rounded, size: 18, color: C.cyan),
            const SizedBox(width: 8),
            Expanded(child: Text('isl_switch'.tr, style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 14))),
            Text('${app.accounts.length}', style: TextStyle(color: C.text2, fontSize: 12)),
          ]),
          const SizedBox(height: 8),
          Flexible(
            child: ListView(shrinkWrap: true, padding: EdgeInsets.zero, children: [
              for (final x in app.accounts) _accRow(x),
              _addRow(),
            ]),
          ),
        ]),
      );
    } else if (mini) {
      content = Center(key: const ValueKey('acc-mini'), child: Avatar(name: label, size: 24));
    } else {
      content = Row(key: ValueKey('acc-c-$busy-$flash'), mainAxisAlignment: MainAxisAlignment.center, children: [
        if (busy)
          SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2, color: C.cyan))
        else if (flash)
          Icon(Icons.check_circle_rounded, size: 18, color: C.ok)
        else
          Avatar(name: label, size: 22),
        const SizedBox(width: 7),
        Flexible(child: Text(flash ? 'isl_switched'.tr : (busy ? 'isl_switching'.tr : label), style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w700), maxLines: 1, overflow: TextOverflow.ellipsis)),
        if (!busy && !flash) Icon(Icons.keyboard_arrow_down_rounded, size: 16, color: C.text2),
      ]);
    }
    return _shell(
      w: w,
      h: h,
      accent: flash ? C.ok : C.purple,
      big: isOpen,
      onTap: _tapAcc,
      innerW: w < 60 ? 46 : (isOpen ? w : 128),
      innerH: isOpen ? fullH : 34,
      child: AnimatedSwitcher(duration: const Duration(milliseconds: 280), child: content),
    );
  }

  Widget _accRow(Map<String, dynamic> x) {
    final acc = x['account'] as String;
    final isAct = app.active == acc;
    final sw = app.switchingTo == acc;
    final nm = (x['name'] ?? '').toString().isEmpty ? acc : x['name'].toString();
    return Padding(
      padding: const EdgeInsets.only(bottom: 6),
      child: Pressable(
        onTap: () async {
          if (isAct) return _close();
          await app.switchAccount(acc);
          _t = Timer(const Duration(milliseconds: 700), _close);
        },
        child: AnimatedContainer(
          duration: const Duration(milliseconds: 300),
          height: 46,
          padding: const EdgeInsets.symmetric(horizontal: 10),
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(16),
            color: isAct ? C.blue.o(0.22) : C.fg.o(0.06),
            border: Border.all(color: isAct ? C.blue.o(0.7) : C.fg.o(0.10)),
          ),
          child: Row(children: [
            Avatar(name: nm, size: 30),
            const SizedBox(width: 10),
            Expanded(
              child: Column(mainAxisAlignment: MainAxisAlignment.center, crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(nm, style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 13), maxLines: 1, overflow: TextOverflow.ellipsis),
                Directionality(
                  textDirection: TextDirection.ltr,
                  child: Text('$acc${(x['phone_mask'] ?? '').toString().isEmpty ? '' : '  •  ${x['phone_mask']}'}', style: TextStyle(color: C.text2, fontSize: 10.5), maxLines: 1, overflow: TextOverflow.ellipsis),
                ),
              ]),
            ),
            if (sw)
              SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2, color: C.cyan))
            else if (isAct)
              Icon(Icons.check_circle_rounded, color: C.cyan, size: 20)
            else if (x['connected'] == true)
              Icon(Icons.circle, color: C.ok, size: 9),
          ]),
        ),
      ),
    );
  }

  Widget _addRow() => Pressable(
        onTap: () {
          _close();
          widget.onAddAccount();
        },
        child: Container(
          height: 46,
          padding: const EdgeInsets.symmetric(horizontal: 12),
          decoration: BoxDecoration(borderRadius: BorderRadius.circular(16), border: Border.all(color: C.cyan.o(0.5), style: BorderStyle.solid), color: C.cyan.o(0.08)),
          child: Row(children: [
            Icon(Icons.add_rounded, color: C.cyan, size: 20),
            const SizedBox(width: 10),
            Text('isl_add'.tr, style: TextStyle(color: C.cyan, fontWeight: FontWeight.w700, fontSize: 13)),
          ]),
        ),
      );

  Widget _dot(Color c, bool spin, double s) => spin
      ? SizedBox(width: s, height: s, child: CircularProgressIndicator(strokeWidth: 2, color: c))
      : Container(width: s * 0.7, height: s * 0.7, decoration: BoxDecoration(shape: BoxShape.circle, color: c, boxShadow: [BoxShadow(color: c.o(0.7), blurRadius: 8)]));
}
