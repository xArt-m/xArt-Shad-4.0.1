import 'dart:convert';
import 'dart:ui';
import 'package:flutter/material.dart';
import '../core/bridge.dart';
import '../core/i18n.dart';
import '../core/theme.dart';

void showMsg(BuildContext context, String text, {bool error = false}) {
  ScaffoldMessenger.of(context)
    ..hideCurrentSnackBar()
    ..showSnackBar(SnackBar(
      content: Row(children: [
        Icon(error ? Icons.error_outline : Icons.check_circle_outline, color: error ? C.err : C.ok, size: 20),
        const SizedBox(width: 10),
        Expanded(child: Text(text)),
      ]),
      duration: Duration(seconds: error ? 6 : 3),
    ));
}

Future<bool> confirmDialog(BuildContext context, String title, String body,
    {String yes = '', String no = '', Color? color, Widget? extra}) async {
  final r = await showDialog<bool>(
    context: context,
    builder: (ctx) => Directionality(
      textDirection: L10n.rtl ? TextDirection.rtl : TextDirection.ltr,
      child: AlertDialog(
        backgroundColor: const Color(0xF0141D2F),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(24), side: BorderSide(color: Colors.white.o(0.18))),
        title: Text(title, style: const TextStyle(fontWeight: FontWeight.w800)),
        content: SingleChildScrollView(
          child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(body, style: const TextStyle(color: C.text2, height: 1.5)),
            if (extra != null) ...[const SizedBox(height: 12), extra],
          ]),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: Text(no.isEmpty ? 'cancel'.tr : no)),
          TextButton(
              onPressed: () => Navigator.pop(ctx, true),
              child: Text(yes.isEmpty ? 'yes'.tr : yes, style: TextStyle(color: color ?? C.cyan, fontWeight: FontWeight.w800))),
        ],
      ),
    ),
  );
  return r == true;
}

Future<void> showGlassSheet(BuildContext context, {required String title, required Widget child}) {
  return showModalBottomSheet<void>(
    context: context,
    isScrollControlled: true,
    backgroundColor: Colors.transparent,
    builder: (ctx) => Directionality(
      textDirection: L10n.rtl ? TextDirection.rtl : TextDirection.ltr,
      child: ClipRRect(
        borderRadius: const BorderRadius.vertical(top: Radius.circular(28)),
        child: BackdropFilter(
          filter: ImageFilter.blur(sigmaX: 30, sigmaY: 30),
          child: Container(
            constraints: BoxConstraints(maxHeight: MediaQuery.of(ctx).size.height * 0.88),
            padding: EdgeInsets.fromLTRB(20, 14, 20, 20 + MediaQuery.of(ctx).viewInsets.bottom),
            decoration: BoxDecoration(
              color: const Color(0xCC0E1626),
              border: Border(top: BorderSide(color: Colors.white.o(0.25))),
            ),
            child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
              Center(child: Container(width: 44, height: 4, decoration: BoxDecoration(color: Colors.white.o(0.3), borderRadius: BorderRadius.circular(4)))),
              const SizedBox(height: 14),
              Text(title, style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w800)),
              const SizedBox(height: 12),
              Flexible(child: SingleChildScrollView(child: child)),
            ]),
          ),
        ),
      ),
    ),
  );
}

class Avatar extends StatelessWidget {
  final String name;
  final String data;
  final double size;
  const Avatar({super.key, required this.name, this.data = '', this.size = 44});

  @override
  Widget build(BuildContext context) {
    final initials = name.trim().isEmpty ? '?' : String.fromCharCode(name.trim().runes.first);
    final fallback = Container(
      width: size,
      height: size,
      alignment: Alignment.center,
      decoration: BoxDecoration(shape: BoxShape.circle, gradient: const LinearGradient(colors: [C.blue, C.purple])),
      child: Text(initials, style: TextStyle(fontSize: size * 0.42, fontWeight: FontWeight.w800, color: Colors.white)),
    );
    if (data.isEmpty) return fallback;
    try {
      var b = data;
      final i = b.indexOf('base64,');
      if (i >= 0) b = b.substring(i + 7);
      final bytes = base64Decode(b);
      return ClipOval(
        child: Image.memory(bytes, width: size, height: size, fit: BoxFit.cover, gaplessPlayback: true, errorBuilder: (_, __, ___) => fallback),
      );
    } catch (_) {
      return fallback;
    }
  }
}

