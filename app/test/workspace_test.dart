import 'dart:convert';
import 'package:cosmetic_inspector/main.dart';
import 'package:cosmetic_inspector/core/services/session.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

void main() {
  testWidgets('Changing password requires a matching confirmation', (
    tester,
  ) async {
    tester.view.physicalSize = const Size(375, 800);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    FlutterSecureStorage.setMockInitialValues({});
    final passwordChanges = <Json>[];
    await http.runWithClient(
      () async {
        await Session.clear();
        await Session.accept({'token': 'mock'});
        await tester.pumpWidget(const CosmeticInspectorApp());
        await tester.pumpAndSettle();

        await tester.tap(find.text('Tài khoản').last);
        await tester.pumpAndSettle();
        await tester.tap(find.text('Đổi mật khẩu'));
        await tester.pumpAndSettle();

        Finder field(String label) => find.widgetWithText(TextField, label);
        final confirmation = field('Xác nhận mật khẩu mới');
        final confirm = find.widgetWithText(FilledButton, 'Xác nhận');
        expect(tester.widget<TextField>(confirmation).obscureText, isTrue);
        await tester.enterText(field('Mật khẩu hiện tại'), 'current-password');
        await tester.enterText(
          field('Mật khẩu mới (từ 6 ký tự)'),
          'new-password',
        );

        await tester.tap(confirm);
        await tester.pumpAndSettle();
        expect(find.text('Vui lòng điền các trường bắt buộc.'), findsOneWidget);
        expect(passwordChanges, isEmpty);

        await tester.enterText(confirmation, 'different-password');
        await tester.tap(confirm);
        await tester.pumpAndSettle();
        expect(find.text('Mật khẩu xác nhận không khớp.'), findsOneWidget);
        expect(passwordChanges, isEmpty);

        await tester.enterText(confirmation, 'new-password');
        await tester.tap(confirm);
        await tester.pumpAndSettle();
        expect(passwordChanges, [
          {'current': 'current-password', 'password': 'new-password'},
        ]);
        expect(Session.signedIn, isFalse);
        expect(find.byType(AlertDialog), findsNothing);
      },
      () => MockClient((request) async {
        final Object response;
        switch (request.url.path) {
          case '/api/me/store':
            response = {
              'user': {
                'id': 'guest',
                'name': 'QA',
                'email': 'qa@example.test',
                'admin': false,
                'otpVerified': false,
              },
              'store': null,
            };
          case '/api/auth/change-password':
            expect(request.method, 'POST');
            passwordChanges.add(jsonDecode(request.body) as Json);
            response = {'ok': true};
          default:
            fail('Unexpected request ${request.url.path}');
        }
        return http.Response(
          jsonEncode(response),
          200,
          headers: {'content-type': 'application/json; charset=utf-8'},
        );
      }),
    );
  });

  testWidgets('Guest submits a store application and admin reviews it', (
    tester,
  ) async {
    FlutterSecureStorage.setMockInitialValues({});
    bool isAdmin = false;
    Json? application;
    await http.runWithClient(
      () async {
        await Session.clear();
        await Session.accept({'token': 'mock'});
        await tester.pumpWidget(const CosmeticInspectorApp());
        await tester.pumpAndSettle();

        await tester.tap(find.text('Tài khoản').last);
        await tester.pumpAndSettle();
        expect(find.byTooltip('Sửa họ tên'), findsNothing);
        expect(find.text('Đổi mật khẩu'), findsOneWidget);
        await tester.tap(find.text('Trạng thái').last);
        await tester.pumpAndSettle();
        await tester.tap(find.text('Đăng ký làm chủ cửa hàng'));
        await tester.pumpAndSettle();
        await tester.enterText(find.byType(TextField).first, 'Cửa hàng QA');
        await tester.tap(find.text('Xác nhận'));
        await tester.pumpAndSettle();
        expect(find.text('Đơn đang chờ duyệt'), findsOneWidget);
        expect(find.text('Đăng ký làm chủ cửa hàng'), findsNothing);

        isAdmin = true;
        await Session.accept({'token': 'admin'});
        await tester.pumpAndSettle();
        await tester.tap(find.text('Đơn đăng ký').last);
        await tester.pumpAndSettle();
        expect(find.text('Cửa hàng QA'), findsOneWidget);
        await tester.tap(find.text('Từ chối'));
        await tester.pumpAndSettle();
        await tester.enterText(
          find.byType(TextField),
          'Thiếu thông tin liên hệ',
        );
        await tester.tap(find.text('Xác nhận'));
        await tester.pumpAndSettle();
        expect(find.text('Chưa có đơn chờ duyệt.'), findsOneWidget);

        isAdmin = false;
        await Session.accept({'token': 'mock'});
        await tester.pumpAndSettle();
        expect(find.text('Đơn đăng ký đã bị từ chối'), findsOneWidget);
        expect(find.textContaining('Thiếu thông tin liên hệ'), findsOneWidget);
        expect(find.text('Gửi lại đơn đăng ký'), findsOneWidget);
        await tester.pumpWidget(const SizedBox.shrink());
        await Session.clear();
      },
      () => MockClient((request) async {
        Object response;
        switch (request.url.path) {
          case '/api/me/store':
            response = {
              'user': {
                'id': isAdmin ? 'admin' : 'guest',
                'name': 'QA',
                'admin': isAdmin,
                'email': 'qa@example.test',
                'otpVerified': false,
              },
              'store': null,
              'application': application,
            };
          case '/api/me/store-applications':
            final body = jsonDecode(request.body);
            application = {
              'id': 'application',
              'name': body['name'],
              'contact': '',
              'applicant_name': 'QA',
              'email': 'qa@example.test',
              'created': '2026-12-01T00:00:00Z',
              'status': 'pending',
            };
            response = application!;
          case '/api/platform/stores':
            response = [];
          case '/api/platform/store-applications':
            response = [if (application?['status'] == 'pending') application];
          case '/api/platform/store-applications/application/review':
            final body = jsonDecode(request.body);
            expect(body['status'], 'rejected');
            application!.addAll({
              'status': body['status'],
              'reason': body['reason'],
            });
            response = {'ok': true};
          default:
            fail('Unexpected request ${request.url.path}');
        }
        return http.Response(
          jsonEncode(response),
          200,
          headers: {'content-type': 'application/json; charset=utf-8'},
        );
      }),
    );
  });

  testWidgets('Admin confirms status changes and can read the reasons', (
    tester,
  ) async {
    FlutterSecureStorage.setMockInitialValues({});
    const session = {
      'user': {
        'id': 'admin',
        'name': 'Quản trị',
        'email': 'admin@a.test',
        'admin': true,
      },
      'store': null,
    };
    final shop = <String, dynamic>{
      'id': 'first',
      'name': 'Cửa hàng kiểm thử',
      'owner': 'owner@a.test',
      'creator': 'admin@a.test',
      'created': '2026-12-01T00:00:00Z',
      'status': 'active',
      'status_version': 0,
    };
    final events = <Map<String, dynamic>>[];
    await http.runWithClient(
      () async {
        await Session.clear();
        await Session.accept({'token': 'mock'});
        await tester.pumpWidget(const CosmeticInspectorApp());
        await tester.pumpAndSettle();

        Future<void> menu(String item) async {
          await tester.tap(find.byTooltip('Thao tác với Cửa hàng kiểm thử'));
          await tester.pumpAndSettle();
          await tester.tap(find.text(item));
          await tester.pumpAndSettle();
        }

        await menu('Tạm ngừng cửa hàng');
        await tester.tap(find.text('Hủy'));
        await tester.pumpAndSettle();
        expect(events, isEmpty);
        await menu('Tạm ngừng cửa hàng');
        await tester.tap(find.text('Xác nhận'));
        await tester.pumpAndSettle();
        expect(find.text('Vui lòng điền các trường bắt buộc.'), findsOneWidget);
        expect(events, isEmpty);
        await tester.enterText(find.byType(TextField), 'Bảo trì');
        await tester.tap(find.text('Xác nhận'));
        await tester.pumpAndSettle();
        expect(find.text('Tạm ngừng'), findsOneWidget);

        await menu('Mở lại cửa hàng');
        await tester.enterText(find.byType(TextField), 'Bảo trì hoàn tất');
        await tester.tap(find.text('Xác nhận'));
        await tester.pumpAndSettle();
        expect(find.text('Đang hoạt động'), findsOneWidget);
        expect(events.map((event) => event['action']), ['reopen', 'suspend']);

        await menu('Nhật ký thao tác');
        expect(find.textContaining('Lý do · Bảo trì hoàn tất'), findsOneWidget);
        expect(find.textContaining('admin@a.test'), findsAtLeastNWidgets(2));
        await tester.pumpWidget(const SizedBox.shrink());
        await Session.clear();
      },
      () => MockClient((request) async {
        Object response;
        switch (request.url.path) {
          case '/api/me/store':
            response = session;
          case '/api/platform/stores':
            response = [shop];
          case '/api/platform/stores/first/status':
            expect(request.method, 'PATCH');
            final body = jsonDecode(request.body) as Map<String, dynamic>;
            expect(body['version'], shop['status_version']);
            expect(body['reason'], isNotEmpty);
            final suspend = body['status'] == 'suspended';
            shop['status'] = body['status'];
            shop['status_version'] = (shop['status_version'] as int) + 1;
            events.insert(0, {
              'action': suspend ? 'suspend' : 'reopen',
              'reason': body['reason'],
              'email': 'admin@a.test',
              'created': shop['created'],
              'target': shop['name'],
            });
            response = shop;
          case '/api/platform/stores/first/audit':
            response = events;
          default:
            fail('Unexpected request ${request.url.path}');
        }
        return http.Response(
          jsonEncode(response),
          200,
          headers: {'content-type': 'application/json; charset=utf-8'},
        );
      }),
    );
  });

  for (final width in [375.0, 1260.0]) {
    testWidgets(
      'Login, restore, store assignment, owner view and revoke at $width',
      (tester) async {
        tester.view.physicalSize = Size(width, 800);
        tester.view.devicePixelRatio = 1;
        addTearDown(tester.view.resetPhysicalSize);
        addTearDown(tester.view.resetDevicePixelRatio);
        FlutterSecureStorage.setMockInitialValues({});
        String? role;
        const user = {
          'name': 'Minh Anh',
          'email': 'owner@defect.test',
          'id': 'person',
          'admin': false,
        };
        final assignedTask = {
          'id': 'task-1',
          'device': 'Điện thoại thử',
          'kind': 'phone',
          'assignee_name': 'Lan',
          'status': 'assigned',
          'priority': 'normal',
          'scheduled': '2027-01-12T02:00:00Z',
          'due': '2027-01-12T09:00:00Z',
          'version': 1,
        };
        final seen = <String>[];
        await http.runWithClient(
          () async {
            await Session.clear();
            await tester.pumpWidget(const CosmeticInspectorApp());
            await tester.pumpAndSettle();
            expect(find.text('Đăng ký'), findsOneWidget);
            await tester.tap(find.text('Đăng ký'));
            await tester.pumpAndSettle();
            expect(find.text('Tạo tài khoản'), findsOneWidget);
            await tester.tap(find.text('Quay lại đăng nhập'));
            await tester.pumpAndSettle();
            await tester.enterText(
              find.byType(TextField).first,
              user['email'] as String,
            );
            await tester.enterText(find.byType(TextField).last, '123456');
            await tester.tap(find.widgetWithText(FilledButton, 'Đăng nhập'));
            await tester.pumpAndSettle();
            expect(find.text('Chờ được thêm vào cửa hàng'), findsOneWidget);
            role = 'owner';
            await Session.restore();
            await tester.pumpAndSettle();
            expect(find.text('Giám sát tiếp nhận'), findsOneWidget);
            expect(seen, contains('/api/stores/first/members'));
            final overviewLoads = seen
                .where((path) => path == '/api/overview')
                .length;
            await tester.tap(find.byTooltip('Làm mới'));
            await tester.pumpAndSettle();
            expect(tester.takeException(), isNull);
            expect(find.byType(SnackBar), findsNothing);
            expect(
              seen.where((path) => path == '/api/overview').length,
              greaterThan(overviewLoads),
            );
            await tester
                .widget<RefreshIndicator>(find.byType(RefreshIndicator))
                .onRefresh();
            await tester.pumpAndSettle();
            expect(tester.takeException(), isNull);
            expect(find.byType(SnackBar), findsNothing);
            await tester.tap(find.byIcon(Icons.assignment_outlined).last);
            await tester.pumpAndSettle();
            expect(
              find.widgetWithText(FilledButton, 'Tiếp nhận thiết bị'),
              findsNothing,
            );
            await tester.tap(find.byIcon(Icons.people_outline_rounded).last);
            await tester.pumpAndSettle();
            expect(find.text('Thêm nhân viên'), findsOneWidget);
            await tester.tap(find.text('Thêm nhân viên'));
            await tester.pumpAndSettle();
            expect(find.text('Email đã đăng ký'), findsOneWidget);
            await tester.tap(find.text('Hủy'));
            await tester.pumpAndSettle();
            role = 'staff';
            await Session.refresh();
            await tester.pumpAndSettle();
            expect(find.byIcon(Icons.people_outline_rounded), findsNothing);
            await tester.tap(find.byIcon(Icons.assignment_outlined).last);
            await tester.pumpAndSettle();
            expect(
              find.widgetWithText(FilledButton, 'Tiếp nhận thiết bị'),
              findsOneWidget,
            );
            await tester.tap(find.byIcon(Icons.history_rounded).last);
            await tester.pumpAndSettle();
            await tester.tap(find.text('Công việc trước đây'));
            await tester.pumpAndSettle();
            expect(find.text('Tạo công việc'), findsNothing);
            await tester.tap(find.text('Điện thoại thử'));
            await tester.pumpAndSettle();
            expect(find.text('Chi tiết công việc'), findsOneWidget);
            expect(find.text('Lưu thay đổi'), findsNothing);
            final inspect = find.text(
              width == 375 ? 'Kiểm tra bàn phím' : 'Kiểm tra điện thoại',
            );
            await tester.ensureVisible(inspect);
            await tester.tap(inspect);
            await tester.pump();
            await tester.pump(const Duration(milliseconds: 400));
            expect(seen, contains('/api/tasks/task-1/start'));
            await tester.binding.handlePopRoute();
            await tester.pumpAndSettle();
            final saved = find.text('Đợt 1 · Mặt trước');
            await tester.ensureVisible(saved);
            await tester.tap(saved);
            await tester.pumpAndSettle();
            expect(
              seen,
              contains(
                width == 375
                    ? '/api/keyboard-inspections/result-1'
                    : '/api/scans/result-1',
              ),
            );
            await tester.pageBack();
            await tester.pumpAndSettle();
            await tester.tap(find.text('Đóng'));
            await tester.pumpAndSettle();
            role = null;
            await Session.refresh();
            await tester.pumpAndSettle();
            expect(find.text('Chờ được thêm vào cửa hàng'), findsOneWidget);
            await Session.logout();
            await tester.pumpAndSettle();
            expect(find.text('Đăng ký'), findsOneWidget);
            await tester.pumpWidget(const SizedBox.shrink());
          },
          () => MockClient((req) async {
            seen.add(req.url.path);
            if (req.url.path != '/api/auth/login') {
              expect(req.headers['authorization'], 'Bearer mock');
            }
            final Object body = switch (req.url.path) {
              '/api/auth/login' => {'token': 'mock'},
              '/api/me/store' => {
                'user': user,
                'store': role == null
                    ? null
                    : {
                        'id': 'first',
                        'role': role,
                        'name': 'An Phát',
                        'contact': '',
                      },
              },
              '/api/tasks/task-1' => {
                ...assignedTask,
                'kind': width == 375 ? 'keyboard' : 'phone',
                'roundId': 'round-1',
                'results': [
                  {
                    'id': 'result-1',
                    'round': 1,
                    'surface': 'front',
                    'created': '2027-01-12T09:00:00Z',
                    'author': 'Lan',
                  },
                ],
              },
              '/api/tasks/task-1/start' => {'roundId': 'round-1'},
              '/api/keyboard-inspections/result-1' => {
                'inspectionId': 'result-1',
                'status': 'completed',
              },
              '/api/scans/result-1' => {
                'scanId': 'result-1',
                'damage': <String, dynamic>{},
                'severity': <String, dynamic>{},
              },
              '/api/tasks' => [assignedTask],
              '/api/receipts' => {
                'items': [],
                'stats': {'total': 0, 'today': 0, 'inconclusive': 0},
              },
              '/api/notifications' => {'unread': 0},
              '/api/overview' => {'recent': [], 'counts': []},
              '/api/stores/first/members' => [
                {...user, 'active': true, 'role': 'owner'},
                {
                  'account': 'staff',
                  'name': 'Lan',
                  'email': 'lan@example.test',
                  'role': 'staff',
                  'active': true,
                },
              ],
              '/api/stores/first/audit' => [],
              '/api/auth/logout' => {'ok': true},
              _ => throw StateError(req.url.path),
            };
            return http.Response.bytes(utf8.encode(jsonEncode(body)), 200);
          }),
        );
      },
    );
  }
}
