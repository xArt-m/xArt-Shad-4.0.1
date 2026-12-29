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
  Map<String, List<Map<String, dynamic>>> verifyCamps = {};
  List<Map<String, dynamic>> operations = [];
  String err = '';
  bool loading = false;
  String busyOperation = '';

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    if (loading) return;
    loading = true;
    try {
      if (app.accounts.isEmpty) await app.refreshAccounts();
      final report = await Bridge.map('report');
      final nextCamps = <String, List<Map<String, dynamic>>>{};
      final nextVerify = <String, List<Map<String, dynamic>>>{};
      for (final a in app.accounts) {
        final account = a['account'] as String;
        final c = await Bridge.map('campaigns', {'account': account});
        nextCamps[account] = (c['campaigns'] as List)
            .map((e) => (e as Map).cast<String, dynamic>()).toList();
        nextVerify[account] = (c['verify'] as List)
            .map((e) => (e as Map).cast<String, dynamic>()).toList();
      }
      final op = await Bridge.map('operations', <String, dynamic>{});
      final nextOperations = (op['items'] as List)
          .map((e) => (e as Map).cast<String, dynamic>())
          .where((e) => e['state'] == 'UNKNOWN' || e['state'] == 'RATE_LIMITED')
          .toList();
      r = report;
      camps = nextCamps;
      verifyCamps = nextVerify;
      operations = nextOperations;
      err = '';
    } on BridgeError catch (e) {
      err = e.message;
    } finally {
      loading = false;
      if (mounted) setState(() {});
    }
  }

  Future<void> _archive(String account, Map<String, dynamic> campaign, String kind) async {
    final archived = campaign['status'] == 'archived';
    final yes = await confirmDialog(
      context,
      (archived ? 'unarchive_list' : 'archive_list').tr,
      (archived ? 'unarchive_list_body' : 'archive_list_body').tr,
      color: archived ? C.cyan : C.warn,
    );
    if (yes != true || !mounted) return;
    try {
      await Bridge.call('campaigns', {
        'account': account, 'op': archived ? 'unarchive' : 'archive',
        'kind': kind, 'hash': campaign['hash'],
      });
      await _load();
    } on BridgeError catch (e) {
      if (mounted) showMsg(context, e.message, error: true);
    }
  }

  Future<void> _verify(Map<String, dynamic> item) async {
    final key = '${item['account']}:${item['contact_guid']}:${item['attempt_id']}';
    setState(() => busyOperation = key);
    try {
      final args = <String, dynamic>{
        'account': item['account'], 'contact_guid': item['contact_guid'],
        'campaign_hash': item['campaign_hash'], 'kind': item['kind'],
      };
      if (item['attempt_id'] is int) args['attempt_id'] = item['attempt_id'];
      final result = await Bridge.call('job_verify', args);
      await _load();
      await app.refreshJob();
      await app.loadRecent();
      if (mounted) showMsg(context, '${'verify_done'.tr}: ${result['state'] ?? 'UNKNOWN'}');
    } on BridgeError catch (e) {
      if (mounted) showMsg(context, e.message, error: true);
    } finally {
      if (mounted) setState(() => busyOperation = '');
    }
  }

  Future<void> _detail(Map<String, dynamic> item) async {
    if (item['attempt_id'] is! int) return;
    try {
      final d = await Bridge.map('operation_detail', {'attempt_id': item['attempt_id']});
      final attempt = (d['attempt'] as Map).cast<String, dynamic>();
      final lines = <String>[
        '${'state'.tr}: ${attempt['result'] ?? 'UNKNOWN'}',
        '${'request_started_at'.tr}: ${attempt['request_started_at'] ?? '—'}',
        '${'request_sent_at'.tr}: ${attempt['request_sent_at'] ?? '—'}',
        '${'response_received_at'.tr}: ${attempt['response_received_at'] ?? '—'}',
        '${'server_accepted_at'.tr}: ${attempt['server_accepted_at'] ?? '—'}',
        '${'receipt_received_at'.tr}: ${attempt['receipt_received_at'] ?? '—'}',
        '${'evidence'.tr}: ${attempt['evidence'] ?? '—'}',
      ];
      for (final v in (d['verifications'] as List).take(3)) {
        lines.add('${v['state']}  ${v['evidence'] ?? ''}');
      }
      if (!mounted) return;
      await showGlassSheet(
        context,
        title: 'operation_details'.tr,
        child: Directionality(
          textDirection: TextDirection.ltr,
          child: SelectableText(lines.join('\n\n'), style: const TextStyle(fontSize: 12, height: 1.5)),
        ),
      );
    } on BridgeError catch (e) {
      if (mounted) showMsg(context, e.message, error: true);
    }
  }

  Future<void> _recover(Map<String, dynamic> item) async {
    final evidence = TextEditingController();
    String scope = item['state'] == 'RATE_LIMITED' ? 'operation' : 'account';
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: Text('recovery_evidence'.tr),
        content: SingleChildScrollView(
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            Text('recovery_help'.tr, style: const TextStyle(color: C.text2)),
            const SizedBox(height: 12),
            DropdownButtonFormField<String>(
              value: scope,
              decoration: InputDecoration(labelText: 'scope'.tr),
              items: [
                DropdownMenuItem(value: 'account', child: Text('scope_account'.tr)),
                DropdownMenuItem(value: 'operation', child: Text('scope_operation'.tr)),
                DropdownMenuItem(value: 'service', child: Text('scope_service'.tr)),
              ],
              onChanged: (v) => scope = v ?? scope,
            ),
            const SizedBox(height: 12),
            TextField(
              controller: evidence,
              minLines: 3,
              maxLines: 6,
              decoration: InputDecoration(labelText: 'evidence'.tr, border: const OutlineInputBorder()),
            ),
          ]),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(dialogContext, false), child: Text('cancel'.tr)),
          TextButton(onPressed: () => Navigator.pop(dialogContext, true), child: Text('ok'.tr)),
        ],
      ),
    );
    if (confirmed == true) {
      final value = evidence.text.trim();
      if (value.isEmpty) {
        if (mounted) showMsg(context, 'recovery_required'.tr, error: true);
      } else {
        try {
          final result = await Bridge.map('rate_limit_resolve', {
            'account': item['account'], 'evidence': value, 'scope': scope,
            'campaign_hash': item['campaign_hash'], 'contact_guid': item['contact_guid'],
            'kind': item['kind'],
          });
          if (result['recovery_recorded'] != true) {
            if (mounted) showMsg(context, 'recovery_required'.tr, error: true);
            return;
          }
          await _load();
          await app.refreshJob();
          if (mounted) showMsg(context, 'recovery_recorded'.tr);
        } on BridgeError catch (e) {
          if (mounted) showMsg(context, e.message, error: true);
        }
      }
    }
    evidence.dispose();
  }

  Widget _stat(IconData icon, String label, Object value, Color color) =>
      StatTile(icon: icon, label: label, value: '$value', color: color);

  Widget _campaign(String account, Map<String, dynamic> c, String kind) {
    final archived = c['status'] == 'archived';
    return ListTile(
      dense: true,
      contentPadding: EdgeInsets.zero,
      title: Text('${c['preview']}', maxLines: 1, overflow: TextOverflow.ellipsis, style: const TextStyle(fontSize: 13)),
      subtitle: Text(
        '${'sent_to'.trf([c['count']])}  •  ${'unknown'.tr}: ${c['unknown']}  •  ${'rate_limited'.tr}: ${c['rate_limited']}  •  ${c['status'] ?? ''}',
        style: const TextStyle(fontSize: 11.5, color: C.text2),
      ),
      trailing: IconButton(
        tooltip: (archived ? 'unarchive_list' : 'archive_list').tr,
        icon: Icon(archived ? Icons.unarchive_outlined : Icons.archive_outlined,
            color: archived ? C.cyan : C.warn),
        onPressed: () => _archive(account, c, kind),
      ),
    );
  }

  Widget _operation(Map<String, dynamic> item) {
    final state = item['state']?.toString() ?? 'UNKNOWN';
    final color = state == 'RATE_LIMITED' ? C.err : C.warn;
    final key = '${item['account']}:${item['contact_guid']}:${item['attempt_id']}';
    final busy = busyOperation == key;
    return Padding(
      padding: const EdgeInsets.only(bottom: 8),
      child: GlassLite(
        border: color.o(0.45),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(children: [
            Expanded(child: Text('${item['account']}  •  ${item['contact_guid']}', style: const TextStyle(fontWeight: FontWeight.w800))),
            Pill(state, color: color),
          ]),
          const SizedBox(height: 5),
          Text('${item['kind']}  •  ${item['campaign_hash']}', style: const TextStyle(color: C.text2, fontSize: 11)),
          if ((item['evidence'] ?? '').toString().isNotEmpty) ...[
            const SizedBox(height: 5),
            Text('${'evidence'.tr}: ${item['evidence']}', style: const TextStyle(color: C.text2, fontSize: 12)),
          ],
          const SizedBox(height: 8),
          Wrap(spacing: 8, runSpacing: 8, children: [
            GlassButton(label: 'verify_now'.tr, icon: Icons.fact_check_outlined, color: C.cyan,
                onPressed: busy ? null : () => _verify(item)),
            if (item['attempt_id'] is int)
              GlassButton(label: 'operation_details'.tr, icon: Icons.timeline_rounded,
                  onPressed: busy ? null : () => _detail(item)),
            if (state == 'RATE_LIMITED')
              GlassButton(label: 'recovery_evidence'.tr, icon: Icons.admin_panel_settings_outlined,
                  color: C.warn, onPressed: busy ? null : () => _recover(item)),
          ]),
          if (busy) const Padding(padding: EdgeInsets.only(top: 8), child: LinearProgressIndicator(color: C.cyan)),
        ]),
      ),
    );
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
              if (d == null && err.isEmpty) const Center(child: CircularProgressIndicator(color: C.cyan)),
              if (d != null) ...[
                GridView.count(
                  crossAxisCount: 3,
                  shrinkWrap: true,
                  physics: const NeverScrollableScrollPhysics(),
                  crossAxisSpacing: 10,
                  mainAxisSpacing: 10,
                  childAspectRatio: 1.05,
                  children: [
                    _stat(Icons.check_circle_rounded, 'ok_count'.tr, d['ok'], C.ok),
                    _stat(Icons.cancel_rounded, 'fail_count'.tr, d['fail'], C.err),
                    _stat(Icons.help_outline_rounded, 'unknown'.tr, d['unknown'], C.warn),
                    _stat(Icons.block_rounded, 'rate_limited'.tr, d['rate_limited'], C.err),
                    _stat(Icons.hourglass_bottom_rounded, 'pending'.tr, d['pending'], C.warn),
                    _stat(Icons.play_circle_outline_rounded, 'eligible'.tr, d['eligible'], C.cyan),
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
                        Text('${'ok_count'.tr}: ${p['ok']}  •  ${'fail_count'.tr}: ${p['fail']}  •  ${'unknown'.tr}: ${p['unknown']}  •  ${'rate_limited'.tr}: ${p['rate_limited']}\n'
                            '${'campaigns'.tr}: ${p['campaigns']}  •  ${p['status'] ?? ''}',
                            style: const TextStyle(color: C.text2, fontSize: 12.5)),
                        for (final c in (camps[p['account']] ?? [])) _campaign(p['account'] as String, c, 'announce'),
                        for (final c in (verifyCamps[p['account']] ?? [])) _campaign(p['account'] as String, c, 'verify'),
                      ]),
                    ),
                  ),
                SectionTitle('review_operations'.tr),
                if (operations.isEmpty) Glass(child: Text('no_review'.tr, style: const TextStyle(color: C.text2))),
                for (final item in operations) _operation(item),
                SectionTitle('errors'.tr),
                if ((d['errors'] as List).isEmpty) Glass(child: Text('—', style: const TextStyle(color: C.text2))),
                for (final e in (d['errors'] as List).take(10))
                  Padding(
                    padding: const EdgeInsets.only(bottom: 6),
                    child: GlassLite(
                      border: C.err.o(0.4),
                      child: Directionality(textDirection: TextDirection.ltr, child: Text('${e['t']}  ${e['acc']}  ${e['kind']}\n${e['err']}', style: const TextStyle(fontSize: 12, color: C.text2))),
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
                  child: Text('clear_history'.tr, style: const TextStyle(color: C.err)),
                )),
                if ((d['history'] as List).isEmpty) Glass(child: Text('no_history'.tr, style: const TextStyle(color: C.text2))),
                for (final h in (d['history'] as List).take(40))
                  Padding(padding: const EdgeInsets.only(bottom: 6), child: GlassLite(child: Directionality(textDirection: TextDirection.ltr, child: Text('$h', style: const TextStyle(fontSize: 12, color: C.text2))))),
                const SizedBox(height: 30),
              ],
            ]),
          ),
        ),
      ]),
    );
  }
}
