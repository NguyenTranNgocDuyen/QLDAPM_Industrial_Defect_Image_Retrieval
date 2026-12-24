part of 'workspace.dart';

const actions = {
  'create': 'Tạo cửa hàng và gán chủ',
  'add': 'Thêm nhân viên',
  'revoke': 'Ngừng quyền',
  'restore': 'Khôi phục quyền',
  'transfer': 'Chuyển quyền chủ',
  'edit': 'Cập nhật cửa hàng',
  'suspend': 'Tạm ngừng cửa hàng',
  'reopen': 'Mở lại cửa hàng',
  'knowledge_document_publish': 'Công bố tài liệu',
  'knowledge_document_delete': 'Xóa tài liệu',
  'knowledge_price_apply': 'Áp dụng bảng giá',
};

extension _Management on _WorkspaceState {
  Future<void> form(
    String title,
    String url,
    List<(String, String, String)> fields, {
    String method = 'POST',
    String? description,
    Json extra = const {},
    bool signOut = false,
  }) async {
    final controllers = {
      for (final f in fields) f.$1: TextEditingController(text: f.$3),
    };
    bool busy = false;
    String problem = '';
    final saved = await showDialog<bool>(
      context: context,
      barrierDismissible: false,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, update) {
          Future<void> save() async {
            update(() {
              busy = true;
              problem = '';
            });
            try {
              if (controllers.entries.any(
                (e) => e.key != 'contact' && e.value.text.trim().isEmpty,
              )) {
                throw const ApiError('Vui lòng điền các trường bắt buộc.');
              }
              final confirmation = controllers['passwordConfirmation'];
              if (confirmation != null &&
                  confirmation.text != controllers['password']?.text) {
                throw const ApiError('Mật khẩu xác nhận không khớp.');
              }
              final reason = controllers['reason']?.text.trim();
              if (reason != null && reason.length > 500) {
                throw const ApiError('Lý do tối đa 500 ký tự.');
              }
              final body = <String, dynamic>{
                ...extra,
                for (final entry in controllers.entries)
                  if (entry.key != 'passwordConfirmation')
                    entry.key: entry.value.text,
              };
              await Session.api(url, body, method);
              if (ctx.mounted) Navigator.pop(ctx, true);
            } catch (e) {
              if (ctx.mounted) {
                update(() {
                  busy = false;
                  problem = e.toString();
                });
              }
            }
          }

          return AlertDialog(
            title: Text(title, style: titleStyle),
            content: SizedBox(
              width: 390,
              child: SingleChildScrollView(
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    if (description != null) Text(description, style: note),
                    for (final (key, label, _) in fields) ...[
                      gap,
                      Input(
                        controllers[key]!,
                        label,
                        switch (key) {
                          'email' => Icons.alternate_email,
                          'contact' => Icons.call_outlined,
                          'password' ||
                          'current' ||
                          'passwordConfirmation' => Icons.lock_outline,
                          _ => Icons.edit_outlined,
                        },
                        secret:
                            key == 'password' ||
                            key == 'current' ||
                            key == 'passwordConfirmation',
                        type: key == 'email'
                            ? TextInputType.emailAddress
                            : null,
                      ),
                    ],
                    if (problem.isNotEmpty) ...[
                      gap,
                      Text(
                        problem,
                        style: TextStyle(
                          color: Theme.of(ctx).colorScheme.error,
                        ),
                      ),
                    ],
                  ],
                ),
              ),
            ),
            actions: [
              TextButton(
                onPressed: busy ? null : () => Navigator.pop(ctx),
                child: const Text('Hủy'),
              ),
              FilledButton(
                onPressed: busy ? null : save,
                child: Text(busy ? 'Đang lưu…' : 'Xác nhận'),
              ),
            ],
          );
        },
      ),
    );
    if (saved != true || !mounted) return;
    if (signOut) {
      await Session.clear();
      return;
    }
    await reload();
    if (mounted) notice('Đã lưu thay đổi.');
  }

  List<Widget> accountPanel() => [
    panel([
      ListTile(
        contentPadding: EdgeInsets.zero,
        leading: badge(Icons.person_outline),
        title: Text(user['name'], style: titleStyle),
        subtitle: Text(role),
      ),
      const Divider(),
      ListTile(
        contentPadding: EdgeInsets.zero,
        leading: const Icon(Icons.lock_outline),
        title: const Text('Đổi mật khẩu'),
        trailing: const Icon(Icons.chevron_right),
        onTap: () => form(
          'Đổi mật khẩu',
          '/auth/change-password',
          [
            ('current', 'Mật khẩu hiện tại', ''),
            ('password', 'Mật khẩu mới (từ 6 ký tự)', ''),
            ('passwordConfirmation', 'Xác nhận mật khẩu mới', ''),
          ],
          description:
              'Bạn sẽ đăng xuất trên mọi thiết bị sau khi đổi mật khẩu.',
          signOut: true,
        ),
      ),
    ]),
    if (store != null) ...[
      gap,
      panel([
        const Text('Thông tin cửa hàng', style: titleStyle),
        gap,
        Text(store!['name']),
        small,
        Text(
          store!['contact'] == ''
              ? 'Chưa có thông tin liên hệ'
              : store!['contact'],
          style: note,
        ),
        if (owner && !suspended) ...[
          gap,
          OutlinedButton.icon(
            onPressed: () => form('Sửa thông tin cửa hàng', path, [
              ('name', 'Tên cửa hàng', '${store!['name']}'),
              ('contact', 'Liên hệ (tùy chọn)', '${store!['contact']}'),
            ], method: 'PATCH'),
            icon: const Icon(Icons.edit_outlined),
            label: const Text('Chỉnh sửa'),
          ),
        ],
      ]),
    ],
    gap,
    OutlinedButton.icon(
      onPressed: () async {
        try {
          await push?.detach().timeout(
            const Duration(seconds: 3),
            onTimeout: () {},
          );
          await Session.logout();
        } catch (_) {
          if (mounted) notice('Đã xóa phiên trên thiết bị.');
        }
      },
      icon: const Icon(Icons.logout),
      label: const Text('Đăng xuất'),
    ),
  ];
  Future<void> changeStoreStatus(Json shop) {
    final reopen = shop['status'] == 'suspended';
    final action = actions[reopen ? 'reopen' : 'suspend']!;
    return form(
      action,
      "/platform/stores/${shop['id']}/status",
      [('reason', 'Lý do (bắt buộc)', '')],
      method: 'PATCH',
      description: reopen
          ? 'Mở lại ${shop['name']} để chủ và nhân viên tiếp tục vận hành?'
          : 'Tạm ngừng ${shop['name']}? Chủ và nhân viên chỉ có thể tra cứu dữ liệu đã lưu.',
      extra: {
        'status': reopen ? 'active' : 'suspended',
        'version': shop['status_version'],
      },
    );
  }

  List<Widget> platform(List stores) => [
    Align(
      alignment: Alignment.centerRight,
      child: FilledButton.icon(
        onPressed: () => form(
          'Tạo cửa hàng',
          '/platform/stores',
          [
            ('name', 'Tên cửa hàng', ''),
            ('email', 'Email chủ cửa hàng', ''),
            ('contact', 'Liên hệ (tùy chọn)', ''),
          ],
          description:
              'Chọn tài khoản đã xác minh email và chưa thuộc cửa hàng nào.',
        ),
        icon: const Icon(Icons.add_business_outlined),
        label: const Text('Tạo cửa hàng'),
      ),
    ),
    gap,
    panel([
      Text('Danh sách cửa hàng (${stores.length})', style: titleStyle),
      gap,
      if (stores.isEmpty) const Text('Chưa có cửa hàng.', style: note),
      for (final shop in stores.cast<Json>()) ...[
        const Divider(),
        ListTile(
          contentPadding: EdgeInsets.zero,
          leading: badge(Icons.storefront),
          title: Text(shop['name']),
          subtitle: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                shop['status'] == 'suspended' ? 'Tạm ngừng' : 'Đang hoạt động',
                style: TextStyle(
                  color: shop['status'] == 'suspended'
                      ? Theme.of(context).colorScheme.error
                      : teal,
                  fontWeight: FontWeight.w600,
                ),
              ),
              Text(
                "Chủ cửa hàng · ${shop['owner']}\nTạo bởi ${shop['creator']} · ${stamp(shop['created'])}",
              ),
            ],
          ),
          trailing: PopupMenuButton<String>(
            tooltip: 'Thao tác với ${shop['name']}',
            onSelected: (item) {
              if (item == 'history') {
                open(
                  _AuditHistory(storePath: "/platform/stores/${shop['id']}"),
                );
              } else {
                changeStoreStatus(shop);
              }
            },
            itemBuilder: (_) => [
              PopupMenuItem(
                value: 'status',
                child: Text(
                  actions[shop['status'] == 'suspended'
                      ? 'reopen'
                      : 'suspend']!,
                ),
              ),
              const PopupMenuItem(
                value: 'history',
                child: Text('Nhật ký thao tác'),
              ),
            ],
          ),
        ),
      ],
    ]),
  ];
  List<Widget> members(List rows) {
    final visible = rows
        .where(
          (m) =>
              (filter == 'all' || m['active'] == (filter == 'active')) &&
              "${m['name']} ${m['email']}".toLowerCase().contains(
                search.toLowerCase(),
              ),
        )
        .toList();
    return [
      if (!suspended)
        Align(
          alignment: Alignment.centerRight,
          child: FilledButton.icon(
            onPressed: () => form(
              'Thêm nhân viên',
              '$path/members',
              [('email', 'Email đã đăng ký', '')],
              description:
                  'Nhân viên sẽ có quyền kiểm tra thiết bị ngay khi được thêm.',
            ),
            icon: const Icon(Icons.person_add_alt),
            label: const Text('Thêm nhân viên'),
          ),
        ),
      gap,
      TextField(
        onChanged: (v) => setFilters(v, filter),
        decoration: const InputDecoration(
          prefixIcon: Icon(Icons.search),
          hintText: 'Tìm theo tên hoặc email',
        ),
      ),
      small,
      Wrap(
        spacing: 8,
        children: [
          for (final entry in {
            'all': 'Tất cả',
            'active': 'Hoạt động',
            'inactive': 'Đã ngừng',
          }.entries)
            ChoiceChip(
              label: Text(entry.value),
              selected: filter == entry.key,
              onSelected: (_) => setFilters(search, entry.key),
            ),
        ],
      ),
      gap,
      panel([
        if (visible.isEmpty)
          const Text('Không tìm thấy thành viên.', style: note),
        for (final (i, m) in visible.indexed) ...[
          if (i > 0) const Divider(),
          ListTile(
            contentPadding: EdgeInsets.zero,
            leading: badge(
              m['role'] == 'owner'
                  ? Icons.verified_user_outlined
                  : Icons.person_outline,
              color: m['active'] ? teal : muted,
              fill: m['active'] ? mint : AppColors.canvas,
            ),
            title: Text(m['name']),
            subtitle: Text(
              "${m['email']}\n${m['role'] == 'owner'
                  ? 'Chủ cửa hàng'
                  : m['active']
                  ? 'Nhân viên'
                  : 'Đã ngừng quyền'}",
            ),
            trailing: m['role'] == 'owner' || suspended
                ? null
                : PopupMenuButton<String>(
                    onSelected: (action) => form(
                      actions[action]!,
                      '$path/members/${m['account']}',
                      [],
                      method: 'PATCH',
                      extra: {'action': action},
                      description: action == 'transfer'
                          ? 'Chuyển quyền chủ cho ${m['email']}? Bạn sẽ trở thành nhân viên và chỉ xem được lượt của mình.'
                          : '${actions[action]} cho ${m['email']}?',
                    ),
                    itemBuilder: (_) => [
                      for (final action
                          in m['active'] ? ['revoke', 'transfer'] : ['restore'])
                        PopupMenuItem(
                          value: action,
                          child: Text(actions[action]!),
                        ),
                    ],
                  ),
          ),
        ],
      ], padding: 14),
    ];
  }
}

