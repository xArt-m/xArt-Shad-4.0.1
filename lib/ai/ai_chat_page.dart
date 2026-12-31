import 'dart:async';
import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../core/bridge.dart';
import '../core/state.dart';
import '../core/theme.dart';
import '../design_system/ds.dart';
import '../localization/art_strings.dart';
import '../pages/account_check.dart';
import '../pages/accounts.dart';
import '../pages/contacts.dart';
import '../pages/settings.dart';
import '../pages/shad_profile.dart';
import '../pages/text_manage.dart';
import '../settings/art_settings_page.dart';
import '../widgets/common.dart';
import 'art_client.dart';
import 'art_welcome.dart';

/// The conversation.
///
/// Full-width, dark, one column of messages (user on one side, Art on the
/// other), the reply revealed progressively as it is written, and a composer with
/// only three things: the text field, `+`, and send. The history lives in SQLite,
/// so leaving the app does not lose the conversation and the context comes back
/// with it.
class ArtChatPage extends StatefulWidget {
  final String? initialPrompt;
  const ArtChatPage({super.key, this.initialPrompt});
  @override
  State<ArtChatPage> createState() => _ArtChatPageState();
}

class _Msg {
  final String role; // 'user' | 'art'
  final String text;
  final List<String> steps;
  final String token;
  final bool needsConfirm;
  _Msg({
    required this.role,
    required this.text,
    this.steps = const <String>[],
    this.token = '',
    this.needsConfirm = false,
  });
}

class _ArtChatPageState extends State<ArtChatPage> {
  final _input = TextEditingController();
  final _scroll = ScrollController();
  final _focus = FocusNode();

  String _sid = '';
  final List<_Msg> _msgs = <_Msg>[];
  bool _sending = false;
  String _status = '';
  bool _booted = false;

  // progressive reveal of the real reply
  int _typingIndex = -1;
  int _typingPos = 0;
  Timer? _typer;

  @override
  void initState() {
    super.initState();
    _boot();
  }

  @override
  void dispose() {
    _typer?.cancel();
    _input.dispose();
    _scroll.dispose();
    _focus.dispose();
    super.dispose();
  }

  Future<void> _boot() async {
    try {
      final d = await Bridge.map('chat_sessions');
      final list = ((d['sessions'] as List?) ?? const []).map((e) => (e as Map).cast<String, dynamic>()).toList();
      if (list.isNotEmpty) {
        _sid = (list.first['id'] ?? '').toString();
        await _loadMessages();
      } else {
        await _newSession();
      }
    } catch (_) {
      await _newSession();
    }
    if (!mounted) return;
    setState(() => _booted = true);
    _scrollBottom();
    final p = widget.initialPrompt;
    if (p != null && p.trim().isNotEmpty) {
      await _send(p);
    }
  }

  Future<void> _newSession() async {
    try {
      final d = await Bridge.map('chat_new', {'account': app.active});
      _sid = (d['id'] ?? '').toString();
      _msgs.clear();
      if (mounted) setState(() {});
    } catch (_) {}
  }

  Future<void> _loadMessages() async {
    if (_sid.isEmpty) return;
    try {
      final d = await Bridge.map('chat_list', {'session_id': _sid});
      final list = ((d['messages'] as List?) ?? const []).map((e) => (e as Map).cast<String, dynamic>());
      _msgs
        ..clear()
        ..addAll(list.map((m) => _Msg(
              role: (m['role'] ?? 'art').toString(),
              text: (m['body'] ?? '').toString(),
              steps: (((m['meta'] as Map?)?['steps'] as List?) ?? const []).map((s) => s.toString()).toList(),
            )));
      if (mounted) setState(() {});
      _scrollBottom();
    } catch (_) {}
  }

  Future<void> _persist(String role, String body, [Map<String, dynamic> meta = const {}]) async {
    if (_sid.isEmpty) return;
    try {
      await Bridge.call('chat_append', {'session_id': _sid, 'role': role, 'body': body, 'meta': meta});
    } catch (_) {}
  }

