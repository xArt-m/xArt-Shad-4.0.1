import 'package:flutter/material.dart';
import 'package:shared_preferences/shared_preferences.dart';
import '../widgets/common.dart';
import '../core/theme.dart';

/// Terms & Rules acceptance screen shown after the 5-slide onboarding.
class TermsPage extends StatefulWidget {
  final VoidCallback onAccepted;
  const TermsPage({super.key, required this.onAccepted});
  @override
  State<TermsPage> createState() => _TermsPageState();
}

/// The rules are shown on the gate and again in Settings → About, from this one
/// list, so the text the user accepted cannot drift from the text they can reread.
const List<(IconData, String, String)> kTermsRules = [
  (Icons.shield_outlined, 'Local Session Security', 'Your Shad sessions are encrypted locally on this device and are never shared with third-party servers.'),
  (Icons.chat_bubble_outline_rounded, 'Responsible Messaging', 'Avoid spam, unsolicited flooding, or abusive content. Respect platform rate limits to protect your accounts.'),
  (Icons.speed_rounded, 'Safe Sending Speeds', 'Use balanced delays between messages. Fast sending increases the risk of temporary account restrictions.'),
  (Icons.verified_user_outlined, 'Account Ownership', 'Only connect and manage Shad accounts that you own or have explicit permission to operate.'),
];

class _TermsPageState extends State<TermsPage> {
  bool _accepted = false;

  static const _rules = kTermsRules;


  Future<void> _continue() async {
    if (!_accepted) return;
    try {
      final p = await SharedPreferences.getInstance();
      await p.setBool('terms_accepted_v5', true);
    } catch (_) {}
    widget.onAccepted();
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: Colors.black,
      body: SafeArea(
        child: Column(children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(22, 18, 22, 8),
            child: Row(children: [
              ClipRRect(
                borderRadius: BorderRadius.circular(12),
                child: Image.asset('assets/icon/logo.png', width: 36, height: 36, fit: BoxFit.cover),
              ),
              const SizedBox(width: 12),
              const Expanded(
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text('Terms & Guidelines', style: TextStyle(color: Colors.white, fontSize: 20, fontWeight: FontWeight.w800)),
                  Text('Please review before entering xArt Shad', style: TextStyle(color: C.text2, fontSize: 12)),
                ]),
              ),
            ]),
          ),
          Expanded(
            child: ListView(
              padding: const EdgeInsets.fromLTRB(20, 12, 20, 16),
              children: [
                for (var i = 0; i < _rules.length; i++)
                  FadeSlideIn(
                    delay: Duration(milliseconds: 90 * i),
                    child: Container(
                      margin: const EdgeInsets.only(bottom: 12),
                      padding: const EdgeInsets.all(16),
                      decoration: BoxDecoration(
                        color: const Color(0xFF111114),
                        borderRadius: BorderRadius.circular(18),
                        border: Border.all(color: Colors.white.o(0.08)),
                      ),
                      child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                        Container(
                          width: 36,
                          height: 36,
                          decoration: BoxDecoration(color: Colors.white.o(0.08), borderRadius: BorderRadius.circular(11)),
                          child: Icon(_rules[i].$1, color: Colors.white, size: 19),
                        ),
                        const SizedBox(width: 12),
                        Expanded(
                          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                            Text(_rules[i].$2, style: const TextStyle(color: Colors.white, fontSize: 14, fontWeight: FontWeight.w700)),
                            const SizedBox(height: 4),
                            Text(_rules[i].$3, style: const TextStyle(color: Color(0xFF9CA3AF), fontSize: 12.5, height: 1.45)),
                          ]),
                        ),
                      ]),
                    ),
                  ),
                const SizedBox(height: 6),
                Pressable(
                  onTap: openSupport,
                  child: Container(
                    padding: const EdgeInsets.all(14),
                    decoration: BoxDecoration(
                      color: const Color(0xFF0E1729),
                      borderRadius: BorderRadius.circular(16),
                      border: Border.all(color: C.blue.o(0.35)),
                    ),
                    child: const Row(children: [
                      Icon(Icons.send_rounded, color: C.cyan, size: 22),
                      SizedBox(width: 10),
                      Expanded(
                        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                          Text('Telegram Support', style: TextStyle(color: Colors.white, fontSize: 13.5, fontWeight: FontWeight.w700)),
                          Text('@idofss', style: TextStyle(color: C.cyan, fontSize: 12)),
                        ]),
                      ),
                      Icon(Icons.open_in_new_rounded, color: C.text2, size: 18),
                    ]),
                  ),
                ),
              ],
            ),
          ),
          Container(
            padding: const EdgeInsets.fromLTRB(20, 12, 20, 20),
            decoration: BoxDecoration(
              color: const Color(0xFF09090B),
              border: Border(top: BorderSide(color: Colors.white.o(0.08))),
            ),
            child: Column(children: [
              GestureDetector(
                onTap: () => setState(() => _accepted = !_accepted),
                child: Row(children: [
                  Checkbox(
                    value: _accepted,
                    activeColor: Colors.white,
                    checkColor: Colors.black,
                    side: BorderSide(color: Colors.white.o(0.45)),
                    onChanged: (v) => setState(() => _accepted = v == true),
                  ),
                  const Expanded(
                    child: Text(
                      'I have read and agree to the rules and guidelines.',
                      style: TextStyle(color: Colors.white, fontSize: 12.5, fontWeight: FontWeight.w600),
                    ),
                  ),
                ]),
              ),
              const SizedBox(height: 10),
              Pressable(
                onTap: _accepted ? _continue : null,
                child: AnimatedOpacity(
                  duration: const Duration(milliseconds: 220),
                  opacity: _accepted ? 1.0 : 0.35,
                  child: Container(
                    height: 50,
                    decoration: BoxDecoration(color: Colors.white, borderRadius: BorderRadius.circular(14)),
                    child: const Center(
                      child: Text('Accept & Continue', style: TextStyle(color: Colors.black, fontSize: 14.5, fontWeight: FontWeight.w800)),
                    ),
                  ),
                ),
              ),
            ]),
          ),
        ]),
      ),
    );
  }
}
