import 'package:flutter/material.dart';
import '../core/bridge.dart';
import '../core/i18n.dart';
import '../core/state.dart';
import '../core/theme.dart';
import '../widgets/common.dart';

/// Live, database-backed campaign statistics and recipient drill-down.
class CampaignStatsPage extends StatefulWidget {
  final Map<String, dynamic>? initial;
  const CampaignStatsPage({super.key, this.initial});
  @override
  State<CampaignStatsPage> createState() => _CampaignStatsPageState();
}

class _CampaignStatsPageState extends State<CampaignStatsPage> {
  Map<String, dynamic>? _data;
  String _error = '';
  bool _busy = false;
  String _query = '';
  String _filter = 'all';
  final _search = TextEditingController();

  @override
  void initState() {
    super.initState();
    _data = widget.initial;
    if (_data == null) _load(false);
  }

  @override
  void dispose() {
    _search.dispose();
    super.dispose();
  }

  Future<void> _load([bool refresh = false]) async {
    if (app.active.isEmpty) {
      setState(() => _error = 'need_account'.tr);
      return;
    }
    setState(() {
      _busy = true;
      _error = '';
    });
    try {
      _data = await Bridge.map(refresh ? 'ai_refresh' : 'campaign_status', {
        'account': app.active,
        'refresh': refresh,
      });
    } on BridgeError catch (e) {
      _error = e.message;
    } catch (e) {
      _error = e.toString();
    }
    if (mounted) setState(() => _busy = false);
  }

  List<Map<String, dynamic>> get _recipients {
    final rows = ((_data?['recipients'] as List?) ?? const []).cast<Map>().map((e) => e.cast<String, dynamic>()).toList();
    final q = _query.trim().toLowerCase();
    return rows.where((row) {
      final status = row['announce_status']?.toString() ?? 'Pending';
      if (_filter == 'remaining' && status != 'Pending' && status != 'Failed') return false;
      if (_filter == 'sent' && status != 'Sent' && status != 'Confirmed') return false;
      if (_filter == 'confirmed' && row['confirmed'] != true) return false;
      if (_filter == 'unknown' && status != 'Unknown') return false;
      if (_filter == 'unreachable' && status != 'Unreachable') return false;
      if (_filter == 'restricted' && status != 'Restricted') return false;
      if (q.isEmpty) return true;
      return row['name'].toString().toLowerCase().contains(q) ||
          row['guid'].toString().toLowerCase().contains(q) ||
          row['phone'].toString().toLowerCase().contains(q);
    }).toList();
  }

