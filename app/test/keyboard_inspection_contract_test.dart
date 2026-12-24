import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:cosmetic_inspector/features/keyboard_inspection/data/keyboard_inspection_api.dart';
import 'package:cosmetic_inspector/features/keyboard_inspection/models/keyboard_inspection_result.dart';

void main() {
  const publicAsset =
      '/api/keyboard-inspections/12345678-1234-5678-1234-567812345678/assets/source.png';

  test('parses new localization and all public image assets', () {
    final result = KeyboardInspectionResult.fromJson({
      'inspectionId': '12345678-1234-5678-1234-567812345678',
      'status': 'completed',
      'success': true,
      'hasDefect': false,
      'sourceImage': {'url': publicAsset, 'width': 1200, 'height': 800},
      'displayImage': {
        'url': publicAsset.replaceFirst('source.png', 'annotated.png'),
      },
      'localization': {
        'status': 'detected',
        'corners': [
          {'label': 'TL', 'x': 10, 'y': 20},
          {'label': 'TR', 'x': 1100, 'y': 30},
          {'label': 'BR', 'x': 1110, 'y': 700},
          {'label': 'BL', 'x': 5, 'y': 690},
        ],
        'coordinateSpace': 'source',
        'confidence': 0.9,
        'confidenceMeaning': 'yolo_seg_model_score',
        'rejectionReasons': [],
        'source': 'yolo_seg',
        'elapsedMs': 12.5,
      },
      'assets': {
        'annotatedImage': publicAsset.replaceFirst(
          'source.png',
          'annotated.png',
        ),
        'rectifiedKeyboardImage': publicAsset.replaceFirst(
          'source.png',
          'rectified.png',
        ),
        'localizationDebugImage': publicAsset.replaceFirst(
          'source.png',
          'localization_debug.png',
        ),
        'keyGridDebugImage': publicAsset.replaceFirst(
          'source.png',
          'key_grid_debug.png',
        ),
      },
      'summary': {'needsReview': false, 'reasons': []},
      'defects': [],
    });

    expect(result.localization!.corners!.map((corner) => corner.label), [
      'TL',
      'TR',
      'BR',
      'BL',
    ]);
    expect(result.localization!.coordinateSpace, 'source');
    expect(result.sourceImageUrl, publicAsset);
    expect(result.rectifiedKeyboardImageUrl, contains('/assets/rectified.png'));
    expect(
      result.localizationDebugImageUrl,
      contains('/assets/localization_debug.png'),
    );
    expect(result.keyGridDebugImageUrl, contains('/assets/key_grid_debug.png'));
  });

  test(
    'keeps legacy history records without localization or optional assets readable',
    () {
      final result = KeyboardInspectionResult.fromJson({
        'inspectionId': 'legacy',
        'status': 'insufficient_evidence',
        'hasDefect': false,
        'summary': {
          'needsReview': true,
          'reasons': ['old record'],
        },
        'defects': [],
      });
      expect(result.localization, isNull);
      expect(result.sourceImageUrl, isNull);
      expect(result.rectifiedKeyboardImageUrl, isNull);
      expect(result.keyGridDebugImageUrl, isNull);
    },
  );

  test('resolves public backend asset URLs without rewriting the route', () {
    final api = KeyboardInspectionApi();
    addTearDown(api.close);
    expect(api.assetUrl(publicAsset), 'http://10.0.2.2:8080$publicAsset');
    expect(
      api.assetUrl(
        '/api/keyboard-assets/12345678-1234-5678-1234-567812345678/source.png',
      ),
      'http://10.0.2.2:8080$publicAsset',
    );
    expect(api.assetUrl(null), '');
  });

  test('sends the reference separately and reads Gemini evidence', () async {
    final referenceUrl = publicAsset.replaceFirst(
      'source.png',
      'reference.png',
    );
    final client = MockClient((request) async {
      expect(request.url.path, '/api/keyboard-inspections');
      expect(request.body, contains('name="image"'));
      expect(request.body, contains('name="reference"'));
      expect(request.body, contains('name="roundId"'));
      return http.Response(
        jsonEncode({
          'inspectionId': 'gemini-scan',
          'status': 'completed',
          'hasDefect': true,
          'analysis': {'provider': 'gemini'},
          'assets': {'referenceImage': referenceUrl},
          'defects': [
            {'type': 'wrong_keycap', 'keyLabel': 'Q', 'observedLabel': 'W'},
          ],
        }),
        200,
      );
    });
    final api = KeyboardInspectionApi(client: client);
    addTearDown(api.close);
    final result = await api.inspectBytes(
      [1],
      roundId: 'round',
      referenceBytes: [2],
    );
    expect(result.referenceImageUrl, referenceUrl);
    expect(result.analysisProvider, 'gemini');
    expect(result.defects.single['observedLabel'], 'W');
  });

  test(
    'turns backend error envelopes into typed inspection exceptions',
    () async {
      final client = MockClient((request) async {
        expect(request.url.path, '/api/keyboard-inspections');
        return http.Response(
          jsonEncode({
            'success': false,
            'error': 'INVALID_IMAGE',
            'message': 'Invalid image bytes.',
            'timestamp': 1,
          }),
          422,
        );
      });
      final api = KeyboardInspectionApi(client: client);
      addTearDown(api.close);
      final tempDir = await Directory.systemTemp.createTemp(
        'keyboard-api-test',
      );
      addTearDown(() => tempDir.delete(recursive: true));
      final image = File('${tempDir.path}/bad.jpg')
        ..writeAsBytesSync([1, 2, 3]);

      await expectLater(
        api.inspect(image),
        throwsA(
          isA<KeyboardInspectionException>()
              .having((error) => error.statusCode, 'statusCode', 422)
              .having((error) => error.code, 'code', 'INVALID_IMAGE'),
        ),
      );
    },
  );
}
