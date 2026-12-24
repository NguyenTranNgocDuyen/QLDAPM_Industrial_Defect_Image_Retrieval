part of 'workspace.dart';

const _noticeTypes = {
  'assigned': 'Bạn được giao việc',
  'rescheduled': 'Lịch kiểm tra đã thay đổi',
  'due_soon': 'Sắp đến hạn',
  'overdue': 'Đã quá hạn',
  'submitted': 'Có bản nộp chờ duyệt',
  'approved': 'Bản nộp đã được duyệt',
  'rework': 'Cần kiểm tra lại',
};

class _InboxButton extends StatefulWidget {
  final bool owner;
  final bool readOnly;
  final String storePath;
  const _InboxButton({
    required this.owner,
    required this.storePath,
    required this.readOnly,
  });
  @override
  State<_InboxButton> createState() => _InboxButtonState();
}

class _InboxButtonState extends State<_InboxButton> {
  int unread = 0;
  Timer? timer;
  int generation = 0;
  @override
  void initState() {
    super.initState();
    update();
    AndroidNotificationPush.change.addListener(update);
    timer = Timer.periodic(const Duration(seconds: 30), (_) => update());
  }

  @override
  void dispose() {
    timer?.cancel();
    AndroidNotificationPush.change.removeListener(update);
    super.dispose();
  }

  Future<void> update() async {
    final request = ++generation;
    try {
      final result = await Session.api('/notifications?summary=1');
      if (mounted && request == generation && unread != result['unread']) {
        setState(() => unread = result['unread']);
      }
    } on ApiError {
      /* Opening the inbox offers a retry. */
    }
  }

  @override
  Widget build(BuildContext context) => IconButton(
    tooltip: 'Thông báo',
    icon: Badge(
      isLabelVisible: unread > 0,
      label: Text(unread > 99 ? '99+' : '$unread'),
      child: const Icon(Icons.notifications_outlined),
    ),
    onPressed: () async {
      await Navigator.push(
        context,
        MaterialPageRoute(
          builder: (_) => _InboxPage(
            owner: widget.owner,
            storePath: widget.storePath,
            readOnly: widget.readOnly,
          ),
        ),
      );
      if (mounted) await update();
    },
  );
}

class _InboxPage extends StatefulWidget {
  final bool owner;
  final bool readOnly;
  final String storePath;
  const _InboxPage({
    required this.owner,
    required this.storePath,
    required this.readOnly,
  });
  @override
  State<_InboxPage> createState() => _InboxPageState();
}

class _InboxPageState extends State<_InboxPage> {
  List<Json> rows = [];
  String? next, error;
  bool loading = true, opening = false;
  bool sentSelected = false;
  int generation = 0;
  Timer? timer;
  @override
  void initState() {
    super.initState();
    load();
    AndroidNotificationPush.change.addListener(refreshVisible);
    timer = Timer.periodic(
      const Duration(seconds: 30),
      (_) => refreshVisible(),
    );
  }

  void refreshVisible() {
    if (!opening && !loading && (ModalRoute.of(context)?.isCurrent ?? false)) {
      load(keepPages: true);
    }
  }

  @override
  void dispose() {
    timer?.cancel();
    AndroidNotificationPush.change.removeListener(refreshVisible);
    super.dispose();
  }

  Future<void> load({bool more = false, bool keepPages = false}) async {
    final ticket = ++generation;
    final path = sentSelected ? '/notifications/sent' : '/notifications';
    final previousCount = keepPages ? rows.length : 0;
    var cursor = more ? next : null;
    final loaded = more ? List<Json>.of(rows) : <Json>[];
    setState(() {
      loading = true;
      error = null;
    });
    try {
      do {
        final page = await Session.api(
          cursor == null ? path : '$path?before=$cursor',
        );
        if (!mounted || ticket != generation) return;
        loaded.addAll((page['items'] as List).cast<Json>());
        cursor = page['next'] as String?;
      } while (cursor != null && loaded.length < previousCount);
      setState(() {
        rows = loaded;
        next = cursor;
        loading = false;
      });
    } catch (e) {
      if (mounted && ticket == generation) {
        setState(() {
          error = '$e';
          loading = false;
        });
      }
    }
  }

  void selectSent(bool sent) {
    setState(() {
      sentSelected = sent;
      rows = [];
      next = null;
    });
    unawaited(load());
  }

