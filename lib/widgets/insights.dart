import 'package:flutter/material.dart';
import '../core/i18n.dart';
import '../core/state.dart';
import '../core/theme.dart';

/// Prism UI inspired instant analytics card.
/// Always renders cleanly even before full contact sync, and updates instantaneously with memoization.
class InsightsCard extends StatefulWidget {
  const InsightsCard({super.key});
  @override
  State<InsightsCard> createState() => _InsightsCardState();
}

class _InsightsCardState extends State<InsightsCard> {
  String _cacheKey = '';
  List<int> _bins = List<int>.filled(24, 0);
  int _n = 0, _today = 0, _inactive = 0, _unknown = 0, _noPhone = 0, _best = 18, _mx = 1;

  void _compute() {
    final key = '${app.active}-${app.contacts.length}-${app.syncedAt}';
    if (key == _cacheKey) return;
    _cacheKey = key;
    final now = DateTime.now().millisecondsSinceEpoch ~/ 1000;
    final bins = List<int>.filled(24, 0);
    var n = 0, today = 0, inactive = 0, unknown = 0, noPhone = 0;
    final dayStart = now ~/ 86400 * 86400;
    for (final c in app.contacts) {
      if (c.phone.isEmpty) noPhone++;
      if (c.lastOnline <= 0) {
        unknown++;
        continue;
      }
      if (c.lastOnline >= dayStart) today++;
      if (now - c.lastOnline > 30 * 86400) {
        inactive++;
        continue;
      }
      bins[DateTime.fromMillisecondsSinceEpoch(c.lastOnline * 1000).hour]++;
      n++;
    }
    var best = 18, bestSum = -1;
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
    _unknown = unknown;
    _noPhone = noPhone;
    _best = best;
    _mx = mx <= 0 ? 1 : mx;
  }

  @override
  Widget build(BuildContext context) {
    _compute();
    final p = GlassCfg.current;
    final hasData = app.contacts.isNotEmpty && _n > 0;
    String hh(int h) => '${two(h % 24)}:00';
    final total = app.contacts.length;

    return Glass(
      radius: 24,
      padding: const EdgeInsets.all(16),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(children: [
          Container(
            width: 32,
            height: 32,
            decoration: BoxDecoration(
              color: p.primary.o(0.18),
              borderRadius: BorderRadius.circular(10),
            ),
            child: Icon(Icons.auto_graph_rounded, color: p.accent, size: 18),
          ),
          const SizedBox(width: 10),
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text('تحلیل هوشمند مخاطبین', style: TextStyle(fontWeight: FontWeight.w800, fontSize: 15, color: p.light ? const Color(0xFF0F172A) : Colors.white)),
              Text(
                hasData ? 'بر اساس آخرین بازدید $_n مخاطب فعال' : 'پس از همگام‌سازی مخاطبین، نمودار واقعی تکمیل می‌شود',
                style: TextStyle(color: p.light ? const Color(0xFF64748B) : C.text2, fontSize: 11.5),
              ),
            ]),
          ),
        ]),
        const SizedBox(height: 16),
        SizedBox(
          height: 88,
          child: TweenAnimationBuilder<double>(
            tween: Tween(begin: 0, end: 1),
            duration: Duration(milliseconds: GlassCfg.liteMode.value ? 100 : 320),
            curve: Curves.easeOutCubic,
            builder: (context, t, _) => Directionality(
              textDirection: TextDirection.ltr,
              child: Row(crossAxisAlignment: CrossAxisAlignment.end, children: [
                for (var h = 0; h < 24; h++)
                  Expanded(
                    child: Padding(
                      padding: const EdgeInsets.symmetric(horizontal: 1.4),
                      child: Container(
                        height: hasData
                            ? (6 + 80 * (_bins[h] / _mx) * t)
                            : (8 + ((h % 5) * 3.5)) * t,
                        decoration: BoxDecoration(
                          borderRadius: BorderRadius.circular(4),
                          color: hasData && (h == _best || h == (_best + 1) % 24)
                              ? p.accent
                              : (p.light ? Colors.black.o(hasData ? 0.14 : 0.06) : Colors.white.o(hasData ? 0.18 : 0.08)),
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
          child: Row(mainAxisAlignment: MainAxisAlignment.spaceBetween, children: [
            Text('00:00', style: TextStyle(color: p.light ? const Color(0xFF64748B) : C.text2, fontSize: 10)),
            Text('06:00', style: TextStyle(color: p.light ? const Color(0xFF64748B) : C.text2, fontSize: 10)),
            Text('12:00', style: TextStyle(color: p.light ? const Color(0xFF64748B) : C.text2, fontSize: 10)),
            Text('18:00', style: TextStyle(color: p.light ? const Color(0xFF64748B) : C.text2, fontSize: 10)),
            Text('23:00', style: TextStyle(color: p.light ? const Color(0xFF64748B) : C.text2, fontSize: 10)),
          ]),
        ),
        const SizedBox(height: 14),
        Row(children: [
          Expanded(child: _kpi('بهترین ساعت', hasData ? '${hh(_best)}–${hh(_best + 2)}' : '—', p.accent, p.light)),
          const SizedBox(width: 8),
          Expanded(child: _kpi('فعال امروز', '$_today', C.ok, p.light)),
          const SizedBox(width: 8),
          Expanded(child: _kpi('آفلاین ۳۰+', '$_inactive', C.warn, p.light)),
        ]),
        if (total > 0) ...[
          const SizedBox(height: 10),
          Wrap(spacing: 8, runSpacing: 6, children: [
            _pill('کل: $total', p.primary),
            _pill('بی‌تعامل / نامشخص: $_unknown', C.text2),
            _pill('بدون شماره: $_noPhone', C.err),
          ]),
        ],
      ]),
    );
  }

  Widget _kpi(String l, String v, Color c, bool light) => Container(
        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 9),
        decoration: BoxDecoration(
          color: c.o(light ? 0.12 : 0.10),
          borderRadius: BorderRadius.circular(14),
          border: Border.all(color: c.o(0.28), width: 0.8),
        ),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          FittedBox(fit: BoxFit.scaleDown, child: Text(v, style: TextStyle(color: c, fontWeight: FontWeight.w800, fontSize: 14.5))),
          const SizedBox(height: 2),
          Text(l, style: TextStyle(color: light ? const Color(0xFF475569) : C.text2, fontSize: 10.5), maxLines: 1, overflow: TextOverflow.ellipsis),
        ]),
      );

  Widget _pill(String text, Color c) => Container(
        padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 4),
        decoration: BoxDecoration(
          color: c.o(0.12),
          borderRadius: BorderRadius.circular(10),
        ),
        child: Text(text, style: TextStyle(color: c, fontSize: 10.5, fontWeight: FontWeight.w600)),
      );
}
