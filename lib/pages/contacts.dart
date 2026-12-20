import 'package:flutter/material.dart';
import '../core/i18n.dart';
import '../core/state.dart';
import '../core/theme.dart';
import '../widgets/common.dart';

class ContactsPage extends StatefulWidget {
  const ContactsPage({super.key});
  @override
  State<ContactsPage> createState() => _ContactsPageState();
}

class _ContactsPageState extends State<ContactsPage> {
  final _q = TextEditingController();
  String filter = 'today';
  bool newestFirst = true;

  @override
  void dispose() {
    _q.dispose();
    super.dispose();
  }

  List<Contact> _rows() {
    final today = DateTime.now().millisecondsSinceEpoch ~/ 1000 ~/ 86400 * 86400;
    var r = app.contacts.where((c) {
      switch (filter) {
        case 'today':
          return c.lastOnline >= today;
        case 'd30':
          return c.lastOnline >= today - 30 * 86400 && c.lastOnline < today;
        case 'old':
          return c.lastOnline > 0 && c.lastOnline < today - 30 * 86400;
        case 'unknown':
          return c.lastOnline == 0;
        case 'nophone':
          return c.phone.isEmpty;
      }
      return true;
    }).toList();
    final q = _q.text.trim().toLowerCase();
    if (q.isNotEmpty) {
      final qd = q.replaceAll(RegExp(r'\D'), '');
      r = r.where((c) => c.name.toLowerCase().contains(q) || c.username.toLowerCase().contains(q) || (qd.isNotEmpty && c.phone.contains(qd))).toList();
    }
    r.sort((a, b) => newestFirst ? b.lastOnline.compareTo(a.lastOnline) : a.lastOnline.compareTo(b.lastOnline));
    return r;
  }

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: app,
      builder: (context, _) {
        final top = MediaQuery.of(context).padding.top;
        if (app.active.isEmpty) {
          return PageScaffold(title: 'contacts'.tr, children: [Glass(child: Text('need_account'.tr, style: const TextStyle(color: C.text2)))]);
        }
        final rows = _rows();
        final now = DateTime.now().millisecondsSinceEpoch ~/ 1000;
        final todayStart = now ~/ 86400 * 86400;
        final cToday = app.contacts.where((c) => c.lastOnline >= todayStart).length;
        final cD30 = app.contacts.where((c) => c.lastOnline >= todayStart - 30 * 86400 && c.lastOnline < todayStart).length;
        final cOld = app.contacts.where((c) => c.lastOnline > 0 && c.lastOnline < todayStart - 30 * 86400).length;
        final cUnknown = app.contacts.where((c) => c.lastOnline == 0).length;
        final cNoPhone = app.contacts.where((c) => c.phone.isEmpty).length;
        final filters = {
          'today': 'فعال امروز ($cToday)',
          'd30': 'فعال ۳۰ روز ($cD30)',
          'old': 'آفلاین طولانی ($cOld)',
          'unknown': 'بی‌تعامل / نامشخص ($cUnknown)',
          'nophone': 'بدون شماره ($cNoPhone)',
          'all': 'همه (${app.contacts.length})',
        };
        return RefreshIndicator(
          color: C.cyan,
          backgroundColor: C.bg2,
          onRefresh: () => app.loadContacts(refresh: true),
          child: CustomScrollView(
            physics: const AlwaysScrollableScrollPhysics(),
            slivers: [
              SliverPadding(
                padding: EdgeInsets.fromLTRB(18, top + 40, 18, 8),
                sliver: SliverToBoxAdapter(
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Row(children: [
                      Expanded(child: Text('contacts'.tr, style: const TextStyle(fontSize: 27, fontWeight: FontWeight.w900))),
                      IconButton(onPressed: app.contactsLoading ? null : () => app.loadContacts(refresh: true), icon: const Icon(Icons.sync_rounded, color: C.cyan)),
                    ]),
                    Text('${'total'.tr}: ${app.stats['total'] ?? app.contacts.length}   •   ${'shown'.tr}: ${rows.length}${app.syncedAt.isEmpty ? '' : '   •   ${'synced'.tr}: ${app.syncedAt.substring(5, 16)}'}',
                        style: const TextStyle(color: C.text2, fontSize: 12.5)),
                    const SizedBox(height: 12),
                    TextField(
                      controller: _q,
                      onChanged: (_) => setState(() {}),
                      decoration: InputDecoration(hintText: 'search'.tr, prefixIcon: const Icon(Icons.search_rounded), suffixIcon: _q.text.isEmpty ? null : IconButton(icon: const Icon(Icons.close_rounded), onPressed: () => setState(_q.clear))),
                    ),
                    const SizedBox(height: 10),
                    SizedBox(
                      height: 38,
                      child: ListView(scrollDirection: Axis.horizontal, children: [
                        for (final e in filters.entries) Padding(padding: const EdgeInsetsDirectional.only(end: 8), child: ChipX(label: e.value, selected: filter == e.key, onTap: () => setState(() => filter = e.key))),
                        ChipX(label: newestFirst ? 'sort_new'.tr : 'sort_old'.tr, selected: true, onTap: () => setState(() => newestFirst = !newestFirst)),
                      ]),
                    ),
                    if (app.contactsError.isNotEmpty) Padding(padding: const EdgeInsets.only(top: 12), child: ErrorBox(app.contactsError, onRetry: () => app.loadContacts(refresh: true))),
                    if (app.contactsLoading) const Padding(padding: EdgeInsets.only(top: 14), child: LinearProgressIndicator(color: C.cyan, backgroundColor: Colors.white12)),
                    const SizedBox(height: 10),
                  ]),
                ),
              ),
              if (rows.isEmpty && !app.contactsLoading)
                SliverToBoxAdapter(child: Padding(padding: const EdgeInsets.all(30), child: Center(child: Text('no_contacts'.tr, style: const TextStyle(color: C.text2)))))
              else
                SliverPadding(
                  padding: const EdgeInsets.fromLTRB(18, 0, 18, 130),
                  sliver: SliverList.builder(
                    itemCount: rows.length,
                    itemBuilder: (context, i) => _tile(rows[i]),
                  ),
                ),
            ],
          ),
        );
      },
    );
  }

  Widget _tile(Contact c) {
    final now = DateTime.now().millisecondsSinceEpoch ~/ 1000;
    final online = c.lastOnline > 0 && now - c.lastOnline < 300;
    final today = now ~/ 86400 * 86400;
    String when = 'unknown'.tr;
    if (c.lastOnline > 0) {
      final d = DateTime.fromMillisecondsSinceEpoch(c.lastOnline * 1000);
      when = c.lastOnline >= today ? '${two(d.hour)}:${two(d.minute)}' : '${d.year}-${two(d.month)}-${two(d.day)}';
    }
    return Container(
      padding: const EdgeInsets.symmetric(vertical: 10, horizontal: 4),
      decoration: BoxDecoration(border: Border(bottom: BorderSide(color: Colors.white.o(0.07)))),
      child: Row(children: [
        Stack(children: [
          Avatar(name: c.name, data: c.avatar, size: 50),
          if (online)
            Positioned(
              right: 0,
              bottom: 0,
              child: Container(width: 13, height: 13, decoration: BoxDecoration(color: C.ok, shape: BoxShape.circle, border: Border.all(color: C.bg, width: 2))),
            ),
        ]),
        const SizedBox(width: 12),
        Expanded(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Row(children: [
              Flexible(child: Text(c.name, style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 15.5), maxLines: 1, overflow: TextOverflow.ellipsis)),
              if (c.verified) const Padding(padding: EdgeInsetsDirectional.only(start: 5), child: Icon(Icons.verified_rounded, size: 16, color: C.blue)),
            ]),
            const SizedBox(height: 2),
            Directionality(
              textDirection: TextDirection.ltr,
              child: Text([if (c.username.isNotEmpty) '@${c.username}', if (c.phone.isNotEmpty) c.phone].join('  •  '),
                  style: const TextStyle(color: C.text2, fontSize: 12.5), maxLines: 1, overflow: TextOverflow.ellipsis),
            ),
          ]),
        ),
        Text(online ? 'isl_ok'.tr : when, style: TextStyle(fontSize: 11.5, color: online ? C.ok : C.text2)),
      ]),
    );
  }
}