  void _scrollBottom() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!_scroll.hasClients) return;
      _scroll.animateTo(_scroll.position.maxScrollExtent,
          duration: const Duration(milliseconds: 260), curve: Curves.easeOutCubic);
    });
  }

  void _startTyping(int index) {
    _typer?.cancel();
    _typingIndex = index;
    _typingPos = 0;
    _typer = Timer.periodic(const Duration(milliseconds: 18), (t) {
      final full = _msgs[index].text;
      if (_typingPos >= full.length) {
        t.cancel();
        setState(() {
          _typingIndex = -1;
          _typingPos = 0;
        });
        _scrollBottom();
        return;
      }
      setState(() => _typingPos = math.min(full.length, _typingPos + 4));
      if (_typingPos % 40 == 0) _scrollBottom();
    });
  }

  Future<void> _send(String raw) async {
    final text = raw.trim();
    if (text.isEmpty || _sending) return;
    if (_sid.isEmpty) await _newSession();
    _input.clear();
    setState(() {
      _msgs.add(_Msg(role: 'user', text: text));
      _sending = true;
      _status = A.t('chat_thinking');
    });
    await _persist('user', text);
    _scrollBottom();
    try {
      final ans = await ArtClient.ask(text, account: app.active);
      if (!mounted) return;
      setState(() {
        _msgs.add(_Msg(
          role: 'art',
          text: ans.reply,
          steps: ans.steps,
          token: ans.confirmToken,
          needsConfirm: ans.requiresConfirmation,
        ));
        _sending = false;
        _status = '';
      });
      await _persist('art', ans.reply, {
        'intent': ans.intent,
        'tool': ans.tool,
        'steps': ans.steps,
      });
      _startTyping(_msgs.length - 1);
      _scrollBottom();
    } on BridgeError catch (e) {
      if (!mounted) return;
      setState(() {
        _msgs.add(_Msg(role: 'art', text: e.message));
        _sending = false;
        _status = '';
      });
      _scrollBottom();
    }
  }

  /// A command that talks to a bridge method and shows the real result.
  Future<void> _runDirect(String label, String method, Map<String, dynamic> args) async {
    setState(() {
      _msgs.add(_Msg(role: 'user', text: label));
      _sending = true;
      _status = A.t('chat_working');
    });
    _scrollBottom();
    try {
      final d = await Bridge.map(method, args);
      final text = _summarize(method, d);
      if (!mounted) return;
      setState(() {
        _msgs.add(_Msg(role: 'art', text: text));
        _sending = false;
        _status = '';
      });
      await _persist('art', text, {'tool': method});
      _startTyping(_msgs.length - 1);
    } on BridgeError catch (e) {
      if (!mounted) return;
      setState(() {
        _msgs.add(_Msg(role: 'art', text: e.message));
        _sending = false;
        _status = '';
      });
    }
    _scrollBottom();
  }

  /// Turns a bridge answer into a short, factual message. Every number here is
  /// read from the result, never typed by hand.
  String _summarize(String method, Map<String, dynamic> d) {
    switch (method) {
      case 'list_accounts':
        final list = ((d['accounts'] as List?) ?? const []);
        if (list.isEmpty) return A.t('chat_no_accounts');
        final active = app.active;
        final lines = list.map((a) {
          final m = (a as Map).cast<String, dynamic>();
          final id = (m['account'] ?? '').toString();
          final connected = m['connected'] == true ? A.t('chat_connected') : A.t('chat_disconnected');
          return '• $id — $connected${id == active ? ' · ${A.t('chat_active')}' : ''}';
        }).join('\n');
        return '${A.f('chat_accounts_found', ['${list.length}'])}\n$lines';
      case 'delivery_refresh':
        final main = ((d['main'] as Map?) ?? const {}).cast<String, dynamic>();
        final verify = ((d['verify'] as Map?) ?? const {}).cast<String, dynamic>();
        return A.f('chat_refresh_done', [
          '${main['sent'] ?? 0}',
          '${main['remaining'] ?? 0}',
          '${verify['awaiting'] ?? 0}',
          '${main['unknown'] ?? 0}',
        ]);
      case 'delivery_stats':
        final main = ((d['main_block'] as Map?) ?? const {}).cast<String, dynamic>();
        final verify = ((d['verify_block'] as Map?) ?? const {}).cast<String, dynamic>();
        return A.f('chat_stats_line', [
          '${main['sent'] ?? 0}',
          '${main['remaining'] ?? 0}',
          '${verify['sent'] ?? 0}',
          '${verify['awaiting'] ?? 0}',
        ]);
      case 'engine_status':
        final engine = (d['engine'] ?? '').toString();
        final llm = ((d['llm'] as Map?) ?? const {}).cast<String, dynamic>();
        final files = (llm['files'] as List?) ?? const [];
        final modelName = files.isEmpty
            ? A.t('chat_no_model')
            : (((files.first as Map)['file'] ?? '').toString());
        return A.f('chat_engine_line', [
          engine.isEmpty ? 'nlu_core' : engine,
          modelName.isEmpty ? A.t('chat_no_model') : modelName,
          (llm['active'] == true ? A.t('chat_loaded') : A.t('chat_not_loaded')),
        ]);
      default:
        return d.toString();
    }
  }

  Future<void> _confirm(_Msg m) async {
    try {
      final r = await Bridge.map('ai_confirm', {'token': m.token});
      if (!mounted) return;
      setState(() {
        _msgs.add(_Msg(role: 'art', text: (r['reply'] ?? A.t('chat_done')).toString()));
      });
      await _persist('art', (r['reply'] ?? A.t('chat_done')).toString());
      _scrollBottom();
    } on BridgeError catch (e) {
      if (!mounted) return;
      setState(() => _msgs.add(_Msg(role: 'art', text: e.message)));
    }
  }

  Future<void> _copy(String text) async {
    await Clipboard.setData(ClipboardData(text: text));
    if (mounted) showMsg(context, A.t('chat_copied'));
  }

  Future<void> _clearChat() async {
    if (_sid.isEmpty) return;
    try {
      await Bridge.map('chat_clear', {'session_id': _sid});
    } catch (_) {}
    if (!mounted) return;
    setState(_msgs.clear);
  }

  // --------------------------------------------------------------- + menu
  Future<void> _openPlus(Offset at) async {
    await showArtBubble<void>(
      context: context,
      tag: 'chat_plus',
      anchor: at,
      builder: (ctx) => _PlusMenu(
        onAsk: (s) {
          Navigator.of(ctx).pop();
          _send(s);
        },
        onDirect: (label, method, args) {
          Navigator.of(ctx).pop();
          _runDirect(label, method, args);
        },
        onMemory: () {
          Navigator.of(ctx).pop();
          Navigator.of(context).push(MaterialPageRoute(builder: (_) => const ArtMemoryPage()));
        },
        onPage: (page) {
          Navigator.of(ctx).pop();
          Navigator.of(context).push(MaterialPageRoute(builder: (_) => page));
        },
        onFile: () {
          Navigator.of(ctx).pop();
          _pickFile();
        },
      ),
    );
  }

  Future<void> _pickFile() async {
    try {
      final picked = await Bridge.map('file_pick', {'kind': 'auto'});
      final path = (picked['path'] ?? '').toString();
      if (path.isEmpty) return;
      final imported = await Bridge.map('file_import', {'path': path});
      final chars = (imported['chars'] ?? 0);
      final preview = (imported['preview'] ?? '').toString();
      if (!mounted) return;
      setState(() {
        _msgs.add(_Msg(role: 'user', text: A.f('chat_file_chosen', [(picked['name'] ?? path).toString()])));
        _msgs.add(_Msg(
          role: 'art',
          text: '${A.f('chat_file_loaded', ['$chars'])}\n\n$preview',
        ));
      });
      await _persist('art', A.f('chat_file_loaded', ['$chars']));
      _scrollBottom();
    } on BridgeError catch (e) {
      if (!mounted) return;
      setState(() => _msgs.add(_Msg(role: 'art', text: e.message)));
    }
  }

  Future<void> _openHistory() async {
    await showArtBubble<void>(
      context: context,
      tag: 'chat_history',
      builder: (ctx) => _HistorySheet(
        currentId: _sid,
        onPick: (id) async {
          Navigator.of(ctx).pop();
          setState(() => _sid = id);
          await _loadMessages();
        },
        onNew: () async {
          Navigator.of(ctx).pop();
          await _newSession();
          if (mounted) setState(_msgs.clear);
        },
        onClear: () {
          Navigator.of(ctx).pop();
          _clearChat();
        },
        onDelete: (id) async {
          try {
            await Bridge.map('chat_delete', {'session_id': id});
          } catch (_) {}
          if (id == _sid) await _newSession();
          if (mounted) setState(() {});
        },
        onClose: () => Navigator.of(ctx).pop(),
      ),
    );
  }

  // ------------------------------------------------------------------- UI
  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: DS.bg,
      resizeToAvoidBottomInset: true,
      body: SafeArea(
        bottom: false,
        child: Column(
          children: [
            _header(),
            Expanded(
              child: !_booted
                  ? const Center(child: SizedBox(width: 22, height: 22, child: CircularProgressIndicator(strokeWidth: 2)))
                  : _msgs.isEmpty
                      ? ArtEntryView(
                          onAsk: _send,
                          onOpenChat: () => _focus.requestFocus(),
                        )
                      : ListView.builder(
                          controller: _scroll,
                          padding: const EdgeInsets.fromLTRB(16, 10, 16, 16),
                          itemCount: _msgs.length + (_sending ? 1 : 0),
                          itemBuilder: (context, i) {
                            if (i >= _msgs.length) return _thinking();
                            return _bubble(i);
                          },
                        ),
            ),
            if (_sending && _status.isNotEmpty)
              Padding(
                padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 4),
                child: Row(children: [
                  const TypingDots(),
                  const SizedBox(width: 8),
                  Expanded(child: Text(_status, style: DS.caption, maxLines: 1, overflow: TextOverflow.ellipsis)),
                ]),
              ),
            _composer(),
          ],
        ),
      ),
    );
  }

  Widget _header() {
    // The title is one line and ellipsised on purpose: on a narrow phone a
    // wrapping title used to break into one letter per line.
    return Padding(
      padding: const EdgeInsets.fromLTRB(4, 6, 4, 4),
      child: Row(children: [
        IconButton(
          tooltip: A.t('back'),
          icon: Icon(Icons.arrow_back_rounded, color: DS.fg, size: 20),
          onPressed: () => Navigator.of(context).maybePop(),
        ),
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            mainAxisSize: MainAxisSize.min,
            children: [
              Text(
                A.t('chat_title'),
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                softWrap: false,
                style: DS.h2,
              ),
              Text(
                app.active.isEmpty ? A.t('chat_no_account') : app.active,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                softWrap: false,
                style: DS.caption,
              ),
            ],
          ),
        ),
        IconButton(
          tooltip: A.t('chat_history'),
          icon: Icon(Icons.history_rounded, color: DS.fg2, size: 20),
          onPressed: _openHistory,
        ),
      ]),
    );
  }

  Widget _thinking() {
    return Padding(
      padding: const EdgeInsets.only(top: 8, bottom: 8),
      child: Row(children: [
        const ArtPortrait(mood: ArtMood.thinking, size: 22),
        const SizedBox(width: 8),
        GlassCard(
          radius: 16,
          padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
          child: Row(mainAxisSize: MainAxisSize.min, children: [
            const TypingDots(),
            const SizedBox(width: 8),
            Text(A.t('chat_thinking'), style: DS.caption),
          ]),
        ),
      ]),
    );
  }

  Widget _bubble(int i) {
    final m = _msgs[i];
    final mine = m.role == 'user';
    final full = m.text;
    final shown = (i == _typingIndex) ? full.substring(0, math.min(_typingPos, full.length)) : full;
    final body = _RichBody(text: shown);
    return Padding(
      padding: EdgeInsetsDirectional.only(top: 6, bottom: 6, start: mine ? 46 : 0, end: mine ? 0 : 12),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        mainAxisAlignment: mine ? MainAxisAlignment.end : MainAxisAlignment.start,
        children: [
          if (!mine) ...[const ArtPortrait(mood: ArtMood.thinking, size: 22), const SizedBox(width: 8)],
          Flexible(
            child: GestureDetector(
              onLongPress: () => _copy(full),
              child: Container(
                padding: const EdgeInsets.fromLTRB(14, 11, 14, 11),
                decoration: BoxDecoration(
                  color: mine ? DS.accent.withValues(alpha: DS.light ? 0.08 : 0.14) : DS.charcoal,
                  borderRadius: BorderRadius.circular(16),
                  border: Border.all(color: DS.line, width: 0.7),
                ),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    body,
                    if (!mine && m.steps.isNotEmpty) ...[
                      const SizedBox(height: 8),
                      for (final s in m.steps)
                        Padding(
                          padding: const EdgeInsets.only(top: 2),
                          child: Row(children: [
                            Icon(Icons.check_circle_outline_rounded, size: 12, color: DS.fg3),
                            const SizedBox(width: 6),
                            Expanded(child: Text(s, style: DS.caption)),
                          ]),
                        ),
                    ],
                    if (m.needsConfirm && m.token.isNotEmpty && i == _msgs.length - 1) ...[
                      const SizedBox(height: 10),
                      ArtButton(label: A.t('confirm'), icon: Icons.check_rounded, onTap: () => _confirm(m)),
                    ],
                    if (!mine && i != _typingIndex) ...[
                      const SizedBox(height: 6),
                      Align(
                        alignment: AlignmentDirectional.centerEnd,
                        child: GestureDetector(
                          onTap: () => _copy(full),
                          child: Row(mainAxisSize: MainAxisSize.min, children: [
                            Icon(Icons.copy_rounded, size: 13, color: DS.fg3),
                            const SizedBox(width: 4),
                            Text(A.t('chat_copy'), style: TextStyle(fontSize: 10.5, color: DS.fg3)),
                          ]),
                        ),
                      ),
                    ],
                  ],
                ),
              ),
            ),
          ),
        ],
      ),
    );
  }

  Widget _composer() {
    return Padding(
      padding: EdgeInsets.fromLTRB(12, 6, 12, 12 + MediaQuery.of(context).padding.bottom * 0.0),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.end,
        children: [
          _round(
            icon: Icons.add_rounded,
            onTap: () {
              final box = context.findRenderObject() as RenderBox?;
              final at = box == null ? null : box.localToGlobal(Offset.zero);
              _openPlus(at ?? Offset.zero);
            },
          ),
          const SizedBox(width: 8),
          Expanded(
            child: Container(
              constraints: const BoxConstraints(minHeight: 46, maxHeight: 132),
              padding: const EdgeInsets.symmetric(horizontal: 14),
              decoration: BoxDecoration(
                color: DS.charcoal,
                borderRadius: BorderRadius.circular(23),
                border: Border.all(color: DS.line, width: 0.8),
              ),
              child: TextField(
                controller: _input,
                focusNode: _focus,
                minLines: 1,
                maxLines: 5,
                textInputAction: TextInputAction.send,
                style: TextStyle(color: DS.fg, fontSize: 14.5),
                decoration: InputDecoration(
                  border: InputBorder.none,
                  hintText: A.t('chat_hint'),
                  hintStyle: DS.caption,
                ),
                onSubmitted: _send,
              ),
            ),
          ),
          const SizedBox(width: 8),
          _round(
            icon: _sending ? Icons.hourglass_top_rounded : Icons.arrow_upward_rounded,
            filled: true,
            onTap: _sending ? null : () => _send(_input.text),
          ),
        ],
      ),
    );
  }

  Widget _round({required IconData icon, VoidCallback? onTap, bool filled = false}) {
    return GestureDetector(
      onTap: onTap,
      child: AnimatedContainer(
        duration: const Duration(milliseconds: 160),
        width: 46,
        height: 46,
        decoration: BoxDecoration(
          color: filled ? DS.accent : DS.charcoal,
          shape: BoxShape.circle,
          border: Border.all(color: DS.line, width: 0.8),
        ),
        child: Icon(icon, size: 20, color: filled ? (DS.light ? Colors.white : Colors.black) : DS.fg),
      ),
    );
  }
}

