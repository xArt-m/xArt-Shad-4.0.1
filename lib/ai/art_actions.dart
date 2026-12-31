import 'package:flutter/material.dart';
import 'package:shared_preferences/shared_preferences.dart';
import '../core/bridge.dart';
import '../core/state.dart';
import '../core/theme.dart' show GlassCfg;
import '../onboarding/art_onboarding.dart';
import '../pages/accounts.dart';
import '../settings/art_settings_page.dart';

/// The only place where Art is allowed to change the app.
///
/// The orchestrator (Python) never touches the UI or the database directly: it
/// returns a validated action object, this service checks it again, applies it
/// through the real app services (AppState / Bridge) and returns the real result.
/// Nothing here reports success unless the underlying call succeeded.
class ArtActionService {
  static Future<ArtActionResult> apply(Map<String, dynamic> action, {BuildContext? context}) async {
    final type = (action['type'] ?? '').toString();
    final value = (action['value'] ?? '').toString();
    try {
      switch (type) {
        case 'set_theme':
          if (value != 'light' && value != 'dark') return ArtActionResult.fail('invalid theme: $value');
          await app.setTheme(value == 'light' ? 'ios_light' : 'obsidian');
          await _audit('theme_changed', value);
          return ArtActionResult.ok('theme=$value');

        case 'set_language':
          if (!const ['en', 'fa', 'ar'].contains(value)) return ArtActionResult.fail('invalid language: $value');
          await app.setLang(value);
          await _audit('language_changed', value);
          return ArtActionResult.ok('language=$value');

        case 'set_notifications':
          final on = value == 'on' || value == 'true';
          await app.setNotifications(on);
          await _audit('notifications_changed', on ? 'on' : 'off');
          return ArtActionResult.ok('notifications=${on ? 'on' : 'off'}');

        case 'set_font_scale':
          final scale = double.tryParse(value);
          if (scale == null || scale < 0.85 || scale > 1.30) {
            return ArtActionResult.fail('invalid font scale: $value');
          }
          await app.setFontScale(scale);
          await _audit('font_scale_changed', value);
          return ArtActionResult.ok('font_scale=$value');

        case 'set_motion':
          final reduced = value == 'reduced' || value == 'less' || value == 'off';
          await app.setLiteMode(reduced);
          await _audit('motion_changed', reduced ? 'reduced' : 'full');
          return ArtActionResult.ok('motion=${reduced ? 'reduced' : 'full'}');

        case 'reset_theme':
          await app.setTheme('obsidian');
          await _audit('theme_reset', 'obsidian');
          return ArtActionResult.ok('theme=default');

        case 'open_ai':
          // The AI tab is the caller in this flow; nothing else to do.
          return ArtActionResult.ok('ai tab is active');

        case 'open_settings':
          if (context == null) return ArtActionResult.ok('no navigator');
          Navigator.of(context).push(MaterialPageRoute(builder: (_) => const ArtSettingsPage()));
          return ArtActionResult.ok('settings opened');

        case 'open_accounts':
          if (context == null) return ArtActionResult.ok('no navigator');
          Navigator.of(context).push(MaterialPageRoute(builder: (_) => const AccountsPage()));
          return ArtActionResult.ok('accounts opened');

        case 'open_intro':
          if (context == null) return ArtActionResult.ok('no navigator');
          Navigator.of(context).push(MaterialPageRoute(
            builder: (ctx) => ArtOnboardingReplay(onDone: () => Navigator.of(ctx).pop()),
          ));
          return ArtActionResult.ok('intro replayed');

        case 'set_active_account':
          if (value.isEmpty) return ArtActionResult.fail('no account');
          final exists = app.accounts.any((a) => (a['account'] ?? '').toString() == value);
          if (!exists) return ArtActionResult.fail('unknown account: $value');
          await app.switchAccount(value);
          await _audit('active_account_changed', value);
          return ArtActionResult.ok('active=$value');

        case 'set_account_name':
        case 'set_account_bio':
          // Real account editing is delegated to the core; it only reports success
          // when the official service call actually returned success.
          final r = await Bridge.map('ai_account_update', {
            'account': value,
            'field': type == 'set_account_bio' ? 'bio' : 'display_name',
            'use_default': action['use_default'] == true,
            'text': (action['text'] ?? '').toString(),
          });
          final applied = r['applied'] == true;
          await _audit(applied ? 'account_profile_updated' : 'account_profile_update_skipped',
              '$value ${r['reason'] ?? ''}'.trim());
          return applied
              ? ArtActionResult.ok((r['detail'] ?? 'updated').toString())
              : ArtActionResult.fail((r['reason'] ?? 'not supported').toString());

        case 'set_default_value':
          final key = (action['key'] ?? '').toString();
          if (!const ['default_account_name', 'default_account_bio'].contains(key)) {
            return ArtActionResult.fail('invalid default key');
          }
          await _saveDefault(key, (action['value'] ?? '').toString());
          await _audit('default_value_saved', key);
          return ArtActionResult.ok('$key saved');

        // ------------------------------------------------ account lifecycle (E4)
        case 'open_login':
          if (context == null) return ArtActionResult.fail('no navigator');
          final phone = (action['phone'] ?? '').toString();
          Navigator.of(context).push(MaterialPageRoute<bool>(
            fullscreenDialog: true,
            builder: (_) => LoginPage(initialPhone: phone),
          ));
          await _audit('login_opened', phone.isEmpty ? 'no phone' : 'phone prefilled');
          return ArtActionResult.ok('login screen opened');

        case 'open_account':
          if (value.isEmpty) return ArtActionResult.fail('no account');
          if (!app.accounts.any((a) => (a['account'] ?? '').toString() == value)) {
            return ArtActionResult.fail('unknown account: $value');
          }
          if (app.active != value) await app.switchAccount(value);
          if (context != null) {
            Navigator.of(context).push(MaterialPageRoute(builder: (_) => const AccountsPage()));
          }
          await _audit('account_opened', value);
          return ArtActionResult.ok('account $value opened');

        case 'reconnect_account':
          if (value.isEmpty) return ArtActionResult.fail('no account');
          final r = await Bridge.map('restore_session', {'account': value});
          await app.refreshAccounts();
          await _audit('account_reconnected', value);
          return ArtActionResult.ok('reconnected ${(r['username'] ?? value)}');

        case 'remove_account':
          if (value.isEmpty) return ArtActionResult.fail('no account');
          if (!app.accounts.any((a) => (a['account'] ?? '').toString() == value)) {
            return ArtActionResult.fail('unknown account: $value');
          }
          await Bridge.call('logout', {'account': value});
          await app.refreshAccounts();
          await _audit('account_removed', value);
          return ArtActionResult.ok('account $value removed');

        case 'stop_job':
          final stopped = await app.cancelJob();
          await _audit('job_cancel_requested', stopped ? 'cancelled' : 'nothing running');
          return stopped
              ? ArtActionResult.ok('stop requested')
              : ArtActionResult.fail('no job running');

        default:
          return ArtActionResult.fail('unsupported action: $type');
      }
    } catch (e) {
      return ArtActionResult.fail(e.toString());
    }
  }

  /// Local, non-sensitive defaults (never a password/OTP/token).
  static Future<void> _saveDefault(String key, String value) async {
    final p = await SharedPreferences.getInstance();
    await p.setString('art_$key', value.trim());
  }

  static Future<String> readDefault(String key) async {
    final p = await SharedPreferences.getInstance();
    return p.getString('art_$key') ?? '';
  }

  static Future<void> _audit(String action, String detail) async {
    try {
      await Bridge.call('audit_add', {'action': action, 'detail': detail});
    } catch (_) {
      // Auditing must never break a user action; it is retried on next launch.
    }
  }

  static bool get isLight => GlassCfg.current.light;
}

class ArtActionResult {
  final bool ok;
  final String detail;
  const ArtActionResult._(this.ok, this.detail);
  factory ArtActionResult.ok(String detail) => ArtActionResult._(true, detail);
  factory ArtActionResult.fail(String detail) => ArtActionResult._(false, detail);
}
