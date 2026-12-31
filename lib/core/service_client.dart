import 'bridge.dart';

/// The non-AI service calls the app still needs: official limits, audit log and
/// the post-login verification of an account. Kept separate from the delivery
/// engine so nothing here depends on a chat/AI layer.
class ServiceClient {
  static Future<List<Map<String, dynamic>>> limits({String lang = 'en'}) async {
    final d = await Bridge.map('limits_status', {'lang': lang});
    return ((d['accounts'] as List?) ?? const [])
        .map((e) => (e as Map).cast<String, dynamic>())
        .toList();
  }

  static Future<void> clearLimit(String account) async {
    await Bridge.call('limits_clear', {'account': account});
  }

  static Future<List<Map<String, dynamic>>> audit({int limit = 100}) async {
    final d = await Bridge.map('audit_log', {'limit': limit});
    return ((d['entries'] as List?) ?? const [])
        .map((e) => (e as Map).cast<String, dynamic>())
        .toList();
  }

  static Future<void> auditAdd(String action, [String detail = '']) async {
    await Bridge.call('audit_add', {'action': action, 'detail': detail});
  }

  static Future<Map<String, dynamic>> verifyAccount(String account) =>
      Bridge.map('account_verify', {'account': account});

  static Future<Map<String, dynamic>> verifyAll() => Bridge.map('accounts_verify');

  static Future<Map<String, dynamic>> profiles() => Bridge.map('accounts_profiles');
}
