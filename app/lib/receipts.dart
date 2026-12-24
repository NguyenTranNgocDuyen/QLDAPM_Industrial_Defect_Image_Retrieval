part of 'workspace.dart';

const _receiptStates = {
  'in_progress': 'Đang xử lý',
  'unassigned': 'Chưa giao',
  'completed': 'Hoàn thành',
};

const _intakeConclusions = {
  'no_defect': 'Chưa thấy lỗi ngoại quan',
  'defect': 'Có lỗi ngoại quan',
  'inconclusive': 'Chưa đủ cơ sở kết luận',
};

String _receiptCode(Json receipt) =>
    (receipt['id'] as String).split('-').first.toUpperCase();

class _ReceiptList extends StatefulWidget {
  final Object refreshToken;
  final Json initial;
  final bool staff;
  final bool owner;
  final String initialScope;
  final String? initialAssignee;
  final String? initialAssigneeName;
  final Future<void> Function(Widget) open;
  const _ReceiptList({
    required this.refreshToken,
    required this.initial,
    required this.staff,
    required this.owner,
    required this.initialScope,
    required this.initialAssignee,
    required this.initialAssigneeName,
    required this.open,
  });

  @override
  State<_ReceiptList> createState() => _ReceiptListState();
}

class _ReceiptListState extends State<_ReceiptList> {
  final search = TextEditingController();
  String query = '';
  late String scope;
  String? assignee;
  List<Json> items = [];
  late int? next;
  String? error;
  bool loading = false;
  int request = 0;

  @override
  void initState() {
    super.initState();
    scope = widget.initialScope;
    assignee = widget.initialAssignee;
    if (scope == 'all') {
      applyPage(widget.initial);
    } else {
      load();
    }
  }

  void applyPage(Json page, {bool more = false}) {
    items = [if (more) ...items, ...(page['items'] as List).cast<Json>()];
    next = page['next'];
  }

  @override
  void didUpdateWidget(_ReceiptList old) {
    super.didUpdateWidget(old);
    if (old.refreshToken != widget.refreshToken) {
      if (query.isEmpty && scope == 'all') {
        request++;
        loading = false;
        error = null;
        applyPage(widget.initial);
      } else {
        load();
      }
    }
  }

  @override
  void dispose() {
    search.dispose();
    super.dispose();
  }

  Future<void> load({bool more = false}) async {
    final current = ++request;
    setState(() {
      loading = true;
      error = null;
      if (!more) {
        items = [];
        next = null;
      }
    });
    try {
      final Json data = await Session.api(
        Uri(
          path: '/receipts',
          queryParameters: {
            if (scope != 'all') 'scope': scope,
            'assignee': ?assignee,
            'search': query,
            'page': '${more ? next : 0}',
          },
        ).toString(),
      );
      if (mounted && request == current) {
        setState(() => applyPage(data, more: more));
      }
    } catch (e) {
      if (mounted && request == current) setState(() => error = '$e');
    } finally {
      if (mounted && request == current) setState(() => loading = false);
    }
  }

  void find() {
    query = search.text.trim();
    load();
  }