/// Minimal block renderer: paragraphs, bullets, headings and code fences.
/// Text stays selectable so the user can highlight any part of an answer.
/// Conversation history with a real search over the stored messages.
class _HistorySheet extends StatefulWidget {
  final String currentId;
  final Future<void> Function(String) onPick;
  final Future<void> Function() onNew;
  final void Function() onClear;
  final Future<void> Function(String) onDelete;
  final VoidCallback onClose;
  const _HistorySheet({
    required this.currentId,
    required this.onPick,
    required this.onNew,
    required this.onClear,
    required this.onDelete,
    required this.onClose,
  });

  @override
  State<_HistorySheet> createState() => _HistorySheetState();
}

class _HistorySheetState extends State<_HistorySheet> {
  final _q = TextEditingController();
  List<dynamic> _sessions = const [];
  bool _loading = true;
  Timer? _debounce;
  String _error = '';

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _debounce?.cancel();
    _q.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    try {
      final q = _q.text.trim();
      final d = q.isEmpty
          ? await Bridge.map('chat_sessions')
          : await Bridge.map('chat_search', {'query': q});
      if (!mounted) return;
      setState(() {
        _sessions = ((d['sessions'] as List?) ?? const []).cast<dynamic>();
        _loading = false;
        _error = '';
      });
    } on BridgeError catch (e) {
      if (!mounted) return;
      setState(() {
        _loading = false;
        _error = e.message;
      });
    } catch (_) {
      if (!mounted) return;
      setState(() => _loading = false);
    }
  }

  void _search(String value) {
    _debounce?.cancel();
    _debounce = Timer(const Duration(milliseconds: 250), _load);
  }

  @override
  Widget build(BuildContext context) {
    return ConstrainedBox(
      constraints: const BoxConstraints(maxHeight: 460),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text(A.t('chat_history'), style: DS.h2),
          const SizedBox(height: 8),
          TextField(
            controller: _q,
            onChanged: _search,
            style: TextStyle(color: DS.fg, fontSize: 13.5),
            decoration: InputDecoration(
              isDense: true,
              hintText: A.t('chat_search_hint'),
              hintStyle: DS.caption,
              prefixIcon: Icon(Icons.search_rounded, size: 18, color: DS.fg3),
              filled: true,
              fillColor: DS.charcoal.withValues(alpha: 0.55),
              border: OutlineInputBorder(
                borderRadius: BorderRadius.circular(14),
                borderSide: BorderSide.none,
              ),
            ),
          ),
          const SizedBox(height: 8),
          Row(children: [
            Expanded(
              child: TextButton.icon(
                style: TextButton.styleFrom(
                  foregroundColor: DS.fg2,
                  padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 8),
                  alignment: AlignmentDirectional.centerStart,
                ),
                icon: const Icon(Icons.add_comment_outlined, size: 17),
                label: Text(A.t('chat_new'), maxLines: 1, overflow: TextOverflow.ellipsis),
                onPressed: widget.onNew,
              ),
            ),
            Expanded(
              child: TextButton.icon(
                style: TextButton.styleFrom(
                  foregroundColor: DS.fg2,
                  padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 8),
                  alignment: AlignmentDirectional.centerStart,
                ),
                icon: const Icon(Icons.delete_sweep_outlined, size: 17),
                label: Text(A.t('chat_clear'), maxLines: 1, overflow: TextOverflow.ellipsis),
                onPressed: widget.onClear,
              ),
            ),
          ]),
          if (_loading)
            const Padding(
              padding: EdgeInsets.symmetric(vertical: 18),
              child: Center(
                child: SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2)),
              ),
            )
          else if (_error.isNotEmpty)
            Padding(
              padding: const EdgeInsets.symmetric(vertical: 14),
              child: Text(_error, style: DS.caption),
            )
          else if (_sessions.isEmpty)
            Padding(
              padding: const EdgeInsets.symmetric(vertical: 16),
              child: Text(A.t('chat_empty_history'), style: DS.caption),
            )
          else
            Flexible(
              child: ListView(
                shrinkWrap: true,
                children: [
                  for (final s in _sessions)
                    Builder(builder: (_) {
                      final m = (s as Map).cast<String, dynamic>();
                      final id = (m['id'] ?? '').toString();
                      final title = (m['title'] ?? '').toString();
                      final snippet = (m['snippet'] ?? '').toString();
                      return ListTile(
                        dense: true,
                        contentPadding: EdgeInsets.zero,
                        leading: Icon(Icons.chat_bubble_outline_rounded,
                            size: 18, color: id == widget.currentId ? DS.ok : DS.fg3),
                        title: Text(
                          title.isEmpty ? A.t('chat_untitled') : title,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: TextStyle(color: DS.fg, fontSize: 13.5),
                        ),
                        subtitle: Text(
                          snippet.isNotEmpty
                              ? snippet
                              : '${m['messages'] ?? 0} ${A.t('chat_messages_unit')}',
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: DS.caption,
                        ),
                        onTap: () => widget.onPick(id),
                        onLongPress: () => widget.onDelete(id),
                      );
                    }),
                ],
              ),
            ),
        ],
      ),
    );
  }
}

