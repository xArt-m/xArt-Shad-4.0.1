import 'dart:async';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import '../core/i18n.dart';
import '../core/state.dart';
import '../core/theme.dart';
import '../core/service_client.dart';
import '../design_system/ds.dart';
import 'common.dart';

/// Unified Dynamic-Island / Hyper-Island pill positioned high in the status bar area.
///  * Swipe left/right to rotate smoothly between modes: Server Status ⇄ Account Switcher ⇄ Live Sending.
///  * Tap to expand as a crisp glassy bubble popup with zero lag.
class IslandBar extends StatefulWidget {
  final VoidCallback onAddAccount;
  const IslandBar({super.key, required this.onAddAccount});
  @override
  State<IslandBar> createState() => _IslandBarState();
}

class _IslandBarState extends State<IslandBar> {
  // Modes: 0 = conn, 1 = acc, 2 = send, 3 = official limits
  int _mode = 0;
  List<Map<String, dynamic>>? _limits;
  bool _limitsLoading = false;
  bool _expanded = false;
  Timer? _autoClose;
  double _dragDx = 0;

  @override
  void dispose() {
    _autoClose?.cancel();
    super.dispose();
  }

  void _close() {
    _autoClose?.cancel();
    if (_expanded && mounted) setState(() => _expanded = false);
  }

  void _rotate(int dir) {
    HapticFeedback.selectionClick();
    final hasSend = app.jobRunning || app.jobTotal > 0;
    final count = hasSend ? 4 : 3;
    setState(() {
      _mode = (_mode + dir) % count;
      if (_mode < 0) _mode += count;
    });
  }

  Future<void> _onTap() async {
    HapticFeedback.selectionClick();
    if (_expanded) {
      _close();
      return;
    }
    _autoClose?.cancel();
    setState(() => _expanded = true);
    if (_mode == 0) {
      await Future<void>.delayed(const Duration(milliseconds: 220));
      await app.checkConnection();
      _autoClose = Timer(const Duration(milliseconds: 2600), _close);
    } else if (_mode == 1) {
      app.refreshAccounts();
    } else if (_mode == 3) {
      await _loadLimits();
      _autoClose = Timer(const Duration(milliseconds: 6000), _close);
    } else {
      _autoClose = Timer(const Duration(milliseconds: 4200), _close);
    }
  }

  @override
  Widget build(BuildContext context) {
    final sw = MediaQuery.of(context).size.width;
    final expandedW = (sw - 28).clamp(240.0, 420.0);

    return TapRegion(
      onTapOutside: (_) => _close(),
      child: ListenableBuilder(
        listenable: app,
        builder: (context, _) {
          final hasSend = app.jobRunning || app.jobTotal > 0;
          final modeCount = hasSend ? 4 : 3;
          final effectiveMode = app.jobRunning && !_expanded ? 2 : (_mode >= modeCount ? 0 : _mode);
          final accent = _accentFor(effectiveMode);
          final compactW = effectiveMode == 2 ? 140.0 : (effectiveMode == 3 ? 124.0 : 132.0);
          final accItems = app.accounts.length;
          final accH = (82.0 + 52.0 * accItems.clamp(0, 4) + 52.0).clamp(150.0, 340.0);
          final expandedH = effectiveMode == 0
              ? 124.0
              : (effectiveMode == 1 ? accH : (effectiveMode == 3 ? 150.0 : 134.0));
          final w = _expanded ? expandedW : compactW;
          final h = _expanded ? expandedH : 28.0;
          final radius = _expanded ? 26.0 : 16.0;

          return GestureDetector(
            behavior: HitTestBehavior.opaque,
            onTap: _onTap,
            onHorizontalDragStart: (_) => _dragDx = 0,
            onHorizontalDragUpdate: (d) => _dragDx += d.delta.dx,
            onHorizontalDragEnd: (_) {
              if (_dragDx.abs() > 26) {
                _rotate(_dragDx < 0 ? 1 : -1);
              }
              _dragDx = 0;
            },
            child: AnimatedContainer(
              duration: Duration(milliseconds: GlassCfg.liteMode.value ? 160 : 280),
              curve: Curves.easeOutCubic,
              width: w,
              height: h,
              decoration: BoxDecoration(
                color: const Color(0xF505070C),
                borderRadius: BorderRadius.circular(radius),
                border: Border.all(color: Colors.white.o(_expanded ? 0.22 : 0.14), width: 0.9),
                boxShadow: [
                  BoxShadow(
                    color: accent.o(_expanded ? 0.32 : 0.18),
                    blurRadius: _expanded ? 28 : 12,
                    spreadRadius: -3,
                  ),
                ],
              ),
              child: ClipRRect(
                borderRadius: BorderRadius.circular(radius),
                child: AnimatedSwitcher(
                  duration: const Duration(milliseconds: 220),
                  switchInCurve: Curves.easeOutCubic,
                  switchOutCurve: Curves.easeInCubic,
                  transitionBuilder: (child, anim) => FadeTransition(
                    opacity: anim,
                    child: ScaleTransition(scale: Tween<double>(begin: 0.92, end: 1).animate(anim), child: child),
                  ),
                  child: _expanded
                      ? _buildExpanded(effectiveMode, accent)
                      : _buildCompact(effectiveMode, hasSend),
                ),
              ),
            ),
          );
        },
      ),
    );
  }