  Widget scopeChip(String value, String label) => ChoiceChip(
    label: Text(label),
    selected: scope == value && assignee == null,
    onSelected: (_) {
      if (scope == value && assignee == null) return;
      scope = value;
      assignee = null;
      load();
    },
  );

  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.stretch,
    children: [
      if (widget.staff) ...[
        Align(
          alignment: Alignment.centerLeft,
          child: FilledButton.icon(
            onPressed: () => widget.open(const _ReceiptForm()),
            icon: const Icon(Icons.add),
            label: const Text('Tiếp nhận thiết bị'),
          ),
        ),
        gap,
      ],
      Wrap(
        spacing: 8,
        children: [
          scopeChip('all', 'Tất cả'),
          if (widget.owner)
            scopeChip('processing', 'Đang xử lý')
          else
            scopeChip('mine', 'Công việc của tôi'),
          scopeChip('unassigned', 'Chưa giao'),
        ],
      ),
      Row(
        children: [
          Flexible(child: scopeChip('completed', 'Đã hoàn thành')),
          if (!widget.owner || scope == 'work') ...[
            const SizedBox(width: 8),
            Flexible(child: scopeChip('work', 'Tất cả công việc')),
          ],
        ],
      ),
      if (assignee != null && widget.initialAssigneeName != null)
        Text('Phụ trách: ${widget.initialAssigneeName}', style: note),
      gap,
      TextField(
        controller: search,
        textInputAction: TextInputAction.search,
        onSubmitted: (_) => find(),
        decoration: InputDecoration(
          labelText: 'Mã phiếu, thiết bị hoặc người tiếp nhận',
          suffixIcon: IconButton(
            tooltip: 'Tìm phiếu',
            onPressed: find,
            icon: const Icon(Icons.search),
          ),
        ),
      ),
      gap,
      if (loading) const LinearProgressIndicator(),
      if (error != null) Text(error!),
      if (!loading && error == null && items.isEmpty)
        const Text('Không có phiếu tiếp nhận.'),
      for (final receipt in items)
        _ReceiptTile(receipt: receipt, open: widget.open),
      if (next != null)
        TextButton(
          onPressed: loading ? null : () => load(more: true),
          child: const Text('Xem thêm phiếu'),
        ),
    ],
  );
}

class _ReceiptTile extends StatelessWidget {
  final Json receipt;
  final Future<void> Function(Widget) open;
  const _ReceiptTile({required this.receipt, required this.open});

  @override
  Widget build(BuildContext context) => Card(
    child: ListTile(
      leading: badge(
        receipt['kind'] == 'phone' ? Icons.smartphone : Icons.keyboard_outlined,
      ),
      title: Text(receipt['device']),
      subtitle: Text(
        "${_receiptCode(receipt)} · ${receipt['author']} · ${_taskTime(_vnTime(receipt['created']))}\n"
        "${_intakeConclusions[receipt['conclusion']]}"
        "${_receiptStates.containsKey(receipt['work_status']) ? '\n${_receiptStates[receipt['work_status']]}' : ''}"
        "${receipt['assignee_name'] == null ? '' : ' · ${receipt['assignee_name']}'}",
      ),
      trailing: const Icon(Icons.chevron_right),
      onTap: () => open(_ReceiptDetail(id: receipt['id'])),
    ),
  );
}

class _ReceiptForm extends StatefulWidget {
  const _ReceiptForm();

  @override
  State<_ReceiptForm> createState() => _ReceiptFormState();
}

class _ReceiptFormState extends State<_ReceiptForm> {
  final form = GlobalKey<FormState>();
  final customerName = TextEditingController(),
      customerPhone = TextEditingController(),
      device = TextEditingController(),
      issue = TextEditingController(),
      observation = TextEditingController();
  String id = newRequestId(), kind = 'phone';
  String? conclusion, error;
  List<Json> images = [];
  bool saving = false;

  @override
  void dispose() {
    customerName.dispose();
    customerPhone.dispose();
    device.dispose();
    issue.dispose();
    observation.dispose();
    super.dispose();
  }

  Future<void> capture() async {
    FocusScope.of(context).unfocus();
    final name = device.text.trim();
    final captureName = name.isEmpty ? _kinds[kind]! : name;
    final result = await Navigator.of(context).push<List<Json>>(
      MaterialPageRoute(
        builder: (_) => kind == 'phone'
            ? CaptureScreen(intake: true, deviceName: captureName)
            : KeyboardCaptureScreen(intake: true, deviceName: captureName),
      ),
    );
    if (!mounted || result == null) return;
    setState(() {
      images = result;
      error = null;
      conclusion = null;
      id = newRequestId();
    });
  }

