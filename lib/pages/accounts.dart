import 'dart:async';
import 'package:flutter/material.dart';
import '../core/bridge.dart';
import '../core/i18n.dart';
import '../core/state.dart';
import '../core/theme.dart';
import '../design_system/ds.dart';
import '../design_system/motion.dart';
import '../widgets/common.dart';

class AccountsPage extends StatefulWidget {
  const AccountsPage({super.key});
  @override
  State<AccountsPage> createState() => _AccountsPageState();
}

class _AccountsPageState extends State<AccountsPage> {
  final Set<String> _busy = {};
  /// Real verification profiles, keyed by account id (stage E, §3).
  Map<String, Map<String, dynamic>> _profiles = {};

  @override
  void initState() {
    super.initState();
    _loadProfiles();
  }

  Future<void> _loadProfiles() async {
    try {
      final d = await Bridge.map('accounts_profiles');
      final raw = (d['profiles'] as Map?)?.cast<String, dynamic>() ?? {};
      if (!mounted) return;
      setState(() {
        _profiles = raw.map((k, v) => MapEntry(k, (v as Map).cast<String, dynamic>()));
      });
    } catch (_) {}
  }

  /// Verification runs on its own after every login and can be re-run by hand.
  Future<void> _verify(String acc) async {
    await _run(acc, () async {
      final p = await Bridge.map('account_verify', {'account': acc});
      if (!mounted) return;
      setState(() => _profiles = {..._profiles, acc: p});
      final unknown = (p['unknown_fields'] as List?)?.length ?? 0;
      showMsg(context, 'verify_done'.trf([p['verification'] ?? '', '$unknown']),
          error: p['verification'] != 'complete');
    });
  }

  Future<void> _verifyAll() async {
    try {
      final d = await Bridge.map('accounts_verify');
      final list = (d['accounts'] as List?) ?? [];
      if (!mounted) return;
      setState(() {
        _profiles = {
          for (final p in list) (p as Map)['account'] as String: p.cast<String, dynamic>()
        };
      });
    } catch (_) {}
  }

  Future<void> _run(String acc, Future<void> Function() f) async {
    setState(() => _busy.add(acc));
    try {
      await f();
    } on BridgeError catch (e) {
      if (mounted) showMsg(context, e.message, error: true);
    } finally {
      if (mounted) setState(() => _busy.remove(acc));
    }
  }

  Future<void> _addAccount() async {
    final ok = await Navigator.of(context).push<bool>(
        ArtMotion.pageRoute(const LoginPage(), name: 'login'));
    if (ok == true && mounted) {
      showMsg(context, 'login_ok'.tr);
      // §3: the account must be checked right after it enters, not later.
      await app.refreshAccounts();
      await _verifyAll();
    }
  }

