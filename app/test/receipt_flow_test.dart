import 'dart:convert';
import 'package:cosmetic_inspector/core/services/session.dart';
import 'package:cosmetic_inspector/features/keyboard_inspection/presentation/keyboard_capture_screen.dart';
import 'package:cosmetic_inspector/workspace.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

Widget workspace(String role) => MaterialApp(
  home: Workspace(
    data: {
      'user': {
        'id': role,
        'name': 'Lan',
        'email': 'lan@example.test',
        'admin': false,
      },
      'store': {'id': 'shop', 'name': 'Cửa hàng', 'role': role},
    },
  ),
);

http.Response reply(Object body) =>
    http.Response.bytes(utf8.encode(jsonEncode(body)), 200);
const stats = {'total': 0, 'today': 0, 'inconclusive': 0};

void main() {
  for (final role in ['owner', 'staff']) {
    testWidgets('receipt work queue and action for $role', (tester) async {
      tester.view.physicalSize = const Size(390, 820);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      final owner = role == 'owner';
      final scope = owner ? 'unassigned' : 'mine';
      final item = <String, dynamic>{
        'id': 'receipt-1',
        'kind': 'keyboard',
        'device': 'Bàn phím công việc',
        'created': '2026-12-22T08:00:00Z',
        'author': 'Lan',
        'conclusion': 'inconclusive',
        'reported_issue': 'Kiểm tra',
        'work_status': owner ? 'unassigned' : 'in_progress',
        'work_version': 1,
        'images': [],
        'history': [],
        'canWork': !owner,
        'assignmentStore': owner ? 'shop' : null,
      };
      bool filtered = false, changed = false;
      await http.runWithClient(
        () async {
          await tester.pumpWidget(workspace(role));
          await tester.pumpAndSettle();
          Future<void> tap(String label) async {
            final target = find.text(label).last;
            await tester.ensureVisible(target);
            await tester.tap(target);
            await tester.pumpAndSettle();
          }

          await tap('Xem phiếu tiếp nhận');
          if (!owner) {
            void expectLastRow() {
              double top(String label) =>
                  tester.getCenter(find.widgetWithText(ChoiceChip, label)).dy;
              expect(
                top('Đã hoàn thành'),
                greaterThan(top('Công việc của tôi')),
              );
              expect(top('Đã hoàn thành'), top('Tất cả công việc'));
            }

            expectLastRow();
            await tap('Đã hoàn thành');
            expectLastRow();
            await tap('Tất cả công việc');
            expectLastRow();
          }
          await tap(owner ? 'Chưa giao' : 'Công việc của tôi');
          expect(filtered, isTrue);
          await tap('Bàn phím công việc');
          if (owner) {
            await tap('Giao việc');
            await tap('Minh');
          } else {
            await tap('Trả lại công việc');
            expect(
              tester
                  .widget<FilledButton>(
                    find.widgetWithText(FilledButton, 'Trả lại'),
                  )
                  .onPressed,
              isNull,
            );
            await tester.enterText(find.byType(TextField), 'Cần hỗ trợ');
            await tester.pump();
            await tap('Trả lại');
          }
          expect(changed, isTrue);
          expect(find.text(owner ? 'Đang xử lý' : 'Chưa giao'), findsOneWidget);
          await tester.pumpWidget(const SizedBox.shrink());
        },
        () => MockClient((request) async {
          switch (request.url.path) {
            case '/api/overview':
              return reply({'counts': [], 'recent': []});
            case '/api/receipts':
              filtered = request.url.queryParameters['scope'] == scope;
              return reply({
                'items': filtered ? [item] : [],
                'stats': stats,
              });
            case '/api/stores/shop/members':
              return reply([
                {
                  'role': 'staff',
                  'active': true,
                  'account': 'staff',
                  'email': 'staff@example.test',
                  'name': 'Minh',
                },
              ]);
            case '/api/receipts/receipt-1':
              return reply(item);
            case '/api/receipts/receipt-1/work':
              final body = jsonDecode(request.body);
              expect(body['action'], owner ? 'assign' : 'return');
              expect(body['version'], 1);
              expect(
                owner ? body['assignee'] : body['reason'],
                owner ? 'staff' : 'Cần hỗ trợ',
              );
              item.addAll({
                'work_status': owner ? 'in_progress' : 'unassigned',
                'assignmentStore': null,
                'canWork': false,
              });
              changed = true;
              return reply({});
            case '/api/notifications':
              return reply({'unread': 0, 'items': []});
            default:
              throw StateError(request.url.path);
          }
        }),
      );
    });
  }
  testWidgets('staff can claim an unassigned receipt from the queue', (
    tester,
  ) async {
    bool claimed = false;
    final item = {
      'id': 'claim-receipt',
      'kind': 'keyboard',
      'device': 'Bàn phím chưa giao',
      'author': 'Lan',
      'created': '2026-12-22T08:00:00Z',
      'conclusion': 'inconclusive',
      'reported_issue': 'Kiểm tra',
      'images': [],
    };
    await http.runWithClient(
      () async {
        await tester.pumpWidget(workspace('staff'));
        await tester.pumpAndSettle();
        await tester.tap(find.text('Xem phiếu tiếp nhận'));
        await tester.pumpAndSettle();
        await tester.tap(find.widgetWithText(ChoiceChip, 'Chưa giao'));
        await tester.pumpAndSettle();
        await tester.tap(find.text('Bàn phím chưa giao'));
        await tester.pumpAndSettle();
        await tester.tap(find.text('Nhận việc'));
        await tester.pumpAndSettle();
        expect(claimed, isTrue);
        expect(find.text('Nhận việc'), findsNothing);
        expect(find.text('Đánh dấu hoàn thành'), findsOneWidget);
        expect(find.text('Phụ trách · Lan'), findsOneWidget);
        await tester.pumpWidget(const SizedBox.shrink());
      },
      () => MockClient((request) async {
        switch (request.url.path) {
          case '/api/overview':
            return reply({'counts': [], 'recent': []});
          case '/api/notifications':
            return reply({'unread': 0, 'items': []});
          case '/api/receipts':
            return reply({
              'items': [
                if (request.url.queryParameters['scope'] == 'unassigned' &&
                    !claimed)
                  item,
              ],
              'stats': stats,
            });
          case '/api/receipts/claim-receipt':
            return reply({
              ...item,
              'work_status': claimed ? 'in_progress' : 'unassigned',
              'canClaim': !claimed,
              'canWork': claimed,
              'work_version': claimed ? 2 : 1,
              if (claimed) 'assignee_name': 'Lan',
            });
          case '/api/receipts/claim-receipt/work':
            expect(request.method, 'POST');
            expect(jsonDecode(request.body), {'action': 'claim', 'version': 1});
            claimed = true;
            return reply({});
          default:
            throw StateError(request.url.path);
        }
      }),
    );
  });

  testWidgets(
    'owner opens a returned receipt from the inbox and reassigns it',
    (tester) async {
      bool assigned = false;
      bool read = false;
      const at = '2026-12-22T08:00:00Z';
      await http.runWithClient(
        () async {
          await tester.pumpWidget(workspace('owner'));
          await tester.pumpAndSettle();
          await tester.tap(find.byTooltip('Thông báo'));
          await tester.pumpAndSettle();
          expect(find.textContaining('Sai chuyên môn'), findsOneWidget);
          await tester.tap(find.text('Phiếu ABC được trả lại'));
          await tester.pumpAndSettle();
          expect(read, isTrue);
          expect(find.text('Trả lại · Sai chuyên môn'), findsOneWidget);
          await tester.tap(find.text('Giao việc'));
          await tester.pumpAndSettle();
          await tester.tap(find.text('Minh'));
          await tester.pumpAndSettle();
          expect(assigned, isTrue);
          expect(
            find.text('Đã giao phiếu và thông báo cho nhân viên.'),
            findsOneWidget,
          );
          await tester.pumpWidget(const SizedBox.shrink());
        },
        () => MockClient((request) async {
          switch (request.url.path) {
            case '/api/overview':
              return reply({'counts': [], 'recent': []});
            case '/api/receipts':
              return reply({'items': [], 'stats': stats});
            case '/api/stores/shop/members':
              return reply([
                {
                  'role': 'staff',
                  'active': true,
                  'name': 'Minh',
                  'email': 'minh@example.test',
                  'account': 'second',
                },
              ]);
            case '/api/notifications':
              return reply({
                'unread': 1,
                'items': [
                  {
                    'id': '7',
                    'kind': 'store_message',
                    'receipt': 'abc',
                    'title': 'Phiếu ABC được trả lại',
                    'message': 'Sai chuyên môn',
                    'sender_name': 'Lan',
                    'created': at,
                  },
                ],
              });
            case '/api/notifications/7':
              read = true;
              return reply({'ok': true, 'receipt': 'abc'});
            case '/api/receipts/abc':
              return reply({
                'id': 'abc',
                'device': 'Máy thử',
                'author': 'Lan',
                'created': at,
                'kind': 'phone',
                'conclusion': 'inconclusive',
                'reported_issue': 'Kiểm tra',
                'images': [],
                'work_status': assigned ? 'in_progress' : 'unassigned',
                'assignmentStore': assigned ? null : 'shop',
                'work_version': 1,
                'history': [
                  {
                    'action': 'return',
                    'reason': 'Sai chuyên môn',
                    'actor_name': 'Lan',
                    'created': at,
                  },
                ],
              });
            case '/api/receipts/abc/work':
              expect(jsonDecode(request.body), {
                'action': 'assign',
                'assignee': 'second',
                'version': 1,
              });
              assigned = true;
              return reply({});
            default:
              throw StateError(request.url.path);
          }
        }),
      );
    },
  );
  testWidgets('staff corrects an invalid phone and saves without a note', (
    tester,
  ) async {
    const captureFields = {
      'inspectionId': 'capture-id',
      'status': 'processing_error',
      'analysis': {'provider': 'gemini'},
    };
    const capture = {
      ...captureFields,
      'summary': {
        'reasons': ['503'],
      },
    };
    const savedCapture = {
      ...captureFields,
      'summary': {
        'reasons': [
          'Gemini tạm thời không sẵn sàng (HTTP 503). Vui lòng thử lại sau.',
        ],
      },
    };
    Json? saved;
    await http.runWithClient(
      () async {
        await tester.pumpWidget(workspace('staff'));
        await tester.pumpAndSettle();
        Future<void> tap(String title) async {
          final target = find.text(title).last;
          await tester.ensureVisible(target);
          await tester.tap(target);
          await tester.pumpAndSettle();
        }

        Future<void> enter(String label, String text) async {
          final target = find.widgetWithText(TextFormField, label);
          await tester.ensureVisible(target);
          await tester.enterText(target, text);
          await tester.pumpAndSettle();
        }

        await tap('Tiếp nhận thiết bị');
        await tap('Điện thoại');
        await tap('Bàn phím');
        await tap('Chụp hoặc chọn ảnh');
        final screen = tester.element(find.byType(KeyboardCaptureScreen));
        expect((screen.widget as KeyboardCaptureScreen).intake, isTrue);
        expect((screen.widget as KeyboardCaptureScreen).deviceName, 'Bàn phím');
        Navigator.of(screen).pop(<Json>[capture]);
        await tester.pumpAndSettle();
        await enter('Tên khách hàng', 'Khách thử');
        await enter('Số điện thoại khách', '0868');
        await enter('Tên thiết bị', 'Bàn phím mẫu');
        await enter('Vấn đề khách báo', 'Kẹt phím');
        await tester.ensureVisible(find.text('Đánh giá sơ bộ của AI'));
        expect(
          find.text('AI chưa phân tích được. Kiểm tra thủ công.\n503'),
          findsOneWidget,
        );
        await tap('Xác nhận ngoại quan');
        await tap('Có lỗi ngoại quan');
        await tap('Lưu phiếu tiếp nhận');
        expect(find.text('Số điện thoại không hợp lệ'), findsOneWidget);
        expect(saved, isNull);
        await enter('Số điện thoại khách', '0900 000 123');
        await tester.scrollUntilVisible(
          find.text('Lưu phiếu tiếp nhận'),
          200,
          scrollable: find
              .descendant(
                of: find.byType(ListView),
                matching: find.byType(Scrollable),
              )
              .first,
        );
        await tap('Lưu phiếu tiếp nhận');
        expect(find.text('Chi tiết phiếu tiếp nhận'), findsOneWidget);
        expect(find.text('Khách thử'), findsOneWidget);
        expect(find.text('0900000123'), findsOneWidget);
        expect(find.text('Kẹt phím'), findsOneWidget);
        expect(find.text('Có lỗi ngoại quan'), findsOneWidget);
        expect(
          find.text('AI chưa phân tích được. Kiểm tra thủ công.\n503'),
          findsOneWidget,
        );
        expect(find.textContaining('Gemini'), findsNothing);
        expect(saved?['imageIds'], ['capture-id']);
        expect(saved?['customerName'], 'Khách thử');
        expect(saved?['customerPhone'], '0900 000 123');
        expect(saved?['note'], '');
        expect(saved?['conclusion'], 'defect');
        expect(saved?['kind'], 'keyboard');
        await tester.pumpWidget(const SizedBox.shrink());
      },
      () => MockClient((request) async {
        switch (request.url.path) {
          case '/api/overview':
            return reply({'counts': [], 'recent': []});
          case '/api/notifications':
            return reply({'unread': 0});
          case '/api/receipts' when request.method == 'POST':
            saved = jsonDecode(request.body);
            return reply({'id': 'receipt'});
          case '/api/receipts':
            return reply({'items': [], 'stats': stats});
          case '/api/receipts/receipt':
            return reply({
              'id': 'receipt',
              'kind': 'keyboard',
              'device': saved!['device'],
              'author': 'Lan',
              'customer_name': saved!['customerName'],
              'customer_phone': '0900000123',
              'created': '2027-01-12T09:00:00Z',
              'reported_issue': saved!['reportedIssue'],
              'conclusion': saved!['conclusion'],
              'note': saved!['note'],
              'images': [
                {'id': 'capture-id', 'result': savedCapture},
              ],
            });
          default:
            throw StateError(request.url.path);
        }
      }),
    );
  });

  for (final recipient in ['minh', 'all']) {
    testWidgets('owner sends an inbox notice with recipient $recipient', (
      tester,
    ) async {
      Json? sent;
      await http.runWithClient(
        () async {
          await tester.pumpWidget(workspace('owner'));
          await tester.pumpAndSettle();
          await tester.tap(find.byTooltip('Thông báo'));
          await tester.pumpAndSettle();
          await tester.tap(find.byTooltip('Gửi thông báo'));
          await tester.pumpAndSettle();
          await tester.tap(find.text('Nhân viên nhận thông báo'));
          await tester.pumpAndSettle();
          expect(find.text('Đã nghỉ · off@example.test'), findsNothing);
          await tester.tap(
            find
                .text(
                  recipient == 'all'
                      ? 'Tất cả nhân viên'
                      : 'Minh · minh@example.test',
                )
                .last,
          );
          await tester.pumpAndSettle();
          await tester.enterText(
            find.widgetWithText(TextFormField, 'Tiêu đề'),
            'Ca chiều',
          );
          await tester.enterText(
            find.widgetWithText(TextFormField, 'Nội dung'),
            'Đối chiếu các phiếu lúc bàn giao.',
          );
          await tester.tap(find.widgetWithText(FilledButton, 'Gửi'));
          await tester.pumpAndSettle();
          expect(sent?['recipient'], recipient);
          expect(sent?['title'], 'Ca chiều');
          expect(find.text('Đã tiếp nhận yêu cầu gửi.'), findsOneWidget);
          expect(find.text('Ca chiều'), findsOneWidget);
          expect(
            find.textContaining(
              recipient == 'all' ? 'Tất cả nhân viên · 1 người' : 'Minh',
            ),
            findsOneWidget,
          );
          await tester.tap(find.text('Ca chiều'));
          await tester.pumpAndSettle();
          expect(
            find.text('Đối chiếu các phiếu lúc bàn giao.'),
            findsOneWidget,
          );
          await tester.tap(find.text('Đóng'));
          await tester.pumpAndSettle();
          await tester.tap(find.text('Đã nhận'));
          await tester.pumpAndSettle();
          expect(find.text('Ca chiều'), findsNothing);
          await tester.pumpWidget(const SizedBox.shrink());
        },
        () => MockClient((request) async {
          switch (request.url.path) {
            case '/api/overview':
              return reply({'counts': [], 'recent': []});
            case '/api/receipts':
              return reply({'items': [], 'stats': stats});
            case '/api/stores/shop/members':
              return reply([
                {
                  'account': 'minh',
                  'name': 'Minh',
                  'email': 'minh@example.test',
                  'role': 'staff',
                  'active': true,
                },
                {
                  'account': 'off',
                  'name': 'Đã nghỉ',
                  'email': 'off@example.test',
                  'role': 'staff',
                  'active': false,
                },
              ]);
            case '/api/stores/shop/audit':
              return reply([]);
            case '/api/notifications' when request.method == 'POST':
              sent = jsonDecode(request.body);
              return reply({'id': '1'});
            case '/api/notifications/sent':
              return reply({
                'items': [
                  {
                    'id': '1',
                    'title': sent!['title'],
                    'message': sent!['message'],
                    'recipient': recipient == 'all' ? null : recipient,
                    'recipient_name': recipient == 'all' ? null : 'Minh',
                    'recipient_count': 1,
                    'delivered_count': 1,
                    'created': '2026-12-22T08:00:00Z',
                  },
                ],
                'next': null,
              });
            case '/api/notifications':
              return reply({'unread': 0, 'items': []});
            default:
              throw StateError(request.url.path);
          }
        }),
      );
    });
  }
}