  String sentRecipient(Json item) => item['recipient'] == null
      ? "Tất cả nhân viên · ${item['recipient_count']} người"
      : item['recipient_name'] as String? ?? 'Nhân viên';

  String sentTime(Json item) => _taskTime(_vnTime(item['created']));

  Future<void> showMessage(Json item, {String? details}) => showDialog<void>(
    context: context,
    builder: (context) => AlertDialog(
      title: Text(item['title']),
      content: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            if (details != null) ...[Text(details), gap],
            Text(item['message']),
          ],
        ),
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.pop(context),
          child: const Text('Đóng'),
        ),
      ],
    ),
  );

  Future<void> openNotice(Json item) async {
    if (opening) return;
    setState(() => opening = true);
    try {
      await Session.api("/notifications/${item['id']}", {}, 'PATCH');
      if (item['receipt'] is String) {
        if (!mounted) return;
        await Navigator.of(context).push(
          MaterialPageRoute(
            builder: (_) => _ReceiptDetail(id: item['receipt']),
          ),
        );
        return;
      }
      if (item['kind'] == 'store_message') {
        if (!mounted) return;
        await showMessage(item);
        return;
      }
      final task = await Session.api("/tasks/${item['task']}");
      final members = widget.owner
          ? (await Session.api('${widget.storePath}/members') as List)
                .where((m) => m['role'] == 'staff' && m['active'] == true)
                .cast<Json>()
                .toList()
          : <Json>[];
      if (!mounted) return;
      await showDialog<bool>(
        context: context,
        barrierDismissible: false,
        builder: (_) => _TaskDialog(
          task: task,
          owner: widget.owner,
          members: members,
          readOnly: widget.readOnly,
        ),
      );
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text('$e')));
      }
    } finally {
      if (mounted) {
        setState(() => opening = false);
        await load(keepPages: true);
      }
    }
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(
      title: const Text('Thông báo'),
      actions: [
        if (widget.owner && !widget.readOnly)
          IconButton(
            tooltip: 'Gửi thông báo',
            icon: const Icon(Icons.edit_outlined),
            onPressed: () async {
              final sent = await Navigator.of(context).push<bool>(
                MaterialPageRoute(
                  builder: (_) => _ComposeNotice(storePath: widget.storePath),
                ),
              );
              if (context.mounted && sent == true) {
                selectSent(true);
                ScaffoldMessenger.of(context).showSnackBar(
                  const SnackBar(content: Text('Đã tiếp nhận yêu cầu gửi.')),
                );
              }
            },
          ),
        IconButton(
          tooltip: 'Làm mới thông báo',
          onPressed: loading ? null : () => load(),
          icon: const Icon(Icons.refresh),
        ),
      ],
    ),
    body: RefreshIndicator(
      onRefresh: load,
      child: ListView(
        physics: const AlwaysScrollableScrollPhysics(),
        padding: const EdgeInsets.all(16),
        children: [
          if (widget.owner) ...[
            SegmentedButton<bool>(
              segments: const [
                ButtonSegment(value: false, label: Text('Đã nhận')),
                ButtonSegment(value: true, label: Text('Đã gửi')),
              ],
              selected: {sentSelected},
              onSelectionChanged: (values) => selectSent(values.single),
            ),
            gap,
          ],
          if (loading && rows.isEmpty)
            const Center(child: CircularProgressIndicator()),
          if (error != null)
            Text(error!)
          else if (!loading && rows.isEmpty)
            Text(
              sentSelected
                  ? 'Bạn chưa gửi thông báo nào.'
                  : 'Bạn chưa có thông báo.',
            ),
          for (final n in rows)
            if (sentSelected)
              ListTile(
                leading: const Icon(Icons.send_outlined),
                title: Text(n['title']),
                subtitle: Text(
                  '${sentRecipient(n)}\n${sentTime(n)}'
                  '${n['delivered_count'] == n['recipient_count'] ? '' : ' · Đang chuyển'}',
                ),
                onTap: () => showMessage(
                  n,
                  details: '${sentRecipient(n)}\n${sentTime(n)}',
                ),
              )
            else
              ListTile(
                leading: Icon(
                  n['read_at'] == null
                      ? Icons.markunread_outlined
                      : Icons.drafts_outlined,
                ),
                title: Text(
                  n['kind'] == 'store_message'
                      ? n['title']
                      : "${_noticeTypes[n['kind']]} · ${n['device']}",
                  style: TextStyle(
                    fontWeight: n['read_at'] == null
                        ? FontWeight.bold
                        : FontWeight.normal,
                  ),
                ),
                subtitle: Text(
                  n['kind'] == 'store_message'
                      ? "${n['message']}\n${n['sender_name']} · ${_taskTime(_vnTime(n['created']))}"
                      : "Bắt đầu ${_taskTime(_vnTime(n['scheduled']))} · Hạn ${_taskTime(_vnTime(n['due']))}\nThông báo lúc ${_taskTime(_vnTime(n['created']))}",
                ),
                onTap: opening ? null : () => openNotice(n),
              ),
          if (next != null)
            TextButton(
              onPressed: loading ? null : () => load(more: true),
              child: const Text('Xem thêm'),
            ),
        ],
      ),
    ),
  );
}

