import 'package:flutter/material.dart';
import '../core/i18n.dart';
import '../core/state.dart';
import '../core/theme.dart';

/// Data-driven insight: when are *your* contacts usually online? (from real last-online stamps)
class InsightsCard extends StatefulWidget {
  const InsightsCard({super.key});
  @override
  State<InsightsCard> createState() => _InsightsCardState();
}

class _InsightsCardState extends State<InsightsCard> {
  String _cacheKey = '';
  List<int> _bins = List<int>.filled(24, 0);
  int _n = 0, _today = 0, _inactive = 0, _best = 0, _mx = 0;

  void _compute() {
    final key = '${app.active}-${app.contacts.length}-${app.syncedAt}';
    if (key == _cacheKey) return;
    _cacheKey = key;
    final now = DateTime.now().millisecondsSinceEpoch ~/ 1000;
    final bins = List<int>.filled(24, 0);
    var n = 0, today = 0, inactive = 0;
    final dayStart = now ~/ 86400 * 86400;
    for (final c in app.contacts) {
      if (c.lastOnline <= 0) continue;
      if (c.lastOnline >= dayStart) today++;
      if (now - c.lastOnline > 30 * 86400) {
        inactive++;
        continue;
      }
      bins[DateTime.fromMillisecondsSinceEpoch(c.lastOnline * 1000).hour]++;
      n++;
    }
    var best = 0, bestSum = -1;
    for (var h = 0; h < 24; h++) {
      final s = bins[h] + bins[(h + 1) % 24];
      if (s > bestSum) {
        bestSum = s;
        best = h;
      }
    }
    final mx = bins.reduce((a, b) => a > b ? a : b);
    _bins = bins;
    _n = n;
    _today = today;
    _inactive = inactive;
    _best = best;
    _mx = mx;
  }

  @override
  Widget build(BuildContext context) {
    _compute();
    final bins = _bins;
    final n = _n;
    final today = _today;
    final inactive = _inactive;
    final best = _best;
    final mx = _mx;
    if (app.contacts.isEmpty || n < 5) {
      return Glass(child: Row(children: [
        const Icon(Icons.insights_rounded, color: C.cyan),
        const SizedBox(width: 12),
        Expanded(child: Text('no_data'.tr, style: const TextStyle(color: C.text2))),
      ]));
    }
    String hh(int h) => '${two(h % 24)}:00';
    return Glass(
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(children: [
          const Icon(Icons.auto_awesome_rounded, color: C.cyan, size: 20),
          const SizedBox(width: 8),
          Expanded(child: Text('insights'.tr, style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 15.5))),
        ]),
        const SizedBox(height: 4),
        Text('chart_title'.tr, style: const TextStyle(color: C.text2, fontSize: 12)),
        const SizedBox(height: 14),
        SizedBox(
          height: 96,
          child: TweenAnimationBuilder<double>(
            tween: Tween(begin: 0, end: 1),
            duration: Duration(milliseconds: GlassCfg.liteMode.value ? 120 : 360),
            curve: Curves.easeOutCubic,
            builder: (context, t, _) => Directionality(
              textDirection: TextDirection.ltr,
              child: Row(crossAxisAlignment: CrossAxisAlignment.end, children: [
                for (var h = 0; h < 24; h++)
                  Expanded(
                    child: Padding(
                      padding: const EdgeInsets.symmetric(horizontal: 1.5),
                      child: Container(
                        height: 6 + 90 * (mx == 0 ? 0 : bins[h] / mx) * t,
                        decoration: BoxDecoration(
                          borderRadius: BorderRadius.circular(4),
                          gradient: (h == best || h == (best + 1) % 24)
                              ? const LinearGradient(begin: Alignment.bottomCenter, end: Alignment.topCenter, colors: [C.blue, C.cyan])
                              : LinearGradient(begin: Alignment.bottomCenter, end: Alignment.topCenter, colors: [Colors.white.o(0.10), Colors.white.o(0.28)]),
                          boxShadow: (h == best || h == (best + 1) % 24) ? [BoxShadow(color: C.cyan.o(0.45), blurRadius: 8)] : null,
                        ),
                      ),
                    ),
                  ),
              ]),
            ),
          ),
        ),
        const SizedBox(height: 6),
        Directionality(
          textDirection: TextDirection.ltr,
          child: Row(mainAxisAlignment: MainAxisAlignment.spaceBetween, children: const [
            Text('00', style: TextStyle(color: C.text2, fontSize: 10)),
            Text('06', style: TextStyle(color: C.text2, fontSize: 10)),
            Text('12', style: TextStyle(color: C.text2, fontSize: 10)),
            Text('18', style: TextStyle(color: C.text2, fontSize: 10)),
            Text('23', style: TextStyle(color: C.text2, fontSize: 10)),
          ]),
        ),
        const SizedBox(height: 14),
        Row(children: [
          Expanded(child: _kpi('peak_hour'.tr, '${hh(best)} – ${hh(best + 2)}', C.cyan)),
          const SizedBox(width: 10),
          Expanded(child: _kpi('active_today'.tr, '$today', C.ok)),
          const SizedBox(width: 10),
          Expanded(child: _kpi('inactive_30'.tr, '$inactive', C.warn)),
        ]),
        const SizedBox(height: 8),
        Text('peak_sub'.tr, style: const TextStyle(color: C.text2, fontSize: 11.5)),
      ]),
    );
  }

  Widget _kpi(String l, String v, Color c) => Container(
        padding: const EdgeInsets.all(10),
        decoration: BoxDecoration(color: c.o(0.10), borderRadius: BorderRadius.circular(14), border: Border.all(color: c.o(0.35))),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          FittedBox(fit: BoxFit.scaleDown, child: Text(v, style: TextStyle(color: c, fontWeight: FontWeight.w900, fontSize: 15))),
          const SizedBox(height: 2),
          Text(l, style: const TextStyle(color: C.text2, fontSize: 10.5), maxLines: 2),
        ]),
      );
}
