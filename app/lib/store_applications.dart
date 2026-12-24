part of 'workspace.dart';

extension _StoreApplications on _WorkspaceState {
  Widget applicationStatus(Json? application) {
    final pending = application?['status'] == 'pending';
    final rejected = application?['status'] == 'rejected';
    return panel([
      Icon(
        pending ? Icons.hourglass_top : Icons.storefront_outlined,
        color: teal,
        size: 46,
      ),
      gap,
      Text(
        pending
            ? 'Đơn đang chờ duyệt'
            : rejected
            ? 'Đơn đăng ký đã bị từ chối'
            : 'Chờ được thêm vào cửa hàng',
        style: titleStyle,
        textAlign: TextAlign.center,
      ),
      gap,
      if (application != null)
        Text("${application['name']} · ${stamp(application['created'])}"),
      if (rejected) Text("Lý do · ${application!['reason']}"),
      if (pending)
        Text(
          "Kết quả xét duyệt sẽ được gửi đến ${user['email']}.",
          style: note,
        ),
      if (!pending) ...[
        const Text(
          'Để làm chủ cửa hàng, hãy gửi đơn cho quản trị viên. Nếu là nhân viên, hãy cung cấp email cho chủ cửa hàng.',
          style: note,
        ),
        gap,
        FilledButton.icon(
          icon: const Icon(Icons.add_business_outlined),
          label: Text(
            rejected ? 'Gửi lại đơn đăng ký' : 'Đăng ký làm chủ cửa hàng',
          ),
          onPressed: () => form(
            'Đăng ký làm chủ cửa hàng',
            '/me/store-applications',
            [
              ('name', 'Tên cửa hàng', application?['name'] as String? ?? ''),
              (
                'contact',
                'Thông tin liên hệ (tùy chọn)',
                application?['contact'] as String? ?? '',
              ),
            ],
            description: "Gửi đơn bằng email ${user['email']}.",
          ),
        ),
      ],
      small,
      TextButton(onPressed: reload, child: const Text('Kiểm tra lại')),
    ]);
  }

  List<Widget> applicationQueue(List applications) => [
    if (applications.isEmpty) panel([const Text('Chưa có đơn chờ duyệt.')]),
    for (final item in applications.cast<Json>()) ...[
      panel([
        Text(item['name'], style: titleStyle),
        Text("${item['applicant_name']} · ${item['email']}"),
        if (item['contact'] != '') Text(item['contact']),
        Text("Gửi ngày ${stamp(item['created'])}", style: note),
        gap,
        Wrap(
          spacing: 10,
          children: [
            FilledButton(
              onPressed: () => reviewApplication(item, true),
              child: const Text('Duyệt'),
            ),
            OutlinedButton(
              onPressed: () => reviewApplication(item, false),
              child: const Text('Từ chối'),
            ),
          ],
        ),
      ]),
      gap,
    ],
  ];

  Future<void> reviewApplication(Json app, bool approve) => form(
    approve ? 'Duyệt đơn đăng ký' : 'Từ chối đơn đăng ký',
    "/platform/store-applications/${app['id']}/review",
    approve ? [] : [('reason', 'Lý do từ chối', '')],
    extra: {'status': approve ? 'approved' : 'rejected'},
    description: approve
        ? "Tạo cửa hàng ${app['name']} và cấp quyền chủ cửa hàng cho ${app['email']}?"
        : "Lý do sẽ được gửi đến ${app['email']}.",
  );
}