class _AuditHistory extends StatefulWidget {
  final String storePath;
  const _AuditHistory({required this.storePath});

  @override
  State<_AuditHistory> createState() => _AuditHistoryState();
}

class _AuditHistoryState extends State<_AuditHistory> {
  int page = 0;
  late Future<dynamic> rows = load();

  Future<dynamic> load() => Session.api('${widget.storePath}/audit?page=$page');

  void move(int next) => setState(() {
    page = next;
    rows = load();
  });

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('Nhật ký')),
    body: Column(
      children: [
        Expanded(
          child: FutureBuilder<dynamic>(
            future: rows,
            builder: (_, snapshot) {
              if (snapshot.connectionState == ConnectionState.waiting) {
                return const Center(child: CircularProgressIndicator());
              }
              if (snapshot.hasError) {
                return Center(
                  child: TextButton(
                    onPressed: () => move(page),
                    child: const Text('Không tải được nhật ký. Thử lại'),
                  ),
                );
              }
              final entries = snapshot.data as List;
              return RefreshIndicator(
                onRefresh: () async {
                  move(0);
                  await rows;
                },
                child: ListView(
                  physics: const AlwaysScrollableScrollPhysics(),
                  padding: const EdgeInsets.all(16),
                  children: [
                    if (entries.isEmpty)
                      const Center(child: Text('Chưa có mục nhật ký.')),
                    for (final event in entries)
                      ListTile(
                        leading: badge(Icons.history),
                        title: Text(
                          actions[event['action']] ?? event['action'],
                        ),
                        subtitle: Text(
                          [
                            '${event['target']}',
                            if (event['reason'] is String)
                              'Lý do · ${event['reason']}',
                            "${event['email']} · ${stamp(event['created'])}",
                          ].join('\n'),
                        ),
                      ),
                  ],
                ),
              );
            },
          ),
        ),
        FutureBuilder<dynamic>(
          future: rows,
          builder: (_, snapshot) => HistoryPageButtons(
            page: page,
            hasNext:
                snapshot.connectionState == ConnectionState.done &&
                (snapshot.data as List?)?.length == historyPageSize,
            onPage: move,
          ),
        ),
      ],
    ),
  );
}