class _RichBody extends StatelessWidget {
  final String text;
  const _RichBody({required this.text});

  @override
  Widget build(BuildContext context) {
    final lines = text.split('\n');
    final out = <Widget>[];
    var code = false;
    final buffer = <String>[];

    void flushCode() {
      if (buffer.isEmpty) return;
      out.add(Container(
        width: double.infinity,
        margin: const EdgeInsets.symmetric(vertical: 6),
        padding: const EdgeInsets.all(10),
        decoration: BoxDecoration(
          color: DS.bg,
          borderRadius: BorderRadius.circular(10),
          border: Border.all(color: DS.line, width: 0.6),
        ),
        child: SelectableText(
          buffer.join('\n'),
          style: TextStyle(fontFamily: 'monospace', fontSize: 12, height: 1.4, color: DS.fg),
        ),
      ));
      buffer.clear();
    }

    for (final raw in lines) {
      final line = raw.trimRight();
      if (line.trimLeft().startsWith('```')) {
        if (code) {
          flushCode();
          code = false;
        } else {
          code = true;
        }
        continue;
      }
      if (code) {
        buffer.add(raw);
        continue;
      }
      if (line.trim().isEmpty) {
        out.add(const SizedBox(height: 8));
        continue;
      }
      final t = line.trim();
      if (t.startsWith('# ')) {
        out.add(Padding(
          padding: const EdgeInsets.only(top: 4, bottom: 4),
          child: SelectableText(t.substring(2),
              style: TextStyle(color: DS.fg, fontSize: 16, fontWeight: FontWeight.w800)),
        ));
        continue;
      }
      if (t.startsWith('- ') || t.startsWith('• ') || t.startsWith('* ')) {
        out.add(Padding(
          padding: const EdgeInsets.only(top: 2, bottom: 2),
          child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text('• ', style: TextStyle(color: DS.fg2, fontSize: 14, height: 1.45)),
            Expanded(
              child: SelectableText(t.substring(2),
                  style: TextStyle(color: DS.fg, fontSize: 14, height: 1.45)),
            ),
          ]),
        ));
        continue;
      }
      out.add(SelectableText(line, style: TextStyle(color: DS.fg, fontSize: 14.2, height: 1.5)));
    }
    if (code) flushCode();
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: out);
  }
}

