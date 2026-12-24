part of 'workspace.dart';

const _kinds = {'phone': 'Điện thoại', 'keyboard': 'Bàn phím'};
const _states = {
  'assigned': 'Được giao',
  'in_progress': 'Đang thực hiện',
  'pending_review': 'Chờ duyệt',
  'rework': 'Cần kiểm tra lại',
  'completed': 'Hoàn thành',
};
const _conclusions = {
  'no_defect': 'Chưa thấy lỗi',
  'defect': 'Có lỗi',
  'inconclusive': 'Chưa đủ cơ sở kết luận',
};
const _priorities = {'low': 'Thấp', 'normal': 'Bình thường', 'high': 'Cao'};
const _vietnam = Duration(hours: 7);
DateTime _vnTime(String iso) => DateTime.parse(iso).toUtc().add(_vietnam);
String _taskTime(DateTime time) {
  String n(int v) => v.toString().padLeft(2, '0');
  return '${n(time.day)}/${n(time.month)}/${time.year} · ${n(time.hour)}:${n(time.minute)}';
}

class _TaskList extends StatefulWidget {
  final bool owner;
  final bool readOnly;
  final List<Json> members;
  final Object refreshToken;
  final String? group, assignee, label;
  const _TaskList({
    required this.refreshToken,
    this.group,
    this.assignee,
    this.label,
    required this.owner,
    required this.readOnly,
    required this.members,
  });
  @override
  State<_TaskList> createState() => _TaskListState();
}

class _TaskListState extends State<_TaskList> {
  bool weekly = false;
  int page = 0;
  DateTime week = currentWeek();
  late Future<dynamic> tasks = loadTasks();
  static DateTime currentWeek() {
    final today = DateTime.now().toUtc().add(_vietnam);
    return DateTime.utc(today.year, today.month, today.day - today.weekday + 1);
  }

  Future<dynamic> loadTasks() {
    final params = <String, String>{
      'page': '$page',
      if (weekly) 'week': week.toIso8601String().substring(0, 10),
      'group': ?widget.group,
      'assignee': ?widget.assignee,
    };
    return Session.api(Uri(path: '/tasks', queryParameters: params).toString());
  }

  @override
  void didUpdateWidget(_TaskList old) {
    super.didUpdateWidget(old);
    if (old.refreshToken != widget.refreshToken ||
        old.group != widget.group ||
        old.assignee != widget.assignee) {
      page = 0;
      tasks = loadTasks();
    }
  }

  void moveWeek(DateTime value) {
    week = value;
    refresh(0);
  }

  String shortDate(DateTime d) => '${d.day}/${d.month}/${d.year}';
  List<Widget> agenda(List rows) {
    final days = List.generate(7, (_) => <Json>[]);
    for (final t in rows) {
      final date = _vnTime(t['scheduled']);
      days[DateTime.utc(
            date.year,
            date.month,
            date.day,
          ).difference(week).inDays.clamp(0, 6)]
          .add(t);
    }
    return [
      for (var i = 0; i < 7; i++) ...[
        if (i > 0) const Divider(),
        Text(
          "${['Thứ Hai', 'Thứ Ba', 'Thứ Tư', 'Thứ Năm', 'Thứ Sáu', 'Thứ Bảy', 'Chủ nhật'][i]} · ${shortDate(week.add(Duration(days: i)))}",
          style: titleStyle,
        ),
        if (days[i].isEmpty) const Text('Trống', style: note),
        for (final t in days[i]) taskRow(t),
      ],
    ];
  }

  Widget taskRow(Json t) => ListTile(
    contentPadding: EdgeInsets.zero,
    leading: badge(
      t['kind'] == 'phone' ? Icons.phone_android : Icons.keyboard_alt_outlined,
    ),
    title: Text(t['device']),
    subtitle: Text(
      "${t['assignee_name']} · ${_priorities[t['priority']]} · ${_states[t['status']] ?? 'Được giao'}\n${weekly ? 'Bắt đầu ${_taskTime(_vnTime(t['scheduled']))} · ' : ''}Hạn ${_taskTime(_vnTime(t['due']))}",
    ),
    trailing: const Icon(Icons.chevron_right),
    onTap: () => showTask(t['id']),
  );
  void refresh([int next = 0]) => setState(() {
    page = next;
    tasks = loadTasks();
  });

