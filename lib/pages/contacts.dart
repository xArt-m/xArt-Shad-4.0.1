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
  String filter = 'all';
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
        final filters = {
          'all': 'filter_all', 'today': 'filter_today', 'd30': 'filter_30', 'old': 'filter_old', 'unknown': 'filter_unknown', 'nophone': 'filter_nophone',
        };
        return RefreshIndicator(
          color: C.cyan,
          backgroundColor: C.bg2,
          onRefresh: () => app.loadContacts(refresh: true),
          child: CustomScrollView(
            physics: const AlwaysScrollableScrollPhysics(),
            slivers: [
              SliverPadding(
                padding: EdgeInsets.fromLTRB(18, top + 14, 18, 8),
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
                        for (final e in filters.entries) Padding(padding: const EdgeInsetsDirectional.only(end: 8), child: ChipX(label: e.value.tr, selected: filter == e.key, onTap: () => setState(() => filter = e.key))),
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
                    itemBuilder: (context, i) => Padding(padding: const EdgeInsets.only(bottom: 8), child: _tile(rows[i])),
                  ),
                ),
            ],
          ),
        );
      },
    );
  }

  Widget _tile(Contact c) {
    return GlassLite(
      child: Row(children: [
        Avatar(name: c.name, data: c.avatar, size: 44),
        const SizedBox(width: 12),
        Expanded(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Row(children: [
              Flexible(child: Text(c.name, style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 15), maxLines: 1, overflow: TextOverflow.ellipsis)),
              if (c.verified) const Padding(padding: EdgeInsetsDirectional.only(start: 5), child: Icon(Icons.verified_rounded, size: 16, color: C.cyan)),
            ]),
            Directionality(
              textDirection: TextDirection.ltr,
              child: Text([if (c.username.isNotEmpty) '@${c.username}', if (c.phone.isNotEmpty) c.phone].join('  •  '),
                  style: const TextStyle(color: C.text2, fontSize: 12), maxLines: 1, overflow: TextOverflow.ellipsis),
            ),
          ]),
        ),
        Column(crossAxisAlignment: CrossAxisAlignment.end, children: [
          Text('last_seen'.tr, style: const TextStyle(color: C.text2, fontSize: 10)),
          Text(c.lastOnline == 0 ? 'unknown'.tr : fmtTs(c.lastOnline), style: const TextStyle(fontSize: 11.5, color: C.text2)),
        ]),
      ]),
    );
  }
}