class _ComposeNotice extends StatefulWidget {
  final String storePath;
  const _ComposeNotice({required this.storePath});

  @override
  State<_ComposeNotice> createState() => _ComposeNoticeState();
}

class _ComposeNoticeState extends State<_ComposeNotice> {
  final form = GlobalKey<FormState>();
  final title = TextEditingController(), message = TextEditingController();
  final id = newRequestId();
  late Future<dynamic> members = load();
  String? recipient, error;
  bool sending = false;

  Future<dynamic> load() => Session.api('${widget.storePath}/members');

  @override
  void dispose() {
    title.dispose();
    message.dispose();
    super.dispose();
  }

  Future<void> send() async {
    if (sending || !form.currentState!.validate()) return;
    setState(() {
      sending = true;
      error = null;
    });
    try {
      await Session.api('/notifications', {
        'id': id,
        'recipient': recipient,
        'title': title.text.trim(),
        'message': message.text.trim(),
      });
      if (mounted) Navigator.pop(context, true);
    } catch (e) {
      if (mounted) {
        setState(() {
          sending = false;
          error = '$e';
        });
      }
    }
  }

  String? requiredField(String? value) => value == null || value.trim().isEmpty
      ? 'Trường này cần được điền.'
      : null;

  @override
  Widget build(BuildContext context) => PopScope(
    canPop: !sending,
    child: Scaffold(
      appBar: AppBar(title: const Text('Gửi thông báo')),
      body: FutureBuilder(
        future: members,
        builder: (context, snapshot) {
          if (snapshot.hasError) {
            return Center(
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  Text('${snapshot.error}'),
                  TextButton(
                    onPressed: () => setState(() => members = load()),
                    child: const Text('Tải lại'),
                  ),
                ],
              ),
            );
          }
          if (!snapshot.hasData) {
            return const Center(child: CircularProgressIndicator());
          }
          final staff = (snapshot.data as List).where(
            (m) => m['active'] == true && m['role'] == 'staff',
          );
          return Center(
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 620),
              child: Form(
                key: form,
                child: ListView(
                  padding: const EdgeInsets.all(18),
                  children: [
                    if (staff.isEmpty)
                      const Text('Cửa hàng chưa có nhân viên đang hoạt động.'),
                    DropdownButtonFormField<String>(
                      isExpanded: true,
                      decoration: const InputDecoration(
                        labelText: 'Nhân viên nhận thông báo',
                      ),
                      items: [
                        if (staff.isNotEmpty)
                          const DropdownMenuItem(
                            value: 'all',
                            child: Text('Tất cả nhân viên'),
                          ),
                        for (final m in staff)
                          DropdownMenuItem(
                            value: m['account'],
                            child: Text(
                              "${m['name']} · ${m['email']}",
                              overflow: TextOverflow.ellipsis,
                            ),
                          ),
                      ],
                      onChanged: sending ? null : (value) => recipient = value,
                      validator: requiredField,
                    ),
                    gap,
                    TextFormField(
                      controller: title,
                      enabled: !sending,
                      maxLength: 120,
                      decoration: const InputDecoration(labelText: 'Tiêu đề'),
                      validator: requiredField,
                    ),
                    gap,
                    TextFormField(
                      controller: message,
                      enabled: !sending,
                      maxLength: 1000,
                      decoration: const InputDecoration(labelText: 'Nội dung'),
                      validator: requiredField,
                    ),
                    if (error != null) ...[gap, Text(error!)],
                    gap,
                    FilledButton(
                      onPressed: sending || staff.isEmpty ? null : send,
                      child: Text(sending ? 'Đang gửi…' : 'Gửi'),
                    ),
                  ],
                ),
              ),
            ),
          );
        },
      ),
    ),
  );
}
