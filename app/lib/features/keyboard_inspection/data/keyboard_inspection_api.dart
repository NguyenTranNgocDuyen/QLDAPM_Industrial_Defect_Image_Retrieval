import 'dart:convert';
import 'dart:io';

import 'package:http/http.dart' as http;

import '../models/keyboard_inspection_result.dart';

class KeyboardInspectionException implements Exception {
  final String message;
  const KeyboardInspectionException(this.message);

  @override
  String toString() => message;
}

class KeyboardInspectionApi {
  final String baseUrl;

  KeyboardInspectionApi({this.baseUrl = 'http://10.0.2.2:8080'});

  String assetUrl(String? path) => path == null || path.isEmpty ? '' : '$baseUrl$path';

  Future<KeyboardInspectionResult> inspect(File image, {String? deviceInfo}) async {
    final request = http.MultipartRequest('POST', Uri.parse('$baseUrl/api/keyboard-inspections'));
    request.files.add(await http.MultipartFile.fromPath('image', image.path));
    if (deviceInfo != null) request.fields['deviceInfo'] = deviceInfo;
    try {
      final response = await http.Response.fromStream(await request.send())
          .timeout(const Duration(seconds: 45));
      if (response.statusCode >= 400) throw KeyboardInspectionException(_message(response));
      return KeyboardInspectionResult.fromJson(jsonDecode(response.body) as Map<String, dynamic>);
    } on KeyboardInspectionException {
      rethrow;
    } on FormatException {
      throw const KeyboardInspectionException('Server trả về dữ liệu kiểm tra không hợp lệ.');
    } on Exception {
      throw const KeyboardInspectionException('Không thể kết nối tới dịch vụ kiểm tra bàn phím.');
    }
  }

  Future<List<KeyboardInspectionResult>> history() async {
    try {
      final response = await http
          .get(Uri.parse('$baseUrl/api/keyboard-inspections?size=50'))
          .timeout(const Duration(seconds: 20));
      if (response.statusCode >= 400) throw KeyboardInspectionException(_message(response));
      final root = jsonDecode(response.body) as Map<String, dynamic>;
      return ((root['content'] as List?) ?? [])
          .map((value) => KeyboardInspectionResult.fromJson((value as Map).cast<String, dynamic>()))
          .toList();
    } on KeyboardInspectionException {
      rethrow;
    } on Exception {
      throw const KeyboardInspectionException('Không thể tải lịch sử kiểm tra.');
    }
  }

  String _message(http.Response response) {
    try {
      final body = jsonDecode(response.body) as Map<String, dynamic>;
      return body['error'] as String? ?? 'Không thể kiểm tra bàn phím (HTTP ${response.statusCode}).';
    } on FormatException {
      return 'Không thể kiểm tra bàn phím (HTTP ${response.statusCode}).';
    }
  }
}