  Future<void> showTask(String id) async {
    try {
      final Json task = await Session.api('/tasks/$id');
      if (!mounted) return;
      await showDialog<bool>(
        context: context,
        barrierDismissible: false,
        builder: (_) => _TaskDialog(
          task: task,
          owner: widget.owner,
          readOnly: widget.readOnly,
          members: widget.members,
        ),
      );
      if (mounted) refresh();
    } catch (error) {
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text('$error')));
        refresh();
      }
    }
  }

  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.stretch,
    children: [
      if (widget.label != null)
        Align(
          alignment: Alignment.centerLeft,
          child: InputChip(label: Text(widget.label!)),
        ),
      Align(
        alignment: Alignment.centerLeft,
        child: SegmentedButton<bool>(
          segments: const [
            ButtonSegment(value: false, label: Text('Danh sách')),
            ButtonSegment(value: true, label: Text('Lịch tuần')),
          ],
          selected: {weekly},
          onSelectionChanged: (v) {
            weekly = v.first;
            refresh();
          },
        ),
      ),
      if (weekly)
        Wrap(
          alignment: WrapAlignment.center,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            IconButton(
              tooltip: 'Tuần trước',
              icon: const Icon(Icons.chevron_left),
              onPressed: () => moveWeek(week.subtract(const Duration(days: 7))),
            ),
            Text(
              '${shortDate(week)} – ${shortDate(week.add(const Duration(days: 6)))}',
            ),
            IconButton(
              tooltip: 'Tuần sau',
              icon: const Icon(Icons.chevron_right),
              onPressed: () => moveWeek(week.add(const Duration(days: 7))),
            ),
            TextButton(
              onPressed: () => moveWeek(currentWeek()),
              child: const Text('Tuần này'),
            ),
          ],
        ),
      gap,
      FutureBuilder<dynamic>(
        future: tasks,
        builder: (_, s) {
          if (s.hasError) {
            return Column(
              children: [
                Text('${s.error}'),
                TextButton(
                  onPressed: refresh,
                  child: const Text('Tải lại công việc'),
                ),
              ],
            );
          }
          if (!s.hasData || s.connectionState == ConnectionState.waiting) {
            return const Center(child: CircularProgressIndicator());
          }
          final rows = s.data as List;
          return panel([
            if (weekly)
              ...agenda(rows)
            else if (rows.isEmpty)
              Text(
                widget.label != null
                    ? 'Không có công việc phù hợp.'
                    : widget.owner
                    ? 'Cửa hàng chưa có công việc.'
                    : 'Bạn chưa có công việc được giao.',
              )
            else
              for (final t in rows) taskRow(t),
            HistoryPageButtons(
              page: page,
              hasNext: rows.length == historyPageSize,
              onPage: refresh,
            ),
          ]);
        },
      ),
    ],
  );
}

class _TaskDialog extends StatefulWidget {
  final Json? task;
  final bool owner;
  final bool readOnly;
  final List<Json> members;
  const _TaskDialog({
    required this.task,
    required this.owner,
    required this.readOnly,
    required this.members,
  });
  @override
  State<_TaskDialog> createState() => _TaskDialogState();
}

class _TaskDialogState extends State<_TaskDialog> {
  late Json? task = widget.task;

  Future<void> inspectDevice() async {
    if (busy) return;
    setState(() {
      busy = true;
      error = '';
    });
    try {
      final started = await Session.api("/tasks/${task!['id']}/start", {
        'roundId': task!['roundId'],
      });
      if (!mounted) return;
      final round = started['roundId'] as String;
      await Navigator.of(context).push(
        MaterialPageRoute(
          builder: (_) => kind == 'phone'
              ? CaptureScreen(deviceName: task!['device'], roundId: round)
              : KeyboardCaptureScreen(roundId: round),
        ),
      );
    } catch (e) {
      if (mounted) setState(() => error = '$e');
    } finally {
      await refreshDetail();
    }
  }

