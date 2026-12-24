import 'dart:async';
import 'dart:convert';
import 'package:flutter/foundation.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:http/http.dart' as http;

typedef Json = Map<String, dynamic>;
const configured = String.fromEnvironment('API_BASE_URL');
String get endpoint => configured.isEmpty
    ? (kIsWeb ? Uri.base.origin : 'http://10.0.2.2:8080')
    : normalizeEndpoint(configured);
String normalizeEndpoint(String raw) {
  var value = raw.trim().replaceAll(RegExp(r'/+$'), '');
  if (value.isEmpty) return 'http://10.0.2.2:8080';
  if (!value.startsWith('https://') && !value.startsWith('http://')) {
    value = 'http://$value';
  }
  final uri = Uri.parse(value);
  return uri.scheme == 'http' && !uri.hasPort
      ? uri.replace(port: 8080).toString()
      : value;
}

class ApiError implements Exception {
  final String message;
  const ApiError(this.message);
  @override
  String toString() => message;
}

class Session {
  static const _storage = FlutterSecureStorage();
  static String? _token;
  static final state = ValueNotifier<Json?>(null);
  static final error = ValueNotifier<String?>(null);
  static bool get signedIn => _token != null;
  static Map<String, String> headers(String url) {
    if (Uri.parse(url).origin != Uri.parse(endpoint).origin) {
      throw const ApiError('Địa chỉ ảnh không hợp lệ.');
    }
    return {if (_token != null) 'Authorization': 'Bearer $_token'};
  }

  static Future<void> restore() async {
    try {
      _token = await _storage.read(key: 'defect.session');
      await refresh();
    } catch (e) {
      error.value = 'Không thể khôi phục phiên. Vui lòng thử lại.';
    }
  }

  static Future<void> refresh() async {
    final token = _token;
    if (token == null) {
      state.value = {};
      return;
    }
    final data = await api('/me/store');
    if (token == _token) {
      error.value = null;
      state.value = data;
    }
  }

  static Future<void> login(String email, String password) async {
    final data = await api('/auth/login', {
      'email': email,
      'password': password,
    });
    await accept(data);
  }

  static Future<void> accept(Map<String, dynamic> data) async {
    await _storage.write(key: 'defect.session', value: data['token']);
    _token = data['token'];
    await refresh();
  }

  static Future<void> clear() async {
    _token = null;
    state.value = {};
    error.value = null;
    await _storage.delete(key: 'defect.session');
  }

  static Future<void> logout() async {
    try {
      await api('/auth/logout', {});
    } finally {
      await clear();
    }
  }

  static Future<dynamic> api(String path, [Json? data, String? method]) async {
    final uri = Uri.parse('$endpoint/api$path');
    final client = SessionClient();
    try {
      final req = http.Request(method ?? (data == null ? 'GET' : 'POST'), uri);
      if (data != null) {
        req.headers['content-type'] = 'application/json';
        req.body = jsonEncode(data);
      }
      final response = await http.Response.fromStream(
        await client.send(req),
      ).timeout(const Duration(seconds: 28));
      if (response.statusCode == 429) {
        throw const ApiError('Quá nhiều yêu cầu. Hãy đợi rồi thử lại.');
      }
      final result = jsonDecode(utf8.decode(response.bodyBytes));
      if (response.statusCode >= 400) {
        throw ApiError(result['message'] ?? 'Không thể thực hiện yêu cầu.');
      }
      return result;
    } on ApiError {
      rethrow;
    } catch (_) {
      throw const ApiError('Không kết nối được máy chủ. Vui lòng thử lại.');
    } finally {
      client.close();
    }
  }
}

class SessionClient extends http.BaseClient {
  final _inner = http.Client();
  @override
  Future<http.StreamedResponse> send(http.BaseRequest request) async {
    final token = Session._token;
    request.headers.addAll(Session.headers(request.url.toString()));
    request.followRedirects = false;
    final response = await _inner
        .send(request)
        .timeout(const Duration(minutes: 6));
    if (token != null && token == Session._token) {
      if (response.statusCode == 401) {
        await Session.clear();
      }
      if (response.statusCode == 403 &&
          !request.url.path.endsWith('/me/store')) {
        unawaited(Session.refresh().catchError((_) {}));
      }
    }
    return response;
  }

  @override
  void close() => _inner.close();
}