  Future<void> save() async {
    if (saving) return;
    if (!form.currentState!.validate()) return;
    if (images.isEmpty) {
      setState(() => error = 'Chụp hoặc chọn đủ ảnh trước khi lưu phiếu.');
      return;
    }
    setState(() {
      saving = true;
      error = null;
    });
    try {
      final Json receipt = await Session.api('/receipts', {
        'id': id,
        'customerName': customerName.text.trim(),
        'customerPhone': customerPhone.text.trim(),
        'device': device.text.trim(),
        'reportedIssue': issue.text.trim(),
        'kind': kind,
        'imageIds': images.map(_imageId).toList(),
        'conclusion': conclusion,
        'note': observation.text.trim(),
      });
      if (!mounted) return;
      await Navigator.of(context).push(
        MaterialPageRoute(builder: (_) => _ReceiptDetail(id: receipt['id'])),
      );
      if (mounted) Navigator.of(context).pop();
    } catch (e) {
      if (mounted) {
        setState(() {
          saving = false;
          error = '$e';
        });
      }
    }
  }

  Widget field(
    String label,
    TextEditingController controller,
    int max, {
    TextInputType? keyboardType,
    String? Function(String)? validate,
    bool isRequired = true,
  }) => TextFormField(
    controller: controller,
    keyboardType: keyboardType,
    enabled: !saving,
    maxLength: max,
    decoration: InputDecoration(labelText: label, counterText: ''),
    validator: (value) {
      final text = (value ?? '').trim();
      if (validate != null) return validate(text);
      return isRequired && text.isEmpty ? 'Trường này cần được điền.' : null;
    },
  );

  @override
  Widget build(BuildContext context) => PopScope(
    canPop: !saving,
    child: Scaffold(
      appBar: AppBar(title: const Text('Tiếp nhận thiết bị')),
      body: Center(
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 740),
          child: Form(
            key: form,
            child: ListView(
              padding: const EdgeInsets.all(18),
              children: [
                DropdownButtonFormField<String>(
                  initialValue: kind,
                  decoration: const InputDecoration(labelText: 'Loại thiết bị'),
                  items: [
                    for (final entry in _kinds.entries)
                      DropdownMenuItem(
                        value: entry.key,
                        child: Text(entry.value),
                      ),
                  ],
                  onChanged: saving
                      ? null
                      : (value) {
                          if (value == null || value == kind) return;
                          setState(() {
                            kind = value;
                            images = [];
                            conclusion = null;
                            id = newRequestId();
                            error = null;
                          });
                        },
                ),
                gap,
                panel([
                  const Text('Ảnh hiện trạng', style: titleStyle),
                  small,
                  Text(
                    kind == 'phone'
                        ? 'Chụp mặt trước và mặt sau trong cùng phiên.'
                        : 'Chụp một ảnh thấy toàn bộ bàn phím.',
                    style: note,
                  ),
                  if (images.isNotEmpty)
                    Text('Đã có ${images.length} ảnh.', style: note),
                  small,
                  OutlinedButton.icon(
                    onPressed: saving ? null : capture,
                    icon: const Icon(Icons.add_a_photo_outlined),
                    label: Text(
                      images.isEmpty
                          ? 'Chụp hoặc chọn ảnh'
                          : 'Chụp lại hoặc đổi ảnh',
                    ),
                  ),
                ]),
                gap,
                const Text(
                  'Thông tin khách hàng và thiết bị',
                  style: titleStyle,
                ),
                small,
                field('Tên khách hàng', customerName, 120),
                gap,
                field(
                  'Số điện thoại khách',
                  customerPhone,
                  32,
                  keyboardType: TextInputType.phone,
                  validate: (text) =>
                      RegExp(
                        r'^\+?[0-9]{7,15}$',
                      ).hasMatch(text.replaceAll(RegExp(r'[ ().-]'), ''))
                      ? null
                      : 'Số điện thoại không hợp lệ',
                ),
                gap,
                field('Tên thiết bị', device, 160),
                gap,
                field('Vấn đề khách báo', issue, 1000),
                gap,
                if (images.isNotEmpty) ...[
                  panel([
                    const Text('Đánh giá sơ bộ của AI', style: titleStyle),
                    for (final result in images)
                      _IntakePhoto(
                        id: _imageId(result),
                        kind: kind,
                        result: result,
                      ),
                  ]),
                  gap,
                ],
                DropdownButtonFormField<String>(
                  key: ValueKey(id),
                  decoration: const InputDecoration(
                    labelText: 'Xác nhận ngoại quan',
                  ),
                  isExpanded: true,
                  items: [
                    for (final entry in _intakeConclusions.entries)
                      DropdownMenuItem(
                        value: entry.key,
                        child: Text(entry.value),
                      ),
                  ],
                  onChanged: saving ? null : (value) => conclusion = value,
                  validator: (value) => value == null
                      ? 'Chọn kết luận sau khi kiểm tra thiết bị.'
                      : null,
                ),
                gap,
                field(
                  'Ghi chú ngoại quan',
                  observation,
                  1500,
                  isRequired: false,
                ),
                if (error != null) ...[
                  gap,
                  Text(error!, style: const TextStyle(color: Colors.red)),
                ],
                gap,
                FilledButton(
                  onPressed: saving ? null : save,
                  child: Text(saving ? 'Đang lưu…' : 'Lưu phiếu tiếp nhận'),
                ),
              ],
            ),
          ),
        ),
      ),
    ),
  );
}