  void _info(Map<String, dynamic> a) {
    final acc = a['account'] as String;
    showGlassSheet(
      context,
      title: '${'info'.tr} • $acc',
      child: FutureBuilder<Map<String, dynamic>>(
        future: () async {
          final p = await Bridge.map('get_profile', {'account': acc});
          List sessions = [];
          try {
            sessions = (await Bridge.map('get_sessions', {'account': acc}))['sessions'] as List? ?? [];
          } catch (_) {}
          return {'p': p, 's': sessions};
        }(),
        builder: (context, snap) {
          if (snap.connectionState != ConnectionState.done) {
            return const Padding(padding: EdgeInsets.all(30), child: Center(child: CircularProgressIndicator(color: C.cyan)));
          }
          if (snap.hasError) return ErrorBox(snap.error.toString());
          final p = (snap.data!['p'] as Map).cast<String, dynamic>();
          final s = snap.data!['s'] as List;
          Widget row(String k, String v) => Padding(
                padding: const EdgeInsets.symmetric(vertical: 6),
                child: Row(children: [
                  SizedBox(width: 110, child: Text(k, style: const TextStyle(color: C.text2))),
                  Expanded(child: Directionality(textDirection: TextDirection.ltr, child: Text(v.isEmpty ? '—' : v, textAlign: TextAlign.start))),
                ]),
              );
          return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            row('Name', '${p['first_name'] ?? ''} ${p['last_name'] ?? ''}'.trim()),
            row('Username', (p['username'] ?? '').toString()),
            row('Phone', (p['phone'] ?? '').toString()),
            row('GUID', (p['guid'] ?? '').toString()),
            SectionTitle('sessions'.tr),
            if (s.isEmpty) Text('—', style: const TextStyle(color: C.text2)),
            for (final x in s.take(12))
              Padding(
                padding: const EdgeInsets.only(bottom: 8),
                child: GlassLite(
                  child: Directionality(
                    textDirection: TextDirection.ltr,
                    child: Text(_sessionLine(x), style: const TextStyle(fontSize: 12.5, color: C.text2)),
                  ),
                ),
              ),
          ]);
        },
      ),
    );
  }

  String _sessionLine(dynamic x) {
    if (x is Map) {
      final parts = <String>[];
      for (final k in ['device_model', 'app_version', 'platform', 'ip', 'location', 'last_active', 'time']) {
        final v = x[k];
        if (v != null && v.toString().isNotEmpty) parts.add(v.toString());
      }
      return parts.isEmpty ? x.toString() : parts.join(' • ');
    }
    return x.toString();
  }

  Future<void> _logout(Map<String, dynamic> a) async {
    final acc = a['account'] as String;
    var remote = false;
    final ok = await showArtBubble<bool>(
      context: context,
      tag: 'logout:$acc',
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setS) => Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text('logout_title'.tr, style: DS.h2),
            const SizedBox(height: 8),
            Text('logout_body'.trf([acc]), style: TextStyle(color: DS.fg2, height: 1.5)),
            const SizedBox(height: 4),
            CheckboxListTile(
              contentPadding: EdgeInsets.zero,
              value: remote,
              onChanged: (v) => setS(() => remote = v ?? false),
              title: Text('logout_remote'.tr, style: const TextStyle(fontSize: 13)),
              controlAffinity: ListTileControlAffinity.leading,
            ),
            const SizedBox(height: 8),
            Row(children: [
              Expanded(child: ArtButton(label: 'cancel'.tr, ghost: true,
                  onTap: () => Navigator.pop(ctx, false))),
              const SizedBox(width: 10),
              Expanded(child: ArtButton(label: 'logout'.tr, danger: true,
                  onTap: () => Navigator.pop(ctx, true))),
            ]),
          ],
        ),
      ),
    );
    if (ok != true) return;
    await _run(acc, () async {
      await Bridge.call('logout', {'account': acc, 'terminate_remote': remote});
      if (app.active == acc) {
        app.active = '';
        app.contacts = [];
      }
      await app.refreshAccounts();
      if (app.active.isNotEmpty) await app.loadContacts();
      if (mounted) showMsg(context, 'logged_out'.tr);
    });
  }

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: app,
      builder: (context, _) => PageScaffold(
        title: 'nav_accounts'.tr,
        subtitle: 'connected_accounts'.tr + ': ${app.accounts.length}',
        onRefresh: app.refreshAccounts,
        action: IconButton.filled(
          style: IconButton.styleFrom(backgroundColor: C.blue),
          onPressed: _addAccount,
          icon: const Icon(Icons.add_rounded),
          tooltip: 'add_account'.tr,
        ),
        children: [
          if (app.accounts.isEmpty)
            Glass(
              child: Column(children: [
                const SizedBox(height: 8),
                const Icon(Icons.person_add_alt_1_rounded, size: 44, color: C.cyan),
                const SizedBox(height: 12),
                Text('no_accounts_yet'.tr, textAlign: TextAlign.center, style: const TextStyle(color: C.text2, height: 1.5)),
                const SizedBox(height: 16),
                GradientButton(label: 'add_account'.tr, icon: Icons.add_rounded, onPressed: _addAccount),
              ]),
            ),
          for (final a in app.accounts) ...[_card(a), const SizedBox(height: 12)],
        ],
      ),
    );
  }

  Widget _card(Map<String, dynamic> a) {
    final acc = a['account'] as String;
    final isActive = app.active == acc;
    final busy = _busy.contains(acc);
    final name = (a['name'] ?? '').toString();
    return Glass(
      tint: isActive ? C.blue : null,
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(children: [
          Avatar(name: name.isEmpty ? acc : name, size: 46),
          const SizedBox(width: 12),
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(name.isEmpty ? acc : name, style: const TextStyle(fontSize: 16.5, fontWeight: FontWeight.w800), maxLines: 1, overflow: TextOverflow.ellipsis),
              Directionality(
                textDirection: TextDirection.ltr,
                child: Text('$acc${(a['username'] ?? '').toString().isEmpty ? '' : '  •  @${a['username']}'}${(a['phone_mask'] ?? '').toString().isEmpty ? '' : '  •  ${a['phone_mask']}'}',
                    style: const TextStyle(color: C.text2, fontSize: 12.5)),
              ),
            ]),
          ),
          if (busy) const SizedBox(width: 20, height: 20, child: CircularProgressIndicator(strokeWidth: 2.2, color: C.cyan)),
        ]),
        const SizedBox(height: 10),
        Wrap(spacing: 8, runSpacing: 6, children: [
          if (isActive) Pill('active'.tr, color: C.cyan, icon: Icons.star_rounded),
          a['connected'] == true ? Pill('connected'.tr, color: C.ok, icon: Icons.circle) : Pill('saved'.tr, color: C.warn, icon: Icons.lock_outline_rounded),
          Pill('${'contacts'.tr}: ${a['contacts'] ?? 0}', color: C.purple),
          _verifyPill(acc),
        ]),
        const SizedBox(height: 12),
        Wrap(spacing: 8, runSpacing: 8, children: [
          if (!isActive) GlassButton(label: 'make_active'.tr, icon: Icons.swap_horiz_rounded, onPressed: busy ? null : () => _run(acc, () => app.setActive(acc))),
          GlassButton(
            label: 'reconnect'.tr,
            icon: Icons.link_rounded,
            color: C.blue,
            onPressed: busy
                ? null
                : () => _run(acc, () async {
                      await Bridge.call('restore_session', {'account': acc});
                      await app.refreshAccounts();
                      if (mounted) showMsg(context, 'connected'.tr);
                    }),
          ),
          GlassButton(
            label: 'verify'.tr,
            icon: Icons.fact_check_outlined,
            color: C.cyan,
            onPressed: busy ? null : () => _verify(acc),
          ),
          GlassButton(label: 'info'.tr, icon: Icons.info_outline_rounded, color: C.purple, onPressed: busy ? null : () => _info(a)),
          GlassButton(
            label: 'test_saved'.tr,
            icon: Icons.send_rounded,
            color: C.ok,
            onPressed: busy
                ? null
                : () => _run(acc, () async {
                      await Bridge.call('send_test', {'account': acc});
                      if (mounted) showMsg(context, 'test_sent'.tr);
                    }),
          ),
          GlassButton(label: 'logout'.tr, icon: Icons.logout_rounded, color: C.err, onPressed: busy ? null : () => _logout(a)),
        ]),
      ]),
    );
  }
}

