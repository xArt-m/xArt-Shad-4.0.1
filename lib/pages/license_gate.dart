import 'package:flutter/material.dart';
import 'package:shared_preferences/shared_preferences.dart';
import '../core/theme.dart';

/// License & Password activation gate for xArt Shad 5.0.0.
///
/// Patterns:
///  * Weekly (7 days):    License `XART-W-XXXX-XXXX`  | Password `XW-XXXXXX`
///  * Monthly (30 days):  License `XART-M-XXXX-XXXX`  | Password `XM-XXXXXX`
///  * Lifetime:           License `XART-L-XXXX-XXXX`  | Password `XL-XXXXXX`
///
/// Note: Used keys are recorded locally in SharedPreferences so the same key
/// cannot be reused on this installation. For uninstall-proof enforcement,
/// pair with a server-side verification API.
class LicenseGate extends StatefulWidget {
  final VoidCallback onActivated;
  const LicenseGate({super.key, required this.onActivated});
  @override
  State<LicenseGate> createState() => _LicenseGateState();
}

class _LicenseGateState extends State<LicenseGate> {
  final _keyCtrl = TextEditingController();
  final _passCtrl = TextEditingController();
  String _error = '';
  bool _busy = false;

  static final _weeklyKey = RegExp(r'^XART-W-[A-Z0-9]{4}-[A-Z0-9]{4}$');
  static final _monthlyKey = RegExp(r'^XART-M-[A-Z0-9]{4}-[A-Z0-9]{4}$');
  static final _lifetimeKey = RegExp(r'^XART-L-[A-Z0-9]{4}-[A-Z0-9]{4}$');

  static final _weeklyPass = RegExp(r'^XW-[A-Z0-9]{6}$');
  static final _monthlyPass = RegExp(r'^XM-[A-Z0-9]{6}$');
  static final _lifetimePass = RegExp(r'^XL-[A-Z0-9]{6}$');

  @override
  void dispose() {
    _keyCtrl.dispose();
    _passCtrl.dispose();
    super.dispose();
  }

  Future<void> _activate() async {
    final key = _keyCtrl.text.trim().toUpperCase();
    final pass = _passCtrl.text.trim().toUpperCase();
    setState(() {
      _error = '';
      _busy = true;
    });

    String tier = '';
    int durationDays = 0;

    if (_weeklyKey.hasMatch(key) && _weeklyPass.hasMatch(pass)) {
      tier = 'weekly';
      durationDays = 7;
    } else if (_monthlyKey.hasMatch(key) && _monthlyPass.hasMatch(pass)) {
      tier = 'monthly';
      durationDays = 30;
    } else if (_lifetimeKey.hasMatch(key) && _lifetimePass.hasMatch(pass)) {
      tier = 'lifetime';
      durationDays = 0;
    } else {
      setState(() {
        _busy = false;
        _error = 'Invalid license or password format. Check your plan pattern.';
      });
      return;
    }

    try {
      final p = await SharedPreferences.getInstance();
      final used = p.getStringList('used_licenses_v5') ?? <String>[];
      if (used.contains(key)) {
        setState(() {
          _busy = false;
          _error = 'This license key has already been used on this device.';
        });
        return;
      }
      used.add(key);
      await p.setStringList('used_licenses_v5', used);
      await p.setString('active_license_tier', tier);
      await p.setString('active_license_key', key);
      final now = DateTime.now().millisecondsSinceEpoch;
      final expiry = durationDays == 0 ? 0 : now + durationDays * 86400 * 1000;
      await p.setInt('active_license_expiry', expiry);
    } catch (_) {}

    if (mounted) {
      setState(() => _busy = false);
      widget.onActivated();
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: const Color(0xFF04060C),
      body: Stack(children: [
        const Positioned.fill(child: AuroraBackground()),
        SafeArea(
          child: Center(
            child: SingleChildScrollView(
              padding: const EdgeInsets.all(24),
              child: Column(mainAxisSize: MainAxisSize.min, children: [
                Container(
                  width: 72,
                  height: 72,
                  decoration: BoxDecoration(
                    borderRadius: BorderRadius.circular(22),
                    boxShadow: [BoxShadow(color: Colors.white.o(0.18), blurRadius: 28, spreadRadius: -4)],
                  ),
                  child: ClipRRect(
                    borderRadius: BorderRadius.circular(22),
                    child: Image.asset('assets/icon/logo.png', fit: BoxFit.cover),
                  ),
                ),
                const SizedBox(height: 16),
                const Text('Activate xArt Shad', style: TextStyle(color: Colors.white, fontSize: 24, fontWeight: FontWeight.w900)),
                const SizedBox(height: 6),
                const Text(
                  'Enter your license key and password to unlock access',
                  textAlign: TextAlign.center,
                  style: TextStyle(color: C.text2, fontSize: 13),
                ),
                const SizedBox(height: 22),
                Glass(
                  radius: 24,
                  padding: const EdgeInsets.all(20),
                  child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                    TextField(
                      controller: _keyCtrl,
                      textCapitalization: TextCapitalization.characters,
                      decoration: const InputDecoration(
                        labelText: 'License Key',
                        hintText: 'XART-M-XXXX-XXXX',
                        prefixIcon: Icon(Icons.vpn_key_rounded),
                      ),
                    ),
                    const SizedBox(height: 14),
                    TextField(
                      controller: _passCtrl,
                      textCapitalization: TextCapitalization.characters,
                      obscureText: true,
                      decoration: const InputDecoration(
                        labelText: 'Password',
                        hintText: 'XM-XXXXXX',
                        prefixIcon: Icon(Icons.lock_rounded),
                      ),
                    ),
                    if (_error.isNotEmpty) ...[
                      const SizedBox(height: 12),
                      Text(_error, style: const TextStyle(color: C.err, fontSize: 12.5, fontWeight: FontWeight.w600)),
                    ],
                    const SizedBox(height: 18),
                    GradientButton(
                      label: 'Activate License',
                      icon: Icons.verified_rounded,
                      busy: _busy,
                      onPressed: _activate,
                    ),
                    const SizedBox(height: 14),
                    Wrap(spacing: 8, runSpacing: 6, alignment: WrapAlignment.center, children: [
                      _tierBadge('Weekly', 'XART-W-****'),
                      _tierBadge('Monthly', 'XART-M-****'),
                      _tierBadge('Lifetime', 'XART-L-****'),
                    ]),
                  ]),
                ),
              ]),
            ),
          ),
        ),
      ]),
    );
  }

  Widget _tierBadge(String name, String pat) => Container(
        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(12),
          color: Colors.white.o(0.06),
          border: Border.all(color: Colors.white.o(0.12)),
        ),
        child: Text('$name: $pat', style: const TextStyle(color: C.text2, fontSize: 10.5, fontWeight: FontWeight.w600)),
      );
}
