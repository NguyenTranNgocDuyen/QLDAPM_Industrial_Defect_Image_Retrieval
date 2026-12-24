import 'dart:convert';
import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;
import 'core/services/session.dart';
import 'visuals.dart' show HistoryPageButtons, historyPageSize;

import 'core/theme/app_colors.dart';

const _fields = {
  'device': 'Mẫu máy',
  'service': 'Dịch vụ',
  'grade': 'Loại linh kiện',
};
const _packageGrade = 'TRON_GOI';
const _terms = {
  'THAY_PIN': 'Thay pin',
  'THAY_MAN_HINH': 'Thay màn hình',
  'THAY_CONG_SAC': 'Thay cổng sạc',
  'THAY_CAMERA': 'Thay camera',
  'THAY_LOA': 'Thay loa',
  'LOAI_A': 'Loại A',
  'LOAI_B': 'Loại B',
  'CHINH_HANG': 'Chính hãng',
  _packageGrade: 'Trọn gói',
};
String _label(dynamic code) =>
    _terms[code] ??
    '$code'
        .replaceAll('_', ' ')
        .replaceFirst('IPHONE ', 'iPhone ')
        .replaceFirst('REDMI NOTE ', 'Redmi Note ')
        .replaceFirst('REDMI ', 'Redmi ')
        .replaceFirst('SAMSUNG ', 'Samsung ')
        .replaceFirst(' PRO', ' Pro');
String _combination(Map v) => _fields.keys.map((k) => _label(v[k])).join(' · ');
String _day(dynamic value) => '$value'.split('-').reversed.join('/');
String _appliedInfo(Map item) {
  final time = DateTime.tryParse(
    '${item['applied_at']}',
  )?.toUtc().add(const Duration(hours: 7));
  final actor =
      item['applied_by_name'] ??
      item['applied_by_email'] ??
      item['applied_by'] ??
      '—';
  final iso = time?.toIso8601String();
  final stamp = iso == null
      ? ''
      : ' · ${iso.substring(11, 16)} ngày ${_day(iso.substring(0, 10))} (UTC+7)';
  return '$actor$stamp\n${item['changed_count']} / ${item['row_count']} dòng giá thay đổi';
}

Json _json(dynamic raw) => Map<String, dynamic>.from(raw as Map);
List _list(dynamic raw) => raw is List ? raw : const [];
const _maxFile = 5 * 1024 * 1024;
const _statuses = {
  'answer': 'Tìm thấy thông tin',
  'clarify': 'Chọn đủ mẫu máy, dịch vụ và loại linh kiện',
  'not_found': 'Chưa tìm thấy dữ liệu hoặc quy định phù hợp',
  'partial': 'Một phần tra cứu thành công',
  'unavailable': 'Tra cứu tài liệu tạm thời không khả dụng',
  'draft': 'Nháp',
  'indexing': 'Đang lập chỉ mục',
  'published': 'Đã công bố',
  'failed': 'Lập chỉ mục lỗi',
  'archived': 'Lịch sử',
  'preview': 'Xem trước',
  'applied': 'Đã áp dụng',
  'added': 'Thêm mới',
  'changed': 'Thay đổi',
  'unchanged': 'Giữ nguyên',
  'conflict': 'Xung đột',
};
String _status(dynamic v) => _statuses[v] ?? 'Không xác định';
String _price(dynamic v) => v == null
    ? '—'
    : '${v.toString().replaceAllMapped(RegExp(r'\B(?=(\d{3})+(?!\d))'), (_) => '.')} đ';

class _KnowledgeApi {
  final String root;
  const _KnowledgeApi(this.root);
  Future<dynamic> request(String suffix, [Json? body, String? method]) =>
      Session.api('$root$suffix', body, method);
  Future<Json> upload(
    String suffix,
    PlatformFile file, [
    Map<String, String> fields = const {},
  ]) async {
    final bytes = await file.length();
    if (bytes == null || bytes <= 0 || bytes > _maxFile) {
      throw const ApiError('Tệp trống hoặc vượt 5 MiB.');
    }
    final client = SessionClient();
    try {
      final request = http.MultipartRequest(
        'POST',
        Uri.parse('$endpoint/api$root$suffix'),
      );
      request.fields.addAll(fields);
      request.files.add(
        http.MultipartFile(
          'file',
          file.readAsByteStream(),
          bytes,
          filename: file.name,
        ),
      );
      final result = await http.Response.fromStream(
        await client.send(request),
      ).timeout(const Duration(seconds: 28));
      if (result.statusCode == 413) {
        throw const ApiError('Tệp vượt giới hạn tải lên.');
      }
      Json? payload;
      try {
        payload = _json(jsonDecode(utf8.decode(result.bodyBytes)));
      } catch (_) {}
      if (result.statusCode >= 400 || payload == null) {
        throw ApiError(
          payload?['message']?.toString() ??
              'Không thể tải tệp. Hãy kiểm tra phiên đăng nhập và định dạng.',
        );
      }
      return payload;
    } finally {
      client.close();
    }
  }
}