/// The verification state of one account, taken from its real profile.
/// No profile means "not verified" — never an optimistic "ready".
extension _VerifyPill on _AccountsPageState {
  Widget _verifyPill(String acc) {
    final p = _profiles[acc];
    if (p == null) {
      return Pill('verify_none'.tr, color: C.text2, icon: Icons.help_outline_rounded);
    }
    final level = '${p['verification'] ?? ''}';
    if (level == 'complete') {
      return Pill('verify_complete'.tr, color: C.ok, icon: Icons.verified_rounded);
    }
    final unknown = (p['unknown_fields'] as List?)?.length ?? 0;
    return Pill('${'verify_partial'.tr} · $unknown', color: C.warn,
        icon: Icons.fact_check_outlined);
  }
}

// ======================================================================= login
class LoginPage extends StatefulWidget {
  /// `initialPhone` lets Art pre-fill the number it understood, so the user
  /// still types the real code themselves (no credential ever passes through Art).
  final String initialPhone;
  const LoginPage({super.key, this.initialPhone = ''});
  @override
  State<LoginPage> createState() => _LoginPageState();
}

enum _Step { form, wait, code, pass, input, error }

class _LoginPageState extends State<LoginPage> {
  final _name = TextEditingController();
  final _phone = TextEditingController();

