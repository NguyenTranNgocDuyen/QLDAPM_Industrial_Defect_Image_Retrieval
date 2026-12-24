import 'dart:convert';
import 'package:cosmetic_inspector/workspace.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

void main() {
  for (final action in ['submit', 'approve', 'rework']) {
    testWidgets(
      'Task detail performs $action and displays the submitted report',
      (tester) async {
        final owner = action != 'submit';
        const date = '2027-01-12T09:00:00Z';
        final image = {
          'id': 'image-001',
          'roundId': 'r1',
          'sessionId': 's1',
          'round': 1,
          'usable': true,
          'created': date,
          'author': 'Lan',
        };
        final report = <String, dynamic>{
          'roundId': 'r1',
          'round': 1,
          'author': 'Lan',
          'submitted': date,
          'conclusion': 'defect',
          'note': 'Xước phím',
          'imageIds': ['image-001'],
        };
        final task = <String, dynamic>{
          'id': 'job',
          'device': 'Bàn phím mẫu',
          'kind': 'keyboard',
          'assignee': 'staff',
          'assignee_name': 'Lan',
          'priority': 'normal',
          'scheduled': date,
          'due': date,
          'roundId': 'r1',
          'version': 2,
          'results': [image],
          'status': owner ? 'pending_review' : 'in_progress',
          'submissions': [if (owner) report],
        };
        var sent = 0;
        Future<void> tap(String label) async {
          final found = find.text(label).last;
          await tester.ensureVisible(found);
          await tester.tap(found);
          await tester.pumpAndSettle();
        }

        await http.runWithClient(
          () async {
            await tester.pumpWidget(
              MaterialApp(
                home: Workspace(
                  data: {
                    'user': {
                      'name': 'Lan',
                      'email': 'staff@example.test',
                      'id': 'staff',
                      'admin': false,
                    },
                    'store': {
                      'name': 'Cửa hàng',
                      'id': 'shop',
                      'role': owner ? 'owner' : 'staff',
                    },
                  },
                ),
              ),
            );
            await tester.pumpAndSettle();
            await tester.tap(find.byIcon(Icons.history_rounded).last);
            await tester.pumpAndSettle();
            await tap('Công việc trước đây');
            await tap('Bàn phím mẫu');
            if (!owner) {
              expect(find.text('Duyệt hoàn thành'), findsNothing);
              await tap('Ảnh bàn phím');
              await tap('12/01/2027 · 16:00 · image-00');
              await tap('Kết luận ngoại quan');
              await tap('Có lỗi');
              await tester.enterText(find.byType(TextField).last, 'Xước phím');
              await tap('Nộp để duyệt');
            } else {
              expect(find.text('Nộp để duyệt'), findsNothing);
              if (action == 'rework') {
                await tap('Yêu cầu kiểm tra lại');
                expect(sent, 0);
                await tester.enterText(
                  find.byType(TextField).last,
                  'Chụp lại góc trái',
                );
                await tap('Yêu cầu kiểm tra lại');
              } else {
                await tap('Duyệt hoàn thành');
              }
            }
            expect(sent, 1);
            expect(find.text('Bản nộp · Đợt 1'), findsOneWidget);
            expect(find.text('Xước phím'), findsOneWidget);
            if (action == 'rework') {
              expect(find.text('Lý do: Chụp lại góc trái'), findsOneWidget);
            }
            await tester.pumpWidget(const SizedBox.shrink());
          },
          () => MockClient((req) async {
            Object body;
            switch (req.url.path) {
              case '/api/notifications':
                body = {'unread': 0};
              case '/api/overview':
                body = {'recent': [], 'counts': []};
              case '/api/receipts':
                body = {
                  'items': [],
                  'stats': {'total': 0, 'today': 0, 'inconclusive': 0},
                };
              case '/api/stores/shop/members':
              case '/api/stores/shop/audit':
                body = [];
              case '/api/tasks':
                body = [task];
              case '/api/tasks/job':
                body = task;
              case '/api/tasks/job/actions':
                final payload = jsonDecode(req.body);
                expect(payload['action'], action);
                expect(payload['roundId'], 'r1');
                expect(payload['version'], 2);
                sent++;
                if (!owner) {
                  expect(payload['imageIds'], ['image-001']);
                  expect(payload['note'], 'Xước phím');
                  expect(payload['conclusion'], 'defect');
                } else {
                  report.addAll({
                    'decision': action,
                    'reviewer': 'Chủ',
                    'reviewed': date,
                    'reason': payload['reason'],
                  });
                }
                task.addAll({
                  'version': 3,
                  'submissions': [report],
                  'status': {
                    'submit': 'pending_review',
                    'approve': 'completed',
                    'rework': 'rework',
                  }[action],
                });
                body = {'status': task['status']};
              default:
                throw StateError(req.url.path);
            }
            return http.Response.bytes(utf8.encode(jsonEncode(body)), 200);
          }),
        );
      },
    );
  }
}