class KnowledgeScreen extends StatefulWidget {
  final String storePath;
  final bool owner;
  final bool readOnly;
  const KnowledgeScreen({
    super.key,
    required this.storePath,
    required this.owner,
    this.readOnly = false,
  });
  @override
  State<KnowledgeScreen> createState() => _KnowledgeScreenState();
}

class _KnowledgeScreenState extends State<KnowledgeScreen> {
  _KnowledgeApi get api => _KnowledgeApi('${widget.storePath}/knowledge');
  final q = TextEditingController();
  String mode = 'both';
  bool busy = false;
  String? error;
  Json? answer;
  late Future<dynamic> catalog = api.request('/catalog');
  int visibleOptions = 5;
  final selected = <String, String>{};
  @override
  void dispose() {
    q.dispose();
    super.dispose();
  }

  Future<void> ask() async {
    if (q.text.trim().isEmpty || busy) return;
    final input = q.text.trim();
    setState(() {
      busy = true;
      error = null;
      answer = null;
      visibleOptions = 5;
    });
    try {
      final result = await api.request('/ask', {
        'question': input,
        'mode': mode,
        'selection': selected,
      });
      if (mounted) setState(() => answer = _json(result));
    } catch (e) {
      if (mounted) setState(() => error = e.toString());
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  Future<void> moreOptions(Json price) async {
    final options = _list(price['options']);
    if (visibleOptions < options.length) {
      setState(() => visibleOptions += 5);
      return;
    }
    setState(() {
      busy = true;
      error = null;
    });
    try {
      final result = await api.request('/ask', {
        'question': q.text.trim(),
        'mode': 'price',
        'selection': selected,
        'optionOffset': options.length,
      });
      if (!mounted) return;
      final next = _json(result['price']);
      setState(() {
        price['options'] = [...options, ..._list(next['options'])];
        price['moreOptions'] = next['moreOptions'] == true;
        visibleOptions += 5;
      });
    } catch (e) {
      if (mounted) setState(() => error = e.toString());
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  Widget priceCard(Json price) {
    final options = _list(price['options']);
    final missing = _list(
      price['missing'],
    ).map((k) => _fields[k]?.toLowerCase());
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(18),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text('Bảng giá', style: Theme.of(context).textTheme.titleMedium),
            if (price['status'] == 'not_found')
              Text(
                price['reason'] == 'unknown_variant'
                    ? 'Chưa có giá cho phiên bản máy này. Kiểm tra lại mẫu máy trước khi báo giá.'
                    : 'Chưa có giá phù hợp đang có hiệu lực.',
              ),
            if (price['quote'] case final Map v) ...[
              Text(
                _combination(v),
                style: const TextStyle(color: AppColors.secondary),
              ),
              const SizedBox(height: 12),
              Container(
                width: double.infinity,
                padding: const EdgeInsets.all(14),
                decoration: BoxDecoration(
                  color: AppColors.tint,
                  borderRadius: BorderRadius.circular(12),
                ),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      'Tổng tham khảo: ${_price(v['totalVnd'])}',
                      style: const TextStyle(
                        fontSize: 20,
                        fontWeight: FontWeight.w700,
                        color: AppColors.deep,
                      ),
                    ),
                    if (v['grade'] != _packageGrade) ...[
                      const SizedBox(height: 6),
                      Wrap(
                        spacing: 24,
                        children: [
                          Text('Linh kiện: ${_price(v['partVnd'])}'),
                          Text('Tiền công: ${_price(v['laborVnd'])}'),
                        ],
                      ),
                    ],
                  ],
                ),
              ),
              const SizedBox(height: 8),
              Text(
                'Hiệu lực từ ${_day(v['effectiveFrom'])}',
                style: Theme.of(context).textTheme.bodySmall,
              ),
            ],
            if (price['status'] == 'clarify') ...[
              Text('Cần chọn thêm ${missing.join(', ')}.'),
              for (final v in options.take(visibleOptions))
                TextButton(
                  onPressed: busy
                      ? null
                      : () {
                          for (final k in _fields.keys) {
                            selected[k] = '${v[k]}';
                          }
                          ask();
                        },
                  child: Text(_combination(v)),
                ),
              if (options.length > visibleOptions ||
                  price['moreOptions'] == true)
                OutlinedButton(
                  onPressed: busy ? null : () => moreOptions(price),
                  child: const Text('Xem thêm lựa chọn'),
                ),
            ],
          ],
        ),
      ),
    );
  }

  Future<void> source(Json ref) async {
    try {
      final d = _json(
        await api.request(
          '/documents/${ref['documentId']}/versions/${ref['versionId']}',
        ),
      );
      if (!mounted) return;
      await showDialog<void>(
        context: context,
        builder: (c) => AlertDialog(
          title: Text('${d['title']} · v${d['version_no']}'),
          content: SingleChildScrollView(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                for (final s in _list(d['sections'])) ...[
                  Text(
                    '${s['path']}',
                    style: const TextStyle(fontWeight: FontWeight.bold),
                  ),
                  Text('${s['text']}'),
                  const SizedBox(height: 10),
                ],
              ],
            ),
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(c),
              child: const Text('Đóng'),
            ),
          ],
        ),
      );
    } catch (_) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text(
              'Nguồn không còn khả dụng hoặc bạn không có quyền mở.',
            ),
          ),
        );
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final a = answer;
    final p = a?['price'], d = a?['document'];
    return Scaffold(
      appBar: AppBar(
        title: const Text('Tra cứu nội bộ'),
        actions: [
          if (widget.owner && !widget.readOnly)
            IconButton(
              tooltip: 'Quản lý nguồn',
              icon: const Icon(Icons.upload_file),
              onPressed: () => Navigator.push(
                context,
                MaterialPageRoute(builder: (_) => _KnowledgeAdmin(api: api)),
              ),
            ),
        ],
      ),
      body: Center(
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 880),
          child: ListView(
            padding: const EdgeInsets.all(16),
            children: [
              DropdownButtonFormField<String>(
                initialValue: mode,
                decoration: const InputDecoration(labelText: 'Chế độ tra cứu'),
                items: const [
                  DropdownMenuItem(value: 'document', child: Text('Tài liệu')),
                  DropdownMenuItem(value: 'price', child: Text('Bảng giá')),
                  DropdownMenuItem(value: 'both', child: Text('Cả hai')),
                ],
                onChanged: busy
                    ? null
                    : (v) => setState(() {
                        mode = v!;
                        answer = null;
                        error = null;
                      }),
              ),
              const SizedBox(height: 16),
              TextField(
                controller: q,
                maxLength: 800,
                enabled: !busy,
                minLines: 2,
                maxLines: 4,
                onChanged: (_) => setState(() {
                  answer = null;
                  selected.clear();
                  error = null;
                }),
                decoration: const InputDecoration(
                  labelText: 'Câu hỏi',
                  hintText:
                      'Thay pin iPhone 13 loại A bao nhiêu và bảo hành thế nào?',
                ),
              ),
              if (mode != 'document')
                FutureBuilder<dynamic>(
                  future: catalog,
                  builder: (_, s) {
                    if (s.hasError) {
                      return TextButton(
                        onPressed: () =>
                            setState(() => catalog = api.request('/catalog')),
                        child: const Text('Tải lại danh mục'),
                      );
                    }
                    final options = s.data;
                    if (options == null) return const LinearProgressIndicator();
                    return LayoutBuilder(
                      builder: (context, constraints) {
                        final width = constraints.maxWidth >= 670
                            ? (constraints.maxWidth - 24) / 3
                            : constraints.maxWidth;
                        return Wrap(
                          spacing: 12,
                          runSpacing: 12,
                          children: [
                            for (final opt in _fields.entries)
                              SizedBox(
                                width: width,
                                child: DropdownButtonFormField<String>(
                                  key: ValueKey(
                                    '${opt.key}:${selected[opt.key]}',
                                  ),
                                  initialValue: selected[opt.key] ?? '',
                                  isExpanded: true,
                                  decoration: InputDecoration(
                                    labelText: opt.value,
                                  ),
                                  items: [
                                    const DropdownMenuItem(
                                      value: '',
                                      child: Text('Tự nhận từ câu hỏi'),
                                    ),
                                    for (final v in _list(options[opt.key]))
                                      DropdownMenuItem(
                                        value: '$v',
                                        child: Text(
                                          _label(v),
                                          overflow: TextOverflow.ellipsis,
                                        ),
                                      ),
                                  ],
                                  onChanged: busy
                                      ? null
                                      : (v) => setState(() {
                                          if (v == null || v.isEmpty) {
                                            selected.remove(opt.key);
                                          } else {
                                            selected[opt.key] = v;
                                          }
                                          answer = null;
                                        }),
                                ),
                              ),
                          ],
                        );
                      },
                    );
                  },
                ),
              const SizedBox(height: 12),
              FilledButton.icon(
                onPressed: busy ? null : ask,
                icon: const Icon(Icons.search),
                label: Text(busy ? 'Đang tra cứu…' : 'Tra cứu'),
              ),
              if (error != null) Text(error!),
              if (a != null) ...[
                const SizedBox(height: 12),
                if (a['status'] == 'partial')
                  Padding(
                    padding: const EdgeInsets.only(bottom: 8),
                    child: Text(
                      _status(a['status']),
                      style: Theme.of(context).textTheme.titleMedium,
                    ),
                  ),
                if (p != null) priceCard(p),
                if (d != null) ...[
                  if (p != null) const SizedBox(height: 12),
                  Card(
                    child: Padding(
                      padding: const EdgeInsets.all(18),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            'Tài liệu',
                            style: Theme.of(context).textTheme.titleMedium,
                          ),
                          if (d['status'] != 'answer')
                            Text(_status(d['status'])),
                          for (final item in _list(d['sources'])) ...[
                            const SizedBox(height: 6),
                            Text(
                              '${item['quote']}',
                              style: const TextStyle(
                                fontSize: 16,
                                height: 1.45,
                              ),
                            ),
                            TextButton(
                              onPressed: () => source(_json(item)),
                              child: Text(
                                '${item['title']} v${item['version']} · ${item['section']}',
                              ),
                            ),
                          ],
                          if (_list(d['sources']).isEmpty &&
                              d['answer'] != null)
                            Text('${d['answer']}'),
                        ],
                      ),
                    ),
                  ),
                ],
              ],
            ],
          ),
        ),
      ),
    );
  }
}