String _imageId(Json result) =>
    (result['scanId'] ?? result['inspectionId']) as String;

class _IntakePhoto extends StatelessWidget {
  final String id, kind;
  final Json result;
  const _IntakePhoto({
    required this.id,
    required this.kind,
    required this.result,
  });

  @override
  Widget build(BuildContext context) {
    final image = '$endpoint/api/receipts/photos/$id';
    final label = kind == 'keyboard'
        ? 'Ảnh bàn phím'
        : result['surface'] == 'front'
        ? 'Mặt trước'
        : 'Mặt sau';
    final unavailable = result['status'] == 'processing_error';
    final reasons = result['summary']?['reasons'];
    final errorCodes =
        unavailable &&
            result['analysis']?['provider'] == 'gemini' &&
            reasons is List
        ? KeyboardInspectionResult.geminiErrorCodes(reasons.whereType<String>())
        : const <String>[];
    final review =
        result['status'] == 'insufficient_evidence' ||
        result['severity']?['needs_review'] == true ||
        result['summary']?['needsReview'] == true;
    return ListTile(
      contentPadding: EdgeInsets.zero,
      title: Text(label),
      subtitle: Text(
        unavailable
            ? [
                'AI chưa phân tích được. Kiểm tra thủ công.',
                ...errorCodes,
              ].join('\n')
            : review
            ? 'AI đề nghị kiểm tra lại'
            : result['hasDefect'] == true
            ? 'AI ghi nhận dấu hiệu lỗi'
            : 'AI chưa ghi nhận dấu hiệu lỗi',
      ),
      leading: SizedBox(
        width: 52,
        height: 52,
        child: Image.network(
          image,
          headers: Session.headers(image),
          fit: BoxFit.cover,
          errorBuilder: (_, _, _) =>
              const Icon(Icons.image_not_supported_outlined),
        ),
      ),
      trailing: IconButton(
        tooltip: 'Xem ảnh gốc $label',
        icon: const Icon(Icons.zoom_in),
        onPressed: () => Navigator.of(context).push(
          MaterialPageRoute(
            builder: (_) => Scaffold(
              appBar: AppBar(title: Text(label)),
              body: Center(
                child: InteractiveViewer(
                  child: Image.network(
                    image,
                    headers: Session.headers(image),
                    errorBuilder: (_, _, _) =>
                        const Text('Không tải được ảnh gốc.'),
                  ),
                ),
              ),
            ),
          ),
        ),
      ),
      onTap: unavailable
          ? null
          : () => Navigator.of(context).push(
              MaterialPageRoute(
                builder: (_) => kind == 'phone'
                    ? ResultScreen(
                        deviceName: result['deviceInfo'] ?? 'Điện thoại',
                        singleScanResult: result,
                      )
                    : KeyboardResultScreen(
                        result: KeyboardInspectionResult.fromJson(result),
                      ),
              ),
            ),
    );
  }
}

