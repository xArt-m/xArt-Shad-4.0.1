import 'dart:convert' show JsonEncoder;
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import '../core/bridge.dart';
import '../core/i18n.dart';
import '../core/state.dart';
import '../core/theme.dart';
import '../widgets/common.dart';
import 'accounts.dart';
import 'messaging.dart';
import 'reports.dart';
import 'settings.dart';

/// Art Mother chat.  Every action in the + menu is either a real bridge call or
/// a navigation to an existing real page; there are no decorative demo buttons.
class AiChatPage extends StatefulWidget {
  final double bottomInset;
  const AiChatPage({super.key, this.bottomInset = 0});
  @override
  State<AiChatPage> createState() => _AiChatPageState();
}

class _AiChatPageState extends State<AiChatPage> {
  final _input = TextEditingController();
  final _scroll = ScrollController();
  Map<String, dynamic>? _conversation;
  Map<String, dynamic> _status = {};
  String _error = '';
  bool _busy = false;
  bool _loading = true;

  String _t(String fa, String en, String ar) => L10n.lang == 'en' ? en : (L10n.lang == 'ar' ? ar : fa);

  List<Map<String, dynamic>> get _messages =>
      ((_conversation?['messages'] as List?) ?? const []).map((e) => (e as Map).cast<String, dynamic>()).toList();

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _input.dispose();
    _scroll.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    setState(() => _loading = true);
    try {
      _status = await Bridge.map('ai_status');
      final list = await Bridge.map('ai_conversations', {'account': app.active});
      final items = ((list['conversations'] as List?) ?? const []).cast<Map>().map((e) => e.cast<String, dynamic>()).toList();
      if (items.isEmpty) {
        _conversation = await Bridge.map('ai_new_conversation', {'account': app.active});
      } else {
        _conversation = await Bridge.map('ai_conversation', {
          'conversation_id': items.first['id'],
          'account': app.active,
        });
      }
      _error = '';
    } on BridgeError catch (e) {
      _error = e.message;
    } catch (e) {
      _error = e.toString();
    }
    if (mounted) setState(() => _loading = false);
  }

  Future<void> _openConversation(String id) async {
    try {
      _conversation = await Bridge.map('ai_conversation', {'conversation_id': id, 'account': app.active});
      _error = '';
    } on BridgeError catch (e) {
      _error = e.message;
    }
    if (mounted) setState(() {});
  }

  Future<void> _newConversation() async {
    try {
      _conversation = await Bridge.map('ai_new_conversation', {'account': app.active});
      _error = '';
    } on BridgeError catch (e) {
      _error = e.message;
    }
    if (mounted) setState(() {});
  }

  Future<void> _send({String command = ''}) async {
    final text = command.isEmpty ? _input.text.trim() : '';
    if (_busy || (text.isEmpty && command.isEmpty)) return;
    setState(() {
      _busy = true;
      _error = '';
    });
    if (command.isEmpty) _input.clear();
    try {
      final result = await Bridge.map(command.isEmpty ? 'ai_chat' : 'ai_command', {
        'message': text,
        'command': command,
        'conversation_id': _conversation?['id'],
        'account': app.active,
      });
      if (result['conversation'] is Map) {
        _conversation = (result['conversation'] as Map).cast<String, dynamic>();
      } else if (result['conversation_id'] != null && result['stored'] != false) {
        await _openConversation(result['conversation_id'].toString());
      } else if (result['stored'] == false) {
        if (mounted) showMsg(context, result['reply'].toString(), error: true);
      }
      if (result['error'] != null) _error = result['error'].toString();
    } on BridgeError catch (e) {
      _error = e.message;
    } catch (e) {
      _error = e.toString();
    }
    if (mounted) {
      setState(() => _busy = false);
      _scrollToEnd();
    }
  }

  void _scrollToEnd() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!_scroll.hasClients) return;
      _scroll.jumpTo(_scroll.position.maxScrollExtent);
    });
  }

  Future<void> _confirm(Map<String, dynamic> action) async {
    final id = action['id']?.toString() ?? '';
    if (id.isEmpty || _conversation?['id'] == null) return;
    final label = action['label']?.toString() ?? _t('اجرای عملیات', 'Run action', 'تشغيل العملية');
    final ok = await confirmDialog(
      context,
      _t('تأیید عملیات', 'Confirm action', 'تأكيد العملية'),
      label,
      yes: _t('تأیید و اجرا', 'Confirm & run', 'تأكيد وتنفيذ'),
      color: C.cyan,
    );
    if (!ok || !mounted) return;
    setState(() => _busy = true);
    try {
      final result = await Bridge.map('ai_confirm', {
        'conversation_id': _conversation!['id'],
        'action_id': id,
        'confirmed': true,
      });
      if (result['executed'] == true) {
        if (result['method'] == 'job_start') app.startedJob();
        if (result['method'] == 'logout') await app.refreshAccounts();
        showMsg(context, _t('عملیات با نتیجهٔ واقعی اجرا شد.', 'Action finished with a real result.', 'تم تنفيذ العملية بنتيجة حقيقية.'));
      }
      await _openConversation(_conversation!['id'].toString());
    } on BridgeError catch (e) {
      if (mounted) showMsg(context, e.message, error: true);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _pickFile({String kind = ''}) async {
    try {
      final path = await Bridge.pickFile();
      if (path == null || !mounted) return;
      final extension = path.split('.').last.toLowerCase();
      final result = await Bridge.map('file_register', {
        'path': path,
        'kind': kind.isEmpty ? extension : kind,
        'user_selected': true,
      });
      _status = await Bridge.map('ai_status');
      if (mounted) {
        setState(() {});
        showMsg(context, result['status'] == 'validated_not_loaded'
            ? _t('فایل GGUF اعتبارسنجی شد، اما موتور llama.cpp در این نسخه فعال نیست.', 'GGUF validated; llama.cpp is not available in this build.', 'تم التحقق من GGUF لكن محرك llama.cpp غير متاح في هذه النسخة.')
            : _t('فایل انتخابی با موفقیت ثبت شد.', 'Selected file registered successfully.', 'تم تسجيل الملف المحدد بنجاح.'));
      }
    } on BridgeError catch (e) {
      if (mounted) showMsg(context, e.message, error: true);
    } catch (e) {
      if (mounted) showMsg(context, e.toString(), error: true);
    }
  }

  Future<String?> _plusMenu() => showModalBottomSheet<String>(
        context: context,
        backgroundColor: const Color(0xF5101418),
        shape: const RoundedRectangleBorder(borderRadius: BorderRadius.vertical(top: Radius.circular(28))),
        builder: (ctx) => SafeArea(
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            Padding(padding: const EdgeInsets.all(18), child: Text(_t('امکانات Art Mother', 'Art Mother tools', 'أدوات Art Mother'), style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w800))),
            _menuTile(Icons.attach_file_rounded, _t('انتخاب فایل', 'Choose a file', 'اختيار ملف'), () => Navigator.pop(ctx, 'file')),
            _menuTile(Icons.memory_rounded, _t('مدل و موتور هوش مصنوعی', 'Model and engine', 'النموذج والمحرك'), () => Navigator.pop(ctx, 'model')),
            _menuTile(Icons.manage_accounts_rounded, _t('مدیریت حساب‌ها', 'Accounts', 'الحسابات'), () => Navigator.pop(ctx, 'accounts')),
            _menuTile(Icons.send_rounded, _t('عملیات ارسال', 'Sending', 'الإرسال'), () => Navigator.pop(ctx, 'send')),
            _menuTile(Icons.insights_rounded, _t('گزارش و آمار', 'Reports', 'التقارير'), () => Navigator.pop(ctx, 'reports')),
            _menuTile(Icons.psychology_rounded, _t('حافظه و زمینه', 'Memory', 'الذاكرة'), () => Navigator.pop(ctx, 'memory')),
            _menuTile(Icons.settings_rounded, _t('تنظیمات', 'Settings', 'الإعدادات'), () => Navigator.pop(ctx, 'settings')),
            const SizedBox(height: 12),
          ]),
        ),
      );

  ListTile _menuTile(IconData icon, String title, VoidCallback onTap) => ListTile(
        leading: Icon(icon, color: C.cyan),
        title: Text(title),
        onTap: onTap,
      );

  Future<void> _plus() async {
    final action = await _plusMenu();
    if (!mounted || action == null) return;
    switch (action) {
      case 'file':
        await _pickFile();
        break;
      case 'model':
        await _showModel();
        break;
      case 'accounts':
        await Navigator.of(context).push(MaterialPageRoute(builder: (_) => const AccountsPage()));
        break;
      case 'send':
        await Navigator.of(context).push(MaterialPageRoute(builder: (_) => const MessagingPage()));
        break;
      case 'reports':
        await Navigator.of(context).push(MaterialPageRoute(builder: (_) => const ReportsPage()));
        break;
      case 'memory':
        await _showMemory();
        break;
      case 'settings':
        await Navigator.of(context).push(MaterialPageRoute(builder: (_) => const SettingsPage()));
        break;
    }
    if (mounted) await _load();
  }

  Future<void> _showModel() async {
    try {
      _status = await Bridge.map('ai_status');
    } on BridgeError catch (e) {
      if (mounted) showMsg(context, e.message, error: true);
      return;
    }
    if (!mounted) return;
    await showGlassSheet(
      context,
      title: _t('مدل و موتور', 'Model & engine', 'النموذج والمحرك'),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text('${_t('موتور', 'Engine', 'المحرك')}: ${_status['engine'] ?? '—'}'),
        const SizedBox(height: 8),
        Text('${_t('مدل بارگذاری‌شده', 'Loaded model', 'النموذج المحمّل')}: ${_status['model_loaded'] == true ? '✓' : '—'}'),
        const SizedBox(height: 8),
        Text(_status['note']?.toString() ?? '', style: const TextStyle(color: C.text2, height: 1.6)),
        const SizedBox(height: 16),
        GradientButton(label: _t('انتخاب فایل GGUF', 'Choose GGUF file', 'اختيار ملف GGUF'), icon: Icons.attach_file_rounded, onPressed: () {
          Navigator.of(context).pop();
          _pickFile(kind: 'gguf');
        }),
      ]),
    );
  }

  Future<void> _showMemory() async {
    try {
      final memory = await Bridge.map('ai_memory', {'conversation_id': _conversation?['id'], 'account': app.active});
      if (!mounted) return;
      await showGlassSheet(context, title: _t('حافظه و زمینه', 'Memory & context', 'الذاكرة والسياق'), child: SelectableText(
        JsonEncoder.withIndent('  ').convert(memory),
        style: const TextStyle(fontSize: 12, height: 1.5),
      ));
    } on BridgeError catch (e) {
      if (mounted) showMsg(context, e.message, error: true);
    }
  }

  Future<void> _history() async {
    try {
      final data = await Bridge.map('ai_conversations', {'account': app.active});
      final items = ((data['conversations'] as List?) ?? const []).cast<Map>().map((e) => e.cast<String, dynamic>()).toList();
      if (!mounted) return;
      await showGlassSheet(context, title: _t('تاریخچهٔ مکالمات', 'Conversations', 'المحادثات'), child: Column(children: [
        for (final item in items)
          ListTile(
            contentPadding: EdgeInsets.zero,
            leading: const Icon(Icons.chat_bubble_outline_rounded, color: C.cyan),
            title: Text(item['title']?.toString() ?? _t('مکالمه', 'Conversation', 'محادثة')),
            subtitle: Text('${item['message_count'] ?? 0}'),
            onTap: () async {
              Navigator.of(context).pop();
              await _openConversation(item['id'].toString());
            },
          ),
        if (items.isEmpty) Text(_t('هنوز مکالمه‌ای نیست.', 'No conversations yet.', 'لا توجد محادثات بعد.')),
      ]));
    } on BridgeError catch (e) {
      if (mounted) showMsg(context, e.message, error: true);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: Stack(children: [
        const Positioned.fill(child: AuroraBackground()),
        SafeArea(
          child: Column(children: [
            _header(),
            if (_loading)
              const Expanded(child: Center(child: CircularProgressIndicator(color: C.cyan)))
            else ...[
              Expanded(child: _messages.isEmpty ? _welcome() : _messageList()),
              if (_busy) const LinearProgressIndicator(minHeight: 2, color: C.cyan, backgroundColor: Colors.white12),
              if (_error.isNotEmpty) Padding(padding: const EdgeInsets.fromLTRB(14, 4, 14, 0), child: ErrorBox(_error, onRetry: _load)),
              _inputBar(),
            ],
          ]),
        ),
      ]),
    );
  }

  Widget _header() => Container(
        padding: const EdgeInsets.fromLTRB(12, 8, 12, 10),
        decoration: const BoxDecoration(border: Border(bottom: BorderSide(color: Colors.white12))),
        child: Row(children: [
          IconButton(onPressed: () => Navigator.maybePop(context), icon: Icon(L10n.rtl ? Icons.arrow_forward_rounded : Icons.arrow_back_rounded)),
          Container(
            width: 38,
            height: 38,
            decoration: BoxDecoration(borderRadius: BorderRadius.circular(13), gradient: const LinearGradient(colors: [C.blue, C.purple])),
            child: const Icon(Icons.auto_awesome_rounded, color: Colors.white, size: 21),
          ),
          const SizedBox(width: 10),
          Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            const Text('Art Mother', style: TextStyle(fontSize: 17, fontWeight: FontWeight.w900)),
            Text(_t('دستیار محلی و ابزارهای واقعی', 'Local assistant & real tools', 'مساعد محلي وأدوات حقيقية'), style: const TextStyle(color: C.text2, fontSize: 11)),
          ])),
          IconButton(tooltip: _t('تاریخچه', 'History', 'السجل'), onPressed: _history, icon: const Icon(Icons.history_rounded, color: C.cyan)),
          IconButton(tooltip: _t('مکالمهٔ جدید', 'New chat', 'محادثة جديدة'), onPressed: _newConversation, icon: const Icon(Icons.edit_note_rounded, color: C.cyan)),
        ]),
      );

  Widget _welcome() => ListView(padding: const EdgeInsets.all(18), children: [
    Glass(
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text(_t('با Art Mother حرف بزنید', 'Talk with Art Mother', 'تحدث مع Art Mother'), style: const TextStyle(fontSize: 21, fontWeight: FontWeight.w900)),
        const SizedBox(height: 8),
        Text(_t('می‌توانید محاوره‌ای بنویسید یا یک دستور آماده را اجرا کنید. پاسخ‌ها و عملیات از دادهٔ واقعی برنامه می‌آیند.', 'Write naturally or run a ready command. Answers and actions come from real app data.', ' اكتب طبيعياً أو نفّذ أمراً جاهزاً. الإجابات والإجراءات من البيانات الحقيقية.'), style: const TextStyle(color: C.text2, height: 1.7)),
        const SizedBox(height: 14),
        _quickCommands(),
      ]),
    ),
  ]);

  Widget _quickCommands() {
    final commands = [
      ('accounts.list', _t('نمایش حساب‌ها', 'Accounts', 'الحسابات')),
      ('accounts.active', _t('حساب فعال', 'Active account', 'الحساب النشط')),
      ('accounts.second', _t('باز کردن اکانت دوم', 'Open second account', 'فتح الحساب الثاني')),
      ('texts.main', _t('متن اصلی', 'Main text', 'النص الرئيسي')),
      ('texts.verify', _t('متن تأیید', 'Verification text', 'نص التحقق')),
      ('stats.refresh', _t('به‌روزرسانی وضعیت و آمار با AI', 'Refresh status & stats with AI', 'تحديث الحالة والإحصاءات بالذكاء الاصطناعي')),
      ('stats.report', _t('ساخت گزارش دقیق', 'Detailed report', 'تقرير دقيق')),
      ('send.prepare_main', _t('آماده‌سازی متن اصلی', 'Prepare main message', 'تجهيز الرسالة الرئيسية')),
      ('send.prepare_verify', _t('آماده‌سازی متن تأیید', 'Prepare verification', 'تجهيز التحقق')),
      ('send.cancel', _t('توقف عملیات', 'Stop operation', 'إيقاف العملية')),
      ('memory.show', _t('حافظه و زمینه', 'Memory', 'الذاكرة')),
      ('model.status', _t('وضعیت مدل', 'Model status', 'حالة النموذج')),
    ];
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Text(_t('دستورهای آماده', 'Ready commands', 'أوامر جاهزة'), style: const TextStyle(fontWeight: FontWeight.w800)),
      const SizedBox(height: 10),
      Wrap(spacing: 8, runSpacing: 8, children: [
        for (final item in commands)
          ActionChip(
            label: Text(item.$2, style: const TextStyle(fontSize: 12)),
            avatar: const Icon(Icons.bolt_rounded, size: 16, color: C.cyan),
            onPressed: _busy ? null : () => _send(command: item.$1),
            backgroundColor: Colors.white.o(0.06),
            side: BorderSide(color: C.cyan.o(0.25)),
          ),
      ]),
    ]);
  }

  Widget _messageList() => ListView.builder(
        controller: _scroll,
        padding: const EdgeInsets.fromLTRB(14, 14, 14, 10),
        itemCount: _messages.length + (_conversation?['pending_action'] != null ? 1 : 0),
        itemBuilder: (context, index) {
          final pending = _conversation?['pending_action'];
          if (pending != null && index == _messages.length) return _pendingCard((pending as Map).cast<String, dynamic>());
          return _bubble(_messages[index]);
        },
      );

  Widget _bubble(Map<String, dynamic> message) {
    final mine = message['role'] == 'user';
    final tools = ((message['tools'] as List?) ?? const []).map((e) => e.toString()).toList();
    return Align(
      alignment: mine ? AlignmentDirectional.centerEnd : AlignmentDirectional.centerStart,
      child: Container(
        constraints: BoxConstraints(maxWidth: MediaQuery.of(context).size.width * 0.86),
        margin: const EdgeInsets.only(bottom: 12),
        padding: const EdgeInsets.fromLTRB(14, 11, 14, 9),
        decoration: BoxDecoration(
          color: mine ? C.blue.o(0.30) : Colors.white.o(0.065),
          borderRadius: BorderRadiusDirectional.only(
            topStart: const Radius.circular(20),
            topEnd: const Radius.circular(20),
            bottomStart: Radius.circular(mine ? 20 : 6),
            bottomEnd: Radius.circular(mine ? 6 : 20),
          ),
          border: Border.all(color: mine ? C.blue.o(0.45) : Colors.white.o(0.12)),
        ),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisSize: MainAxisSize.min, children: [
          SelectableText(message['content']?.toString() ?? '', style: const TextStyle(fontSize: 14.5, height: 1.65)),
          if (tools.isNotEmpty) ...[
            const SizedBox(height: 8),
            Wrap(spacing: 5, runSpacing: 5, children: [for (final tool in tools) Pill(tool, color: C.cyan, icon: Icons.build_rounded)]),
          ],
          const SizedBox(height: 4),
          Row(mainAxisAlignment: MainAxisAlignment.end, children: [
            IconButton(
              tooltip: _t('کپی', 'Copy', 'نسخ'),
              onPressed: () => Clipboard.setData(ClipboardData(text: message['content']?.toString() ?? '')),
              icon: const Icon(Icons.copy_rounded, size: 16, color: C.text2),
            ),
          ]),
        ]),
      ),
    );
  }

  Widget _pendingCard(Map<String, dynamic> action) => Padding(
        padding: const EdgeInsets.only(bottom: 12),
        child: Glass(
          tint: C.warn,
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Row(children: [const Icon(Icons.schedule_rounded, color: C.warn), const SizedBox(width: 8), Expanded(child: Text(_t('منتظر تأیید شما', 'Waiting for your confirmation', 'بانتظار تأكيدك'), style: const TextStyle(fontWeight: FontWeight.w800)))]),
            const SizedBox(height: 8),
            Text(action['label']?.toString() ?? '', style: const TextStyle(color: C.text2)),
            const SizedBox(height: 12),
            Row(children: [
              Expanded(child: GradientButton(label: _t('تأیید و اجرا', 'Confirm & run', 'تأكيد وتنفيذ'), icon: Icons.check_rounded, onPressed: _busy ? null : () => _confirm(action))),
              const SizedBox(width: 8),
              GlassButton(label: _t('انصراف', 'Cancel', 'إلغاء'), color: C.err, onPressed: _busy ? null : () async {
                await Bridge.call('ai_confirm', {'conversation_id': _conversation!['id'], 'action_id': action['id'], 'confirmed': false});
                await _openConversation(_conversation!['id'].toString());
              }),
            ]),
          ]),
        ),
      );

  Widget _inputBar() => Container(
        padding: EdgeInsets.fromLTRB(12, 8, 12, 10 + MediaQuery.of(context).padding.bottom + widget.bottomInset),
        decoration: const BoxDecoration(border: Border(top: BorderSide(color: Colors.white12))),
        child: Row(crossAxisAlignment: CrossAxisAlignment.end, children: [
          Pressable(
            onTap: _busy ? null : _plus,
            child: Container(
              width: 46,
              height: 46,
              decoration: BoxDecoration(shape: BoxShape.circle, color: C.cyan.o(0.14), border: Border.all(color: C.cyan.o(0.5))),
              child: const Icon(Icons.add_rounded, color: C.cyan, size: 26),
            ),
          ),
          const SizedBox(width: 8),
          Expanded(
            child: TextField(
              controller: _input,
              minLines: 1,
              maxLines: 5,
              enabled: !_busy,
              decoration: InputDecoration(
                hintText: _t('پیام خود را بنویسید…', 'Write a message…', 'اكتب رسالتك…'),
                contentPadding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
              ),
              onSubmitted: (_) => _send(),
            ),
          ),
          const SizedBox(width: 8),
          IconButton.filled(
            style: IconButton.styleFrom(backgroundColor: C.blue, minimumSize: const Size(46, 46)),
            onPressed: _busy ? null : () => _send(),
            icon: _busy ? const SizedBox(width: 20, height: 20, child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white)) : const Icon(Icons.send_rounded, color: Colors.white),
          ),
        ]),
      );
}

