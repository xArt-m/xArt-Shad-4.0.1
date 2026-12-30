import '../core/bridge.dart';

/// One report produced by an agent inside the three-agent architecture.
class ArtReport {
  final String requestId;
  final String sourceAgent;
  final String task;
  final dynamic result;
  final double confidence;
  final int timestamp;
  final List<String> warnings;
  final bool requiresConfirmation;

  const ArtReport({
    required this.requestId,
    required this.sourceAgent,
    required this.task,
    required this.result,
    required this.confidence,
    required this.timestamp,
    required this.warnings,
    required this.requiresConfirmation,
  });

  factory ArtReport.from(Map<String, dynamic> j) => ArtReport(
        requestId: (j['request_id'] ?? '').toString(),
        sourceAgent: (j['source_agent'] ?? '').toString(),
        task: (j['task'] ?? '').toString(),
        result: j['result'],
        confidence: (j['confidence'] as num?)?.toDouble() ?? 0,
        timestamp: (j['timestamp'] as num?)?.toInt() ?? 0,
        warnings: ((j['warnings'] as List?) ?? const []).map((e) => e.toString()).toList(),
        requiresConfirmation: j['requires_confirmation'] == true,
      );

  String get agentLabel => switch (sourceAgent) {
        'campaign_agent' => 'Campaign Intelligence',
        'account_agent' => 'Account & System Intelligence',
        _ => 'Art · Orchestrator',
      };
}

/// A plan that Art prepared and that waits for explicit user confirmation.
class ArtPlan {
  final String account;
  final String kind;
  final int eligible;
  final int sentCurrent;
  final int sentOther;
  final int unknown;
  final int failed;
  final int elapsedMs;
  final String confirmToken;

  const ArtPlan({
    required this.account,
    required this.kind,
    required this.eligible,
    required this.sentCurrent,
    required this.sentOther,
    required this.unknown,
    required this.failed,
    required this.elapsedMs,
    required this.confirmToken,
  });

  bool get isVerify => kind == 'verify';

  factory ArtPlan.from(Map<String, dynamic> plan, String token) => ArtPlan(
        account: (plan['account'] ?? '').toString(),
        kind: (plan['kind'] ?? 'main').toString(),
        eligible: (plan['eligible'] as num?)?.toInt() ?? 0,
        sentCurrent: (plan['sent_current'] as num?)?.toInt() ?? 0,
        sentOther: (plan['sent_other'] as num?)?.toInt() ?? 0,
        unknown: (plan['unknown'] as num?)?.toInt() ?? 0,
        failed: (plan['failed'] as num?)?.toInt() ?? 0,
        elapsedMs: (plan['elapsed_ms'] as num?)?.toInt() ?? 0,
        confirmToken: token,
      );
}

/// Full answer of the orchestrator.
class ArtAnswer {
  final String requestId;
  final String lang;
  final String intent;
  final double confidence;
  final String reply;
  final List<ArtReport> reports;
  final bool requiresConfirmation;
  final String confirmToken;
  final Map<String, dynamic> data;
  /// Real stages the local engine executed for this turn (localized).
  final List<String> steps;
  /// Registered tool that produced the answer, if any.
  final String tool;

  const ArtAnswer({
    required this.requestId,
    required this.lang,
    required this.intent,
    required this.confidence,
    required this.reply,
    required this.reports,
    required this.requiresConfirmation,
    required this.confirmToken,
    required this.data,
    this.steps = const [],
    this.tool = '',
  });

  ArtPlan? get plan {
    final p = data['plan'];
    if (p is Map && confirmToken.isNotEmpty) {
      return ArtPlan.from(p.cast<String, dynamic>(), confirmToken);
    }
    return null;
  }

  /// Action object requested by the orchestrator (settings/accounts), if any.
  Map<String, dynamic>? get action {
    final a = data['action'];
    return a is Map ? a.cast<String, dynamic>() : null;
  }

  String? get actionType => action?['type']?.toString();
  String get actionValue => (action?['value'] ?? '').toString();

  bool get isStopRequest => intent == 'stop_job';

  factory ArtAnswer.from(Map<String, dynamic> j) => ArtAnswer(
        requestId: (j['request_id'] ?? '').toString(),
        lang: (j['lang'] ?? 'en').toString(),
        intent: (j['intent'] ?? 'unknown').toString(),
        confidence: (j['confidence'] as num?)?.toDouble() ?? 0,
        reply: (j['reply'] ?? '').toString(),
        reports: ((j['reports'] as List?) ?? const [])
            .map((e) => ArtReport.from((e as Map).cast<String, dynamic>()))
            .toList(),
        requiresConfirmation: j['requires_confirmation'] == true,
        confirmToken: (j['confirm_token'] ?? '').toString(),
        data: ((j['data'] as Map?) ?? const {}).cast<String, dynamic>(),
        steps: ((j['steps'] as List?) ?? const []).map((e) => e.toString()).toList(),
        tool: (j['tool'] ?? '').toString(),
      );


}

