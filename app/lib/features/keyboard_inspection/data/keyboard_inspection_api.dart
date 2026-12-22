import 'dart:convert';
import 'dart:io';
import 'package:http/http.dart' as http;
import '../models/keyboard_inspection_result.dart';

class KeyboardInspectionException implements Exception {
  final int statusCode;
  final String code;
  final String message;

  const KeyboardInspectionException({
    required this.statusCode,
    required this.code,
    required this.message,
  });

  @override
  String toString() => '$code ($statusCode): $message';
}

class KeyboardInspectionApi {
  static const defaultBaseUrl = 'http://10.0.2.2:8080';

  final String baseUrl;
  final http.Client _client;

  KeyboardInspectionApi({this.baseUrl = defaultBaseUrl, http.Client? client})
    : _client = client ?? http.Client();

  void close() => _client.close();

  String assetUrl(String? path) => publicAssetUrl(path, baseUrl: baseUrl);

  static String publicAssetUrl(String? path, {required String baseUrl}) {
    if (path == null || path.isEmpty) return '';
    final legacyWorkerAsset = RegExp(r'^/api/keyboard-assets/([0-9a-f-]+)/([a-z_]+\.png)$').firstMatch(path);
    final publicPath = legacyWorkerAsset == null
        ? path
        : '/api/keyboard-inspections/${legacyWorkerAsset[1]}/assets/${legacyWorkerAsset[2]}';
    return Uri.parse(baseUrl).resolve(publicPath).toString();
  }

  KeyboardInspectionException _apiError(http.Response response) {
    try {
      final json = jsonDecode(response.body) as Map<String, dynamic>;
      return KeyboardInspectionException(
        statusCode: response.statusCode,
        code: json['error'] as String? ?? 'HTTP_ERROR',
        message: json['message'] as String? ?? 'Keyboard request failed.',
      );
    } on FormatException {
      return KeyboardInspectionException(
        statusCode: response.statusCode,
        code: 'HTTP_ERROR',
        message: 'Keyboard request failed.',
      );
    } on TypeError {
      return KeyboardInspectionException(
        statusCode: response.statusCode,
        code: 'HTTP_ERROR',
        message: 'Keyboard request failed.',
      );
    }
  }

  Future<KeyboardInspectionResult> inspect(
    File image, {
    String? deviceInfo,
  }) async {
    final request = http.MultipartRequest(
      'POST',
      Uri.parse('$baseUrl/api/keyboard-inspections'),
    );
    request.files.add(await http.MultipartFile.fromPath('image', image.path));
    if (deviceInfo != null) request.fields['deviceInfo'] = deviceInfo;
    final response = await http.Response.fromStream(
      await _client.send(request),
    );
    if (response.statusCode >= 400) throw _apiError(response);
    return KeyboardInspectionResult.fromJson(
      jsonDecode(response.body) as Map<String, dynamic>,
    );
  }

  Future<List<KeyboardInspectionResult>> history() async {
    final response = await _client.get(
      Uri.parse('$baseUrl/api/keyboard-inspections?size=50'),
    );
    if (response.statusCode >= 400) throw _apiError(response);
    final root = jsonDecode(response.body) as Map<String, dynamic>;
    return ((root['content'] as List?) ?? [])
        .map(
          (value) => KeyboardInspectionResult.fromJson(
            (value as Map).cast<String, dynamic>(),
          ),
        )
        .toList();
  }
}