class _Cmd {
  final IconData icon;
  final String label;
  final String ask; // micro-command sent to the real AI
  final String method; // or a direct bridge method
  final Map<String, dynamic> args;
  final Widget? page; // or a real screen
  const _Cmd(this.icon, this.label,
      {this.ask = '', this.method = '', this.args = const {}, this.page});
}

/// The `+` bubble: every entry performs a real call. Items marked `ask` run a
/// sentence through the local engine, which resolves it to a registered tool;
/// items marked `method` call the bridge directly and print what came back.
class _PlusMenu extends StatelessWidget {
  final void Function(String) onAsk;
  final void Function(String, String, Map<String, dynamic>) onDirect;
  final VoidCallback onMemory;
  final VoidCallback onFile;
  final void Function(Widget) onPage;
  const _PlusMenu({
    required this.onAsk,
    required this.onDirect,
    required this.onMemory,
    required this.onFile,
    required this.onPage,
  });

  @override
  Widget build(BuildContext context) {
    final accounts = <_Cmd>[
      _Cmd(Icons.person_add_alt_1_rounded, A.t('cmd_add_account'), ask: A.t('cmd_add_account')),
      _Cmd(Icons.list_alt_rounded, A.t('cmd_list_accounts'), method: 'list_accounts'),
      _Cmd(Icons.check_circle_outline_rounded, A.t('cmd_active_account'), ask: A.t('cmd_active_account')),
      _Cmd(Icons.badge_outlined, A.t('cmd_account_profile'), ask: A.t('cmd_account_profile')),
      _Cmd(Icons.drive_file_rename_outline_rounded, A.t('cmd_rename'), ask: A.t('cmd_rename')),
      _Cmd(Icons.description_outlined, A.t('cmd_bio'), ask: A.t('cmd_bio')),
    ];
    final delivery = <_Cmd>[
      _Cmd(Icons.campaign_rounded, A.t('cmd_check_main'), ask: A.t('cmd_check_main')),
      _Cmd(Icons.fact_check_outlined, A.t('cmd_check_verify'), ask: A.t('cmd_check_verify')),
      _Cmd(Icons.timelapse_rounded, A.t('cmd_remaining'), method: 'delivery_stats', args: const {}),
      _Cmd(Icons.auto_awesome_rounded, A.t('cmd_refresh_stats'), method: 'delivery_refresh', args: const {}),
      _Cmd(Icons.play_circle_outline_rounded, A.t('cmd_prepare_send'), ask: A.t('cmd_prepare_send')),
      _Cmd(Icons.report_gmailerrorred_rounded, A.t('cmd_report'), ask: A.t('cmd_report')),
    ];
    final ai = <_Cmd>[
      _Cmd(Icons.memory_rounded, A.t('cmd_engine'), method: 'engine_status'),
      _Cmd(Icons.tune_rounded, A.t('cmd_model_page'), page: const AIModelPage()),
    ];
    final app = <_Cmd>[
      _Cmd(Icons.people_alt_outlined, A.t('cmd_accounts_page'), page: const AccountsPage()),
      _Cmd(Icons.contact_page_outlined, A.t('cmd_contacts_page'), page: const ContactsPage()),
      _Cmd(Icons.badge_outlined, A.t('cmd_profile_page'), page: const ShadProfilePage()),
      _Cmd(Icons.fact_check_outlined, A.t('cmd_check_page'), page: const AccountCheckPage()),
      _Cmd(Icons.text_fields_rounded, A.t('cmd_texts_page'), page: const TextManagePage()),
      _Cmd(Icons.settings_outlined, A.t('cmd_settings_page'), page: const SettingsPage()),
    ];

    Widget group(String title, List<_Cmd> items) {
      return Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(4, 10, 4, 6),
            child: Text(title.toUpperCase(), style: DS.micro),
          ),
          for (final c in items)
            InkWell(
              onTap: () {
                if (c.page != null) {
                  onPage(c.page!);
                } else if (c.method.isNotEmpty) {
                  onDirect(c.label, c.method, c.args);
                } else {
                  onAsk(c.ask);
                }
              },
              child: Padding(
                padding: const EdgeInsets.symmetric(horizontal: 4, vertical: 9),
                child: Row(children: [
                  Icon(c.icon, size: 17, color: DS.fg2),
                  const SizedBox(width: 10),
                  Expanded(
                    child: Text(c.label,
                        style: TextStyle(color: DS.fg, fontSize: 13.2), maxLines: 1,
                        overflow: TextOverflow.ellipsis),
                  ),
                ]),
              ),
            ),
        ],
      );
    }

    return GlassCard(
      padding: const EdgeInsets.all(14),
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxHeight: 470),
        child: SingleChildScrollView(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            mainAxisSize: MainAxisSize.min,
            children: [
              group(A.t('menu_accounts'), accounts),
              group(A.t('menu_delivery'), delivery),
              group(A.t('menu_ai'), ai),
              group(A.t('menu_app'), app),
              const ArtDivider(),
              InkWell(
                onTap: onFile,
                child: Padding(
                  padding: const EdgeInsets.symmetric(horizontal: 4, vertical: 10),
                  child: Row(children: [
                    Icon(Icons.attach_file_rounded, size: 17, color: DS.fg2),
                    const SizedBox(width: 10),
                    Expanded(child: Text(A.t('cmd_pick_file'), style: TextStyle(color: DS.fg, fontSize: 13.2))),
                  ]),
                ),
              ),
              InkWell(
                onTap: onMemory,
                child: Padding(
                  padding: const EdgeInsets.symmetric(horizontal: 4, vertical: 10),
                  child: Row(children: [
                    Icon(Icons.psychology_alt_outlined, size: 17, color: DS.fg2),
                    const SizedBox(width: 10),
                    Expanded(child: Text(A.t('cmd_memory'), style: TextStyle(color: DS.fg, fontSize: 13.2))),
                  ]),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

/// Memory management: what Art remembers, with the ability to delete it.
class ArtMemoryPage extends StatefulWidget {
  const ArtMemoryPage({super.key});
  @override
  State<ArtMemoryPage> createState() => _ArtMemoryPageState();
}

class _ArtMemoryPageState extends State<ArtMemoryPage> {
  Map<String, dynamic> _long = {};
  Map<String, dynamic> _short = {};
  bool _loading = true;
  String _error = '';

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final d = await ArtClient.memory();
      if (!mounted) return;
      setState(() {
        _long = ((d['long'] as Map?) ?? {}).cast<String, dynamic>();
        _short = ((d['short'] as Map?) ?? {}).cast<String, dynamic>();
        _loading = false;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _error = e.toString();
        _loading = false;
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: DS.bg,
      appBar: AppBar(
        backgroundColor: DS.bg,
        elevation: 0,
        title: Text(A.t('memory'), style: DS.h2),
        actions: [
          IconButton(
            tooltip: A.t('clear_all'),
            icon: Icon(Icons.delete_sweep_outlined, color: DS.err),
            onPressed: () async {
              await ArtClient.clearMemory();
              await _load();
            },
          ),
        ],
      ),
      body: _loading
          ? const Center(child: CircularProgressIndicator())
          : ListView(
              padding: const EdgeInsets.fromLTRB(16, 8, 16, 40),
              children: [
                if (_error.isNotEmpty)
                  GlassCard(child: Text('${A.t('error_generic')}: $_error', style: TextStyle(color: DS.err))),
                ArtSection(title: A.t('long_memory'), children: [
                  GlassCard(
                    padding: EdgeInsets.zero,
                    child: _long.isEmpty
                        ? ArtEmpty(icon: Icons.psychology_alt_outlined, text: A.t('no_memory'))
                        : Column(
                            children: [
                              for (var i = 0; i < _long.length; i++) ...[
                                ArtRow(
                                  icon: Icons.bookmark_border_rounded,
                                  title: _long.keys.elementAt(i),
                                  subtitle: _long.values.elementAt(i).toString(),
                                  trailing: IconButton(
                                    icon: Icon(Icons.close_rounded, size: 16, color: DS.fg3),
                                    onPressed: () async {
                                      await ArtClient.setMemory(_long.keys.elementAt(i), null);
                                      await _load();
                                    },
                                  ),
                                ),
                                if (i != _long.length - 1) const ArtDivider(),
                              ],
                            ],
                          ),
                  ),
                ]),
                ArtSection(title: A.t('short_memory'), children: [
                  GlassCard(
                    padding: const EdgeInsets.all(14),
                    child: _short.isEmpty
                        ? ArtEmpty(icon: Icons.timer_outlined, text: A.t('no_memory'))
                        : Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              for (final e in _short.entries)
                                Padding(
                                  padding: const EdgeInsets.symmetric(vertical: 3),
                                  child: Row(children: [
                                    SizedBox(width: 110, child: Text(e.key, style: DS.caption)),
                                    Expanded(
                                      child: Text(
                                        e.value == null || e.value.toString().isEmpty ? '—' : e.value.toString(),
                                        style: TextStyle(fontSize: 12.5, color: DS.fg),
                                        maxLines: 2,
                                        overflow: TextOverflow.ellipsis,
                                      ),
                                    ),
                                  ]),
                                ),
                              const SizedBox(height: 6),
                              Text(A.t('temp'), style: TextStyle(fontSize: 10.5, color: DS.fg3)),
                            ],
                          ),
                  ),
                ]),
                const SizedBox(height: 8),
                Text(A.t('ai_confirm_note'), style: DS.caption),
              ],
            ),
    );
  }
}