  final _code = TextEditingController();
  final _pass = TextEditingController();
  final _formKey = GlobalKey<FormState>();
  _Step step = _Step.form;
  String error = '';
  List<String> info = [];
  Timer? _poll;
  Timer? _tick;
  DateTime? _codeAt;
  int left = 0;
  bool _submitting = false;
  String _acc = '';
  String _otherPrompt = '';
  final _other = TextEditingController();

  @override
  void initState() {
    super.initState();
    if (widget.initialPhone.isNotEmpty) _phone.text = widget.initialPhone;
    var i = 1;
    while (app.accounts.any((a) => a['account'] == 'acc$i')) {
      i++;
    }
    _name.text = 'acc$i';
  }

  @override
  void dispose() {
    _poll?.cancel();
    _tick?.cancel();
    if (step == _Step.wait || step == _Step.code || step == _Step.pass || step == _Step.input) {
      Bridge.call('login_cancel', {'account': _acc}).catchError((_) {});
    }
    _name.dispose();
    _phone.dispose();
    _code.dispose();
    _pass.dispose();
    _other.dispose();
    super.dispose();
  }

  String _digits(String s) {
    const fa = '۰۱۲۳۴۵۶۷۸۹';
    const ar = '٠١٢٣٤٥٦٧٨٩';
    final b = StringBuffer();
    for (final r in s.runes) {
      final ch = String.fromCharCode(r);
      final i1 = fa.indexOf(ch);
      final i2 = ar.indexOf(ch);
      if (i1 >= 0) {
        b.write(i1);
      } else if (i2 >= 0) {
        b.write(i2);
      } else if (RegExp(r'[0-9+]').hasMatch(ch)) {
        b.write(ch);
      }
    }
    return b.toString();
  }

  String? _validPhone(String? v) {
    final d = _digits(v ?? '').replaceAll('+', '');
    if (d.length < 10 || d.length > 15) return 'invalid_phone'.tr;
    return null;
  }

  Future<void> _begin({bool skipConfirm = false}) async {
    if (!_formKey.currentState!.validate()) return;
    final phone = _digits(_phone.text);
    _acc = _name.text.trim();
    if (!skipConfirm) {
      final ok = await confirmDialog(context, 'confirm_phone_title'.tr, 'confirm_phone_body'.trf([phone]));
      if (!ok) return;
    }
    setState(() {
      step = _Step.wait;
      error = '';
      info = [];
      _codeAt = null;
      _code.clear();
      _pass.clear();
      _other.clear();
    });
    try {
      await Bridge.call('login_begin', {'account': _acc, 'phone': phone});
    } on BridgeError catch (e) {
      setState(() {
        step = _Step.error;
        error = e.message;
      });
      return;
    }
    _poll?.cancel();
    _poll = Timer.periodic(const Duration(milliseconds: 700), (_) => _check());
    _tick?.cancel();
    _tick = Timer.periodic(const Duration(seconds: 1), (_) {
      if (_codeAt != null && mounted) {
        final l = 60 - DateTime.now().difference(_codeAt!).inSeconds;
        setState(() => left = l < 0 ? 0 : l);
      }
    });
  }