class _ReceiptDetail extends StatefulWidget {
  final String id;
  const _ReceiptDetail({required this.id});

  @override
  State<_ReceiptDetail> createState() => _ReceiptDetailState();
}

class _ReceiptDetailState extends State<_ReceiptDetail> {
  late Future<dynamic> data = read();
  Future<dynamic> read() => Session.api('/receipts/${widget.id}');
  bool busy = false;

  void reloadDetail() {
    final next = read();
    setState(() {
      data = next;
    });
  }

  Future<String?> chooseAssignee(String store) async {
    final List members = await Session.api('/stores/$store/members');
    if (!mounted) return null;
    final staff = members.cast<Json>().where(
      (m) => m['role'] == 'staff' && m['active'] == true,
    );
    return showDialog<String>(
      context: context,
      builder: (ctx) => SimpleDialog(
        title: const Text('Giao phiếu cho nhân viên'),
        children: [
          if (staff.isEmpty)
            const Padding(
              padding: EdgeInsets.all(20),
              child: Text('Cửa hàng chưa có nhân viên đang hoạt động.'),
            ),
          for (final person in staff)
            ListTile(
              title: Text(person['name']),
              subtitle: Text(person['email']),
              onTap: () => Navigator.pop(ctx, person['account'] as String),
            ),
          TextButton(
            onPressed: () => Navigator.pop(ctx),
            child: const Text('Hủy'),
          ),
        ],
      ),
    );
  }

