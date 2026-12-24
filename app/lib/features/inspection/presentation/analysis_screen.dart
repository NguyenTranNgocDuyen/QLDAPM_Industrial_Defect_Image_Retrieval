import 'package:flutter/material.dart';
import '../../../core/request_id.dart';
import '../../../core/theme/app_colors.dart';
import '../data/damage_api.dart';
import '../models/capture_condition.dart';
import 'result_screen.dart';

class AnalysisScreen extends StatefulWidget {
  final String deviceName;
  final String deviceImei;
  final String? roundId;
  final bool intake;
  final Map<InspectionStepType, String> capturedImages;
  const AnalysisScreen({
    super.key,
    required this.deviceName,
    required this.deviceImei,
    this.roundId,
    this.intake = false,
    this.capturedImages = const {},
  });
  @override
  State<AnalysisScreen> createState() => _AnalysisScreenState();
}

class _AnalysisScreenState extends State<AnalysisScreen> {
  final _api = DamageApi();
  bool _running = false;
  String _phase = 'Sẵn sàng phân tích ảnh đã chụp';
  int _done = 0;

  Future<void> _analyze() async {
    setState(() => _running = true);
    final results = <InspectionStepType, Map<String, dynamic>>{};
    final sessionId = newRequestId();
    for (final entry in widget.capturedImages.entries) {
      if (!mounted) return;
      final elapsed = Stopwatch()..start();
      debugPrint(
        '[DamageApi] ${entry.key.name}: bắt đầu gửi tới ${DamageApi.baseUrl}',
      );
      setState(
        () => _phase =
            'Đang phân tích ${entry.key.label.toLowerCase()} ở độ phân giải gốc…',
      );
      try {
        results[entry.key] = await _api.analyze(
          entry.value,
          entry.key.name,
          sessionId: sessionId,
          roundId: widget.roundId,
          deviceInfo: widget.deviceName,
          intake: widget.intake,
        );
        debugPrint(
          '[DamageApi] ${entry.key.name}: hoàn tất sau ${elapsed.elapsedMilliseconds} ms, '
          'status=${results[entry.key]?['status']}',
        );
      } catch (error, stack) {
        if (!mounted) return;
        final failure = error is DamageApiException
            ? error
            : const DamageApiException(
                'unexpected_error',
                'Không nhận được kết quả hợp lệ. Hãy kiểm tra kết nối và thử lại.',
              );
        debugPrint('[DamageApi] ${failure.code}: $error');
        debugPrintStack(stackTrace: stack);
        results[entry.key] = {
          'success': false,
          'error': {'code': failure.code, 'message': failure.message},
          'severity': {
            'status': 'insufficient_evidence',
            'needs_review': true,
            'estimated_severity': null,
            'reasons': ['connection_or_processing_error'],
          },
          'damage': {'status': 'processing_error'},
        };
      }
      if (!mounted) return;
      setState(() => _done++);
    }
    if (!mounted) return;
    if (widget.intake) {
      if (results.values.every((result) => result['scanId'] is String)) {
        Navigator.of(context).pop(results.values.toList());
      } else {
        setState(() {
          _running = false;
          _done = 0;
          _phase = 'Chưa lưu đủ hai ảnh. Vui lòng kiểm tra kết nối và thử lại.';
        });
      }
      return;
    }
    if (widget.roundId != null) {
      final failed = results.values.where((r) => r['scanId'] == null).length;
      if (failed > 0) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(
              failed == results.length
                  ? 'Chưa lưu được ảnh. Hãy kiểm tra kết nối và quyền phụ trách.'
                  : 'Một số ảnh chưa được lưu. Bạn có thể chụp lại trong công việc.',
            ),
          ),
        );
      }
      if (failed < results.length) {
        Navigator.of(context).pop(true);
      } else {
        setState(() {
          _running = false;
          _done = 0;
          _phase = 'Chưa lưu được kết quả';
        });
      }
      return;
    }
    Navigator.of(context).pushReplacement(
      MaterialPageRoute(
        builder: (_) => ResultScreen(
          deviceName: widget.deviceName,
          deviceImei: widget.deviceImei,
          results: results,
        ),
      ),
    );
  }

  @override
  void dispose() {
    _api.close();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    backgroundColor: AppColors.canvas,
    appBar: AppBar(title: Text(widget.deviceName)),
    body: SafeArea(
      child: ListView(
        padding: const EdgeInsets.all(20),
        children: [
          Text(_phase, style: Theme.of(context).textTheme.titleLarge),
          const SizedBox(height: 20),
          if (_running) ...[
            const LinearProgressIndicator(),
            const SizedBox(height: 12),
            Text(
              'Đã xử lý $_done / ${widget.capturedImages.length} ảnh. Vui lòng giữ màn hình mở.',
            ),
          ] else ...[
            Text(
              '${widget.capturedImages.length} ảnh sẽ được gửi tới máy chủ để phân tích.',
            ),
            const SizedBox(height: 16),
            const Text(
              'Đánh giá từng mặt quan sát bằng hình học. Các ngưỡng thử nghiệm chưa được kiểm chứng bằng nhãn mức độ của con người.',
            ),
            const SizedBox(height: 16),
            const Text(
              'Tự xác định vùng hư hại và mức Nhẹ/Vừa/Nặng theo hình ảnh. Không cần nhập dòng máy hoặc kích thước. Ảnh thiếu phần có thể nhận mức sơ bộ trên vùng nhìn thấy, kèm cảnh báo cần kiểm tra.',
            ),
            const SizedBox(height: 24),
            FilledButton.icon(
              onPressed: widget.capturedImages.isEmpty ? null : _analyze,
              icon: const Icon(Icons.analytics_outlined),
              label: const Text('Phân tích ảnh'),
            ),
          ],
        ],
      ),
    ),
  );
}
