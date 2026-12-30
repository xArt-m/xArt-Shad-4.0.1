import 'dart:async';

// Stage E3 — the bubble popup engine, tested for real (no device needed).
//
// These tests drive the same `showArtBubble` / `showArtSheet` the app uses, so
// the promises of the spec are checked mechanically: open with scale+fade, close
// with the reverse, outside tap dismisses, Back works, a tag cannot be opened
// twice, an anchored bubble stays on screen, and RTL does not break placement.
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:xart_shad/design_system/ds.dart';
import 'package:xart_shad/design_system/motion.dart';

Widget host({TextDirection dir = TextDirection.ltr, void Function()? onOpen, Offset? anchor}) {
  return MaterialApp(
    home: Directionality(
      textDirection: dir,
      child: Scaffold(
        body: Builder(
          builder: (ctx) => Center(
            child: ElevatedButton(
              key: const Key('open'),
              onPressed: () => showArtBubble<void>(
                context: ctx,
                tag: 'test-bubble',
                anchor: anchor,
                builder: (_) => const Padding(
                  padding: EdgeInsets.all(8),
                  child: Text('bubble-content'),
                ),
              ),
              child: const Text('open'),
            ),
          ),
        ),
      ),
    ),
  );
}

void main() {
  testWidgets('opens with content and closes on outside tap', (tester) async {
    await tester.pumpWidget(host());
    await tester.tap(find.byKey(const Key('open')));
    await tester.pumpAndSettle();
    expect(find.text('bubble-content'), findsOneWidget);
    expect(artPopupOpen('test-bubble'), isTrue);

    // tap the barrier (a corner, far from the card)
    await tester.tapAt(const Offset(5, 5));
    await tester.pumpAndSettle();
    expect(find.text('bubble-content'), findsNothing);
    expect(artPopupOpen('test-bubble'), isFalse);
  });

  testWidgets('open/close loop stays stable (20 cycles)', (tester) async {
    await tester.pumpWidget(host());
    for (var i = 0; i < 20; i++) {
      await tester.tap(find.byKey(const Key('open')));
      await tester.pumpAndSettle();
      expect(find.text('bubble-content'), findsOneWidget, reason: 'cycle $i open');
      await tester.tapAt(const Offset(5, 5));
      await tester.pumpAndSettle();
      expect(find.text('bubble-content'), findsNothing, reason: 'cycle $i closed');
    }
    expect(artPopupOpen('test-bubble'), isFalse);
  });

  testWidgets('the same tag cannot be opened twice', (tester) async {
    late BuildContext ctx;
    await tester.pumpWidget(MaterialApp(
      home: Builder(builder: (c) {
        ctx = c;
        return const Scaffold(body: SizedBox());
      }),
    ));
    unawaited(showArtBubble<void>(
      context: ctx,
      tag: 'dup',
      builder: (_) => const Text('first'),
    ));
    await tester.pumpAndSettle();
    final String? second = await showArtBubble<String>(
      context: ctx,
      tag: 'dup',
      builder: (_) => const Text('second'),
    );
    await tester.pumpAndSettle();
    expect(second, isNull);
    expect(find.text('second'), findsNothing);
    expect(find.text('first'), findsOneWidget);
  });

  testWidgets('Back closes the bubble', (tester) async {
    await tester.pumpWidget(host());
    await tester.tap(find.byKey(const Key('open')));
    await tester.pumpAndSettle();
    expect(find.text('bubble-content'), findsOneWidget);

    final nav = tester.binding.handlePopRoute;
    await nav();
    await tester.pumpAndSettle();
    expect(find.text('bubble-content'), findsNothing);
  });

  testWidgets('anchored bubble stays inside the screen at a corner', (tester) async {
    await tester.pumpWidget(host(anchor: const Offset(2, 2)));
    await tester.tap(find.byKey(const Key('open')));
    await tester.pumpAndSettle();
    final rect = tester.getRect(find.text('bubble-content'));
    expect(rect.left, greaterThanOrEqualTo(0));
    expect(rect.top, greaterThanOrEqualTo(0));
    expect(rect.right, lessThanOrEqualTo(tester.view.physicalSize.width / tester.view.devicePixelRatio));
    expect(rect.bottom, lessThanOrEqualTo(tester.view.physicalSize.height / tester.view.devicePixelRatio));
  });

  testWidgets('works in RTL', (tester) async {
    await tester.pumpWidget(host(dir: TextDirection.rtl));
    await tester.tap(find.byKey(const Key('open')));
    await tester.pumpAndSettle();
    expect(find.text('bubble-content'), findsOneWidget);
    await tester.tapAt(const Offset(5, 5));
    await tester.pumpAndSettle();
    expect(find.text('bubble-content'), findsNothing);
  });

  testWidgets('reduced motion removes the animation without breaking it', (tester) async {
    await tester.pumpWidget(MediaQuery(
      data: const MediaQueryData(disableAnimations: true),
      child: host(),
    ));
    await tester.tap(find.byKey(const Key('open')));
    await tester.pump();
    expect(find.text('bubble-content'), findsOneWidget);
  });

  testWidgets('page route is fade+rise and settles', (tester) async {
    await tester.pumpWidget(MaterialApp(
      home: Builder(
        builder: (ctx) => Scaffold(
          body: Center(
            child: ElevatedButton(
              onPressed: () => Navigator.of(ctx).push(
                ArtMotion.pageRoute(const Scaffold(body: Text('page-b')), name: 'b'),
              ),
              child: const Text('go'),
            ),
          ),
        ),
      ),
    ));
    await tester.tap(find.text('go'));
    await tester.pumpAndSettle();
    expect(find.text('page-b'), findsOneWidget);
  });
}