  Future<String?> confirmWork(bool returning) {
    String reason = '';
    return showDialog<String>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, refresh) => AlertDialog(
          title: Text(returning ? 'Trả lại công việc' : 'Xác nhận hoàn thành'),
          content: returning
              ? TextField(
                  autofocus: true,
                  maxLength: 500,
                  decoration: const InputDecoration(labelText: 'Lý do trả lại'),
                  onChanged: (value) => refresh(() => reason = value.trim()),
                )
              : const Text('Đánh dấu phiếu này đã hoàn thành?'),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(ctx),
              child: const Text('Hủy'),
            ),
            FilledButton(
              onPressed: returning && reason.isEmpty
                  ? null
                  : () => Navigator.pop(ctx, reason),
              child: Text(returning ? 'Trả lại' : 'Hoàn thành'),
            ),
          ],
        ),
      ),
    );
  }

  Future<void> updateWork(Json receipt, String action) async {
    if (busy) return;
    setState(() => busy = true);
    try {
      final value = switch (action) {
        'assign' => await chooseAssignee(receipt['assignmentStore']),
        'claim' => '',
        _ => await confirmWork(action == 'return'),
      };
      if (value == null || !mounted) return;
      await Session.api('/receipts/${widget.id}/work', {
        'action': action,
        'version': receipt['work_version'],
        if (action == 'assign') 'assignee': value,
        if (action == 'return') 'reason': value,
      });
      if (mounted) {
        reloadDetail();
        final confirmation = switch (action) {
          'assign' => 'Đã giao phiếu và thông báo cho nhân viên.',
          'claim' => 'Đã nhận việc. Phiếu nằm trong Công việc của tôi.',
          _ => null,
        };
        if (confirmation != null) {
          ScaffoldMessenger.of(
            context,
          ).showSnackBar(SnackBar(content: Text(confirmation)));
        }
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text('$e')));
        reloadDetail();
      }
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  Widget workPanel(Json receipt) => panel([
    Text(_receiptStates[receipt['work_status']]!, style: titleStyle),
    if (receipt['assignee_name'] != null)
      Text("Phụ trách · ${receipt['assignee_name']}"),
    if (receipt['canWork'] == true)
      Wrap(
        spacing: 8,
        children: [
          FilledButton(
            onPressed: busy ? null : () => updateWork(receipt, 'complete'),
            child: const Text('Đánh dấu hoàn thành'),
          ),
          OutlinedButton(
            onPressed: busy ? null : () => updateWork(receipt, 'return'),
            child: const Text('Trả lại công việc'),
          ),
        ],
      ),
    if (receipt['canClaim'] == true)
      FilledButton.icon(
        onPressed: busy ? null : () => updateWork(receipt, 'claim'),
        icon: const Icon(Icons.assignment_ind_outlined),
        label: const Text('Nhận việc'),
      ),
    if (receipt['assignmentStore'] != null)
      FilledButton(
        onPressed: busy ? null : () => updateWork(receipt, 'assign'),
        child: const Text('Giao việc'),
      ),
    for (final event in (receipt['history'] as List? ?? []).cast<Json>())
      ListTile(
        contentPadding: EdgeInsets.zero,
        title: Text(switch (event['action']) {
          'return' => "Trả lại · ${event['reason']}",
          'assign' => "Giao cho ${event['assigned_name']}",
          'claim' => 'Tự nhận việc',
          _ => 'Đã hoàn thành',
        }),
        subtitle: Text(
          "${event['actor_name']} · ${_taskTime(_vnTime(event['created']))}",
        ),
      ),
  ]);

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('Chi tiết phiếu tiếp nhận')),
    body: FutureBuilder(
      future: data,
      builder: (context, snapshot) {
        if (snapshot.hasError) {
          return Center(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                Text('${snapshot.error}'),
                TextButton(
                  onPressed: () => reloadDetail(),
                  child: const Text('Tải lại'),
                ),
              ],
            ),
          );
        }
        if (!snapshot.hasData) {
          return const Center(child: CircularProgressIndicator());
        }
        final receipt = snapshot.data as Json;
        final observation = receipt['note'] as String?;
        return Center(
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 740),
            child: ListView(
              padding: const EdgeInsets.all(18),
              children: [
                if (_receiptStates.containsKey(receipt['work_status'])) ...[
                  workPanel(receipt),
                  gap,
                ],
                panel([
                  Text(receipt['device'], style: heading),
                  Text(
                    "Phiếu ${_receiptCode(receipt)} · ${_kinds[receipt['kind']]}",
                    style: note,
                  ),
                  Text(
                    "${receipt['author']} · ${_taskTime(_vnTime(receipt['created']))}",
                    style: note,
                  ),
                  gap,
                  if (receipt['customer_name'] != null ||
                      receipt['customer_phone'] != null) ...[
                    const Text('Khách hàng', style: titleStyle),
                    if (receipt['customer_name'] != null)
                      Text(receipt['customer_name']),
                    if (receipt['customer_phone'] != null)
                      Text(receipt['customer_phone']),
                    gap,
                  ],
                  const Text('Vấn đề khách báo', style: titleStyle),
                  Text(receipt['reported_issue']),
                  gap,
                  const Text('Xác nhận ngoại quan', style: titleStyle),
                  Text(_intakeConclusions[receipt['conclusion']]!),
                  if (observation != null && observation.isNotEmpty)
                    Text(observation),
                ]),
                gap,
                panel([
                  const Text(
                    'Ảnh và kết quả AI lúc tiếp nhận',
                    style: titleStyle,
                  ),
                  for (final photo in receipt['images'] as List)
                    _IntakePhoto(
                      id: photo['id'],
                      kind: receipt['kind'],
                      result: photo['result'],
                    ),
                ]),
              ],
            ),
          ),
        );
      },
    ),
  );
}
