import 'package:flutter/material.dart';
import 'package:image_picker/image_picker.dart';

import '../data/keyboard_inspection_api.dart';
import '../models/keyboard_inspection_result.dart';
import 'keyboard_result_screen.dart';

class KeyboardCaptureScreen extends StatefulWidget {
  final String? roundId;
  final bool intake;
  final String? deviceName;
  const KeyboardCaptureScreen({
    super.key,
    this.roundId,
    this.intake = false,
    this.deviceName,
  });

  @override
  State<KeyboardCaptureScreen> createState() => _KeyboardCaptureScreenState();
}

class _KeyboardCaptureScreenState extends State<KeyboardCaptureScreen> {
  final _picker = ImagePicker();
  bool _submitting = false;
  XFile? _reference;

  Future<void> _pickReference() async {
    try {
      final photo = await _picker.pickImage(
        source: ImageSource.gallery,
        imageQuality: 95,
      );
      if (photo != null && mounted) setState(() => _reference = photo);
    } catch (_) {
      if (!mounted) return;
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(const SnackBar(content: Text('Không thể mở ảnh mẫu.')));
    }
  }

  Future<void> _pick(ImageSource source) async {
    final api = KeyboardInspectionApi();
    try {
      final photo = await _picker.pickImage(source: source, imageQuality: 95);
      if (photo == null || !mounted) return;
      setState(() => _submitting = true);
      final data = await api.analyzeBytes(
        await photo.readAsBytes(),
        roundId: widget.roundId,
        referenceBytes: await _reference?.readAsBytes(),
        deviceInfo: widget.deviceName,
        intake: widget.intake,
      );
      if (!mounted) return;
      if (widget.intake) {
        Navigator.pop(context, [data]);
        return;
      }
      final result = KeyboardInspectionResult.fromJson(data);
      await Navigator.push(
        context,
        MaterialPageRoute(builder: (_) => KeyboardResultScreen(result: result)),
      );
      if (mounted && widget.roundId != null && result.status == 'completed') {
        Navigator.pop(context);
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(
              e is KeyboardInspectionException
                  ? e.message
                  : 'Không thể gửi ảnh bàn phím. Hãy thử lại.',
            ),
          ),
        );
      }
    } finally {
      api.close();
      if (mounted) setState(() => _submitting = false);
    }
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('Kiểm tra bàn phím')),
    body: Center(
      child: SingleChildScrollView(
        child: Padding(
          padding: const EdgeInsets.all(24),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              const Icon(Icons.keyboard_alt_outlined, size: 76),
              const SizedBox(height: 16),
              const Text(
                'Chụp hoặc chọn ảnh bàn phím rõ, đủ sáng và thấy đầy đủ các hàng phím.',
                textAlign: TextAlign.center,
              ),
              const SizedBox(height: 24),
              if (!_submitting) ...[
                OutlinedButton.icon(
                  onPressed: _pickReference,
                  icon: const Icon(Icons.compare),
                  label: Text(
                    _reference == null
                        ? 'Chọn ảnh mẫu (tùy chọn)'
                        : 'Đổi ảnh mẫu',
                  ),
                ),
                if (_reference case final reference?) ...[
                  Text(
                    reference.name,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                  ),
                  TextButton(
                    onPressed: () => setState(() => _reference = null),
                    child: const Text('Bỏ ảnh mẫu'),
                  ),
                ],
                const SizedBox(height: 12),
              ],
              if (_submitting)
                const Column(
                  children: [
                    CircularProgressIndicator(),
                    SizedBox(height: 12),
                    Text('Đang phân tích ảnh bàn phím'),
                  ],
                )
              else
                Wrap(
                  spacing: 12,
                  children: [
                    FilledButton.icon(
                      onPressed: () => _pick(ImageSource.camera),
                      icon: const Icon(Icons.camera_alt),
                      label: const Text('Chụp ảnh'),
                    ),
                    OutlinedButton.icon(
                      onPressed: () => _pick(ImageSource.gallery),
                      icon: const Icon(Icons.photo_library),
                      label: const Text('Chọn ảnh'),
                    ),
                  ],
                ),
            ],
          ),
        ),
      ),
    ),
  );
}
