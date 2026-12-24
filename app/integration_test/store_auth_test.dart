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
  const email = String.fromEnvironment('DEFECT_QA_EMAIL');
  const password = String.fromEnvironment('DEFECT_QA_PASSWORD');
  const inboxUrl = String.fromEnvironment('DEFECT_QA_INBOX_URL');
  const ownerPassword = String.fromEnvironment('DEFECT_QA_OWNER_PASSWORD');

  testWidgets(
    'Android registration with email OTP and store access',
    skip: [
      email,
      password,
      inboxUrl,
      ownerPassword,
    ].any((value) => value.isEmpty),
    timeout: const Timeout(Duration(minutes: 4)),
    (tester) async {
      Future<void> settle() => tester.pumpAndSettle(
        const Duration(milliseconds: 160),
        EnginePhase.sendSemanticsUpdate,
        const Duration(seconds: 35),
      );

      Future<void> tap(Finder finder) async {
        FocusManager.instance.primaryFocus?.unfocus();
        await SystemChannels.textInput.invokeMethod<void>('TextInput.hide');
        await settle();
        await tester.ensureVisible(finder);
        await tester.tap(finder);
        await settle();
      }

      Future<void> input(int index, String text) async {
        final field = find.byType(TextField).at(index);
        await tester.ensureVisible(field);
        await tester.tap(field);
        await tester.pumpAndSettle();
        await tester.enterText(field, text);
        await tester.pump();
        expect(
          tester.widget<TextField>(field).controller!.text == text,
          isTrue,
          reason: 'The focused field accepted the complete value',
        );
      }

      Finder button(String label) => find.widgetWithText(FilledButton, label);
      Future<void> login(String address, String secret) async {
        await input(0, address);
        await input(1, secret);
        await tap(button('Đăng nhập'));
      }

      Future<void> logout() async {
        await tap(find.text('Tài khoản'));
        await tap(find.text('Đăng xuất'));
      }

      Future<String> readOtp(String purpose) async {
        final response = await http
            .get(Uri.parse('$inboxUrl/$purpose'))
            .timeout(const Duration(seconds: 72));
        expect(response.statusCode, 200, reason: 'Waiting for Brevo delivery');
        final result = jsonDecode(response.body) as Map<String, dynamic>;
        return result['otp'] as String;
      }

      await Session.clear();
      app.main();
      await settle();
      expect(button('Đăng nhập'), findsOneWidget);
      await tap(find.widgetWithText(TextButton, 'Đăng ký'));
      await input(0, 'Defect Android QA');
      await input(1, email);
      await input(2, password);
      await tap(button('Đăng ký'));
      if (find.text('Xác minh email').evaluate().isEmpty) {
        debugPrint(
          'Registration feedback: ${tester
                  .widgetList<Text>(find.byType(Text))
                  .map((w) => w.data ?? '')
                  .where(
                    (t) =>
                        t.contains('mã') ||
                        t.contains('yêu cầu') ||
                        t.contains('giới hạn') ||
                        t.contains('thông tin'),
                  )
                  .join(' | ')}',
        );
      }
      expect(find.text('Xác minh email'), findsOneWidget);
      final code = await readOtp('register');
      debugPrint('Registration OTP arrived in the real test inbox.');
      await input(0, code == '000000' ? '000001' : '000000');
      await tap(button('Xác nhận'));
      expect(find.textContaining('Mã không đúng'), findsOneWidget);
      await input(0, code);
      await tap(button('Xác nhận'));
      if (find.textContaining('Đã xác minh tài khoản').evaluate().isEmpty) {
        debugPrint(
          'Verification screen feedback: ${tester
                  .widgetList<Text>(find.byType(Text))
                  .map((w) => w.data ?? '')
                  .where(
                    (text) =>
                        text.contains('Mã ') ||
                        text.contains('ký tự') ||
                        text.contains('thông tin'),
                  )
                  .join(' | ')}',
        );
      }
      expect(find.textContaining('Đã xác minh tài khoản'), findsOneWidget);

      await login(email, '$password-invalid');
      expect(
        find.textContaining('Email hoặc mật khẩu không đúng'),
        findsOneWidget,
      );
      await login(email, password);
      expect(find.text('Chờ được thêm vào cửa hàng'), findsOneWidget);
      await logout();

      await login('owner@defect.test', ownerPassword);
      await tap(find.byIcon(Icons.people_outline_rounded));
      await tap(find.text('Thêm nhân viên'));
      await input(1, email); // Member search remains mounted behind the modal.
      await tap(button('Xác nhận'));
      expect(find.textContaining(email), findsOneWidget);
      await logout();

      await login(email, password);
      expect(find.text('Kiểm tra thiết bị'), findsOneWidget);
      expect(find.byIcon(Icons.people_outline_rounded), findsNothing);
      expect(find.text('An Phát Mobile'), findsOneWidget);
      await tap(find.byIcon(Icons.history_rounded));
      await tap(find.text('Bàn phím'));
      expect(find.text('Chưa có lượt kiểm tra.'), findsOneWidget);
      await tester.pageBack();
      await settle();
      debugPrint('Android staff history is scoped to the signed-in employee.');
      final ownerLogin = await http.post(
        Uri.parse('$endpoint/api/auth/login'),
        headers: {'content-type': 'application/json'},
        body: jsonEncode({
          'email': 'owner@defect.test',
          'password': ownerPassword,
        }),
      );
      final ownerToken = jsonDecode(ownerLogin.body)['token'] as String;
      final ownerHeaders = {
        'authorization': 'Bearer $ownerToken',
        'content-type': 'application/json',
      };
      try {
        final ownerContext = jsonDecode(
          (await http.get(
            Uri.parse('$endpoint/api/me/store'),
            headers: ownerHeaders,
          )).body,
        );
        final storeId = ownerContext['store']['id'];
        final memberUrl = '$endpoint/api/stores/$storeId/members';
        final members =
            jsonDecode(
                  (await http.get(
                    Uri.parse(memberUrl),
                    headers: ownerHeaders,
                  )).body,
                )
                as List;
        final memberId = members.firstWhere(
          (member) => member['email'] == email,
        )['account'];
        for (final resource in ['scans', 'keyboard-inspections']) {
          final page = jsonDecode(
            (await http.get(
              Uri.parse('$endpoint/api/$resource'),
              headers: ownerHeaders,
            )).body,
          );
          final row = (page['content'] as List).first;
          final id = row['scanId'] ?? row['inspectionId'];
          await expectLater(
            Session.api('/$resource/$id'),
            throwsA(isA<ApiError>()),
          );
          final asset = row['displayImageUrl'] ?? row['displayImage']['url'];
          await expectLater(
            Session.api((asset as String).substring(4)),
            throwsA(isA<ApiError>()),
          );
        }
        await expectLater(
          Session.api('/platform/stores'),
          throwsA(isA<ApiError>()),
        );
        await expectLater(
          Session.api('/stores/$storeId/members'),
          throwsA(isA<ApiError>()),
        );
        final revoke = await http.patch(
          Uri.parse('$memberUrl/$memberId'),
          headers: ownerHeaders,
          body: jsonEncode({'action': 'revoke'}),
        );
        expect(revoke.statusCode, 200);
        await Session.refresh();
        await settle();
        expect(find.text('Chờ được thêm vào cửa hàng'), findsOneWidget);
        final restore = await http.patch(
          Uri.parse('$memberUrl/$memberId'),
          headers: ownerHeaders,
          body: jsonEncode({'action': 'restore'}),
        );
        expect(restore.statusCode, 200);
        await Session.refresh();
        await settle();
        expect(find.text('Kiểm tra thiết bị'), findsOneWidget);
        debugPrint(
          'Android session rejected peer photos and admin operations. Revocation and restore updated the active session.',
        );
      } finally {
        await http.post(
          Uri.parse('$endpoint/api/auth/logout'),
          headers: ownerHeaders,
        );
      }
      await logout();

      await tap(find.text('Quên mật khẩu?'));
      await input(0, email);
      await tap(button('Gửi mã xác minh'));
      final resetCode = await readOtp('reset');
      debugPrint('Password reset OTP arrived in the real test inbox.');
      await input(0, resetCode);
      await input(1, '$password-new');
      await tap(button('Xác nhận'));
      expect(find.textContaining('Đã đặt lại mật khẩu'), findsOneWidget);
      await login(email, '$password-new');
      expect(find.text('Kiểm tra thiết bị'), findsOneWidget);

      await Session.restore();
      await settle();
      expect(find.text('An Phát Mobile'), findsOneWidget);
      await logout();
      await tester.pumpWidget(const SizedBox.shrink());
    },
  );
}
