import 'dart:convert';

import 'package:cosmetic_inspector/auth.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

void main() {
  testWidgets(
    'Forgot password shows the new password only after OTP verification',
    (tester) async {
      const email = 'account@example.test';
      final calls = <String>[];
      await http.runWithClient(
        () async {
          await tester.pumpWidget(const MaterialApp(home: AuthScreen()));
          await tester.tap(find.text('Quên mật khẩu?'));
          await tester.pumpAndSettle();
          await tester.enterText(find.byType(TextField), email);
          await tester.tap(find.text('Gửi mã xác minh'));
          await tester.pumpAndSettle();
          expect(find.text('Mã xác minh'), findsOneWidget);
          expect(find.text('Mật khẩu mới'), findsNothing);

          await tester.enterText(find.byType(TextField), '111111');
          await tester.tap(find.text('Xác minh mã'));
          await tester.pumpAndSettle();
          expect(find.text('Mã không đúng.'), findsOneWidget);
          expect(find.text('Mật khẩu mới'), findsNothing);

          await tester.enterText(find.byType(TextField), '222222');
          await tester.tap(find.text('Xác minh mã'));
          await tester.pumpAndSettle();
          expect(find.text('Đặt lại mật khẩu'), findsOneWidget);
          expect(find.text('Mã xác minh'), findsNothing);
          expect(find.text('Mật khẩu mới'), findsOneWidget);

          await tester.enterText(find.byType(TextField), 'new-password');
          await tester.tap(find.text('Lưu mật khẩu mới'));
          await tester.pumpAndSettle();
          expect(
            find.text('Đã đặt lại mật khẩu. Hãy đăng nhập.'),
            findsOneWidget,
          );
          expect(calls, [
            '/api/auth/forgot-password',
            '/api/auth/verify-reset-otp',
            '/api/auth/verify-reset-otp',
            '/api/auth/reset-password',
          ]);
        },
        () => MockClient((request) async {
          final path = request.url.path;
          calls.add(path);
          final body = jsonDecode(request.body) as Map<String, dynamic>;
          Object response;
          var status = 201;
          switch (path) {
            case '/api/auth/forgot-password':
              expect(body['email'], email);
              expect(body.containsKey('password'), false);
              response = {'id': 'challenge'};
            case '/api/auth/verify-reset-otp':
              expect(body, {
                'email': email,
                'id': 'challenge',
                'code': body['code'],
              });
              if (body['code'] == '222222') {
                response = {'resetToken': 'verified-grant', 'expiresIn': 300};
              } else {
                status = 400;
                response = {'message': 'Mã không đúng.'};
              }
            case '/api/auth/reset-password':
              expect(body, {
                'email': email,
                'resetToken': 'verified-grant',
                'password': 'new-password',
              });
              response = {'ok': true};
            default:
              fail('Unexpected request $path');
          }
          return http.Response(
            jsonEncode(response),
            status,
            headers: {'content-type': 'application/json; charset=utf-8'},
          );
        }),
      );
    },
  );
}
