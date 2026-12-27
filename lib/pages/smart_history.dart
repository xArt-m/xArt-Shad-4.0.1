import 'package:flutter/material.dart';
import '../core/bridge.dart';
import '../core/state.dart';
import '../core/theme.dart';
import '../widgets/common.dart';

/// Smart History & Cross-Account Duplicate Checker powered by ShadDB.
class SmartHistoryPage extends StatefulWidget {
  const SmartHistoryPage({super.key});
  @override
  State<SmartHistoryPage> createState() => _SmartHistoryPageState();
}

class _SmartHistoryPageState extends State<SmartHistoryPage> {
  final _textCtrl = TextEditingController();
  String _kind = 'main';
  bool _busy = false;
  String _error = '';
  Map<String, dynamic>? _result;

  @override
  void dispose() {
    _textCtrl.dispose();
    super.dispose();
  }

  Future<void> _check() async {
    final text = _textCtrl.text.trim();
    if (text.isEmpty) {
      setState(() => _error = 'Enter a message text to inspect.');
      return;
    }
    setState(() {
      _busy = true;
      _error = '';
      _result = null;
    });
    try {
      final guids = app.contacts.map((c) => c.guid).where((g) => g.isNotEmpty).toList();
      final r = await Bridge.map('db_cross_account_stats', {
        'account': app.active,
        'kind': _kind,
        'body': text,
        'guids': guids,
      });
      if (mounted) setState(() => _result = r);
    } on BridgeError catch (e) {
      if (mounted) setState(() => _error = e.message);
    } catch (e) {
      if (mounted) setState(() => _error = e.toString());
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final r = _result;
    final sentCurrent = (r?['sent_by_current'] as List?)?.length ?? 0;
    final sentOtherList = (r?['sent_by_other'] as List?) ?? const [];
    final failed = (r?['failed'] as List?)?.length ?? 0;
    final unknown = (r?['unknown'] as List?)?.length ?? 0;
    final eligible = (r?['eligible'] as List?)?.length ?? 0;
    final ms = r?['elapsed_ms'];

    return Scaffold(
      backgroundColor: GlassCfg.current.bg,
      body: PageScaffold(
        title: 'Smart History',
        subtitle: 'Cross-account duplicate & delivery inspector',
        children: [
          Glass(
            radius: 20,
            padding: const EdgeInsets.all(14),
            child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              Wrap(spacing: 8, children: [
                ChipX(label: 'Main Message', selected: _kind == 'main', onTap: () => setState(() => _kind = 'main')),
                ChipX(label: 'Phone Confirmation', selected: _kind == 'verify', onTap: () => setState(() => _kind = 'verify')),
              ]),
              const SizedBox(height: 12),
              TextField(
                controller: _textCtrl,
                maxLines: 3,
                decoration: const InputDecoration(
                  labelText: 'Message Text',
                  hintText: 'Paste the exact message to check across all accounts...',
                ),
              ),
              if (_error.isNotEmpty) ...[
                const SizedBox(height: 10),
                Text(_error, style: const TextStyle(color: C.err, fontSize: 12.5)),
              ],
              const SizedBox(height: 12),
              GradientButton(
                label: 'Inspect Across All Accounts',
                icon: Icons.manage_search_rounded,
                busy: _busy,
                onPressed: _check,
              ),
            ]),
          ),
          if (r != null) ...[
            const SizedBox(height: 12),
            Glass(
              radius: 20,
              padding: const EdgeInsets.all(14),
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Row(children: [
                  const Expanded(child: Text('Inspection Result', style: TextStyle(fontWeight: FontWeight.w800, fontSize: 15))),
                  if (ms != null)
                    Text('${ms} ms', style: const TextStyle(color: C.cyan, fontSize: 11.5, fontWeight: FontWeight.w700)),
                ]),
                const SizedBox(height: 10),
                _statRow('Sent (current account)', '$sentCurrent', C.ok),
                _statRow('Sent (other accounts)', '${sentOtherList.length}', C.warn),
                _statRow('Failed attempts', '$failed', C.err),
                _statRow('Unknown (auto-resend blocked)', '$unknown', C.purple),
                _statRow('Eligible (never sent)', '$eligible', C.cyan),
                if (sentOtherList.isNotEmpty) ...[
                  const SizedBox(height: 12),
                  const Text('Previous sends from other accounts', style: TextStyle(fontWeight: FontWeight.w700, fontSize: 12.5)),
                  const SizedBox(height: 6),
                  for (final item in sentOtherList.take(20))
                    Padding(
                      padding: const EdgeInsets.symmetric(vertical: 3),
                      child: Text(
                        '${(item as Map)['guid']}  •  ${item['account']}  •  ${fmtTs((item['created_at'] as num?)?.toInt() ?? 0)}',
                        style: const TextStyle(color: C.text2, fontSize: 11.5),
                      ),
                    ),
                ],
              ]),
            ),
          ],
        ],
      ),
    );
  }

  Widget _statRow(String label, String value, Color c) => Padding(
        padding: const EdgeInsets.symmetric(vertical: 5),
        child: Row(children: [
          Container(width: 8, height: 8, decoration: BoxDecoration(shape: BoxShape.circle, color: c)),
          const SizedBox(width: 8),
          Expanded(child: Text(label, style: const TextStyle(fontSize: 13))),
          Text(value, style: TextStyle(color: c, fontWeight: FontWeight.w800, fontSize: 13.5)),
        ]),
      );
}
