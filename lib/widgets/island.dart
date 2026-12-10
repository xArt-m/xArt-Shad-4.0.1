import 'dart:async';
import 'package:flutter/material.dart';
import '../core/i18n.dart';
import '../core/state.dart';
import '../core/theme.dart';

/// Dynamic-Island style connection indicator. Tap: expands, re-checks the Shad
/// servers ("connecting"), shows the result, then shrinks back to a small pill.
class HyperIsland extends StatefulWidget {
  const HyperIsland({super.key});
  @override
  State<HyperIsland> createState() => _HyperIslandState();
}

class _HyperIslandState extends State<HyperIsland> {
  bool open = false;
  Timer? _t;

  @override
  void dispose() {
    _t?.cancel();
    super.dispose();
  }

  Future<void> _tap() async {
    if (open) return;
    _t?.cancel();
    setState(() => open = true);
    await Future<void>.delayed(const Duration(milliseconds: 350));
    await app.checkConnection();
    _t = Timer(const Duration(milliseconds: 2600), () {
      if (mounted) setState(() => open = false);
    });
  }

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: app,
      builder: (context, _) {
        final st = app.connState;
        final col = st == 'ok' ? C.ok : (st == 'fail' ? C.err : C.warn);
        final label = st == 'ok' ? 'isl_ok'.tr : (st == 'fail' ? 'isl_fail'.tr : 'isl_connecting'.tr);
        final w = MediaQuery.of(context).size.width;
        final a = app.activeInfo;
        return GestureDetector(
          onTap: _tap,
          child: AnimatedContainer(
            duration: const Duration(milliseconds: 420),
            curve: Curves.easeOutBack,
            width: open ? (w - 64).clamp(250.0, 340.0).toDouble() : 132,
            height: open ? 118 : 34,
            padding: EdgeInsets.symmetric(horizontal: open ? 16 : 12, vertical: open ? 14 : 0),
            decoration: BoxDecoration(
              color: const Color(0xF2000000),
              borderRadius: BorderRadius.circular(open ? 30 : 20),
              border: Border.all(color: col.o(open ? 0.55 : 0.35)),
              boxShadow: [BoxShadow(color: col.o(open ? 0.35 : 0.18), blurRadius: open ? 30 : 12)],
            ),
            child: ClipRect(
              child: AnimatedSwitcher(
                duration: const Duration(milliseconds: 250),
                child: open
                    ? Column(key: const ValueKey('o'), crossAxisAlignment: CrossAxisAlignment.start, mainAxisAlignment: MainAxisAlignment.center, children: [
                        Row(children: [
                          _dot(col, st == 'check', 16),
                          const SizedBox(width: 10),
                          Expanded(child: Text('isl_title'.tr, style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 15), maxLines: 1)),
                          Text(label, style: TextStyle(color: col, fontWeight: FontWeight.w800, fontSize: 13)),
                        ]),
                        const SizedBox(height: 10),
                        ClipRRect(
                          borderRadius: BorderRadius.circular(6),
                          child: LinearProgressIndicator(value: st == 'check' ? null : 1, minHeight: 5, color: col, backgroundColor: Colors.white12),
                        ),
                        const SizedBox(height: 10),
                        Directionality(
                          textDirection: TextDirection.ltr,
                          child: Text(
                            'shgetdcmess.iranlms.ir${app.connDetail.isEmpty || st == 'check' ? '' : '  •  ${app.connDetail}'}',
                            style: const TextStyle(color: C.text2, fontSize: 11.5),
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                          ),
                        ),
                        if (a != null)
                          Padding(
                            padding: const EdgeInsets.only(top: 3),
                            child: Text('${'active_account'.tr}: ${a['account']}', style: const TextStyle(color: C.text2, fontSize: 11.5), maxLines: 1),
                          ),
                      ])
                    : Row(key: const ValueKey('c'), mainAxisAlignment: MainAxisAlignment.center, children: [
                        _dot(col, st == 'check', 11),
                        const SizedBox(width: 8),
                        Flexible(child: Text(label, style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w700), maxLines: 1, overflow: TextOverflow.ellipsis)),
                      ]),
              ),
            ),
          ),
        );
      },
    );
  }

  Widget _dot(Color c, bool spin, double s) => spin
      ? SizedBox(width: s, height: s, child: CircularProgressIndicator(strokeWidth: 2, color: c))
      : Container(width: s * 0.7, height: s * 0.7, decoration: BoxDecoration(shape: BoxShape.circle, color: c, boxShadow: [BoxShadow(color: c.o(0.7), blurRadius: 8)]));
}