class StatTile extends StatelessWidget {
  final IconData icon;
  final String label;
  final String value;
  final Color color;
  const StatTile({super.key, required this.icon, required this.label, required this.value, this.color = C.cyan});
  @override
  Widget build(BuildContext context) => Glass(
        padding: const EdgeInsets.all(14),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisSize: MainAxisSize.min, children: [
          Container(
            padding: const EdgeInsets.all(8),
            decoration: BoxDecoration(color: color.o(0.16), borderRadius: BorderRadius.circular(12)),
            child: Icon(icon, size: 20, color: color),
          ),
          const SizedBox(height: 12),
          FittedBox(fit: BoxFit.scaleDown, alignment: AlignmentDirectional.centerStart, child: Text(value, style: const TextStyle(fontSize: 22, fontWeight: FontWeight.w900))),
          const SizedBox(height: 2),
          Text(label, style: const TextStyle(color: C.text2, fontSize: 12), maxLines: 1, overflow: TextOverflow.ellipsis),
        ]),
      );
}

/// Glass segmented tabs used INSIDE a page (not app navigation).
class SegTabs extends StatelessWidget {
  final List<String> labels;
  final int index;
  final ValueChanged<int> onChanged;
  const SegTabs({super.key, required this.labels, required this.index, required this.onChanged});
  @override
  Widget build(BuildContext context) => Container(
        padding: const EdgeInsets.all(4),
        decoration: BoxDecoration(
          color: Colors.white.o(0.07),
          borderRadius: BorderRadius.circular(18),
          border: Border.all(color: Colors.white.o(0.14)),
        ),
        child: Row(children: [
          for (var i = 0; i < labels.length; i++)
            Expanded(
              child: GestureDetector(
                onTap: () => onChanged(i),
                behavior: HitTestBehavior.opaque,
                child: AnimatedContainer(
                  duration: const Duration(milliseconds: 220),
                  padding: const EdgeInsets.symmetric(vertical: 10),
                  alignment: Alignment.center,
                  decoration: BoxDecoration(
                    borderRadius: BorderRadius.circular(14),
                    gradient: i == index ? const LinearGradient(colors: [C.blue, C.purple]) : null,
                  ),
                  child: Text(labels[i],
                      style: TextStyle(fontSize: 13, fontWeight: i == index ? FontWeight.w800 : FontWeight.w500, color: i == index ? Colors.white : C.text2)),
                ),
              ),
            ),
        ]),
      );
}

class ChipX extends StatelessWidget {
  final String label;
  final bool selected;
  final VoidCallback onTap;
  const ChipX({super.key, required this.label, required this.selected, required this.onTap});
  @override
  Widget build(BuildContext context) => GestureDetector(
        onTap: onTap,
        child: AnimatedContainer(
          duration: const Duration(milliseconds: 180),
          padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 8),
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(30),
            color: selected ? C.cyan.o(0.18) : Colors.white.o(0.06),
            border: Border.all(color: selected ? C.cyan : Colors.white.o(0.16)),
          ),
          child: Text(label, style: TextStyle(fontSize: 12.5, fontWeight: FontWeight.w600, color: selected ? C.cyan : C.text2)),
        ),
      );
}

class ErrorBox extends StatelessWidget {
  final String text;
  final VoidCallback? onRetry;
  const ErrorBox(this.text, {super.key, this.onRetry});
  @override
  Widget build(BuildContext context) => Glass(
        tint: C.err,
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(children: [
            const Icon(Icons.error_outline, color: C.err),
            const SizedBox(width: 10),
            Expanded(child: Text(text, style: const TextStyle(height: 1.4))),
            if (onRetry != null) TextButton(onPressed: onRetry, child: Text('retry'.tr)),
          ]),
          const SizedBox(height: 8),
          GestureDetector(
            onTap: openSupport,
            child: Text('support_hint'.tr, style: const TextStyle(color: C.cyan, fontSize: 12, decoration: TextDecoration.underline)),
          ),
        ]),
      );
}

const String supportUrl = 'https://t.me/idofss';
Future<void> openSupport() => Bridge.openUrl(supportUrl);

/// Small "Support @idofss" action used under errors and in help spots.
class SupportButton extends StatelessWidget {
  final bool compact;
  const SupportButton({super.key, this.compact = false});
  @override
  Widget build(BuildContext context) => GlassButton(label: 'support_btn'.tr, icon: Icons.support_agent_rounded, color: C.blue, onPressed: openSupport);
}

/// Number that counts up smoothly.
class CountUp extends StatelessWidget {
  final int value;
  final TextStyle? style;
  const CountUp(this.value, {super.key, this.style});
  @override
  Widget build(BuildContext context) => TweenAnimationBuilder<double>(
        tween: Tween(begin: 0, end: value.toDouble()),
        duration: const Duration(milliseconds: 900),
        curve: Curves.easeOutCubic,
        builder: (context, v, _) => Text('${v.round()}', style: style),
      );
}