/// Thin, honest client for the offline orchestrator running in the Python core.
/// Every call is local — no network is involved.
class ArtClient {
  static Future<ArtAnswer> ask(String text, {String account = ''}) async {
    final d = await Bridge.map('ai_chat', {'text': text, 'account': account});
    return ArtAnswer.from(d);
  }

  static Future<Map<String, dynamic>> confirm(String token) =>
      Bridge.map('ai_confirm', {'token': token});

  static Future<Map<String, dynamic>> memory() => Bridge.map('ai_memory_get');

  /// Suggestions that come from the real state of the app (stage E, §9).
  static Future<Map<String, dynamic>> suggestions() => Bridge.map('art_suggestions');

  /// Full post-login verification of one account / of every account.
  static Future<Map<String, dynamic>> verifyAccount(String account) =>
      Bridge.map('account_verify', {'account': account});

  static Future<Map<String, dynamic>> verifyAll() => Bridge.map('accounts_verify');

  static Future<Map<String, dynamic>> profiles() => Bridge.map('accounts_profiles');

  static Future<void> setMemory(String key, dynamic value) async {
    await Bridge.call('ai_memory_set', {'key': key, 'value': value});
  }

  static Future<void> clearMemory() async {
    await Bridge.call('ai_memory_clear');
  }

  static Future<List<Map<String, dynamic>>> limits({String lang = 'en'}) async {
    final d = await Bridge.map('limits_status', {'lang': lang});
    return ((d['accounts'] as List?) ?? const []).map((e) => (e as Map).cast<String, dynamic>()).toList();
  }

  static Future<void> clearLimit(String account) async {
    await Bridge.call('limits_clear', {'account': account});
  }

  static Future<List<Map<String, dynamic>>> audit({int limit = 100}) async {
    final d = await Bridge.map('audit_log', {'limit': limit});
    return ((d['entries'] as List?) ?? const []).map((e) => (e as Map).cast<String, dynamic>()).toList();
  }

  static Future<void> auditAdd(String action, [String detail = '']) async {
    await Bridge.call('audit_add', {'action': action, 'detail': detail});
  }
  /// Live status of the on-device engine (offline, LLM truth, memory, KB).
  static Future<Map<String, dynamic>> engineStatus() => Bridge.map('engine_status', {});

  /// Direct engine call (plan -> tools -> verification -> answer).
  static Future<Map<String, dynamic>> engineChat(String text, {String account = ''}) =>
      Bridge.map('engine_chat', {'text': text, 'account': account});

  /// The real tool manifest Art may use.
  static Future<List<Map<String, dynamic>>> tools() async {
    final d = await Bridge.map('ai_tools', {});
    final list = (d['tools'] as List?) ?? const [];
    return list.map((e) => (e as Map).cast<String, dynamic>()).toList();
  }
}

class ArtMessage {
  final String text;
  final bool fromArt;
  final int at;
  final ArtAnswer? answer;
  final List<ArtReport> reports;
  final bool pending;
  final bool failed;
  /// Real engine stages executed for this answer (empty when unknown).
  final List<String> steps;
  ArtMessage({
    required this.text,
    required this.fromArt,
    required this.at,
    this.answer,
    this.reports = const [],
    this.pending = false,
    this.failed = false,
    this.steps = const [],
  });

  ArtMessage copyWith({bool? pending, bool? failed, String? text, ArtAnswer? answer}) => ArtMessage(
        text: text ?? this.text,
        fromArt: fromArt,
        at: at,
        answer: answer ?? this.answer,
        reports: answer?.reports ?? reports,
        pending: pending ?? this.pending,
        failed: failed ?? this.failed,
        steps: answer?.steps ?? steps,
      );

  factory ArtMessage.user(String text) =>
      ArtMessage(text: text, fromArt: false, at: DateTime.now().millisecondsSinceEpoch);

  factory ArtMessage.art(ArtAnswer a) => ArtMessage(
        text: a.reply,
        fromArt: true,
        at: DateTime.now().millisecondsSinceEpoch,
        answer: a,
        reports: a.reports,
        steps: a.steps,
      );


}