  Color _accentFor(int mode) {
    if (mode == 0) {
      return app.connState == 'ok' ? C.ok : (app.connState == 'fail' ? C.err : C.warn);
    }
    if (mode == 1) {
      return app.switchedFlash.isNotEmpty ? C.ok : C.purple;
    }
    if (mode == 3) {
      final blocked = (_limits ?? const []).where((l) => l['blocked'] == true).length;
      return blocked > 0 ? C.warn : C.ok;
    }
    return app.jobRunning ? C.cyan : C.ok;
  }

  Future<void> _loadLimits() async {
    if (mounted) setState(() => _limitsLoading = true);
    try {
      final l = await ServiceClient.limits(lang: L10n.lang);
      if (mounted) setState(() => _limits = l);
    } catch (_) {
      if (mounted) setState(() => _limits = null);
    } finally {
      if (mounted) setState(() => _limitsLoading = false);
    }
  }

  Widget _buildCompact(int mode, bool hasSend) {
    final dots = _dots(mode, hasSend ? 4 : 3);
    if (mode == 0) {
      final col = _accentFor(0);
      final label = app.connState == 'ok' ? 'isl_ok'.tr : (app.connState == 'fail' ? 'isl_fail'.tr : 'isl_connecting'.tr);
      return Padding(
        key: const ValueKey('c-conn'),
        padding: const EdgeInsets.symmetric(horizontal: 10),
        child: Row(mainAxisAlignment: MainAxisAlignment.center, children: [
          _dot(col, app.connState == 'check', 10),
          const SizedBox(width: 7),
          Flexible(child: Text(label, style: const TextStyle(fontSize: 11.5, fontWeight: FontWeight.w700, color: Colors.white), maxLines: 1, overflow: TextOverflow.ellipsis)),
          const SizedBox(width: 6),
          dots,
        ]),
      );
    }
    if (mode == 1) {
      final a = app.activeInfo;
      final label = a == null ? 'isl_noacc'.tr : ((a['name'] ?? '').toString().isEmpty ? a['account'].toString() : a['name'].toString());
      final busy = app.switchingTo.isNotEmpty;
      final flash = app.switchedFlash.isNotEmpty;
      return Padding(
        key: ValueKey('c-acc-$busy-$flash'),
        padding: const EdgeInsets.symmetric(horizontal: 10),
        child: Row(mainAxisAlignment: MainAxisAlignment.center, children: [
          if (busy)
            const SizedBox(width: 14, height: 14, child: CircularProgressIndicator(strokeWidth: 1.8, color: C.cyan))
          else if (flash)
            const Icon(Icons.check_circle_rounded, size: 15, color: C.ok)
          else
            Avatar(name: label, size: 18),
          const SizedBox(width: 6),
          Flexible(child: Text(flash ? 'isl_switched'.tr : (busy ? 'isl_switching'.tr : label), style: const TextStyle(fontSize: 11.5, fontWeight: FontWeight.w700, color: Colors.white), maxLines: 1, overflow: TextOverflow.ellipsis)),
          const SizedBox(width: 6),
          dots,
        ]),
      );
    }
    if (mode == 3) {
      final blocked = (_limits ?? const []).where((l) => l['blocked'] == true).length;
      return Padding(
        key: const ValueKey('c-ai'),
        padding: const EdgeInsets.symmetric(horizontal: 10),
        child: Row(mainAxisAlignment: MainAxisAlignment.center, children: [
          Icon(Icons.shield_outlined, size: 15, color: blocked > 0 ? C.warn : C.ok),
          const SizedBox(width: 6),
          Flexible(
            child: Text(
              blocked > 0 ? 'Shad limit · $blocked' : 'limits OK',
              style: const TextStyle(fontSize: 11.5, fontWeight: FontWeight.w700, color: Colors.white),
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
            ),
          ),
          const SizedBox(width: 6),
          dots,
        ]),
      );
    }
    // Live sending compact mode
    return Padding(
      key: ValueKey('c-send-${app.jobSent}-${app.jobTotal}'),
      padding: const EdgeInsets.symmetric(horizontal: 10),
      child: Row(mainAxisAlignment: MainAxisAlignment.center, children: [
        if (app.jobRunning)
          const SizedBox(width: 12, height: 12, child: CircularProgressIndicator(strokeWidth: 1.8, color: C.cyan))
        else
          const Icon(Icons.check_circle_rounded, size: 14, color: C.ok),
        const SizedBox(width: 6),
        Flexible(
          child: Text(
            '${app.jobSent}/${app.jobTotal}',
            style: const TextStyle(fontSize: 11.5, fontWeight: FontWeight.w800, color: Colors.white),
            maxLines: 1,
            overflow: TextOverflow.ellipsis,
          ),
        ),
        const SizedBox(width: 6),
        dots,
      ]),
    );
  }