  Future<void> refreshDetail({bool ownAction = false}) async {
    if (!mounted) return;
    try {
      final Json latest = await Session.api("/tasks/${task!['id']}");
      if (!mounted) return;
      if (!ownAction && widget.owner && latest['version'] != task!['version']) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text('Phân công đã thay đổi. Hãy mở lại công việc.'),
          ),
        );
        Navigator.pop(context, true);
        return;
      }
      setState(() {
        if (task?['roundId'] != latest['roundId'] || ownAction) {
          conclusion = null;
          firstImage = null;
          backImage = null;
          reportNote.clear();
          reason.clear();
        }
        task = latest;
        busy = false;
      });
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('$e')));
      Navigator.pop(context, true);
    }
  }

  Future<void> viewResult(Json row) async {
    if (busy) return;
    setState(() => busy = true);
    try {
      final phone = kind == 'phone';
      final Json data = await Session.api(
        "/${phone ? 'scans' : 'keyboard-inspections'}/${row['id']}",
      );
      if (!mounted) return;
      await Navigator.push(
        context,
        MaterialPageRoute(
          builder: (_) => phone
              ? ResultScreen(
                  deviceName: task!['device'],
                  singleScanResult: data,
                )
              : KeyboardResultScreen(
                  result: KeyboardInspectionResult.fromJson(data),
                ),
        ),
      );
    } catch (e) {
      if (mounted) setState(() => error = '$e');
    } finally {
      await refreshDetail();
    }
  }

  final reportNote = TextEditingController(), reason = TextEditingController();
  String? conclusion, firstImage, backImage;
  String get status => task?['status'] ?? 'assigned';
  bool get editable => ['assigned', 'rework', 'in_progress'].contains(status);
  bool get canAssign => widget.owner && editable && !widget.readOnly;

  Future<void> act(String action) async {
    if (busy) return;
    final phone = kind == 'phone';
    if (action == 'submit' &&
        (conclusion == null ||
            reportNote.text.trim().isEmpty ||
            firstImage == null ||
            (phone && backImage == null))) {
      setState(
        () => error =
            'Chọn ảnh minh chứng, kết luận và nhập ghi chú trước khi nộp.',
      );
      return;
    }
    if (action == 'rework' && reason.text.trim().isEmpty) {
      setState(() => error = 'Nhập lý do yêu cầu kiểm tra lại.');
      return;
    }
    setState(() {
      busy = true;
      error = '';
    });
    try {
      await Session.api("/tasks/${task!['id']}/actions", {
        'action': action,
        'roundId': task!['roundId'],
        'version': task!['version'],
        if (action == 'submit') ...{
          'conclusion': conclusion,
          'note': reportNote.text,
          'imageIds': [firstImage, if (phone) backImage],
        },
        if (action == 'rework') 'reason': reason.text,
      });
    } catch (e) {
      if (mounted) setState(() => error = '$e');
      await refreshDetail();
      return;
    }
    await refreshDetail(ownAction: true);
  }

  List<Widget> submissionForm() {
    final phone = kind == 'phone';
    final rows = (task!['results'] as List)
        .cast<Json>()
        .where((r) => r['roundId'] == task!['roundId'] && r['usable'] == true)
        .toList();
    final first = rows
        .where(
          (r) =>
              !phone ||
              (r['surface'] == 'front' &&
                  rows.any(
                    (b) =>
                        b['surface'] == 'back' &&
                        b['sessionId'] == r['sessionId'],
                  )),
        )
        .toList();
    if (first.isEmpty) {
      return [
        Text(
          phone
              ? 'Để nộp, cần ảnh mặt trước và mặt sau hợp lệ trong cùng phiên chụp.'
              : 'Để nộp, cần một ảnh bàn phím đã phân tích thành công.',
          style: note,
        ),
      ];
    }
    final batch = first
        .where((r) => r['id'] == firstImage)
        .firstOrNull?['sessionId'];
    Map<String, String> options(Iterable<Json> images) => {
      for (final r in images)
        r['id'] as String:
            '${_taskTime(_vnTime(r['created']))} · ${r['id'].toString().substring(0, 8)}',
    };
    return [
      const Text('Nộp kết quả', style: titleStyle),
      small,
      select(
        phone ? 'Ảnh mặt trước' : 'Ảnh bàn phím',
        firstImage,
        options(first),
        (v) {
          firstImage = v;
          backImage = null;
        },
      ),
      if (phone)
        KeyedSubtree(
          key: ValueKey(firstImage),
          child: select(
            'Ảnh mặt sau cùng phiên',
            backImage,
            options(
              rows.where(
                (r) => r['surface'] == 'back' && r['sessionId'] == batch,
              ),
            ),
            (v) => backImage = v,
          ),
        ),
      select(
        'Kết luận ngoại quan',
        conclusion,
        _conclusions,
        (v) => conclusion = v,
      ),
      small,
      TextField(
        controller: reportNote,
        maxLength: 2000,
        minLines: 2,
        maxLines: 4,
        decoration: const InputDecoration(labelText: 'Ghi chú kiểm tra'),
      ),
      FilledButton(
        onPressed: busy ? null : () => act('submit'),
        child: const Text('Nộp để duyệt'),
      ),
    ];
  }

  List<Widget> historyOfSubmissions() {
    final images = {
      for (final r in task!['results'] as List? ?? []) r['id']: r,
    };
    return [
      for (final s in task!['submissions'] as List? ?? []) ...[
        const Divider(),
        Text("Bản nộp · Đợt ${s['round']}", style: titleStyle),
        Text(
          "${s['author']} · ${_taskTime(_vnTime(s['submitted']))}",
          style: note,
        ),
        Text(_conclusions[s['conclusion']] ?? ''),
        Text(s['note']),
        for (final id in s['imageIds'])
          if (images[id] != null)
            TextButton.icon(
              icon: const Icon(Icons.image_outlined),
              onPressed: busy ? null : () => viewResult(images[id]),
              label: Text(
                kind == 'keyboard'
                    ? 'Xem ảnh bàn phím'
                    : images[id]['surface'] == 'front'
                    ? 'Xem ảnh mặt trước'
                    : 'Xem ảnh mặt sau',
              ),
            ),
        if (s['decision'] != null) ...[
          Text(
            "${s['decision'] == 'approve' ? 'Đã duyệt' : 'Yêu cầu kiểm tra lại'} · ${s['reviewer']} · ${_taskTime(_vnTime(s['reviewed']))}",
          ),
          if (s['reason'] != null) Text("Lý do: ${s['reason']}"),
        ],
      ],
    ];
  }

  String resultLabel(Json row) {
    if (row['status'] == 'processing_error') return 'Không thể phân tích ảnh';
    if (row['status'] == 'insufficient_evidence') return 'Chưa đủ bằng chứng';
    if (row['needsReview'] == true || row['status'] == 'needs_review') {
      return 'Cần xem lại';
    }
    if (row['hasDefect'] == true) return 'Có dấu hiệu hư hỏng';
    if (row['hasDefect'] == false) return 'Chưa ghi nhận dấu hiệu hư hỏng';
    return 'Đã lưu kết quả AI';
  }

  List<Widget> evidence() => [
    const Text('Ảnh và kết quả kiểm tra', style: titleStyle),
    if ((task!['results'] as List? ?? []).isEmpty)
      const Text('Chưa có ảnh kiểm tra.', style: note),
    for (final row in task!['results'] as List? ?? [])
      ListTile(
        contentPadding: EdgeInsets.zero,
        leading: row['image'] == null
            ? const Icon(Icons.image_outlined)
            : Image.network(
                Uri.parse(endpoint).resolve(row['image']).toString(),
                headers: Session.headers(
                  Uri.parse(endpoint).resolve(row['image']).toString(),
                ),
                width: 52,
                height: 52,
                fit: BoxFit.cover,
                errorBuilder: (_, _, _) =>
                    const Icon(Icons.broken_image_outlined),
              ),
        title: Text(
          "Đợt ${row['round']} · ${row['surface'] == 'front'
              ? 'Mặt trước'
              : row['surface'] == 'back'
              ? 'Mặt sau'
              : _kinds[kind]}",
        ),
        subtitle: Text(
          "${resultLabel(row)}\n${row['author']} · ${_taskTime(_vnTime(row['created']))}",
        ),
        trailing: const Icon(Icons.chevron_right),
        onTap: busy ? null : () => viewResult(row),
      ),
  ];
  late final device = TextEditingController(text: task?['device'] ?? '');
  late String kind = task?['kind'] ?? 'phone',
      priority = task?['priority'] ?? 'normal';
  late String? assignee =
      widget.members.any((m) => m['account'] == task?['assignee'])
      ? task!['assignee']
      : null;
  late DateTime start = task == null
      ? DateTime.now().toUtc().add(_vietnam)
      : _vnTime(task!['scheduled']);
  late DateTime due = task == null
      ? start.add(const Duration(hours: 1))
      : _vnTime(task!['due']);
  String error = '';
  bool busy = false;
  @override
  void dispose() {
    reportNote.dispose();
    reason.dispose();
    device.dispose();
    super.dispose();
  }

  Future<void> pick(bool beginning) async {
    final old = beginning ? start : due;
    final date = await showDatePicker(
      context: context,
      initialDate: old,
      firstDate: DateTime(old.year - 50),
      lastDate: DateTime(old.year + 50, 12, 31),
    );
    if (date == null || !mounted) return;
    final time = await showTimePicker(
      context: context,
      initialTime: TimeOfDay(hour: old.hour, minute: old.minute),
    );
    if (time == null || !mounted) return;
    final value = DateTime.utc(
      date.year,
      date.month,
      date.day,
      time.hour,
      time.minute,
    );
    setState(() {
      if (beginning) {
        start = value;
      } else {
        due = value;
      }
    });
  }

  Future<void> save() async {
    if (busy) return;
    if (device.text.trim().isEmpty || assignee == null || due.isBefore(start)) {
      setState(
        () => error =
            'Nhập tên thiết bị, chọn nhân viên và đặt hạn từ lúc bắt đầu trở đi.',
      );
      return;
    }
    setState(() {
      busy = true;
      error = '';
    });
    try {
      final body = <String, dynamic>{
        if (task == null) ...{
          'device': device.text.trim(),
          'kind': kind,
        } else
          'version': task!['version'],
        'assignee': assignee,
        'priority': priority,
        'scheduled': start.subtract(_vietnam).toIso8601String(),
        'due': due.subtract(_vietnam).toIso8601String(),
      };
      await Session.api(
        task == null ? '/tasks' : "/tasks/${task!['id']}",
        body,
        task == null ? 'POST' : 'PATCH',
      );
      if (mounted) Navigator.pop(context, true);
    } catch (e) {
      if (mounted) {
        setState(() {
          busy = false;
          error = '$e';
        });
      }
    }
  }

  Widget select(
    String label,
    String? value,
    Map<String, String> options,
    void Function(String) update,
  ) => DropdownButtonFormField<String>(
    initialValue: value,
    isExpanded: true,
    decoration: InputDecoration(labelText: label),
    items: options.entries
        .map(
          (e) => DropdownMenuItem(
            value: e.key,
            child: Text(e.value, overflow: TextOverflow.ellipsis),
          ),
        )
        .toList(),
    onChanged: (v) {
      if (v != null) setState(() => update(v));
    },
  );

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: Text(task == null ? 'Tạo công việc' : 'Chi tiết công việc'),
    content: SizedBox(
      width: 420,
      child: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            if (task != null) ...[
              Text(task!['device'], style: titleStyle),
              Text("${_kinds[kind]} · ${_states[status] ?? status}"),
              Text("Phụ trách: ${task!['assignee_name']}"),
              gap,
            ],
            if (task == null) ...[
              TextField(
                controller: device,
                maxLength: 160,
                decoration: const InputDecoration(labelText: 'Tên thiết bị'),
              ),
              select('Loại thiết bị', kind, _kinds, (v) => kind = v),
              gap,
            ],
            if (canAssign) ...[
              select('Nhân viên phụ trách', assignee, {
                for (final m in widget.members)
                  m['account'] as String: "${m['name']} · ${m['email']}",
              }, (v) => assignee = v),
              gap,
              select('Mức ưu tiên', priority, _priorities, (v) => priority = v),
            ] else
              Text('Mức ưu tiên: ${_priorities[priority]}'),
            gap,
            for (final beginning in [true, false])
              ListTile(
                contentPadding: EdgeInsets.zero,
                title: Text(
                  beginning
                      ? 'Dự kiến bắt đầu (giờ Việt Nam)'
                      : 'Hạn hoàn thành (giờ Việt Nam)',
                ),
                subtitle: Text(_taskTime(beginning ? start : due)),
                trailing: canAssign ? const Icon(Icons.edit_calendar) : null,
                onTap: canAssign ? () => pick(beginning) : null,
              ),
            if (task != null) ...[
              gap,
              if (!widget.readOnly &&
                  !widget.owner &&
                  editable &&
                  task!['roundId'] != null)
                FilledButton.icon(
                  onPressed: busy ? null : inspectDevice,
                  icon: const Icon(Icons.camera_alt_outlined),
                  label: Text(
                    'Kiểm tra ${kind == 'phone' ? 'điện thoại' : 'bàn phím'}',
                  ),
                ),
              gap,
              ...historyOfSubmissions(),
              if (!widget.readOnly &&
                  widget.owner &&
                  status == 'pending_review') ...[
                FilledButton(
                  onPressed: busy ? null : () => act('approve'),
                  child: const Text('Duyệt hoàn thành'),
                ),
                gap,
                TextField(
                  controller: reason,
                  maxLength: 2000,
                  minLines: 1,
                  maxLines: 3,
                  decoration: const InputDecoration(
                    labelText: 'Lý do yêu cầu kiểm tra lại',
                  ),
                ),
                OutlinedButton(
                  onPressed: busy ? null : () => act('rework'),
                  child: const Text('Yêu cầu kiểm tra lại'),
                ),
              ],
              ...evidence(),
              if (!widget.readOnly && !widget.owner && status == 'in_progress')
                ...submissionForm(),
            ],
            if (error.isNotEmpty)
              Text(
                error,
                style: TextStyle(color: Theme.of(context).colorScheme.error),
              ),
          ],
        ),
      ),
    ),
    actions: [
      TextButton(
        onPressed: busy ? null : () => Navigator.pop(context),
        child: const Text('Đóng'),
      ),
      if (canAssign)
        FilledButton(
          onPressed: busy ? null : save,
          child: Text(task == null ? 'Giao việc' : 'Lưu thay đổi'),
        ),
    ],
  );
}
