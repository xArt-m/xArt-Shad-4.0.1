import 'package:flutter/material.dart';
import '../core/bridge.dart';
import '../core/i18n.dart';
import '../core/state.dart';
import '../core/theme.dart';
import '../widgets/common.dart';

class ReportsPage extends StatefulWidget {
  const ReportsPage({super.key});
  @override
  State<ReportsPage> createState() => _ReportsPageState();
}

class _ReportsPageState extends State<ReportsPage> {
  Map<String, dynamic>? r;
  Map<String, List<Map<String, dynamic>>> camps = {};
  Map<String, List<Map<String, dynamic>>> unknowns = {};
  String err = '';

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      r = await Bridge.map('report');
      camps = {};
      unknowns = {};
      for (final a in app.accounts) {
        final c = await Bridge.map('campaigns', {'account': a['account']});
        camps[a['account'] as String] = (c['campaigns'] as List).map((e) => (e as Map).cast<String, dynamic>()).toList();
        unknowns[a['account'] as String] = ((c['unknowns'] as List?) ?? []).map((e) => (e as Map).cast<String, dynamic>()).toList();
      }
      err = '';
    } on BridgeError catch (e) {
      err = e.message;
    }
    if (mounted) setState(() {});
  }

  String _fmtT(int t) {
    if (t <= 0) return '';
    final d = DateTime.fromMillisecondsSinceEpoch(t * 1000);
    String p2(int v) => v.toString().padLeft(2, '0');
    return '${d.year}-${p2(d.month)}-${p2(d.day)} ${p2(d.hour)}:${p2(d.minute)}';
  }

  Future<void> _resolveUnknown(String acc, Map<String, dynamic> u, String outcome) async {
    final kind = (camps[acc] ?? []).any((c) => c['hash'] == u['hash']) ? 'announce' : 'verify';
    if (!await confirmDialog(context, outcome == 'sent' ? 'unknown_mark_sent'.tr : 'unknown_mark_failed'.tr, '', color: C.warn)) return;
    try {
      await Bridge.call('campaigns', {'account': acc, 'op': 'resolve_unknown', 'hash': u['hash'], 'guid': u['guid'], 'outcome': outcome, 'kind': kind});
      _load();
    } catch (e) {
      if (mounted) showMsg(context, '$e', error: true);
    }
  }

  @override
  Widget build(BuildContext context) {
    final d = r;
    return Scaffold(
      body: Stack(children: [
        const Positioned.fill(child: AuroraBackground()),
        SafeArea(
          child: RefreshIndicator(
            onRefresh: _load,
            child: ListView(padding: const EdgeInsets.all(18), children: [
              Row(children: [
                IconButton(onPressed: () => Navigator.pop(context), icon: const Icon(Icons.arrow_back_rounded)),
                Expanded(child: Text('reports'.tr, style: const TextStyle(fontSize: 22, fontWeight: FontWeight.w900))),
              ]),
              const SizedBox(height: 10),
              if (err.isNotEmpty) ErrorBox(err, onRetry: _load),
              const Align(alignment: AlignmentDirectional.centerEnd, child: SupportButton()),
              if (d == null && err.isEmpty) Center(child: CircularProgressIndicator(color: C.cyan)),
              if (d != null) ...[
                GridView.count(
                  crossAxisCount: 3,
                  shrinkWrap: true,
                  physics: const NeverScrollableScrollPhysics(),
                  crossAxisSpacing: 10,
                  childAspectRatio: 1.05,
                  children: [
                    StatTile(icon: Icons.check_circle_rounded, label: 'ok_count'.tr, value: '${d['ok']}', color: C.ok),
                    StatTile(icon: Icons.cancel_rounded, label: 'fail_count'.tr, value: '${d['fail']}', color: C.err),
                    StatTile(icon: Icons.hourglass_bottom_rounded, label: 'pending'.tr, value: '${d['pending']}', color: C.warn),
                  ],
                ),
                SectionTitle('per_account'.tr),
                for (final p in (d['per_account'] as List))
                  Padding(
                    padding: const EdgeInsets.only(bottom: 8),
                    child: Glass(
                      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                        Text('${p['account']}', style: const TextStyle(fontWeight: FontWeight.w800)),
                        const SizedBox(height: 4),
                        Text('${'ok_count'.tr}: ${p['ok']}  •  ${'fail_count'.tr}: ${p['fail']}  •  ${'campaigns'.tr}: ${p['campaigns']}', style: TextStyle(color: C.text2, fontSize: 12.5)),
                        for (final c in (camps[p['account']] ?? []))
                          ListTile(
                            dense: true,
                            contentPadding: EdgeInsets.zero,
                            title: Text('${c['preview']}', maxLines: 1, overflow: TextOverflow.ellipsis, style: const TextStyle(fontSize: 13)),
                            subtitle: Text('sent_to'.trf([c['count']]), style: TextStyle(fontSize: 11.5, color: C.text2)),
                            trailing: IconButton(
                              tooltip: 'delete_list'.tr,
                              icon: Icon(Icons.delete_outline_rounded, color: C.err),
                              onPressed: () async {
                                if (await confirmDialog(context, 'delete_list'.tr, 'delete_list_body'.tr, color: C.err)) {
                                  await Bridge.call('campaigns', {'account': p['account'], 'op': 'delete_sent', 'hash': c['hash']});
                                  _load();
                                }
                              },
                            ),
                          ),
                      ]),
                    ),
                  ),
                if (unknowns.values.any((l) => l.isNotEmpty)) ...[
                  SectionTitle('unknown_title'.tr),
                  Padding(padding: const EdgeInsets.only(bottom: 8), child: Text('unknown_sub'.tr, style: TextStyle(color: C.text2, fontSize: 12.5, height: 1.5))),
                  for (final acc in unknowns.keys)
                    for (final u in unknowns[acc]!)
                      Padding(
                        padding: const EdgeInsets.only(bottom: 8),
                        child: GlassLite(
                          border: C.warn.o(0.45),
                          child: Row(children: [
                            Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                              Text((u['name'] ?? '').toString().isNotEmpty ? u['name'].toString() : ((u['guid'] ?? '').toString().length > 8 ? '${u['guid']}'.substring(0, 8) : '${u['guid']}'), style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w700), maxLines: 1, overflow: TextOverflow.ellipsis),
                              Text('${u['hash']}  •  ${_fmtT((u['t'] ?? 0) as int)}', style: TextStyle(color: C.text2, fontSize: 11.5)),
                            ])),
                            TextButton(onPressed: () => _resolveUnknown(acc, u, 'sent'), child: Text('unknown_mark_sent'.tr, style: TextStyle(color: C.ok, fontWeight: FontWeight.w700))),
                            TextButton(onPressed: () => _resolveUnknown(acc, u, 'failed'), child: Text('unknown_mark_failed'.tr, style: TextStyle(color: C.err, fontWeight: FontWeight.w700))),
                          ]),
                        ),
                      ),
                ],
                SectionTitle('errors'.tr),
                if ((d['errors'] as List).isEmpty) Glass(child: Text('—', style: TextStyle(color: C.text2))),
                for (final e in (d['errors'] as List).take(10))
                  Padding(
                    padding: const EdgeInsets.only(bottom: 6),
                    child: GlassLite(
                      border: C.err.o(0.4),
                      child: Directionality(textDirection: TextDirection.ltr, child: Text('${e['t']}  ${e['acc']}  ${e['kind']}\n${e['err']}', style: TextStyle(fontSize: 12, color: C.text2))),
                    ),
                  ),
                SectionTitle('history'.tr, trailing: TextButton(
                  onPressed: () async {
                    if (await confirmDialog(context, 'clear_history'.tr, '', color: C.err)) {
                      await Bridge.call('clear_history');
                      _load();
                      app.loadRecent();
                    }
                  },
                  child: Text('clear_history'.tr, style: TextStyle(color: C.err)),
                )),
                if ((d['history'] as List).isEmpty) Glass(child: Text('no_history'.tr, style: TextStyle(color: C.text2))),
                for (final h in (d['history'] as List).take(40))
                  Padding(padding: EdgeInsets.only(bottom: 6), child: GlassLite(child: Directionality(textDirection: TextDirection.ltr, child: Text('$h', style: TextStyle(fontSize: 12, color: C.text2))))),
                const SizedBox(height: 30),
              ],
            ]),
          ),
        ),
      ]),
    );
  }
}