  Widget _buildExpanded(int mode, Color accent) {
    if (mode == 0) {
      final st = app.connState;
      final label = st == 'ok' ? 'isl_ok'.tr : (st == 'fail' ? 'isl_fail'.tr : 'isl_connecting'.tr);
      final a = app.activeInfo;
      return Padding(
        key: const ValueKey('e-conn'),
        padding: const EdgeInsets.fromLTRB(16, 14, 16, 12),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisAlignment: MainAxisAlignment.center, children: [
          Row(children: [
            _dot(accent, st == 'check', 14),
            const SizedBox(width: 10),
            Expanded(child: Text('isl_title'.tr, style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 14.5, color: Colors.white), maxLines: 1)),
            Text(label, style: TextStyle(color: accent, fontWeight: FontWeight.w800, fontSize: 12.5)),
          ]),
          const SizedBox(height: 10),
          ClipRRect(
            borderRadius: BorderRadius.circular(6),
            child: LinearProgressIndicator(value: st == 'check' ? null : 1, minHeight: 4.5, color: accent, backgroundColor: Colors.white12),
          ),
          const SizedBox(height: 10),
          Directionality(
            textDirection: TextDirection.ltr,
            child: Text('shgetdcmess.iranlms.ir${app.connDetail.isEmpty || st == 'check' ? '' : '  •  ${app.connDetail}'}', style: const TextStyle(color: C.text2, fontSize: 11), maxLines: 1, overflow: TextOverflow.ellipsis),
          ),
          if (a != null) Padding(padding: const EdgeInsets.only(top: 3), child: Text('${'active_account'.tr}: ${a['account']}', style: const TextStyle(color: C.text2, fontSize: 11), maxLines: 1)),
        ]),
      );
    }
    if (mode == 1) {
      return Padding(
        key: const ValueKey('e-acc'),
        padding: const EdgeInsets.fromLTRB(12, 12, 12, 10),
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Row(children: [
            const Icon(Icons.swap_horiz_rounded, size: 17, color: C.cyan),
            const SizedBox(width: 8),
            Expanded(child: Text('isl_switch'.tr, style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 13.5, color: Colors.white))),
            Text('${app.accounts.length}', style: const TextStyle(color: C.text2, fontSize: 11.5)),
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
    }
    if (mode == 3) {
      final rows = _limits ?? const <Map<String, dynamic>>[];
      final blocked = rows.where((l) => l['blocked'] == true).toList();
      return Padding(
        key: const ValueKey('e-ai'),
        padding: const EdgeInsets.fromLTRB(14, 12, 14, 10),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisAlignment: MainAxisAlignment.center, children: [
          Row(children: [
            Icon(Icons.shield_outlined, size: 18, color: C.ok),
            const SizedBox(width: 8),
            Expanded(
              child: Text('Official limits',
                  style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 13, color: Colors.white)),
            ),
            if (_limitsLoading)
              const SizedBox(width: 13, height: 13, child: CircularProgressIndicator(strokeWidth: 1.8, color: Colors.white54))
            else
              ArtPill(blocked.isEmpty ? 'limits OK' : '${blocked.length} blocked',
                  color: blocked.isEmpty ? C.ok : C.warn),
          ]),
          const SizedBox(height: 8),
          Text(
            blocked.isEmpty
                ? 'No active official limit. A service limit is never bypassed.'
                : blocked.first['explanation'].toString(),
            style: const TextStyle(color: C.text2, fontSize: 11, height: 1.35),
            maxLines: 3,
            overflow: TextOverflow.ellipsis,
          ),
          const SizedBox(height: 6),
          Text('Accounts scanned: ${rows.length}', style: const TextStyle(color: C.text2, fontSize: 10.5)),
        ]),
      );
    }
    // Live sending expanded view
    final total = app.jobTotal;
    final processed = app.jobProcessed;
    final ratio = total > 0 ? (processed / total).clamp(0.0, 1.0) : 0.0;
    return Padding(
      key: const ValueKey('e-send'),
      padding: const EdgeInsets.fromLTRB(16, 14, 16, 12),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisAlignment: MainAxisAlignment.center, children: [
        Row(children: [
          Icon(app.jobRunning ? Icons.send_rounded : Icons.check_circle_rounded, color: accent, size: 17),
          const SizedBox(width: 8),
          Expanded(child: Text(app.jobRunning ? 'در حال ارسال...' : 'ارسال تکمیل شد', style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 14, color: Colors.white))),
          Text('${app.jobSent}/$total', style: TextStyle(color: accent, fontWeight: FontWeight.w900, fontSize: 13)),
        ]),
        const SizedBox(height: 10),
        ClipRRect(
          borderRadius: BorderRadius.circular(6),
          child: LinearProgressIndicator(value: total > 0 ? ratio : null, minHeight: 5, color: accent, backgroundColor: Colors.white12),
        ),
        const SizedBox(height: 10),
        Row(mainAxisAlignment: MainAxisAlignment.spaceBetween, children: [
          Text('${'sent_ok'.tr}: ${app.jobSent}', style: const TextStyle(color: C.ok, fontSize: 11.5, fontWeight: FontWeight.w700)),
          Text('${'sent_fail'.tr}: ${app.jobFail}', style: const TextStyle(color: C.err, fontSize: 11.5, fontWeight: FontWeight.w700)),
          Text('رد شده: ${app.jobSkip}', style: const TextStyle(color: C.warn, fontSize: 11.5, fontWeight: FontWeight.w700)),
        ]),
      ]),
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
          _autoClose = Timer(const Duration(milliseconds: 600), _close);
        },
        child: Container(
          height: 44,
          padding: const EdgeInsets.symmetric(horizontal: 10),
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(14),
            color: isAct ? C.blue.o(0.22) : Colors.white.o(0.06),
            border: Border.all(color: isAct ? C.blue.o(0.7) : Colors.white.o(0.10)),
          ),
          child: Row(children: [
            Avatar(name: nm, size: 28),
            const SizedBox(width: 10),
            Expanded(
              child: Column(mainAxisAlignment: MainAxisAlignment.center, crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(nm, style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 12.5, color: Colors.white), maxLines: 1, overflow: TextOverflow.ellipsis),
                Directionality(
                  textDirection: TextDirection.ltr,
                  child: Text('$acc${(x['phone_mask'] ?? '').toString().isEmpty ? '' : '  •  ${x['phone_mask']}'}', style: const TextStyle(color: C.text2, fontSize: 10.5), maxLines: 1, overflow: TextOverflow.ellipsis),
                ),
              ]),
            ),
            if (sw)
              const SizedBox(width: 15, height: 15, child: CircularProgressIndicator(strokeWidth: 2, color: C.cyan))
            else if (isAct)
              const Icon(Icons.check_circle_rounded, color: C.cyan, size: 19)
            else if (x['connected'] == true)
              const Icon(Icons.circle, color: C.ok, size: 8),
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
          height: 44,
          padding: const EdgeInsets.symmetric(horizontal: 12),
          decoration: BoxDecoration(borderRadius: BorderRadius.circular(14), border: Border.all(color: C.cyan.o(0.5)), color: C.cyan.o(0.08)),
          child: Row(children: [
            const Icon(Icons.add_rounded, color: C.cyan, size: 19),
            const SizedBox(width: 10),
            Text('isl_add'.tr, style: const TextStyle(color: C.cyan, fontWeight: FontWeight.w700, fontSize: 12.5)),
          ]),
        ),
      );

  Widget _dots(int active, int count) => Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          for (var i = 0; i < count; i++)
            Container(
              width: i == active ? 6 : 3.5,
              height: 3.5,
              margin: const EdgeInsets.symmetric(horizontal: 1.2),
              decoration: BoxDecoration(
                borderRadius: BorderRadius.circular(2),
                color: i == active ? Colors.white : Colors.white.o(0.32),
              ),
            ),
        ],
      );

  Widget _dot(Color c, bool spin, double s) => spin
      ? SizedBox(width: s, height: s, child: CircularProgressIndicator(strokeWidth: 1.8, color: c))
      : Container(width: s * 0.72, height: s * 0.72, decoration: BoxDecoration(shape: BoxShape.circle, color: c, boxShadow: [BoxShadow(color: c.o(0.65), blurRadius: 6)]));
}
