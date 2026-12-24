import 'dart:async';
import 'package:flutter/material.dart';
import 'core/request_id.dart';
import 'core/services/session.dart';
import 'core/services/notification_push.dart';
import 'visuals.dart';
import 'knowledge.dart';
import 'core/theme/app_colors.dart';
import 'features/inspection/presentation/capture_screen.dart';
import 'features/inspection/presentation/history_screen.dart';
import 'features/inspection/presentation/result_screen.dart';
import 'features/keyboard_inspection/presentation/keyboard_capture_screen.dart';
import 'features/keyboard_inspection/presentation/keyboard_history_screen.dart';
import 'features/keyboard_inspection/presentation/keyboard_result_screen.dart';
import 'features/keyboard_inspection/models/keyboard_inspection_result.dart';
part 'management.dart';
part 'store_applications.dart';
part 'tasks.dart';
part 'inbox.dart';
part 'receipts.dart';

class Workspace extends StatefulWidget {
  final Json data;
  const Workspace({super.key, required this.data});
  @override
  State<Workspace> createState() => _WorkspaceState();
}

class _WorkspaceState extends State<Workspace> with WidgetsBindingObserver {
  Json get user => widget.data['user'];
  Json? get store => widget.data['store'];
  bool get admin => user['admin'];
  bool get owner => store?['role'] == 'owner';
  bool get suspended => store?['status'] == 'suspended';
  String get path => '/stores/${store?['id']}';
  String get role => admin
      ? 'Quản trị hệ thống'
      : owner
      ? 'Chủ cửa hàng'
      : store != null
      ? 'Nhân viên'
      : 'Chờ cấp quyền';
  late Future<Json> content;
  int index = 0;
  String search = '', filter = 'all';
  Timer? timer;
  AndroidNotificationPush? push;
  bool openingPushInbox = false;
  List<(String, IconData)> get tabs => [
    if (admin) ...[
      ('Cửa hàng', Icons.storefront_rounded),
      ('Đơn đăng ký', Icons.assignment_outlined),
    ] else if (store == null)
      ('Trạng thái', Icons.hourglass_top_rounded)
    else ...[
      ('Tổng quan', Icons.grid_view_rounded),
      ('Phiếu tiếp nhận', Icons.assignment_outlined),
      ('Lịch sử', Icons.history_rounded),
      ('Tra cứu', Icons.manage_search),
      if (owner) ('Thành viên', Icons.people_outline_rounded),
    ],
    ('Tài khoản', Icons.person_outline_rounded),
  ];
  String get tab => tabs[index].$1;
  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    content = load();
    timer = Timer.periodic(const Duration(seconds: 30), (_) => check());
    final accountId = user['id'];
    final storeId = store?['id'];
    if (!admin && accountId is String && storeId is String) {
      final androidPush = AndroidNotificationPush(
        account: accountId,
        store: storeId,
        onOpen: openPushInbox,
        onPreview: (title, body, receiptNotice) {
          if (!mounted) return;
          ScaffoldMessenger.of(context).showSnackBar(
            SnackBar(
              content: Text(
                '$title\n$body',
                maxLines: 4,
                overflow: TextOverflow.ellipsis,
              ),
              action: SnackBarAction(
                label: 'Xem',
                onPressed: () => openPushInbox(receiptNotice),
              ),
            ),
          );
        },
      );
      push = androidPush;
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) unawaited(androidPush.start());
      });
    }
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    timer?.cancel();
    push?.dispose();
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) {
      check();
      unawaited(push?.sync());
    }
  }

  void openPushInbox(String? receiptNotice) async {
    if (!mounted || openingPushInbox) return;
    openingPushInbox = true;
    try {
      Widget screen = _InboxPage(
        owner: owner,
        storePath: path,
        readOnly: suspended,
      );
      if (receiptNotice != null) {
        final marked = await Session.api(
          '/notifications/$receiptNotice',
          {},
          'PATCH',
        );
        if (!mounted) return;
        if (marked['receipt'] is String) {
          screen = _ReceiptDetail(id: marked['receipt']);
        }
        AndroidNotificationPush.change.value++;
      }
      final route = open(screen);
      openingPushInbox = false;
      await route;
    } catch (e) {
      if (mounted) notice(e.toString());
    } finally {
      openingPushInbox = false;
    }
  }

  Future<void> check() async {
    try {
      await Session.refresh();
    } catch (_) {}
  }

  Future<Json> load() async {
    if (admin && tab == 'Đơn đăng ký') {
      return {
        'applications': await Session.api('/platform/store-applications'),
      };
    }
    if (admin) return {'stores': await Session.api('/platform/stores')};
    if (store == null) return {};
    final data = await Future.wait([
      Session.api('/overview'),
      Session.api('/receipts'),
      if (owner) Session.api('$path/members'),
    ]);
    return {...data.first, 'receipts': data[1], if (owner) 'members': data[2]};
  }

  Future<void> reload() async {
    try {
      await Session.refresh();
      if (!mounted) return;
      final task = load();
      setState(() {
        content = task;
      });
      await task;
    } catch (e) {
      if (mounted) notice(e.toString());
    }
  }

  void notice(String text) =>
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(text)));
  Future<void> open(Widget screen) async {
    await Navigator.push(context, MaterialPageRoute(builder: (_) => screen));
    if (mounted) await reload();
  }

  Future<void> recent(Json item) async {
    try {
      final phone = item['kind'] == 'phone';
      final data = await Session.api(
        '/${phone ? 'scans' : 'keyboard-inspections'}/${item['id']}',
      );
      if (!mounted) return;
      await open(
        phone
            ? ResultScreen(
                deviceName: item['device'] ?? 'Điện thoại',
                singleScanResult: data,
              )
            : KeyboardResultScreen(
                result: KeyboardInspectionResult.fromJson(data),
              ),
      );
    } catch (e) {
      if (mounted) notice(e.toString());
    }
  }

  void setFilters(String value, String status) => setState(() {
    search = value;
    filter = status;
  });
  Future<void> showTasks() async {
    final data = await content;
    if (!mounted) return;
    await open(
      Scaffold(
        appBar: AppBar(
          title: const Text('Công việc trước đây'),
          actions: [
            _InboxButton(owner: owner, storePath: path, readOnly: suspended),
          ],
        ),
        body: ListView(
          padding: const EdgeInsets.all(18),
          children: [
            _TaskList(
              refreshToken: content,
              owner: owner,
              readOnly: suspended,
              members: (data['members'] as List? ?? [])
                  .where((m) => m['active'] == true && m['role'] == 'staff')
                  .cast<Json>()
                  .toList(),
            ),
          ],
        ),
      ),
    );
  }

  String receiptScope = 'all';
  String? receiptAssignee;

  void showReceiptWork(String scope, {String? assignee}) {
    switchTab(
      tabs.indexWhere((item) => item.$1 == 'Phiếu tiếp nhận'),
      scope: scope,
      assignee: assignee,
    );
  }

  void switchTab(int i, {String scope = 'all', String? assignee}) =>
      setState(() {
        final changed = index != i;
        index = i;
        receiptScope = scope;
        receiptAssignee = assignee;
        if (changed &&
            (admin ||
                ['Tổng quan', 'Lịch sử', 'Phiếu tiếp nhận'].contains(tab))) {
          content = load();
        }
        search = '';
        filter = 'all';
      });
  @override
  Widget build(BuildContext context) {
    final wide =
        MediaQuery.sizeOf(context).width >= 940 &&
        MediaQuery.sizeOf(context).height >= 600;
    final items = tabs;
    final profile = ListTile(
      leading: CircleAvatar(
        backgroundColor: mint,
        foregroundColor: teal,
        child: Text((user['name'] as String).characters.first.toUpperCase()),
      ),
      title: Text(user['name'], maxLines: 1, overflow: TextOverflow.ellipsis),
      subtitle: Text(role),
      onTap: () => switchTab(items.length - 1),
    );
    return Scaffold(
      body: SafeArea(
        child: Row(
          children: [
            if (wide)
              Container(
                width: 254,
                decoration: const BoxDecoration(
                  color: Colors.white,
                  border: Border(right: BorderSide(color: AppColors.line)),
                ),
                padding: const EdgeInsets.symmetric(
                  horizontal: 16,
                  vertical: 26,
                ),
                child: Material(
                  color: Colors.white,
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      const Padding(
                        padding: EdgeInsets.only(left: 12, bottom: 38),
                        child: Brand(),
                      ),
                      for (final (i, t) in items.indexed)
                        Padding(
                          padding: const EdgeInsets.only(bottom: 6),
                          child: ListTile(
                            selected: index == i,
                            selectedTileColor: mint,
                            selectedColor: teal,
                            shape: RoundedRectangleBorder(
                              borderRadius: BorderRadius.circular(13),
                            ),
                            leading: Icon(t.$2),
                            title: Text(
                              t.$1,
                              style: const TextStyle(
                                fontWeight: FontWeight.w600,
                              ),
                            ),
                            onTap: () => switchTab(i),
                          ),
                        ),
                      const Spacer(),
                      const Divider(),
                      gap,
                      profile,
                    ],
                  ),
                ),
              ),
            Expanded(
              child: Column(
                children: [
                  Container(
                    color: Colors.white,
                    padding: EdgeInsets.symmetric(
                      horizontal: wide ? 34 : 16,
                      vertical: 12,
                    ),
                    child: Row(
                      children: [
                        if (!wide) ...[
                          const Brand(),
                          const SizedBox(width: 12),
                        ] else ...[
                          const Icon(Icons.storefront_outlined, color: teal),
                          const SizedBox(width: 10),
                        ],
                        Expanded(
                          child: Text(
                            store?['name'] ?? role,
                            textAlign: wide ? TextAlign.left : TextAlign.right,
                            overflow: TextOverflow.ellipsis,
                            style: TextStyle(
                              fontSize: wide ? 17 : 14,
                              fontWeight: FontWeight.w600,
                            ),
                          ),
                        ),
                        if (store != null && !admin)
                          _InboxButton(
                            owner: owner,
                            storePath: path,
                            readOnly: suspended,
                          ),
                        IconButton(
                          onPressed: reload,
                          tooltip: 'Làm mới',
                          icon: const Icon(Icons.refresh_rounded, color: muted),
                        ),
                      ],
                    ),
                  ),
                  if (suspended)
                    ColoredBox(
                      color: Theme.of(context).colorScheme.errorContainer,
                      child: const ListTile(
                        leading: Icon(Icons.pause_circle_outline),
                        title: Text('Cửa hàng đang tạm ngừng hoạt động'),
                        subtitle: Text(
                          'Bạn vẫn có thể tra cứu dữ liệu đã lưu.',
                        ),
                      ),
                    ),
                  Expanded(
                    child: tab == 'Tra cứu'
                        ? KnowledgeScreen(
                            storePath: path,
                            owner: owner,
                            readOnly: suspended,
                          )
                        : RefreshIndicator(
                            onRefresh: reload,
                            child: FutureBuilder<Json>(
                              key: ValueKey(tab),
                              future: content,
                              builder: (context, snapshot) {
                                final data = snapshot.data ?? {};
                                return Align(
                                  alignment: Alignment.topCenter,
                                  child: ConstrainedBox(
                                    constraints: const BoxConstraints(
                                      maxWidth: 1160,
                                    ),
                                    child: ListView(
                                      key: ValueKey(tab),
                                      physics:
                                          const AlwaysScrollableScrollPhysics(),
                                      padding: EdgeInsets.all(wide ? 34 : 18),
                                      children: [
                                        Text(tab, style: heading),
                                        small,
                                        Text(
                                          tab == 'Tổng quan'
                                              ? 'Xin chào, ${user['name']}  ·  $role'
                                              : tab == 'Phiếu tiếp nhận'
                                              ? 'Tra cứu tình trạng thiết bị lúc nhận'
                                              : tab == 'Lịch sử'
                                              ? (owner
                                                    ? 'Công việc và lượt kiểm tra của cửa hàng'
                                                    : 'Công việc và lượt kiểm tra của bạn')
                                              : tab == 'Thành viên'
                                              ? 'Quản lý quyền truy cập cửa hàng'
                                              : tab == 'Cửa hàng'
                                              ? 'Quản lý cửa hàng và trạng thái hoạt động'
                                              : user['email'],
                                          style: note,
                                        ),
                                        const SizedBox(height: 24),
                                        if (tab == 'Tài khoản')
                                          ...accountPanel()
                                        else if (snapshot.hasError) ...[
                                          Text('${snapshot.error}'),
                                          gap,
                                          OutlinedButton(
                                            onPressed: reload,
                                            child: const Text('Tải lại'),
                                          ),
                                        ] else if (!snapshot.hasData)
                                          const Center(
                                            child: CircularProgressIndicator(),
                                          )
                                        else if (tab == 'Đơn đăng ký')
                                          ...applicationQueue(
                                            data['applications'] ?? [],
                                          )
                                        else if (admin)
                                          ...platform(data['stores'])
                                        else if (store == null)
                                          applicationStatus(
                                            widget.data['application'],
                                          )
                                        else if (tab == 'Phiếu tiếp nhận')
                                          _ReceiptList(
                                            owner: owner,
                                            initialScope: receiptScope,
                                            initialAssignee: receiptAssignee,
                                            initialAssigneeName:
                                                (data['members'] as List? ?? [])
                                                    .cast<Json>()
                                                    .where(
                                                      (m) =>
                                                          m['account'] ==
                                                          receiptAssignee,
                                                    )
                                                    .firstOrNull?['name'],
                                            refreshToken: content,
                                            initial: data['receipts'],
                                            staff: !owner && !suspended,
                                            open: open,
                                          )
                                        else if (tab == 'Thành viên')
                                          ...members(data['members'])
                                        else if (tab == 'Lịch sử') ...[
                                          ...history(),
                                          if (data['receipts']['work']
                                              case final Json work)
                                            ...receiptWorkDashboard(
                                              work,
                                              data['members'] ?? [],
                                            ),
                                          ...legacyScans(data),
                                        ] else
                                          ...dashboard(data),
                                      ],
                                    ),
                                  ),
                                );
                              },
                            ),
                          ),
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
      bottomNavigationBar: wide
          ? null
          : NavigationBar(
              labelBehavior: items.length > 4
                  ? NavigationDestinationLabelBehavior.onlyShowSelected
                  : NavigationDestinationLabelBehavior.alwaysShow,
              selectedIndex: index,
              onDestinationSelected: switchTab,
              destinations: items
                  .map(
                    (t) => NavigationDestination(icon: Icon(t.$2), label: t.$1),
                  )
                  .toList(),
            ),
    );
  }

  List<Widget> history() => [
    if (owner)
      historyLink(
        Icons.receipt_long_outlined,
        'Nhật ký',
        () => open(_AuditHistory(storePath: path)),
      ),
    historyLink(Icons.history, 'Công việc trước đây', showTasks),
    historyLink(
      Icons.phone_android,
      'Điện thoại',
      () => open(const HistoryScreen()),
      subtitle: 'Theo ngày và phiên chụp',
    ),
    historyLink(
      Icons.keyboard_alt_outlined,
      'Bàn phím',
      () => open(const KeyboardHistoryScreen()),
      subtitle: 'Ảnh và kết quả phân tích',
    ),
  ];

  Widget historyLink(
    IconData icon,
    String title,
    VoidCallback onTap, {
    String? subtitle,
  }) => Card(
    margin: const EdgeInsets.only(bottom: 12),
    child: ListTile(
      minTileHeight: 72,
      minVerticalPadding: 10,
      contentPadding: const EdgeInsets.symmetric(horizontal: 16),
      titleAlignment: ListTileTitleAlignment.center,
      leading: badge(icon),
      title: Text(title, style: titleStyle),
      subtitle: subtitle == null ? null : Text(subtitle, style: note),
      trailing: const Icon(Icons.chevron_right, color: muted),
      onTap: onTap,
    ),
  );

  List<Widget> receiptWorkDashboard(Json summary, List members) {
    final employees = summary['employees'] as Json? ?? {};
    final activeStaff = members.where(
      (m) => m['role'] == 'staff' && m['active'] == true,
    );
    return [
      panel([
        Text(
          owner ? 'Công việc của cửa hàng' : 'Công việc của tôi',
          style: titleStyle,
        ),
        for (final (key, label, scope, icon) in [
          (
            'in_progress',
            'Việc đang xử lý',
            owner ? 'processing' : 'mine',
            Icons.pending_actions_outlined,
          ),
          if (owner)
            (
              'unassigned',
              'Chưa giao',
              'unassigned',
              Icons.assignment_ind_outlined,
            ),
          ('completed', 'Đã hoàn thành', 'completed', Icons.task_alt_outlined),
          (
            'total',
            owner ? 'Tổng số công việc' : 'Tổng số việc của tôi',
            owner ? 'all' : 'work',
            Icons.list_alt_outlined,
          ),
        ])
          ListTile(
            contentPadding: EdgeInsets.zero,
            leading: Icon(icon),
            title: Text(label),
            trailing: Text('${summary[key]}', style: titleStyle),
            onTap: () => showReceiptWork(scope),
          ),
        if (owner && activeStaff.isNotEmpty) ...[
          const Divider(),
          const Text('Việc đang xử lý theo nhân viên', style: titleStyle),
          for (final employee in activeStaff)
            ListTile(
              contentPadding: EdgeInsets.zero,
              title: Text(employee['name']),
              trailing: Text('${employees[employee['account']] ?? 0}'),
              onTap: () =>
                  showReceiptWork('processing', assignee: employee['account']),
            ),
        ],
      ]),
      gap,
    ];
  }

  List<Widget> dashboard(Json data) {
    final receipts = data['receipts'] as Json;
    final statsReceipts = receipts['stats'] as Json;
    final recent = (receipts['items'] as List).cast<Json>().take(6);
    return [
      panel([
        Text(
          owner || suspended ? 'Giám sát tiếp nhận' : 'Tiếp nhận thiết bị',
          style: titleStyle,
        ),
        gap,
        Text(
          "${statsReceipts['today']} phiếu hôm nay · ${statsReceipts['total']} phiếu đã lưu",
          style: note,
        ),
        if (owner)
          Text(
            "${statsReceipts['inconclusive']} phiếu chưa đủ cơ sở kết luận",
            style: note,
          ),
        gap,
        Wrap(
          spacing: 12,
          runSpacing: 8,
          children: [
            if (!owner && !suspended)
              FilledButton.icon(
                onPressed: () => open(const _ReceiptForm()),
                icon: const Icon(Icons.add),
                label: const Text('Tiếp nhận thiết bị'),
              ),
            OutlinedButton(
              onPressed: () =>
                  switchTab(tabs.indexWhere((t) => t.$1 == 'Phiếu tiếp nhận')),
              child: const Text('Xem phiếu tiếp nhận'),
            ),
          ],
        ),
      ]),
      gap,
      const Text('Phiếu tiếp nhận gần đây', style: titleStyle),
      small,
      if (recent.isEmpty) const Text('Chưa có phiếu tiếp nhận.', style: note),
      for (final receipt in recent) _ReceiptTile(receipt: receipt, open: open),
    ];
  }

  List<Widget> legacyScans(Json data) {
    final counts = data['counts'] as List;
    final total = counts.fold<int>(0, (a, b) => a + (b['total'] as int));
    final review = counts.fold<int>(0, (a, b) => a + (b['review'] as int));
    final list = data['recent'] as List;
    final stats = [
      ('Lượt kiểm tra', total, Icons.fact_check_outlined, teal, mint),
      (
        'Cần xem lại',
        review,
        Icons.flag_outlined,
        const Color(0xffa65b08),
        const Color(0xfffff0d6),
      ),
    ];
    return [
      if (!owner && !suspended)
        LayoutBuilder(
          builder: (context, c) {
            final wide = c.maxWidth > 690;
            final actions = Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  'Kiểm tra thiết bị',
                  style: heading.copyWith(fontSize: 22),
                ),
                small,
                const Text(
                  'Chọn loại thiết bị để chụp hoặc tải ảnh lên.',
                  style: note,
                ),
                gap,
                Wrap(
                  spacing: 10,
                  runSpacing: 10,
                  children: [
                    FilledButton.icon(
                      onPressed: () => open(const CaptureScreen()),
                      icon: const Icon(Icons.smartphone, size: 19),
                      label: const Text('Điện thoại'),
                    ),
                    OutlinedButton.icon(
                      style: OutlinedButton.styleFrom(
                        backgroundColor: Colors.white,
                      ),
                      onPressed: () => open(const KeyboardCaptureScreen()),
                      icon: const Icon(Icons.keyboard_alt_outlined),
                      label: const Text('Bàn phím'),
                    ),
                  ],
                ),
              ],
            );
            return Container(
              decoration: BoxDecoration(
                borderRadius: BorderRadius.circular(22),
                gradient: const LinearGradient(
                  colors: [Color(0xffddf7ef), Color(0xffe0efff)],
                ),
              ),
              padding: EdgeInsets.all(wide ? 26 : 18),
              child: wide
                  ? Row(
                      children: [
                        Expanded(child: actions),
                        SizedBox(width: 235, child: illustration()),
                      ],
                    )
                  : actions,
            );
          },
        ),
      gap,
      LayoutBuilder(
        builder: (context, c) {
          final cols = c.maxWidth >= 730 ? stats.length : 2;
          return Wrap(
            spacing: 12,
            runSpacing: 12,
            children: [
              for (final (label, count, icon, color, fill) in stats)
                SizedBox(
                  width: (c.maxWidth - 12 * (cols - 1)) / cols,
                  child: panel([
                    Row(
                      children: [
                        badge(icon, color: color, fill: fill),
                        const SizedBox(width: 12),
                        Expanded(child: Text('$count', style: heading)),
                      ],
                    ),
                    small,
                    Text(label, style: note),
                  ], padding: 14),
                ),
            ],
          );
        },
      ),
      const SizedBox(height: 24),
      panel([
        const Text('Kiểm tra gần đây', style: titleStyle),
        small,
        if (list.isEmpty)
          const Padding(
            padding: EdgeInsets.symmetric(vertical: 22),
            child: Text(
              'Chưa có kết quả kiểm tra.',
              style: note,
              textAlign: TextAlign.center,
            ),
          ),
        for (final item in list) ...[
          const Divider(),
          ListTile(
            contentPadding: EdgeInsets.zero,
            leading: badge(
              item['kind'] == 'phone'
                  ? Icons.smartphone
                  : Icons.keyboard_alt_outlined,
              color: blue,
              fill: sky,
            ),
            title: Text(
              item['device'] ??
                  (item['kind'] == 'phone' ? 'Điện thoại' : 'Bàn phím'),
            ),
            subtitle: Text(
              '${item['author']} · ${stamp(item['created'])}\n${['insufficient_evidence', 'needs_review', 'processing_error'].contains(item['status'])
                  ? 'Cần kiểm tra lại'
                  : item['defect'] == true
                  ? 'Có dấu hiệu lỗi'
                  : 'Đã phân tích'}',
            ),
            trailing: const Icon(Icons.chevron_right),
            onTap: () => recent(item),
          ),
        ],
      ]),
    ];
  }
}
