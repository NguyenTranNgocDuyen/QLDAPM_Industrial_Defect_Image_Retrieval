import 'dart:convert';
import 'package:cosmetic_inspector/workspace.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

void main() {
  testWidgets('Owner filters receipt work for a specific employee', (
    tester,
  ) async {
    tester.view.physicalSize = const Size(1200, 900);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    String? selected;
    await http.runWithClient(
      () async {
        await tester.pumpWidget(
          MaterialApp(
            home: Workspace(
              data: {
                'user': {
                  'id': 'owner',
                  'name': 'Chủ',
                  'email': 'owner@example.test',
                  'admin': false,
                },
                'store': {'id': 'shop', 'name': 'Demo', 'role': 'owner'},
              },
            ),
          ),
        );
        await tester.pumpAndSettle();
        await tester.tap(find.byIcon(Icons.history_rounded).first);
        await tester.pumpAndSettle();
        expect(find.text('Việc quá hạn'), findsNothing);
        expect(find.text('Việc hôm nay'), findsNothing);
        expect(find.text('Việc chờ duyệt'), findsNothing);
        const name = 'Lan', count = 2, id = 'one';
        final tile = find.ancestor(
          of: find.text(name),
          matching: find.byType(ListTile),
        );
        expect(
          find.descendant(of: tile, matching: find.text('$count')),
          findsOneWidget,
        );
        await tester.ensureVisible(tile);
        await tester.tap(tile);
        await tester.pumpAndSettle();
        expect(selected, id);
        expect(find.text('Phụ trách: $name'), findsOneWidget);
        expect(find.text('Máy 2'), findsOneWidget);
        await tester.pumpWidget(const SizedBox.shrink());
      },
      () => MockClient((req) async {
        Object body;
        switch (req.url.path) {
          case '/api/receipts':
            if (req.url.queryParameters['scope'] == 'processing') {
              selected = req.url.queryParameters['assignee'];
            }
            body = {
              'items': [
                if (selected == 'one')
                  for (final i in [1, 2])
                    {
                      'id': 'receipt-$i',
                      'device': 'Máy $i',
                      'kind': 'phone',
                      'author': 'Lan',
                      'created': '2027-01-12T00:00:00Z',
                      'conclusion': 'inconclusive',
                    },
              ],
              'stats': {'total': 0, 'today': 0, 'inconclusive': 0},
              'work': {
                'in_progress': 2,
                'completed': 0,
                'unassigned': 0,
                'total': 2,
                'employees': {'one': 2},
              },
            };
          case '/api/overview':
            body = {
              'counts': [],
              'recent': [],
              'tasks': {
                'total': 2,
                'today': 0,
                'pending': 0,
                'overdue': 0,
                'employees': [
                  {'id': 'one', 'name': 'Lan', 'total': 2},
                ],
              },
            };
          case '/api/stores/shop/members':
            body = [
              for (final (id, name) in [('one', 'Lan'), ('two', 'Minh')])
                {'role': 'staff', 'active': true, 'account': id, 'name': name},
            ];
          case '/api/stores/shop/audit':
            body = [];
          case '/api/notifications':
            body = {'unread': 0};
          default:
            throw StateError(req.url.path);
        }
        return http.Response.bytes(utf8.encode(jsonEncode(body)), 200);
      }),
    );
  });
  testWidgets(
    'Staff navigates weeks, opens a reminder and returns to a read inbox',
    (tester) async {
      tester.view.physicalSize = const Size(390, 820);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      final weeks = <String>[];
      final groups = <String?>[];
      String? receiptScope;
      bool read = false, opened = false;
      final task = {
        'id': 'job',
        'device': 'Điện thoại mẫu',
        'kind': 'phone',
        'assignee_name': 'Lan',
        'priority': 'normal',
        'scheduled': '2027-02-01T02:00:00Z',
        'due': '2027-02-01T05:00:00Z',
        'status': 'assigned',
      };
      await http.runWithClient(
        () async {
          await tester.pumpWidget(
            MaterialApp(
              home: Workspace(
                data: {
                  'user': {
                    'id': 'staff',
                    'name': 'Lan',
                    'email': 'lan@example.test',
                    'admin': false,
                  },
                  'store': {'id': 'shop', 'role': 'staff', 'name': 'Cửa hàng'},
                },
              ),
            ),
          );
          await tester.pumpAndSettle();
          expect(find.text('Số việc theo nhân viên'), findsNothing);
          await tester.tap(find.byIcon(Icons.history_rounded).last);
          await tester.pumpAndSettle();
          await tester.ensureVisible(find.text('Việc đang xử lý'));
          await tester.tap(find.text('Việc đang xử lý'));
          await tester.pumpAndSettle();
          expect(receiptScope, 'mine');
          expect(find.text('Không có phiếu tiếp nhận.'), findsOneWidget);
          await tester.tap(find.byIcon(Icons.history_rounded).last);
          await tester.pumpAndSettle();
          await tester.ensureVisible(find.text('Công việc trước đây'));
          await tester.tap(find.text('Công việc trước đây'));
          await tester.pumpAndSettle();
          expect(groups.last, isNull);
          await tester.pumpAndSettle();
          await tester.tap(find.text('Lịch tuần'));
          await tester.pumpAndSettle();
          expect(find.text('Điện thoại mẫu'), findsOneWidget);
          await tester.tap(find.byTooltip('Tuần sau'));
          await tester.pumpAndSettle();
          expect(
            DateTime.parse(
              weeks.last,
            ).difference(DateTime.parse(weeks.first)).inDays,
            7,
          );
          expect(find.text('Điện thoại mẫu'), findsNothing);
          await tester.tap(find.text('Tuần này'));
          await tester.pumpAndSettle();
          expect(weeks.last, weeks.first);
          await tester.tap(find.byTooltip('Thông báo'));
          await tester.pumpAndSettle();
          await tester.tap(find.text('Sắp đến hạn · Điện thoại mẫu'));
          await tester.pumpAndSettle();
          expect(read && opened, isTrue);
          expect(find.text('Chi tiết công việc'), findsOneWidget);
          await tester.tap(find.text('Đóng'));
          await tester.pumpAndSettle();
          expect(find.byIcon(Icons.drafts_outlined), findsOneWidget);
          await tester.pageBack();
          await tester.pumpAndSettle();
          expect(find.byTooltip('Tuần sau'), findsOneWidget);
          await tester.pumpWidget(const SizedBox.shrink());
        },
        () => MockClient((req) async {
          final query = req.url.queryParameters;
          Object body;
          switch (req.url.path) {
            case '/api/receipts':
              if (query.containsKey('scope')) receiptScope = query['scope'];
              body = {
                'items': [],
                'stats': {'total': 0, 'today': 0, 'inconclusive': 0},
                'work': {
                  'in_progress': 1,
                  'completed': 0,
                  'unassigned': 0,
                  'total': 1,
                },
              };
            case '/api/overview':
              body = {
                'recent': [],
                'counts': [],
                'tasks': {
                  'total': 1,
                  'today': 1,
                  'overdue': 0,
                  'pending': 0,
                  'employees': [
                    {'id': 'staff', 'name': 'Lan', 'total': 1},
                  ],
                },
              };
            case '/api/tasks':
              groups.add(query['group']);
              final week = query['week'];
              if (week != null) weeks.add(week);
              body = week == null || week == weeks.first ? [task] : [];
            case '/api/tasks/job':
              opened = true;
              body = task;
            case '/api/notifications':
              body = query['summary'] == '1'
                  ? {'unread': read ? 0 : 1}
                  : {
                      'next': null,
                      'items': [
                        {
                          ...task,
                          'task': 'job',
                          'id': '42',
                          'kind': 'due_soon',
                          'created': task['scheduled'],
                          'read_at': read ? task['scheduled'] : null,
                        },
                      ],
                    };
            case '/api/notifications/42':
              expect(req.method, 'PATCH');
              read = true;
              body = {'ok': true};
            default:
              throw StateError(req.url.path);
          }
          return http.Response.bytes(utf8.encode(jsonEncode(body)), 200);
        }),
      );
    },
  );
}
