import 'dart:convert';
import 'package:flutter/services.dart';

class BridgeError implements Exception {
  final String message;
  final String code;
  BridgeError(this.message, [this.code = '']);
  @override
  String toString() => message;
}

/// Thin wrapper around the native channel. Every Python call returns
/// {"ok":true,"data":..} or {"ok":false,"error":..}; errors become [BridgeError].
class Bridge {
  static const MethodChannel _ch = MethodChannel('xart/bridge');

  static Future<dynamic> call(String method, [Map<String, dynamic>? args]) async {
    String raw;
    try {
      raw = await _ch.invokeMethod<String>('py', {'m': method, 'a': jsonEncode(args ?? <String, dynamic>{})}) ?? '';
    } on PlatformException catch (e) {
      throw BridgeError(e.message ?? 'خطای بومی', 'PLATFORM');
    } on MissingPluginException {
      throw BridgeError('هسته بومی برنامه در دسترس نیست.', 'NO_NATIVE');
    }
    if (raw.isEmpty) throw BridgeError('پاسخ خالی از هسته پایتون');
    final j = jsonDecode(raw) as Map<String, dynamic>;
    if (j['ok'] == true) return j['data'];
    throw BridgeError((j['error'] ?? 'خطای نامشخص').toString(), (j['code'] ?? '').toString());
  }

  static Future<Map<String, dynamic>> map(String method, [Map<String, dynamic>? args]) async {
    final d = await call(method, args);
    return (d as Map).cast<String, dynamic>();
  }

  static Future<void> keepAlive(bool on, [String text = '']) async {
    try {
      await _ch.invokeMethod('keepAlive', {'on': on, 'text': text});
    } catch (_) {}
  }

  static Future<void> notify(String title, String text) async {
    try {
      await _ch.invokeMethod('notify', {'title': title, 'text': text});
    } catch (_) {}
  }

  static Future<String?> saveBackup(String path) async => _ch.invokeMethod<String>('saveBackup', {'path': path});
  static Future<String?> pickBackup() async => _ch.invokeMethod<String>('pickBackup');
  static Future<String?> pickFile() async => _ch.invokeMethod<String>('pickFile');
  static Future<String> cacheDir() async => (await _ch.invokeMethod<String>('cacheDir')) ?? '/data/local/tmp';
  static Future<void> openUrl(String url) async {
    try {
      await _ch.invokeMethod('openUrl', {'url': url});
    } catch (_) {}
  }
}