  @override
  Widget build(BuildContext context) {
    final d = _data;
    final counts = (d?['announce_counts'] as Map?)?.cast<String, dynamic>() ?? <String, dynamic>{};
    return Scaffold(
      body: Stack(children: [
        const Positioned.fill(child: AuroraBackground()),
        SafeArea(
          child: RefreshIndicator(
            color: C.cyan,
            onRefresh: () => _load(true),
            child: ListView(
              padding: const EdgeInsets.fromLTRB(18, 12, 18, 30),
              children: [
                Row(children: [
                  IconButton(onPressed: () => Navigator.maybePop(context), icon: Icon(L10n.rtl ? Icons.arrow_forward_rounded : Icons.arrow_back_rounded)),
                  Expanded(child: Text(_t('وضعیت و آمار کمپین', 'Campaign status', 'حالة الحملة'), style: const TextStyle(fontSize: 22, fontWeight: FontWeight.w900))),
                  IconButton(onPressed: _busy ? null : () => _load(true), icon: const Icon(Icons.sync_rounded, color: C.cyan)),
                ]),
                if (_error.isNotEmpty) ...[const SizedBox(height: 10), ErrorBox(_error, onRetry: () => _load(true))],
                if (d == null && _busy) const Padding(padding: EdgeInsets.all(40), child: Center(child: CircularProgressIndicator(color: C.cyan))),
                if (d != null) ...[
                  Glass(
                    tint: C.cyan,
                    child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                      Row(children: [
                        const Icon(Icons.auto_awesome_rounded, color: C.cyan),
                        const SizedBox(width: 8),
                        Expanded(child: Text(_t('به‌روزرسانی وضعیت و آمار با AI', 'Refresh status & stats with AI', 'تحديث الحالة والإحصاءات بالذكاء الاصطناعي'), style: const TextStyle(fontWeight: FontWeight.w800))),
                      ]),
                      const SizedBox(height: 8),
                      Text('${_t('حساب', 'Account', 'الحساب')}: ${d['account']}  •  ${_t('آخرین بررسی', 'Last checked', 'آخر فحص')}: ${d['updated_at'] ?? '—'}', style: const TextStyle(color: C.text2, fontSize: 12)),
                      if (d['refreshed_from_network'] == true) ...[
                        const SizedBox(height: 6),
                        Text(_t('مخاطبین دوباره از شاد خوانده و سوابق با دیتابیس تطبیق داده شدند.', 'Contacts were refreshed from Shad and reconciled with the database.', 'تمت مزامنة جهات الاتصال وتحديث قاعدة البيانات.'), style: const TextStyle(color: C.ok, fontSize: 12)),
                      ],
                    ]),
                  ),
                  const SizedBox(height: 14),
                  GridView.count(
                    crossAxisCount: 3,
                    shrinkWrap: true,
                    physics: const NeverScrollableScrollPhysics(),
                    crossAxisSpacing: 9,
                    mainAxisSpacing: 9,
                    childAspectRatio: 1.15,
                    children: [
                      StatTile(icon: Icons.people_alt_rounded, label: _t('کل مخاطبان', 'Contacts', 'جهات الاتصال'), value: '${d['total_contacts'] ?? 0}', color: C.blue),
                      StatTile(icon: Icons.check_circle_rounded, label: _t('ارسال اصلی موفق', 'Main sent', 'الإرسال الرئيسي'), value: '${d['announce_sent'] ?? 0}', color: C.ok),
                      StatTile(icon: Icons.hourglass_bottom_rounded, label: _t('باقی‌مانده', 'Remaining', 'المتبقي'), value: '${d['announce_remaining'] ?? 0}', color: C.warn),
                      StatTile(icon: Icons.verified_rounded, label: _t('تأیید ثبت‌شده', 'Confirmed', 'المؤكد'), value: '${d['announce_confirmed'] ?? 0}', color: C.cyan),
                      StatTile(icon: Icons.mark_email_unread_rounded, label: _t('در انتظار تأیید', 'Waiting', 'بانتظار'), value: '${d['waiting_confirmation'] ?? 0}', color: C.purple),
                      StatTile(icon: Icons.help_outline_rounded, label: _t('نامشخص', 'Unknown', 'غير معروف'), value: '${counts['Unknown'] ?? 0}', color: C.err),
                    ],
                  ),
                  const SizedBox(height: 12),
                  Wrap(spacing: 7, runSpacing: 7, children: [
                    _smallStat('Failed', 'ناموفق', 'Failed', counts['Failed'] ?? 0, C.err),
                    _smallStat('Unreachable', 'غیرقابل‌دسترسی', 'Unreachable', counts['Unreachable'] ?? 0, C.warn),
                    _smallStat('Restricted', 'محدودشده', 'Restricted', counts['Restricted'] ?? 0, C.err),
                    _smallStat('Skipped', 'ردشده', 'Skipped', counts['Skipped'] ?? 0, C.text2),
                  ]),
                  const SizedBox(height: 16),
                  TextField(
                    controller: _search,
                    onChanged: (v) => setState(() => _query = v),
                    decoration: InputDecoration(hintText: _t('جست‌وجوی مخاطب', 'Search recipient', 'البحث عن مستلم'), prefixIcon: const Icon(Icons.search_rounded)),
                  ),
                  const SizedBox(height: 10),
                  SingleChildScrollView(
                    scrollDirection: Axis.horizontal,
                    child: Row(children: [
                      for (final item in [
                        ('all', _t('همه', 'All', 'الكل')),
                        ('remaining', _t('باقی‌مانده', 'Remaining', 'المتبقي')),
                        ('sent', _t('موفق', 'Sent', 'ناجح')),
                        ('confirmed', _t('تأییدشده', 'Confirmed', 'المؤكد')),
                        ('unknown', _t('نامشخص', 'Unknown', 'غير معروف')),
                        ('unreachable', _t('غیرقابل‌دسترسی', 'Unreachable', 'غير قابل الوصول')),
                        ('restricted', _t('محدودشده', 'Restricted', 'مقيّد')),
                      ])
                        Padding(
                          padding: const EdgeInsetsDirectional.only(end: 7),
                          child: ChipX(label: item.$2, selected: _filter == item.$1, onTap: () => setState(() => _filter = item.$1)),
                        ),
                    ]),
                  ),
                  const SizedBox(height: 8),
                  Text('${_t('نمایش', 'Showing', 'عرض')}: ${_recipients.length}', style: const TextStyle(color: C.text2, fontSize: 12)),
                  for (final row in _recipients) ...[
                    const SizedBox(height: 8),
                    GlassLite(
                      child: ListTile(
                        contentPadding: const EdgeInsets.symmetric(horizontal: 4, vertical: 2),
                        leading: Avatar(name: row['name'].toString(), size: 42),
                        title: Text(row['name'].toString(), style: const TextStyle(fontWeight: FontWeight.w800)),
                        subtitle: Text('${row['guid']}  •  ${row['announce_status']}  •  ${_t('تلاش', 'Attempts', 'محاولات')}: ${row['attempts'] ?? 0}', style: const TextStyle(color: C.text2, fontSize: 11.5)),
                        trailing: Icon(Icons.chevron_left_rounded, color: C.text2),
                        onTap: () => _details(row),
                      ),
                    ),
                  ],
                  if (_recipients.isEmpty) Glass(child: Text(_t('موردی با این فیلتر پیدا نشد.', 'No recipient matches this filter.', 'لا يوجد مستلم مطابق.'))),
                ],
              ],
            ),
          ),
        ),
      ]),
    );
  }

  String _t(String fa, String en, String ar) => L10n.lang == 'en' ? en : (L10n.lang == 'ar' ? ar : fa);

  Widget _smallStat(String key, String fa, String en, int value, Color color) => Container(
        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 7),
        decoration: BoxDecoration(color: color.o(0.10), borderRadius: BorderRadius.circular(12), border: Border.all(color: color.o(0.25))),
        child: Text('${_t(fa, en, en)}: $value', style: TextStyle(color: color, fontSize: 11.5, fontWeight: FontWeight.w700)),
      );

  void _details(Map<String, dynamic> row) {
    showGlassSheet(
      context,
      title: row['name'].toString(),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        _detail('GUID', row['guid']?.toString() ?? ''),
        _detail(_t('وضعیت اصلی', 'Main status', 'الحالة الرئيسية'), row['announce_status']?.toString() ?? ''),
        _detail(_t('وضعیت تأیید', 'Verification status', 'حالة التحقق'), row['verify_status']?.toString() ?? ''),
        _detail(_t('تأیید ثبت‌شده', 'Confirmed', 'المؤكد'), row['confirmed'] == true ? '✓' : '—'),
        _detail(_t('تعداد تلاش', 'Attempts', 'المحاولات'), '${row['attempts'] ?? 0}'),
        if (row['error']?.toString().isNotEmpty == true) _detail(_t('خطا', 'Error', 'خطأ'), row['error'].toString()),
        TextButton.icon(
          onPressed: () async {
            try {
              final result = await Bridge.map('contact_capability', {'account': app.active, 'guid': row['guid']});
              if (context.mounted) showMsg(context, '${result['status']}: ${result['reason'] ?? result['error'] ?? ''}');
            } on BridgeError catch (e) {
              if (context.mounted) showMsg(context, e.message, error: true);
            }
          },
          icon: const Icon(Icons.network_check_rounded, size: 18),
          label: Text(_t('بررسی read-only دسترسی', 'Read-only access check', 'فحص الوصول للقراءة فقط')),
        ),
        if (row['confirmation_evidence']?.toString().isNotEmpty == true)
          _detail(_t('شواهد تأیید', 'Confirmation evidence', 'أدلة التأكيد'), row['confirmation_evidence'].toString()),
        if ((row['attempt_history'] as List?) != null && (row['attempt_history'] as List).isNotEmpty) ...[
          const SizedBox(height: 10),
          Text(_t('تاریخچهٔ تلاش‌ها', 'Attempt history', 'سجل المحاولات'), style: const TextStyle(fontWeight: FontWeight.w800)),
          for (final attempt in (row['attempt_history'] as List).take(8))
            Padding(
              padding: const EdgeInsets.symmetric(vertical: 4),
              child: Text('${attempt['attempt_no']} • ${attempt['status']} • ${attempt['created_at'] ?? ''}', style: const TextStyle(color: C.text2, fontSize: 12)),
            ),
        ],
        const SizedBox(height: 12),
        Text(_t('برای تغییر وضعیت، پاسخ و زمینه را بازبینی کنید؛ حدس یا کلمهٔ تنها کافی نیست.', 'Review the reply and context before changing status; a keyword alone is not enough.', 'راجع الرد والسياق قبل تغيير الحالة؛ الكلمة وحدها لا تكفي.'), style: const TextStyle(color: C.text2, height: 1.6)),
      ]),
    );
  }

  Widget _detail(String label, String value) => Padding(
        padding: const EdgeInsets.symmetric(vertical: 6),
        child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
          SizedBox(width: 125, child: Text(label, style: const TextStyle(color: C.text2))),
          Expanded(child: SelectableText(value.isEmpty ? '—' : value, style: const TextStyle(height: 1.4))),
        ]),
      );
}
