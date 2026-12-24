import 'package:flutter/material.dart';
import '../../../visuals.dart';
import '../data/keyboard_inspection_api.dart';
import '../models/keyboard_inspection_result.dart';
import 'keyboard_result_screen.dart';

class KeyboardHistoryScreen extends StatefulWidget {
  const KeyboardHistoryScreen({super.key});
  @override
  State<KeyboardHistoryScreen> createState() => _KeyboardHistoryScreenState();
}

class _KeyboardHistoryScreenState extends State<KeyboardHistoryScreen> {
  final api = KeyboardInspectionApi();
  final items = <KeyboardInspectionResult>[];
  bool loading = false, more = true;
  String? error;
  @override
  void initState() {
    super.initState();
    load();
  }

  @override
  void dispose() {
    api.close();
    super.dispose();
  }

  Future<void> load({bool reset = false}) async {
    if (loading) return;
    setState(() {
      loading = true;
      error = null;
      if (reset) items.clear();
    });
    try {
      final page = await api.history(
        page: items.length ~/ historyPageSize,
        size: historyPageSize,
      );
      if (mounted) {
        items.addAll(page);
        more = page.length == historyPageSize;
      }
    } catch (e) {
      error = 'Không tải được lịch sử. Vui lòng thử lại.';
    } finally {
      if (mounted) setState(() => loading = false);
    }
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('Lịch sử bàn phím')),
    body: RefreshIndicator(
      onRefresh: () => load(reset: true),
      child: ListView(
        padding: const EdgeInsets.all(16),
        physics: const AlwaysScrollableScrollPhysics(),
        children: [
          for (final item in items) ...[
            Card(
              child: ListTile(
                contentPadding: const EdgeInsets.all(14),
                leading: badge(Icons.keyboard_alt_outlined),
                title: Text(
                  item.deviceName?.trim().isNotEmpty == true
                      ? item.deviceName!
                      : 'Bàn phím',
                ),
                subtitle: Text(
                  [
                    switch (item.status) {
                      'processing_error' => 'Chưa phân tích được ảnh',
                      'insufficient_evidence' => 'Chưa đủ dữ liệu kết luận',
                      _ when item.needsReview => 'Cần kiểm tra thủ công',
                      _ when item.hasDefect => 'Có dấu hiệu lỗi',
                      _ => 'Không phát hiện lỗi trong ảnh',
                    },
                    [
                      item.author,
                      if (item.created != null) stamp(item.created!),
                    ].whereType<String>().join(' · '),
                  ].where((line) => line.isNotEmpty).join('\n'),
                ),
                trailing: const Icon(Icons.chevron_right),
                onTap: () => Navigator.push(
                  context,
                  MaterialPageRoute(
                    builder: (_) => KeyboardResultScreen(result: item),
                  ),
                ),
              ),
            ),
            small,
          ],
          if (error != null) Text(error!, style: note),
          if (loading)
            const Center(child: CircularProgressIndicator())
          else if (more || error != null)
            OutlinedButton(
              onPressed: load,
              child: Text(error == null ? 'Xem thêm' : 'Thử lại'),
            )
          else if (items.isEmpty)
            const Center(child: Text('Chưa có lượt kiểm tra.')),
        ],
      ),
    ),
  );
}
