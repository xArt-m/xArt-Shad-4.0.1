import 'package:flutter/material.dart';


/// One motion vocabulary for the whole app (stage E3).
///
/// Everything that appears, closes or moves uses these durations and curves, so
/// pages, sheets, popups and the Art surfaces feel like one product. The values
/// are deliberately short: speed is part of the design, never traded for looks.
class ArtMotion {
  static const Duration fast = Duration(milliseconds: 140);
  static const Duration base = Duration(milliseconds: 220);
  static const Duration pageDuration = Duration(milliseconds: 300);
  static const Duration slow = Duration(milliseconds: 420);

  static const Curve out = Curves.easeOutCubic;
  static const Curve inOut = Curves.easeInOutCubic;
  static const Curve pop = Curves.elasticOut;

  /// True when the platform asks for reduced motion (accessibility setting).
  static bool reduced(BuildContext context) => MediaQuery.maybeOf(context)?.disableAnimations ?? false;

  static Duration scaled(BuildContext context, Duration d) =>
      reduced(context) ? Duration.zero : d;

  /// Standard route for pushes: fade + small rise, never a hard cut.
  static Route<T> pageRoute<T>(Widget child, {String? name}) {
    return PageRouteBuilder<T>(
      settings: RouteSettings(name: name),
      transitionDuration: pageDuration,
      reverseTransitionDuration: base,
      pageBuilder: (_, __, ___) => child,
      transitionsBuilder: (context, animation, secondary, child) {
        if (reduced(context)) return child;
        final curved = CurvedAnimation(parent: animation, curve: out, reverseCurve: Curves.easeInCubic);
        return FadeTransition(
          opacity: curved,
          child: SlideTransition(
            position: Tween(begin: const Offset(0, 0.02), end: Offset.zero).animate(curved),
            child: child,
          ),
        );
      },
    );
  }
}