class _KnowledgeAdmin extends StatefulWidget {
  final _KnowledgeApi api;
  const _KnowledgeAdmin({required this.api});
  @override
  State<_KnowledgeAdmin> createState() => _KnowledgeAdminState();
}

class _KnowledgeAdminState extends State<_KnowledgeAdmin> {
  _KnowledgeApi get api => widget.api;
  late Future<List<dynamic>> lists = load();
  int importPage = 0;
  bool pricesSelected = false;
  Json? priceGroup;
  Future<List<dynamic>> load() => Future.wait([
    api.request('/documents'),
    api.request(
      '/price-imports?page=$importPage&group=${priceGroup?['id'] ?? 'ungrouped'}',
    ),
    api.request('/price-groups'),
  ]);
  bool busy = false;
  String? error;
  Future<void> run(Future<void> Function() work) async {
    if (busy) return;
    setState(() {
      busy = true;
      error = null;
    });
    try {
      await work();
    } catch (e) {
      if (mounted) setState(() => error = e.toString());
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  void reload() {
    if (!mounted) return;
    setState(() {
      lists = load();
    });
  }

  void showPriceGroup(Json? group) {
    setState(() {
      priceGroup = group;
      importPage = 0;
      error = null;
      lists = load();
    });
  }

  Future<void> namePriceGroup([Json? group]) => run(() async {
    var title = (group?['title'] ?? '') as String;
    final name = await showDialog<String>(
      context: context,
      builder: (c) => StatefulBuilder(
        builder: (c, setLocal) => AlertDialog(
          title: Text(
            group == null ? 'Tạo mục bảng giá' : 'Đổi tên mục bảng giá',
          ),
          content: TextFormField(
            initialValue: title,
            maxLength: 160,
            onChanged: (v) => setLocal(() => title = v),
            decoration: const InputDecoration(labelText: 'Tên mục'),
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(c),
              child: const Text('Hủy'),
            ),
            FilledButton(
              onPressed: title.trim().isEmpty
                  ? null
                  : () => Navigator.pop(c, title.trim()),
              child: Text(group == null ? 'Tạo' : 'Lưu'),
            ),
          ],
        ),
      ),
    );
    if (name == null || !mounted) return;
    final body = {'title': name};
    if (group == null) {
      final created = _json(await api.request('/price-groups', body));
      if (mounted) showPriceGroup(created);
    } else {
      final renamed = _json(
        await api.request('/price-groups/${group['id']}', body, 'PATCH'),
      );
      if (!mounted) return;
      if (priceGroup?['id'] == renamed['id']) {
        showPriceGroup(renamed);
      } else {
        reload();
      }
    }
  });

  Future<bool> confirmPriceDeletion(String title, String description) async =>
      await showDialog<bool>(
        context: context,
        builder: (c) => AlertDialog(
          title: Text(title),
          content: Text(description),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(c),
              child: const Text('Hủy'),
            ),
            FilledButton(
              style: FilledButton.styleFrom(
                backgroundColor: Theme.of(c).colorScheme.error,
              ),
              onPressed: () => Navigator.pop(c, true),
              child: const Text('Xóa'),
            ),
          ],
        ),
      ) ==
      true;

  Future<void> deletePriceGroup(Json group) => run(() async {
    final confirmed = await confirmPriceDeletion(
      'Xóa mục bảng giá?',
      'Các đợt nhập chưa áp dụng trong “${group['title']}” sẽ bị xóa. '
          'Các đợt đã áp dụng sẽ chuyển về lịch sử ngoài mục và vẫn có hiệu lực.',
    );
    if (!confirmed || !mounted) return;
    await api.request('/price-groups/${group['id']}', null, 'DELETE');
    if (mounted) showPriceGroup(null);
  });

  Future<void> newDoc() => run(() async {
    String title = '', category = 'Nội quy và bảo hành', visibility = 'staff';
    final r = await showDialog<Json>(
      context: context,
      builder: (c) => StatefulBuilder(
        builder: (c, setLocal) => AlertDialog(
          title: const Text('Tạo tài liệu mới'),
          content: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              TextField(
                maxLength: 160,
                onChanged: (v) => title = v,
                decoration: const InputDecoration(labelText: 'Tên tài liệu'),
              ),
              TextFormField(
                initialValue: category,
                maxLength: 80,
                onChanged: (v) => category = v,
                decoration: const InputDecoration(labelText: 'Nhóm tài liệu'),
              ),
              DropdownButtonFormField<String>(
                initialValue: visibility,
                items: const [
                  DropdownMenuItem(
                    value: 'staff',
                    child: Text('Chủ và nhân viên'),
                  ),
                  DropdownMenuItem(
                    value: 'owner_only',
                    child: Text('Chỉ chủ cửa hàng'),
                  ),
                ],
                onChanged: (v) => setLocal(() => visibility = v!),
              ),
            ],
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(c),
              child: const Text('Hủy'),
            ),
            FilledButton(
              onPressed: () => Navigator.pop(c, {
                'title': title.trim(),
                'category': category.trim(),
                'visibility': visibility,
              }),
              child: const Text('Tạo'),
            ),
          ],
        ),
      ),
    );
    if (r == null) return;
    if (r['title'] == '' || r['category'] == '') {
      throw const ApiError('Nhập tên và nhóm tài liệu.');
    }
    await api.request('/documents', r);
    reload();
  });
  Future<void> uploadWord(Json doc) => run(() async {
    final f = await FilePicker.pickFile(
      type: FileType.custom,
      allowedExtensions: ['docx'],
    );
    if (f == null || !mounted) return;
    final draft = await api.upload('/documents/${doc['id']}/versions', f);
    if (!mounted) return;
    await preview(doc, draft);
  });
  Future<void> deleteDoc(Json doc) => run(() async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (c) => AlertDialog(
        title: const Text('Xóa tài liệu?'),
        content: Text(
          'Xóa “${doc['title']}” cùng mọi phiên bản và embedding của tài liệu. Thao tác này không thể hoàn tác.',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(c, false),
            child: const Text('Hủy'),
          ),
          FilledButton(
            style: FilledButton.styleFrom(
              backgroundColor: Theme.of(c).colorScheme.error,
            ),
            onPressed: () => Navigator.pop(c, true),
            child: const Text('Xóa tài liệu'),
          ),
        ],
      ),
    );
    if (confirmed != true || !mounted) return;
    await Session.api('${api.root}/documents/${doc['id']}', null, 'DELETE');
    if (!mounted) return;
    reload();
    ScaffoldMessenger.of(
      context,
    ).showSnackBar(const SnackBar(content: Text('Đã xóa tài liệu.')));
  });
  Future<void> history(Json doc) => run(() async {
    final path = '/documents/${doc['id']}/versions';
    int page = 0;
    var versions = api.request('$path?page=$page');
    final v = await showDialog<Json>(
      context: context,
      builder: (c) => StatefulBuilder(
        builder: (c, setLocal) => AlertDialog(
          title: Text('${doc['title']}'),
          content: FutureBuilder<dynamic>(
            future: versions,
            builder: (_, snapshot) {
              void move(int next) => setLocal(() {
                page = next;
                versions = api.request('$path?page=$page');
              });
              if (snapshot.connectionState == ConnectionState.waiting) {
                return const SizedBox(
                  height: 48,
                  child: Center(child: CircularProgressIndicator()),
                );
              }
              if (snapshot.hasError) {
                return TextButton(
                  onPressed: () => move(page),
                  child: const Text('Không tải được lịch sử. Thử lại'),
                );
              }
              final all = _list(snapshot.data);
              return SizedBox(
                width: 480,
                child: SingleChildScrollView(
                  child: Column(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      if (all.isEmpty) const Text('Chưa có phiên bản.'),
                      for (final v in all)
                        ListTile(
                          title: Text(
                            'v${v['version_no']} · ${_status(v['status'])}',
                          ),
                          subtitle: Text('${v['source_filename']}'),
                          onTap: () => Navigator.pop(c, _json(v)),
                        ),
                      HistoryPageButtons(
                        page: page,
                        hasNext: all.length == historyPageSize,
                        onPage: move,
                      ),
                    ],
                  ),
                ),
              );
            },
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(c),
              child: const Text('Đóng'),
            ),
          ],
        ),
      ),
    );
    if (v == null || !mounted) return;
    final full = _json(await api.request('$path/${v['id']}'));
    await preview(doc, full);
  });
  Future<void> preview(Json doc, Json draft) async {
    if (!mounted) return;
    final publish = await showDialog<bool>(
      context: context,
      builder: (c) => AlertDialog(
        title: Text(
          '${doc['title']} · v${draft['version_no']} · ${_status(draft['status'])}',
        ),
        content: SizedBox(
          width: 560,
          child: SingleChildScrollView(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                if (draft['failure_code'] != null)
                  Text('Lỗi: ${draft['failure_code']}'),
                for (final w in _list(draft['warnings'])) Text('Cảnh báo: $w'),
                for (final s in _list(draft['sections'])) ...[
                  Text(
                    '${s['path']}',
                    style: const TextStyle(fontWeight: FontWeight.bold),
                  ),
                  Text('${s['text']}'),
                  const SizedBox(height: 10),
                ],
              ],
            ),
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(c),
            child: const Text('Đóng'),
          ),
          if (draft['status'] == 'draft' || draft['status'] == 'failed')
            FilledButton(
              onPressed: () => Navigator.pop(c, true),
              child: Text(draft['status'] == 'failed' ? 'Thử lại' : 'Công bố'),
            ),
        ],
      ),
    );
    if (publish != true) return;
    final path = '/documents/${doc['id']}/versions/${draft['id']}';
    var r = await api.request('$path/publish', {});
    for (
      var attempt = 0;
      attempt < 5 && mounted && r['status'] == 'indexing';
      attempt++
    ) {
      await Future<void>.delayed(const Duration(seconds: 2));
      if (!mounted) return;
      r = await api.request(path);
    }
    if (mounted) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            '${_status(r['status'])}. Mở lại lịch sử để xem hoặc thử lại.',
          ),
        ),
      );
    }
    reload();
  }

  DateTime priceToday() {
    final vn = DateTime.now().toUtc().add(const Duration(hours: 7));
    return DateTime(vn.year, vn.month, vn.day);
  }

  String priceDateKey(DateTime date) => date.toIso8601String().substring(0, 10);

  Future<DateTime?> pickEffectiveDate({
    required String filename,
    DateTime? initial,
    bool editing = false,
  }) {
    final today = priceToday();
    var effectiveDate = initial == null || initial.isBefore(today)
        ? today
        : initial;
    final defaultLastDay = DateTime(today.year + 2, 12, 31);
    final lastDay = effectiveDate.isAfter(defaultLastDay)
        ? effectiveDate
        : defaultLastDay;
    return showDialog<DateTime>(
      context: context,
      builder: (c) => StatefulBuilder(
        builder: (c, setLocal) => AlertDialog(
          title: Text(editing ? 'Sửa ngày hiệu lực' : 'Nhập bảng giá'),
          content: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(filename),
              const SizedBox(height: 8),
              Text(
                'Hiệu lực từ ${_day(priceDateKey(effectiveDate))} (giờ Việt Nam)',
              ),
              TextButton.icon(
                label: const Text('Đổi ngày hiệu lực'),
                icon: const Icon(Icons.calendar_today_outlined),
                onPressed: () async {
                  final selected = await showDatePicker(
                    context: c,
                    helpText: 'Chọn ngày hiệu lực',
                    cancelText: 'Hủy',
                    confirmText: 'Chọn ngày',
                    firstDate: today,
                    lastDate: lastDay,
                    initialDate: effectiveDate,
                  );
                  if (selected != null && c.mounted) {
                    setLocal(() => effectiveDate = selected);
                  }
                },
              ),
            ],
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(c),
              child: const Text('Hủy'),
            ),
            FilledButton(
              onPressed: () => Navigator.pop(c, effectiveDate),
              child: Text(editing ? 'Lưu ngày hiệu lực' : 'Xem trước'),
            ),
          ],
        ),
      ),
    );
  }

  Future<void> excel(Json group) => run(() async {
    final f = await FilePicker.pickFile(
      type: FileType.custom,
      allowedExtensions: ['xlsx'],
    );
    if (f == null || !mounted) return;
    final when = await pickEffectiveDate(filename: f.name);
    if (when == null || !mounted) return;
    final x = await api.upload('/price-groups/${group['id']}/imports', f, {
      'effectiveFrom': priceDateKey(when),
    });
    importPage = 0;
    reload();
    await importPreview(x);
  });

  bool isScheduledPrice(Json item) =>
      item['status'] == 'applied' &&
      (DateTime.tryParse('${item['effective_from']}')?.isAfter(priceToday()) ??
          false);

  bool canEditPriceDate(Json item) =>
      item['status'] == 'preview' || isScheduledPrice(item);

  Future<void> editPriceDate(Json batch) async {
    final when = await pickEffectiveDate(
      filename: '${batch['source_filename']}',
      initial: DateTime.tryParse('${batch['effective_from']}'),
      editing: true,
    );
    if (when == null || !mounted) return;
    final updated = _json(
      await api.request('/price-imports/${batch['id']}', {
        'effectiveFrom': priceDateKey(when),
        'expectedEffectiveFrom': batch['effective_from'],
      }, 'PATCH'),
    );
    reload();
    await importPreview(updated);
  }

  Future<void> movePriceImport(Json batch) => run(() async {
    final groups = _list(await api.request('/price-groups'));
    if (!mounted) return;
    final selected = (batch['group_id'] as String?) ?? '';
    var destination = groups.any((group) => group['id'] == selected)
        ? selected
        : '';
    final groupId = await showDialog<String>(
      context: context,
      builder: (c) => StatefulBuilder(
        builder: (c, setLocal) => AlertDialog(
          title: const Text('Chuyển mục bảng giá'),
          content: SizedBox(
            width: 360,
            child: DropdownButtonFormField<String>(
              initialValue: destination,
              isExpanded: true,
              decoration: const InputDecoration(labelText: 'Mục bảng giá'),
              items: [
                const DropdownMenuItem(value: '', child: Text('Ngoài mục')),
                for (final group in groups)
                  DropdownMenuItem(
                    value: group['id'] as String,
                    child: Text(
                      '${group['title']}',
                      overflow: TextOverflow.ellipsis,
                    ),
                  ),
              ],
              onChanged: (value) => setLocal(() => destination = value!),
            ),
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(c),
              child: const Text('Hủy'),
            ),
            FilledButton(
              onPressed: selected == destination
                  ? null
                  : () => Navigator.pop(c, destination),
              child: const Text('Chuyển'),
            ),
          ],
        ),
      ),
    );
    if (groupId == null || !mounted) return;
    await api.request('/price-imports/${batch['id']}/group', {
      'groupId': groupId.isEmpty ? null : groupId,
    }, 'PATCH');
    importPage = 0;
    reload();
  });

  Future<void> deletePriceImport(Json batch) async {
    final filename = batch['source_filename'];
    final preview = batch['status'] == 'preview';
    final scheduled = isScheduledPrice(batch);
    final confirmed = await confirmPriceDeletion(
      'Xóa đợt nhập?',
      preview
          ? 'Xóa bản xem trước “$filename”.'
          : scheduled
          ? 'Hủy lịch áp dụng “$filename”. Các mức giá trước đó sẽ tiếp tục '
                'có hiệu lực đến lần cập nhật kế tiếp.'
          : 'Ngừng dùng các mức giá đang có hiệu lực từ “$filename” kể từ '
                'hôm nay. Giá của những ngày trước vẫn tra cứu được.',
    );
    if (!confirmed || !mounted) return;
    await api.request('/price-imports/${batch['id']}', {
      'expectedStatus': batch['status'],
      'expectedEffectiveFrom': batch['effective_from'],
      'expectedScheduled': scheduled,
    }, 'DELETE');
    importPage = 0;
    reload();
  }

  Future<void> openPriceImport(Json item) => run(() async {
    final batch = _json(await api.request('/price-imports/${item['id']}'));
    await importPreview(batch);
  });

  Future<void> importPreview(Json x) async {
    if (!mounted) return;
    final errors = _list(x['errors']), rows = _list(x['rows']);
    final action = await showDialog<String>(
      context: context,
      builder: (c) => AlertDialog(
        title: Text('Bảng giá · ${_day(x['effective_from'])}'),
        content: SizedBox(
          width: 580,
          child: SingleChildScrollView(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  '${x['source_filename']} · ${_status(x['status'])} · ${rows.length} dòng, ${errors.length} lỗi',
                ),
                if (x['status'] == 'applied') ...[
                  const SizedBox(height: 8),
                  Text(
                    _appliedInfo(x),
                    style: const TextStyle(
                      color: AppColors.deep,
                      fontWeight: FontWeight.w600,
                    ),
                  ),
                  if (x['applied_by_email'] != null)
                    Text('${x['applied_by_email']}'),
                ],
                for (final e in errors)
                  Text('Dòng ${e['row']}: ${e['message']}'),
                for (final p in rows)
                  ListTile(
                    title: Text('Dòng ${p['row']} · ${_combination(p)}'),
                    subtitle: Text(
                      p['grade'] == _packageGrade
                          ? '${_status(p['change'])}: trọn gói ${_price(p['baseline']?['partVnd'])} → ${_price(p['partVnd'])}'
                          : '${_status(p['change'])}: linh kiện ${_price(p['baseline']?['partVnd'])} → ${_price(p['partVnd'])}; công ${_price(p['baseline']?['laborVnd'])} → ${_price(p['laborVnd'])}',
                    ),
                  ),
              ],
            ),
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(c),
            child: const Text('Đóng'),
          ),
          if (canEditPriceDate(x))
            TextButton(
              onPressed: () => Navigator.pop(c, 'edit'),
              child: const Text('Sửa ngày hiệu lực'),
            ),
          TextButton(
            onPressed: () => Navigator.pop(c, 'delete'),
            child: const Text('Xóa đợt nhập'),
          ),
          if (x['status'] == 'preview' && errors.isEmpty && rows.isNotEmpty)
            FilledButton(
              onPressed: () => Navigator.pop(c, 'apply'),
              child: const Text('Áp dụng bảng giá'),
            ),
        ],
      ),
    );
    if (!mounted) return;
    if (action == 'edit') return editPriceDate(x);
    if (action == 'delete') return deletePriceImport(x);
    if (action != 'apply') return;
    final result = await api.request('/price-imports/${x['id']}/apply', {
      'expectedEffectiveFrom': x['effective_from'],
    });
    if (mounted) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Đã áp dụng ${result['changed']} dòng giá.')),
      );
    }
    reload();
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(
      title: const Text('Quản lý nguồn'),
      actions: [
        IconButton(
          onPressed: busy ? null : reload,
          tooltip: 'Làm mới',
          icon: const Icon(Icons.refresh),
        ),
      ],
    ),
    body: FutureBuilder<List<dynamic>>(
      future: lists,
      builder: (_, s) => ListView(
        padding: const EdgeInsets.all(16),
        children: [
          SegmentedButton<bool>(
            segments: const [
              ButtonSegment(value: false, label: Text('Tài liệu Word')),
              ButtonSegment(value: true, label: Text('Bảng giá')),
            ],
            selected: {pricesSelected},
            onSelectionChanged: busy
                ? null
                : (value) {
                    setState(() => pricesSelected = value.single);
                  },
          ),
          const SizedBox(height: 16),
          if (busy || s.connectionState == ConnectionState.waiting)
            const LinearProgressIndicator(),
          if (error != null) Text(error!),
          if (s.hasError) Text('Không tải được danh sách: ${s.error}'),
          Wrap(
            spacing: 12,
            runSpacing: 12,
            children: [
              if (pricesSelected && priceGroup == null) ...[
                FilledButton(
                  onPressed: busy ? null : () => namePriceGroup(),
                  child: const Text('Tạo mục bảng giá'),
                ),
              ] else if (pricesSelected) ...[
                TextButton.icon(
                  onPressed: busy ? null : () => showPriceGroup(null),
                  icon: const Icon(Icons.arrow_back),
                  label: const Text('Các mục bảng giá'),
                ),
                FilledButton(
                  onPressed: busy ? null : () => excel(priceGroup!),
                  child: const Text('Nhập Excel'),
                ),
              ] else
                FilledButton(
                  onPressed: busy ? null : newDoc,
                  child: const Text('Tạo tài liệu'),
                ),
            ],
          ),
          const SizedBox(height: 16),
          if (!pricesSelected)
            for (final d in _list(s.data?[0]))
              ListTile(
                title: Text('${d['title']}'),
                subtitle: Text(
                  d['visibility'] == 'owner_only'
                      ? 'Chỉ chủ cửa hàng'
                      : 'Chủ và nhân viên',
                ),
                onTap: busy ? null : () => history(_json(d)),
                trailing: Row(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    IconButton(
                      onPressed: busy ? null : () => uploadWord(_json(d)),
                      tooltip: 'Tải phiên bản Word',
                      icon: const Icon(Icons.upload_file),
                    ),
                    PopupMenuButton<String>(
                      enabled: !busy,
                      tooltip: 'Thao tác tài liệu',
                      onSelected: (_) => deleteDoc(_json(d)),
                      itemBuilder: (_) => const [
                        PopupMenuItem(
                          value: 'delete',
                          child: Text('Xóa tài liệu'),
                        ),
                      ],
                    ),
                  ],
                ),
              ),
          if (pricesSelected) ...[
            if (priceGroup == null && s.connectionState == ConnectionState.done)
              for (final group in _list(s.data?[2]))
                ListTile(
                  leading: const Icon(Icons.folder_outlined),
                  title: Text('${group['title']}'),
                  onTap: busy ? null : () => showPriceGroup(_json(group)),
                  trailing: PopupMenuButton<String>(
                    enabled: !busy,
                    tooltip: 'Thao tác mục bảng giá',
                    onSelected: (action) => action == 'rename'
                        ? namePriceGroup(_json(group))
                        : deletePriceGroup(_json(group)),
                    itemBuilder: (_) => const [
                      PopupMenuItem(
                        value: 'rename',
                        child: Text('Đổi tên mục'),
                      ),
                      PopupMenuItem(value: 'delete', child: Text('Xóa mục')),
                    ],
                  ),
                ),
            Text(
              priceGroup == null
                  ? 'Lịch sử nhập ngoài mục'
                  : '${priceGroup!['title']}',
              style: Theme.of(context).textTheme.titleMedium,
            ),
            if (s.hasData &&
                s.connectionState == ConnectionState.done &&
                _list(s.data?[1]).isEmpty)
              const Padding(
                padding: EdgeInsets.symmetric(vertical: 12),
                child: Text('Trang này chưa có đợt nhập bảng giá.'),
              ),
            if (s.connectionState == ConnectionState.done)
              for (final i in _list(s.data?[1]))
                ListTile(
                  title: Text(
                    '${i['source_filename']} · Hiệu lực từ ${_day(i['effective_from'])}',
                  ),
                  subtitle: Text(
                    i['status'] == 'applied'
                        ? 'Đã áp dụng · ${_appliedInfo(i)}'
                        : _status(i['status']),
                  ),
                  onTap: busy ? null : () => openPriceImport(_json(i)),
                  trailing: PopupMenuButton<String>(
                    enabled: !busy,
                    tooltip: 'Thao tác đợt nhập Excel',
                    onSelected: (action) {
                      final batch = _json(i);
                      switch (action) {
                        case 'edit':
                          run(() => editPriceDate(batch));
                        case 'move':
                          movePriceImport(batch);
                        case 'delete':
                          run(() => deletePriceImport(batch));
                      }
                    },
                    itemBuilder: (_) => [
                      if (canEditPriceDate(_json(i)))
                        const PopupMenuItem(
                          value: 'edit',
                          child: Text('Sửa ngày hiệu lực'),
                        ),
                      const PopupMenuItem(
                        value: 'move',
                        child: Text('Chuyển mục'),
                      ),
                      const PopupMenuItem(
                        value: 'delete',
                        child: Text('Xóa đợt nhập'),
                      ),
                    ],
                  ),
                ),
            HistoryPageButtons(
              page: importPage,
              hasNext:
                  s.connectionState == ConnectionState.done &&
                  _list(s.data?[1]).length == historyPageSize,
              onPage: (page) {
                importPage = page;
                reload();
              },
            ),
          ],
        ],
      ),
    ),
  );
}