  Future<void> _check() async {
    if (_submitting) return;
    try {
      final s = await Bridge.map('login_state', {'account': _acc});
      if (!mounted) return;
      final st = (s['status'] ?? 'idle').toString();
      final inf = ((s['info'] ?? []) as List).map((e) => e.toString()).toList();
      setState(() {
        info = inf;
        if (st == 'need_code') {
          _codeAt ??= DateTime.now();
          step = _Step.code;
        } else if (st == 'need_password') {
          step = _Step.pass;
        } else if (st == 'need_input') {
          step = _Step.input;
          _otherPrompt = (s['prompt'] ?? '').toString();
        } else if (st == 'error') {
          step = _Step.error;
          error = (s['error'] ?? '').toString();
        } else if (st == 'starting' || st == 'working') {
          step = _Step.wait;
        }
      });
      if (st == 'error') _poll?.cancel();
      if (st == 'done') {
        _poll?.cancel();
        _tick?.cancel();
        step = _Step.form; // prevents cancel in dispose
        await app.refreshAccounts();
        await app.setActive(_acc);
        if (mounted) Navigator.of(context).pop(true);
      }
    } on BridgeError catch (e) {
      if (mounted) {
        setState(() {
          step = _Step.error;
          error = e.message;
        });
      }
      _poll?.cancel();
    }
  }

  Future<void> _submit(String value) async {
    if (value.trim().isEmpty) return;
    _submitting = true;
    setState(() => step = _Step.wait);
    try {
      await Bridge.call('login_submit', {'account': _acc, 'value': value.trim()});
    } on BridgeError catch (e) {
      setState(() {
        step = _Step.error;
        error = e.message;
      });
    } finally {
      _submitting = false;
    }
  }

