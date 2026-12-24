import 'dart:convert';
import 'package:cosmetic_inspector/core/services/session.dart';
import 'package:cosmetic_inspector/main.dart' as app;
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:integration_test/integration_test.dart';

void main() {
  IntegrationTestWidgetsFlutterBinding.ensureInitialized();
  const password = String.fromEnvironment('DEFECT_QA_OWNER_PASSWORD');
  testWidgets(
    'Android owner, staff, platform admin and live revocation',
    skip: password.isEmpty,
    timeout: const Timeout(Duration(minutes: 3)),
    (tester) async {
      Future<void> settle() => tester.pumpAndSettle(
        const Duration(milliseconds: 180),
        EnginePhase.sendSemanticsUpdate,
        const Duration(seconds: 30),
      );
      Future<void> tap(Finder f) async {
        FocusManager.instance.primaryFocus?.unfocus();
        await SystemChannels.textInput.invokeMethod<void>('TextInput.hide');
        await settle();
        await tester.ensureVisible(f);
        await tester.tap(f);
        await settle();
      }

      Future<void> input(int index, String value) async {
        final f = find.byType(TextField).at(index);
        await tester.ensureVisible(f);
        await tester.tap(f);
        await settle();
        await tester.enterText(f, value);
        await tester.pump();
        expect(
          tester.widget<TextField>(f).controller!.text == value,
          isTrue,
          reason: 'Complete field value entered',
        );
      }

      Future<void> login(String email) async {
        await input(0, email);
        await input(1, password);
        await tap(find.widgetWithText(FilledButton, 'Đăng nhập'));
      }

      Future<void> logout() async {
        await tap(find.text('Tài khoản'));
        await tap(find.text('Đăng xuất'));
      }

      await Session.clear();
      app.main();
      await settle();
      await login('owner@defect.test');
      expect(find.text('Kiểm tra thiết bị'), findsOneWidget);
      await tap(find.byIcon(Icons.people_outline_rounded));
      expect(find.text('Thêm nhân viên'), findsOneWidget);
      await tap(find.text('Thêm nhân viên'));
      await tap(find.widgetWithText(FilledButton, 'Xác nhận'));
      expect(find.text('Vui lòng điền các trường bắt buộc.'), findsOneWidget);
      await tap(find.text('Hủy'));
      await tap(find.byIcon(Icons.receipt_long_outlined));
      expect(find.textContaining('Hoạt động quản trị'), findsOneWidget);
      await logout();
      await login('staff2@defect.test');
      expect(find.text('An Phát Mobile'), findsOneWidget);
      expect(find.byIcon(Icons.people_outline_rounded), findsNothing);
      await Session.restore();
      await settle();
      expect(find.text('An Phát Mobile'), findsOneWidget);
      final ownerLogin = await http.post(
        Uri.parse('$endpoint/api/auth/login'),
        headers: {'content-type': 'application/json'},
        body: jsonEncode({'email': 'owner@defect.test', 'password': password}),
      );
      final token = jsonDecode(ownerLogin.body)['token'];
      final headers = {
        'authorization': 'Bearer $token',
        'content-type': 'application/json',
      };
      final ownerContext = jsonDecode(
        (await http.get(
          Uri.parse('$endpoint/api/me/store'),
          headers: headers,
        )).body,
      );
      final storeId = ownerContext['store']['id'];
      final url = '$endpoint/api/stores/$storeId/members';
      final members =
          jsonDecode((await http.get(Uri.parse(url), headers: headers)).body)
              as List;
      final memberId = members.firstWhere(
        (m) => m['email'] == 'staff2@defect.test',
      )['account'];
      try {
        for (final resource in ['scans', 'keyboard-inspections']) {
          final page = jsonDecode(
            (await http.get(
              Uri.parse('$endpoint/api/$resource'),
              headers: headers,
            )).body,
          );
          final item = (page['content'] as List).first;
          final id = item['scanId'] ?? item['inspectionId'];
          await expectLater(
            Session.api('/$resource/$id'),
            throwsA(isA<ApiError>()),
          );
          final path =
              (item['displayImageUrl'] ?? item['displayImage']['url'])
                  as String;
          await expectLater(
            Session.api(path.substring(4)),
            throwsA(isA<ApiError>()),
          );
        }
        await expectLater(
          Session.api('/stores/$storeId/members'),
          throwsA(isA<ApiError>()),
        );
        await expectLater(
          Session.api('/platform/stores'),
          throwsA(isA<ApiError>()),
        );
        final revoke = await http.patch(
          Uri.parse('$url/$memberId'),
          headers: headers,
          body: jsonEncode({'action': 'revoke'}),
        );
        expect(revoke.statusCode, 200);
        await Session.refresh();
        await settle();
        expect(find.text('Chờ được thêm vào cửa hàng'), findsOneWidget);
      } finally {
        final restore = await http.patch(
          Uri.parse('$url/$memberId'),
          headers: headers,
          body: jsonEncode({'action': 'restore'}),
        );
        expect(restore.statusCode, 200);
        await http.post(
          Uri.parse('$endpoint/api/auth/logout'),
          headers: headers,
        );
      }
      await Session.refresh();
      await settle();
      expect(find.text('Kiểm tra thiết bị'), findsOneWidget);
      await tap(find.byIcon(Icons.history_rounded));
      await tap(find.text('Bàn phím'));
      expect(find.text('Chưa có lượt kiểm tra.'), findsOneWidget);
      await tester.pageBack();
      await settle();
      await logout();
      await login('admin@defect.test');
      expect(find.text('Tạo cửa hàng'), findsOneWidget);
      expect(find.text('An Phát Mobile'), findsOneWidget);
      await expectLater(Session.api('/overview'), throwsA(isA<ApiError>()));
      await tap(find.text('Tạo cửa hàng'));
      await tap(find.widgetWithText(FilledButton, 'Xác nhận'));
      expect(find.text('Vui lòng điền các trường bắt buộc.'), findsOneWidget);
      await tap(find.text('Hủy'));
      await logout();
      debugPrint(
        'Android owner UI, admin UI, staff isolation, photo access, session restore, revoke and restore passed.',
      );
      await tester.pumpWidget(const SizedBox.shrink());
    },
  );
}
