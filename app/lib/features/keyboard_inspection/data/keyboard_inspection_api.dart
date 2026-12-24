import '../../../core/services/session.dart';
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
  static String get defaultBaseUrl => endpoint;

  final String baseUrl;
  final http.Client _client;

  KeyboardInspectionApi({String? baseUrl, http.Client? client})
    : baseUrl = baseUrl ?? endpoint,
      _client = client ?? SessionClient();

  void close() => _client.close();

  String assetUrl(String? path) => publicAssetUrl(path, baseUrl: baseUrl);

  static String publicAssetUrl(String? path, {required String baseUrl}) {
    if (path == null || path.isEmpty) return '';
    final legacyWorkerAsset = RegExp(
      r'^/api/keyboard-assets/([0-9a-f-]+)/([a-z_]+\.png)$',
    ).firstMatch(path);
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
  }) async => inspectBytes(await image.readAsBytes(), deviceInfo: deviceInfo);
  Future<KeyboardInspectionResult> inspectBytes(
    List<int> bytes, {
    String? roundId,
    String? deviceInfo,
    List<int>? referenceBytes,
  }) async => KeyboardInspectionResult.fromJson(
    await analyzeBytes(
      bytes,
      roundId: roundId,
      deviceInfo: deviceInfo,
      referenceBytes: referenceBytes,
    ),
  );

  Future<Json> analyzeBytes(
    List<int> bytes, {
    String? roundId,
    String? deviceInfo,
    List<int>? referenceBytes,
    bool intake = false,
  }) async {
    final request = http.MultipartRequest(
      'POST',
      Uri.parse('$baseUrl/api/keyboard-inspections'),
    );
    request.files.add(
      http.MultipartFile.fromBytes('image', bytes, filename: 'keyboard.jpg'),
    );
    if (referenceBytes != null) {
      request.files.add(
        http.MultipartFile.fromBytes(
          'reference',
          referenceBytes,
          filename: 'reference.jpg',
        ),
      );
    }
    if (roundId != null) request.fields['roundId'] = roundId;
    if (deviceInfo != null) request.fields['deviceInfo'] = deviceInfo;
    if (intake) request.fields['intake'] = 'true';
    final response = await http.Response.fromStream(
      await _client.send(request),
    );
    if (response.statusCode >= 400) throw _apiError(response);
    return jsonDecode(response.body) as Json;
  }

  Future<List<KeyboardInspectionResult>> history({
    int page = 0,
    int size = 50,
  }) async {
    final response = await _client.get(
      Uri.parse('$baseUrl/api/keyboard-inspections?size=$size&page=$page'),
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