  Future<void> _resend() async {
    await _begin(skipConfirm: true);
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: Stack(children: [
        const Positioned.fill(child: AuroraBackground()),
        SafeArea(
          child: ListView(padding: const EdgeInsets.all(20), children: [
            Row(children: [
              IconButton(onPressed: () => Navigator.of(context).pop(false), icon: const Icon(Icons.close_rounded)),
              Expanded(child: Text('add_account'.tr, style: const TextStyle(fontSize: 22, fontWeight: FontWeight.w900))),
            ]),
            const SizedBox(height: 10),
            Center(child: ClipRRect(borderRadius: BorderRadius.circular(26), child: Image.asset('assets/icon/logo.png', width: 92, height: 92))),
            const SizedBox(height: 22),
            Glass(
              child: AnimatedSize(
                duration: const Duration(milliseconds: 380),
                curve: Curves.easeOutCubic,
                alignment: Alignment.topCenter,
                child: AnimatedSwitcher(
                  duration: const Duration(milliseconds: 380),
                  switchInCurve: Curves.easeOutCubic,
                  transitionBuilder: (w, anim) => FadeTransition(opacity: anim, child: SlideTransition(position: Tween<Offset>(begin: const Offset(0.08, 0), end: Offset.zero).animate(anim), child: w)),
                  child: KeyedSubtree(key: ValueKey(step), child: _body()),
                ),
              ),
            ),
            if (info.isNotEmpty) ...[
              const SizedBox(height: 14),
              GlassLite(
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text('library_info'.tr, style: const TextStyle(color: C.cyan, fontWeight: FontWeight.w700, fontSize: 12.5)),
                  const SizedBox(height: 6),
                  for (final l in info) Padding(padding: const EdgeInsets.only(bottom: 3), child: Text(l, style: const TextStyle(color: C.text2, fontSize: 12.5))),
                ]),
              ),
            ],
          ]),
        ),
      ]),
    );
  }

  Widget _body() {
    switch (step) {
      case _Step.form:
        return Form(
          key: _formKey,
          child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            TextFormField(
              controller: _name,
              textDirection: TextDirection.ltr,
              decoration: InputDecoration(labelText: 'acc_name'.tr, prefixIcon: const Icon(Icons.badge_outlined)),
              validator: (v) => RegExp(r'^[A-Za-z0-9_\-]{1,32}$').hasMatch((v ?? '').trim()) ? null : 'invalid_name'.tr,
            ),
            const SizedBox(height: 14),
            TextFormField(
              controller: _phone,
              keyboardType: TextInputType.phone,
              textDirection: TextDirection.ltr,
              decoration: InputDecoration(labelText: 'acc_phone'.tr, hintText: 'acc_phone_hint'.tr, prefixIcon: const Icon(Icons.phone_iphone_rounded)),
              validator: _validPhone,
            ),
            const SizedBox(height: 18),
            GradientButton(label: 'continue'.tr, icon: Icons.arrow_forward_rounded, onPressed: _begin),
          ]),
        );
      case _Step.wait:
        return Padding(
          padding: const EdgeInsets.symmetric(vertical: 26),
          child: Column(children: [
            const CircularProgressIndicator(color: C.cyan),
            const SizedBox(height: 18),
            Text('login_wait'.tr, style: const TextStyle(color: C.text2)),
          ]),
        );
      case _Step.code:
        return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Text('code_label'.tr, style: const TextStyle(fontSize: 17, fontWeight: FontWeight.w800)),
          const SizedBox(height: 6),
          Text('code_help'.tr, style: const TextStyle(color: C.text2, fontSize: 13, height: 1.5)),
          const SizedBox(height: 14),
          TextField(
            controller: _code,
            keyboardType: TextInputType.number,
            textAlign: TextAlign.center,
            textDirection: TextDirection.ltr,
            style: const TextStyle(fontSize: 24, letterSpacing: 6, fontWeight: FontWeight.w800),
            decoration: InputDecoration(hintText: '• • • • •', prefixIcon: const Icon(Icons.password_rounded)),
            onSubmitted: _submit,
          ),
          const SizedBox(height: 14),
          GradientButton(label: 'submit_code'.tr, icon: Icons.check_rounded, onPressed: () => _submit(_code.text)),
          const SizedBox(height: 10),
          Center(
            child: TextButton.icon(
              onPressed: left == 0 ? _resend : null,
              icon: const Icon(Icons.refresh_rounded, size: 18),
              label: Text(left == 0 ? 'resend'.tr : 'resend_in'.trf([left])),
            ),
          ),
          Text('resend_note'.tr, textAlign: TextAlign.center, style: const TextStyle(color: C.text2, fontSize: 11.5)),
        ]);
      case _Step.pass:
        return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Text('pass_label'.tr, style: const TextStyle(fontSize: 17, fontWeight: FontWeight.w800)),
          const SizedBox(height: 6),
          Text('pass_help'.tr, style: const TextStyle(color: C.text2, fontSize: 13)),
          const SizedBox(height: 14),
          TextField(
            controller: _pass,
            obscureText: true,
            enableSuggestions: false,
            autocorrect: false,
            textDirection: TextDirection.ltr,
            decoration: InputDecoration(labelText: 'pass_label'.tr, prefixIcon: const Icon(Icons.lock_outline_rounded)),
            onSubmitted: _submit,
          ),
          const SizedBox(height: 14),
          GradientButton(label: 'submit_pass'.tr, icon: Icons.check_rounded, onPressed: () => _submit(_pass.text)),
        ]);
      case _Step.input:
        return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Text(_otherPrompt.isEmpty ? 'code_label'.tr : _otherPrompt, style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w800)),
          const SizedBox(height: 14),
          TextField(
            controller: _other,
            enableSuggestions: false,
            autocorrect: false,
            textDirection: TextDirection.ltr,
            decoration: const InputDecoration(prefixIcon: Icon(Icons.keyboard_alt_outlined)),
            onSubmitted: _submit,
          ),
          const SizedBox(height: 14),
          GradientButton(label: 'continue'.tr, icon: Icons.check_rounded, onPressed: () => _submit(_other.text)),
        ]);
      case _Step.error:
        return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Row(children: [
            const Icon(Icons.error_outline_rounded, color: C.err, size: 26),
            const SizedBox(width: 10),
            Text('login_fail'.tr, style: const TextStyle(fontSize: 17, fontWeight: FontWeight.w800)),
          ]),
          const SizedBox(height: 10),
          Text(error, style: const TextStyle(color: C.text2, height: 1.5)),
          const SizedBox(height: 16),
          GradientButton(label: 'try_again'.tr, icon: Icons.refresh_rounded, onPressed: () => setState(() => step = _Step.form)),
          const SizedBox(height: 10),
          Text('support_hint'.tr, textAlign: TextAlign.center, style: const TextStyle(color: C.text2, fontSize: 12)),
          const SizedBox(height: 6),
          const Center(child: SupportButton()),
        ]);
    }
  }
}
