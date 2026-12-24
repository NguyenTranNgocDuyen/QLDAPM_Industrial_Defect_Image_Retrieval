import '../../../core/services/session.dart';
import 'package:flutter/material.dart';
import '../data/keyboard_inspection_api.dart';
import '../models/keyboard_inspection_result.dart';

class KeyboardResultScreen extends StatelessWidget {
  final KeyboardInspectionResult result;
  const KeyboardResultScreen({super.key, required this.result});

  String _defectTitle(Map<String, dynamic> defect) {
    final type = switch (defect['type']) {
      'missing_key' => 'Thiếu phím',
      'wrong_keycap' => 'Lắp sai vị trí',
      'damaged_keycap' => 'Hư hỏng ngoại quan',
      'shifted_key' => 'Phím bị lệch',
      'tilted_key' => 'Phím bị nghiêng',
      _ => 'Cần xem lại',
    };
    final key = defect['keyLabel'];
    return key == null ? type : '$type · $key';
  }

  String get title => result.status == 'processing_error'
      ? 'Không thể xử lý ảnh'
      : result.status == 'insufficient_evidence'
      ? 'Cần kiểm tra thủ công'
      : result.hasDefect
      ? 'Đã phát hiện lỗi ngoại quan'
      : 'Không phát hiện lỗi ngoại quan trong ảnh';

  @override
  Widget build(BuildContext context) {
    final images = <(String, String?)>[
      ('Ảnh đã đánh dấu', result.annotatedImageUrl ?? result.imageUrl),
      ('Ảnh mẫu', result.referenceImageUrl),
      ('Ảnh nguồn', result.sourceImageUrl),
      ('Ảnh đã nắn', result.rectifiedKeyboardImageUrl),
      ('Debug định vị', result.localizationDebugImageUrl),
      ('Debug lưới phím', result.keyGridDebugImageUrl),
    ];

    return Scaffold(
      appBar: AppBar(title: const Text('Kết quả kiểm tra bàn phím')),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          Card(
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Text(
                title,
                style: Theme.of(context).textTheme.titleMedium,
              ),
            ),
          ),
          if (result.status == 'completed' && !result.hasDefect)
            const Text(
              'Kết quả chỉ nói rằng không phát hiện lỗi ngoại quan trong ảnh đạt điều kiện đánh giá; không chứng minh bàn phím hoạt động bình thường.',
            ),
          if (result.localization != null &&
              result.analysisProvider != 'gemini') ...[
            const SizedBox(height: 8),
            Text(
              'Định vị: ${result.localization!.status} · '
              '${result.localization!.source} · '
              'confidence ${result.localization!.confidence.toStringAsFixed(3)} '
              '(${result.localization!.confidenceMeaning}) · '
              'tọa độ ${result.localization!.coordinateSpace}',
            ),
          ],
          if (result.reasons.isNotEmpty) ...[
            const SizedBox(height: 12),
            ...result.reasons.map((reason) => Text('• $reason')),
          ],
          ...result.defects.map(
            (defect) => ListTile(
              leading: const Icon(Icons.warning_amber_rounded),
              title: Text(_defectTitle(defect)),
              subtitle: Text(
                [
                  if (defect['type'] == 'wrong_keycap' &&
                      defect['keyLabel'] != null &&
                      defect['observedLabel'] != null)
                    'Cần phím ${defect['keyLabel']} · Ảnh cho thấy phím ${defect['observedLabel']}',
                  if (defect['reason'] case final String reason) reason,
                ].join('\n'),
              ),
            ),
          ),
          if (result.status != 'completed')
            Align(
              alignment: Alignment.centerLeft,
              child: TextButton.icon(
                onPressed: () => Navigator.pop(context),
                icon: const Icon(Icons.arrow_back),
                label: const Text('Quay lại'),
              ),
            ),
          const SizedBox(height: 12),
          ...images
              .where((entry) => entry.$2 != null && entry.$2!.isNotEmpty)
              .map(
                (entry) => Padding(
                  padding: const EdgeInsets.only(bottom: 16),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        entry.$1,
                        style: Theme.of(context).textTheme.titleSmall,
                      ),
                      const SizedBox(height: 6),
                      ClipRRect(
                        borderRadius: BorderRadius.circular(8),
                        child: Image.network(
                          KeyboardInspectionApi.publicAssetUrl(
                            entry.$2,
                            baseUrl: KeyboardInspectionApi.defaultBaseUrl,
                          ),
                          headers: Session.headers(
                            KeyboardInspectionApi.publicAssetUrl(
                              entry.$2,
                              baseUrl: endpoint,
                            ),
                          ),
                          height: 240,
                          width: double.infinity,
                          fit: BoxFit.contain,
                          errorBuilder: (_, _, _) => const SizedBox(
                            height: 80,
                            child: Center(
                              child: Text('Không tải được ảnh này.'),
                            ),
                          ),
                        ),
                      ),
                    ],
                  ),
                ),
              ),
        ],
      ),
    );
  }
}
